"""Argomenti-file degli script: un solo controllo del percorso e una sola lettura limitata
(decisione L1 del piano 1C-5, sentenze T1 e T2).

`resolve` accetta un percorso relativo alla radice o assoluto, sempre dentro la radice
(sentenza S17: fuori -> `INPUT_OUTSIDE_ROOT`), senza collegamenti in nessun segmento e del tipo
chiesto (`kind`): file regolare, cartella o uno dei due. `read_text` legge al massimo
`MAX_INPUT_BYTES` byte del file controllato: oltre il tetto non si legge, senza fidarsi di
`stat`. Ogni errore e `fail`.

Limite accettato: chi puo scambiare una cartella intermedia durante il controllo puo gia
modificare i file del progetto; si verifica solo che il file aperto sia quello controllato."""

import os
import stat
from pathlib import Path

from avt.errors import AvtError
from avt.links import is_link
from avt.requirements import MAX_INPUT_BYTES
from avt.text import clip

KINDS = ("file", "dir", "any")
_INVALID_NAME = 123  # ERROR_INVALID_NAME di Windows: un nome che non puo esistere
_OPEN_FLAGS = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
               | getattr(os, "O_BINARY", 0))


def locate(root: Path, arg: str, *, label: str) -> tuple[Path, Path]:
    """(radice, percorso) di un argomento, solo contenimento: il percorso non e ancora
    controllato. La radice ritornata e quella data, o l'antenato del percorso che e la stessa
    cartella con un altro nome (collegamento, nome 8.3); il percorso non si risolve mai, cosi
    i collegamenti sotto la radice restano visibili."""
    root = Path(os.path.abspath(root))
    candidate = Path(os.path.normpath(root / arg))
    # un percorso UNC o di dispositivo farebbe contattare l'host: si rifiuta prima di toccarlo
    remote = (candidate.drive.startswith("\\\\")
              and candidate.drive.lower() != root.drive.lower())
    if not remote:
        if candidate.is_relative_to(root):
            return root, candidate
        for ancestor in (*reversed(candidate.parents), candidate):
            try:
                if os.path.samefile(ancestor, root):
                    return ancestor, candidate
            except (OSError, ValueError):  # assente, illeggibile o byte nullo: non e la radice
                continue
    raise AvtError("INPUT_OUTSIDE_ROOT",
                   f"{label}: il percorso deve stare dentro la radice: {clip(arg)}",
                   status="fail")


def _windows_alias(part: str) -> bool:
    """Un nome che Windows legge come un altro: flusso alternativo, punto o spazio finale."""
    return os.name == "nt" and (":" in part or part.endswith((".", " ")))


def _check(root: Path, arg: str, kind: str, label: str,
           missing_code: str) -> tuple[Path, Path, os.stat_result]:
    if kind not in KINDS:
        raise ValueError(f"kind deve essere uno di {KINDS}, non {kind!r}")
    root, candidate = locate(root, arg, label=label)
    parts = candidate.relative_to(root).parts
    if any(_windows_alias(part) for part in parts):
        raise AvtError("INPUT_UNREADABLE", f"{label}: nome non ammesso: {clip(arg)}",
                       status="fail")
    cur = root
    try:
        for part in parts:
            cur = cur / part
            if is_link(cur):
                raise AvtError("INPUT_UNREADABLE",
                               f"{label} non puo essere un collegamento: {clip(arg)}",
                               status="fail")
        # la radice stessa puo essere data attraverso un collegamento: conta la cartella vera
        info = os.lstat(candidate) if parts else os.stat(candidate)
    except (OSError, ValueError) as exc:  # ValueError: byte nullo nel nome
        if (isinstance(exc, (FileNotFoundError, NotADirectoryError, ValueError))
                or getattr(exc, "winerror", None) == _INVALID_NAME):
            raise AvtError(missing_code, f"{label} non trovato: {clip(arg)}",
                           status="fail") from exc
        raise AvtError("INPUT_UNREADABLE", f"{label} illeggibile: {clip(arg)} ({exc.strerror})",
                       status="fail") from exc
    regular, folder = stat.S_ISREG(info.st_mode), stat.S_ISDIR(info.st_mode)
    if (kind == "file" and folder) or (kind == "dir" and not folder):  # T2
        raise AvtError(missing_code, f"{label} non trovato: {clip(arg)}", status="fail")
    if not regular and not folder:
        raise AvtError("INPUT_UNREADABLE", f"{label} non e un file regolare: {clip(arg)}",
                       status="fail")
    return root, candidate, info


def resolve(root: Path, arg: str, *, kind: str, label: str,
            missing_code: str) -> tuple[Path, Path]:
    """(radice, percorso) di un argomento controllato; `kind`: `file`, `dir` o `any` (file
    regolare o cartella). Per la radice ritornata vedi `locate`."""
    return _check(root, arg, kind, label, missing_code)[:2]


def read_text(root: Path, arg: str, *, label: str, missing_code: str,
              errors: str = "replace", raw_newlines: bool = False) -> tuple[Path, str]:
    """(percorso, testo) di un file argomento: i controlli di `resolve(kind="file")`, poi al
    massimo `MAX_INPUT_BYTES` byte in `utf-8-sig`, con le fini riga ridotte a `\\n`
    (non con `raw_newlines`). Un file scambiato dopo il controllo e `INPUT_UNREADABLE`, come un
    testo non UTF-8 con `errors="strict"`."""
    _, path, info = _check(root, arg, "file", label, missing_code)
    limit = MAX_INPUT_BYTES
    try:
        fd = os.open(path, _OPEN_FLAGS)
        try:  # `closefd=False`: il descrittore si chiude qui, anche se `fdopen` fallisce
            now = os.fstat(fd)
            if (not stat.S_ISREG(now.st_mode)
                    or (now.st_dev, now.st_ino) != (info.st_dev, info.st_ino)):
                raise AvtError("INPUT_UNREADABLE",
                               f"{label} cambiato durante la lettura: {clip(arg)}",
                               status="fail")
            with os.fdopen(fd, "rb", closefd=False) as handle:
                data = handle.read(limit + 1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"{label} illeggibile: {clip(arg)} ({exc.strerror})",
                       status="fail") from exc
    if len(data) > limit:
        raise AvtError("INPUT_TOO_LARGE", f"{label} supera {limit} byte: non viene letto",
                       status="fail")
    try:
        text = data.decode("utf-8-sig", errors=errors)
    except UnicodeDecodeError as exc:
        raise AvtError("INPUT_UNREADABLE", f"{label} non e testo UTF-8: {clip(arg)}",
                       status="fail") from exc
    if raw_newlines:
        return path, text
    return path, text.replace("\r\n", "\n").replace("\r", "\n")
