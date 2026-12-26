import json

import pytest

from avt import flows, ledger, metrics
from avt.entries import write_entry
from avt.errors import AvtError
from avt.paths import area_path

METRICS = "skills/team-evaluation/scripts/metrics.py"
ATTRIBUTE = "skills/team-evaluation/scripts/attribute-escapes.py"


def _at(monkeypatch, hhmm):
    monkeypatch.setenv("AVT_NOW", f"2026-10-17T{hhmm}:00+02:00")


def _task(root, task, agent="BackendEngineer", model="sonnet", files="src/a.py", fix_rounds=0,
          escalate=False, complete=True):
    ledger.start(root, task, agent, model, [files])
    for i in range(fix_rounds):
        ledger.append(root, task, "fix-round", [f"{i + 1}/5"])
    if escalate:
        ledger.append(root, task, "escalate", ["BackendEngineer", "opus"])
    if complete:
        ledger.append(root, task, "complete", [])


def _finding(root, n, reviewer="SecuritySAST", status="open", resolution=None, task="W01-T01"):
    meta = {"schema_version": 1, "id": f"FND-{n:04d}", "type": "finding", "level": "project",
            "author": reviewer, "created": "2026-10-17T10:00:00+02:00", "status": status,
            "reviewer": reviewer, "severity": "minor", "file": "src/a.py", "line": 1,
            "evidence": "x", "task": task, "wave": "W01", "resolution": resolution}
    write_entry(area_path(root, "rilievi", create=True) / f"{meta['id']}.md", meta, "")


def test_first_pass_and_rounds(project_root, monkeypatch):
    _at(monkeypatch, "10:00")
    _task(project_root, "W01-T01")
    _task(project_root, "W01-T02", fix_rounds=2)
    data, _ = metrics.compute(project_root, None, None)
    agent = data["by_agent"]["BackendEngineer"]
    assert agent["first_pass"] == 0.5 and agent["avg_fix_rounds"] == 1.0
    assert data["by_model"]["sonnet"]["first_pass"] == 0.5 and data["tasks"] == 2


def test_false_positives(project_root):
    _finding(project_root, 1)
    _finding(project_root, 2, status="rejected")
    _finding(project_root, 3, status="parked", resolution="Era un errore del revisore")
    _finding(project_root, 4, status="parked", resolution="rimandato")
    data, _ = metrics.compute(project_root, None, None)
    assert data["by_agent"]["SecuritySAST"]["false_positive_rate"] == 0.5


def test_escalation_and_duration(project_root, monkeypatch):
    _at(monkeypatch, "10:00")
    ledger.start(project_root, "W01-T01", "BackendEngineer", "sonnet", ["a.py"])
    ledger.append(project_root, "W01-T01", "escalate", ["x"])
    _at(monkeypatch, "10:05")
    ledger.append(project_root, "W01-T01", "complete", [])
    _task(project_root, "W01-T02")
    data, _ = metrics.compute(project_root, None, None)
    agent = data["by_agent"]["BackendEngineer"]
    assert agent["escalation_rate"] == 0.5
    assert agent["duration_s"] == 150
    solo, _ = metrics.compute(project_root, "W01", None)
    assert solo["by_agent"]["BackendEngineer"]["escalation_rate"] == 0.5


def test_duration_equals_difference(project_root, monkeypatch):
    _at(monkeypatch, "10:00")
    ledger.start(project_root, "W01-T01", "BackendEngineer", "sonnet", ["a.py"])
    _at(monkeypatch, "10:05")
    ledger.append(project_root, "W01-T01", "complete", [])
    data, _ = metrics.compute(project_root, None, None)
    assert data["by_agent"]["BackendEngineer"]["duration_s"] == 300


def test_no_escape_data(project_root):
    _task(project_root, "W01-T01")
    data, details = metrics.compute(project_root, None, None)
    assert [d.code for d in details] == ["NO_ESCAPE_DATA"] and details[0].severity == "warning"
    assert data["by_agent"]["BackendEngineer"]["escaped"] == 0


def test_escape_data_counts_reviewers(project_root):
    _task(project_root, "W01-T01")
    path = area_path(project_root, "stato", create=True) / "difetti-attribuiti.json"
    path.write_text(json.dumps([{"defect": "D1", "task": "W01-T01", "developer": "BackendEngineer",
                                 "reviewers": ["SecuritySAST"]}]), encoding="utf-8")
    data, details = metrics.compute(project_root, None, None)
    assert details == [] and data["by_agent"]["SecuritySAST"]["escaped"] == 1
    path.write_text("{", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        metrics.compute(project_root, None, None)
    assert exc.value.code == "INPUT_INVALID"


def test_zero_denominators(project_root):
    _finding(project_root, 1)
    data, _ = metrics.compute(project_root, None, None)
    sast = data["by_agent"]["SecuritySAST"]
    assert sast["first_pass"] is None and sast["escalation_rate"] is None
    assert sast["false_positive_rate"] == 0.0 and sast["tokens_per_task"] is None


def test_flow_filter(project_root, run_script, monkeypatch):
    _at(monkeypatch, "10:00")
    _task(project_root, "W01-T01", fix_rounds=1)
    _at(monkeypatch, "11:00")
    flows.record(project_root, "feature", {}, {})
    _at(monkeypatch, "11:30")
    _task(project_root, "W01-T02")
    code, out = run_script(METRICS, "--flow", "feature")
    assert code == 0 and out["tasks"] == 1
    assert out["by_agent"]["BackendEngineer"]["first_pass"] == 1.0
    code, out = run_script(METRICS, "--flow", "fix")
    assert code == 1 and out["details"][0]["code"] == "FLOW_MISMATCH"


def test_tokens_per_task(project_root):
    from avt import budget
    _task(project_root, "W01-T01")
    _task(project_root, "W01-T02")
    budget.add(project_root, "BackendEngineer", "W01-T01", 1000, "sonnet")
    data, _ = metrics.compute(project_root, None, None)
    assert data["by_agent"]["BackendEngineer"]["tokens_per_task"] == 500
    assert data["by_model"]["sonnet"]["tokens_per_task"] == 500


def test_cli_pass(project_root, run_script):
    code, out = run_script(METRICS)
    assert code == 0 and out["tasks"] == 0 and out["by_agent"] == {}


def test_corrupt_ledger_is_error(project_root, run_script):
    path = area_path(project_root, "wave", create=True) / "W01.ledger.md"
    path.write_text("rotto\n", encoding="utf-8")
    code, out = run_script(METRICS)
    assert code == 2 and out["details"][0]["code"] == "LEDGER_CORRUPT"


def _defects(root, data):
    path = root / "d.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return "d.json"


def test_attribute(project_root, run_script):
    flows.init_config(project_root)
    _task(project_root, "W03-T01", agent="FrontendEngineer", files="src/altro.py")
    _task(project_root, "W03-T02", files="src/ordini/export.py")
    f = _defects(project_root, [
        {"id": "D1", "description": "x", "found_in": "staging", "files": ["src/ordini/export.py"]},
        {"id": "D2", "description": "y", "found_in": "staging", "files": ["src/mai.py"]}])
    code, out = run_script(ATTRIBUTE, "--defects", f)
    assert code == 0 and out["status"] == "pass"
    first = out["attributions"][0]
    assert first["developer"] == "BackendEngineer" and first["task"] == "W03-T02"
    assert {"SecuritySAST", "TestingRegression"} <= set(first["reviewers"])
    assert [d["code"] for d in out["details"]] == ["UNATTRIBUTED"]
    assert out["details"][0]["where"] == "D2" and out["attributions"][1]["developer"] is None


@pytest.mark.parametrize("content", [None, "{", '{"a": 1}', '[{"id": "D1", "files": "x"}]', '[1]'])
def test_attribute_invalid_input(project_root, run_script, content):
    if content is not None:
        (project_root / "d.json").write_text(content, encoding="utf-8")
    code, out = run_script(ATTRIBUTE, "--defects", "d.json")
    assert code == 1 and out["details"][0]["code"] == "INPUT_INVALID"


def test_record_is_what_metrics_reads(project_root, run_script):
    flows.init_config(project_root)
    _task(project_root, "W03-T02", files="src/ordini/export.py")
    path = area_path(project_root, "stato") / metrics.ESCAPES_FILE
    d1 = {"id": "D1", "files": ["src/ordini/export.py"]}
    code, out = run_script(ATTRIBUTE, "--defects", _defects(project_root, [d1]))
    assert code == 0 and "recorded" not in out and not path.exists()  # senza --record non scrive
    code, out = run_script(ATTRIBUTE, "--defects", _defects(project_root, [d1]), "--record")
    assert code == 0 and out["recorded"] == ".team-memory/stato/difetti-attribuiti.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {"attributions": out["attributions"]}
    data, details = metrics.compute(project_root, None, None)
    assert details == [] and data["by_agent"]["SecuritySAST"]["escaped"] == 1
    assert data["by_model"]["sonnet"]["escaped"] == 1
    # un secondo giro aggiunge i difetti nuovi e aggiorna quelli gia registrati, senza contarli due volte
    more = _defects(project_root, [d1, {"id": "D2", "files": ["src/ordini/export.py"]}])
    code, out = run_script(ATTRIBUTE, "--defects", more, "--record")
    code, out = run_script(ATTRIBUTE, "--defects", _defects(project_root, [d1]), "--record")
    data, _ = metrics.compute(project_root, None, None)
    assert data["by_agent"]["SecuritySAST"]["escaped"] == 2


def test_record_keeps_a_corrupt_file(project_root, run_script):
    flows.init_config(project_root)
    path = area_path(project_root, "stato", create=True) / metrics.ESCAPES_FILE
    path.write_text("{", encoding="utf-8")
    defects = _defects(project_root, [{"id": "D1", "files": ["a.py"]}])
    code, out = run_script(ATTRIBUTE, "--defects", defects, "--record")
    assert code == 1 and out["details"][0]["code"] == "INPUT_INVALID"
    assert path.read_text(encoding="utf-8") == "{"


def test_recorded_escape_reaches_the_developer(project_root, run_script):
    flows.init_config(project_root)
    _task(project_root, "W03-T02", files="src/ordini/export.py")
    defects = _defects(project_root, [{"id": "D1", "files": ["src/ordini/export.py"]}])
    code, out = run_script(ATTRIBUTE, "--defects", defects, "--record")
    assert code == 0 and out["attributions"][0]["developer"] == "BackendEngineer"
    code, out = run_script(METRICS)
    assert code == 0 and out["by_agent"]["BackendEngineer"]["escaped"] == 1
    assert out["by_agent"]["SecuritySAST"]["escaped"] == 1
