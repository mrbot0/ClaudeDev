"""Argomenti-file degli script: un solo controllo del percorso e una sola lettura limitata
(decisione L1 del piano 1C-5).

`resolve` accetta un percorso relativo alla radice o assoluto, sempre dentro la radice
(sentenza S17: fuori -> `INPUT_OUTSIDE_ROOT`), senza collegamenti in nessun segmento e del tipo
chiesto (`kind`): file regolare o cartella. `read_text` legge al massimo `MAX_INPUT_BYTES`
byte del file: oltre il tetto non si legge, senza fidarsi di `stat`. Ogni errore e `fail`."""

import os
import stat
from pathlib import Path

from avt.errors import AvtError
from avt.links import is_link
from avt.requirements import MAX_INPUT_BYTES
from avt.text import clip

KINDS = ("file", "dir")
_INVALID_NAME = 123  # ERROR_INVALID_NAME di Windows: un nome che non puo esistere


def resolve(root: Path, arg: str, *, kind: str, label: str,
            missing_code: str) -> tuple[Path, Path]:
    """(radice, percorso) di un argomento. La radice ritornata e quella risolta se il percorso
    sta dentro la radice solo dopo aver risolto i collegamenti (radice data per un
    collegamento alla cartella vera)."""
    if kind not in KINDS:
        raise ValueError(f"kind deve essere uno di {KINDS}, non {kind!r}")
    root = Path(os.path.normpath(Path(root)))
    candidate = Path(arg)
    if not candidate.is_absolute():
        candidate = root / candidate
    candidate = Path(os.path.normpath(candidate))
    if not candidate.is_relative_to(root):
        try:
            resolved, root_resolved = candidate.resolve(strict=False), root.resolve()
            inside = resolved.is_relative_to(root_resolved)
        except (OSError, RuntimeError, ValueError):  # ciclo di collegamenti, byte nullo
            inside = False
        if not inside:
            raise AvtError("INPUT_OUTSIDE_ROOT",
                           f"{label}: il percorso deve stare dentro la radice: {clip(arg)}",
                           status="fail")
        candidate, root = resolved, root_resolved
    cur = root
    try:
        for part in candidate.relative_to(root).parts:
            cur = cur / part
            if is_link(cur):
                raise AvtError("INPUT_UNREADABLE",
                               f"{label} non puo essere un collegamento: {clip(arg)}",
                               status="fail")
        mode = os.lstat(candidate).st_mode
    except (OSError, ValueError) as exc:  # ValueError: byte nullo nel nome
        if (isinstance(exc, (FileNotFoundError, NotADirectoryError, ValueError))
                or getattr(exc, "winerror", None) == _INVALID_NAME):
            raise AvtError(missing_code, f"{label} non trovato: {clip(arg)}",
                           status="fail") from exc
        raise AvtError("INPUT_UNREADABLE", f"{label} illeggibile: {clip(arg)} ({exc.strerror})",
                       status="fail") from exc
    if kind == "file" and not stat.S_ISREG(mode):
        raise AvtError("INPUT_UNREADABLE", f"{label} non e un file regolare: {clip(arg)}",
                       status="fail")
    if kind == "dir" and not stat.S_ISDIR(mode):
        raise AvtError(missing_code, f"{label} non trovato: {clip(arg)}", status="fail")
    return root, candidate


def read_text(root: Path, arg: str, *, label: str, missing_code: str,
              errors: str = "replace") -> tuple[Path, str]:
    """(percorso, testo) di un file argomento: `resolve(kind="file")`, poi al massimo
    `MAX_INPUT_BYTES` byte in `utf-8-sig`. Con `errors="strict"` un testo non UTF-8 e
    `INPUT_UNREADABLE`."""
    _, path = resolve(root, arg, kind="file", label=label, missing_code=missing_code)
    limit = MAX_INPUT_BYTES
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"{label} illeggibile: {clip(arg)} ({exc.strerror})",
                       status="fail") from exc
    if len(data) > limit:
        raise AvtError("INPUT_TOO_LARGE", f"{label} supera {limit} byte: non viene letto",
                       status="fail")
    try:
        return path, data.decode("utf-8-sig", errors=errors)
    except UnicodeDecodeError as exc:
        raise AvtError("INPUT_UNREADABLE", f"{label} non e testo UTF-8: {clip(arg)}",
                       status="fail") from exc
