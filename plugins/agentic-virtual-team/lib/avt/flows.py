"""Profili dei flussi (config/profiles.yaml): lettura, condizioni `when`, risoluzione."""

import json
import re
from datetime import datetime
from pathlib import Path

from avt import clock, config, paths
from avt.agents import AGENTS
from avt.defaults import DEFAULT_MODEL_RANGES, TASK_TYPE_SHIFT
from avt.errors import AvtError
from avt.locking import atomic_write_text, file_lock
from avt.text import clip

# Modelli di configurazione copiati da `init` (E4): <plugin>/skills/orchestrate-flow/templates.
TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "skills" / "orchestrate-flow" / "templates"

# File di config/ creati da `init`, nell'ordine di creazione.
CONFIG_FILES = ("project.yaml", "profiles.yaml", "routing.yaml", "models.yaml")

# Fatti che si conoscono solo a runtime (E2): si forniscono con --fact nome=valore.
RUNTIME_FACTS = ("wave", "smoke_tests_requested", "architecture_changed",
                 "browser_tests_requested")

# Chiavi di primo livello di project.yaml (00 §9): un percorso `when` è valido se parte da una di queste.
PROJECT_KEYS = ("schema_version", "name", "language", "profile", "stack", "checks",
                "environments", "dast_allowlist", "mcp", "plugins", "local_models",
                "hybrid", "user_approvals", "tools", "environment")

GATES = ("approval", "notification", "wave_exit", "none")
PHASE_KEYS = {"id", "lead", "steps", "gate", "gate_when", "per_wave"}
STEP_KEYS = {"parallel", "instances", "optional", "when", "priority", "plus_routing",
             "developers_from_plan"}

_NAME = r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*"
_COMPARE = re.compile(rf"^({_NAME})\s*(==|!=)\s*(\S+)$")
_BARE = re.compile(rf"^({_NAME})$")
_TRUE = ("true", "yes", "1", "si", "sì")


MAX_PREVIOUS = 20  # esecuzioni chiuse senza nulla di aperto conservate in flusso.json: le più recenti
MAX_ABANDONED = 40  # esecuzioni abbandonate conservate; oltre, `previous_lost` conta quelle perse
MAX_OPEN = 20  # voci aperte conservate per esecuzione
MAX_REASON = 300


def _invalid(expr: str, why: str) -> AvtError:
    return AvtError("CONDITION_INVALID", f"Condizione non valida '{expr}': {why}", status="fail")


def _as_text(value) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _lookup(project: dict, dotted: str) -> str:
    """Valore testuale di un percorso di project.yaml; assente = `none`."""
    cur = project
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return "none"
        cur = cur[part]
    return _as_text(cur)


def evaluate(expr: str, project: dict, facts: dict[str, str]) -> bool | str:
    """Valuta una condizione `when`: True, False oppure "runtime" (fatto non fornito)."""
    text = (expr or "").strip()
    m = _COMPARE.match(text)
    if m:
        name, op, expected = m.groups()
    else:
        m = _BARE.match(text)
        if not m:
            raise _invalid(expr, "fuori grammatica (<nome> == <valore>, <nome> != <valore> o <nome>)")
        name, op, expected = m.group(1), None, None
    if name in RUNTIME_FACTS:
        if name not in facts:
            return "runtime"
        actual = str(facts[name])
    elif name.split(".")[0] in PROJECT_KEYS:
        actual = _lookup(project, name)
    else:
        raise _invalid(expr, f"'{name}' non è un percorso di project.yaml né un fatto di esecuzione")
    if op is None:
        return actual.strip().lower() in _TRUE
    return (actual == expected) if op == "==" else (actual != expected)


def runtime_fact(expr: str | None) -> str | None:
    """Il fatto di esecuzione da cui dipende una condizione `when`, None se non ne usa."""
    match = re.match(_NAME, (expr or "").strip())
    return match.group(0) if match and match.group(0) in RUNTIME_FACTS else None


def _bad(path: Path, message: str) -> AvtError:
    return AvtError("CONFIG_INVALID", f"{path}: {message}")


def _agent_list(path: Path, where: str, value) -> list[str]:
    if not isinstance(value, list):
        raise _bad(path, f"{where}: serve una lista di agenti.")
    for name in value:
        if not isinstance(name, str) or name not in AGENTS:
            raise _bad(path, f"{where}: agente sconosciuto {name!r}.")
    return list(value)


def _parse_step(path: Path, where: str, raw) -> dict:
    step = {"agents": [], "parallel": False, "optional": False, "instances": None,
            "priority": None, "dynamic": None, "when": None}
    if isinstance(raw, list):
        step["agents"] = _agent_list(path, where, raw)
        return step
    if not isinstance(raw, dict):
        raise _bad(path, f"{where}: un passo è una lista di agenti o una mappa.")
    extra = set(raw) - STEP_KEYS
    if extra:
        raise _bad(path, f"{where}: chiavi non ammesse {sorted(extra)}.")
    if "parallel" in raw:
        step["agents"] = _agent_list(path, where, raw["parallel"])
        step["parallel"] = True
    if raw.get("developers_from_plan"):
        if "parallel" in raw:
            raise _bad(path, f"{where}: developers_from_plan non si combina con parallel.")
        step["dynamic"] = "developers_from_plan"
    elif "parallel" not in raw:
        raise _bad(path, f"{where}: serve 'parallel' o 'developers_from_plan'.")
    if raw.get("plus_routing"):
        if "parallel" not in raw:
            raise _bad(path, f"{where}: plus_routing richiede parallel.")
        step["dynamic"] = "plus_routing"
    if "optional" in raw:
        if not isinstance(raw["optional"], bool):
            raise _bad(path, f"{where}: optional deve essere true o false.")
        step["optional"] = raw["optional"]
    if "instances" in raw:
        if not isinstance(raw["instances"], str):
            raise _bad(path, f"{where}: instances deve essere un testo.")
        step["instances"] = raw["instances"]
    if "priority" in raw:
        pr = raw["priority"]
        if isinstance(pr, bool) or not isinstance(pr, int):
            raise _bad(path, f"{where}: priority deve essere un intero.")
        step["priority"] = pr
    if "when" in raw:
        if not isinstance(raw["when"], str):
            raise _bad(path, f"{where}: when deve essere un testo.")
        step["when"] = raw["when"]
    return step


def _parse_phase(path: Path, where: str, raw) -> dict:
    if not isinstance(raw, dict):
        raise _bad(path, f"{where}: una fase è una mappa.")
    extra = set(raw) - PHASE_KEYS
    if extra:
        raise _bad(path, f"{where}: chiavi non ammesse {sorted(extra)}.")
    pid = raw.get("id")
    if not isinstance(pid, str) or not pid:
        raise _bad(path, f"{where}: manca 'id'.")
    where = f"{where} ({pid})"
    lead = raw.get("lead")
    if lead is not None and (not isinstance(lead, str) or lead not in AGENTS):
        raise _bad(path, f"{where}: responsabile sconosciuto {lead!r}.")
    gate = raw.get("gate")
    gate = "none" if gate is None else gate
    if gate not in GATES:
        raise _bad(path, f"{where}: gate {gate!r} non ammesso ({', '.join(GATES)}).")
    gate_when = raw.get("gate_when")
    if gate_when is not None and not isinstance(gate_when, str):
        raise _bad(path, f"{where}: gate_when deve essere un testo.")
    per_wave = raw.get("per_wave", False)
    if not isinstance(per_wave, bool):
        raise _bad(path, f"{where}: per_wave deve essere true o false.")
    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, list):
        raise _bad(path, f"{where}: 'steps' deve essere una lista.")
    steps = [_parse_step(path, f"{where}, passo {i}", s) for i, s in enumerate(steps_raw, 1)]
    return {"id": pid, "lead": lead, "per_wave": per_wave, "gate": gate,
            "gate_when": gate_when, "steps": steps}


def _profiles_path(root: Path) -> Path:
    return paths.area_path(root, "config") / "profiles.yaml"


def load_profiles(root: Path) -> dict:
    """Legge config/profiles.yaml e lo normalizza: {flusso: {"phases": [...]}}."""
    path = _profiles_path(root)
    if not path.is_file():
        raise AvtError("CONFIG_MISSING", f"File di configurazione mancante: {path}",
                       status="not_run")
    return _parse_profiles(path)


def phase_ids(root: Path) -> set[str]:
    """ID delle fasi di tutti i flussi: profili del progetto, o il modello del plugin se mancano."""
    path = _profiles_path(root)
    profiles = _parse_profiles(path if path.is_file() else TEMPLATES_DIR / "profiles.yaml")
    return {phase["id"] for flow in profiles.values() for phase in flow["phases"]}


def _parse_profiles(path: Path) -> dict:
    data = config.load_yaml(path)
    flows_raw = data.get("flows")
    if not isinstance(flows_raw, dict):
        raise _bad(path, "'flows' deve essere una mappa.")
    out: dict = {}
    for name, flow in flows_raw.items():
        if not isinstance(flow, dict) or not isinstance(flow.get("phases"), list):
            raise _bad(path, f"flusso {name}: serve 'phases' come lista.")
        phases = [_parse_phase(path, f"flusso {name}, fase {i}", p)
                  for i, p in enumerate(flow["phases"], 1)]
        ids = [p["id"] for p in phases]
        if len(ids) != len(set(ids)):
            raise _bad(path, f"flusso {name}: ID di fase duplicati.")
        out[str(name)] = {"phases": phases}
    return out


def load_project_or_empty(root: Path) -> dict:
    """`config/project.yaml` letto, oppure `{}` se il file non c'è."""
    path = paths.area_path(root, "config") / "project.yaml"
    return config.load_yaml(path) if path.is_file() else {}


_load_project_or_empty = load_project_or_empty


def resolve(root: Path, flow: str, facts: dict[str, str]) -> dict:
    """Fasi e passi del flusso con le condizioni `when` valutate."""
    profiles = load_profiles(root)
    if flow not in profiles:  # un `profiles.yaml` copiato prima che il flusso esistesse
        profiles = _parse_profiles(TEMPLATES_DIR / "profiles.yaml")
    if flow not in profiles:
        raise AvtError("FLOW_UNKNOWN", f"Flusso non disponibile nel nucleo: {flow}", status="fail")
    project = load_project_or_empty(root)
    phases, skipped = [], []
    for phase in profiles[flow]["phases"]:
        steps = []
        for step in phase["steps"]:
            cond = evaluate(step["when"], project, facts) if step["when"] else True
            if cond is False:
                skipped.append({"phase": phase["id"], "agents": step["agents"],
                                "when": step["when"]})
                continue
            steps.append({**step, "agents": list(step["agents"]), "condition": cond})
        phases.append({**phase, "steps": steps})
    return {"id": flow, "phases": phases, "skipped": skipped}


def _flusso_path(root: Path) -> Path:
    return paths.area_path(root, "stato") / "flusso.json"


def msel_number(path: Path) -> int:
    """Il numero di `MSEL-nnnn.json`, 0 se il nome è un altro."""
    match = re.fullmatch(r"MSEL-([0-9]+)", path.stem)
    return int(match.group(1)) if match else 0


def record(root: Path, flow: str, facts: dict, resolved: dict, restart: str | None = None) -> Path:
    """Scrive stato/flusso.json (E1) e inizia una nuova esecuzione. Rifiuta con lavori attivi o un fermo;
    con lavori in coda o approvazioni di fase aperte vuole il motivo in `restart`. L'esecuzione che
    finisce resta in `previous`."""
    if restart is not None:
        restart = " ".join(restart.split())[:MAX_REASON]
        if not restart:
            raise AvtError("ARGS_INVALID", "--restart vuole un motivo")
    path = _flusso_path(root)
    with file_lock(path):
        previous, lost = _close_run(root, path, restart)
        last = max(map(msel_number, paths.area_path(root, "modelli").glob("MSEL-*.json")), default=0)
        doc = {"schema_version": 1, "flow": flow, "recorded": clock.iso(clock.now()),
               "facts": dict(facts), "resolved": resolved, "last_msel": last, "previous": previous,
               "previous_lost": lost}
        atomic_write_text(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    return path


def _close_run(root: Path, path: Path, restart: str | None) -> tuple[list[dict], int]:
    """Controlla che l'esecuzione corrente si possa chiudere e restituisce le precedenti, con il numero
    di quelle abbandonate, mai riportate da un audit, che non ci stanno più."""
    from avt import approvals, releases, scheduler  # qui e non in testa: usano questo modulo
    halt = scheduler.halt_info(root)
    if halt is not None:
        raise AvtError("FLOW_HALTED", f"Flusso fermo{scheduler.halt_reason(halt)}: una nuova esecuzione "
                       "non toglie il fermo, serve il comando resume", status="fail")
    state = scheduler.status_view(root)
    active = [f"{e['agent']} su {e['task']}" for e in state["active"]]
    if active:
        raise AvtError("FLOW_OPEN", f"Lavori ancora attivi: {_some(active)}. Aspettane la fine; se un "
                       "agente non risponde più chiudi la sua voce con `scheduler.py done --status error`",
                       status="fail")
    if not path.is_file() and not _has_flow_traces(root, state["queue"]):
        return [], 0
    left, old, since = [], {}, None
    try:
        old = load_recorded(root)
        since = recorded_at(old)
    except AvtError as exc:
        left.append(f"flusso.json {'illeggibile' if path.is_file() else 'assente'} ({exc.code})")
    left += [f"{e['agent']} su {e['task']} in coda" for e in state["queue"]]
    try:
        left += [f"rilascio di {clip(r['version'], 40)} in {clip(r['env'], 40)} non concluso"
                 for r in releases.open_releases(root)]
    except AvtError as exc:
        left.append(f"registro dei rilasci illeggibile ({exc.code})")
    covered: set[str] = set()
    for phase in sorted(approvals.PHASES, key=lambda p: p not in approvals.GATE_PHASES):
        if phase in covered:
            continue
        covered.update(approvals.GATE_PHASES.get(phase, ()))
        try:
            apr = approvals.latest(root, phase, since=since)
        except AvtError as exc:
            left.append(f"approvazioni illeggibili: {exc.message}")
            break
        if apr is not None and apr.get("answer") in (None, approvals.REJECT):
            how = "senza risposta" if apr.get("answer") is None else "respinta"
            left.append(f"{apr['id']} ({apr['phase']}) {how}")
    if left and restart is None:
        raise AvtError("FLOW_OPEN", f"L'esecuzione corrente ha ancora: {_some(left)}. Chiudi ciò che resta, "
                       "oppure, se l'utente vuole abbandonarla, ripeti con --restart \"<motivo>\"",
                       status="fail")
    for item in state["queue"]:  # altrimenti il lavoro abbandonato partirebbe nel nuovo flusso
        scheduler.cancel(root, item["agent"], item["task"], f"esecuzione abbandonata: {restart}")
    log, lost = old.get("previous"), old.get("previous_lost")
    run = {"flow": old.get("flow"), "started": old.get("recorded") if since else None,
           "ended": clock.iso(clock.now()), "reason": restart, "open": left[:MAX_OPEN]}
    runs = [*(r for r in (log if isinstance(log, list) else []) if isinstance(r, dict)), run]
    abandoned = [r for r in runs if r.get("open")]
    dropped = abandoned[:-MAX_ABANDONED]
    out = dropped + [r for r in runs if not r.get("open")][:-MAX_PREVIOUS]
    return [r for r in runs if not any(r is o for o in out)], \
        (lost if isinstance(lost, int) else 0) + sum(not r.get("reported") for r in dropped)


def _has_flow_traces(root: Path, queue: list[dict]) -> bool:
    """Lo stato ha lavori, anche annullati, o `approval` di fase: un flusso c'è stato. Solo la posta
    (task `mail`) e le `action` non hanno bisogno di un flusso."""
    from avt import approvals, scheduler
    if any(e.get("task") != "mail" for e in [*queue, *scheduler.done_entries(root),
                                             *scheduler.cancelled_entries(root)]):
        return True
    try:
        return any(approvals.latest(root, phase) for phase in approvals.PHASES)
    except AvtError:
        return True  # voci illeggibili: `_close_run` dice quali


def _run_key(run: dict) -> tuple:
    return run.get("started"), run.get("ended"), run.get("reason")


def mark_reported(root: Path, runs: list[dict], lost: int) -> None:
    """Un audit scritto ha riportato queste esecuzioni abbandonate e `lost` di quelle perse: `reported`
    ne conserva l'ora. Ciò che si è aggiunto dopo la valutazione resta da riportare."""
    keys = {_run_key(run) for run in runs}
    path = _flusso_path(root)
    with file_lock(path):
        data = load_recorded(root)
        for run in data["previous"]:
            if run["open"] and _run_key(run) in keys:
                run.setdefault("reported", clock.iso(clock.now()))
        data["previous_lost"] = max(0, (data.get("previous_lost") or 0) - lost)
        atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _some(items: list[str]) -> str:
    more = f" e altri {len(items) - 5}" if len(items) > 5 else ""
    return ", ".join(items[:5]) + more


def load_recorded(root: Path) -> dict:
    """Legge stato/flusso.json; assente -> FLOW_NOT_RECORDED (not_run)."""
    path = _flusso_path(root)
    if not path.is_file():
        raise AvtError("FLOW_NOT_RECORDED", f"Nessun flusso registrato: {path}", status="not_run")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AvtError("CONFIG_INVALID", f"File di stato illeggibile {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise AvtError("CONFIG_INVALID", f"{path}: attesa una mappa.")
    return data


def is_port(root: Path) -> bool:
    """Il flusso registrato è `port`? Senza flusso no; un `flusso.json` illeggibile solleva."""
    try:
        return load_recorded(root).get("flow") == "port"
    except AvtError as exc:
        if exc.code != "FLOW_NOT_RECORDED":
            raise
        return False


def record_fact(root: Path, facts: dict[str, str], by: str, change: str | None = None) -> list[str]:
    """Aggiunge fatti sì/no al flusso registrato senza iniziare una nuova esecuzione; restituisce i
    nomi cambiati. Ogni scrittura resta in `fact_log` (chi, quando, valore di prima). Un valore opposto
    a quello registrato vuole un motivo in `change`; non può mai togliere l'approvazione di una fase."""
    if by not in AGENTS:
        raise AvtError("ARGS_INVALID", f"--by: agente sconosciuto {by!r}")
    if change is not None and not change.strip():
        raise AvtError("ARGS_INVALID", "--change vuole un motivo")
    for name, value in facts.items():
        if name == "wave":
            raise AvtError("ARGS_INVALID", "'wave' cambia a ogni wave: non è un fatto dell'esecuzione")
        if value not in ("true", "false"):
            raise AvtError("ARGS_INVALID", f"--fact {name}: attesi 'true' o 'false', non {value!r}")
    path = _flusso_path(root)
    if not path.is_file():
        load_recorded(root)  # FLOW_NOT_RECORDED, senza creare il file del lock
    with file_lock(path):
        data = load_recorded(root)
        resolved = data.get("resolved")
        current, log = data.setdefault("facts", {}), data.setdefault("fact_log", [])
        if not isinstance(resolved, dict) or not isinstance(resolved.get("phases"), list) \
                or not isinstance(current, dict) or not isinstance(log, list):
            raise AvtError("CONFIG_INVALID", f"{path}: flusso registrato non valido.")
        same = {n for n, v in facts.items() if n in current
                and (str(current[n]).strip().lower() in _TRUE) == (v == "true")}
        changed = [n for n in facts if n not in same]
        opposite = [n for n in changed if n in current]
        if opposite and change is None:
            raise AvtError("FACT_CONFLICT", f"{opposite[0]} è già registrato come "
                           f"{current[opposite[0]]!r}: per cambiarlo serve --change con il motivo",
                           status="fail")
        dropped = _drops_approval(resolved, current, {**current, **facts})
        if dropped:
            raise AvtError("FACT_CONFLICT", f"un fatto non toglie l'approvazione della fase {dropped}, "
                           "nemmeno con --change: serve una nuova approvazione dell'utente",
                           status="fail")
        for name in changed:
            log.append({"name": name, "value": facts[name], "previous": current.get(name),
                        "at": clock.iso(clock.now()), "by": by, "reason": change})
            current[name] = facts[name]
        if changed:
            _apply_facts(resolved, current, set(changed))
            atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return changed


def has_wave_plan(recorded: dict) -> bool:
    """Il flusso lavora su un piano di wave; in `fix` e `review` `W01` è solo un'etichetta."""
    resolved = recorded.get("resolved")
    phases = resolved.get("phases") if isinstance(resolved, dict) else None
    return any(isinstance(p, dict) and (p.get("per_wave") or p.get("gate") == "wave_exit")
               for p in phases or [])


def _drops_approval(resolved: dict, before: dict, after: dict) -> str | None:
    """La prima fase la cui approvazione serviva con i fatti `before` e non con `after`."""
    for phase in resolved["phases"]:
        when = phase.get("gate_when")
        if phase.get("gate") == "approval" and runtime_fact(when) \
                and evaluate(when, {}, before) is True and evaluate(when, {}, after) is False:
            return phase["id"]
    return None


def _apply_facts(resolved: dict, facts: dict, names: set[str]) -> None:
    """Rivaluta i passi che dipendono dai fatti cambiati. Un passo escluso resta al suo posto con
    `condition` falsa; uno escluso alla registrazione, se ora serve, torna in fondo alla fase."""
    for phase in resolved["phases"]:
        for step in phase.get("steps") or []:
            if runtime_fact(step.get("when")) in names:
                step["condition"] = evaluate(step["when"], {}, facts)
        kept = []
        for item in resolved.get("skipped") or []:
            if item.get("phase") == phase["id"] and runtime_fact(item.get("when")) in names \
                    and evaluate(item["when"], {}, facts) is True:
                phase["steps"].append({"agents": item["agents"], "parallel": False, "optional": False,
                                       "instances": None, "priority": None, "dynamic": None,
                                       "when": item["when"], "condition": True})
            else:
                kept.append(item)
        resolved["skipped"] = kept


def recorded_at(recorded: dict) -> datetime:
    """Inizio del flusso registrato (campo `recorded` di stato/flusso.json)."""
    try:
        return clock.parse_iso(str(recorded.get("recorded")))
    except AvtError as exc:
        raise AvtError("CONFIG_INVALID",
                       f"stato/flusso.json: campo 'recorded' non valido: {exc.message}") from None


def run_start(root: Path) -> datetime | None:
    """Inizio dell'esecuzione corrente (flusso registrato), oppure None se non c'è un flusso."""
    try:
        return recorded_at(load_recorded(root))
    except AvtError as exc:
        if exc.code == "FLOW_NOT_RECORDED":
            return None
        raise


def project_slug(root: Path) -> str:
    """Nome della cartella del progetto in kebab-case: solo [a-z0-9], un solo `-` tra i gruppi."""
    return re.sub(r"[^a-z0-9]+", "-", root.name.lower()).strip("-")


def models_yaml_text() -> str:
    """Testo di config/models.yaml con le gamme e gli spostamenti predefiniti."""
    lines = ["schema_version: 1",
             "defaults: {min: haiku, default: sonnet, max: opus}",
             "agents:"]
    for name, (low, default, high) in DEFAULT_MODEL_RANGES.items():
        lines.append(f"  {name}: {{min: {low}, default: {default}, max: {high}}}")
    lines.append("task_types:")
    for name, shift in TASK_TYPE_SHIFT.items():
        lines.append(f"  {name}: {shift}")
    return "\n".join(lines) + "\n"


def _template_text(filename: str, root: Path) -> str:
    if filename == "models.yaml":
        return models_yaml_text()
    text = (TEMPLATES_DIR / filename).read_text(encoding="utf-8")
    return text.replace("{name}", project_slug(root)) if filename == "project.yaml" else text


def init_config(root: Path) -> dict:
    """Crea i file di config/ mancanti senza sovrascrivere quelli esistenti (E4)."""
    config_dir = paths.area_path(root, "config", create=True)
    created, existing = [], []
    for filename in CONFIG_FILES:
        target = config_dir / filename
        if target.exists():
            existing.append(filename)
            continue
        atomic_write_text(target, _template_text(filename, root))
        created.append(filename)
    return {"created": created, "existing": existing}
