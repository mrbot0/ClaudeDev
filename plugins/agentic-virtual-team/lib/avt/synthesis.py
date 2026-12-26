"""Controlli dei pacchetti di sintesi: citazioni, numeri, candidati di contraddizione (decisione F9)."""
import html
import re
from pathlib import Path

from avt import sources
from avt.errors import AvtError
from avt.result import Detail

_HEADING_RE = re.compile(r"(#{1,6})\s+(.*?)\s*#*\s*\Z")
_TABLE_SEP_RE = re.compile(r"\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*\Z")
_FENCE_RE = re.compile(r"\s*(```|~~~)")
_ID_RE = re.compile(r"\b[A-Z]+-\d+\b")
_ANCHOR_TAG_RE = re.compile(r'<a id="[^"]*"></a>')
_NUMBER_RE = re.compile(r"(?<!\w)\d+(?:(?:[.,]| (?=\d{3}(?!\d)))\d+)*%?")
_KV_RE = re.compile(r"\s*(?:[-*+]\s+)?([^:|\n]{2,60}):\s*(\S.*?)\s*\Z")
_OPEN_QUESTIONS = "domande aperte"


def _split_pack(text: str) -> tuple[str, int]:
    """(corpo, righe di frontmatter): un pacchetto senza frontmatter vale per intero."""
    text = text.removeprefix(chr(0xFEFF))
    lines = text.split("\n")
    if lines and lines[0].rstrip() == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip() == "---":
                return "\n".join(lines[i + 1:]), i + 1
    return text, 0


def _read_pack(root: Path, pack: Path) -> tuple[str, int, str]:
    path = Path(pack)
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        raise AvtError("PACK_NOT_FOUND", f"Il pacchetto non esiste: {pack}", "fail")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AvtError("PACK_NOT_FOUND", f"Il pacchetto non è leggibile: {pack} ({exc})", "fail") from None
    body, offset = _split_pack(text)
    return body, offset, str(pack)


def claims(body: str) -> list[tuple[int, str]]:
    """Affermazioni del corpo come `(numero di riga da 1, testo)` (F9).

    Non lo sono: righe vuote, titoli, righe di separazione di tabella, righe di codice
    recintato e righe dentro la sezione `## Domande aperte`.
    """
    out: list[tuple[int, str]] = []
    in_code = False
    in_open_questions = False
    for n, line in enumerate(body.split("\n"), 1):
        if _FENCE_RE.match(line):
            in_code = not in_code
            continue
        if in_code or not line.strip():
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            if len(heading.group(1)) <= 2:
                in_open_questions = (len(heading.group(1)) == 2
                                     and heading.group(2).strip().lower() == _OPEN_QUESTIONS)
            continue
        if in_open_questions or _TABLE_SEP_RE.match(line):
            continue
        out.append((n, line))
    return out


def digits(number: str) -> str:
    """Sole cifre di un numero: `1.250,50` e `1250.50` coincidono."""
    return "".join(ch for ch in number if ch.isdigit())


def numbers(line: str) -> list[str]:
    """Numeri della riga nella forma originale (almeno 2 cifre); esclusi ID, ancore e citazioni."""
    text = sources.CITATION_RE.sub(" ", line)
    text = _ANCHOR_TAG_RE.sub(" ", text)
    text = _ID_RE.sub(" ", text)
    return [m.group(0) for m in _NUMBER_RE.finditer(text) if len(digits(m.group(0))) >= 2]


def _digit_set(text: str) -> set[str]:
    return {digits(n) for n in numbers(text)}


class _Sources:
    """Fonti lette una sola volta per controllo: ID → (frontmatter, corpo, ancore) o None."""

    def __init__(self, root: Path):
        self.root = root
        self._cache: dict[str, tuple | None] = {}

    def get(self, src_id: str):
        if src_id not in self._cache:
            read = sources.read_source(self.root, src_id)
            self._cache[src_id] = None if read is None else (read[0], read[1], sources.anchors(read[1]))
        return self._cache[src_id]


def check_citations(root: Path, pack: Path) -> list[Detail]:
    """CLAIM_WITHOUT_CITATION, CITATION_NOT_FOUND, CITATION_SUPERSEDED (F9)."""
    body, offset, label = _read_pack(root, pack)
    cache = _Sources(root)
    details: list[Detail] = []
    for n, line in claims(body):
        where = f"{label}:{n + offset}"
        cites = sources.parse_citations(line)
        if not cites:
            details.append(Detail("CLAIM_WITHOUT_CITATION", "error",
                                  f"Affermazione senza citazione: {line.strip()[:80]}", where))
            continue
        for src_id, anchor in cites:
            if src_id == sources.UNRECOGNIZED:
                details.append(Detail(
                    "CITATION_NOT_FOUND", "error",
                    f"Citazione non valida (forma ammessa: [S:SRC-nnnn ancora]): [S:{anchor}]", where))
                continue
            found = cache.get(src_id)
            if found is None:
                details.append(Detail("CITATION_NOT_FOUND", "error", f"Fonte inesistente: {src_id}", where))
                continue
            meta, _, anchor_map = found
            if anchor not in anchor_map:
                details.append(Detail("CITATION_NOT_FOUND", "error",
                                      f"Ancora inesistente in {src_id}: {anchor}", where))
            if meta.get("status") == "superseded":
                details.append(Detail("CITATION_SUPERSEDED", "warning",
                                      f"Fonte sostituita da una versione più recente: {src_id}", where))
    return details


def check_numbers(root: Path, pack: Path) -> list[Detail]:
    """NUMBER_NOT_IN_SOURCE e NUMBER_MISMATCH (F9); le citazioni errate le segnala `check_citations`."""
    body, offset, label = _read_pack(root, pack)
    cache = _Sources(root)
    details: list[Detail] = []
    for n, line in claims(body):
        nums = numbers(line)
        if not nums:
            continue
        cited = []
        for src_id, anchor in sources.parse_citations(line):
            found = cache.get(src_id) if src_id != sources.UNRECOGNIZED else None
            if found is not None and anchor in found[2]:
                start, end = found[2][anchor]
                cited.append((src_id, found[1], "\n".join(found[1].split("\n")[start:end])))
        if not cited:
            details.append(Detail("NUMBER_UNVERIFIED", "error",
                                  "numero non verificabile: citazione assente o non risolvibile",
                                  f"{label}:{n + offset}"))
            continue
        in_anchor = set().union(*(_digit_set(text) for _, _, text in cited))
        in_source = set().union(*(_digit_set(full) for _, full, _ in cited))
        names = ", ".join(sorted({s for s, _, _ in cited}))
        where = f"{label}:{n + offset}"
        seen: set[str] = set()
        for number in nums:
            key = digits(number)
            if key in in_anchor or key in seen:
                continue
            seen.add(key)
            if key in in_source:
                details.append(Detail(
                    "NUMBER_MISMATCH", "error",
                    f"Il numero {number} non è nell'ancora citata ma compare altrove in {names}", where))
            else:
                details.append(Detail("NUMBER_NOT_IN_SOURCE", "error",
                                      f"Il numero {number} non compare in {names}", where))
    return details


def _norm_key(key: str) -> str:
    return re.sub(r"\s+", " ", key.strip().strip("*_`").lower()).rstrip(" .:;,!?")


def _norm_value(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().strip("*_`").lower()).rstrip(" .;,!?")


def _pairs(body: str) -> list[tuple[str, str, int]]:
    """Coppie `(chiave, valore, riga da 0)` da `Chiave: valore` e da tabelle di due colonne."""
    out = []
    in_code = False
    for i, line in enumerate(body.split("\n")):
        if _FENCE_RE.match(line):
            in_code = not in_code
            continue
        stripped = line.strip()
        if (in_code or not stripped or stripped[0] in "#>" or _ANCHOR_TAG_RE.match(stripped)
                or _TABLE_SEP_RE.match(line)):
            continue
        if stripped.startswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if len(cells) == 2 and 2 <= len(cells[0]) <= 60 and cells[1]:
                out.append((cells[0], cells[1], i))
            continue
        m = _KV_RE.match(line)
        if m and not m.group(2).startswith("//"):
            out.append((m.group(1), m.group(2), i))
    return out


def _anchor_at(anchor_map: dict[str, tuple[int, int]], index: int) -> str | None:
    for name, (start, end) in anchor_map.items():
        if start <= index < end:
            return html.unescape(name)
    return None


def contradiction_candidates(root: Path, src_ids: list[str]) -> list[dict]:
    """Chiavi con valori normalizzati diversi in almeno due fonti (F9)."""
    by_key: dict[str, list[dict]] = {}
    for src_id in src_ids:
        read = sources.read_source(root, src_id)
        if read is None:
            raise AvtError("SOURCE_NOT_FOUND", f"Fonte inesistente: {src_id}", "fail")
        body = read[1]
        anchor_map = sources.anchors(body)
        for key, value, index in _pairs(body):
            nkey = _norm_key(key)
            if not nkey:
                continue
            entries = by_key.setdefault(nkey, [])
            norm = _norm_value(value)
            if any(e["source"] == src_id and e["_norm"] == norm for e in entries):
                continue
            entries.append({"value": value, "source": src_id,
                            "anchor": _anchor_at(anchor_map, index), "_norm": norm})
    out = []
    for nkey, entries in by_key.items():
        if len({e["_norm"] for e in entries}) >= 2 and len({e["source"] for e in entries}) >= 2:
            out.append({"key": nkey, "values": [{k: v for k, v in e.items() if k != "_norm"}
                                                for e in entries]})
    return out
