"""Equivalenza richiesta dai gate del flusso `port` (specifica 07, sezione 3.4)."""
from pathlib import Path

from . import approvals, clock, equivalence, flows, waveplan, waves
from .result import Detail

CODE = "EQUIVALENCE_NOT_PROVEN"


def skip_line(module: str) -> str:
    """La riga dell'`action` con cui l'utente chiude un modulo che non si può confrontare."""
    return f"skip equivalence: {module}"


def _consent(root: Path, asked: list[dict], line: str) -> str | None:
    """L'`action` di questa esecuzione con il sì dell'utente a `line`, se è l'ultima parola."""
    valid = approvals.granted(root, asked, lambda meta: meta.get("kind") == "action"
                              and line in approvals.question_lines(meta), clock.now(), exact=True)
    return valid[-1]["id"] if valid else None


def _modules(root: Path, modules: list[str]) -> list[Detail]:
    asked, out = None, []
    for module in dict.fromkeys(modules):
        found, impossible = equivalence.proof(root, module)
        if found is None:
            continue
        if asked is None:
            asked = approvals.of_run(root, flows.run_start(root))
        approval = _consent(root, asked, skip_line(module))
        if approval and impossible:
            found = Detail(found.code, "warning", f"Chiuso senza prova con il sì dell'utente ({approval}). "
                           f"{found.message}", found.where)
        elif approval:
            found = Detail(found.code, "error", f"{found.message}. {approval} non basta: vale solo se il confronto "
                           "non si può fare", found.where)
        out.append(found)
    return out


def _invalid(wave: waves.Wave, problem: str) -> Detail:
    return Detail("WAVE_INVALID", "error", f"{wave.id}: {problem}", wave.id)


def wave_details(root: Path, wave: waves.Wave) -> list[Detail]:
    """I moduli che la wave porta senza un confronto riuscito sul codice di adesso."""
    problem = waves.port_problem(wave, flows.is_port(root))
    if problem:
        return [_invalid(wave, problem)]
    modules = wave.meta.get("port_modules")
    if modules == [] and (agents := waves.porting_agents(wave)):
        return [Detail(CODE, "warning", f"{wave.id}: port_modules è vuoto ma ci sono task di {', '.join(agents)}. Questo "
                       "gate non ha controllato il loro risultato: per schema e dati servono schema-diff.py e "
                       "data-verify.py, per il codice un modulo in port_modules", wave.id)]
    return _modules(root, modules or [])


def closing(root: Path) -> list[Detail]:
    """Come `wave_details` per tutte le wave: una wave successiva può aver cambiato il codice già provato. Conta anche
    un modulo configurato che nessuna wave dichiara."""
    found, details = waveplan.load_dir(root, "docs/waves")
    modules: list[str] = []
    for wave in found:
        problem = waves.port_problem(wave, True)
        if problem:
            details.append(_invalid(wave, problem))
        else:
            modules += wave.meta["port_modules"]
    section = flows.load_project_or_empty(root).get("porting")
    configured = section.get("modules") if isinstance(section, dict) else None
    return details + _modules(root, modules + (list(map(str, configured)) if isinstance(configured, dict) else []))
