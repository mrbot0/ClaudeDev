import json

import pytest

from cvt.errors import CvtError
from cvt.scheduler import done, enqueue, next_batch, start, status_view

SCRIPT = "skills/team-scheduler/scripts/scheduler.py"

REVIEWERS = ["InductionAlgorithmic", "SecuritySAST", "BestPracticeIdiomatic",
             "IntegrationDependencies", "ArchitectureDesignPattern", "ResourceConcurrency",
             "TestingRegression", "DocAPIContract", "DataEncodingFormat",
             "LanguageInteroperability", "DebuggingRCA", "RefactoringSynthesizer"]


def _state(root):
    return root / ".team-memory" / "stato" / "scheduler.json"


def _halt(root, reason="violazione critica"):
    path = root / ".team-memory" / "stato" / "supervisione" / "halt.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"reason": reason, "code": "X"}), encoding="utf-8")


def test_priority_then_fifo(project_root):
    enqueue(project_root, "DecisionScribe", "W01-lessons", "summarize", 4)
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2)
    enqueue(project_root, "WavePlanner", "piano", "design", 1)
    enqueue(project_root, "TestingRegression", "W01-review2", "review", 2)
    batch = next_batch(project_root)
    assert [x["agent"] for x in batch] == [
        "WavePlanner", "SecuritySAST", "TestingRegression", "DecisionScribe"]
    assert set(batch[0]) == {"agent", "task", "task_type", "model", "msel"}
    assert batch[0]["model"] == batch[0]["msel"]["final"] and "id" not in batch[0]["msel"]


def test_max_active_10(project_root):
    for i, a in enumerate(REVIEWERS):
        enqueue(project_root, a, f"W01-r{i}", "review", 2)
    assert len(next_batch(project_root)) == 10
    assert len(next_batch(project_root, 4)) == 4
    for item in next_batch(project_root)[:3]:
        start(project_root, item["agent"], item["task"], item["model"], None)
    assert len(next_batch(project_root)) == 7
    assert status_view(project_root)["free_slots"] == 7


def test_max_developers_5(project_root):
    for i in range(7):
        enqueue(project_root, "BackendEngineer", f"W01-T{i}", "implement_from_plan", 1)
    enqueue(project_root, "SecuritySAST", "W01-rev", "review", 2)
    batch = next_batch(project_root)
    assert [b["agent"] for b in batch].count("BackendEngineer") == 5
    assert "SecuritySAST" in [b["agent"] for b in batch]
    for b in batch[:5]:
        start(project_root, b["agent"], b["task"], b["model"], None)
    assert status_view(project_root)["free_developer_slots"] == 0
    with pytest.raises(CvtError) as e:
        start(project_root, "BackendEngineer", "W01-T5", "haiku", None)
    assert e.value.code == "LIMIT_REACHED" and e.value.status == "fail"


def test_local_profile_limits(project_root):
    cfg = project_root / ".team-memory" / "config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text(
        "schema_version: 1\nprofile: local\nlocal_models: {haiku: m1, sonnet: m2, opus: m3}\n",
        encoding="utf-8")
    for i, a in enumerate(REVIEWERS[:6]):
        enqueue(project_root, a, f"W01-r{i}", "review", 2)
    assert len(next_batch(project_root)) == 3
    assert status_view(project_root)["limits"]["max_active"] == 3
    assert json.loads(_state(project_root).read_text(encoding="utf-8"))["profile"] == "local"


def test_dependencies_block_until_done(project_root):
    enqueue(project_root, "BackendEngineer", "W01-T01", "implement_from_plan", 1)
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2, ["W01-T01"])
    assert [b["task"] for b in next_batch(project_root)] == ["W01-T01"]
    start(project_root, "BackendEngineer", "W01-T01", "sonnet", "MSEL-0001")
    assert [b["task"] for b in next_batch(project_root)] == []
    assert done(project_root, "BackendEngineer", "W01-T01", "DONE") == ["W01-review"]
    assert [b["task"] for b in next_batch(project_root)] == ["W01-review"]


def test_done_with_concerns_satisfies(project_root):
    enqueue(project_root, "BackendEngineer", "W01-T01", "implement_from_plan", 1)
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2, ["W01-T01"])
    start(project_root, "BackendEngineer", "W01-T01", "sonnet", None)
    assert done(project_root, "BackendEngineer", "W01-T01", "DONE_WITH_CONCERNS") == ["W01-review"]


def test_blocked_dependency_does_not_unblock(project_root):
    enqueue(project_root, "BackendEngineer", "W01-T01", "implement_from_plan", 1)
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2, ["W01-T01"])
    start(project_root, "BackendEngineer", "W01-T01", "sonnet", None)
    assert done(project_root, "BackendEngineer", "W01-T01", "BLOCKED") == []
    assert next_batch(project_root) == []


def test_partial_dependencies_not_unblocked(project_root):
    for t in ("W01-T01", "W01-T02"):
        enqueue(project_root, "BackendEngineer", t, "implement_from_plan", 1)
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2, ["W01-T01", "W01-T02"])
    start(project_root, "BackendEngineer", "W01-T01", "sonnet", None)
    start(project_root, "BackendEngineer", "W01-T02", "sonnet", None)
    assert done(project_root, "BackendEngineer", "W01-T01", "DONE") == []
    assert done(project_root, "BackendEngineer", "W01-T02", "DONE") == ["W01-review"]


def test_cycle_detected(project_root):
    enqueue(project_root, "BackendEngineer", "A", "implement_from_plan", 1, ["B"])
    enqueue(project_root, "APIEngineer", "B", "implement_from_plan", 1, ["C"])
    with pytest.raises(CvtError) as e:
        enqueue(project_root, "DataEngineer", "C", "implement_from_plan", 1, ["A"])
    assert e.value.code == "DEPENDENCY_CYCLE" and e.value.status == "fail"
    with pytest.raises(CvtError) as e:
        enqueue(project_root, "DataEngineer", "S", "implement_from_plan", 1, ["S"])
    assert e.value.code == "DEPENDENCY_CYCLE" and e.value.status == "fail"
    assert len(status_view(project_root)["queue"]) == 2


def test_already_active_and_priority(project_root):
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2)
    with pytest.raises(CvtError) as e:
        enqueue(project_root, "SecuritySAST", "W01-review", "review", 2)
    assert e.value.code == "ALREADY_ACTIVE" and e.value.status == "fail"
    start(project_root, "SecuritySAST", "W01-review", "sonnet", None)
    with pytest.raises(CvtError) as e:
        enqueue(project_root, "SecuritySAST", "W01-review", "review", 2)
    assert e.value.code == "ALREADY_ACTIVE" and e.value.status == "fail"
    for bad in (0, 5, True):
        with pytest.raises(CvtError) as e:
            enqueue(project_root, "SecuritySAST", "W01-x", "review", bad)
        assert e.value.code == "ARGS_INVALID"


def test_not_queued(project_root):
    with pytest.raises(CvtError) as e:
        start(project_root, "SecuritySAST", "nope", "sonnet", None)
    assert e.value.code == "NOT_QUEUED" and e.value.status == "fail"


def test_next_does_not_write(project_root):
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2)
    before = _state(project_root).read_bytes()
    files = sorted((project_root / ".team-memory").rglob("*"))
    assert next_batch(project_root)
    assert _state(project_root).read_bytes() == before
    assert sorted((project_root / ".team-memory").rglob("*")) == files


def test_unknown_agent(project_root):
    with pytest.raises(CvtError) as e:
        enqueue(project_root, "Nobody", "t", "review", 2)
    assert e.value.code == "UNKNOWN_AGENT"


def test_stored_signals_drive_model(project_root):
    enqueue(project_root, "BackendEngineer", "W03-T02", "integration", 1,
            signals={"files": 8, "cross_module": 1, "open_design": 1, "risk_tags": 2})
    assert next_batch(project_root)[0]["model"] == "opus"


def test_flow_halted(project_root, run_script):
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2)
    _halt(project_root)
    assert next_batch(project_root) == []
    code, out = run_script(SCRIPT, "--root", str(project_root), "next")
    assert code == 0 and out["status"] == "pass" and out["batch"] == []
    d = [x for x in out["details"] if x["code"] == "FLOW_HALTED"]
    assert d and d[0]["severity"] == "warning" and "violazione critica" in d[0]["message"]
    with pytest.raises(CvtError) as e:
        start(project_root, "SecuritySAST", "W01-review", "sonnet", None)
    assert e.value.code == "FLOW_HALTED" and e.value.status == "fail"
    code, out = run_script(SCRIPT, "--root", str(project_root), "start", "--agent",
                           "SecuritySAST", "--task", "W01-review", "--model", "sonnet")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "FLOW_HALTED"


def test_cli_flow(project_root, run_script):
    r = str(project_root)
    sig = project_root / "sig.json"
    sig.write_text(json.dumps({"files": 2}), encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", r, "enqueue", "--agent", "SecuritySAST",
                           "--task", "W01-review", "--task-type", "review", "--priority", "2",
                           "--depends-on", "W01-T01", "--signals", str(sig))
    assert code == 0 and out["item"]["depends_on"] == ["W01-T01"]
    run_script(SCRIPT, "--root", r, "enqueue", "--agent", "BackendEngineer", "--task",
               "W01-T01", "--task-type", "implement_from_plan", "--priority", "1")
    code, out = run_script(SCRIPT, "--root", r, "next")
    assert code == 0 and [b["task"] for b in out["batch"]] == ["W01-T01"]
    model = out["batch"][0]["model"]
    code, _ = run_script(SCRIPT, "--root", r, "start", "--agent", "BackendEngineer",
                         "--task", "W01-T01", "--model", model, "--selection", "MSEL-0001")
    assert code == 0
    code, out = run_script(SCRIPT, "--root", r, "status")
    assert out["free_slots"] == 9 and out["active"][0]["model_selection"] == "MSEL-0001"
    code, out = run_script(SCRIPT, "--root", r, "done", "--agent", "BackendEngineer",
                           "--task", "W01-T01", "--status", "DONE")
    assert code == 0 and out["unblocked"] == ["W01-review"]
    code, out = run_script(SCRIPT, "--root", r, "status")
    assert out["free_slots"] == 10 and out["free_developer_slots"] == 5
    code, out = run_script(SCRIPT, "--root", r, "enqueue", "--agent", "SecuritySAST",
                           "--task", "x", "--task-type", "review", "--priority", "9")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "--root", r, "start", "--agent", "SecuritySAST",
                           "--task", "zzz", "--model", "sonnet")
    assert code == 1 and out["details"][0]["code"] == "NOT_QUEUED"


def test_enqueue_unknown_task_type_fails_and_writes_nothing(project_root):
    enqueue(project_root, "SecuritySAST", "W01-ok", "review", 2)
    before = _state(project_root).read_bytes()
    with pytest.raises(CvtError) as e:
        enqueue(project_root, "SecuritySAST", "W01-bad", "nonsense_type", 2)
    assert e.value.code == "TASK_TYPE_NOT_ALLOWED" and e.value.status == "fail"
    assert _state(project_root).read_bytes() == before
    assert len(status_view(project_root)["queue"]) == 1


def test_failing_item_is_skipped_not_fatal(project_root, run_script):
    enqueue(project_root, "SecuritySAST", "W01-good", "review", 2)
    enqueue(project_root, "TestingRegression", "W01-bad", "review", 1)
    state = json.loads(_state(project_root).read_text(encoding="utf-8"))
    for q in state["queue"]:
        if q["task"] == "W01-bad":
            q["task_type"] = "gone_type"  # voce scritta a mano / config cambiata
    _state(project_root).write_text(json.dumps(state), encoding="utf-8")
    assert [b["task"] for b in next_batch(project_root)] == ["W01-good"]
    code, out = run_script(SCRIPT, "--root", str(project_root), "next")
    assert code == 0 and [b["task"] for b in out["batch"]] == ["W01-good"]
    w = [d for d in out["details"] if d["code"] == "TASK_TYPE_NOT_ALLOWED"]
    assert w and w[0]["severity"] == "warning" and w[0]["where"] == "W01-bad"


def test_done_not_active_is_fail(project_root, run_script):
    with pytest.raises(CvtError) as e:
        done(project_root, "SecuritySAST", "mai-avviato", "DONE")
    assert e.value.code == "NOT_ACTIVE" and e.value.status == "fail"
    code, out = run_script(SCRIPT, "--root", str(project_root), "done", "--agent",
                           "SecuritySAST", "--task", "mai-avviato", "--status", "DONE")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "NOT_ACTIVE"
