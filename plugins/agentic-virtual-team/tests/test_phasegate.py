import json

import pytest

from avt import approvals, flows, phasegate
from avt.errors import AvtError
from test_wavegate import _done, _finding, _green, _ruling, _tm

SCRIPT = "skills/orchestrate-flow/scripts/phase-gate.py"
APPROVAL_MSG = ("---\nquestion: Approvi?\noptions:\n"
                "  - {id: A, label: Si, consequences: Avanti}\n"
                "  - {id: reject, label: No, consequences: Rifare}\n"
                "recommendation: A\n---\nCorpo.\n")


def _record(root, flow, facts=None, restart=None):
    flows.init_config(root)
    facts = facts or {}
    flows.record(root, flow, facts, flows.resolve(root, flow, facts), restart)


def _all_done(root, agents, task):
    for agent in agents:
        _done(root, agent, task)


def _apr(root, tmp_path, phase, answer=None):
    msg = tmp_path / f"m-{len(list(tmp_path.glob('m-*.md')))}.md"
    msg.write_text(APPROVAL_MSG, encoding="utf-8")
    apr = approvals.create(root, phase, "approval", msg)
    if answer:
        approvals.record(root, apr, answer)
    return apr


def _codes(root, phase, wave=None):
    """I dettagli del gate, senza l'avviso sull'audit che ha i suoi test."""
    details, _ = phasegate.check(root, phase, wave)
    return [(d.code, d.where) for d in details if d.code != "AUDIT_MISSING"]


def test_context_phase_passes(project_root):
    _record(project_root, "new-project")
    _all_done(project_root, ["ContextKnowledge", "DocumentIngestion", "DocumentSynthesis"],
              "contesto")
    details, extra = phasegate.check(project_root, "contesto", None)
    assert [d.code for d in details] == ["AUDIT_MISSING"]
    assert extra["gate"] == "none" and extra["runtime"] == []
    assert extra["required"] == ["ContextKnowledge", "DocumentIngestion", "DocumentSynthesis"]
    assert extra["done"] == extra["required"]


def test_step_not_done(project_root):
    _record(project_root, "new-project")
    _all_done(project_root, ["ContextKnowledge", "DocumentIngestion"], "contesto")
    assert _codes(project_root, "contesto") == [("STEP_NOT_DONE", "DocumentSynthesis")]
    _done(project_root, "DocumentSynthesis", "contesto", status="BLOCKED")
    assert _codes(project_root, "contesto") == [("STEP_NOT_DONE", "DocumentSynthesis")]
    _ruling(project_root, "salto:contesto:DocumentSynthesis")
    assert _codes(project_root, "contesto") == []


def test_lead_required(project_root):
    _record(project_root, "new-project")
    _all_done(project_root, ["RequirementsElicitation", "RequirementsQuality", "DecisionScribe"],
              "requisiti")
    _, extra = phasegate.check(project_root, "requisiti", None)
    assert "UXDesign" not in extra["required"] and "Prototyping" not in extra["required"]
    assert [c for c in _codes(project_root, "requisiti") if c[0] == "STEP_NOT_DONE"] \
        == [("STEP_NOT_DONE", "ProductLead")]


def test_approval(project_root, tmp_path):
    _record(project_root, "new-project")
    _all_done(project_root, ["ProductLead", "RequirementsElicitation", "RequirementsQuality",
                             "DecisionScribe"], "requisiti")
    assert _codes(project_root, "requisiti") == [("APPROVAL_PENDING", None)]
    first = _apr(project_root, tmp_path, "requisiti")
    assert _codes(project_root, "requisiti") == [("APPROVAL_PENDING", first)]
    approvals.record(project_root, first, "reject")
    assert _codes(project_root, "requisiti") == [("APPROVAL_NEGATIVE", first)]
    ok = _apr(project_root, tmp_path, "requisiti", "A")
    assert _codes(project_root, "requisiti") == []
    bad = _apr(project_root, tmp_path, "requisiti", "reject")
    assert _codes(project_root, "requisiti") == [("APPROVAL_NEGATIVE", bad)]
    assert ok < bad
    assert approvals.latest(project_root, "requisiti")["id"] == bad
    assert approvals.latest(project_root, "architettura") is None


def test_gate_when(project_root):
    _record(project_root, "feature", {"architecture_changed": "false"})
    _all_done(project_root, ["ArchitectureLead", "ArchitectureModeling"], "architettura")
    details, extra = phasegate.check(project_root, "architettura", None)
    assert [d.code for d in details] == ["AUDIT_MISSING"] and extra["gate"] == "none"
    _record(project_root, "feature")
    details, extra = phasegate.check(project_root, "architettura", None)
    assert [d.code for d in details] == ["APPROVAL_PENDING"] and extra["gate"] == "approval"


def test_gate_when_invalid_is_not_ignored(project_root):
    _record(project_root, "feature", {"architecture_changed": "false"})
    path = _tm(project_root) / "stato" / "flusso.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    for phase in doc["resolved"]["phases"]:
        if phase["id"] == "architettura":
            phase["gate_when"] = "a == == b"
    path.write_text(json.dumps(doc), encoding="utf-8")
    _all_done(project_root, ["ArchitectureLead", "ArchitectureModeling"], "architettura")
    details, _ = phasegate.check(project_root, "architettura", None)
    assert [(d.code, d.severity) for d in details][0] == ("CONDITION_INVALID", "error")


def test_wave_exit_needs_wave(project_root, run_script):
    _record(project_root, "new-project")
    code, out = run_script(SCRIPT, "sviluppo")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    with pytest.raises(AvtError) as exc:
        phasegate.check(project_root, "sviluppo", None)
    assert exc.value.code == "ARGS_INVALID"


def test_wave_exit_not_green(project_root, run_script, monkeypatch):
    _green(project_root, monkeypatch)
    _record(project_root, "new-project", restart="stato di prova")
    (_tm(project_root) / "stato" / "wave" / "W03.tools" / "pytest.json").write_text(
        json.dumps({"tool": "pytest", "status": "fail", "run_at": "2026-10-17T10:00:00+02:00"}),
        encoding="utf-8")
    code, out = run_script(SCRIPT, "sviluppo", "--wave", "W03")
    assert code == 1 and out["status"] == "fail"
    assert "TESTS_FAILING" in [d["code"] for d in out["details"]]


def test_open_blocker(project_root):
    _record(project_root, "new-project")
    _all_done(project_root, ["ContextKnowledge", "DocumentIngestion", "DocumentSynthesis"],
              "contesto")
    halt = _tm(project_root) / "stato" / "supervisione"
    halt.mkdir(parents=True)
    (halt / "halt.json").write_text(json.dumps({"reason": "fermo"}), encoding="utf-8")
    assert [c[0] for c in _codes(project_root, "contesto")] == ["OPEN_BLOCKER"]
    (halt / "halt.json").unlink()
    _finding(project_root, 1, severity="critical", task="contesto", wave=None)
    assert _codes(project_root, "contesto") == [("OPEN_BLOCKER", "FND-0001")]
    _finding(project_root, 1, severity="critical", task="contesto", wave=None,
             status="addressed")
    assert _codes(project_root, "contesto") == []


def test_runtime_warning(project_root, monkeypatch):
    _green(project_root, monkeypatch)
    _record(project_root, "new-project", restart="stato di prova")
    _all_done(project_root, ["DevelopmentLead", "ContextKnowledge", "BestPracticeIdiomatic",
                             "DependencyManager", "RefactoringSynthesizer", "DecisionScribe",
                             "LessonsLearned", "TeamEvaluator"], "W03-sviluppo")
    details, extra = phasegate.check(project_root, "sviluppo", "W03")
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("CONDITION_RUNTIME", "warning", "DevEnvironment"),
        ("CONDITION_RUNTIME", "warning", "CIPipelineEngineer"),
        ("AUDIT_MISSING", "warning", "W03")]
    assert extra["runtime"] == ["DevEnvironment", "CIPipelineEngineer"]
    assert "SecuritySAST" not in extra["required"]


def test_cli_not_recorded(project_root, run_script):
    code, out = run_script(SCRIPT, "contesto")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "FLOW_NOT_RECORDED"


def test_cli_phase_unknown_and_pass(project_root, run_script):
    _record(project_root, "new-project")
    code, out = run_script(SCRIPT, "inesistente")
    assert code == 1 and out["details"][0]["code"] == "PHASE_UNKNOWN"
    _all_done(project_root, ["ContextKnowledge", "DocumentIngestion", "DocumentSynthesis"],
              "contesto")
    code, out = run_script(SCRIPT, "contesto")
    assert code == 0 and out["status"] == "pass" and out["gate"] == "none"
    assert set(out) >= {"gate", "required", "done", "runtime"}


LATER = "2026-11-20T10:00:00+02:00"


def _done_at(root, agent, task, finished):
    from avt import scheduler
    state = scheduler._load(root)
    state["done"].append({"agent": agent, "task": task, "status": "DONE", "model": "sonnet",
                          "started": finished, "finished": finished})
    scheduler._save(root, state)


def test_rerecorded_flow_ignores_previous_run(project_root, tmp_path, monkeypatch):
    agents = ["ProductLead", "RequirementsElicitation", "RequirementsQuality", "DecisionScribe"]
    _record(project_root, "new-project")
    _all_done(project_root, agents, "requisiti")
    old = _apr(project_root, tmp_path, "requisiti", answer="A")
    assert _codes(project_root, "requisiti") == []
    monkeypatch.setenv("AVT_NOW", LATER)
    flows.record(project_root, "new-project", {},
                 flows.resolve(project_root, "new-project", {}))
    assert _codes(project_root, "requisiti") == \
        [("STEP_NOT_DONE", a) for a in agents] + [("APPROVAL_PENDING", None)]
    assert approvals.latest(project_root, "requisiti")["id"] == old
    assert approvals.latest(project_root, "requisiti",
                            since=__import__("avt.clock").clock.parse_iso(LATER)) is None
    for agent in agents:
        _done_at(project_root, agent, "requisiti", LATER)
    new = _apr(project_root, tmp_path, "requisiti", answer="A")
    assert _codes(project_root, "requisiti") == []
    assert new != old


def test_rerecorded_flow_ignores_previous_wave_steps(project_root, monkeypatch):
    _record(project_root, "fix")
    _, extra = phasegate.check(project_root, "sviluppo", "W01")
    for agent in extra["required"]:
        _done(project_root, agent, "W01-T01")
    _, extra = phasegate.check(project_root, "sviluppo", "W01")
    assert extra["done"] == extra["required"] and extra["required"]
    monkeypatch.setenv("AVT_NOW", LATER)
    flows.record(project_root, "fix", {}, flows.resolve(project_root, "fix", {}))
    _, extra = phasegate.check(project_root, "sviluppo", "W01")
    assert extra["done"] == []


@pytest.mark.parametrize("answer,expected", [
    (None, ["APPROVAL_PENDING"]), ("reject", ["APPROVAL_NEGATIVE"]), ("A", [])])
def test_a_fact_never_hides_an_approval(project_root, tmp_path, answer, expected):
    _record(project_root, "feature", {"architecture_changed": "false"})
    _all_done(project_root, ["ArchitectureLead", "ArchitectureModeling"], "architettura")
    _apr(project_root, tmp_path, "architettura", answer)
    details, extra = phasegate.check(project_root, "architettura", None)
    codes = [d.code for d in details if d.code != "AUDIT_MISSING"]
    assert codes == expected and extra["gate"] == "approval"


def test_a_refusal_counts_where_the_flow_has_no_gate(project_root, tmp_path):
    _record(project_root, "feature")
    _all_done(project_root, ["DevelopmentLead", "WavePlanner"], "piano")
    assert _codes(project_root, "piano") == []
    apr = _apr(project_root, tmp_path, "piano", "reject")
    assert _codes(project_root, "piano") == [("APPROVAL_NEGATIVE", apr)]


def test_a_phase_without_its_audit_is_reported(project_root, monkeypatch):
    from avt import oversight
    _record(project_root, "feature")
    monkeypatch.setenv("AVT_NOW", "2026-10-20T10:00:00+02:00")
    assert "AUDIT_MISSING" not in [c.code for c in phasegate.check(project_root, "contesto", None)[0]]
    _done(project_root, "ContextKnowledge", "contesto")

    def missing():
        return [(d.severity, d.where) for d in phasegate.check(project_root, "contesto", None)[0]
                if d.code == "AUDIT_MISSING"]

    assert missing() == [("warning", "contesto")]
    oversight.record_audit(project_root, None, "contesto")
    assert missing() == []
    _done_at(project_root, "OversightMonitor", "contesto", LATER)
    assert missing() == []
    _done_at(project_root, "ContextKnowledge", "contesto", LATER)
    assert missing() == [("warning", "contesto")]


@pytest.mark.parametrize("answers,expected", [
    ([("rilascio", "A"), ("rilascio-produzione", "reject")], "APPROVAL_NEGATIVE"),
    ([("rilascio", "A"), ("rilascio-produzione", None)], "APPROVAL_PENDING"),
    ([("rilascio", "reject"), ("rilascio-produzione", "A")], None),
    ([("rilascio-produzione", "reject"), ("rilascio", "A")], None)])
def test_release_gate_counts_the_production_approval(project_root, tmp_path, answers, expected):
    _record(project_root, "new-project")
    for phase, answer in answers:
        _apr(project_root, tmp_path, phase, answer)
    found = [c for c, _ in _codes(project_root, "rilascio") if c.startswith("APPROVAL")]
    assert found == ([expected] if expected else [])
