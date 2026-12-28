"""Piani di assegnazione dei responsabili (sezione 6.2 del file 00): regole E6 ed E7."""

from pathlib import Path

from avt import config, waves
from avt.agents import AGENTS
from avt.errors import AvtError
from avt.result import Detail

LEAD_GROUPS: dict[str, frozenset[str]] = {
    "ProductLead": frozenset({"prodotto", "business"}),
    "ArchitectureLead": frozenset({"architettura"}),
    "DevelopmentLead": frozenset({"sviluppo", "specialisti", "porting"}),
    "QualityLead": frozenset({"qualita"}),
    "DeliveryLead": frozenset({"rilascio"}),
    "PortingLead": frozenset({"porting"}),
}
SHARED_GROUPS = frozenset({"pool", "contesto", "browser", "studio"})
LEAD_EXTRA: dict[str, frozenset[str]] = {
    "ProductLead": frozenset({"ProductAnalytics", "BIReporting"}),
    "ArchitectureLead": frozenset({"CloudPlatformEngineer", "CloudCostFinOps", "AIIntegration", "EmbeddedIoT",
                                   "MLEngineer"}),
    "DevelopmentLead": frozenset({"CIPipelineEngineer", "ContainerOrchestration", "InfrastructureProvisioning"}),
    "QualityLead": frozenset({"TechnicalWriter", "SupplyChainSecurity", "WebPerformanceSEO", "ProductAnalytics"}),
    "PortingLead": frozenset({"WavePlanner"}),
    "DeliveryLead": frozenset({"PlaywrightTest", "DynamicSecurityTesting", "OnPremInfrastructure",
                               "WebPerformanceSEO"}),
}
PROTECTED_TASK_TYPES = frozenset({"design", "final_review"})
_NEVER_ASSIGNED_GROUPS = frozenset({"manager", "supervisione"})


def allowed(lead: str, agent: str) -> bool:
    """E6: l'agente può comparire nel piano del responsabile `lead`."""
    if agent not in AGENTS:
        return False
    if lead == "EngineeringManager":
        return agent != "OversightMonitor"
    if lead not in LEAD_GROUPS:
        return False
    group = AGENTS[agent]
    if group in _NEVER_ASSIGNED_GROUPS:
        return False
    return (group in LEAD_GROUPS[lead] or group in SHARED_GROUPS
            or agent in LEAD_EXTRA.get(lead, frozenset()))


def task_type_allowed(models: dict, agent: str, task_type: str) -> bool:
    """E7: tipo noto e, per i tipi protetti, predefinito dell'agente diverso da haiku."""
    if task_type not in models["task_types"]:
        return False
    if task_type in PROTECTED_TASK_TYPES:
        rng = models["agents"].get(agent)
        if rng is not None and rng[1] == "haiku":
            return False
    return True


def _err(code: str, message: str, where: str | None) -> Detail:
    return Detail(code, "error", message, where)


def _cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    """Componenti fortemente connesse con un ciclo (Tarjan), limitate ai nodi del grafo."""
    index, low, stack, on, out = {}, {}, [], set(), []
    counter = [0]

    def visit(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in graph[v]:
            if w not in graph:
                continue
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1 or v in graph[v]:
                out.append(sorted(comp))

    for v in graph:
        if v not in index:
            visit(v)
    return out


def _reachable(graph: dict[str, list[str]], start: str) -> set[str]:
    seen, todo = set(), list(graph.get(start, []))
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        todo.extend(graph.get(n, []))
    return seen


def _phase_order(rows: list[dict], phase: str) -> list[Detail]:
    """Assegnazioni con l'ID della fase: l'ordine lo dà `step` (stesso numero = in parallelo) o, se
    nessuna ce l'ha, quello dell'elenco."""
    out, steps, pairs = [], {}, set()
    with_step = [a for a in rows if a.get("step") is not None]
    if with_step and len(with_step) != len(rows):
        out.append(_err("PLAN_INVALID", "'step' va su tutte le assegnazioni della fase o su nessuna", phase))
    for a in rows:
        step, agent = a.get("step"), a.get("agent")
        if a.get("depends_on"):
            out.append(_err("PLAN_INVALID", f"{agent}: tra agenti della stessa fase l'ordine si scrive "
                            "con 'step', non con 'depends_on'", phase))
        if step is None:
            key = (agent, str(a.get("done_when")))
            if key in pairs:
                out.append(_err("PLAN_INVALID", f"Assegnazione ripetuta: {agent} con lo stesso "
                                "done_when", phase))
            pairs.add(key)
            continue
        if not isinstance(step, int) or isinstance(step, bool) or step < 1:
            out.append(_err("PLAN_INVALID", f"{agent}: 'step' deve essere un intero da 1 in su", phase))
            continue
        agents, owner = steps.setdefault(step, (set(), {}))
        if agent in agents:
            out.append(_err("PLAN_INVALID", f"{agent} compare due volte nel passo {step}", phase))
        agents.add(agent)
        files = a["files"] if isinstance(a.get("files"), list) else []
        for name in dict.fromkeys(map(str, files)):
            other = owner.setdefault(name, agent)
            if other != agent:
                out.append(_err("FILE_OVERLAP_PARALLEL",
                                f"{other} e {agent} toccano {name} nello stesso passo {step}", phase))
    return out


def validate(root: Path, plan: dict, lead: str) -> list[Detail]:
    details: list[Detail] = []
    if plan.get("lead") != lead:
        details.append(_err("PLAN_INVALID",
                            f"Il piano è di {plan.get('lead')!r}, atteso {lead!r}", None))
    assignments = plan.get("assignments")
    if not isinstance(assignments, list):
        details.append(_err("PLAN_INVALID", "'assignments' deve essere un elenco", None))
        return details
    models = config.load_models(root)

    graph: dict[str, list[str]] = {}
    files_by_task: dict[str, list[str]] = {}
    wave = None
    wave_failed = False
    seen: set[str] = set()
    phase, phase_rows = plan.get("phase"), []
    for i, a in enumerate(assignments):
        if not isinstance(a, dict):
            details.append(_err("PLAN_INVALID", f"assignments[{i}] non è una mappa", None))
            continue
        task, agent, ttype = a.get("task"), a.get("agent"), a.get("task_type")
        if isinstance(task, int) and not isinstance(task, bool):
            task = str(task)
        bad = [(k, v) for k, v in (("task", task), ("agent", agent))
               if v is not None and not isinstance(v, str)]
        if bad:
            details.append(_err("PLAN_INVALID",
                                "; ".join(f"'{k}' deve essere un testo, non {v!r}" for k, v in bad),
                                f"assignments[{i}]"))
            continue
        where = task if task else f"assignments[{i}]"
        missing = [k for k in ("task", "agent", "task_type") if not a.get(k)]
        if missing:
            details.append(_err("PLAN_INVALID", f"Campi mancanti: {', '.join(missing)}", where))
        if not a.get("done_when"):
            details.append(_err("MISSING_DONE_WHEN", "done_when assente o vuoto", where))
        shared = bool(task) and task == phase  # gli agenti di una fase ne condividono l'ID
        if shared:
            phase_rows.append(a)
        elif task:
            if task in seen:
                details.append(_err("PLAN_INVALID", f"ID di task ripetuto: {task}", where))
            seen.add(task)
            deps = a.get("depends_on") or []
            if not isinstance(deps, list):
                details.append(_err("PLAN_INVALID", "depends_on deve essere un elenco", where))
                deps = []
            graph.setdefault(task, [])
            graph[task] = list(dict.fromkeys(graph[task] + [str(d) for d in deps]))
        if agent:
            if agent not in AGENTS:
                details.append(_err("AGENT_UNKNOWN", f"Agente sconosciuto: {agent}", where))
            elif not allowed(lead, agent):
                details.append(_err("AGENT_NOT_IN_GROUP",
                                    f"{lead} non può assegnare {agent} (gruppo {AGENTS[agent]})",
                                    where))
            elif ttype and not task_type_allowed(models, agent, str(ttype)):
                details.append(_err("TASK_TYPE_NOT_ALLOWED",
                                    f"Tipo di compito {ttype!r} non ammesso per {agent}", where))
            reason = a.get("reason")
            if AGENTS.get(agent) == "specialisti" and not (isinstance(reason, str) and reason.strip()):
                details.append(_err("PLAN_INVALID", f"{agent} è uno specialista: scrivi in 'reason' perché il software lo "
                                    "richiede (requisito, ADR o componente)", where))
        if not task or shared:
            continue
        if isinstance(a.get("files"), list):
            files_by_task[task] = [str(f) for f in a["files"]]
        elif plan.get("wave") and not wave_failed:
            if wave is None:
                try:
                    wave = waves.parse_wave(waves.find_wave(root, str(plan["wave"])))
                except AvtError as exc:
                    wave_failed = True
                    details.append(_err(exc.code, exc.message, str(plan["wave"])))
            if wave is not None and task in wave.tasks:
                files_by_task[task] = wave.tasks[task].files
                details.extend(_err("PLAN_INVALID", f"Task {task} nel file di wave: {problem}", task)
                               for problem in wave.tasks[task].problems)

    details.extend(_phase_order(phase_rows, phase))
    for comp in _cycles(graph):
        details.append(_err("DEPENDENCY_CYCLE", f"Ciclo di dipendenze: {' -> '.join(comp)}",
                            comp[0]))

    reach = {t: _reachable(graph, t) for t in graph}
    ids = [t for t in files_by_task if t in graph]
    for n, a_id in enumerate(ids):
        for b_id in ids[n + 1:]:
            if b_id in reach[a_id] or a_id in reach[b_id]:
                continue
            for f in dict.fromkeys(files_by_task[a_id]):
                if f in files_by_task[b_id]:
                    details.append(_err(
                        "FILE_OVERLAP_PARALLEL",
                        f"{a_id} e {b_id} toccano {f} senza dipendere l'uno dall'altro", a_id))
    return details
