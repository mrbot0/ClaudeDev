import shutil
from pathlib import Path

import pytest
import yaml

from avt import assignments

FIXTURE = Path(__file__).parent / "fixtures" / "waves" / "wave-03-ordini.md"
SCRIPT = "skills/lead-planning/scripts/validate-assignment.py"


@pytest.fixture
def root(project_root):
    waves = project_root / "docs" / "waves"
    waves.mkdir(parents=True)
    shutil.copy(FIXTURE, waves / FIXTURE.name)
    return project_root


def make_plan(lead="DevelopmentLead", t2_deps=("W03-T01",), **over):
    plan = {
        "schema_version": 1, "lead": lead, "phase": "sviluppo", "wave": "W03",
        "assignments": [
            {"task": "W03-T01", "agent": "BackendEngineer", "task_type": "implement_with_design",
             "complexity_hint": None, "inputs": ["docs/waves/wave-03-ordini.md"],
             "depends_on": [], "done_when": "controllo di uscita del task"},
            {"task": "W03-T02", "agent": "BackendEngineer", "task_type": "implement_from_plan",
             "complexity_hint": None, "inputs": ["docs/waves/wave-03-ordini.md"],
             "depends_on": list(t2_deps), "done_when": "controllo di uscita del task"},
        ],
    }
    plan.update(over)
    return plan


def codes(root, plan, lead="DevelopmentLead"):
    return [d.code for d in assignments.validate(root, plan, lead)]


def test_valid_plan(root):
    assert assignments.validate(root, make_plan(), "DevelopmentLead") == []


def test_overlap_parallel(root):
    details = assignments.validate(root, make_plan(t2_deps=()), "DevelopmentLead")
    assert [d.code for d in details] == ["FILE_OVERLAP_PARALLEL"]
    assert "src/ordini/router.py" in details[0].message


def test_overlap_transitive_dependency_is_ordered(root):
    plan = make_plan(t2_deps=())
    plan["assignments"].append({"task": "W03-review", "agent": "BackendEngineer",
                                "task_type": "review", "done_when": "x",
                                "depends_on": ["W03-T01"], "files": ["a.py"]})
    plan["assignments"][1]["depends_on"] = ["W03-review"]
    assert codes(root, plan) == []


def agent_plan(agent, task_type="implement_with_design", lead="DevelopmentLead"):
    plan = make_plan(lead=lead)
    plan["assignments"] = [{"task": "W03-T01", "agent": agent, "task_type": task_type,
                            "done_when": "x", "depends_on": []}]
    return plan


@pytest.mark.parametrize("lead,agent,expected", [
    ("DevelopmentLead", "Ghost", ["AGENT_UNKNOWN"]),
    ("DevelopmentLead", "ThreatModeling", ["AGENT_NOT_IN_GROUP"]),
    ("DevelopmentLead", "SecuritySAST", []),
    ("DevelopmentLead", "ContextKnowledge", []),
    ("QualityLead", "TechnicalWriter", []),
    ("DevelopmentLead", "CodePorting", []),
    ("DevelopmentLead", "PortEquivalenceVerifier", []),
    ("PortingLead", "WavePlanner", []),
    ("PortingLead", "DatabasePorting", []),
    ("PortingLead", "BackendEngineer", ["AGENT_NOT_IN_GROUP"]),
    ("QualityLead", "SupplyChainSecurity", []),
    ("DevelopmentLead", "CIPipelineEngineer", []),
    ("DevelopmentLead", "DeploymentOrchestrator", ["AGENT_NOT_IN_GROUP"]),
    ("DeliveryLead", "DeploymentOrchestrator", []),
    ("DeliveryLead", "DynamicSecurityTesting", []),
    ("DeliveryLead", "BackendEngineer", ["AGENT_NOT_IN_GROUP"]),
    ("ProductLead", "OversightMonitor", ["AGENT_NOT_IN_GROUP"]),
    ("DevelopmentLead", "QualityLead", ["AGENT_NOT_IN_GROUP"]),
    ("EngineeringManager", "QualityLead", []),
    ("EngineeringManager", "OversightMonitor", ["AGENT_NOT_IN_GROUP"]),
])
def test_agent_rules(root, lead, agent, expected):
    assert codes(root, agent_plan(agent, lead=lead), lead) == expected


SPECIALISTS = {
    "AIIntegration": ("ArchitectureLead", "DevelopmentLead"), "EmbeddedIoT": ("ArchitectureLead", "DevelopmentLead"),
    "WebPerformanceSEO": ("QualityLead", "DeliveryLead"), "ProductAnalytics": ("ProductLead", "QualityLead"),
    "DesktopEngineer": ("DevelopmentLead",), "MLEngineer": ("ArchitectureLead", "DevelopmentLead"),
    "OnPremInfrastructure": ("DeliveryLead",), "BIReporting": ("ProductLead", "DevelopmentLead")}


@pytest.mark.parametrize("agent", SPECIALISTS)
def test_specialists_by_lead(agent):
    """La riga "Chi lo chiama" della specifica 09; `DevelopmentLead` li ha tutti nel suo gruppo."""
    leads = {lead for lead in assignments.LEAD_GROUPS if assignments.allowed(lead, agent)}
    assert leads == {*SPECIALISTS[agent], "DevelopmentLead"}


def test_specialist_needs_a_reason(root):
    """Si attiva solo se il software lo richiede: il piano dice perché."""
    plan = agent_plan("AIIntegration")
    for reason in (None, "", "  ", 3):
        plan["assignments"][0]["reason"] = reason
        details = assignments.validate(root, plan, "DevelopmentLead")
        assert [d.code for d in details] == ["PLAN_INVALID"] and "reason" in details[0].message, reason
    plan["assignments"][0]["reason"] = "ADR-0004: riassunto dei documenti con un modello linguistico"
    assert codes(root, plan) == []


def test_task_types(root):
    assert codes(root, agent_plan("DependencyManager", "design")) == ["TASK_TYPE_NOT_ALLOWED"]
    assert codes(root, agent_plan("WavePlanner", "design")) == []
    assert codes(root, agent_plan("BackendEngineer", "teleport")) == ["TASK_TYPE_NOT_ALLOWED"]


def test_cycle_and_done_when(root):
    plan = make_plan(t2_deps=("W03-T01",))
    plan["assignments"][0]["depends_on"] = ["W03-T02"]
    plan["assignments"][1]["done_when"] = ""
    found = codes(root, plan)
    assert "DEPENDENCY_CYCLE" in found and "MISSING_DONE_WHEN" in found


def test_plan_level_errors(root):
    plan = make_plan()
    plan["assignments"][1]["task"] = "W03-T01"
    plan["assignments"][1]["depends_on"] = []
    assert "PLAN_INVALID" in codes(root, plan)
    assert "PLAN_INVALID" in codes(root, make_plan(), lead="QualityLead")
    plan = make_plan()
    del plan["assignments"][0]["agent"]
    assert "PLAN_INVALID" in codes(root, plan)


def test_missing_wave_is_a_detail(project_root):
    assert codes(project_root, make_plan()) == ["WAVE_NOT_FOUND"]


def test_no_wave_no_files_no_file_check(root):
    plan = make_plan(t2_deps=())
    del plan["wave"]
    assert codes(root, plan) == []


def write(root, plan):
    path = root / "piano.yaml"
    path.write_text(yaml.safe_dump(plan), encoding="utf-8")
    return str(path)


def test_cli(root, run_script):
    code, out = run_script(SCRIPT, "validate", write(root, make_plan()), "--lead", "DevelopmentLead")
    assert code == 0 and out["status"] == "pass"
    code, out = run_script(SCRIPT, "validate", write(root, make_plan(t2_deps=())),
                           "--lead", "DevelopmentLead")
    assert code == 1 and out["details"][0]["code"] == "FILE_OVERLAP_PARALLEL"
    code, out = run_script(SCRIPT, "validate", str(root / "nope.yaml"), "--lead", "DevelopmentLead")
    assert code == 1 and out["details"][0]["code"] == "PLAN_INVALID"
    bad = root / "bad.yaml"
    bad.write_text("a: [", encoding="utf-8")
    code, out = run_script(SCRIPT, "validate", str(bad), "--lead", "DevelopmentLead")
    assert code == 1 and out["details"][0]["code"] == "PLAN_INVALID"


def test_wave_task_problems_are_plan_invalid(root):
    path = root / "docs" / "waves" / FIXTURE.name
    path.write_text(FIXTURE.read_text(encoding="utf-8").replace(
        "* **File:** crea `src/ordini/elenco.py`; modifica `src/ordini/router.py`; "
        "test `tests/ordini/test_elenco.py`", "* **File:** da definire"), encoding="utf-8")
    details = assignments.validate(root, make_plan(), "DevelopmentLead")
    assert [(d.code, d.where) for d in details] == [("PLAN_INVALID", "W03-T01")]
    assert "campo File senza percorsi" in details[0].message


@pytest.mark.parametrize("field,value", [("task", ["W03-T01"]), ("task", {"id": 1}),
                                         ("agent", ["BackendEngineer"]), ("agent", 7)])
def test_non_text_task_or_agent_is_plan_invalid(root, run_script, field, value):
    plan = make_plan(t2_deps=())
    plan["assignments"][0][field] = value
    details = assignments.validate(root, plan, "DevelopmentLead")
    assert [(d.code, d.where) for d in details] == [("PLAN_INVALID", "assignments[0]")]
    assert field in details[0].message
    code, out = run_script(SCRIPT, "validate", write(root, plan), "--lead", "DevelopmentLead")
    assert code == 1 and out["details"][0]["code"] == "PLAN_INVALID"


def test_int_task_ids_are_coerced(root):
    plan = make_plan(t2_deps=())
    plan["assignments"][0]["task"] = 101
    plan["assignments"][1]["depends_on"] = [101]
    assert assignments.validate(root, plan, "DevelopmentLead") == []
    plan["assignments"][1]["task"] = "101"
    assert [(d.code, d.where) for d in assignments.validate(root, plan, "DevelopmentLead")
            if d.code == "PLAN_INVALID"] == [("PLAN_INVALID", "101")]


def phase_plan(*rows, **over):
    """Piano della fase `architettura`: tutte le assegnazioni hanno l'ID della fase."""
    plan = {"schema_version": 1, "lead": "ArchitectureLead", "phase": "architettura",
            "assignments": [{"task": "architettura", "agent": agent, "task_type": "design",
                             "done_when": done, **extra} for agent, done, extra in rows]}
    plan.update(over)
    return plan


def problems(root, plan):
    return [(d.code, d.message) for d in assignments.validate(root, plan, "ArchitectureLead")]


def test_agents_of_a_phase_share_the_phase_id(root):
    plan = phase_plan(("ArchitectureModeling", "modello proposto", {"step": 1}),
                      ("DomainModeling", "dominio completo", {"step": 1}),
                      ("DevilsAdvocate", "obiezioni scritte", {"step": 2}),
                      ("ArchitectureModeling", "obiezioni integrate", {"step": 3}))
    assert problems(root, plan) == []
    for row in plan["assignments"]:
        del row["step"]  # senza `step` vale l'ordine dell'elenco
    assert problems(root, plan) == []


def test_same_phase_assignment_twice_is_refused(root):
    row = ("DomainModeling", "dominio completo", {})
    assert [c for c, _ in problems(root, phase_plan(row, row))] == ["PLAN_INVALID"]


def test_same_agent_twice_in_one_step_is_refused(root):
    plan = phase_plan(("ArchitectureModeling", "a", {"step": 1}), ("ArchitectureModeling", "b", {"step": 1}))
    assert [c for c, _ in problems(root, plan)] == ["PLAN_INVALID"]


@pytest.mark.parametrize("step", [0, -1, True, "1", 1.5])
def test_step_must_be_a_positive_integer(root, step):
    assert [c for c, _ in problems(root, phase_plan(("DomainModeling", "x", {"step": step})))] \
        == ["PLAN_INVALID"]


def test_step_on_all_phase_assignments_or_none(root):
    plan = phase_plan(("ArchitectureModeling", "a", {"step": 1}), ("DomainModeling", "b", {}))
    assert [c for c, _ in problems(root, plan)] == ["PLAN_INVALID"]


def test_phase_assignments_in_one_step_need_disjoint_files(root):
    rows = [("ArchitectureModeling", "a", {"step": 1, "files": ["m.md"]}),
            ("DomainModeling", "b", {"step": 1, "files": ["m.md"]})]
    assert [c for c, _ in problems(root, phase_plan(*rows))] == ["FILE_OVERLAP_PARALLEL"]
    rows[1][2]["step"] = 2
    assert problems(root, phase_plan(*rows)) == []


def test_depending_on_the_phase_itself_explains_step(root):
    plan = phase_plan(("DomainModeling", "x", {"depends_on": ["architettura"]}))
    (code, message), = problems(root, plan)
    assert code == "PLAN_INVALID" and "step" in message


def test_wave_task_ids_stay_unique(root):
    plan = make_plan()
    plan["assignments"][1].update(task="W03-T01", depends_on=[])
    assert "PLAN_INVALID" in codes(root, plan)
