"""Visita limitata di una cartella: un tetto di voci, nessun collegamento seguito, ogni voce
saltata segnalata. La usano `bundle`, `playwright` e `checks`."""
import os
import stat
from collections.abc import Callable
from pathlib import Path

from .links import is_link, is_link_info
from .result import Detail
from .text import clip


def bounded_walk(root: Path, base: Path, *, accept: Callable[[str], bool], max_entries: int,
                 skipped: list[Detail], skip_dir: Callable[[str], bool] = lambda n: False
                 ) -> tuple[list[tuple[Path, os.stat_result]], bool]:
    """File regolari sotto `base` il cui nome passa `accept`, in ordine di nome, col loro
    `lstat`; e `True` se la visita si e fermata oltre `max_entries` voci (contano cartelle e
    file, anche quelli non accettati). Una cartella con `skip_dir` conta ma non si visita e non
    si segnala. Collegamenti, voci illeggibili e file non regolari -> `FILE_SKIPPED` in
    `skipped` (si usa solo `append`), con `where` relativo a `root`."""
    found: list[tuple[Path, os.stat_result]] = []
    seen = 0

    def skip(message: str, where: str) -> None:
        skipped.append(Detail("FILE_SKIPPED", "warning", message, clip(where)))

    def rel(path: Path) -> str:
        return path.relative_to(root).as_posix()

    def unreadable(exc: OSError) -> None:
        name = exc.filename if isinstance(exc.filename, str) else str(base)
        try:
            where = rel(Path(os.path.normpath(name)))
        except ValueError:
            where = name
        skip("Cartella illeggibile", where)

    for current, dirs, files in os.walk(base, onerror=unreadable, followlinks=False):
        cur = Path(current)
        keep = []
        for name in sorted(dirs):
            seen += 1
            if seen > max_entries:
                return found, True
            if skip_dir(name):
                continue
            if is_link(cur / name):
                skip("Collegamento non seguito", rel(cur / name))
                continue
            keep.append(name)
        dirs[:] = keep
        for name in sorted(files):
            seen += 1
            if seen > max_entries:
                return found, True
            if not accept(name):
                continue
            path = cur / name
            try:
                info = os.lstat(path)
            except OSError:
                skip("File illeggibile", rel(path))
                continue
            if is_link_info(info):
                skip("Collegamento non seguito", rel(path))
            elif not stat.S_ISREG(info.st_mode):  # una FIFO bloccherebbe la lettura
                skip("Non e un file regolare", rel(path))
            else:
                found.append((path, info))
    return found, False
