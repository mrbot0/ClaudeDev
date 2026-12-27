"""Condizioni di uscita di una wave (file 01 sezione 3.10, decisioni E8 ed E11)."""
import json
from datetime import datetime
from pathlib import Path

from . import checks, checks_wave, clock, config, findings, ledger, paths, portgate, scheduler, trace, waveplan, waves
from .errors import AvtError
from .result import Detail

POST_CODE = (("DependencyManager", "post-code"), ("SecuritySAST", "post-code"),
             ("TestingRegression", "post-code"), ("RefactoringSynthesizer", "review"))


def _detail(code: str, message: str, where: str | None = None) -> Detail:
    return Detail(code, "error", message, where)


def _tests_ratio(fields: list[str]) -> tuple[int, int] | None:
    for field in fields:
        if field.startswith("tests="):
            try:
                n, m = field[len("tests="):].split("/")
                return int(n), int(m)
            except ValueError:
                return None
    return None


def _task_details(rows: list[dict], task_ids: list[str]
                  ) -> tuple[list[Detail], list[Detail], datetime | None]:
    """(TASK_NOT_COMPLETE, TESTS_FAILING, ora dell'ultimo `complete`) dal registro."""
    completed: dict[str, datetime] = {}
    for row in rows:
        if row["event"] == "complete" and row["task"] in task_ids:
            t = clock.parse_iso(row["time"])
            if row["task"] not in completed or t > completed[row["task"]]:
                completed[row["task"]] = t
    not_complete = [_detail("TASK_NOT_COMPLETE",
                            f"{tid} non ha l'evento complete nel registro", tid)
                    for tid in task_ids if tid not in completed]
    failing = []
    for tid in task_ids:
        finishes = [r for r in rows if r["task"] == tid and r["event"] == "finish"]
        ratio = _tests_ratio(finishes[-1]["fields"]) if finishes else None
        if ratio and ratio[0] < ratio[1]:
            failing.append(_detail(
                "TESTS_FAILING", f"{tid}: test {ratio[0]}/{ratio[1]} nell'ultimo finish", tid))
    return not_complete, failing, max(completed.values(), default=None)


def _tool_details(root: Path, wave_id: str, last_complete: datetime | None
                  ) -> tuple[list[Detail], list[Detail]]:
    """(TESTS_FAILING, REQUIRED_TOOL_NOT_RUN) dai risultati di livello 3. Un risultato senza
    `run_at` o con `run_at` precedente all'ultimo `complete` dei task non vale: il codice e
    cambiato dopo i controlli."""
    section = config.load_project(root).get("checks") or {}
    tools = section.get("level3") if isinstance(section, dict) else None
    if not tools:
        return [], [_detail("REQUIRED_TOOL_NOT_RUN", "nessuno strumento di livello 3 configurato")]
    # stesse regole di run-checks.py (nomi, voci proprie, doppioni); una voce propria
    # `{name, command}` scrive il risultato con il suo `name`
    specs = checks.entry_specs(tools, "checks.level3", tuple(checks_wave.LEVEL3_TOOLS),
                               "{files}", 3, unique=True)
    base = paths.area_path(root, "wave") / f"{wave_id}.tools"
    failing, not_run = [], []
    for tool, _ in specs:
        try:
            data = json.loads((base / f"{tool}.json").read_text(encoding="utf-8"))
            status = data.get("status") if isinstance(data, dict) else None
        except (OSError, ValueError, RecursionError):
            data, status = None, None
        if status is not None and (last_complete is not None and not clock.at_or_after(
                data.get("run_at"), last_complete)):
            not_run.append(_detail(
                "REQUIRED_TOOL_NOT_RUN",
                f"lo strumento {tool}: risultato precedente all'ultimo complete dei task "
                f"(rieseguire il livello 3)", tool))
            continue
        if status == "pass":
            continue
        if status == "fail":
            failing.append(_detail("TESTS_FAILING", f"lo strumento {tool} è fallito", tool))
        else:
            not_run.append(_detail(
                "REQUIRED_TOOL_NOT_RUN",
                f"lo strumento {tool} non è girato o ha dato errore "
                f"(risultato mancante, not_run o error)", tool))
    return failing, not_run


def _post_code_details(root: Path, wave_id: str, last_complete: datetime | None) -> list[Detail]:
    skipped = trace.skip_rulings(root, "sviluppo")
    entries = scheduler.done_entries(root)
    details = []
    for agent, suffix in POST_CODE:
        if agent in skipped:
            continue
        task = f"{wave_id}-{suffix}"
        if not any(_runs_after(e, agent, task, last_complete) for e in entries):
            details.append(_detail(
                "POST_CODE_STEP_MISSING",
                f"{agent} su {task}: manca un'esecuzione conclusa (DONE o DONE_WITH_CONCERNS) "
                f"avviata dopo l'ultimo complete dei task", task))
    return details


def _runs_after(entry: dict, agent: str, task: str, last_complete: datetime | None) -> bool:
    if entry.get("agent") != agent or entry.get("task") != task \
            or entry.get("status") not in scheduler.SATISFYING or not entry.get("started"):
        return False
    try:
        started = clock.parse_iso(str(entry["started"]))
    except AvtError:
        return False
    return last_complete is None or started >= last_complete


def _requirements(wave: waves.Wave) -> list[str]:
    """Requisiti del frontmatter e di ogni task, senza doppioni e nell'ordine."""
    reqs = [str(r) for r in wave.meta.get("requirements") or []]
    for task in wave.tasks.values():
        reqs.extend(task.requirements)
    return list(dict.fromkeys(reqs))


def check(root: Path, wave_id: str) -> list[Detail]:
    """Condizioni di uscita non soddisfatte, nell'ordine dei codici di 01 sezione 3.10.

    Prima vengono i task malformati del file di wave (WAVE_INVALID), che non chiudono mai il gate.
    Solo un'equivalenza saltata con un ruling è un avviso (`warning`).
    """
    wave = waves.parse_wave(waves.find_wave(root, wave_id))
    invalid = [_detail("WAVE_INVALID", f"{t.id}: {'; '.join(t.problems)}", t.id)
               for t in wave.tasks.values() if t.problems]
    not_complete, tests_failing, last_complete = _task_details(
        ledger.read(root, wave_id), list(wave.tasks))
    if not wave.tasks:
        not_complete.append(_detail("TASK_NOT_COMPLETE", "nessun task nel file di wave", wave_id))
    tool_failing, tool_not_run = _tool_details(root, wave_id, last_complete)
    blocking = [_detail(
        "OPEN_BLOCKING_FINDING",
        f"{f['id']} ({f.get('severity')}) è aperto: {f.get('category') or 'senza categoria'}",
        f["id"]) for f in findings.blocking(findings.load(root), wave=wave_id)]
    refs = trace.requirement_refs(root)
    uncovered = [_detail("REQ_NOT_COVERED", f"{req} non compare in nessun file di test", req)
                 for req in _requirements(wave) if req not in refs]
    return (invalid + not_complete + tests_failing + tool_failing + blocking + uncovered + tool_not_run
            + _post_code_details(root, wave_id, last_complete) + portgate.wave_details(root, wave))


def closing(root: Path) -> list[Detail]:
    """Alla fine del flusso `port` ogni sua wave supera ancora il suo controllo di uscita: una può non essere mai stata
    chiusa, o una successiva può aver cambiato codice già provato."""
    found, details = waveplan.load_dir(root, "docs/waves")
    for wave in found:
        if not portgate.current(root, wave):
            details.append(Detail(portgate.CODE, "warning", f"{wave.id} era già chiusa quando questo flusso è iniziato e non "
                                  "dichiara port_modules: non ricontrollata", wave.id))
            continue
        details += [Detail(d.code, d.severity, d.message if d.message.startswith(wave.id) else f"{wave.id}: {d.message}",
                           d.where) for d in check(root, wave.id)]
    return details + portgate.undeclared(root, found)
