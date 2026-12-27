"""Documenti Markdown a formato fisso: sezioni `##` note, ognuna con una sola tabella o un solo
blocco di codice (modello del dominio e delle minacce, 04 §3.2 e §3.4).

Il testo libero tra le sezioni è ammesso, ma nulla che somigli a un dato può andare perso in
silenzio: una colonna in più o in meno, una riga con `|` fuori posto, una seconda tabella, un blocco
o un commento non chiuso sono `PARSE_ERROR` con la riga."""

import re
from dataclasses import dataclass, field

from avt.result import Detail
from avt.text import CappedDetails, clip

_HEADING = re.compile(r"^(#{1,6})[ \t]+(\S.*)$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)")
_SEPARATOR = re.compile(r":?-{3,}:?")
_PIPE = re.compile(r"(?<!\\)\|")
# ciò che si scrive al posto di un valore: vale come cella vuota
_EMPTY = {"", "-", "–", "—", "?", "...", "…", "n/a", "n.a", "na", "n.d", "nd", "tbd", "todo", "xxx",
          "nessuno", "nessuna", "non applicabile", "non definito", "non definita"}
_LATER = re.compile(r"da [a-zàèéìòù]+[aei]re")  # «da definire», «da valutare», «da nominare»


@dataclass
class Section:
    """`columns` è l'intestazione attesa; senza colonne la sezione è un blocco `fence` o solo testo."""
    columns: tuple[str, ...] = ()
    fence: str = ""
    required: bool = True


@dataclass
class Row:
    line: int
    cells: dict[str, str]

    def __getitem__(self, column: str) -> str:
        return self.cells[column]


@dataclass
class Document:
    where: str
    details: CappedDetails = field(default_factory=CappedDetails)
    present: dict[str, int] = field(default_factory=dict)
    rows: dict[str, list[Row]] = field(default_factory=dict)
    blocks: dict[str, list[tuple[int, str]]] = field(default_factory=dict)

    def error(self, code: str, line: int, message: str) -> None:
        self.details.add(Detail(code, "error", message, f"{self.where}:{line}"))

    def bad(self, line: int, message: str) -> None:
        self.error("PARSE_ERROR", line, message)


def is_empty(value: str) -> bool:
    """Cella vuota o con un segnaposto al posto del valore."""
    text = value.strip().rstrip(".").strip().casefold()
    return text in _EMPTY or len(text) < 100 and bool(_LATER.fullmatch(text))


def split_list(value: str) -> list[str]:
    return [part.strip() for part in value.split(",")]


def _cells(line: str) -> list[str]:
    parts = _PIPE.split(line.strip())
    parts = parts[1:-1] if len(parts) > 1 and not parts[-1].strip() else parts[1:]
    return [_plain(part) for part in parts]


def _plain(cell: str) -> str:
    """La cella senza il grassetto, il corsivo o gli apici inversi che la avvolgono per intero."""
    cell = cell.strip().replace("\\|", "|")
    for mark in ("**", "`", "*"):
        if len(cell) > 2 * len(mark) and cell.startswith(mark) and cell.endswith(mark):
            return cell[len(mark):-len(mark)].strip()
    return cell


def _without_comments(text: str) -> tuple[str, int]:
    """(testo senza commenti HTML, riga del commento non chiuso o 0). Gli a capo restano, per le righe.
    Come in CommonMark, `<!-->` e `<!--->` sono commenti interi."""
    out: list[str] = []
    pos = 0
    while (start := text.find("<!--", pos)) >= 0:
        out.append(text[pos:start])
        short = next((s for s in ("<!-->", "<!--->") if text.startswith(s, start)), None)
        end = start + len(short) if short else text.find("-->", start + 4) + 3
        if end < 3:
            return "".join(out) + "\n" * text.count("\n", start), text.count("\n", 0, start) + 1
        out.append("\n" * text.count("\n", start, end))
        pos = end
    return "".join(out) + text[pos:], 0


def parse(text: str, where: str, sections: dict[str, Section]) -> Document:
    doc = Document(clip(where))
    text, unclosed = _without_comments(text)
    if unclosed:
        doc.bad(unclosed, "Commento HTML non chiuso")
    name: str | None = None
    state = "none"  # tabella della sezione: none -> header -> rows -> closed
    fence, fence_line, wanted = "", 0, False
    lines = text.split("\n")
    for number, line in enumerate(lines, start=1):
        if fence:
            stripped = line.strip()
            if len(stripped) >= len(fence) and not stripped.strip(fence[0]):
                fence = ""
            elif wanted:
                doc.blocks[name].append((number, line))
            continue
        spec = sections.get(name) if name else None
        opening = _FENCE.match(line)
        if opening:
            fence, fence_line = opening.group(1), number
            state = "closed" if state in ("header", "rows") else state
            wanted = bool(spec and spec.fence and opening.group(2) == spec.fence)
            if wanted and name in doc.blocks:
                doc.bad(number, f"«{name}»: un solo blocco {spec.fence} per sezione")
                wanted = False
            elif wanted:
                doc.blocks[name] = []
            continue
        heading = _HEADING.match(line)
        if heading:
            if len(heading.group(1)) > 2:
                state = "closed" if state in ("header", "rows") else state
                continue
            name, state = None, "none"
            if len(heading.group(1)) == 1:
                continue
            title = heading.group(2).rstrip("#").strip()
            if title not in sections:
                doc.bad(number, f"Sezione non prevista: «{clip(title)}» (previste: "
                                f"{', '.join(sections)})")
            elif title in doc.present:
                doc.bad(number, f"Sezione ripetuta: «{title}»")
            else:
                name = title
                doc.present[name] = number
                if sections[name].columns:
                    doc.rows[name] = []
            continue
        if not _PIPE.search(line):
            if state == "header":
                doc.bad(number, f"«{name}»: sotto l'intestazione manca la riga |---|")
            state = "closed" if state in ("header", "rows") else state
            continue
        if spec is None or not spec.columns:
            if spec is None:
                doc.bad(number, "Riga con «|» fuori dalle sezioni previste: togli il carattere, o porta la tabella "
                                "nella sua sezione")
            elif spec.fence:
                doc.bad(number, f"«{name}» prevede un blocco {spec.fence}, non una tabella")
            continue
        state = _table_line(doc, name, spec, state, number, line)
    if fence:
        doc.bad(fence_line, "Blocco di codice non chiuso: il resto del file non si legge")
    if state == "header":
        doc.bad(len(lines), f"«{name}»: tabella incompleta")
    for title, spec in sections.items():
        if not spec.required:
            continue
        if title not in doc.present:
            doc.bad(1, f"Manca la sezione «## {title}»")
        elif spec.columns and not doc.rows[title]:
            doc.bad(doc.present[title], f"«{title}»: la tabella manca o è vuota")
        elif spec.fence and title not in doc.blocks:
            doc.bad(doc.present[title], f"«{title}»: manca il blocco ```{spec.fence}")
    return doc


def _table_line(doc: Document, name: str, spec: Section, state: str, number: int,
                line: str) -> str:
    if not line.lstrip().startswith("|"):
        doc.bad(number, f"«{name}»: riga con «|» che non comincia con «|»: {clip(line.strip())}")
        return state
    cells = _cells(line)
    if state == "none":
        if tuple(cells) != spec.columns:
            doc.bad(number, f"«{name}»: intestazione diversa da | {' | '.join(spec.columns)} |")
            return "skip"
        return "header"
    if state == "header":
        if len(cells) != len(spec.columns) or not all(_SEPARATOR.fullmatch(c) for c in cells):
            doc.bad(number, f"«{name}»: sotto l'intestazione manca la riga |---|")
        return "rows"
    if state == "rows":
        if len(cells) != len(spec.columns):
            doc.bad(number, f"«{name}»: {len(cells)} colonne invece di {len(spec.columns)}")
        else:
            doc.rows[name].append(Row(number, dict(zip(spec.columns, cells))))
        return state
    if state == "closed":
        doc.bad(number, f"«{name}»: una sola tabella per sezione, senza righe vuote in mezzo")
        return "skip"
    return state  # skip: il motivo è già stato detto
