import json

import pytest

from avt import ledger
from avt.errors import AvtError
from avt.models import normalize_signals, resolve_alias, select_model

SCRIPT = "skills/team-scheduler/scripts/model-select.py"


def test_simple_task_goes_haiku(project_root):
    m = select_model(project_root, "BackendEngineer", "W03-T02", "implement_from_plan",
                     {"files": 2, "context_size": 0.3})
    assert m["score"] == 0.07 and m["base_tier"] == "haiku" and m["final"] == "haiku"
    assert "id" not in m and m["profile"] == "cloud" and m["resolved_model"] == "haiku"
    assert "task_type:-1 (già al minimo)" in m["adjustments"]


def test_normalize_signals():
    s, missing = normalize_signals({"files": 20, "risk_tags": 1, "history": 3,
                                    "cross_module": True, "context_size": 5})
    assert s["files"] == 1 and s["risk_tags"] == 0.5 and s["history"] == 1
    assert s["cross_module"] == 1 and s["context_size"] == 1
    assert set(missing) == {"open_design", "novelty"}


def test_security_floor(project_root):
    m = select_model(project_root, "SecuritySAST", "W03-review", "review_small_diff", {})
    assert m["final"] == "sonnet"


def test_design_floor_and_range(project_root):
    m = select_model(project_root, "WavePlanner", "W03-T01", "design", {})
    assert m["base_tier"] == "haiku" and m["final"] == "sonnet"


def test_floor_for_final_review_on_wide_range(project_root):
    m = select_model(project_root, "BackendEngineer", "W03-T01", "final_review", {},
                     budget_tight=True)
    assert m["final"] == "sonnet" and "floor:sonnet" in m["adjustments"]


def test_complex_task_goes_opus(project_root):
    m = select_model(project_root, "BackendEngineer", "W03-T02", "integration",
                     {"files": 8, "cross_module": 1, "open_design": 1, "risk_tags": 2})
    assert m["score"] == 0.65 and m["base_tier"] == "opus" and m["final"] == "opus"


def test_escalation_from_round_4(project_root):
    m = select_model(project_root, "BackendEngineer", "W03-T02", "debug", {},
                     fix_round=4, previous_model="sonnet")
    assert m["final"] == "opus"
    m = select_model(project_root, "BackendEngineer", "W03-T02", "debug", {}, fix_round=3,
                     previous_model="sonnet")
    assert m["final"] == "haiku"


def test_budget_tight_lowers_but_not_security(project_root):
    base = {"files": 8, "cross_module": 1, "open_design": 1, "risk_tags": 2}
    m = select_model(project_root, "BackendEngineer", "W03-T02", "integration", base,
                     budget_tight=True)
    assert m["final"] == "sonnet" and "budget:-1" in m["adjustments"]
    m = select_model(project_root, "SecuritySAST", "W03-review", "review", {}, budget_tight=True)
    assert m["final"] == "sonnet"
    state = project_root / ".team-memory/stato"
    state.mkdir(parents=True, exist_ok=True)
    (state / "budget.json").write_text('{"tight": true}', encoding="utf-8")
    m = select_model(project_root, "BackendEngineer", "W03-T02", "integration", base)
    assert m["final"] == "sonnet"
    m = select_model(project_root, "BackendEngineer", "W03-T02", "integration", base,
                     budget_tight=False)
    assert m["final"] == "opus"


def test_hint_without_reason(project_root):
    with pytest.raises(AvtError) as e:
        select_model(project_root, "BackendEngineer", "W03-T02", "debug", {}, hint=1)
    assert e.value.code == "ARGS_INVALID"
    m = select_model(project_root, "BackendEngineer", "W03-T02", "debug", {}, hint=1,
                     hint_reason="dominio delicato")
    assert m["final"] == "sonnet"


def test_task_type_not_allowed(project_root):
    with pytest.raises(AvtError) as e:
        select_model(project_root, "BackendEngineer", "W03-T02", "inventato", {})
    assert e.value.code == "TASK_TYPE_NOT_ALLOWED" and e.value.status == "fail"


def test_history_from_ledger(project_root):
    for _ in range(3):
        ledger.append(project_root, "W03-T02", "fix-round", [])
    m = select_model(project_root, "BackendEngineer", "W03-T02", "debug", {})
    assert m["signals"]["history"] == 1 and "history" not in m["missing_signals"]
    m = select_model(project_root, "SecuritySAST", "W03-review", "debug", {})
    assert "history" in m["missing_signals"]


def _project_yaml(root, text):
    d = root / ".team-memory/config"
    d.mkdir(parents=True, exist_ok=True)
    (d / "project.yaml").write_text(text, encoding="utf-8")


def test_local_profile_resolves(project_root):
    _project_yaml(project_root, "profile: local\nlocal_models:\n  sonnet: qwen3.5\n")
    assert resolve_alias(project_root, "sonnet", "local") == "qwen3.5"
    with pytest.raises(AvtError) as e:
        resolve_alias(project_root, "opus", "local")
    assert e.value.code == "CONFIG_INVALID"
    m = select_model(project_root, "BackendEngineer", "W03-T02", "debug", {}, hint=1,
                     hint_reason="x")
    assert m["profile"] == "local" and m["resolved_model"] == "qwen3.5"


def test_hybrid_profile(project_root):
    _project_yaml(project_root, "profile: hybrid\nlocal_models:\n  haiku: l-small\n"
                  "hybrid:\n  cloud_tiers: [opus]\n")
    assert resolve_alias(project_root, "opus", "hybrid") == "opus"
    assert resolve_alias(project_root, "haiku", "hybrid") == "l-small"


def test_cli_records_msel(project_root, run_script):
    sig = project_root / "sig.json"
    sig.write_text(json.dumps({"files": 2, "context_size": 0.3}), encoding="utf-8")
    code, out = run_script(SCRIPT, "select", "--agent", "BackendEngineer", "--task", "W03-T02",
                           "--task-type", "implement_from_plan", "--signals", str(sig))
    assert code == 0 and out["tool"] == "model-select" and out["id"] == "MSEL-0001"
    assert (project_root / ".team-memory/stato/modelli/MSEL-0001.json").exists()
    assert out["final"] == "haiku"
    code, out = run_script(SCRIPT, "explain", "--id", "MSEL-0001")
    assert code == 0 and "haiku" in out["explanation"] and "Punteggio" in out["explanation"]
    code, out = run_script(SCRIPT, "explain", "--id", "MSEL-0099")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "MSEL_NOT_FOUND"


def test_cli_hint_without_reason(project_root, run_script):
    code, out = run_script(SCRIPT, "select", "--agent", "BackendEngineer", "--task", "W03-T02",
                           "--task-type", "debug", "--hint=+1")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
