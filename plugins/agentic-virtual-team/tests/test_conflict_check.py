"""`conflict-check.py`: marcatori rimasti, percorsi non uniti, lockfile in conflitto (N8)."""
import os
import subprocess
import time

import pytest

from avt import conflicts
from avt.errors import AvtError

SCRIPT = "skills/branch-conflicts/scripts/conflict-check.py"
BLOCK = "a\n<<<<<<< HEAD\nuno\n=======\ndue\n>>>>>>> altro\nb\n"


def _git(root, *args, check=True):
    env = {**os.environ, "GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@example.invalid",
           "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": "x@example.invalid"}
    return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
                          cwd=root, capture_output=True, env=env, check=check)


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


@pytest.fixture
def repo(project_root):
    _git(project_root, "init", "-q", "-b", "main")
    _write(project_root, "a.txt", "base\n")
    _git(project_root, "add", "-A")
    _git(project_root, "commit", "-q", "-m", "chore: inizio")
    return project_root


def _conflict(repo, rel):
    """Un vero conflitto di merge su `rel`."""
    _git(repo, "checkout", "-q", "-b", "altro")
    _write(repo, rel, "loro\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "feat: loro")
    _git(repo, "checkout", "-q", "main")
    _write(repo, rel, "noi\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "feat: noi")
    assert _git(repo, "merge", "altro", check=False).returncode == 1


def _codes(result):
    return [d.code for d in result[1]]


@pytest.mark.parametrize("text,lines", [
    (BLOCK, [2]), (BLOCK.replace("\n", "\r\n"), [2]), (BLOCK + BLOCK, [2, 9]),
    ("<<<<<<< a\nx\n||||||| base\ny\n=======\nz\n>>>>>>> b\n", [1]),
    ("Titolo\n=======\ntesto\n", []), ("=======\n", []), ("", []),
    ("    <<<<<<< HEAD\n    =======\n    >>>>>>> altro\n", []),  # rientrato: citazione
    ("riga <<<<<<< HEAD\n", []), ("<<<<<<<HEAD\n", []),
    ("<<<<<<< HEAD\nmetà tolta\n", [1]), ("resto\n>>>>>>> altro\n", [2]),
    ("<<<<<<<\nx\n=======\ny\n>>>>>>>\n", [1]),
    ("a\n||||||| base\nb\n", [2]), ("|||||||\n", [1]), ("|||||||a\n", []), ("||||||||\n", []),
    ("||||||| base\ny\n=======\nz\n>>>>>>> b\n", [1]),
    ("<<<<<<<<<< x\n||||||| base\n", [2]),
    ("<<<<<<<<<<\ndecorazione\n>>>>>>>>>>\n", []),
    ("<<<<<<<<<< HEAD\nx\n==========\ny\n>>>>>>>>>> b\n", [1]),  # conflict-marker-size
    ("<<<<<<< a\nx\n<<<<<<< b\ny\n=======\nz\n>>>>>>> c\n", [1, 3]),
])
def test_markers(text, lines):
    assert conflicts.markers(text) == lines


def test_markers_cost_is_linear():
    for text in ("<<<<<<< a\n" * 200_000, "=======\n" * 300_000, "<" * 3_000_000,
                 ("<" * 50 + "\n") * 50_000):
        start = time.perf_counter()
        conflicts.markers(text)
        assert time.perf_counter() - start < 2


def test_clean_repository(repo):
    assert conflicts.check(repo, None)[0] == "pass"


def test_real_conflict_then_marker_left_behind(repo):
    _conflict(repo, "src/a b è.txt")
    status, details, extra = conflicts.check(repo, None)
    assert status == "fail" and _codes((status, details)) == ["UNMERGED_PATH", "CONFLICT_MARKER"]
    assert details[0].where == "src/a b è.txt" and details[1].where == "src/a b è.txt:1"
    assert extra["unmerged"] == ["src/a b è.txt"]
    _git(repo, "add", "-A")  # segnato come risolto, ma i marcatori ci sono ancora
    assert _codes(conflicts.check(repo, None)) == ["CONFLICT_MARKER"]


def test_lockfile_goes_to_dependency_manager(repo):
    _conflict(repo, "web/package-lock.json")
    status, details, _ = conflicts.check(repo, None)
    assert status == "fail" and _codes((status, details)) == ["LOCKFILE_CONFLICT"]
    assert "DependencyManager" in details[0].message


def test_modify_delete_has_no_markers(repo):
    _git(repo, "checkout", "-q", "-b", "altro")
    _git(repo, "rm", "-q", "a.txt")
    _git(repo, "commit", "-q", "-m", "feat: via")
    _git(repo, "checkout", "-q", "main")
    _write(repo, "a.txt", "noi\n")
    _git(repo, "commit", "-q", "-am", "feat: noi")
    _git(repo, "merge", "altro", check=False)
    status, details, _ = conflicts.check(repo, None)
    assert status == "fail" and _codes((status, details)) == ["UNMERGED_PATH"]
    assert "cancellato" in details[0].message


def test_base_marker_alone_is_found_in_tracked_files(repo):
    _write(repo, "x.py", "a\n||||||| base\nb\n")
    _git(repo, "add", "-A")
    assert _codes(conflicts.check(repo, None)) == ["CONFLICT_MARKER"]


def _utf16(repo, text):
    _write(repo, ".gitattributes", "*.txt working-tree-encoding=UTF-16LE-BOM\n")
    _write(repo, "sub/u.txt", b"\xff\xfe" + text.encode("utf-16-le"))
    _git(repo, "rm", "-q", "--cached", "a.txt")
    (repo / "a.txt").unlink()
    _git(repo, "add", "-A")


def test_markers_of_a_utf16_file_are_found_in_the_index(repo):
    _utf16(repo, BLOCK)
    status, details, extra = conflicts.check(repo, None)
    assert status == "fail" and _codes((status, details)) == ["CONFLICT_MARKER"]
    assert details[0].where == "sub/u.txt:2" and "indice" in details[0].message and extra["markers"] == 1
    status, details, _ = conflicts.check(repo / "sub", ["u.txt"])
    assert status == "fail" and _codes((status, details)) == ["FILE_SKIPPED", "CONFLICT_MARKER"]


def test_index_still_has_the_marker_removed_from_the_file(repo):
    _write(repo, "b.py", BLOCK)
    _write(repo, "yarn.lock", BLOCK)
    _git(repo, "add", "-A")
    _write(repo, "b.py", "risolto\n")
    _write(repo, "yarn.lock", "risolto\n")
    assert _codes(conflicts.check(repo, None)) == ["CONFLICT_MARKER", "LOCKFILE_CONFLICT"]
    _git(repo, "add", "-A")
    assert conflicts.check(repo, None)[0] == "pass"


@pytest.mark.parametrize("size", [4, 5, 10, 20])
def test_marker_size_of_the_repository(repo, size):
    _write(repo, ".gitattributes", f"*.py conflict-marker-size={size}\n")
    _write(repo, "x.py", f"a\n{'<' * size} HEAD\nb\n")
    _write(repo, "altro.c", f"{'<' * size} HEAD\n" if size != 7 else "")
    assert _codes(conflicts.check(repo, ["x.py"])) == ["CONFLICT_MARKER"]  # non tracciato
    _git(repo, "add", "-A")
    status, details, _ = conflicts.check(repo, None)
    assert status == "fail" and [d.where for d in details] == ["x.py:2"]
    _write(repo, "x.py", BLOCK)  # i marcatori normali contano sempre
    assert _codes(conflicts.check(repo, None)) == ["CONFLICT_MARKER"]
    _write(repo, "x.py", "risolto\n")
    _git(repo, "add", "-A")
    assert conflicts.check(repo, None)[0] == "pass"


def test_real_merge_with_a_small_marker_size(repo):
    _write(repo, ".gitattributes", "*.py conflict-marker-size=5\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "chore: attributi")
    _conflict(repo, "x.py")
    assert (repo / "x.py").read_text(encoding="utf-8").startswith("<<<<< ")
    _git(repo, "add", "-A")
    assert _codes(conflicts.check(repo, None)) == ["CONFLICT_MARKER"]


@pytest.mark.parametrize("value", ["1", "3", "05", "abc", "-5", "21", "9" * 1000])
def test_marker_size_not_understood_is_never_a_pass(repo, value):
    _write(repo, ".gitattributes", f"*.txt conflict-marker-size={value}\n")
    for files in (None, ["a.txt"]):
        status, details, _ = conflicts.check(repo, files)
        assert status == "not_run" and _codes((status, details)) == ["FILE_SKIPPED"]
        assert "conflict-marker-size" in details[0].message


@pytest.mark.parametrize("value", ["conflict-marker-size=7", "conflict-marker-size", "-conflict-marker-size"])
def test_default_marker_size_is_normal(repo, value):
    _write(repo, ".gitattributes", f"* {value}\n")
    assert conflicts.check(repo, None)[0] == "pass" and conflicts.check(repo, ["a.txt"])[0] == "pass"


@pytest.mark.parametrize("name", [".terraform.lock.hcl", "Package.resolved", "a/PACKAGE-LOCK.json",
                                  "go.sum", "flake.lock", "gradle.lockfile"])
def test_lockfile_names(name):
    assert conflicts.is_lockfile(name) and not conflicts.is_lockfile("src/lock.py")


def test_binary_attribute_does_not_hide_markers(repo):
    _write(repo, ".gitattributes", "*.py binary\n")
    _write(repo, "x.py", BLOCK)
    _git(repo, "add", "-A")
    assert _codes(conflicts.check(repo, None)) == ["CONFLICT_MARKER"]


def test_root_inside_a_bigger_repository(repo):
    _conflict(repo, "fuori/a.txt")
    (repo / "dentro").mkdir()
    status, details, _ = conflicts.check(repo / "dentro", None)
    assert status == "fail" and details[0].where == "fuori/a.txt"


def test_files_argument(repo):
    _write(repo, "nuovo.txt", BLOCK)  # non tracciato: solo con --files
    assert conflicts.check(repo, None)[0] == "pass"
    assert _codes(conflicts.check(repo, ["nuovo.txt"])) == ["CONFLICT_MARKER"]
    assert _codes(conflicts.check(repo, ["nuovo.txt", "./nuovo.txt"])) == ["CONFLICT_MARKER"]
    status, details, _ = conflicts.check(repo, ["a.txt"])
    assert status == "pass" and details == []


def test_unreadable_files_are_declared(repo):
    _write(repo, "bin.dat", b"\x00\x01")
    _write(repo, "grande.txt", b"x" * (5 * 1024 * 1024 + 1))
    for name in ("bin.dat", "grande.txt"):
        status, details, _ = conflicts.check(repo, [name])
        assert status == "not_run" and _codes((status, details)) == ["FILE_SKIPPED"]


def test_files_outside_or_missing(repo, tmp_path):
    (tmp_path / "fuori.txt").write_text(BLOCK, encoding="utf-8")
    for arg, code in (("../fuori.txt", "INPUT_OUTSIDE_ROOT"), ("manca.txt", "INPUT_NOT_FOUND")):
        with pytest.raises(AvtError) as exc:
            conflicts.check(repo, [arg])
        assert exc.value.code == code and exc.value.status == "fail"


def test_link_is_not_followed(repo, tmp_path):
    (tmp_path / "fuori.txt").write_text(BLOCK, encoding="utf-8")
    try:
        os.symlink(tmp_path / "fuori.txt", repo / "link.txt")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    with pytest.raises(AvtError) as exc:
        conflicts.check(repo, ["link.txt"])
    assert exc.value.code == "INPUT_UNREADABLE"


def test_repository_cannot_run_programs(repo, tmp_path):
    mark = tmp_path / "partito"
    evil = tmp_path / "evil.sh"
    evil.write_text(f"#!/bin/sh\necho x >> '{mark.as_posix()}'\ncat\n", encoding="utf-8", newline="\n")
    evil.chmod(0o755)
    _write(repo, ".gitattributes", "*.txt filter=f diff=f\n")
    _write(repo, "a.txt", "cambiato\n")
    for key in ("core.pager", "pager.grep", "core.fsmonitor", "filter.f.clean", "diff.f.textconv"):
        _git(repo, "config", key, f"sh '{evil.as_posix()}'")
    mark.unlink(missing_ok=True)
    assert conflicts.check(repo, None)[0] == "pass"
    assert not mark.exists()


def test_script(repo, run_script):
    assert run_script(SCRIPT)[0] == 0
    _write(repo, "a.txt", BLOCK)
    code, data = run_script(SCRIPT, "--files", "a.txt")
    assert code == 1 and data["details"][0]["where"] == "a.txt:2" and data["markers"] == 1


def test_script_outside_a_repository(project_root, run_script):
    code, data = run_script(SCRIPT, env={"GIT_CEILING_DIRECTORIES": str(project_root.parent)})
    assert code == 2 and data["details"][0]["code"] == "GIT_FAILED"
