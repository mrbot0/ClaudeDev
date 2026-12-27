"""Equivalenza richiesta dai gate del flusso `port` (specifica 07, sezione 3.4)."""
from pathlib import Path

from . import equivalence, flows, trace, waveplan, waves
from .result import Detail

SKIP = "equivalenza"  # ruling `salto:equivalenza:<modulo>`: l'utente chiude il modulo senza la prova


def _modules(root: Path, modules: list[str]) -> list[Detail]:
    skipped = trace.skip_rulings(root, SKIP)
    out = []
    for module in dict.fromkeys(modules):
        found = equivalence.standing(root, module)
        if found is not None and module in skipped:
            found = Detail(found.code, "warning", f"Equivalenza non dimostrata, chiusa con il ruling "
                           f"salto:{SKIP}:{module}. {found.message}", found.where)
        if found is not None:
            out.append(found)
    return out


def _invalid(wave: waves.Wave, problem: str) -> Detail:
    return Detail("WAVE_INVALID", "error", f"{wave.id}: {problem}", wave.id)


def wave_details(root: Path, wave: waves.Wave) -> list[Detail]:
    """I moduli che la wave porta senza un confronto riuscito sul codice di adesso."""
    problem = waves.port_problem(wave, flows.is_port(root))
    if problem:
        return [_invalid(wave, problem)]
    return _modules(root, wave.meta.get("port_modules") or [])


def closing(root: Path) -> list[Detail]:
    """Come `wave_details` per tutte le wave: una wave successiva può aver cambiato il codice già provato."""
    found, details = waveplan.load_dir(root, "docs/waves")
    modules: list[str] = []
    for wave in found:
        problem = waves.port_problem(wave, True)
        if problem:
            details.append(_invalid(wave, problem))
        else:
            modules += wave.meta["port_modules"]
    return details + _modules(root, modules)
