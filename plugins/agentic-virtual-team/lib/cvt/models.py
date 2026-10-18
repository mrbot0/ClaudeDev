"""Scelta deterministica del modello per compito (sezione 15 del file 00)."""
import json
from pathlib import Path

from cvt import config, ids, ledger, paths
from cvt.agents import SECURITY, require_agent
from cvt.defaults import MODEL_WEIGHTS
from cvt.errors import CvtError
from cvt.locking import atomic_write_text

TIERS = ("haiku", "sonnet", "opus")
SIGNALS = ("files", "cross_module", "open_design", "risk_tags", "context_size",
           "history", "novelty")
PROTECTED_TASK_TYPES = {"design", "final_review"}


def _number(raw: dict, key: str) -> float:
    value = raw[key]
    if key == "risk_tags" and isinstance(value, (list, tuple, set)):
        return float(len(value))
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    raise CvtError("ARGS_INVALID", f"Segnale '{key}' non numerico: {value!r}")


def normalize_signals(raw: dict) -> tuple[dict[str, float], list[str]]:
    """Riporta i segnali grezzi in 0-1; restituisce (segnali, missing_signals)."""
    out: dict[str, float] = {}
    missing: list[str] = []
    for key in SIGNALS:
        if key not in raw or raw[key] is None:
            out[key] = 0.0
            missing.append(key)
            continue
        n = _number(raw, key)
        if n < 0:
            raise CvtError("ARGS_INVALID", f"Segnale '{key}' negativo: {n}")
        if key == "files":
            out[key] = min(n / 8, 1.0)
        elif key == "risk_tags":
            out[key] = min(n / 2, 1.0)
        elif key == "history":
            out[key] = min(n / 3, 1.0)
        elif key in ("cross_module", "open_design", "novelty"):
            out[key] = 1.0 if n else 0.0
        else:
            out[key] = min(n, 1.0)
    return out, missing


def _profile(root: Path | None) -> str:
    if root is None:
        return "cloud"
    try:
        return str(config.load_project(root).get("profile") or "cloud")
    except CvtError as exc:
        if exc.code == "CONFIG_MISSING":
            return "cloud"
        raise


def _budget_tight(root: Path | None) -> bool:
    if root is None:
        return False
    path = paths.area_path(root, "stato") / "budget.json"
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CvtError("STATE_CORRUPT", f"budget.json illeggibile: {exc}") from exc
    return isinstance(data, dict) and data.get("tight") is True


def _fix_rounds(root: Path | None, task: str) -> tuple[int, bool]:
    """Giri di correzione dal registro della wave; (numero, noto)."""
    if root is None:
        return 0, False
    try:
        wave = ledger.wave_of(task)
    except CvtError:
        return 0, False
    rows = ledger.read(root, wave)
    return sum(1 for r in rows if r["task"] == task and r["event"] == "fix-round"), True


def _tier(name: str, what: str) -> int:
    if name not in TIERS:
        raise CvtError("ARGS_INVALID", f"{what} non valido: {name!r} (atteso haiku|sonnet|opus)")
    return TIERS.index(name)


def select_model(root: Path | None, agent: str, task: str, task_type: str,
                 raw_signals: dict, *, fix_round: int = 0,
                 previous_model: str | None = None, hint: int = 0,
                 hint_reason: str | None = None,
                 budget_tight: bool | None = None) -> dict:
    require_agent(agent)
    if hint not in (-1, 0, 1):
        raise CvtError("ARGS_INVALID", f"hint deve essere +1 o -1, non {hint!r}")
    if hint and not (hint_reason or "").strip():
        raise CvtError("ARGS_INVALID", "Un hint di complessità richiede --hint-reason.")
    raw = dict(raw_signals or {})
    if "history" not in raw or raw["history"] is None:
        rounds, known = _fix_rounds(root, task)
        if known:
            raw["history"] = rounds
    signals, missing = normalize_signals(raw)

    models = config.load_models(root)
    if agent not in models["agents"]:
        raise CvtError("CONFIG_INVALID", f"Nessuna gamma di modelli per l'agente {agent}.")
    lo, _default, hi = (_tier(t, "Gamma") for t in models["agents"][agent])
    if task_type not in models["task_types"]:
        raise CvtError("TASK_TYPE_NOT_ALLOWED",
                       f"Tipo di compito non ammesso: {task_type!r}", status="fail")
    profile = _profile(root)
    params = config.load_parameters(root, profile)

    # 1-2: punteggio e livello base
    score = round(sum(signals[k] * float(params.get(f"models.weights.{k}", MODEL_WEIGHTS[k]))
                      for k in SIGNALS), 2)
    if score < float(params["models.thresholds.sonnet"]):
        level = 0
    elif score < float(params["models.thresholds.opus"]):
        level = 1
    else:
        level = 2
    base = level
    adjustments: list[str] = []

    def move(new: int, label: str) -> None:
        nonlocal level
        clamped = max(0, min(2, new))
        if clamped != level:
            adjustments.append(label)
        else:
            adjustments.append(f"{label} (già al {'massimo' if new > level else 'minimo'})")
        level = clamped

    # 3: tipo di compito
    shift = int(models["task_types"][task_type])
    if shift:
        move(level + shift, f"task_type:{shift:+d}")
    # 4: giro di correzione
    if fix_round >= int(params["fix_loop.escalate_from_round"]):
        prev = _tier(previous_model, "previous_model") if previous_model else level
        new = max(0, min(2, prev + 1))
        if new != level:
            adjustments.append(f"fix_round:{fix_round} -> {TIERS[new]}")
        else:
            adjustments.append(f"fix_round:{fix_round} (nessun cambio)")
        level = new
    # 5: indicazione del responsabile
    if hint:
        move(level + hint, f"hint:{hint:+d} ({hint_reason.strip()})")
    # 6: budget
    tight = _budget_tight(root) if budget_tight is None else budget_tight
    if tight:
        move(level - 1, "budget:-1")
    # 7: pavimenti fissi
    if (agent in SECURITY or task_type in PROTECTED_TASK_TYPES) and level < 1:
        level = 1
        adjustments.append("floor:sonnet")
    # 8: gamma dell'agente
    if level < lo:
        level = lo
        adjustments.append(f"range:min={TIERS[lo]}")
    elif level > hi:
        level = hi
        adjustments.append(f"range:max={TIERS[hi]}")

    final = TIERS[level]
    return {
        "agent": agent, "task": task, "task_type": task_type,
        "signals": signals, "missing_signals": missing, "score": score,
        "base_tier": TIERS[base], "adjustments": adjustments, "final": final,
        "profile": profile, "resolved_model": resolve_alias(root, final, profile),
    }


def resolve_alias(root: Path | None, alias: str, profile: str) -> str:
    if profile == "cloud":
        return alias
    project = config.load_project(root) if root is not None else {}
    local = project.get("local_models") or {}
    if profile == "hybrid":
        cloud_tiers = (project.get("hybrid") or {}).get("cloud_tiers") or ["opus"]
        if alias in cloud_tiers:
            return alias
    elif profile != "local":
        raise CvtError("CONFIG_INVALID", f"Profilo sconosciuto: {profile!r}")
    model = local.get(alias) if isinstance(local, dict) else None
    if not model:
        raise CvtError("CONFIG_INVALID",
                       f"project.yaml: local_models non associa l'alias '{alias}'.")
    return str(model)


def record(root: Path, msel: dict) -> str:
    msel_id = ids.next_id("MSEL", root)
    entry = {"id": msel_id, **msel}
    path = paths.area_path(root, "modelli", create=True) / f"{msel_id}.json"
    atomic_write_text(path, json.dumps(entry, ensure_ascii=False, indent=2) + "\n")
    return msel_id


def load(root: Path, msel_id: str) -> dict:
    path = paths.area_path(root, "modelli") / f"{msel_id}.json"
    if not path.is_file():
        raise CvtError("MSEL_NOT_FOUND", f"Scelta del modello non trovata: {msel_id}",
                       status="fail")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CvtError("STATE_CORRUPT", f"{path.name} illeggibile: {exc}") from exc


def explain(msel: dict) -> str:
    """Spiegazione in italiano, una riga per passo."""
    sig = ", ".join(f"{k}={v:g}" for k, v in msel["signals"].items())
    lines = [
        f"1. Segnali normalizzati: {sig}.",
        f"2. Punteggio {msel['score']} -> livello base {msel['base_tier']}.",
    ]
    if msel.get("missing_signals"):
        lines.append("   Segnali mancanti (valutati 0): " + ", ".join(msel["missing_signals"]) + ".")
    if msel["adjustments"]:
        for i, adj in enumerate(msel["adjustments"], start=3):
            lines.append(f"{i}. Correzione {adj}.")
    else:
        lines.append("3. Nessuna correzione applicata.")
    lines.append(f"Esito: {msel['final']} (profilo {msel['profile']}, "
                 f"modello {msel['resolved_model']}) per {msel['agent']} su {msel['task']}.")
    return "\n".join(lines)
