"""Completezza di una fonte: pagine, fogli o slide vuoti da leggere con OCR o visione (decisione F8)."""
import re
from pathlib import Path

from avt import sources
from avt.errors import AvtError
from avt.result import Detail

MIN_CHARS = 20
_SECTION_RE = re.compile(r"## (Pagina \d+|Slide \d+|Foglio .+)\Z")
_SEPARATOR_RE = re.compile(r"\|(?:\s*:?-+:?\s*\|)+\Z")


def _sections(body: str) -> list[tuple[str, str]]:
    """(etichetta, testo senza ancore e titolo) di ogni pagina, foglio o slide del corpo."""
    found: list[tuple[str, list[str]]] = []
    for line in body.split("\n"):
        m = _SECTION_RE.match(line)
        if m:
            found.append((m.group(1), []))
        elif found and not sources.ANCHOR_LINE_RE.match(line):
            found[-1][1].append(line)
    return [(label, _section_text(label, lines)) for label, lines in found]


def _section_text(label: str, lines: list[str]) -> str:
    if not label.startswith("Foglio "):
        return "\n".join(lines)
    cells: list[str] = []  # di un foglio contano i soli valori delle celle, non l'impalcatura della tabella
    for line in lines[1:] if lines[:1] and lines[0].startswith("| Riga |") else lines:
        text = line.strip()
        if not text or _SEPARATOR_RE.match(text):
            continue
        if text.startswith("|") and text.endswith("|"):
            parts = re.split(r"(?<!\\)\|", text[1:-1])
            cells.extend(parts[1:])  # la prima colonna è il numero di riga
        else:
            cells.append(text)
    return "\n".join(cells)


def _is_empty(text: str) -> bool:
    return len(re.sub(r"\s+", "", text)) < MIN_CHARS


def _covered(label: str, marks) -> bool:
    """Vero se un'etichetta compare tra `ocr_pages` o `vision_pages` (numeri o nomi di foglio)."""
    for mark in marks if isinstance(marks, list) else []:
        if isinstance(mark, bool):
            continue
        text = str(mark).strip()
        if text.isdigit():
            if label in (f"Pagina {int(text)}", f"Slide {int(text)}"):
                return True
        elif label == text or label == f"Foglio {text}":
            return True
    return False


def _count(meta: dict, field: str, src_id: str) -> int:
    """Contatore intero >= 0 del frontmatter; altrimenti la fonte è corrotta (R16: `error`)."""
    value = meta.get(field)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise AvtError("STATE_CORRUPT",
                       f"{src_id}: {field} mancante o non valido ({value!r})")
    return value


def check(root: Path, src_id: str) -> tuple[dict, list[Detail]]:
    """Dizionario di F8 e rilievi per la fonte; `SOURCE_NOT_FOUND` se non esiste."""
    found = sources.read_source(root, src_id)
    if found is None:
        raise AvtError("SOURCE_NOT_FOUND", f"Fonte inesistente: {src_id}", "fail")
    meta, body = found
    ocr, vision = meta.get("ocr_pages") or [], meta.get("vision_pages") or []
    sections = _sections(body)
    empty = [label for label, text in sections if _is_empty(text)]
    needs = [label for label in empty if not _covered(label, ocr) and not _covered(label, vision)]
    stats = {
        "pages_total": _count(meta, "pages_total", src_id),
        "pages_extracted": _count(meta, "pages_extracted", src_id),
        "empty_ratio": round(len(empty) / len(sections), 4) if sections else 0.0,
        "needs_ocr_or_vision": needs,
    }
    details: list[Detail] = []
    if meta.get("status") == "unreadable":
        reason = meta.get("unreadable_reason") or "motivo non indicato"
        details.append(Detail("INCOMPLETE", "error", f"Fonte illeggibile: {reason}", src_id))
        return stats, details
    shortfall = stats["pages_total"] - stats["pages_extracted"]
    marked = len({str(m) for m in list(ocr) + list(vision)}) if isinstance(ocr, list) and isinstance(
        vision, list) else 0
    if shortfall > 0 and marked < shortfall:  # le pagine marcate per OCR o visione coprono le mancanti
        details.append(Detail(
            "INCOMPLETE", "error",
            f"Estratte {stats['pages_extracted']} unità su {stats['pages_total']}", src_id))
    if needs:
        details.append(Detail(
            "INCOMPLETE", "error",
            f"Unità vuote da leggere con OCR o visione: {', '.join(needs)}", src_id))
    return stats, details
