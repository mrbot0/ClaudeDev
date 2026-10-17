"""Prenotazioni dei file: un lock atomico per file, tutto o niente."""
import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path

from cvt import clock, entries, ids
from cvt.agents import require_agent
from cvt.errors import CvtError
from cvt.locking import atomic_write_text, create_exclusive
from cvt.paths import area_path
from cvt.result import Detail


def normalize(file: str, root: Path) -> str:
    """Percorso relativo alla radice con separatori `/` (minuscolo su Windows)."""
    root = Path(root).resolve()
    candidate = Path(file)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    nr = os.path.normcase(str(root))
    np_ = os.path.normcase(str(resolved))
    prefix = nr.rstrip("\\/") + os.sep
    if not np_.startswith(prefix) or len(np_) == len(prefix):
        raise CvtError("PATH_OUTSIDE_ROOT", f"Percorso fuori dalla radice del progetto: {file}")
    return np_[len(prefix):].replace("\\", "/")


def lock_path(root: Path, norm: str) -> Path:
    digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]
    return area_path(root, "locks") / f"{digest}.lock"


def _read_lock(path: Path) -> dict | None:
    """Contenuto JSON del lock; None se illeggibile, vuoto o non valido."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _unlink(path: Path) -> None:
    for attempt in range(50):
        try:
            path.unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.02)


def _owner_text(owner: dict | None) -> tuple[str, str]:
    if not owner:
        return "sconosciuto", "sconosciuto"
    return str(owner.get("agent", "sconosciuto")), str(owner.get("task", "sconosciuto"))


def _board(root: Path, kind: str, task: str, agent: str, files: list[str], text: str) -> None:
    entry_id = ids.next_id("BRD", root)
    meta = {
        "schema_version": 1, "id": entry_id, "type": "board", "level": "project",
        "author": agent, "created": clock.iso(clock.now()), "status": "active",
        "kind": kind, "task": task, "files": files, "text": text,
    }
    problems = entries.validate_entry(meta)
    if problems:
        raise RuntimeError(f"voce della bacheca non valida: {[p.message for p in problems]}")
    target = area_path(root, "bacheca", create=True) / f"{entry_id}.md"
    entries.write_entry(target, meta)


def claim(root: Path, files: list[str], task: str, agent: str) -> list[str]:
    """Prenota tutti i file o nessuno; ritorna i percorsi normalizzati."""
    require_agent(agent)
    root = Path(root)
    norms = list(dict.fromkeys(normalize(f, root) for f in files))
    area_path(root, "locks", create=True)
    created: list[tuple[str, Path]] = []
    try:
        for norm in norms:
            path = lock_path(root, norm)
            content = json.dumps(
                {"file": norm, "agent": agent, "task": task,
                 "since": clock.iso(clock.now())}, ensure_ascii=False)
            if create_exclusive(path, content):
                created.append((norm, path))
                continue
            owner = _read_lock(path)
            if owner and owner.get("agent") == agent and owner.get("task") == task:
                continue  # già nostro: idempotente
            who, what = _owner_text(owner)
            raise CvtError("ALREADY_CLAIMED", f"{norm} prenotato da {who} per {what}",
                           status="fail")
    except BaseException:
        for _, path in created:
            _unlink(path)
        raise
    if created:
        new = [n for n, _ in created]
        _board(root, "claim", task, agent, new,
               f"{agent} ha prenotato {len(new)} file per {task}")
    return norms


def release(root: Path, task: str, agent: str, files: list[str] | None = None) -> list[str]:
    """Rilascia i lock del task e dell'agente (tutti o solo `files`)."""
    require_agent(agent)
    root = Path(root)
    targets: list[tuple[str, Path]] = []
    if files is None:
        locks_dir = area_path(root, "locks")
        if locks_dir.is_dir():
            for path in sorted(locks_dir.glob("*.lock")):
                data = _read_lock(path)
                if data and data.get("agent") == agent and data.get("task") == task:
                    targets.append((str(data.get("file")), path))
    else:
        for norm in dict.fromkeys(normalize(f, root) for f in files):
            path = lock_path(root, norm)
            if not path.exists():
                continue
            data = _read_lock(path)
            if not data or data.get("agent") != agent or data.get("task") != task:
                who, what = _owner_text(data)
                raise CvtError(
                    "NOT_OWNER",
                    f"{norm} non è prenotato da {agent} per {task} (titolare: {who}, task {what})",
                    status="fail")
            targets.append((norm, path))
    for _, path in targets:
        _unlink(path)
    released = [n for n, _ in targets]
    if released:
        _board(root, "release", task, agent, released,
               f"{agent} ha rilasciato {len(released)} file di {task}")
    return released


def who_owns(root: Path, file: str) -> dict | None:
    """Contenuto del lock del file, o None se libero."""
    root = Path(root)
    norm = normalize(file, root)
    path = lock_path(root, norm)
    if not path.exists():
        return None
    data = _read_lock(path)
    if data is None:
        return {"file": norm, "agent": None, "task": None, "since": None}
    return data


def _to_dt(value) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise CvtError("SCHEMA_INVALID", f"data/ora senza fuso orario: {value}")
        return value
    return clock.parse_iso(str(value))


def sync_check(root: Path, agent: str, context_version: int) -> list[Detail]:
    """Avvisi: pacchetto di contesto più recente e nuove voci della bacheca."""
    require_agent(agent)
    root = Path(root)
    details: list[Detail] = []
    pack_dir = area_path(root, "pacchetti")
    latest = None
    if pack_dir.is_dir():
        for f in sorted(pack_dir.glob("*.md")):
            try:
                meta, _ = entries.read_entry(f)
            except CvtError:
                continue
            v = meta.get("version")
            if (meta.get("type") == "context" and isinstance(v, int)
                    and not isinstance(v, bool) and (latest is None or v > latest[0])):
                latest = (v, meta.get("id", f.stem))
    if latest and latest[0] > context_version:
        details.append(Detail(
            "CONTEXT_CHANGED", "warning",
            f"Il pacchetto di contesto {latest[1]} è alla versione {latest[0]}, "
            f"l'agente è alla {context_version}", str(latest[1])))

    state_file = area_path(root, "stato") / "sync" / f"{agent}.json"
    last_check = None
    if state_file.is_file():
        try:
            raw = json.loads(state_file.read_text(encoding="utf-8")).get("last_check")
            last_check = clock.parse_iso(raw) if raw else None
        except (OSError, ValueError, AttributeError, CvtError):
            last_check = None
    count = 0
    board_dir = area_path(root, "bacheca")
    if board_dir.is_dir():
        for f in sorted(board_dir.glob("*.md")):
            try:
                meta, _ = entries.read_entry(f)
                created = _to_dt(meta.get("created"))
            except CvtError:
                continue
            if meta.get("to") not in (None, agent):
                continue
            if meta.get("author") == agent:
                continue  # le proprie voci non contano
            if last_check is None or created > last_check:
                count += 1
    if count:
        details.append(Detail(
            "NEW_BOARD_ITEMS", "warning",
            f"{count} nuove voci della bacheca per {agent}", str(count)))
    atomic_write_text(state_file, json.dumps(
        {"last_check": clock.iso(clock.now()), "context_version": context_version},
        ensure_ascii=False, indent=2) + "\n")
    return details
