import json
import shutil
from pathlib import Path

import pytest
import yaml

from avt import flows
from avt.agents import AGENTS
from avt.errors import AvtError

PLUGIN = Path(__file__).resolve().parent.parent
TEMPLATE = PLUGIN / "skills" / "orchestrate-flow" / "templates" / "profiles.yaml"
SCRIPT = "skills/orchestrate-flow/scripts/flow-profile.py"


@pytest.fixture
def cfg(project_root):
    d = project_root / ".team-memory" / "config"
    d.mkdir(parents=True)
    shutil.copy(TEMPLATE, d / "profiles.yaml")
    return d


def _code(excinfo):
    return excinfo.value.code


def test_evaluate():
    ev = flows.evaluate
    assert ev("stack.cloud != none", {"stack": {"cloud": "aws"}}, {}) is True
    assert ev("stack.cloud != none", {"stack": {"cloud": "none"}}, {}) is False
    assert ev("stack.cloud != none", {}, {}) is False
    assert ev("stack.cloud != none", {"stack": {}}, {}) is False
    assert ev("wave == first", {}, {}) == "runtime"
    assert ev("wave == first", {}, {"wave": "first"}) is True
    assert ev("wave == first", {}, {"wave": "second"}) is False
    assert ev("smoke_tests_requested", {}, {"smoke_tests_requested": "false"}) is False
    assert ev("smoke_tests_requested", {}, {"smoke_tests_requested": "true"}) is True
    assert ev("smoke_tests_requested", {}, {}) == "runtime"
    for bad in ("stack.cloud >= 2", "foo == 1", "", "a == b == c"):
        with pytest.raises(AvtError) as e:
            ev(bad, {}, {})
        assert _code(e) == "CONDITION_INVALID" and e.value.status == "fail"


def test_resolve_new_project_cloud_none(project_root, cfg):
    (cfg / "project.yaml").write_text("stack:\n  cloud: none\n", encoding="utf-8")
    out = flows.resolve(project_root, "new-project", {})
    phases = {p["id"]: p for p in out["phases"]}
    arch_agents = [a for s in phases["architettura"]["steps"] for a in s["agents"]]
    assert "CloudPlatformEngineer" not in arch_agents
    assert any(s["agents"] == ["CloudPlatformEngineer"] for s in out["skipped"]
               if s["phase"] == "architettura")
    dev = phases["sviluppo"]
    assert dev["per_wave"] is True and dev["gate"] == "wave_exit"
    step = next(s for s in dev["steps"] if s["agents"] == ["DevEnvironment", "CIPipelineEngineer"])
    assert step["condition"] == "runtime" and step["when"] == "wave == first"
    assert phases["contesto"]["gate"] == "none"


def test_resolve_without_project_yaml(project_root, cfg):
    out = flows.resolve(project_root, "new-project", {})
    skipped = [s["agents"] for s in out["skipped"]]
    assert ["CloudPlatformEngineer"] in skipped


def test_resolve_all_core_flows(project_root, cfg):
    for flow in ("new-project", "feature", "fix", "review", "ingest-docs"):
        out = flows.resolve(project_root, flow, {})
        assert out["id"] == flow and out["phases"]
        for ph in out["phases"]:
            for st in ph["steps"]:
                assert set(st["agents"]) <= set(AGENTS)
            if ph["lead"]:
                assert ph["lead"] in AGENTS


def test_dynamic_steps(project_root, cfg):
    out = flows.resolve(project_root, "feature", {})
    dev = next(p for p in out["phases"] if p["id"] == "sviluppo")
    kinds = [s["dynamic"] for s in dev["steps"]]
    assert "developers_from_plan" in kinds and "plus_routing" in kinds
    plus = next(s for s in dev["steps"] if s["dynamic"] == "plus_routing")
    assert "SecuritySAST" in plus["agents"]
    last = dev["steps"][-1]
    assert last["priority"] == 4 and last["parallel"] is True
    arch = next(p for p in out["phases"] if p["id"] == "architettura")
    assert arch["gate"] == "approval" and arch["gate_when"] == "architecture_changed"


def test_unknown_flow(project_root, cfg):
    with pytest.raises(AvtError) as e:
        flows.resolve(project_root, "port", {})
    assert _code(e) == "FLOW_UNKNOWN" and e.value.status == "fail"


def test_profiles_missing(project_root):
    with pytest.raises(AvtError) as e:
        flows.resolve(project_root, "feature", {})
    assert _code(e) == "CONFIG_MISSING" and e.value.status == "not_run"


def _write_profile(cfg, step_yaml, extra=""):
    text = ("schema_version: 1\nflows:\n  feature:\n    phases:\n      - id: contesto\n"
            f"        steps:\n          - {step_yaml}\n{extra}        gate: none\n")
    (cfg / "profiles.yaml").write_text(text, encoding="utf-8")


def test_profile_unknown_agent(project_root, cfg):
    _write_profile(cfg, "[Ghost]")
    with pytest.raises(AvtError) as e:
        flows.load_profiles(project_root)
    assert _code(e) == "CONFIG_INVALID"


def test_profile_invalid_structure(project_root, cfg):
    _write_profile(cfg, "{parallel: [ContextKnowledge], pippo: 1}")
    with pytest.raises(AvtError) as e:
        flows.load_profiles(project_root)
    assert _code(e) == "CONFIG_INVALID"
    _write_profile(cfg, "[ContextKnowledge]", "        colore: blu\n")
    with pytest.raises(AvtError) as e:
        flows.load_profiles(project_root)
    assert _code(e) == "CONFIG_INVALID"
    _write_profile(cfg, "[ContextKnowledge]")
    (cfg / "profiles.yaml").write_text(
        (cfg / "profiles.yaml").read_text(encoding="utf-8").replace("none", "boh"),
        encoding="utf-8")
    with pytest.raises(AvtError) as e:
        flows.load_profiles(project_root)
    assert _code(e) == "CONFIG_INVALID"


def test_record_and_load(project_root, cfg):
    with pytest.raises(AvtError) as e:
        flows.load_recorded(project_root)
    assert _code(e) == "FLOW_NOT_RECORDED" and e.value.status == "not_run"
    resolved = flows.resolve(project_root, "fix", {})
    path = flows.record(project_root, "fix", {}, resolved)
    assert path.name == "flusso.json"
    data = flows.load_recorded(project_root)
    assert data["flow"] == "fix" and data["schema_version"] == 1
    assert data["resolved"]["id"] == "fix" and data["facts"] == {}


def test_cli_record(project_root, cfg, run_script):
    flusso = project_root / ".team-memory" / "stato" / "flusso.json"
    code, out = run_script(SCRIPT, "feature", "--fact", "architecture_changed=false")
    assert code == 0 and out["status"] == "pass" and out["recorded"] is None
    assert out["flow"]["id"] == "feature" and not flusso.exists()
    code, out = run_script(SCRIPT, "feature", "--fact", "architecture_changed=false", "--record")
    assert code == 0 and out["recorded"]
    data = json.loads(flusso.read_text(encoding="utf-8"))
    assert data["flow"] == "feature" and data["facts"] == {"architecture_changed": "false"}


def test_cli_bad_fact(project_root, cfg, run_script):
    for bad in ("pippo=1", "wave"):
        code, out = run_script(SCRIPT, "feature", "--fact", bad)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_cli_unknown_flow(project_root, cfg, run_script):
    code, out = run_script(SCRIPT, "port")
    assert code == 1 and out["details"][0]["code"] == "FLOW_UNKNOWN"
