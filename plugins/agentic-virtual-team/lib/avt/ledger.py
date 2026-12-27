"""Registro delle wave (solo aggiunta) e vista "in lavorazione"."""
import json
import re
from datetime import timedelta
from pathlib import Path

from avt import clock, config, flows, paths, waves
from avt.errors import AvtError
from avt.locking import atomic_write_text, file_lock
from avt.result import Detail

EVENTS = {"start", "step-done", "finish", "review", "fix-round", "escalate",
          "parked", "ruling", "complete", "blocked"}

_SEP = " | "
_TASK_RE = re.compile(r"(W\d{2,})-(?:T\d{2,}|[a-z][a-z0-9]*(?:-[a-z0-9]+)*)", re.ASCII)
_SHA = r"[0-9a-f]{7,40}"
_BASE_RE = re.compile(_SHA)
_COMMITS_RE = re.compile(rf"{_SHA}(?:\.\.{_SHA})?")
_TESTS_RE = re.compile(r"\d+/\d+")
# L'elenco dei task del piano sta in righe `#`, che `read` e chi usa il registro saltano
_PLAN_RE = re.compile(r"# (\S+) \| plan \| (W\d{2,}-T\d{2,}(?:,W\d{2,}-T\d{2,})*)", re.ASCII)

FINISH_STATUSES = ("DONE", "DONE_WITH_CONCERNS", "NEEDS_CONTEXT", "BLOCKED")


def wave_of(task: str) -> str:
    m = _TASK_RE.fullmatch(task or "")
    if not m:
        raise AvtError("TASK_ID_INVALID",
                       f"ID di task non valido: {task!r} (atteso Wnn-Tnn o Wnn-<nome>)")
    return m.group(1)


def is_task_id(task: str) -> bool:
    """Vero per `Wnn-Tnn` e `Wnn-<nome>`."""
    return _TASK_RE.fullmatch(task or "") is not None


def ledger_path(root: Path, wave: str, create: bool = True) -> Path:
    return paths.area_path(root, "wave", create=create) / f"{wave}.ledger.md"


def active_path(root: Path) -> Path:
    return paths.area_path(root, "stato", create=True) / "in-lavorazione.json"


def _check_text(value: str, what: str) -> str:
    value = str(value)
    # `read` divide le righe con splitlines(), che riconosce anche U+2028, U+0085 e altri
    if _SEP in f" {value} " or value.splitlines() not in ([], [value]):
        raise AvtError("ARGS_INVALID",
                       f"{what} non può contenere ' | ' né andare a capo: {value!r}")
    return value


def _add_line(path: Path, line: str) -> None:
    """Da chiamare con il lock del registro."""
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    if old and not old.endswith("\n"):
        old += "\n"
    atomic_write_text(path, old + line + "\n")


def append(root: Path, task: str, event: str, fields: list[str]) -> str:
    wave = wave_of(task)
    if event not in EVENTS:
        raise AvtError("EVENT_UNKNOWN", f"evento sconosciuto: {event!r}")
    parts = [clock.iso(clock.now()), task, event]
    parts += [_check_text(f, "un campo") for f in fields]
    line = _SEP.join(parts)
    path = ledger_path(root, wave)
    with file_lock(path):
        _add_line(path, line)
    return line


def read_plan(root: Path, wave: str) -> list[dict]:
    """Gli elenchi `{at, tasks}` dei task del piano scritti nel registro, dal più vecchio."""
    path = ledger_path(root, wave, create=False)
    if not path.exists():
        return []
    found = filter(None, map(_PLAN_RE.fullmatch, path.read_text(encoding="utf-8").splitlines()))
    out = [{"at": m.group(1), "tasks": m.group(2).split(",")} for m in found]
    for entry in out:
        try:
            clock.parse_iso(entry["at"])
        except AvtError:
            raise AvtError("LEDGER_CORRUPT", f"{path.name}: data del piano non valida") from None
    return out


def record_plan(root: Path, task: str) -> None:
    """Scrive l'elenco dei task del piano della wave di `task`, se in questa esecuzione non c'è o è
    cambiato. Serve alla supervisione: senza un file di wave leggibile non fa nulla e non solleva."""
    if not is_task_id(task):
        return
    wave = wave_of(task)
    try:
        since = flows.run_start(root)
        if since is not None and not flows.has_wave_plan(flows.load_recorded(root)):
            return
        tasks = list(waves.parse_wave(waves.find_wave(root, wave)).tasks)
        path = ledger_path(root, wave)
        with file_lock(path):
            known = [e for e in read_plan(root, wave) if clock.at_or_after(e["at"], since)]
            if tasks and (not known or known[-1]["tasks"] != tasks):
                _add_line(path, f"# {clock.iso(clock.now())} | plan | {','.join(tasks)}")
    except (AvtError, OSError, ValueError):
        return  # la supervisione dirà che l'elenco manca


def read(root: Path, wave: str) -> list[dict]:
    path = ledger_path(root, wave, create=False)
    if not path.exists():
        return []
    rows = []
    text = path.read_text(encoding="utf-8")
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(_SEP)
        corrupt = AvtError("LEDGER_CORRUPT", f"{path.name}:{n}: riga non interpretabile")
        if len(parts) < 3 or parts[2] not in EVENTS or not _TASK_RE.fullmatch(parts[1]):
            raise corrupt
        try:
            clock.parse_iso(parts[0])
        except AvtError:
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
        raise AvtError("SCHEMA_INVALID", f"file illeggibile: {path}") from None
    if not isinstance(data, dict) or not isinstance(data.get("active"), list):
        raise AvtError("SCHEMA_INVALID", f"formato non valido: {path}")
    return data


def _save_active(root: Path, data: dict, stamp: str) -> None:
    data["updated"] = stamp
    atomic_write_text(active_path(root),
                      json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _stamp(line: str) -> str:
    return line.split(_SEP)[0]


def start(root: Path, task: str, agent: str, model: str, files: list[str],
          selection: str | None = None, step: str = "1",
          base: str | None = None) -> str:
    wave = wave_of(task)
    if model not in ("haiku", "sonnet", "opus"):
        raise AvtError("ARGS_INVALID", f"modello non valido: {model!r}")
    for v, what in ((agent, "agente"), (model, "modello"), (selection or "-", "selezione")):
        _check_text(v, what)
    if base is not None and not _BASE_RE.fullmatch(base):
        raise AvtError("ARGS_INVALID", f"base non valida: {base!r} (atteso un hash git esadecimale)")
    with file_lock(active_path(root)):
        data = _load_active(root)
        line = append(root, task, "start",
                      [agent, model, selection or "-", f"base={base or '-'}",
                       "files=" + ",".join(files)])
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
    raise AvtError("TASK_NOT_STARTED", f"task mai iniziato o già concluso: {task}",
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


def finish(root: Path, task: str, status: str, commits: str | None = None,
           tests: str | None = None) -> str:
    wave_of(task)
    if status not in FINISH_STATUSES:
        raise AvtError("ARGS_INVALID",
                       f"stato non valido: {status!r} (atteso uno tra {', '.join(FINISH_STATUSES)})")
    if commits is not None and not _COMMITS_RE.fullmatch(commits):
        raise AvtError("ARGS_INVALID", f"commit non validi: {commits!r} (atteso A oppure A..B)")
    if tests is not None and not _TESTS_RE.fullmatch(tests):
        raise AvtError("ARGS_INVALID", f"test non validi: {tests!r} (atteso N/M)")
    fields = [status]
    if commits is not None:
        fields.append(f"commits={commits}")
    if tests is not None:
        fields.append(f"tests={tests}")
    with file_lock(active_path(root)):
        data = _load_active(root)
        _entry(data, task)
        line = append(root, task, "finish", fields)
        data["active"] = [e for e in data["active"] if e.get("task") != task]
        _save_active(root, data, _stamp(line))
    return line


def now_view(root: Path) -> tuple[list[dict], list[Detail]]:
    data = _load_active(root)
    # non `scheduler.profile`: scheduler importa models, che importa questo modulo
    params = config.load_parameters(root, config.active_profile(root))
    minutes = float(params.get("progress.stale_after_minutes", 30))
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
