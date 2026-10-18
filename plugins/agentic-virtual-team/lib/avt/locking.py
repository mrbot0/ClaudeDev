"""Lock su file, creazione esclusiva e scrittura atomica."""
import contextlib
import os
import sys
import time
import uuid
from pathlib import Path

from .errors import AvtError

_POLL_S = 0.05


def create_exclusive(path: Path, content: str) -> bool:
    """Crea il file in modo atomico; False se esiste già."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    except PermissionError:
        # su Windows un file in cancellazione da un altro processo dà PermissionError:
        # è transitorio (cartella scrivibile) e va trattato come "già esiste"
        if path.exists() or os.access(str(path.parent), os.W_OK):
            return False
        raise
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
    except BaseException:
        with contextlib.suppress(OSError):
            path.unlink()
        raise
    return True


def _read(path: Path):
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _try_steal(lock: Path, stale_after_s: float) -> bool:
    """Rimuove il lock se è scaduto; True se l'ha rimosso.

    Gli "stealer" sono serializzati da una guardia `<lock>.steal` (creazione
    esclusiva): sotto la guardia nessun altro stealer può spostare o ricreare
    il lock, e lo stato del lock viene riletto prima di cancellarlo.
    """
    guard = lock.with_name(lock.name + ".steal")
    gtoken = f"{os.getpid()}:{uuid.uuid4().hex}"
    if not create_exclusive(guard, gtoken):
        # guardia abbandonata da uno stealer morto: scade come un lock
        try:
            if time.time() - guard.stat().st_mtime > stale_after_s:
                guard.unlink()
        except OSError:
            pass
        return False
    try:
        try:
            # staleness: mtime reale e time.time(), non avt.clock.now() (AVT_NOW non deve far sembrare scaduti i lock veri)
            if time.time() - lock.stat().st_mtime <= stale_after_s:
                return False
            lock.unlink()
        except OSError:
            return False
        print(f"AVVISO: lock scaduto rimosso: {lock}", file=sys.stderr)
        return True
    finally:
        _release(guard, gtoken)


def _release(lock: Path, token: str) -> None:
    """Rimuove il lock solo se è nostro; su Windows ritenta se un altro processo lo sta leggendo."""
    for _ in range(100):
        try:
            if lock.read_text(encoding="utf-8") != token:
                return  # non è nostro (se non esiste: FileNotFoundError)
            lock.unlink()
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.02)


@contextlib.contextmanager
def file_lock(target: Path, timeout_s: float = 10.0, stale_after_s: float = 60.0):
    """Lock esclusivo tra processi su `target` (file `<nome>.lock`)."""
    target = Path(target)
    lock = target.with_name(target.name + ".lock")
    token = f"{os.getpid()}:{uuid.uuid4().hex}"
    deadline = time.monotonic() + timeout_s
    while True:
        if create_exclusive(lock, token):
            break
        if _try_steal(lock, stale_after_s):
            continue  # si riprova con la stessa creazione esclusiva: ne vince uno solo
        if time.monotonic() >= deadline:
            raise AvtError("STATE_LOCKED", f"risorsa bloccata da un altro processo: {lock}")
        time.sleep(_POLL_S)
    try:
        yield
    finally:
        _release(lock, token)


def atomic_write_text(path: Path, text: str) -> None:
    """Scrive UTF-8 con LF su file temporaneo nella stessa cartella, poi os.replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(10):
            try:
                os.replace(str(tmp), str(path))
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.02)
    finally:
        with contextlib.suppress(OSError):
            if tmp.exists():
                tmp.unlink()
