import json

import pytest

from avt import budget, flows, models, scheduler
from avt.errors import AvtError

SCRIPT = "skills/budget-control/scripts/budget.py"
T2 = "2026-10-17T12:00:00+02:00"


def _done(root, agent, task, model="sonnet"):
    state = scheduler._load(root)
    state["done"].append({"agent": agent, "task": task, "status": "DONE", "model": model,
                          "started": T2, "finished": T2})
    scheduler._save(root, state)


def _usage(root):
    path = root / ".team-memory" / "stato" / "budget.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_add_and_check(project_root, run_script):
    out = budget.add(project_root, "BackendEngineer", "W03-T02", 500000, None)
    assert out["tight"] is False and out["percent"] == 50.0
    out = budget.add(project_root, "BackendEngineer", "W03-T02", 300000, None)
    assert out["tight"] is True and out["percent"] == 80.0
    code, res = run_script(SCRIPT, "check")
    assert code == 0 and res["status"] == "pass" and res["tight"] is True
    assert [d["code"] for d in res["details"]] == ["BUDGET_WARNING"]
    assert res["percent"] == 80.0 and res["total"] == 800000 and res["budget"] == 1000000
    budget.add(project_root, "BackendEngineer", "W03-T02", 300000, None)
    code, res = run_script(SCRIPT, "check")
    assert code == 1 and res["status"] == "fail"
    assert [d["code"] for d in res["details"]] == ["BUDGET_EXCEEDED"]


def test_add_via_cli_writes_state(project_root, run_script):
    code, res = run_script(SCRIPT, "add", "--agent", "BackendEngineer", "--task", "W03-T02",
                           "--tokens", "1234", "--model", "haiku")
    assert code == 0 and res["total"] == 1234
    assert _usage(project_root)["usage"][0]["model"] == "haiku"


def test_check_without_file(project_root, run_script):
    code, res = run_script(SCRIPT, "check")
    assert code == 0 and res["total"] == 0 and res["tight"] is False and res["details"] == []


def test_model_select_sees_tight(project_root):
    budget.add(project_root, "BackendEngineer", "W03-T02", 800000, None)
    m = models.select_model(project_root, "BackendEngineer", "W03-T02",
                            "implement_with_design", {})
    assert any(a.startswith("budget:-1") for a in m["adjustments"])


def test_add_infers_model_and_phase(project_root):
    _done(project_root, "BackendEngineer", "W03-T02", "sonnet")
    budget.add(project_root, "BackendEngineer", "W03-T02", 10, None)
    budget.add(project_root, "ProductLead", "requisiti", 10, None)
    usage = _usage(project_root)["usage"]
    assert (usage[0]["model"], usage[0]["phase"], usage[0]["wave"]) == ("sonnet", "sviluppo", "W03")
    assert (usage[1]["model"], usage[1]["phase"], usage[1]["wave"]) == (None, "requisiti", None)
    assert usage[0]["at"] == "2026-10-17T10:00:00+02:00"


def test_add_phase_from_recorded_flow(project_root):
    flows.init_config(project_root)
    flows.record(project_root, "new-project", {}, flows.resolve(project_root, "new-project", {}))
    budget.add(project_root, "ContextKnowledge", "accettazione", 5, None)
    assert _usage(project_root)["usage"][0]["phase"] == "accettazione"


def test_report_filters(project_root):
    budget.add(project_root, "BackendEngineer", "W03-T02", 100, "sonnet")
    budget.add(project_root, "ProductLead", "requisiti", 40, "opus")
    rep = budget.report(project_root, None, "W03")
    assert rep["total"] == 100 and rep["by_agent"] == {"BackendEngineer": 100}
    assert rep["by_model"] == {"sonnet": 100} and rep["by_phase"] == {"sviluppo": 100}
    assert budget.report(project_root, "requisiti", None)["total"] == 40
    assert budget.report(project_root, None, None)["total"] == 140


def test_estimate_no_history(project_root):
    flows.init_config(project_root)
    est, details = budget.estimate(project_root, "new-project")
    assert [d.code for d in details] == ["NO_HISTORY"] and details[0].severity == "warning"
    assert est["total"] > 0
    phases = {p["id"]: p["tokens"] for p in est["phases"]}
    assert phases["contesto"] == 60000 * 2 + 60000 + 20000
    assert est["budget"] == 1000000
    budget.add(project_root, "ContextKnowledge", "contesto", 10000, "sonnet")
    est, _ = budget.estimate(project_root, "new-project")
    phases = {p["id"]: p["tokens"] for p in est["phases"]}
    assert phases["contesto"] == 10000 * 2 + 60000 + 20000


def test_estimate_cli(project_root, run_script):
    flows.init_config(project_root)
    code, res = run_script(SCRIPT, "estimate", "--flow", "feature")
    assert code == 0 and res["total"] > 0 and res["details"][0]["code"] == "NO_HISTORY"
    code, res = run_script(SCRIPT, "estimate", "--flow", "nessuno")
    assert code == 1 and res["details"][0]["code"] == "FLOW_UNKNOWN"


def test_add_errors(project_root, run_script):
    code, res = run_script(SCRIPT, "add", "--agent", "BackendEngineer", "--task", "W03-T02",
                           "--tokens", "-1")
    assert code == 2 and res["details"][0]["code"] == "ARGS_INVALID"
    code, res = run_script(SCRIPT, "add", "--agent", "Ghost", "--task", "W03-T02",
                           "--tokens", "5")
    assert code == 2 and res["details"][0]["code"] == "UNKNOWN_AGENT"
    with pytest.raises(AvtError):
        budget.add(project_root, "BackendEngineer", "W03-T02", -1, None)


def test_budget_counts_only_recorded_run(project_root, monkeypatch, run_script):
    budget.add(project_root, "BackendEngineer", "W03-T02", 900000, None)
    assert budget.status(project_root)["tight"] is True
    flows.init_config(project_root)
    monkeypatch.setenv("AVT_NOW", "2026-11-20T10:00:00+02:00")
    flows.record(project_root, "feature", {}, flows.resolve(project_root, "feature", {}))
    st = budget.status(project_root)
    assert st["total"] == 0 and st["tight"] is False and st["percent"] == 0.0
    assert budget.report(project_root, None, None)["total"] == 0
    out = budget.add(project_root, "BackendEngineer", "W03-T02", 100, None)
    assert out["total"] == 100 and out["tight"] is False
    data = _usage(project_root)
    assert len(data["usage"]) == 2 and data["total"] == 100 and data["tight"] is False
    assert budget.report(project_root, None, None)["by_agent"] == {"BackendEngineer": 100}
    code, res = run_script(SCRIPT, "check")
    assert code == 0 and res["total"] == 100 and res["details"] == []


@pytest.mark.parametrize("entry", [
    {"agent": "BackendEngineer", "task": "W01-T01", "tokens": "abc",
     "at": "2026-10-17T10:00:00+02:00"},
    {"agent": "BackendEngineer", "task": "W01-T01", "tokens": True,
     "at": "2026-10-17T10:00:00+02:00"},
    {"agent": "BackendEngineer", "task": "W01-T01", "tokens": 5, "at": "ieri"},
    "non una mappa",
])
def test_hand_edited_budget_is_state_corrupt(project_root, run_script, entry):
    path = project_root / ".team-memory" / "stato" / "budget.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"usage": [entry]}), encoding="utf-8")
    for call in (lambda: budget.status(project_root),
                 lambda: budget.report(project_root, None, None),
                 lambda: budget.add(project_root, "BackendEngineer", "W01-T01", 5, None)):
        with pytest.raises(AvtError) as exc:
            call()
        assert exc.value.code == "STATE_CORRUPT"
    code, res = run_script(SCRIPT, "check")
    assert code == 2 and res["details"][0]["code"] == "STATE_CORRUPT"
