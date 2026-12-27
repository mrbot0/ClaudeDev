"""Lettura del documento dei requisiti (formato di 00 §4): sezioni, requisiti, campi, glossario."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from avt.errors import AvtError
from avt.result import Detail

REQUIRED_SECTIONS = (
    "Obiettivi e misure di successo", "Utenti e attori", "Scenari", "Requisiti funzionali",
    "Requisiti non funzionali", "Vincoli", "Fuori ambito", "Glossario", "Domande aperte",
)
# `[0-9]` e non `re.ASCII`: `_REQ_HEADING` riusa il testo della regex, non le sue opzioni
ID_RE = re.compile(r"^(REQ|NFR)-[0-9]{4}$")
MAX_INPUT_BYTES = 5 * 1024 * 1024

_KIND_SECTION = {"REQ": "requisiti funzionali", "NFR": "requisiti non funzionali"}
_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_CLOSING_HASHES = re.compile(r"\s+#+$")
_EMPHASIS = "*_` "
_REQ_HEADING = re.compile(
    r"^[*_`]*(?P<id>" + ID_RE.pattern.strip("^$") + r")[*_`]*(?:\s*[—–-]\s*(?P<title>.*))?$")
KNOWN_STATES = ("bozza", "da chiarire", "approvato", "rimosso")
_LOOKS_LIKE_ID = re.compile(r"(?:REQ|NFR)[-_ ]?\d+", re.I)
_FIELD = re.compile(r"^[-*+]\s+\*\*([^*]+?)(?::\*\*|\*\*\s*:)\s*(.*)$")
_ITEM = re.compile(r"^\s+(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
_TABLE_SEP = re.compile(r"^:?-{2,}:?$")


@dataclass
class Requirement:
    id: str
    kind: str
    title: str
    section: str
    fields: dict[str, str]
    items: dict[str, list[str]]
    line: int
    field_lines: dict[str, int] = field(default_factory=dict)
    item_lines: dict[str, list[int]] = field(default_factory=dict)

    def field(self, label: str) -> str:
        """Valore del campo, senza badare alle maiuscole nell'etichetta (vuoto se manca)."""
        wanted = label.casefold()
        for key, value in self.fields.items():
            if key.casefold() == wanted:
                return value
        return ""

    def item_list(self, label: str) -> list[str]:
        wanted = label.casefold()
        for key, value in self.items.items():
            if key.casefold() == wanted:
                return value
        return []

    @property
    def status(self) -> str:
        """Lo stato noto con cui comincia il valore di `Stato` (il motivo dopo si ignora);
        se nessuno combacia, la prima parola in minuscolo."""
        value = self.field("Stato").strip().lower()
        for state in KNOWN_STATES:
            if re.match(re.escape(state) + r"\b", value):
                return state
        return value.split()[0] if value else ""

    @property
    def active(self) -> bool:
        return self.status != "rimosso"


@dataclass
class Document:
    where: str
    sections: list[tuple[str, int]] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    glossary: dict[str, str] = field(default_factory=dict)
    problems: list[Detail] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)


def norm(text: str) -> str:
    """Titolo confrontabile: senza maiuscole, senza numero iniziale, spazi compressi."""
    return " ".join(re.sub(r"^\d+[.)]?\s+", "", text.strip()).casefold().split())


def _section_title(raw: str) -> str:
    return re.sub(r"^\d+[.)]?\s+", "", raw.strip())


def _clean(text: str) -> list[str]:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return _strip_comments(text).split("\n")


def _strip_comments(text: str) -> str:
    """Toglie i commenti HTML in tempo lineare, conservando gli a capo (numeri di riga);
    un `<!--` non chiuso toglie il resto del testo."""
    out: list[str] = []
    pos = 0
    while True:
        start = text.find("<!--", pos)
        if start < 0:
            out.append(text[pos:])
            break
        out.append(text[pos:start])
        end = text.find("-->", start + 2)  # `<!-->` e `<!--->` sono commenti interi
        stop = len(text) if end < 0 else end + 3
        out.append("\n" * text.count("\n", start, stop))
        if end < 0:
            break
        pos = stop
    return "".join(out)


def parse_text(text: str, where: str) -> Document:
    doc = Document(where=where, lines=_clean(text))
    section: str | None = None
    req: Requirement | None = None
    label: str | None = None
    fenced = False
    table_row = 0
    for number, line in enumerate(doc.lines, start=1):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        match = _HEADING.match(line)
        if match:
            level, text = len(match.group(1)), _CLOSING_HASHES.sub("", match.group(2)).strip()
            if _LOOKS_LIKE_ID.match(text.lstrip(_EMPHASIS)):
                req = _heading(doc, text, section, number, level)
                label, table_row = None, 0
            elif level == 2:
                section, req, label, table_row = _section_title(text), None, None, 0
                doc.sections.append((section, number))
            elif level == 3:
                req, label, table_row = None, None, 0
            continue
        if section is not None and norm(section) == "glossario":
            table_row = _glossary_line(doc, line, table_row)
        if req is None:
            continue
        label = _requirement_line(req, line, label, number)
    return doc


def _heading(doc: Document, text: str, section: str | None, number: int,
             level: int) -> Requirement | None:
    strict = _REQ_HEADING.match(text)
    if not strict:
        doc.problems.append(Detail(
            "ID_FORMAT", "error",
            f"Titolo del requisito non valido: {text[:80]!r} "
            "(atteso REQ-nnnn o NFR-nnnn, poi un trattino e il titolo)",
            f"{doc.where}:{number}"))
        return None
    req_id, title = strict.group("id"), (strict.group("title") or "").strip()
    if level != 3:
        doc.problems.append(Detail(
            "ID_FORMAT", "error",
            f"{req_id}: titolo di livello {level}: i requisiti usano ###", f"{doc.where}:{number}"))
    kind = req_id[:3]
    if section is None or norm(section) != _KIND_SECTION[kind]:
        doc.problems.append(Detail(
            "ID_FORMAT", "error",
            f"{req_id} sta in {section or 'nessuna sezione'!r}: un {kind} va sotto "
            f"{_KIND_SECTION[kind].capitalize()!r}",
            f"{doc.where}:{number}"))
    req = Requirement(req_id, kind, title, section or "", {}, {}, number)
    doc.requirements.append(req)
    return req


def _requirement_line(req: Requirement, line: str, label: str | None,
                      number: int) -> str | None:
    match = _FIELD.match(line)
    if match:
        label = match.group(1).strip()
        req.fields[label] = match.group(2).strip()
        req.field_lines[label] = number
        return label
    if label is None or not line.strip():
        return label
    if not line[0].isspace():
        return None
    item = _ITEM.match(line)
    if item:
        req.items.setdefault(label, []).append(item.group(1).strip())
        req.item_lines.setdefault(label, []).append(number)
    else:
        req.fields[label] = (req.fields[label] + " " + line.strip()).strip()
    return label


def _strip_term(text: str) -> str:
    return text.strip().strip("*_` ").strip()


def _glossary_line(doc: Document, line: str, table_row: int) -> int:
    stripped = line.strip()
    if stripped.startswith("|"):
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if all(_TABLE_SEP.match(c) for c in cells if c):
            return table_row
        if table_row > 0 and len(cells) >= 2 and _strip_term(cells[0]):
            doc.glossary[_strip_term(cells[0])] = cells[1]
        return table_row + 1
    match = _FIELD.match(line)
    if match and _strip_term(match.group(1)):
        doc.glossary[_strip_term(match.group(1))] = match.group(2).strip()
    return 0


def defined_ids(doc: Document) -> set[str]:
    """Gli ID definiti dal documento, anche quelli dei requisiti rimossi."""
    return {r.id for r in doc.requirements}


def section_text(doc: Document, title: str) -> list[tuple[int, str]]:
    """Le righe di una sezione (titolo escluso) con il numero di riga, base 1."""
    wanted = norm(title)
    for index, (name, start) in enumerate(doc.sections):
        if norm(name) == wanted:
            end = doc.sections[index + 1][1] - 1 if index + 1 < len(doc.sections) else len(doc.lines)
            return [(n, doc.lines[n - 1]) for n in range(start + 1, end + 1)]
    return []


def load_path(path: Path, where: str) -> Document:
    """Legge e interpreta un file dei requisiti; errori attesi come `AvtError` di stato `fail`."""
    try:
        if not path.is_file():
            raise AvtError("REQUIREMENTS_NOT_FOUND", f"Documento dei requisiti non trovato: {where}",
                           status="fail")
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"{where} supera {MAX_INPUT_BYTES} byte: non viene letto", status="fail")
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AvtError("REQUIREMENTS_UNREADABLE", f"Documento illeggibile: {where} ({exc})",
                       status="fail")
    return parse_text(text, where)


def load(root: Path, arg: str) -> Document:
    """Percorso relativo alla radice del progetto oppure assoluto."""
    path = Path(arg)
    if not path.is_absolute():
        path = Path(root) / path
    return load_path(path, arg)
