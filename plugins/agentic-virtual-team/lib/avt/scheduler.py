"""Scheduler: coda con priorità, dipendenze e limiti (stato/scheduler.json, file 00 sezione 8)."""
import json
from pathlib import Path

from . import clock, config, ledger, models, paths
from .agents import DEVELOPERS, require_agent
from .errors import AvtError
from .locking import atomic_write_text, file_lock

SCHEMA_VERSION = 1
DONE_STATUSES = ("DONE", "DONE_WITH_CONCERNS", "NEEDS_CONTEXT", "BLOCKED", "error")
SATISFYING = ("DONE", "DONE_WITH_CONCERNS")


def _state_path(root: Path) -> Path:
    return paths.area_path(root, "stato", create=True) / "scheduler.json"


def halt_info(root: Path) -> dict | None:
    """Contenuto di halt.json se il flusso è fermo (dict vuoto se illeggibile), altrimenti None."""
    path = paths.area_path(root, "stato") / "supervisione" / "halt.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def halt_reason(info: dict) -> str:
    reason = info.get("reason")
    return f": {reason}" if reason else ""


profile = config.active_profile
_profile = profile  # alias retrocompatibile


def _limits(root: Path, profile: str) -> dict:
    params = config.load_parameters(root, profile)
    return {"max_active": int(params["scheduler.max_active"]),
            "max_developers": int(params["scheduler.max_developers"])}


def _load(root: Path) -> dict:
    path = _state_path(root)
    if not path.is_file():
        return {"next_seq": 1, "active": [], "queue": [], "done": [], "cancelled": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AvtError("STATE_CORRUPT", f"scheduler.json illeggibile: {exc}") from exc
    if not isinstance(data, dict):
        raise AvtError("STATE_CORRUPT", "scheduler.json non contiene un oggetto.")
    for key in ("active", "queue", "done", "cancelled"):
        if not isinstance(data.setdefault(key, []), list):
            raise AvtError("STATE_CORRUPT", f"scheduler.json: '{key}' non è una lista.")
    data.setdefault("next_seq", 1 + max([q.get("seq", 0) for q in data["queue"]] or [0]))
    return data


def _save(root: Path, state: dict) -> None:
    profile = _profile(root)
    out = {"schema_version": SCHEMA_VERSION, "profile": profile,
           "limits": _limits(root, profile), "next_seq": state["next_seq"],
           "active": state["active"], "queue": state["queue"], "done": state["done"],
           "cancelled": state.get("cancelled", [])}
    atomic_write_text(_state_path(root), json.dumps(out, ensure_ascii=False, indent=2) + "\n")


def _satisfied(state: dict) -> set[str]:
    return {d["task"] for d in state["done"] if d.get("status") in SATISFYING}


def _order(queue: list[dict]) -> list[dict]:
    return sorted(queue, key=lambda q: (q["priority"], q.get("seq", 0)))


def _has_cycle(queue: list[dict], new_item: dict) -> bool:
    graph: dict[str, set[str]] = {}
    for item in [*queue, new_item]:
        graph.setdefault(item["task"], set()).update(item.get("depends_on") or [])
    # i grafi esistenti sono aciclici: un ciclo nuovo passa dal nuovo task
    target = new_item["task"]
    seen: set[str] = set()
    stack = list(graph.get(target, ()))
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(graph.get(node, ()))
    return False


def enqueue(root: Path, agent: str, task: str, task_type: str, priority: int,
            depends_on: list[str] | None = None, reason: str = "",
            signals: dict | None = None) -> dict:
    require_agent(agent)
    if isinstance(priority, bool) or not isinstance(priority, int) or not 1 <= priority <= 4:
        raise AvtError("ARGS_INVALID", f"priority deve essere un intero 1-4, non {priority!r}")
    deps = list(dict.fromkeys(depends_on or []))
    if any(not isinstance(d, str) or not d for d in deps):
        raise AvtError("ARGS_INVALID", "depends_on deve contenere id di task non vuoti.")
    if signals is not None and not isinstance(signals, dict):
        raise AvtError("ARGS_INVALID", "signals deve essere un oggetto.")
    if task_type not in config.load_models(root)["task_types"]:
        raise AvtError("TASK_TYPE_NOT_ALLOWED",
                       f"Tipo di compito non ammesso: {task_type!r}", status="fail")
    with file_lock(_state_path(root)):
        state = _load(root)
        for entry in [*state["queue"], *state["active"]]:
            if entry["agent"] == agent and entry["task"] == task:
                raise AvtError("ALREADY_ACTIVE",
                               f"{agent} su {task} è già in coda o attivo.",
                               status="fail")
        item = {"agent": agent, "task": task, "task_type": task_type,
                "priority": priority, "depends_on": deps, "reason": reason,
                "signals": dict(signals or {}), "seq": state["next_seq"]}
        if _has_cycle(state["queue"], item):
            raise AvtError("DEPENDENCY_CYCLE",
                           f"{task} con dipendenze {deps} crea un ciclo tra i task in coda.",
                           status="fail")
        state["next_seq"] += 1
        state["queue"].append(item)
        _save(root, state)
    return item


def next_batch_report(root: Path, max_n: int | None = None) -> tuple[list[dict], list[dict]]:
    """(avviabili, scartate). Non scrive nulla.

    Una voce la cui scelta del modello fallisce (AvtError) viene scartata e
    riportata in `scartate` ({agent, task, code, message}) senza occupare posti
    e senza bloccare le altre.
    """
    if halt_info(root) is not None:
        return [], []
    state = _load(root)
    limits = _limits(root, _profile(root))
    satisfied = _satisfied(state)
    free = limits["max_active"] - len(state["active"])
    dev_free = limits["max_developers"] - sum(
        1 for a in state["active"] if a["agent"] in DEVELOPERS)
    if max_n is not None:
        free = min(free, max_n)
    out: list[dict] = []
    skipped: list[dict] = []
    for item in _order(state["queue"]):
        if free <= 0:
            break
        if not all(d in satisfied for d in item.get("depends_on") or []):
            continue
        is_dev = item["agent"] in DEVELOPERS
        if is_dev and dev_free <= 0:
            continue
        try:
            msel = models.select_model(root, item["agent"], item["task"],
                                       item["task_type"], item.get("signals") or {})
        except AvtError as exc:
            skipped.append({"agent": item["agent"], "task": item["task"],
                            "code": exc.code, "message": exc.message})
            continue
        if is_dev:
            dev_free -= 1
        free -= 1
        out.append({"agent": item["agent"], "task": item["task"],
                    "task_type": item["task_type"], "model": msel["final"], "msel": msel})
    return out, skipped


def next_batch(root: Path, max_n: int | None = None) -> list[dict]:
    """Voci avviabili ora (le scartate si vedono con next_batch_report)."""
    return next_batch_report(root, max_n)[0]


def start(root: Path, agent: str, task: str, model: str | None = None,
          selection: str | None = None) -> dict:
    """Avvia una voce in coda; senza `model` lo sceglie e registra la voce MSEL."""
    require_agent(agent)
    if model is None and selection is not None:
        raise AvtError("ARGS_INVALID", "--selection richiede --model.")
    if model is not None and model not in ("haiku", "sonnet", "opus"):
        raise AvtError("ARGS_INVALID", f"modello non valido: {model!r}")
    info = halt_info(root)
    if info is not None:
        raise AvtError("FLOW_HALTED", f"Flusso fermo{halt_reason(info)}", status="fail")
    with file_lock(_state_path(root)):
        state = _load(root)
        idx = next((i for i, q in enumerate(state["queue"])
                    if q["agent"] == agent and q["task"] == task), None)
        if idx is None:
            raise AvtError("NOT_QUEUED", f"{agent} su {task} non è in coda.", status="fail")
        item = state["queue"][idx]
        satisfied = _satisfied(state)
        pending = [d for d in item.get("depends_on") or [] if d not in satisfied]
        if pending:
            raise AvtError("DEPENDENCY_PENDING",
                           f"{agent} su {task} attende: {', '.join(pending)}.", status="fail")
        limits = _limits(root, _profile(root))
        if len(state["active"]) >= limits["max_active"]:
            raise AvtError("LIMIT_REACHED",
                           f"Limite di {limits['max_active']} agenti attivi raggiunto.",
                           status="fail")
        if agent in DEVELOPERS and sum(
                1 for a in state["active"] if a["agent"] in DEVELOPERS
        ) >= limits["max_developers"]:
            raise AvtError("LIMIT_REACHED",
                           f"Limite di {limits['max_developers']} sviluppatori attivi raggiunto.",
                           status="fail")
        if model is None:
            msel = models.select_model(root, agent, task, item["task_type"],
                                       item.get("signals") or {})
            model = msel["final"]
            selection = models.record(root, msel)
        ledger.record_plan(root, task)  # prima dell'ora di inizio: l'elenco vale per questo avvio
        state["queue"].pop(idx)
        state["active"].append({
            "agent": agent, "task": task, "started": clock.iso(clock.now()),
            "model": model, "model_selection": selection})
        _save(root, state)
    return {"model": model, "model_selection": selection}


def cancel(root: Path, agent: str, task: str, reason: str) -> list[str]:
    """Toglie una voce dalla coda; restituisce i task in coda che non potranno più partire."""
    require_agent(agent)
    if not (reason or "").strip():
        raise AvtError("ARGS_INVALID", "cancel richiede un motivo (--reason) non vuoto.")
    with file_lock(_state_path(root)):
        state = _load(root)
        if any(a["agent"] == agent and a["task"] == task for a in state["active"]):
            raise AvtError("CANCEL_ACTIVE",
                           f"{agent} su {task} è attivo: usa done --status error.",
                           status="fail")
        idx = next((i for i, q in enumerate(state["queue"])
                    if q["agent"] == agent and q["task"] == task), None)
        if idx is None:
            raise AvtError("NOT_QUEUED", f"{agent} su {task} non è in coda.", status="fail")
        state["queue"].pop(idx)
        state.setdefault("cancelled", []).append({
            "agent": agent, "task": task, "reason": reason.strip(),
            "cancelled": clock.iso(clock.now())})
        _save(root, state)
    if task in _satisfied(state) or any(
            e["task"] == task for e in [*state["queue"], *state["active"]]):
        return []
    blocked: list[str] = []
    for item in _order(state["queue"]):
        if task in (item.get("depends_on") or []) and item["task"] not in blocked:
            blocked.append(item["task"])
    return blocked


def done(root: Path, agent: str, task: str, status: str) -> list[str]:
    require_agent(agent)
    if status not in DONE_STATUSES:
        raise AvtError("ARGS_INVALID",
                       f"status deve essere uno di {', '.join(DONE_STATUSES)}, non {status!r}")
    with file_lock(_state_path(root)):
        state = _load(root)
        idx = next((i for i, a in enumerate(state["active"])
                    if a["agent"] == agent and a["task"] == task), None)
        if idx is None:
            raise AvtError("NOT_ACTIVE", f"{agent} su {task} non è attivo.", status="fail")
        entry = state["active"].pop(idx)
        state["done"].append({"agent": agent, "task": task, "status": status,
                              "model": entry.get("model"),
                              "started": entry.get("started"),
                              "finished": clock.iso(clock.now())})
        _save(root, state)
    if status not in SATISFYING:
        return []
    satisfied = _satisfied(state)
    unblocked: list[str] = []
    for item in _order(state["queue"]):
        deps = item.get("depends_on") or []
        if task in deps and all(d in satisfied for d in deps) \
                and item["task"] not in unblocked:
            unblocked.append(item["task"])
    return unblocked


def done_entries(root: Path) -> list[dict]:
    """Copia delle voci concluse (`done`), con `started` quando noto."""
    return [dict(d) for d in _load(root)["done"]]


def cancelled_entries(root: Path) -> list[dict]:
    """Copia delle voci tolte dalla coda con `cancel`."""
    return [dict(c) for c in _load(root).get("cancelled", [])]


def status_view(root: Path) -> dict:
    state = _load(root)
    limits = _limits(root, _profile(root))
    dev_active = sum(1 for a in state["active"] if a["agent"] in DEVELOPERS)
    return {"limits": limits, "active": state["active"], "queue": state["queue"],
            "free_slots": limits["max_active"] - len(state["active"]),
            "free_developer_slots": limits["max_developers"] - dev_active}
