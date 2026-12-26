"""Registro delle ricerche online (RS-nnnn) e controllo "già nelle fonti" (F2)."""

import json
import re
from pathlib import Path

from avt import clock
from avt.entries import read_entry
from avt.errors import AvtError
from avt.ids import ID_PATTERN, next_id
from avt.locking import atomic_write_text, file_lock
from avt.paths import area_path

STOPWORDS = frozenset("""
    alla alle allo agli anche ancora come cosa dall dalla dalle dallo degli dei dove della delle dello
    dunque essere fare fatto gli ogni oppure perche perché poi puo può quale quali quando quanto quanti
    quella quelle quelli quello questa queste questi questo sono sulla sulle sullo sugli tra fra tutti
    tutto una uno non per con che chi cui nel nella nelle nello negli suo sua suoi sue loro hanno stato
    progetto progetti
    about after again also been before being between both could does doing down during each from further
    have having here how into just more most only other over same should some such than that their them
    then there these they this those through under until very what when where which while who whom why
    will with would your project projects
""".split())

_WORD = re.compile(r"[a-zà-ÿ]{4,}")
MAX_KEYWORDS = 6


def keywords(question: str) -> list[str]:
    """Parole significative della domanda: al massimo le 6 più lunghe, nell'ordine di apparizione."""
    seen: list[str] = []
    for word in _WORD.findall(question.lower()):
        if word not in STOPWORDS and word not in seen:
            seen.append(word)
    longest = sorted(range(len(seen)), key=lambda i: (-len(seen[i]), i))[:MAX_KEYWORDS]
    return [seen[i] for i in sorted(longest)]


def _paragraphs(text: str, first_line: int):
    """(riga iniziale, testo minuscolo) di ogni paragrafo, separati da righe vuote."""
    start, buf = None, []
    for number, line in enumerate(text.splitlines(), start=first_line):
        if line.strip():
            if start is None:
                start = number
            buf.append(line)
        elif start is not None:
            yield start, "\n".join(buf).lower()
            start, buf = None, []
    if start is not None:
        yield start, "\n".join(buf).lower()


def _searchable(root: Path):
    sources = area_path(root, "fonti")
    if sources.is_dir():
        for path in sorted(sources.glob("SRC-*.md")):
            yield path, "active"
    packs = area_path(root, "pacchetti")
    if packs.is_dir():
        for path in sorted(packs.glob("CTX-*.md")):
            yield path, None


def find_in_sources(root: Path, words: list[str]) -> tuple[str, int] | None:
    """(file, riga) del primo paragrafo di una fonte attiva o di un pacchetto con tutte le parole."""
    if not words:
        return None
    for path, required in _searchable(root):
        try:
            meta, body = read_entry(path)
        except AvtError:
            continue  # un file illeggibile non impedisce la ricerca
        status = meta.get("status")
        if (required and status != required) or status in {"superseded", "unreadable"}:
            continue
        text = path.read_text(encoding="utf-8")
        first_line = text.count("\n") - body.count("\n") + 1
        for line, paragraph in _paragraphs(body, first_line):
            if all(word in paragraph for word in words):
                return path.relative_to(root).as_posix(), line
    return None


class AlreadyInSources(AvtError):
    def __init__(self, where: str):
        super().__init__("ALREADY_IN_SOURCES",
                         f"La risposta sembra già nelle fonti o nel pacchetto: {where}", "fail")
        self.where = where


def _research_path(root: Path, rs_id: str) -> Path:
    """Percorso della ricerca; l'ID deve essere `RS-nnnn` (nessun percorso fuori da ricerche/)."""
    m = ID_PATTERN.fullmatch(rs_id or "")
    if not m or m.group(1) != "RS":
        raise AvtError("ARGS_INVALID", f"--id non è un ID di ricerca (RS-nnnn): {rs_id!r}")
    return area_path(root, "ricerche") / f"{rs_id}.json"


def open_research(root: Path, question: str, reason: str, decision_ref: str) -> str:
    if not ID_PATTERN.match(decision_ref or ""):
        raise AvtError("ARGS_INVALID", f"--decision-ref non è un ID: {decision_ref!r}")
    if not (reason or "").strip():
        raise AvtError("REASON_MISSING", "Manca il motivo della ricerca (--reason).", "fail")
    if not (question or "").strip():
        raise AvtError("ARGS_INVALID", "La domanda è vuota.")
    found = find_in_sources(root, keywords(question))
    if found:
        raise AlreadyInSources(f"{found[0]}:{found[1]}")
    rs_id = next_id("RS", root)
    entry = {"id": rs_id, "question": question.strip(), "reason": reason.strip(),
             "decision_ref": decision_ref, "opened": clock.iso(clock.now()), "status": "open",
             "sources": [], "answer": None, "closed": None}
    area_path(root, "ricerche", create=True)
    atomic_write_text(_research_path(root, rs_id),
                      json.dumps(entry, ensure_ascii=False, indent=2) + "\n")
    return rs_id


def close_research(root: Path, rs_id: str, sources: list[str], answer_file: Path) -> dict:
    path = _research_path(root, rs_id)
    sources = [s.strip() for s in sources if s and s.strip()]
    if not sources:
        raise AvtError("NO_SOURCES", "Indicare almeno una fonte (URL).", "fail")
    for url in sources:
        if not url.startswith(("http://", "https://")):
            raise AvtError("ARGS_INVALID", f"Fonte non valida (serve http:// o https://): {url}")
    if not path.is_file():
        raise AvtError("RESEARCH_NOT_FOUND", f"Ricerca inesistente: {rs_id}", "fail")
    try:
        answer = Path(answer_file).read_text(encoding="utf-8")
    except OSError as exc:
        raise AvtError("ARGS_INVALID", f"File della risposta illeggibile: {answer_file} ({exc})")
    with file_lock(path):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise AvtError("STATE_CORRUPT", f"Ricerca illeggibile: {path} ({exc})")
        if not isinstance(entry, dict):
            raise AvtError("STATE_CORRUPT", f"Ricerca non valida: {path}")
        if entry.get("status") == "closed":
            raise AvtError("ALREADY_CLOSED", f"La ricerca {rs_id} è già chiusa.", "fail")
        entry.update(status="closed", sources=sources, answer=answer,
                     closed=clock.iso(clock.now()))
        atomic_write_text(path, json.dumps(entry, ensure_ascii=False, indent=2) + "\n")
    return {"id": rs_id, "sources": sources}
