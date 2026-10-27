"""Guardrail contro l'over-engineering (K10) e note di induzione dei report (K9).

Le espressioni regolari girano su una riga alla volta, tagliata a `MAX_LINE` caratteri: una
dichiarazione di classe o un'etichetta stanno nei primi caratteri, e il costo resta lineare
anche con una riga di 5 MB."""

import os
import re
import unicodedata
from pathlib import Path

from avt import diffs
from avt.errors import AvtError
from avt.links import is_link
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import MAX_DETAILS, cap_details, clip

MAX_LINE = 4000
MAX_NAMES = 50

_DECL = re.compile(
    r"^\s*((?:(?:export|default|declare|public|private|protected|internal|static|final|sealed|"
    r"partial|abstract|data|open)\s+)*)(class|interface)\s+([A-Za-z_]\w*)(.*)$", re.DOTALL)
_BASES = re.compile(r"\b(?:ABC|Protocol)\b")
_HERITAGE = re.compile(r"\b(?:extends|implements)\b([^{]*)")


def _base_list(rest: str) -> str:
    """Solo l'elenco delle basi: `(A, B)` in Python, il dopo `extends`/`implements` altrove;
    mai un commento in coda."""
    for marker in ("#", "//"):
        rest = rest.split(marker, 1)[0]
    rest = rest.lstrip()
    if rest.startswith("("):
        return rest[1:].split(")", 1)[0]
    match = _HERITAGE.search(rest)
    return match.group(1) if match else ""
_ABSTRACT_SUFFIX = ("Base", "Abstract", "Interface", "Factory", "Strategy", "Provider",
                    "Manager", "Adapter")
_CACHE = re.compile(r"\b(?:lru_cache|memo(?:ize|ise|ized|ization)?)\b|@(?:functools\.)?cache\b",
                    re.IGNORECASE)
STDLIB_ALTERNATIVES = {
    "LinkedList": "collections.deque",
    "Stack": "list o collections.deque",
    "Queue": "collections.deque o queue.Queue",
    "Deque": "collections.deque",
    "PriorityQueue": "heapq",
    "Heap": "heapq",
    "LRUCache": "functools.lru_cache",
    "OrderedSet": "dict (mantiene l'ordine di inserimento)",
    "Counter": "collections.Counter",
}


def read_input(root: Path, arg: str, label: str, missing_code: str) -> str:
    """Testo di un file di input, relativo alla radice o assoluto, sempre dentro la radice
    (sentenza S17: fuori -> `INPUT_OUTSIDE_ROOT` `fail`) e senza collegamenti in nessun tratto
    (`INPUT_UNREADABLE`). Oltre `MAX_INPUT_BYTES` non si legge (INPUT_TOO_LARGE)."""
    root = Path(os.path.normpath(Path(root)))
    path = Path(arg)
    candidate = Path(os.path.normpath(path if path.is_absolute() else root / path))
    if not candidate.is_relative_to(root):
        # la radice puo essere data per un percorso diverso dallo stesso posto (collegamento)
        resolved, root_resolved = candidate.resolve(strict=False), root.resolve()
        if not resolved.is_relative_to(root_resolved):
            raise AvtError("INPUT_OUTSIDE_ROOT",
                           f"{label}: il file deve stare dentro la radice del progetto: "
                           f"{clip(arg)}", status="fail")
        candidate, root = resolved, root_resolved
    cur = root
    for part in candidate.relative_to(root).parts:
        cur = cur / part
        if is_link(cur):
            raise AvtError("INPUT_UNREADABLE",
                           f"{label} non puo essere un collegamento: {clip(arg)}",
                           status="fail")
    if not candidate.is_file():
        raise AvtError(missing_code, f"{label} non trovato: {clip(arg)}", status="fail")
    try:
        if candidate.stat().st_size > MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"{label} supera {MAX_INPUT_BYTES} byte: non viene letto",
                           status="fail")
        return candidate.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"{label} illeggibile: {clip(arg)} ({exc.strerror})",
                       status="fail") from exc


def _number(params: dict, key: str, integer: bool) -> float:
    value = params.get(key)
    ok = isinstance(value, int) if integer else isinstance(value, (int, float))
    if isinstance(value, bool) or not ok or value < 0:
        kind = "un intero" if integer else "un numero"
        raise AvtError("PARAMETER_INVALID", f"{key} deve essere {kind} >= 0, non {clip(value)}")
    return value


def check_diff(text: str, expected_n: int | None, params: dict) -> tuple[dict, list[Detail]]:
    """Guardrail sulle righe aggiunte di un diff o di un pacchetto di revisione (K10)."""
    max_abstractions = _number(params, "guardrails.max_new_abstractions", True)
    small_n = _number(params, "guardrails.small_n_threshold", False)
    min_speedup = _number(params, "guardrails.min_speedup_percent", False)
    changes = [c for c in diffs.parse(text) if not c.binary]
    added = sum(len(c.added) for c in changes)
    removed = sum(len(c.removed) for c in changes)
    abstraction_total = custom_total = 0
    abstractions: list[tuple[str, str]] = []  # solo i primi MAX_NAMES
    # solo i primi MAX_DETAILS - 3: con TOO_MANY_ABSTRACTIONS, DETAILS_TRUNCATED e
    # LOW_GAIN_HIGH_COST restano sotto il tetto di cap_details (un solo DETAILS_TRUNCATED)
    customs: list[tuple[str, str]] = []
    max_customs = MAX_DETAILS - 3
    first_cache: str | None = None
    for change in changes:
        cached = False
        for line in change.added:
            line = line[:MAX_LINE]
            if not cached and _CACHE.search(line):
                cached = True
                if first_cache is None:
                    first_cache = change.path
            match = _DECL.match(line)
            if not match:
                continue
            modifiers, kind, name, rest = match.groups()
            if (kind == "interface" or "abstract" in modifiers.split()
                    or name.endswith(_ABSTRACT_SUFFIX) or _BASES.search(_base_list(rest))):
                abstraction_total += 1
                if len(abstractions) < MAX_NAMES:
                    abstractions.append((name, change.path))
            if kind == "class" and name in STDLIB_ALTERNATIVES:
                custom_total += 1
                if len(customs) < max_customs:
                    customs.append((name, change.path))
    details: list[Detail] = []
    if abstraction_total > max_abstractions:
        names = ", ".join(clip(n, 60) for n, _ in abstractions[:10])
        details.append(Detail(
            "TOO_MANY_ABSTRACTIONS", "error",
            f"{abstraction_total} nuove astrazioni (massimo {max_abstractions:g}): {names}",
            clip(abstractions[0][1])))
    for name, path in customs:
        details.append(Detail(
            "CUSTOM_STRUCTURE_STDLIB_AVAILABLE", "warning",
            f"Struttura propria {clip(name, 60)}: usa {STDLIB_ALTERNATIVES[name]}", clip(path)))
    if custom_total > len(customs):
        details.append(Detail("DETAILS_TRUNCATED", "warning",
                              f"Mostrate {len(customs)} strutture proprie su {custom_total}"))
    if (expected_n is not None and expected_n < small_n and (first_cache or custom_total)
            and added >= 2 * removed):
        details.append(Detail(
            "LOW_GAIN_HIGH_COST", "error",
            f"N atteso {expected_n} sotto {small_n:g}: cache o struttura propria con {added} "
            f"righe aggiunte e {removed} tolte, guadagno non dimostrato (servirebbe almeno "
            f"{min_speedup:g}%)", clip(first_cache or customs[0][1])))
    extra = {"abstractions": abstraction_total, "custom_structures": custom_total,
             "added_lines": added, "removed_lines": removed,
             "abstraction_names": [{"name": clip(n, 60), "file": clip(p)}
                                   for n, p in abstractions]}
    return extra, cap_details(details)


# ---------------------------------------------------------------- induzione (K9)

_HEADINGS = {"induzione", "metodo di induzione"}
_HEADING = re.compile(r"^(#{2,6})[ \t]+(.*)$")
_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
_LABEL = re.compile(r"^[ \t>*_`\-]{0,12}(?:\d{1,3}[.)][ \t]+)?[*_`]{0,2}"
                    r"(Invariante|Caso base|Passo|Complessit[àa])[*_`]{0,2}[ \t]*"
                    r":[*_`]{0,2}(.*)$", re.IGNORECASE)
_BIG_O = re.compile(r"\bO\((?:[^()\n]|\([^()\n]{0,100}\)){1,100}\)")
_LABEL_KEYS = {"invariante": "Invariante", "caso base": "Caso base", "passo": "Passo",
               "complessità": "Complessità", "complessita": "Complessità"}


def _induction_lines(text: str) -> tuple[list[str], bool]:
    """Righe delle sezioni `## Induzione` / `## Metodo di induzione` (anche `###`) e se ce n'e
    almeno una. I titoli dentro un blocco di codice recintato non contano."""
    lines: list[str] = []
    inside = found = in_fence = False
    level = 0
    for raw in unicodedata.normalize("NFC", text).split("\n"):
        line = raw.rstrip("\r")[:MAX_LINE]
        if _FENCE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else _HEADING.match(line)
        if heading:
            depth = len(heading.group(1))
            title = heading.group(2).strip().rstrip("#").strip().lower()
            if title in _HEADINGS and depth <= 3:
                inside, level = True, depth
                found = True
            elif inside and depth <= level:
                inside = False
        elif inside:
            lines.append(line)
    return lines, found


def check_induction(text: str) -> list[Detail]:
    """Etichette `Invariante`, `Caso base`, `Passo`, `Complessità` nella sezione Induzione (K9)."""
    lines, found = _induction_lines(text)
    values: dict[str, list[str]] = {}
    labelled: set[str] = set()
    for index, line in enumerate(lines):
        match = _LABEL.match(line)
        if not match:
            continue
        label, value = _LABEL_KEYS[match.group(1).lower()], match.group(2).strip()
        labelled.add(label)
        if not value:  # il testo puo stare sulla prima riga non vuota dopo
            for follow in lines[index + 1:]:
                if follow.strip():
                    if not _LABEL.match(follow):
                        value = follow.strip()
                    break
        if value:
            values.setdefault(label, []).append(value)
    details: list[Detail] = []
    missing = [name for name in ("Invariante", "Caso base", "Passo") if name not in values]
    if missing:
        prefix = "Mancano nella sezione Induzione" if found else "Sezione Induzione assente: mancano"
        details.append(Detail("INVARIANT_MISSING", "error", f"{prefix}: " + ", ".join(missing)))
    if not any(_BIG_O.search(v) for v in values.get("Complessità", [])):
        if not found:
            reason = "sezione Induzione assente"
        elif "Complessità" not in labelled:
            reason = "etichetta `Complessità:` assente"
        elif "Complessità" not in values:
            reason = "etichetta `Complessità:` senza testo"
        else:
            reason = "nessuna notazione O(...)"
        details.append(Detail("COMPLEXITY_MISSING", "error", f"Complessità mancante: {reason}"))
    return details
