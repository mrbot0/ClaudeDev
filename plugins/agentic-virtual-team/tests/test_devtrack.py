import os
import shutil
import subprocess

import pytest

from avt import devtrack, ledger, tools
from avt.errors import AvtError

DRIFT = "skills/dev-tracking/scripts/plan-drift.py"
REPORT = "skills/dev-tracking/scripts/report-check.py"

WAVE = """---
type: wave
id: W01
---

## Task

### W01-T01: Esempio
- **Agente:** BackendEngineer
- **File:** crea `src/a.py`, test `tests/test_a.py`
- **Interfacce:**
  - Produce: `f()`
- **Requisiti:** REQ-0001
"""

GOOD_REPORT = """# Report

## Stato
DONE

## File toccati
- src/a.py

## Test
python -m pytest: 3 passati

## Scostamenti dal piano
{drift}

## Decisioni
Nessuna

## Dubbi
Nessuno
"""


def _codes(details):
    return [d.code for d in details]


def _errors(details):
    return [d.code for d in details if d.severity == "error"]


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def repo(project_root):
    if shutil.which("git") is None:
        pytest.skip("git non installato")
    _git(project_root, "init", "-q")
    _git(project_root, "config", "user.name", "Test")
    _git(project_root, "config", "user.email", "t@example.com")
    _git(project_root, "config", "commit.gpgsign", "false")
    (project_root / "README.md").write_text("x\n", encoding="utf-8")
    _git(project_root, "add", "-A")
    _git(project_root, "commit", "-q", "-m", "base")
    waves = project_root / "docs" / "waves"
    waves.mkdir(parents=True)
    (waves / "wave-01-x.md").write_text(WAVE, encoding="utf-8")
    return project_root


def _commit_changes(repo):
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("a\n", encoding="utf-8")
    (repo / "src" / "b.py").write_text("b\n", encoding="utf-8")
    (repo / ".team-memory" / "stato").mkdir(parents=True)
    (repo / ".team-memory" / "stato" / "x.md").write_text("m\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "work")
    return base, _git(repo, "rev-parse", "HEAD")


def test_drift(repo):
    base, head = _commit_changes(repo)
    extra, details = devtrack.drift(repo, "W01-T01", base, head)
    found = {(d.code, d.where) for d in details}
    assert found == {("UNDECLARED_FILE", "src/b.py"),
                     ("DECLARED_NOT_TOUCHED", "tests/test_a.py")}
    assert {d.code: d.severity for d in details} == {
        "UNDECLARED_FILE": "error", "DECLARED_NOT_TOUCHED": "warning"}
    assert extra["undeclared"] == ["src/b.py"]
    assert extra["untouched"] == ["tests/test_a.py"]
    assert extra["declared"] == ["src/a.py", "tests/test_a.py"]
    assert extra["changed"] == [".team-memory/stato/x.md", "docs/waves/wave-01-x.md",
                                "src/a.py", "src/b.py"]


def test_drift_cli(repo, run_script):
    base, head = _commit_changes(repo)
    code, out = run_script(DRIFT, "--task", "W01-T01", "--base", base, "--head", head)
    assert code == 1 and out["status"] == "fail"
    assert out["undeclared"] == ["src/b.py"]
    code, out = run_script(DRIFT, "--task", "W01-T01", "--base", "HEAD", "--head", "HEAD")
    assert code == 0 and out["untouched"] == ["src/a.py", "tests/test_a.py"]


def test_drift_odd_file_names(repo):
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "src").mkdir()
    (repo / "src" / "perché è.py").write_text("a\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "odd")
    _, details = devtrack.drift(repo, "W01-T01", base, "HEAD")
    assert ("UNDECLARED_FILE", "src/perché è.py") in {(d.code, d.where) for d in details}


@pytest.mark.parametrize("bad", ["HEAD;rm", "a..b", "-x", "--output=x", "", "a b", "x" * 101,
                                 "../x", "a/../b"])
def test_drift_refs(bad, project_root, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("git non va chiamato")
    monkeypatch.setattr(tools, "run", boom)
    with pytest.raises(AvtError) as exc:
        devtrack.drift(project_root, "W01-T01", bad, "HEAD")
    assert exc.value.code == "ARGS_INVALID"
    with pytest.raises(AvtError) as exc:
        devtrack.drift(project_root, "W01-T01", "HEAD", bad)
    assert exc.value.code == "ARGS_INVALID"


def test_drift_refs_cli(project_root, run_script):
    for bad in ("HEAD;rm", "a..b"):
        code, out = run_script(DRIFT, "--task", "W01-T01", "--base", bad, "--head", "HEAD")
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(DRIFT, "--task", "W01-T01", "--base=-x", "--head", "HEAD")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(DRIFT, "--task", "../W01", "--base", "HEAD", "--head", "HEAD")
    assert code == 2 and out["details"][0]["code"] == "TASK_ID_INVALID"


def test_drift_unknown_task_and_missing_git(repo, monkeypatch):
    with pytest.raises(AvtError) as exc:
        devtrack.drift(repo, "W01-T09", "HEAD", "HEAD")
    assert exc.value.code == "TASK_NOT_FOUND" and exc.value.status == "fail"
    missing = tools.ToolRun("git", ["git"], None, "", "", False, False, True, 0)
    monkeypatch.setattr(tools, "run", lambda *a, **k: missing)
    with pytest.raises(AvtError) as exc:
        devtrack.drift(repo, "W01-T01", "HEAD", "HEAD")
    assert exc.value.code == "TOOL_NOT_INSTALLED" and exc.value.status == "not_run"


def test_drift_bad_revision_is_error(repo):
    with pytest.raises(AvtError) as exc:
        devtrack.drift(repo, "W01-T01", "deadbeefdeadbeef", "HEAD")
    assert exc.value.code == "GIT_FAILED"


def _write_report(root, text, name="W01-T01.report.md"):
    folder = root / ".team-memory" / "stato" / "wave"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def _ledger(root, base, head):
    ledger.start(root, "W01-T01", "BackendEngineer", "sonnet", ["src/a.py"], base=base)
    ledger.finish(root, "W01-T01", "DONE", commits=f"{base}..{head}")


def test_report_sections(project_root):
    path = _write_report(project_root, GOOD_REPORT.format(drift="Nessuno"), "r.md")
    assert [d for d in devtrack.check_report(project_root, path) if d.severity == "error"] == []
    no_test = GOOD_REPORT.format(drift="Nessuno").replace(
        "## Test\npython -m pytest: 3 passati\n\n", "")
    path = _write_report(project_root, no_test, "r.md")
    details = devtrack.check_report(project_root, path)
    assert _errors(details) == ["SECTION_MISSING"] and "Test" in details[0].message
    text = GOOD_REPORT.format(drift="Nessuno").replace("## Decisioni", "## XX").replace(
        "## Dubbi", "## Decisioni").replace("## XX", "## Dubbi")
    path = _write_report(project_root, text, "r.md")
    assert _errors(devtrack.check_report(project_root, path)) == ["SECTION_ORDER"]


def test_report_status(project_root):
    base = GOOD_REPORT.format(drift="Nessuno")
    path = _write_report(project_root, base.replace("DONE\n", "Stato: fatto\n", 1), "r.md")
    assert _errors(devtrack.check_report(project_root, path)) == ["STATUS_INVALID"]
    for ok in ("Stato: DONE_WITH_CONCERNS", "BLOCKED", "**NEEDS_CONTEXT**"):
        path = _write_report(project_root, base.replace("DONE\n", ok + "\n", 1), "r.md")
        assert "STATUS_INVALID" not in _errors(devtrack.check_report(project_root, path)), ok
    path = _write_report(project_root, base.replace("DONE\n", "DONE_X\n", 1), "r.md")
    assert _errors(devtrack.check_report(project_root, path)) == ["STATUS_INVALID"]


def test_report_headings_in_code_fence_ignored(project_root):
    text = GOOD_REPORT.format(drift="Nessuno").replace("## Dubbi\nNessuno\n", "```\n## Dubbi\n```\n")
    path = _write_report(project_root, text, "r.md")
    assert _errors(devtrack.check_report(project_root, path)) == ["SECTION_MISSING"]


def test_report_drift(repo):
    base, head = _commit_changes(repo)
    _ledger(repo, base, head)
    path = _write_report(repo, GOOD_REPORT.format(drift="Nessuno"))
    details = devtrack.check_report(repo, path)
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("DRIFT_NOT_EXPLAINED", "error", "src/b.py")]
    for form in ("- `src/b.py`: serviva un helper", "src\\b.py per un helper",
                 "* src/b.py", "./src/b.py perche si", "Toccato src/b.py."):
        path = _write_report(repo, GOOD_REPORT.format(drift=form))
        assert devtrack.check_report(repo, path) == [], form
    for form in ("- `src/b.pyc`", "- `other/src/b.py`", "- `xsrc/b.py`", "- src/b.py.bak"):
        path = _write_report(repo, GOOD_REPORT.format(drift=form))
        assert _codes(devtrack.check_report(repo, path)) == ["DRIFT_NOT_EXPLAINED"], form


def test_report_drift_not_checked(repo):
    path = _write_report(repo, GOOD_REPORT.format(drift="Nessuno"))
    details = devtrack.check_report(repo, path)
    assert [(d.code, d.severity) for d in details] == [("DRIFT_NOT_CHECKED", "warning")]
    ledger.start(repo, "W01-T01", "BackendEngineer", "sonnet", ["src/a.py"],
                 base=_git(repo, "rev-parse", "HEAD"))
    assert _codes(devtrack.check_report(repo, path)) == ["DRIFT_NOT_CHECKED"]
    other = _write_report(repo, GOOD_REPORT.format(drift="Nessuno"), "notes.md")
    assert _codes(devtrack.check_report(repo, other)) == ["DRIFT_NOT_CHECKED"]


def test_report_file_problems(project_root, tmp_path):
    assert _codes(devtrack.check_report(project_root, project_root / "no.md")) == [
        "REPORT_NOT_FOUND"]
    outside = tmp_path / "out.md"
    outside.write_text("x", encoding="utf-8")
    assert _codes(devtrack.check_report(project_root, outside)) == ["INPUT_OUTSIDE_ROOT"]
    big = project_root / "big.md"
    big.write_bytes(b"a" * (5 * 1024 * 1024 + 1))
    assert _codes(devtrack.check_report(project_root, big)) == ["INPUT_TOO_LARGE"]


def test_report_check_cli(repo, run_script):
    base, head = _commit_changes(repo)
    _ledger(repo, base, head)
    path = _write_report(repo, GOOD_REPORT.format(drift="Nessuno"))
    code, out = run_script(REPORT, str(path))
    assert code == 1 and out["details"][0]["code"] == "DRIFT_NOT_EXPLAINED"
    path = _write_report(repo, GOOD_REPORT.format(drift="- `src/b.py` helper"))
    code, out = run_script(REPORT, str(path))
    assert code == 0 and out["status"] == "pass"
    code, out = run_script(REPORT, "stato/wave/W01-T01.report.md")
    assert code == 1 and out["details"][0]["code"] == "REPORT_NOT_FOUND"


def test_report_drift_check_failed_is_error(repo, run_script):
    ledger.start(repo, "W01-T01", "BackendEngineer", "sonnet", ["src/a.py"],
                 base="deadbeefdeadbeef")
    ledger.finish(repo, "W01-T01", "DONE", commits="deadbeefdeadbeef..cafebabecafebabe")
    text = GOOD_REPORT.format(drift="Nessuno").replace("## Test\npython -m pytest: 3 passati\n\n", "")
    path = _write_report(repo, text)
    details = devtrack.check_report(repo, path)
    assert sorted(_errors(details)) == ["DRIFT_CHECK_FAILED", "SECTION_MISSING"]
    code, out = run_script(REPORT, str(path))
    assert code == 2 and out["status"] == "error"
    assert {"DRIFT_CHECK_FAILED", "SECTION_MISSING"} <= {d["code"] for d in out["details"]}


def test_report_drift_git_missing_is_warning(repo, monkeypatch):
    base, head = _commit_changes(repo)
    _ledger(repo, base, head)
    missing = tools.ToolRun("git", ["git"], None, "", "", False, False, True, 0)
    monkeypatch.setattr(tools, "run", lambda *a, **k: missing)
    path = _write_report(repo, GOOD_REPORT.format(drift="Nessuno"))
    assert [(d.code, d.severity) for d in devtrack.check_report(repo, path)] == [
        ("DRIFT_NOT_CHECKED", "warning")]


def test_drift_project_in_repo_subfolder(tmp_path, monkeypatch):
    if shutil.which("git") is None:
        pytest.skip("git non installato")
    proj = tmp_path / "repo" / "app"
    (proj / "docs" / "waves").mkdir(parents=True)
    (proj / "docs" / "waves" / "wave-01-x.md").write_text(WAVE, encoding="utf-8")
    top = tmp_path / "repo"
    _git(top, "init", "-q")
    _git(top, "config", "user.name", "Test")
    _git(top, "config", "user.email", "t@example.com")
    _git(top, "config", "commit.gpgsign", "false")
    (top / "README.md").write_text("x\n", encoding="utf-8")
    _git(top, "add", "-A")
    _git(top, "commit", "-q", "-m", "base")
    base = _git(top, "rev-parse", "HEAD")
    (proj / "src").mkdir()
    (proj / "src" / "a.py").write_text("a\n", encoding="utf-8")
    (top / "outside.py").write_text("o\n", encoding="utf-8")
    _git(top, "add", "-A")
    _git(top, "commit", "-q", "-m", "work")
    extra, details = devtrack.drift(proj, "W01-T01", base, "HEAD")
    assert extra["changed"] == ["src/a.py"]
    assert extra["undeclared"] == []
    assert [d.where for d in details] == ["tests/test_a.py"]


def test_report_explanations_checked_beyond_the_cap(repo):
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "gen").mkdir()
    names = [f"gen/f{i}.py" for i in range(1005)]
    for n in names:
        (repo / n).write_text("x\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "many")
    _ledger(repo, base, _git(repo, "rev-parse", "HEAD"))
    listing = "\n".join(f"- {n}" for n in names[:-1])
    path = _write_report(repo, GOOD_REPORT.format(drift=listing))
    details = devtrack.check_report(repo, path)
    assert [(d.code, d.where) for d in details if d.severity == "error"] == [
        ("DRIFT_NOT_EXPLAINED", names[-1])]
    path = _write_report(repo, GOOD_REPORT.format(drift=listing + "\n- " + names[-1]))
    assert _errors(devtrack.check_report(repo, path)) == []


def test_ledger_range_pairs_start_with_its_finish(repo):
    first = _git(repo, "rev-parse", "HEAD")
    ledger.start(repo, "W01-T01", "BackendEngineer", "sonnet", ["a"], base=first)
    ledger.finish(repo, "W01-T01", "DONE", commits=f"{first}..{first}")
    ledger.start(repo, "W01-T01", "BackendEngineer", "sonnet", ["a"])  # senza base
    ledger.finish(repo, "W01-T01", "DONE", commits=f"{first}..{first}")
    with pytest.raises(AvtError) as exc:
        devtrack._ledger_range(repo, "W01-T01")
    assert exc.value.code == "DRIFT_BASE_MISSING"
    second = "a" * 7
    ledger.start(repo, "W01-T01", "BackendEngineer", "sonnet", ["a"], base=second)
    ledger.finish(repo, "W01-T01", "DONE", commits=f"{second}..{first}")
    assert devtrack._ledger_range(repo, "W01-T01") == (second, first)


@pytest.mark.parametrize("state", ["DONE | BLOCKED", "DONE BLOCKED", "DONE\nDONE_WITH_CONCERNS"])
def test_report_status_must_be_single(project_root, state):
    text = GOOD_REPORT.format(drift="Nessuno").replace("DONE\n", state + "\n", 1)
    path = _write_report(project_root, text, "r.md")
    assert _errors(devtrack.check_report(project_root, path)) == ["STATUS_INVALID"]


def test_report_outside_root_cli_is_fail(project_root, tmp_path, run_script):
    """S17: un report fuori dalla radice -> INPUT_OUTSIDE_ROOT con stato `fail`."""
    outside = tmp_path / "W01-T01.report.md"
    outside.write_text("x", encoding="utf-8")
    code, out = run_script(REPORT, str(outside))
    assert code == 1 and out["status"] == "fail"
    assert [d["code"] for d in out["details"]] == ["INPUT_OUTSIDE_ROOT"]


def test_report_link_is_input_unreadable(project_root, tmp_path):
    import os
    target = tmp_path / "vero"
    target.mkdir()
    (target / "r.md").write_text("x", encoding="utf-8")
    try:
        os.symlink(target, project_root / "link", target_is_directory=True)
    except OSError:
        junction = subprocess.run(["cmd", "/c", "mklink", "/J", str(project_root / "link"),
                                   str(target)], capture_output=True) if os.name == "nt" else None
        if junction is None or junction.returncode != 0:
            pytest.skip("collegamenti non disponibili")
    details = devtrack.check_report(project_root, project_root / "link" / "r.md")
    assert _codes(details) == ["INPUT_UNREADABLE"]


def test_report_name_not_a_task_is_drift_not_checked(project_root):
    """M2: `notes.report.md` non nomina un task: scostamenti non verificabili (avviso)."""
    path = _write_report(project_root, GOOD_REPORT.format(drift="Nessuno"), "notes.report.md")
    details = devtrack.check_report(project_root, path)
    assert [(d.code, d.severity) for d in details] == [("DRIFT_NOT_CHECKED", "warning")]
    assert "TASK_ID_INVALID" in details[0].message


def test_report_problem_where_and_encoding(project_root, tmp_path):
    """`where` resta relativo alla radice, anche attraverso un altro nome della radice; un
    testo non UTF-8 e INPUT_UNREADABLE."""
    (project_root / "bad.md").write_bytes(b"\xff\xfe")
    bases = [project_root]
    alias = tmp_path / "alias"
    try:
        os.symlink(project_root, alias, target_is_directory=True)
        bases.append(alias)
    except OSError:
        if os.name == "nt" and subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(alias), str(project_root)],
                capture_output=True).returncode == 0:
            bases.append(alias)
    for arg, code in (("bad.md", "INPUT_UNREADABLE"), ("no.md", "REPORT_NOT_FOUND")):
        for path in [arg] + [base / arg for base in bases]:
            details = devtrack.check_report(project_root, path)
            assert [(d.code, d.severity, d.where) for d in details] == [(code, "error", arg)]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="os.mkfifo assente")
def test_report_fifo_argument(project_root, run_script):
    os.mkfifo(project_root / "pipe")
    code, out = run_script(REPORT, "pipe")
    assert code == 1 and out["status"] == "fail"
    assert [d["code"] for d in out["details"]] == ["INPUT_UNREADABLE"]


@pytest.mark.skipif(os.name != "nt", reason="regole dei percorsi di Windows")
def test_report_path_parsed_once(project_root):
    """`./c:x.md` e un flusso alternativo di `c`, non `<radice>/x.md`."""
    drive = project_root.drive.lower()
    (project_root / "x.md").write_text("altro file", encoding="utf-8")
    text, problem = devtrack._read_report(project_root, f"./{drive}x.md")
    assert text is None and problem.code == "INPUT_UNREADABLE"
    assert problem.where == f"{drive}x.md"
    assert str(project_root) not in problem.message and problem.where in problem.message
    _, problem = devtrack._read_report(project_root, project_root / "no.md")
    assert problem.message == "Report non trovato: no.md"


def test_wave_level_work_has_no_declared_files(repo):
    base = _git(repo, "rev-parse", "HEAD")
    ledger.start(repo, "W01-e2e", "E2EQuality", "sonnet", [], base=base)
    path = _write_report(repo, GOOD_REPORT.format(drift="Nessuno"), "W01-e2e.report.md")
    details = devtrack.check_report(repo, path)
    assert _codes(details) == ["DRIFT_NOT_CHECKED"] and "TASK_UNPLANNED" in details[0].message
