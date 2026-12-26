import json

import pytest

from avt.errors import AvtError
from avt.ledger import (EVENTS, append, finish, now_view, read, resume, start,
                        step_done, wave_of)

PROGRESS = "skills/dev-tracking/scripts/progress.py"
LEDGER = "skills/wave-execution/scripts/ledger.py"


def _active(root):
    p = root / ".team-memory/stato/in-lavorazione.json"
    return json.loads(p.read_text(encoding="utf-8"))["active"]


def test_start_updates_ledger_and_active(project_root):
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["src/ordini/export.py"], "MSEL-0001")
    rows = read(project_root, "W03")
    assert rows[0]["event"] == "start" and rows[0]["task"] == "W03-T02"
    assert rows[0]["fields"] == ["BackendEngineer", "sonnet", "MSEL-0001", "base=-", "files=src/ordini/export.py"]
    active = _active(project_root)
    assert active[0]["agent"] == "BackendEngineer" and active[0]["files"] == ["src/ordini/export.py"]
    assert active[0]["step"] == "1" and active[0]["wave"] == "W03"


def test_wave_of_and_unknown_event(project_root):
    assert wave_of("W03-T02") == "W03"
    with pytest.raises(AvtError) as e:
        wave_of("T02")
    assert e.value.code == "TASK_ID_INVALID"
    with pytest.raises(AvtError) as e:
        append(project_root, "W03-T02", "boh", [])
    assert e.value.code == "EVENT_UNKNOWN"
    assert "start" in EVENTS


def test_field_with_separator_rejected(project_root):
    with pytest.raises(AvtError) as e:
        append(project_root, "W03-T02", "review", ["a | b"])
    assert e.value.code == "ARGS_INVALID"


def test_line_format_and_comments(project_root):
    line = append(project_root, "W03-T02", "complete", [])
    assert line == "2026-10-17T10:00:00+02:00 | W03-T02 | complete"
    path = project_root / ".team-memory/stato/wave/W03.ledger.md"
    path.write_text("# intestazione\n\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    assert len(read(project_root, "W03")) == 1


def _seed(root):
    for t, ev in (("W03-T01", ["start", "finish", "review", "complete"]),
                  ("W03-T02", ["start", "finish", "review", "fix-round"])):
        for e in ev:
            append(root, t, e, [])


def test_resume_skips_completed(project_root):
    _seed(project_root)
    r = resume(project_root, "W03")
    assert r["completed"] == ["W03-T01"]
    assert r["in_fix_round"] == {"task": "W03-T02", "round": 1}
    assert r["next_task"] == "W03-T02"


def test_resume_all_complete_and_round_count(project_root):
    for e in ["start", "review", "fix-round", "fix-round", "review", "fix-round"]:
        append(project_root, "W03-T05", e, [])
    assert resume(project_root, "W03")["in_fix_round"] == {"task": "W03-T05", "round": 1}
    append(project_root, "W03-T05", "complete", [])
    r = resume(project_root, "W03")
    assert r["next_task"] is None and r["in_fix_round"] is None


def test_stale_work(project_root, monkeypatch):
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["a.py"])
    monkeypatch.setenv("AVT_NOW", "2026-10-17T10:20:00+02:00")
    assert now_view(project_root)[1] == []
    monkeypatch.setenv("AVT_NOW", "2026-10-17T10:45:00+02:00")
    active, details = now_view(project_root)
    assert len(active) == 1
    assert [d.code for d in details] == ["STALE_WORK"]


def test_corrupt_line(project_root):
    append(project_root, "W03-T02", "start", [])
    path = project_root / ".team-memory/stato/wave/W03.ledger.md"
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write("spazzatura\n")
    with pytest.raises(AvtError) as e:
        read(project_root, "W03")
    assert e.value.code == "LEDGER_CORRUPT" and "W03.ledger.md:2" in e.value.message


def test_step_done_updates_and_finish_removes_active(project_root):
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["a.py"])
    step_done(project_root, "W03-T02", "3/5", "implementazione")
    assert _active(project_root)[0]["step"] == "3/5 implementazione"
    finish(project_root, "W03-T02", "DONE")
    assert _active(project_root) == []
    assert [r["event"] for r in read(project_root, "W03")] == ["start", "step-done", "finish"]


def test_finish_removes_active(project_root):
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["a.py"])
    start(project_root, "W03-T03", "APIEngineer", "sonnet", ["b.py"])
    finish(project_root, "W03-T02", "DONE")
    assert [e["task"] for e in _active(project_root)] == ["W03-T03"]


def test_step_done_not_started_cli(project_root, run_script):
    code, out = run_script(PROGRESS, "step-done", "--task", "W03-T02", "--step", "1", "--note", "x")
    assert code == 1
    assert out["details"][0]["code"] == "TASK_NOT_STARTED"
    code, out = run_script(PROGRESS, "finish", "--task", "W03-T02", "--status", "DONE")
    assert code == 1 and out["details"][0]["code"] == "TASK_NOT_STARTED"


def test_cli_roundtrip(project_root, run_script):
    code, out = run_script(PROGRESS, "start", "--task", "W03-T02", "--agent", "BackendEngineer",
                           "--model", "sonnet", "--files", "a.py", "b.py", "--selection", "MSEL-0002")
    assert code == 0, out
    code, out = run_script(PROGRESS, "now")
    assert code == 0 and out["active"][0]["files"] == ["a.py", "b.py"]
    code, out = run_script(PROGRESS, "start", "--task", "W03-T03", "--agent", "NoSuchAgent",
                           "--model", "sonnet", "--files", "c.py")
    assert code == 2
    code, out = run_script(LEDGER, "append", "--task", "W03-T02", "--event", "review",
                           "--field", "spec=ok", "--field", "quality=changes")
    assert code == 0
    assert out["line"].endswith("| W03-T02 | review | spec=ok | quality=changes")
    code, out = run_script(LEDGER, "resume", "--wave", "W03")
    assert code == 0 and out["next_task"] == "W03-T02"
    code, out = run_script(LEDGER, "append", "--task", "W03-T02", "--event", "nope")
    assert code == 2 and out["details"][0]["code"] == "EVENT_UNKNOWN"


def test_start_rejects_bad_model(project_root, run_script):
    with pytest.raises(AvtError) as e:
        start(project_root, "W03-T02", "BackendEngineer", "gpt-4", ["a.py"])
    assert e.value.code == "ARGS_INVALID"
    assert not (project_root / ".team-memory/stato/in-lavorazione.json").exists()
    code, out = run_script(PROGRESS, "start", "--task", "W03-T02", "--agent", "BackendEngineer",
                           "--model", "gpt-4", "--files", "a.py")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_progress_now_malformed_parameter(project_root, run_script):
    d = project_root / ".team-memory/calibrazione"
    d.mkdir(parents=True)
    (d / "parametri.yaml").write_text(
        "profiles:\n  cloud:\n    progress.stale_after_minutes: {value: tanto}\n",
        encoding="utf-8")
    code, out = run_script(PROGRESS, "now")
    assert code == 2 and out["details"][0]["code"] == "CONFIG_INVALID"
    assert "parametri.yaml" in out["details"][0]["message"]


def test_non_wave_task_ids(project_root):
    assert wave_of("W03-review") == "W03" and wave_of("W03-post-code") == "W03"
    for bad in ("W03-", "W03-Review", "W3-T1", "T02", "W03-T02\n"):
        with pytest.raises(AvtError):
            wave_of(bad)
    append(project_root, "W03-review", "review", ["spec=ok", "quality=ok"])
    assert read(project_root, "W03")[0]["task"] == "W03-review"


def test_start_line_matches_spec_5_3(project_root):
    line = start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["src/a.py"],
                 "MSEL-0120", base="4f2a9c1")
    assert line == ("2026-10-17T10:00:00+02:00 | W03-T02 | start | BackendEngineer | sonnet"
                    " | MSEL-0120 | base=4f2a9c1 | files=src/a.py")


def test_finish_line_matches_spec_5_3(project_root):
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["src/a.py"])
    line = finish(project_root, "W03-T02", "DONE", commits="4f2a9c1..8d01b2e", tests="5/5")
    assert line.endswith("| finish | DONE | commits=4f2a9c1..8d01b2e | tests=5/5")
    start(project_root, "W03-T03", "BackendEngineer", "sonnet", ["src/b.py"])
    assert finish(project_root, "W03-T03", "BLOCKED").endswith("| finish | BLOCKED")


def test_finish_rejects_bad_values(project_root):
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["src/a.py"])
    for kw in ({"status": "OK"}, {"commits": "abc"}, {"tests": "5"}):
        args = {"status": "DONE", **kw}
        with pytest.raises(AvtError) as e:
            finish(project_root, "W03-T02", **args)
        assert e.value.code == "ARGS_INVALID"
    assert [r["event"] for r in read(project_root, "W03")] == ["start"]
    assert [a["task"] for a in _active(project_root)] == ["W03-T02"]


def test_start_rejects_bad_base(project_root):
    with pytest.raises(AvtError) as e:
        start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["a.py"], base="HEAD")
    assert e.value.code == "ARGS_INVALID"
    assert read(project_root, "W03") == []


def test_cli_start_finish_fields(project_root, run_script):
    code, out = run_script(PROGRESS, "start", "--task", "W03-T02", "--agent", "BackendEngineer",
                           "--model", "sonnet", "--files", "a.py", "--base", "4f2a9c1")
    assert code == 0, out
    code, out = run_script(PROGRESS, "finish", "--task", "W03-T02", "--status", "DONE",
                           "--commits", "4f2a9c1..8d01b2e", "--tests", "5/5")
    assert code == 0, out
    rows = read(project_root, "W03")
    assert rows[0]["fields"] == ["BackendEngineer", "sonnet", "-", "base=4f2a9c1", "files=a.py"]
    assert rows[1]["fields"] == ["DONE", "commits=4f2a9c1..8d01b2e", "tests=5/5"]
    assert _active(project_root) == []


def test_stale_work_uses_the_active_profile(project_root, monkeypatch, local_parameter):
    local_parameter("progress.stale_after_minutes", 5)
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["a.py"])
    monkeypatch.setenv("AVT_NOW", "2026-10-17T10:10:00+02:00")
    assert [d.code for d in now_view(project_root)[1]] == ["STALE_WORK"]
