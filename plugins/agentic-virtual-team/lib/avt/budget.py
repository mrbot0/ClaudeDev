"""Consumo dei token (stato/budget.json, decisione E12) e stima per flusso."""
import json
from pathlib import Path

from . import approvals, clock, config, flows, ledger, paths, scheduler, waves
from .agents import DEFAULT_MODELS, require_agent
from .errors import AvtError
from .locking import atomic_write_text, file_lock
from .result import Detail

SCHEMA_VERSION = 1
DEFAULT_TOKENS = {"haiku": 20000, "sonnet": 60000, "opus": 120000}
TIGHT_PERCENT = 80.0
UNKNOWN_KEY = "n/d"


def _path(root: Path, create: bool = False) -> Path:
    return paths.area_path(root, "stato", create=create) / "budget.json"


def _params(root: Path) -> dict:
    return config.load_parameters(root, scheduler.profile(root))


def _load(root: Path) -> dict:
    path = _path(root)
    if not path.is_file():
        return {"usage": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AvtError("STATE_CORRUPT", f"budget.json illeggibile: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.setdefault("usage", []), list):
        raise AvtError("STATE_CORRUPT", "budget.json: formato non valido.")
    for i, u in enumerate(data["usage"]):
        _check_usage(i, u)
    return data


def _check_usage(i: int, u) -> None:
    if not isinstance(u, dict):
        raise AvtError("STATE_CORRUPT", f"budget.json: usage[{i}] non è una mappa.")
    tokens = u.get("tokens")
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
        raise AvtError("STATE_CORRUPT",
                       f"budget.json: usage[{i}].tokens deve essere un intero >= 0, "
                       f"non {tokens!r}.")
    try:
        clock.parse_iso(str(u.get("at")))
    except AvtError:
        raise AvtError("STATE_CORRUPT",
                       f"budget.json: usage[{i}].at non è una data ISO 8601 con fuso: "
                       f"{u.get('at')!r}.") from None


def _run_usage(root: Path, data: dict) -> list[dict]:
    """Le voci dell'esecuzione corrente: dal `recorded` del flusso, tutte se non c'è flusso."""
    since = flows.run_start(root)
    return [u for u in data["usage"] if clock.at_or_after(u["at"], since)]


def _percent(total: int, limit: int) -> float:
    return round(total * 100 / limit, 1) if limit > 0 else 0.0


def _total(usage: list[dict]) -> int:
    return sum(u["tokens"] for u in usage)


def _wave_or_none(task: str) -> str | None:
    try:
        return ledger.wave_of(task)
    except AvtError:
        return None


def _flow_phase_ids(root: Path) -> set[str]:
    try:
        recorded = flows.load_recorded(root)
    except AvtError as exc:
        if exc.code == "FLOW_NOT_RECORDED":
            return set()
        raise
    phases = (recorded.get("resolved") or {}).get("phases") or []
    return {p["id"] for p in phases if isinstance(p, dict) and "id" in p}


def _infer_model(root: Path, agent: str, task: str) -> str | None:
    seen = [d.get("model") for d in scheduler.done_entries(root)
            if d.get("agent") == agent and d.get("task") == task and d.get("model")]
    return seen[-1] if seen else None


def add(root: Path, agent: str, task: str, tokens: int, model: str | None) -> dict:
    require_agent(agent)
    if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
        raise AvtError("ARGS_INVALID", f"tokens deve essere un intero >= 0, non {tokens!r}")
    wave = _wave_or_none(task)
    if task in approvals.PHASES or task in _flow_phase_ids(root):
        phase = task
    else:
        phase = "sviluppo" if wave else None
    entry = {"agent": agent, "task": task, "model": model or _infer_model(root, agent, task),
             "phase": phase, "wave": wave, "tokens": tokens, "at": clock.iso(clock.now())}
    limit = int(_params(root)["budget.run_max_tokens"])
    path = _path(root, create=True)
    with file_lock(path):
        data = _load(root)
        data["usage"].append(entry)
        total = _total(_run_usage(root, data))
        percent = _percent(total, limit)
        out = {"schema_version": SCHEMA_VERSION, "usage": data["usage"], "total": total,
               "budget": limit, "percent": percent, "tight": percent >= TIGHT_PERCENT}
        atomic_write_text(path, json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    return {"entry": entry, "total": total, "budget": limit, "percent": percent,
            "tight": out["tight"]}


def status(root: Path) -> dict:
    total = _total(_run_usage(root, _load(root)))
    limit = int(_params(root)["budget.run_max_tokens"])
    percent = _percent(total, limit)
    return {"total": total, "budget": limit, "percent": percent,
            "tight": percent >= TIGHT_PERCENT}


def report(root: Path, phase: str | None, wave: str | None) -> dict:
    out: dict = {"by_agent": {}, "by_model": {}, "by_phase": {}, "total": 0}
    for u in _run_usage(root, _load(root)):
        if phase is not None and u.get("phase") != phase:
            continue
        if wave is not None and u.get("wave") != wave:
            continue
        n = u["tokens"]
        for key, value in (("by_agent", u.get("agent")), ("by_model", u.get("model")),
                           ("by_phase", u.get("phase"))):
            label = value or UNKNOWN_KEY
            out[key][label] = out[key].get(label, 0) + n
        out["total"] += n
    return out


def _average_by_agent(root: Path) -> dict[str, int]:
    sums: dict[str, list[int]] = {}
    for u in _load(root)["usage"]:
        sums.setdefault(u.get("agent"), []).append(u["tokens"])
    return {a: round(sum(v) / len(v)) for a, v in sums.items() if v}


def estimate(root: Path, flow: str) -> tuple[dict, list[Detail]]:
    resolved = flows.resolve(root, flow, {})
    params = _params(root)
    limit = int(params["budget.run_max_tokens"])
    max_tasks = int(params["wave.max_tasks"])
    averages = _average_by_agent(root)
    wave_count = len(waves.parse_index(root).get("waves") or []) or 1
    fallback_used = False

    def cost(agent: str) -> int:
        nonlocal fallback_used
        if agent in averages:
            return averages[agent]
        fallback_used = True
        return DEFAULT_TOKENS[DEFAULT_MODELS[agent]]

    phases, total = [], 0
    for phase in resolved["phases"]:
        tokens = cost(phase["lead"]) if phase.get("lead") else 0
        for step in phase["steps"]:
            if step.get("optional") or step.get("condition") is False:
                continue
            tokens += sum(cost(a) for a in step["agents"])
            if step.get("dynamic") == "developers_from_plan":
                tokens += max_tasks * cost("BackendEngineer")
        if phase.get("per_wave"):
            tokens *= wave_count
        phases.append({"id": phase["id"], "tokens": tokens})
        total += tokens
    details = []
    if fallback_used:
        details.append(Detail("NO_HISTORY", "warning",
                              "Nessuno storico per alcuni agenti: stima con i token predefiniti "
                              "per modello (haiku 20000, sonnet 60000, opus 120000)."))
    return ({"phases": phases, "total": total, "budget": limit,
             "percent": _percent(total, limit)}, details)
