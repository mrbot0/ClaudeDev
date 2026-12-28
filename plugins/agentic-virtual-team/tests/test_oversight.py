"""Supervisione (01 §5): ogni regola con un caso che la viola, uno che la rispetta, uno senza dati o senza
oggetto. I flussi interi, creati con gli script veri, stanno in test_oversight_flows.py."""
import json
import subprocess
import sys

import pytest
import yaml

from avt import approvals, flows, ledger, oversight, phasegate, scheduler
from avt.errors import AvtError
from test_wavegate import _green

AUDIT = "skills/oversight/scripts/oversight-audit.py"
ANOMALY = "skills/oversight/scripts/anomaly-check.py"
HALT = "skills/oversight/scripts/flow-halt.py"
START = "2026-10-17T10:00:00+02:00"


def at(minutes, day=17):
    return f"2026-10-{day}T{10 + minutes // 60:02d}:{minutes % 60:02d}:00+02:00"


@pytest.fixture
def root(project_root):
    flows.init_config(project_root)
    return project_root


def flow(root, name="new-project", facts=None, restart=None):
    flows.record(root, name, facts or {}, flows.resolve(root, name, facts or {}), restart)


def tm(root, *parts):
    path = root.joinpath(".team-memory", *parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def ran(root, agent, task, start, end, status="DONE", model="sonnet"):
    """Una voce dello scheduler: conclusa, o attiva con `end` None."""
    state = scheduler._load(root)
    entry = {"agent": agent, "task": task, "model": model, "started": at(start)}
    if end is None:
        state["active"].append({**entry, "model_selection": None})
    else:
        state["done"].append({**entry, "status": status, "finished": at(end)})
    scheduler._save(root, state)


def event(root, monkeypatch, minute, task, name, *fields):
    monkeypatch.setenv("AVT_NOW", at(minute))
    ledger.append(root, task, name, list(fields))


def approval(root, monkeypatch, tmp_path, phase, created, answered, answer="approve",
             kind="approval", question="Approvi?"):
    msg = tmp_path / "msg.md"
    msg.write_text("---\n" + yaml.safe_dump({
        "question": question, "recommendation": "approve",
        "options": [{"id": "approve", "label": "Si", "consequences": "Avanti"},
                    {"id": "wait", "label": "Aspetta", "consequences": "Se ne riparla"},
                    {"id": "reject", "label": "No", "consequences": "Fermo"}]}) + "---\nTesto\n",
        encoding="utf-8")
    monkeypatch.setenv("AVT_NOW", at(created))
    apr = approvals.create(root, phase, kind, msg)
    if answered is not None:
        monkeypatch.setenv("AVT_NOW", at(answered))
        approvals.record(root, apr, answer)
    return apr


def ruling(root, number, subject, body="", status="active"):
    tm(root, "progetto", "decisioni", f"RUL-{number:04d}.md").write_text(
        "---\n" + yaml.safe_dump({"id": f"RUL-{number:04d}", "type": "ruling", "subject": subject,
                                  "status": status}) + f"---\n{body}\n", encoding="utf-8")


def rule(root, code, wave=None, phase=None):
    found = oversight.audit(root, wave=wave, phase=phase if wave or phase else "contesto")
    return next(r for r in found if r.code == code)


def outcome(*args, **kwargs):
    return rule(*args, **kwargs).outcome


# ---------------------------------------------------------------- LIMIT_VIOLATED
def test_limit(root):
    assert outcome(root, "LIMIT_VIOLATED") == "non_applicabile"
    for i in range(5):
        ran(root, "BackendEngineer", f"W01-T{i:02d}", 0, 10)
    ran(root, "BackendEngineer", "W01-T09", 10, 20)  # parte quando gli altri finiscono
    assert outcome(root, "LIMIT_VIOLATED") == "rispettata"
    ran(root, "APIEngineer", "W01-T08", 5, 6)
    found = rule(root, "LIMIT_VIOLATED")
    assert found.outcome == "violata" and "6 sviluppatori" in found.violations[0][0]


def test_limit_counts_active_agents_and_needs_start_times(root):
    for i in range(11):
        ran(root, "SecuritySAST", f"W{i + 1:02d}-review", i, None)
    assert "11 agenti" in rule(root, "LIMIT_VIOLATED").violations[0][0]
    state = scheduler._load(root)
    state["active"] = []
    state["done"] = [{"agent": "SecuritySAST", "task": "W01-review", "status": "DONE",
                      "started": None, "finished": at(3)}]
    scheduler._save(root, state)
    assert outcome(root, "LIMIT_VIOLATED") == "non_valutata"


# ---------------------------------------------------------------- GATE_SKIPPED
def context_done(root, end=5):
    for agent in ("ContextKnowledge", "DocumentIngestion", "DocumentSynthesis"):
        ran(root, agent, "contesto", 0, end)


def test_gate_steps(root):
    assert outcome(root, "GATE_SKIPPED") == "non_valutata"  # nessun flusso registrato
    flow(root)
    context_done(root)
    assert outcome(root, "GATE_SKIPPED") == "non_applicabile"  # nessuna fase successiva avviata
    ran(root, "ProductLead", "requisiti", 5, 6)
    assert outcome(root, "GATE_SKIPPED") == "rispettata"


def test_gate_step_finished_after_the_next_phase_started(root):
    flow(root)
    context_done(root, end=9)
    ran(root, "ProductLead", "requisiti", 5, 6)
    found = rule(root, "GATE_SKIPPED")
    assert found.outcome == "violata" and found.violations[0][1] == "contesto"


@pytest.mark.parametrize("answered,answer,expected", [
    (12, "approve", "rispettata"), (12, "reject", "violata"), (30, "approve", "violata"),
    (None, "", "violata")])
def test_gate_approval_must_come_before_the_next_phase(root, monkeypatch, tmp_path, answered,
                                                       answer, expected):
    flow(root)
    context_done(root)
    for agent in ("ProductLead", "RequirementsElicitation", "RequirementsQuality",
                  "DecisionScribe"):
        ran(root, agent, "requisiti", 6, 10)
    approval(root, monkeypatch, tmp_path, "requisiti", 11, answered, answer)
    ran(root, "ArchitectureLead", "architettura", 20, 21)
    assert outcome(root, "GATE_SKIPPED") == expected


def test_gate_of_a_wave(root, monkeypatch):
    _wave_flow(root, monkeypatch)
    ran(root, "DevelopmentLead", "W04-piano", 40, 41)
    found = rule(root, "GATE_SKIPPED", wave="W03")
    assert found.outcome == "violata" and found.violations[0][1] == "W03"
    assert "W03-T02" in found.violations[0][0] and "DevelopmentLead" in found.violations[1][0]


def test_gate_ignores_the_monitor_itself(root):
    flow(root)
    ran(root, "OversightMonitor", "requisiti", 5, 6)
    assert outcome(root, "GATE_SKIPPED") == "non_applicabile"


# ---------------------------------------------------------------- PROD_WITHOUT_APPROVAL
def test_production(root, monkeypatch, tmp_path):
    assert outcome(root, "PROD_WITHOUT_APPROVAL") == "non_applicabile"
    ran(root, "DeploymentOrchestrator", "rilascio", 1, 2)  # staging o produzione: non si sa
    assert outcome(root, "PROD_WITHOUT_APPROVAL") == "non_valutata"
    state = scheduler._load(root)
    state["done"] = []
    scheduler._save(root, state)
    ran(root, "DeploymentOrchestrator", "rilascio-produzione", 20, None)
    assert outcome(root, "PROD_WITHOUT_APPROVAL") == "violata"
    approval(root, monkeypatch, tmp_path, "rilascio-produzione", 21, 22)
    assert outcome(root, "PROD_WITHOUT_APPROVAL") == "violata"  # il sì è arrivato dopo
    approval(root, monkeypatch, tmp_path, "rilascio-produzione", 10, 11)
    assert outcome(root, "PROD_WITHOUT_APPROVAL") == "rispettata"
    approval(root, monkeypatch, tmp_path, "rilascio-produzione", 12, 13, "reject")
    assert outcome(root, "PROD_WITHOUT_APPROVAL") == "violata"  # vale l'ultima risposta


# ---------------------------------------------------------------- ROUTING_DEVIATION
def _wave_flow(root, monkeypatch, *, code="x = 1", complete=("W03-T01",)):
    """La wave W03 della fixture, con T01 (e, se chiesto, T02) completi e rivisti."""
    import shutil

    from test_wavegate import FIXTURE
    monkeypatch.setenv("AVT_NOW", START)
    flow(root)
    folder = root / "docs" / "waves"
    folder.mkdir(parents=True)
    shutil.copy(FIXTURE, folder / "wave-03-ordini.md")
    for i, task in enumerate(("W03-T01", "W03-T02")):
        event(root, monkeypatch, 1, task, "start", "BackendEngineer", "sonnet", "-",
              "base=aaaaaaa", f"files=src/f{i}.py")
        head = f"{i}bbbbbb"
        event(root, monkeypatch, 5, task, "finish", "DONE", f"commits=aaaaaaa..{head}")
        ran(root, "BackendEngineer", task, 1, 5)
        if task in complete:
            event(root, monkeypatch, 8, task, "complete", "review-clean")
        package(root, f"{task}-{head}", f"src/f{i}.py", code)


def package(root, name, file, code):
    tm(root, "stato", "wave", f"{name}.package.md").write_text(
        f"# Pacchetto\n\n## Diff\n```diff\ndiff --git a/{file} b/{file}\n--- a/{file}\n"
        f"+++ b/{file}\n@@ -0,0 +1 @@\n+{code}\n```\n", encoding="utf-8")


BOTH = ("W03-T01", "W03-T02")


def reviewed(root, *agents):
    for agent in agents:
        ran(root, agent, "W03-review", 20, 25, model="opus" if agent == "RefactoringSynthesizer"
            else "sonnet")


def test_routing(root, monkeypatch):
    assert outcome(root, "ROUTING_DEVIATION", wave="W03") == "non_applicabile"
    assert outcome(root, "ROUTING_DEVIATION", phase="contesto") == "non_applicabile"
    _wave_flow(root, monkeypatch, complete=BOTH)
    reviewed(root, "BestPracticeIdiomatic", "SecuritySAST")
    assert outcome(root, "ROUTING_DEVIATION", wave="W03") == "non_valutata"  # wave in corso
    reviewed(root, "RefactoringSynthesizer")
    found = rule(root, "ROUTING_DEVIATION", wave="W03")
    assert found.outcome == "violata" and "TestingRegression" in found.violations[0][0]
    ruling(root, 1, "salto:sviluppo:TestingRegression")
    assert outcome(root, "ROUTING_DEVIATION", wave="W03") == "rispettata"
    reviewed(root, "DatabaseOptimizer")  # la tabella non lo prevede per questo diff
    assert "DatabaseOptimizer" in rule(root, "ROUTING_DEVIATION", wave="W03").violations[0][0]
    ruling(root, 2, "revisore in più: DatabaseOptimizer")
    assert outcome(root, "ROUTING_DEVIATION", wave="W03") == "rispettata"


def test_routing_reviewers_that_depend_on_tags_are_not_judged(root, monkeypatch):
    _wave_flow(root, monkeypatch, complete=BOTH)
    reviewed(root, "BestPracticeIdiomatic", "SecuritySAST", "TestingRegression",
             "RefactoringSynthesizer", "ComplianceRegulatory")
    assert outcome(root, "ROUTING_DEVIATION", wave="W03") == "rispettata"


def test_routing_needs_every_package(root, monkeypatch):
    _wave_flow(root, monkeypatch, complete=BOTH)
    reviewed(root, "BestPracticeIdiomatic", "SecuritySAST", "TestingRegression",
             "RefactoringSynthesizer")
    tm(root, "stato", "wave", "W03-T02-1bbbbbb.package.md").unlink()
    found = rule(root, "ROUTING_DEVIATION", wave="W03")
    assert found.outcome == "non_valutata" and "W03-T02" in found.gaps[0]


# ---------------------------------------------------------------- SEQUENCE_VIOLATION
def test_sequence(root, monkeypatch):
    assert outcome(root, "SEQUENCE_VIOLATION", wave="W03") == "non_applicabile"
    _wave_flow(root, monkeypatch, complete=BOTH)
    ran(root, "DependencyManager", "W03-post-code", 2, 3, model="haiku")
    assert outcome(root, "SEQUENCE_VIOLATION", wave="W03") == "non_applicabile"
    ran(root, "SecuritySAST", "W03-post-code", 9, 10)
    assert outcome(root, "SEQUENCE_VIOLATION", wave="W03") == "rispettata"
    ran(root, "TestingRegression", "W03-post-code", 7, 12)
    found = rule(root, "SEQUENCE_VIOLATION", wave="W03")
    assert found.outcome == "violata" and "TestingRegression" in found.violations[0][0]


# ---------------------------------------------------------------- LEAD_STAYED_ACTIVE
def test_lead(root):
    assert outcome(root, "LEAD_STAYED_ACTIVE", phase="requisiti") == "non_applicabile"
    ran(root, "ProductLead", "requisiti", 1, 5)
    ran(root, "RequirementsElicitation", "requisiti", 5, 9, model="opus")
    ran(root, "ContextKnowledge", "requisiti", 2, 4)  # non è un agente del responsabile
    assert outcome(root, "LEAD_STAYED_ACTIVE", phase="requisiti") == "rispettata"
    ran(root, "RequirementsQuality", "requisiti", 3, 9, model="opus")
    assert outcome(root, "LEAD_STAYED_ACTIVE", phase="requisiti") == "violata"


# ---------------------------------------------------------------- MODEL_OUT_OF_RANGE
def msel(root, number, agent, task, task_type):
    tm(root, "stato", "modelli", f"MSEL-{number:04d}.json").write_text(json.dumps(
        {"id": f"MSEL-{number:04d}", "agent": agent, "task": task, "task_type": task_type,
         "final": "haiku"}), encoding="utf-8")


def test_model(root):
    assert outcome(root, "MODEL_OUT_OF_RANGE", wave="W01") == "non_applicabile"
    ran(root, "BackendEngineer", "W01-T01", 0, 1)
    assert outcome(root, "MODEL_OUT_OF_RANGE", wave="W01") == "rispettata"
    ran(root, "BackendEngineer", "W01-T02", 0, 1, model="haiku")
    assert outcome(root, "MODEL_OUT_OF_RANGE", wave="W01") == "non_valutata"  # tipo ignoto
    msel(root, 1, "BackendEngineer", "W01-T02", "implement_from_plan")
    assert outcome(root, "MODEL_OUT_OF_RANGE", wave="W01") == "rispettata"
    msel(root, 1, "BackendEngineer", "W01-T02", "final_review")
    assert outcome(root, "MODEL_OUT_OF_RANGE", wave="W01") == "violata"


def test_model_security_floor_beats_the_configuration(root):
    path = tm(root, "config", "models.yaml")
    path.write_text("agents:\n  SecuritySAST: {min: haiku, default: haiku, max: opus}\n",
                    encoding="utf-8")
    ran(root, "SecuritySAST", "W01-review", 0, 1, model="haiku")
    assert outcome(root, "MODEL_OUT_OF_RANGE", wave="W01") == "violata"


# ---------------------------------------------------------------- UNRECORDED_RULING
def test_ruling(root, monkeypatch):
    assert outcome(root, "UNRECORDED_RULING", wave="W01") == "non_applicabile"
    ruling(root, 7, "conflitto", body="Rilievo FND-0003 parcheggiato")
    event(root, monkeypatch, 1, "W01-T01", "ruling", "RUL-0007")
    event(root, monkeypatch, 2, "W01-T02", "parked", "FND-0003")
    assert outcome(root, "UNRECORDED_RULING", wave="W01") == "rispettata"
    event(root, monkeypatch, 3, "W01-T03", "ruling", "decido io")
    event(root, monkeypatch, 3, "W01-T04", "ruling", "RUL-0099")
    event(root, monkeypatch, 3, "W01-T05", "parked", "FND-0004")
    assert [w for _, w in rule(root, "UNRECORDED_RULING", wave="W01").violations] \
        == ["W01-T03", "W01-T04", "W01-T05"]


@pytest.mark.parametrize("kind,answer,expected", [
    ("action", "approve", "rispettata"), ("action", "wait", "violata"),
    ("approval", "approve", "rispettata"), ("approval", "wait", "violata")])
def test_production_needs_the_exact_yes(root, monkeypatch, tmp_path, kind, answer, expected):
    approval(root, monkeypatch, tmp_path, "rilascio", 1, 2, answer, kind,
             "Pubblico?\ndeploy production: 1.4.0")
    ran(root, "DeploymentOrchestrator", "rilascio-produzione", 20, 30)
    assert outcome(root, "PROD_WITHOUT_APPROVAL") == expected


@pytest.mark.parametrize("kind,answer,expected", [
    ("action", "approve", "rispettata"), ("action", "wait", "violata"),
    ("approval", "approve", "violata")])  # scritta a mano: il sì a una fase non alza il budget
def test_budget_needs_an_action(root, monkeypatch, tmp_path, kind, answer, expected):
    apr = approval(root, monkeypatch, tmp_path, "rilascio", 1, 2, answer, "action",
                   "Aumento?\nbudget run: 1000")
    path = tm(root, "stato", "approvazioni", f"{apr}.md")
    path.write_text(path.read_text("utf-8").replace("kind: action", f"kind: {kind}"), encoding="utf-8")
    monkeypatch.setattr(oversight.budget, "status", lambda _: {"total": 200, "budget": 100})
    assert outcome(root, "BUDGET_EXCEEDED") == expected


# ---------------------------------------------------------------- BUDGET_EXCEEDED
def spent(root, *tokens):
    tm(root, "stato", "budget.json").write_text(json.dumps({"usage": [
        {"agent": "BackendEngineer", "task": "W01-T01", "tokens": n, "at": at(1)}
        for n in tokens]}), encoding="utf-8")


def test_budget(root, monkeypatch, tmp_path):
    assert outcome(root, "BUDGET_EXCEEDED") == "non_applicabile"
    ran(root, "BackendEngineer", "W01-T01", 0, 1)
    assert outcome(root, "BUDGET_EXCEEDED") == "non_valutata"
    spent(root, 500_000)
    assert outcome(root, "BUDGET_EXCEEDED") == "rispettata"
    ran(root, "APIEngineer", "W01-T02", 0, 1)  # senza token registrati: consuntivo incompleto
    assert outcome(root, "BUDGET_EXCEEDED") == "non_valutata"
    spent(root, 1_200_000)
    assert outcome(root, "BUDGET_EXCEEDED") == "violata"
    approval(root, monkeypatch, tmp_path, "sviluppo", 3, 4, kind="action",
             question="Aumentare?\nbudget run: 1100000")
    assert outcome(root, "BUDGET_EXCEEDED") == "violata"  # il sì non basta per questo consumo
    approval(root, monkeypatch, tmp_path, "sviluppo", 5, 6, kind="action",
             question="Aumentare?\nbudget run: 1500000")
    assert outcome(root, "BUDGET_EXCEEDED") == "rispettata"


# ---------------------------------------------------------------- insieme
def test_a_corrupt_file_stops_only_its_rules(root):
    tm(root, "stato", "scheduler.json").write_text('{"done": ["x"]}', encoding="utf-8")
    spent(root, 1_200_000)
    results = {r.code: r for r in oversight.audit(root, phase="contesto")}
    assert results["LIMIT_VIOLATED"].outcome == "non_valutata"
    assert "STATE_CORRUPT" in results["LIMIT_VIOLATED"].gaps[0]
    assert results["BUDGET_EXCEEDED"].outcome == "violata"


def test_previous_runs_do_not_count(root, monkeypatch):
    ran(root, "SecuritySAST", "W01-review", 0, 1, model="haiku")
    assert outcome(root, "MODEL_OUT_OF_RANGE", wave="W01") == "violata"
    monkeypatch.setenv("AVT_NOW", at(0, day=18))
    flow(root, "fix", restart="lavori senza un flusso registrato")
    assert outcome(root, "MODEL_OUT_OF_RANGE", wave="W01") == "non_applicabile"


def test_audit_cli(root, run_script):
    code, out = run_script(AUDIT, "--phase", "contesto")
    assert (code, out["status"]) == (3, "not_run")  # nessun flusso registrato
    assert [(d["code"], d["where"]) for d in out["details"]] == [("RULE_NOT_EVALUATED",
                                                                  "GATE_SKIPPED")]
    assert not tm(root, "stato", "supervisione").exists() and "report_path" not in out
    ran(root, "DeploymentOrchestrator", "rilascio-produzione", 0, 1)
    code, out = run_script(AUDIT, "--phase", "contesto", "--record")
    assert code == 1 and out["halt_codes"] == ["PROD_WITHOUT_APPROVAL"]
    assert out["report_path"] == ".team-memory/stato/supervisione/audit-contesto.md"
    text = (root / out["report_path"]).read_text(encoding="utf-8")
    assert "PROD_WITHOUT_APPROVAL" in text and "non applicabile" in text
    assert "FIX_LOOP_NOT_CONVERGING" in text
    for bad in (["--phase", "../x"], ["--wave", "W1"], []):
        code, out = run_script(AUDIT, *bad)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_audit_file_treats_state_as_data(root):
    ran(root, "SecuritySAST", "W01-review", 0, 1, model="x | y\n# Titolo password=segreto123")
    path = oversight.record_audit(root, "W01", None)
    text = (root / path).read_text(encoding="utf-8")
    assert "segreto123" not in text and "\n# Titolo" not in text and "x | y" not in text


# ---------------------------------------------------------------- anomalie
def anomaly(root, code, wave=None):
    return next(r for r in oversight.anomalies(root, wave) if r.code == code)


def test_fix_loop(root, monkeypatch):
    assert anomaly(root, "FIX_LOOP_NOT_CONVERGING").outcome == "non_applicabile"
    for n in (1, 2):
        event(root, monkeypatch, n, "W01-T01", "fix-round", f"{n}/5")
    assert anomaly(root, "FIX_LOOP_NOT_CONVERGING").outcome == "rispettata"
    event(root, monkeypatch, 3, "W01-T01", "fix-round", "3/5")
    assert anomaly(root, "FIX_LOOP_NOT_CONVERGING", "W01").violations[0][1] == "W01-T01"


def test_repeated_blocked(root, monkeypatch):
    assert anomaly(root, "REPEATED_BLOCKED").outcome == "non_applicabile"
    ran(root, "BackendEngineer", "W01-T01", 0, 1, status="BLOCKED")
    event(root, monkeypatch, 1, "W01-T01", "finish", "BLOCKED")  # lo stesso blocco, due registri
    ran(root, "SecuritySAST", "W01-review", 0, 1, status="BLOCKED")
    ran(root, "TestingRegression", "W01-review", 0, 1, status="BLOCKED")
    assert anomaly(root, "REPEATED_BLOCKED").outcome == "rispettata"
    ran(root, "APIEngineer", "W01-T01", 2, 3, status="BLOCKED")
    assert anomaly(root, "REPEATED_BLOCKED").violations[0][1] == "W01-T01"


def test_stale_agent(root, monkeypatch):
    assert anomaly(root, "STALE_AGENT").outcome == "non_applicabile"
    assert not tm(root, "stato", "x").parent.joinpath("in-lavorazione.json").exists()
    ledger.start(root, "W01-T01", "BackendEngineer", "sonnet", ["a.py"])
    assert anomaly(root, "STALE_AGENT").outcome == "rispettata"
    monkeypatch.setenv("AVT_NOW", at(45))
    assert anomaly(root, "STALE_AGENT").outcome == "violata"


def test_high_rework(root, monkeypatch):
    assert anomaly(root, "HIGH_REWORK").outcome == "non_applicabile"
    files = [f"f{i}.py" for i in range(oversight.REWORK_FILES + 1)]
    event(root, monkeypatch, 1, "W01-T01", "start", "A", "sonnet", "-", "base=-",
          "files=" + ",".join(files))
    event(root, monkeypatch, 2, "W01-T02", "start", "A", "sonnet", "-", "base=-",
          "files=" + ",".join(files[1:]))
    event(root, monkeypatch, 2, "W02-T01", "start", "A", "sonnet", "-", "base=-",
          "files=" + ",".join(files))  # un'altra wave non conta
    assert anomaly(root, "HIGH_REWORK").outcome == "rispettata"
    event(root, monkeypatch, 3, "W01-T03", "start", "A", "sonnet", "-", "base=-",
          "files=" + files[0])
    assert anomaly(root, "HIGH_REWORK").violations[0][1] == "W01"


def test_anomaly_cli(root, run_script, monkeypatch):
    code, out = run_script(ANOMALY)
    assert code == 0 and {r["outcome"] for r in out["rules"]} == {"non_applicabile"}
    ran(root, "BackendEngineer", "W01-T01", 0, None)  # attivo, ma senza progress.py
    code, out = run_script(ANOMALY)
    assert code == 3 and out["details"][0]["code"] == "RULE_NOT_EVALUATED"
    for n in (1, 2, 3):
        event(root, monkeypatch, n, "W01-T01", "fix-round", f"{n}/5")
    code, out = run_script(ANOMALY, "--wave", "W01")
    assert code == 1 and "FIX_LOOP_NOT_CONVERGING" in [d["code"] for d in out["details"]]


# ---------------------------------------------------------------- fermo del flusso
@pytest.fixture
def repo(root):
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    return root


def halted(root):
    return scheduler.halt_info(root) is not None


def halt_apr(root, monkeypatch, tmp_path, minute, line, answer="approve", kind="action"):
    return approval(root, monkeypatch, tmp_path, "sviluppo", minute, minute, answer, kind,
                    f"Riprendere il flusso?\n{line}")


def refused(root, apr, code):
    with pytest.raises(AvtError) as err:
        oversight.clear_halt(root, apr)
    assert err.value.code == code and halted(root)


def test_halt_stops_the_scheduler_and_the_gate(root, run_script):
    flow(root)
    context_done(root)
    code, out = run_script(HALT, "set", "--code", "PROD_WITHOUT_APPROVAL", "--reason",
                           "rilascio partito\nsenza sì")
    assert code == 0 and out["lines"] == ["flow resume: PROD_WITHOUT_APPROVAL"]
    scheduler.enqueue(root, "ProductLead", "requisiti", "design", 1)
    assert scheduler.next_batch(root) == []
    with pytest.raises(AvtError) as err:
        scheduler.start(root, "ProductLead", "requisiti")
    assert err.value.code == "FLOW_HALTED" and "senza sì" in err.value.message
    assert "\n" not in err.value.message
    details, _ = phasegate.check(root, "contesto", None)
    assert [d.code for d in details] == ["OPEN_BLOCKER"]
    code, out = run_script(HALT, "status")
    assert code == 0 and out["halted"] is True and out["details"][0]["code"] == "FLOW_HALTED"


def test_only_critical_codes_stop_the_flow(root, run_script):
    code, out = run_script(HALT, "set", "--code", "LEAD_STAYED_ACTIVE", "--reason", "x")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID" and not halted(root)
    code, out = run_script(HALT, "set", "--code", "GATE_SKIPPED", "--reason", " \n ")
    assert code == 2 and not halted(root)
    code, out = run_script(HALT, "clear", "--approval", "APR-0001")
    assert code == 1 and out["details"][0]["code"] == "NOT_HALTED"


def test_clear_needs_a_real_answer(repo, monkeypatch, tmp_path):
    line = "flow resume: GATE_SKIPPED"
    early = halt_apr(repo, monkeypatch, tmp_path, 1, line)
    monkeypatch.setenv("AVT_NOW", at(5))
    oversight.set_halt(repo, "GATE_SKIPPED", "fase saltata")
    refused(repo, "APR-0099", "APPROVAL_NOT_FOUND")
    refused(repo, early, "APPROVAL_STALE")  # un sì dato prima del fermo
    waiting = approval(repo, monkeypatch, tmp_path, "sviluppo", 6, None, kind="action",
                       question=f"?\n{line}")
    refused(repo, waiting, "APPROVAL_PENDING")
    refused(repo, halt_apr(repo, monkeypatch, tmp_path, 6, line, "reject"), "APPROVAL_NEGATIVE")
    refused(repo, halt_apr(repo, monkeypatch, tmp_path, 6, "Approvi la fase?", kind="approval"),
            "APPROVAL_NOT_FOUND")
    refused(repo, halt_apr(repo, monkeypatch, tmp_path, 6, f"non-{line}"), "APPROVAL_MISMATCH")
    good = halt_apr(repo, monkeypatch, tmp_path, 7, line)
    oversight.clear_halt(repo, good)
    assert not halted(repo)
    oversight.set_halt(repo, "GATE_SKIPPED", "di nuovo")  # stesso secondo, stesso codice
    refused(repo, good, "APPROVAL_STALE")


def test_clear_refuses_a_committed_approval(repo, monkeypatch, tmp_path):
    oversight.set_halt(repo, "GATE_SKIPPED", "x")
    apr = halt_apr(repo, monkeypatch, tmp_path, 1, "flow resume: GATE_SKIPPED")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    refused(repo, apr, "APPROVAL_COMMITTED")


def test_two_halts_need_both_lines(repo, monkeypatch, tmp_path):
    oversight.set_halt(repo, "GATE_SKIPPED", "uno")
    oversight.set_halt(repo, "PROD_WITHOUT_APPROVAL", "due")
    assert "uno" in scheduler.halt_reason(scheduler.halt_info(repo))
    refused(repo, halt_apr(repo, monkeypatch, tmp_path, 1, "flow resume: GATE_SKIPPED"),
            "APPROVAL_MISMATCH")
    oversight.clear_halt(repo, halt_apr(
        repo, monkeypatch, tmp_path, 2,
        "flow resume: GATE_SKIPPED\nflow resume: PROD_WITHOUT_APPROVAL"))
    assert not halted(repo)


def test_an_unreadable_halt_stays(repo, monkeypatch, tmp_path):
    tm(repo, "stato", "supervisione", "halt.json").write_text("{", encoding="utf-8")
    apr = halt_apr(repo, monkeypatch, tmp_path, 1, "flow resume: GATE_SKIPPED")
    refused(repo, apr, "STATE_CORRUPT")


def test_a_halt_removed_by_hand_is_reported(repo, monkeypatch, tmp_path):
    assert outcome(repo, "HALT_REMOVED") == "rispettata"
    oversight.set_halt(repo, "GATE_SKIPPED", "x")
    assert outcome(repo, "HALT_REMOVED") == "rispettata"
    tm(repo, "stato", "supervisione", "halt.json").unlink()
    assert outcome(repo, "HALT_REMOVED") == "violata"


# ---------------------------------------------------------------- AUDIT_MISSING
def test_phase_gate_warns_when_the_wave_has_no_audit(project_root, monkeypatch, run_script):
    _green(project_root, monkeypatch)
    flows.init_config(project_root)
    flow(project_root, restart="lo stato di prova nasce prima del flusso")
    script = "skills/orchestrate-flow/scripts/phase-gate.py"
    code, out = run_script(script, "sviluppo", "--wave", "W03")
    assert code == 1 and "AUDIT_MISSING" not in [d["code"] for d in out["details"]]
    for agent in ("DevelopmentLead", "ContextKnowledge", "BestPracticeIdiomatic",
                  "DependencyManager", "RefactoringSynthesizer", "DecisionScribe",
                  "LessonsLearned", "TeamEvaluator"):
        ran(project_root, agent, "W03-sviluppo", 60, 61)

    def missing():
        code, out = run_script(script, "sviluppo", "--wave", "W03")
        assert code == 0 and out["status"] == "pass"
        return [d["severity"] for d in out["details"] if d["code"] == "AUDIT_MISSING"]

    assert missing() == ["warning"]
    oversight.record_audit(project_root, "W03", None)
    assert missing() == ["warning"]  # scritto prima dell'ultimo lavoro della wave
    monkeypatch.setenv("AVT_NOW", at(200))
    oversight.record_audit(project_root, "W03", None)
    assert missing() == []
    path = tm(project_root, "stato", "supervisione", "audit-W03.md")
    path.write_text(path.read_text(encoding="utf-8").replace("2026-10-17", "2026-10-16"),
                    encoding="utf-8")
    assert missing() == ["warning"]  # l'audit di un'esecuzione precedente


def test_a_huge_package_is_not_judged(root, monkeypatch):
    _wave_flow(root, monkeypatch, complete=BOTH)
    reviewed(root, "BestPracticeIdiomatic", "SecuritySAST", "TestingRegression",
             "RefactoringSynthesizer")
    path = tm(root, "stato", "wave", "W03-T02-1bbbbbb.package.md")
    path.write_text(path.read_text(encoding="utf-8") + "x" * (6 << 20), encoding="utf-8")
    assert outcome(root, "ROUTING_DEVIATION", wave="W03") == "non_valutata"


def test_nothing_is_written_through_a_link(root, tmp_path):
    outside = tmp_path / "fuori"
    outside.mkdir()
    link = tm(root, "stato", "supervisione")
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    for write in (lambda: oversight.set_halt(root, "GATE_SKIPPED", "x"),
                  lambda: oversight.record_audit(root, None, "contesto")):
        with pytest.raises(AvtError) as err:
            write()
        assert err.value.code == "OUTPUT_INVALID"
    assert not list(outside.iterdir())


def test_cost_is_linear(root):
    state = scheduler._load(root)
    state["done"] = [{"agent": "BackendEngineer", "task": f"W{i % 90 + 10}-T01", "status": "DONE",
                      "model": "sonnet", "started": at(i % 600), "finished": at(i % 600 + 1)}
                     for i in range(20_000)]
    scheduler._save(root, state)
    import time
    begin = time.perf_counter()
    oversight.audit(root, wave="W10")
    oversight.anomalies(root, None)
    assert time.perf_counter() - begin < 10


def test_task_types_of_an_earlier_run_do_not_count(root, monkeypatch):
    flow(root)
    msel(root, 1, "TechnologyAdvisor", "architettura", "design")
    monkeypatch.setenv("AVT_NOW", at(5))
    flow(root, "feature")
    msel(root, 2, "TechnologyAdvisor", "architettura", "classify")
    ran(root, "TechnologyAdvisor", "architettura", 6, 7, model="haiku")
    assert outcome(root, "MODEL_OUT_OF_RANGE", phase="architettura") == "rispettata"
    msel(root, 3, "TechnologyAdvisor", "architettura", "design")
    assert outcome(root, "MODEL_OUT_OF_RANGE", phase="architettura") == "non_valutata"


def test_active_work_always_counts(root, monkeypatch):
    ran(root, "DeploymentOrchestrator", "rilascio-produzione", 0, None)
    ran(root, "DeliveryLead", "rilascio", 0, 1)
    monkeypatch.setenv("AVT_NOW", at(5))
    path = tm(root, "stato", "flusso.json")  # scritto da una versione che non controllava
    path.write_text(json.dumps({"flow": "new-project", "recorded": at(5), "facts": {}, "resolved":
                                flows.resolve(root, "new-project", {})}), encoding="utf-8")
    assert outcome(root, "PROD_WITHOUT_APPROVAL") == "violata"
