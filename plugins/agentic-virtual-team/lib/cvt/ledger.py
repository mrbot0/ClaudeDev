"""Registro delle wave (solo aggiunta) e vista "in lavorazione"."""
import json
import re
from datetime import timedelta
from pathlib import Path

from cvt import clock, config, paths
from cvt.errors import CvtError
from cvt.locking import atomic_write_text, file_lock
from cvt.result import Detail

EVENTS = {"start", "step-done", "finish", "review", "fix-round", "escalate",
          "parked", "ruling", "complete", "blocked"}

_SEP = " | "
_TASK_RE = re.compile(r"^(W\d{2,})-T\d{2,}$")


def wave_of(task: str) -> str:
    m = _TASK_RE.match(task or "")
    if not m:
        raise CvtError("TASK_ID_INVALID", f"ID di task non valido: {task!r} (atteso Wnn-Tnn)")
    return m.group(1)


def ledger_path(root: Path, wave: str) -> Path:
    return paths.area_path(root, "wave", create=True) / f"{wave}.ledger.md"


def active_path(root: Path) -> Path:
    return paths.area_path(root, "stato", create=True) / "in-lavorazione.json"


def _check_text(value: str, what: str) -> str:
    value = str(value)
    if _SEP in value or "\n" in value or "\r" in value:
        raise CvtError("ARGS_INVALID",
                       f"{what} non può contenere ' | ' né andare a capo: {value!r}")
    return value


def append(root: Path, task: str, event: str, fields: list[str]) -> str:
    wave = wave_of(task)
    if event not in EVENTS:
        raise CvtError("EVENT_UNKNOWN", f"evento sconosciuto: {event!r}")
    parts = [clock.iso(clock.now()), task, event]
    parts += [_check_text(f, "un campo") for f in fields]
    line = _SEP.join(parts)
    path = ledger_path(root, wave)
    with file_lock(path):
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        if old and not old.endswith("\n"):
            old += "\n"
        atomic_write_text(path, old + line + "\n")
    return line


def read(root: Path, wave: str) -> list[dict]:
    path = ledger_path(root, wave)
    if not path.exists():
        return []
    rows = []
    text = path.read_text(encoding="utf-8")
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(_SEP)
        corrupt = CvtError("LEDGER_CORRUPT", f"{path.name}:{n}: riga non interpretabile")
        if len(parts) < 3 or parts[2] not in EVENTS or not _TASK_RE.match(parts[1]):
            raise corrupt
        try:
            clock.parse_iso(parts[0])
        except CvtError:
            raise corrupt from None
        rows.append({"time": parts[0], "task": parts[1], "event": parts[2],
                     "fields": parts[3:]})
    return rows


def resume(root: Path, wave: str) -> dict:
    rows = read(root, wave)
    order: list[str] = []
    events: dict[str, list[str]] = {}
    for r in rows:
        if r["task"] not in events:
            order.append(r["task"])
            events[r["task"]] = []
        events[r["task"]].append(r["event"])
    completed = [t for t in order if "complete" in events[t]]
    pending = [t for t in order if "complete" not in events[t]]
    in_fix = None
    for t in pending:
        evs = events[t]
        if evs[-1] == "fix-round":
            last_review = max((i for i, e in enumerate(evs) if e == "review"), default=-1)
            rounds = sum(1 for e in evs[last_review + 1:] if e == "fix-round")
            in_fix = {"task": t, "round": rounds}
            break
    return {"completed": completed, "next_task": pending[0] if pending else None,
            "in_fix_round": in_fix}


def _load_active(root: Path) -> dict:
    path = active_path(root)
    if not path.exists():
        return {"updated": None, "active": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CvtError("SCHEMA_INVALID", f"file illeggibile: {path}") from None
    if not isinstance(data, dict) or not isinstance(data.get("active"), list):
        raise CvtError("SCHEMA_INVALID", f"formato non valido: {path}")
    return data


def _save_active(root: Path, data: dict, stamp: str) -> None:
    data["updated"] = stamp
    atomic_write_text(active_path(root),
                      json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _stamp(line: str) -> str:
    return line.split(_SEP)[0]


def start(root: Path, task: str, agent: str, model: str, files: list[str],
          selection: str | None = None, step: str = "1") -> str:
    wave = wave_of(task)
    if model not in ("haiku", "sonnet", "opus"):
        raise CvtError("ARGS_INVALID", f"modello non valido: {model!r}")
    for v, what in ((agent, "agente"), (model, "modello"), (selection or "-", "selezione")):
        _check_text(v, what)
    with file_lock(active_path(root)):
        data = _load_active(root)
        line = append(root, task, "start",
                      [agent, model, selection or "-", "files=" + ",".join(files)])
        stamp = _stamp(line)
        data["active"] = [e for e in data["active"] if e.get("task") != task]
        data["active"].append({"agent": agent, "model": model, "wave": wave,
                               "task": task, "files": list(files), "step": step,
                               "since": stamp, "last_event": stamp})
        _save_active(root, data, stamp)
    return line


def _entry(data: dict, task: str) -> dict:
    for e in data["active"]:
        if e.get("task") == task:
            return e
    raise CvtError("TASK_NOT_STARTED", f"task mai iniziato o già concluso: {task}",
                   status="fail")


def step_done(root: Path, task: str, step: str, note: str) -> str:
    wave_of(task)
    with file_lock(active_path(root)):
        data = _load_active(root)
        entry = _entry(data, task)
        line = append(root, task, "step-done", [step, note])
        entry["step"] = f"{step} {note}".strip()
        entry["last_event"] = _stamp(line)
        _save_active(root, data, _stamp(line))
    return line


def finish(root: Path, task: str, status: str) -> str:
    wave_of(task)
    with file_lock(active_path(root)):
        data = _load_active(root)
        _entry(data, task)
        line = append(root, task, "finish", [status])
        data["active"] = [e for e in data["active"] if e.get("task") != task]
        _save_active(root, data, _stamp(line))
    return line


def now_view(root: Path) -> tuple[list[dict], list[Detail]]:
    data = _load_active(root)
    minutes = float(config.load_parameters(root).get("progress.stale_after_minutes", 30))
    limit = timedelta(minutes=minutes)
    current = clock.now()
    details = []
    for e in data["active"]:
        idle = current - clock.parse_iso(e["last_event"])
        if idle > limit:
            details.append(Detail(
                "STALE_WORK", "warning",
                f"{e['task']} ({e['agent']}) senza eventi da "
                f"{int(idle.total_seconds() // 60)} minuti", e["task"]))
    return data["active"], details
