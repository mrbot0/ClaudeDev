import multiprocessing
import os

import pytest

from cvt import entries
from cvt.claims import claim, lock_path, normalize, release, sync_check, who_owns
from cvt.errors import CvtError
from cvt.paths import area_path

SCRIPT = "skills/coordination-board/scripts/claims.py"


def _worker(root, general, task, queue):
    os.environ["CVT_PROJECT_ROOT"] = root
    os.environ["CVT_GENERAL_MEMORY"] = general
    os.environ["CVT_NOW"] = "2026-10-17T10:00:00+02:00"
    from pathlib import Path

    from cvt.claims import claim as _claim
    from cvt.errors import CvtError as _Err
    try:
        _claim(Path(root), ["src/x.py"], task, "BackendEngineer")
        queue.put("ok")
    except _Err as exc:
        queue.put(exc.code)


def _board_entries(root):
    d = area_path(root, "bacheca")
    return [entries.read_entry(f)[0] for f in sorted(d.glob("*.md"))] if d.is_dir() else []


def test_claim_all_or_nothing(project_root):
    claim(project_root, ["src/b.py"], "W01-T02", "FrontendEngineer")
    with pytest.raises(CvtError) as e:
        claim(project_root, ["src/a.py", "src/b.py"], "W01-T01", "BackendEngineer")
    assert e.value.code == "ALREADY_CLAIMED"
    assert e.value.status == "fail"
    assert who_owns(project_root, "src/a.py") is None
    assert who_owns(project_root, "src/b.py")["agent"] == "FrontendEngineer"


@pytest.mark.skipif(os.name != "nt", reason="case-insensitive paths")
def test_windows_paths_same_claim(project_root):
    claim(project_root, ["src\\Ordini\\a.py"], "W01-T01", "BackendEngineer")
    assert who_owns(project_root, "src/ordini/a.py")["task"] == "W01-T01"


def test_normalize_relative_absolute_and_outside(project_root):
    assert normalize("./src/../src/a.py", project_root) == normalize("src/a.py", project_root)
    assert normalize(str(project_root / "src" / "a.py"), project_root) == normalize(
        "src/a.py", project_root)
    assert "\\" not in normalize("src/a.py", project_root)
    with pytest.raises(CvtError) as e:
        normalize("../fuori.py", project_root)
    assert e.value.code == "PATH_OUTSIDE_ROOT"


def test_lock_content_and_board_entry(project_root):
    claim(project_root, ["src/a.py"], "W01-T01", "BackendEngineer")
    norm = normalize("src/a.py", project_root)
    lock = lock_path(project_root, norm)
    assert lock.parent == area_path(project_root, "locks")
    owner = who_owns(project_root, "src/a.py")
    assert owner == {"file": norm, "agent": "BackendEngineer", "task": "W01-T01",
                     "since": "2026-10-17T10:00:00+02:00"}
    [brd] = _board_entries(project_root)
    assert brd["id"] == "BRD-0001" and brd["kind"] == "claim"
    assert brd["files"] == [norm] and brd["author"] == "BackendEngineer"
    assert entries.validate_entry(brd) == []


def test_parallel_claims_single_owner(project_root, tmp_path):
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    general = str(tmp_path / "general-memory")
    procs = [ctx.Process(target=_worker, args=(str(project_root), general, f"W01-T{i:02d}", queue))
             for i in range(8)]
    for p in procs:
        p.start()
    results = [queue.get(timeout=60) for _ in procs]
    for p in procs:
        p.join(timeout=60)
    assert results.count("ok") == 1
    assert results.count("ALREADY_CLAIMED") == 7
    assert who_owns(project_root, "src/x.py")["task"].startswith("W01-T")


def test_release_not_owner(project_root):
    claim(project_root, ["src/a.py", "src/b.py"], "W01-T01", "BackendEngineer")
    with pytest.raises(CvtError) as e:
        release(project_root, "W01-T02", "FrontendEngineer", ["src/a.py"])
    assert e.value.code == "NOT_OWNER" and e.value.status == "fail"
    assert who_owns(project_root, "src/a.py")["agent"] == "BackendEngineer"
    # rilascio parziale e poi totale
    assert release(project_root, "W01-T01", "BackendEngineer", ["src/a.py"]) == ["src/a.py"]
    assert who_owns(project_root, "src/a.py") is None
    assert who_owns(project_root, "src/b.py") is not None
    assert release(project_root, "W01-T01", "BackendEngineer") == ["src/b.py"]
    assert who_owns(project_root, "src/b.py") is None
    kinds = [b["kind"] for b in _board_entries(project_root)]
    assert kinds == ["claim", "release", "release"]


def test_claim_idempotent_same_task(project_root):
    claim(project_root, ["src/a.py"], "W01-T01", "BackendEngineer")
    again = claim(project_root, ["src/a.py", "src/c.py"], "W01-T01", "BackendEngineer")
    assert again == ["src/a.py", "src/c.py"]
    boards = _board_entries(project_root)
    assert len(boards) == 2 and boards[1]["files"] == ["src/c.py"]
    claim(project_root, ["src/a.py"], "W01-T01", "BackendEngineer")
    assert len(_board_entries(project_root)) == 2
    with pytest.raises(CvtError):  # stesso agente, task diverso: conflitto
        claim(project_root, ["src/a.py"], "W01-T09", "BackendEngineer")


def test_unreadable_lock_is_not_overwritten(project_root):
    norm = normalize("src/a.py", project_root)
    lock = lock_path(project_root, norm)
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("", encoding="utf-8")
    with pytest.raises(CvtError) as e:
        claim(project_root, ["src/a.py"], "W01-T01", "BackendEngineer")
    assert e.value.code == "ALREADY_CLAIMED"
    assert lock.read_text(encoding="utf-8") == ""


def test_sync_check_context_changed(project_root):
    entries.write_entry(
        area_path(project_root, "pacchetti", create=True) / "CTX-0007.md",
        {"schema_version": 1, "id": "CTX-0007", "type": "context", "level": "project",
         "author": "ContextKnowledge", "created": "2026-10-17T09:00:00+02:00",
         "status": "active", "version": 7})
    details = sync_check(project_root, "BackendEngineer", 6)
    assert [d.code for d in details] == ["CONTEXT_CHANGED"]
    assert details[0].severity == "warning"
    assert sync_check(project_root, "BackendEngineer", 7) == []


def test_sync_check_new_board_items(project_root, monkeypatch):
    def brd(n, created, to=None):
        entries.write_entry(
            area_path(project_root, "bacheca", create=True) / f"BRD-{n:04d}.md",
            {"schema_version": 1, "id": f"BRD-{n:04d}", "type": "board", "level": "project",
             "author": "ProductLead", "created": created, "status": "active",
             "kind": "announce", "to": to, "text": "nota"})
    brd(1, "2026-10-17T09:00:00+02:00")
    brd(2, "2026-10-17T09:30:00+02:00", to="BackendEngineer")
    brd(3, "2026-10-17T09:40:00+02:00", to="FrontendEngineer")
    first = sync_check(project_root, "BackendEngineer", 0)
    assert [(d.code, d.where) for d in first] == [("NEW_BOARD_ITEMS", "2")]
    state = area_path(project_root, "stato") / "sync" / "BackendEngineer.json"
    assert state.is_file()
    assert sync_check(project_root, "BackendEngineer", 0) == []
    monkeypatch.setenv("CVT_NOW", "2026-10-17T11:00:00+02:00")
    brd(4, "2026-10-17T10:30:00+02:00")
    assert [d.where for d in sync_check(project_root, "BackendEngineer", 0)] == ["1"]


def test_cli_claim_conflict_exit_1(project_root, run_script):
    code, out = run_script(SCRIPT, "claim", "--files", "src/a.py", "--task", "W01-T01",
                           "--agent", "BackendEngineer")
    assert code == 0 and out["tool"] == "claims" and out["version"] == "1.0.0"
    assert out["status"] == "pass"
    code, out = run_script(SCRIPT, "claim", "--files", "src/a.py", "--task", "W01-T02",
                           "--agent", "FrontendEngineer")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "ALREADY_CLAIMED"
    code, out = run_script(SCRIPT, "who-owns", "--file", "src/a.py")
    assert code == 0 and out["owner"]["agent"] == "BackendEngineer"
    code, out = run_script(SCRIPT, "release", "--task", "W01-T02", "--agent",
                           "FrontendEngineer", "--files", "src/a.py")
    assert code == 1 and out["details"][0]["code"] == "NOT_OWNER"
    code, out = run_script(SCRIPT, "release", "--task", "W01-T01", "--agent", "BackendEngineer")
    assert code == 0 and out["files"] == ["src/a.py"]
    code, out = run_script(SCRIPT, "sync-check", "--agent", "BackendEngineer",
                           "--context-version", "0")
    assert code == 0 and out["status"] == "pass"
    assert out["details"] == []  # le voci erano tutte proprie


def test_sync_check_excludes_own_entries(project_root, monkeypatch):
    claim(project_root, ["src/a.py"], "W01-T01", "BackendEngineer")  # voce propria (BRD-0001)
    assert sync_check(project_root, "BackendEngineer", 0) == []
    monkeypatch.setenv("CVT_NOW", "2026-10-17T11:00:00+02:00")
    claim(project_root, ["src/b.py"], "W01-T02", "FrontendEngineer")  # voce di un altro, a tutti
    details = sync_check(project_root, "BackendEngineer", 0)
    assert [(d.code, d.where) for d in details] == [("NEW_BOARD_ITEMS", "1")]


def _announce(root, n, created="2026-10-17T10:00:00+02:00"):
    entries.write_entry(
        area_path(root, "bacheca", create=True) / f"BRD-{n:04d}.md",
        {"schema_version": 1, "id": f"BRD-{n:04d}", "type": "board", "level": "project",
         "author": "ProductLead", "created": created, "status": "active",
         "kind": "announce", "to": None, "text": "nota"})


def test_sync_check_same_second_entry_not_missed(project_root):
    _announce(project_root, 1)
    assert [d.where for d in sync_check(project_root, "BackendEngineer", 0)] == ["1"]
    _announce(project_root, 2)  # stesso secondo di `created` e di last_check
    assert [d.where for d in sync_check(project_root, "BackendEngineer", 0)] == ["1"]


def test_sync_check_reports_each_entry_once(project_root):
    _announce(project_root, 1)
    _announce(project_root, 2)
    assert [d.where for d in sync_check(project_root, "BackendEngineer", 3)] == ["2"]
    assert sync_check(project_root, "BackendEngineer", 3) == []
    assert sync_check(project_root, "BackendEngineer", 3) == []
    import json
    state = json.loads((area_path(project_root, "stato") / "sync"
                        / "BackendEngineer.json").read_text(encoding="utf-8"))
    assert state["context_version"] == 3 and state["last_check"]
