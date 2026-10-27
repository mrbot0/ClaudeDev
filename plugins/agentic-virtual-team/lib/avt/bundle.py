"""Peso del bundle (K14): somma delle dimensioni gzip dei file `.js`, `.mjs`, `.css` di una
cartella di build dentro la radice, confrontata con un limite in KB.

Scansione limitata: `os.walk` senza seguire collegamenti, al massimo `MAX_WALK_FILES` voci,
ogni file compresso a blocchi di `CHUNK_BYTES` senza tenerlo in memoria, al massimo
`MAX_TOTAL_BYTES` letti in tutto (contati i byte letti davvero)."""

import math
import os
import stat
import zlib
from pathlib import Path

from avt import config, scheduler
from avt.errors import AvtError
from avt.links import is_link, is_link_info
from avt.result import Detail
from avt.text import cap_details, clip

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


def _resolve(root: Path, arg: str) -> tuple[Path, Path]:
    """(radice, cartella di build): dentro la radice, nessun segmento collegamento."""
    root = Path(os.path.normpath(Path(root)))
    candidate = Path(arg)
    if not candidate.is_absolute():
        candidate = root / candidate
    candidate = Path(os.path.normpath(candidate))
    if not candidate.is_relative_to(root):
        resolved = candidate.resolve(strict=False)
        root_resolved = root.resolve()
        if not resolved.is_relative_to(root_resolved):
            raise AvtError("INPUT_OUTSIDE_ROOT", "La cartella di build deve stare dentro la "
                           f"radice: {clip(arg)}", status="fail")
        candidate, root = resolved, root_resolved
    cur = root
    for part in candidate.relative_to(root).parts:
        cur = cur / part
        if is_link(cur):
            raise AvtError("INPUT_UNREADABLE", "La cartella di build non puo essere un "
                           f"collegamento: {clip(arg)}", status="fail")
    if not candidate.is_dir():
        raise AvtError("BUILD_NOT_FOUND", f"Cartella di build non trovata: {clip(arg)}",
                       status="fail")
    return root, candidate


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() if path != root else "."


# ---------------------------------------------------------------- scansione

def _bundle_files(root: Path, base: Path, details: list[Detail]) -> list[Path]:
    """File contati sotto `base`, senza seguire collegamenti, entro `MAX_WALK_FILES` voci."""
    found: list[Path] = []
    seen = 0

    def count() -> None:
        nonlocal seen
        seen += 1
        if seen > MAX_WALK_FILES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"Oltre {MAX_WALK_FILES} voci sotto {clip(_rel(root, base))}: "
                           "indica la cartella di build precisa", status="fail")

    def unreadable(exc: OSError) -> None:
        name = exc.filename if isinstance(exc.filename, str) else str(base)
        try:
            where = _rel(root, Path(os.path.normpath(name)))
        except ValueError:
            where = name
        details.append(Detail("FILE_SKIPPED", "warning", "Cartella illeggibile", clip(where)))

    for current, dirs, files in os.walk(base, onerror=unreadable, followlinks=False):
        cur = Path(current)
        keep = []
        for name in sorted(dirs):
            count()
            if is_link(cur / name):
                details.append(Detail("FILE_SKIPPED", "warning", "Collegamento non seguito",
                                      clip(_rel(root, cur / name))))
                continue
            keep.append(name)
        dirs[:] = keep
        for name in sorted(files):
            count()
            if not name.lower().endswith(EXTENSIONS):
                continue
            path = cur / name
            try:
                info = os.lstat(path)
            except OSError:
                details.append(Detail("FILE_SKIPPED", "warning", "File illeggibile",
                                      clip(_rel(root, path))))
                continue
            if is_link_info(info):
                details.append(Detail("FILE_SKIPPED", "warning", "Collegamento non seguito",
                                      clip(_rel(root, path))))
                continue
            if not stat.S_ISREG(info.st_mode):  # una FIFO bloccherebbe la lettura
                details.append(Detail("FILE_SKIPPED", "warning", "Non e un file regolare",
                                      clip(_rel(root, path))))
                continue
            found.append(path)
    return found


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
    root, base = _resolve(Path(root), arg)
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
