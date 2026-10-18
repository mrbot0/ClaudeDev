import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = PLUGIN_ROOT / "tests" / "fixtures" / "waves" / "wave-03-ordini.md"
BRIEF = "skills/wave-execution/scripts/task-brief.py"
PACKAGE = "skills/wave-execution/scripts/review-package.py"

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git non installato")


def _wave_in(root):
    dest = root / "docs" / "waves"
    dest.mkdir(parents=True)
    shutil.copy(FIXTURE, dest / "wave-03-ordini.md")
    return dest / "wave-03-ordini.md"


def _git(repo, *args):
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                         encoding="utf-8", check=True)
    return out.stdout.strip()


def _repo(path):
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.name", "Test")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "commit.gpgsign", "false")
    (path / "a.py").write_text("print('uno')\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "primo")
    first = _git(path, "rev-parse", "HEAD")
    (path / "a.py").write_text("print('uno')\nprint('due')\n", encoding="utf-8")
    _git(path, "commit", "-q", "-am", "secondo")
    return first, _git(path, "rev-parse", "HEAD")


def test_brief(run_script, project_root):
    _wave_in(project_root)
    pratiche = project_root / ".team-memory" / "stato" / "wave"
    pratiche.mkdir(parents=True)
    (pratiche / "W03-buone-pratiche-python.md").write_text("x\n", encoding="utf-8")
    code, out = run_script(BRIEF, "--root", str(project_root), "docs/waves/wave-03-ordini.md", "W03-T02")
    assert code == 0, out
    text = Path(out["path"]).read_text(encoding="utf-8")
    assert text.startswith("# Brief del task W03-T02\n")
    assert "Wave: W03 · File di wave: docs/waves/wave-03-ordini.md" in text
    assert "### W03-T02" in text and "### W03-T01" not in text
    assert "## Vincoli globali\n(copiati da 00-indice.md)" in text
    assert "`db.session.get_session() -> Session` (W01-T03)" in text
    assert "## Brief delle buone pratiche\n- .team-memory/stato/wave/W03-buone-pratiche-python.md" in text
    assert out["details"] == []
    assert out["path"].endswith("W03-T02.brief.md")


def test_brief_absolute_path(run_script, project_root):
    wave = _wave_in(project_root)
    _, rel = run_script(BRIEF, "--root", str(project_root), "docs/waves/wave-03-ordini.md", "W03-T02")
    expected = Path(rel["path"]).read_text(encoding="utf-8")
    code, out = run_script(BRIEF, "--root", str(project_root), str(wave), "W03-T02")
    assert code == 0, out
    assert Path(out["path"]).read_text(encoding="utf-8") == expected


def test_brief_no_practice_brief_warns(run_script, project_root):
    _wave_in(project_root)
    code, out = run_script(BRIEF, "--root", str(project_root), "docs/waves/wave-03-ordini.md", "W03-T01")
    assert code == 0
    assert [d["code"] for d in out["details"]] == ["NO_PRACTICE_BRIEF"]
    assert out["details"][0]["severity"] == "warning"
    assert "- nessuno" in Path(out["path"]).read_text(encoding="utf-8")


def test_brief_wrong_task(run_script, project_root):
    _wave_in(project_root)
    code, out = run_script(BRIEF, "--root", str(project_root), "docs/waves/wave-03-ordini.md", "W04-T01")
    assert code == 1 and out["details"][0]["code"] == "TASK_NOT_FOUND"


@needs_git
def test_package(run_script, tmp_path):
    repo = tmp_path / "repo"
    first, head = _repo(repo)
    code, out = run_script(PACKAGE, "--root", str(repo), "--base", first, "--head", head,
                           "--task", "W03-T02")
    assert code == 0, out
    assert out["commits"] == 1 and out["files"] == 1
    assert out["path"].endswith(f"W03-T02-{head[:7]}.package.md")
    text = Path(out["path"]).read_text(encoding="utf-8")
    assert text.startswith("# Pacchetto di revisione W03-T02\n")
    assert f"- base: {first}" in text and f"- head: {head}" in text
    assert "## Diff" in text and "a.py" in text and "+print('due')" in text


@needs_git
def test_package_errors(run_script, tmp_path):
    repo = tmp_path / "repo"
    first, head = _repo(repo)
    base = ["--root", str(repo), "--task", "W03-T02"]
    code, out = run_script(PACKAGE, *base, "--base", "0000000", "--head", head)
    assert code == 1 and out["details"][0]["code"] == "BASE_INVALID"
    code, out = run_script(PACKAGE, *base, "--base", head, "--head", head)
    assert code == 1 and out["details"][0]["code"] == "EMPTY_DIFF"
    code, out = run_script(PACKAGE, *base, "--base", head, "--head", first)
    assert code == 1 and out["details"][0]["code"] == "BASE_INVALID"


@needs_git
def test_package_root_with_spaces(run_script, tmp_path):
    repo = tmp_path / "con spazi"
    first, head = _repo(repo)
    code, out = run_script(PACKAGE, "--root", str(repo), "--base", first, "--head", head,
                           "--task", "W03-T02")
    assert code == 0, out


def test_package_git_missing(run_script, project_root):
    code, out = run_script(PACKAGE, "--root", str(project_root), "--base", "a", "--head", "b",
                           "--task", "W03-T02", env={"PATH": ""})
    assert code == 3 and out["details"][0]["code"] == "GIT_MISSING"
