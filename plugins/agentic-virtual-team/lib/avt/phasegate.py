"""Gate di fase (file 01 sezione 2.1, decisione E5)."""
from datetime import datetime
from pathlib import Path

from . import approvals, clock, findings, flows, portgate, scheduler, trace, wavegate
from .errors import AvtError
from .result import Detail


def _phase(recorded: dict, phase_id: str) -> dict:
    resolved = recorded.get("resolved")
    phases = resolved.get("phases") if isinstance(resolved, dict) else None
    for phase in phases or []:
        if isinstance(phase, dict) and phase.get("id") == phase_id:
            return phase
    raise AvtError("PHASE_UNKNOWN", f"Fase assente nel flusso registrato: {phase_id}",
                   status="fail")


def _required(phase: dict) -> tuple[list[str], list[str]]:
    """(agenti richiesti, agenti con condizione runtime), senza doppioni e in ordine."""
    required: list[str] = []
    runtime: list[str] = []
    if phase.get("lead"):
        required.append(phase["lead"])
    for step in phase.get("steps") or []:
        if step.get("optional") or step.get("dynamic") or step.get("condition") is False:
            continue
        target = runtime if step.get("condition") == "runtime" else required
        target.extend(a for a in step.get("agents") or [] if a not in target)
    required = list(dict.fromkeys(required))
    runtime = [a for a in dict.fromkeys(runtime) if a not in required]
    return required, runtime


def _effective_gate(root: Path, phase: dict, facts: dict) -> tuple[str, list[Detail]]:
    gate = phase.get("gate") or "none"
    when = phase.get("gate_when")
    if gate == "none" or not when:
        return gate, []
    try:
        value = flows.evaluate(when, flows.load_project_or_empty(root), facts)
    except AvtError as exc:
        if exc.code != "CONDITION_INVALID":
            raise
        return gate, [Detail("CONDITION_INVALID", "error", exc.message, phase["id"])]
    return ("none" if value is False else gate), []


def _approval_details(phase_id: str, apr: dict | None) -> list[Detail]:
    if apr is None:
        return [Detail("APPROVAL_PENDING", "error",
                       f"Nessuna approvazione richiesta per la fase {phase_id} "
                       f"nell'esecuzione corrente del flusso")]
    if apr.get("answer") is None:
        return [Detail("APPROVAL_PENDING", "error",
                       f"{apr['id']} è in attesa di risposta", apr["id"])]
    if apr["answer"] == approvals.REJECT:
        return [Detail("APPROVAL_NEGATIVE", "error",
                       f"{apr['id']}: l'utente ha respinto la fase", apr["id"])]
    return []


def check(root: Path, phase_id: str, wave: str | None) -> tuple[list[Detail], dict]:
    """Dettagli del gate (con gravità) e riepilogo `{gate, required, done, runtime}`."""
    recorded = flows.load_recorded(root)
    since = flows.recorded_at(recorded)  # contano solo lavoro e APR dell'esecuzione corrente
    phase = _phase(recorded, phase_id)
    facts = recorded.get("facts") if isinstance(recorded.get("facts"), dict) else {}
    gate, details = _effective_gate(root, phase, facts)
    if gate == "wave_exit" and not wave:
        raise AvtError("ARGS_INVALID", f"La fase {phase_id} ha il gate wave_exit: serve --wave")
    # una domanda già fatta all'utente conta sempre: né un fatto né il flusso la fanno sparire
    apr = approvals.latest(root, phase_id, since=since)
    if gate == "none" and apr is not None:
        gate = "approval"
    required, runtime = _required(phase)

    skipped = trace.skip_rulings(root, phase_id)
    prefix = f"{wave}-" if wave else None
    closed = {e.get("agent") for e in scheduler.done_entries(root)
              if e.get("status") in scheduler.SATISFYING
              and clock.at_or_after(e.get("finished"), since)
              and (e.get("task") == phase_id
                   or (prefix and str(e.get("task") or "").startswith(prefix)))}
    done = [a for a in required if a in closed or a in skipped]

    out: list[Detail] = []
    halt = scheduler.halt_info(root)
    if halt is not None:
        out.append(Detail("OPEN_BLOCKER", "error",
                          f"Flusso fermo{scheduler.halt_reason(halt)}", "halt.json"))
    out.extend(Detail("OPEN_BLOCKER", "error",
                      f"{f['id']} ({f.get('severity')}) è aperto: "
                      f"{f.get('category') or 'senza categoria'}", f["id"])
               for f in findings.blocking(findings.load(root), task=phase_id))
    out.extend(details)
    out.extend(Detail("STEP_NOT_DONE", "error",
                      f"{a}: nessuna esecuzione conclusa (DONE o DONE_WITH_CONCERNS) "
                      f"per {phase_id} nell'esecuzione corrente del flusso", a)
               for a in required if a not in done)
    if gate == "approval" or apr is not None:
        out.extend(_approval_details(phase_id, apr))
    if gate == "wave_exit":
        out.extend(wavegate.check(root, wave))
    if recorded.get("flow") == "port" and phase_id == "accettazione":
        out.extend(portgate.closing(root))
    out.extend(Detail("CONDITION_RUNTIME", "warning",
                      f"{a}: condizione da valutare a runtime (fatto non fornito)", a)
               for a in runtime)
    if not any(d.severity == "error" for d in out):
        from . import oversight  # qui e non in testa: oversight usa questo modulo
        scope = wave or phase_id
        if oversight.audit_missing(root, scope, since):
            out.append(Detail("AUDIT_MISSING", "warning",
                              f"Manca l'audit di {scope} di questa esecuzione: avvia OversightMonitor",
                              scope))
    return out, {"gate": gate, "required": required, "done": done, "runtime": runtime}
