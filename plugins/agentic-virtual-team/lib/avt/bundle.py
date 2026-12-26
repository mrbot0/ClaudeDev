"""Peso del bundle (K14): somma delle dimensioni gzip dei file `.js`, `.mjs`, `.css` di una
cartella di build dentro la radice, confrontata con un limite in KB.

Scansione limitata: `avt.walk` senza seguire collegamenti, al massimo `MAX_WALK_FILES` voci,
ogni file compresso a blocchi di `CHUNK_BYTES` senza tenerlo in memoria, al massimo
`MAX_TOTAL_BYTES` letti in tutto (contati i byte letti davvero)."""

import math
import zlib
from pathlib import Path

from avt import config, inputs, scheduler
from avt.errors import AvtError
from avt.result import Detail
from avt.text import cap_details, clip
from avt.walk import bounded_walk

EXTENSIONS = (".js", ".mjs", ".css")  # K14
MAX_WALK_FILES = 10_000  # voci (file e cartelle) visitate sotto la cartella di build
MAX_TOTAL_BYTES = 200 * 1024 * 1024  # byte letti in tutto
CHUNK_BYTES = 64 * 1024
MAX_LISTED_FILES = 50  # file nell'uscita
MAX_HEAVIEST = 10  # file citati nel rilievo BUNDLE_TOO_LARGE
MAX_LIMIT_KB = 1_000_000  # oltre (circa 1 GB) il limite non ha senso
PARAMETER = "frontend.bundle_max_kb"
_GZIP_WBITS = 16 + zlib.MAX_WBITS  # formato gzip, intestazione minima


# ---------------------------------------------------------------- argomenti

def _valid_limit(value) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value) and 0 < value <= MAX_LIMIT_KB)


def limit(root: Path, limit_kb: float | None) -> float:
    """`limit_kb` controllato, o il parametro `frontend.bundle_max_kb`."""
    if limit_kb is None:
        value = config.load_parameters(root, scheduler.profile(root)).get(PARAMETER)
        if not _valid_limit(value):
            raise AvtError("PARAMETER_INVALID", f"{PARAMETER} deve essere un numero in "
                           f"(0, {MAX_LIMIT_KB}], non {clip(value)}")
        return float(value)
    if not _valid_limit(limit_kb):
        raise AvtError("ARGS_INVALID", f"--limit-kb deve essere un numero in "
                       f"(0, {MAX_LIMIT_KB}], non {clip(limit_kb)}")
    return float(limit_kb)


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() if path != root else "."


# ---------------------------------------------------------------- scansione

def _bundle_files(root: Path, base: Path, details: list[Detail]) -> list[Path]:
    """File contati sotto `base`, senza seguire collegamenti, entro `MAX_WALK_FILES` voci."""
    found, truncated = bounded_walk(root, base, max_entries=MAX_WALK_FILES, skipped=details,
                                    accept=lambda name: name.lower().endswith(EXTENSIONS))
    if truncated:
        raise AvtError("INPUT_TOO_LARGE",
                       f"Oltre {MAX_WALK_FILES} voci sotto {clip(_rel(root, base))}: "
                       "indica la cartella di build precisa", status="fail")
    return [path for path, _ in found]


def _read_chunks(path: Path, budget: int):
    """Blocchi del file, al massimo `budget + 1` byte in tutto (uno in piu per accorgersi
    di aver superato il budget)."""
    with open(path, "rb") as f:
        left = budget + 1
        while left > 0:
            data = f.read(min(CHUNK_BYTES, left))
            if not data:
                return
            left -= len(data)
            yield data


def _gzip_size(path: Path, budget: int) -> tuple[int, int]:
    """(byte gzip a livello 9, byte letti); OSError se il file e illeggibile."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, _GZIP_WBITS)
    size = read = 0
    for data in _read_chunks(path, budget):
        read += len(data)
        if read > budget:
            break
        size += len(compressor.compress(data))
    size += len(compressor.flush())
    return size, read


def _kb(size: int) -> float:
    return round(size / 1024, 2)


def measure(root: Path, arg: str, limit_kb: float | None) -> tuple[dict, list[Detail]]:
    """K14: peso gzip dei file del bundle sotto `arg` rispetto a `limit_kb` (None: il
    parametro `frontend.bundle_max_kb`). Uscita `{"total_kb", "limit_kb", "files",
    "files_total"}`; `files_total == 0` -> `NO_BUNDLE_FILES` (lo script da `not_run`)."""
    limit_value = limit(Path(root), limit_kb)
    root, base = inputs.resolve(root, arg, kind="dir", label="Cartella di build",
                                missing_code="BUILD_NOT_FOUND")
    details: list[Detail] = []
    sizes: list[tuple[int, str]] = []
    total_read = total = 0
    for path in _bundle_files(root, base, details):
        where = clip(_rel(root, path))
        budget = MAX_TOTAL_BYTES - total_read
        try:
            size, read = _gzip_size(path, budget)
        except OSError:
            details.append(Detail("FILE_SKIPPED", "warning", "File illeggibile", where))
            continue
        total_read += read  # i byte letti davvero, non la dimensione dichiarata
        if total_read > MAX_TOTAL_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"Oltre {MAX_TOTAL_BYTES} byte letti sotto {clip(arg)}: indica la "
                           "cartella di build precisa", status="fail")
        total += size
        sizes.append((size, where))
    sizes.sort(key=lambda item: (-item[0], item[1]))
    rel_base = clip(_rel(root, base))
    extra = {
        "total_kb": _kb(total),
        "limit_kb": limit_value,
        "files": [{"path": p, "gzip_kb": _kb(s)} for s, p in sizes[:MAX_LISTED_FILES]],
        "files_total": len(sizes),
    }
    if not sizes:
        names = ", ".join(EXTENSIONS)
        details.insert(0, Detail("NO_BUNDLE_FILES", "warning",
                                 f"Nessun file {names} letto sotto {rel_base}", rel_base))
    elif total > limit_value * 1024:
        heaviest = ", ".join(f"{p} ({_kb(s)} KB)" for s, p in sizes[:MAX_HEAVIEST])
        details.insert(0, Detail("BUNDLE_TOO_LARGE", "error",
                                 clip(f"Bundle di {_kb(total)} KB gzip oltre il limite di "
                                      f"{limit_value} KB; i piu pesanti: {heaviest}", 2000),
                                 rel_base))
    return extra, cap_details(details)
