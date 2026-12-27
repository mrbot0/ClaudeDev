"""`deps-update.py`: proposte e applicazione su repository git temporanei. I gestori di pacchetti sono
finti (scrivono i file che scriverebbe quello vero); git e i test del progetto sono veri."""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

from avt import approvals, depupdate, pkgtools, tools
from avt.errors import AvtError
from avt.result import Status

SCRIPT = "skills/dependency-management/scripts/deps-update.py"
REAL_RUN = tools.run
VERSIONS = {"alfa": ["1.0.0", "1.0.1", "1.2.0", "2.0.0", "3.0.0-rc.1"], "beta": ["1.0.0", "1.0.3"]}
# il test del progetto: legge la versione installata e fallisce con quelle in ROTTE
CHECK = ("import json,sys,pathlib;v=json.loads(pathlib.Path('package-lock.json').read_text())"
         "['packages']['node_modules/alfa']['version'];"
         "sys.exit(v in pathlib.Path('rotte.txt').read_text().split())")


def _git(root, *args, check=True):
    return subprocess.run(["git", "-C", str(root), *args], check=check, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text, indent=2), encoding="utf-8")


def _lock(**versions):
    return {"lockfileVersion": 3, "packages": {"": {"name": "app"}, **{
        f"node_modules/{n}": {"version": v, "integrity": "sha512-A",
                              "resolved": f"https://registry.npmjs.org/{n}/-/{n}-{v}.tgz"}
        for n, v in versions.items()}}}


class FakeNpm:
    """`npm view`, `install --package-lock-only`, `update` e `ci`; il resto è vero."""

    def __init__(self, monkeypatch):
        self.calls: list[tuple[list[str], Path]] = []
        self.fail: dict[str, dict] = {}  # sottocomando -> risposta
        self.after = None  # chiamata dopo ogni comando che scrive
        monkeypatch.setattr(tools, "run", self)

    def __call__(self, argv, cwd, timeout_s, env=None):
        if argv[0] != "npm":
            return REAL_RUN(argv, cwd, timeout_s, env)
        argv, cwd = [str(a) for a in argv], Path(cwd)
        self.calls.append((argv, cwd))
        answer = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False,
                  "truncated": False, "missing": False}
        if argv[1] in self.fail:
            answer.update(self.fail[argv[1]])
        elif argv[1] == "view":
            found = VERSIONS.get(argv[2])
            answer.update({"stdout": json.dumps({"versions": found, "dist-tags.latest": [
                v for v in found if "-" not in v][-1]})} if found else
                {"returncode": 1, "stderr": "npm error code E404"})
        elif argv[1] in ("install", "update"):
            self._change(argv, cwd)
            if self.after:
                self.after(cwd)
        elif argv[1] == "ci":
            (cwd / "node_modules/alfa").mkdir(parents=True)
        return tools.ToolRun(name="npm", argv=argv, duration_ms=0, **answer)

    def _change(self, argv, cwd):
        manifest = json.loads((cwd / "package.json").read_text())
        lock = json.loads((cwd / "package-lock.json").read_text())
        for item in argv[2:]:
            if item.startswith("-"):
                continue
            name, _, version = item.rpartition("@") if argv[1] == "install" else (item, "", "1.0.3")
            prefix = "" if "--save-exact" in argv else "~" if "--save-prefix=~" in argv else "^"
            for section in ("dependencies", "devDependencies"):
                if name in manifest.get(section, {}):
                    manifest[section][name] = prefix + version
            lock["packages"][f"node_modules/{name}"]["version"] = version
        _write(cwd, {"package.json": manifest, "package-lock.json": lock})


@pytest.fixture
def npm(monkeypatch):
    return FakeNpm(monkeypatch)


@pytest.fixture
def repo(project_root):
    """Progetto npm con un test vero, tutto in un commit; la memoria del team resta fuori da git."""
    _write(project_root, {
        "package.json": {"name": "app", "dependencies": {"alfa": "^1.0.0"},
                         "devDependencies": {"beta": "~1.0.0"}},
        "package-lock.json": _lock(alfa="1.0.0", beta="1.0.0"),
        "rotte.txt": "9.9.9", "src/a.js": "import 'alfa'"})
    _config(project_root, [{"name": "prova", "command": [sys.executable, "-c", CHECK]}])
    _git(project_root, "init", "-q", "-b", "main")
    for key, value in (("user.name", "Prova"), ("user.email", "prova@example.invalid"),
                       ("commit.gpgsign", "false"), ("core.autocrlf", "false")):
        _git(project_root, "config", key, value)
    _git(project_root, "add", "package.json", "package-lock.json", "rotte.txt", "src")
    _git(project_root, "commit", "-q", "-m", "inizio")
    return project_root


def _config(root, level3, **more):
    _write(root, {".team-memory/config/project.yaml": yaml.safe_dump(
        {"checks": {"level3": level3}, **more})})


def _state(root):
    """Tutto ciò che l'utente può vedere: file (senza .git), ramo, commit, rami, worktree, indice."""
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
             if p.is_file() and ".git" not in p.relative_to(root).parts}
    return (files, _git(root, "rev-parse", "HEAD"), _git(root, "symbolic-ref", "-q", "HEAD", check=False),
            _git(root, "for-each-ref"), _git(root, "worktree", "list"), _git(root, "status", "--porcelain"),
            _git(root, "stash", "list"))


def _propose(root, kind, name="alfa"):
    _, _, extra = depupdate.propose(root, kind)
    return next(p["file"] for p in extra["proposals"] if name in {u["name"] for u in p["updates"]})


def _approve(root, question, answer="approve"):
    message = root / ".team-memory/domanda.md"
    message.write_text("---\n" + yaml.safe_dump({"question": question, "recommendation": "approve", "options": [
        {"id": "approve", "label": "Sì", "consequences": "si aggiorna"},
        {"id": "piu-avanti", "label": "Dopo", "consequences": "si richiede"},
        {"id": "reject", "label": "No", "consequences": "resta così"}]}) + "---\n", encoding="utf-8")
    apr = approvals.create(root, "sviluppo", "approval", message)
    if answer:
        approvals.record(root, apr, answer)
    return apr


def _codes(details):
    return [d.code for d in details]


# ---------------------------------------------------------------- propose

def test_propose_writes_only_the_proposal(repo, npm):
    before = _state(repo)
    status, details, extra = depupdate.propose(repo, None)
    assert (status, details) == (Status.PASS, [])
    found = {p["kind"]: [(u["name"], u["from"], u["to"]) for u in p["updates"]]
             for p in extra["proposals"]}
    assert found == {"minor": [("alfa", "1.0.0", "1.2.0")], "patch": [("beta", "1.0.0", "1.0.3")],
                     "major": [("alfa", "1.0.0", "2.0.0")]}
    after = _state(repo)
    new = set(after[0]) - set(before[0])
    assert new == {p["file"] for p in extra["proposals"]}
    assert all(f.startswith(".team-memory/stato/dipendenze/") for f in new) and after[1:] == before[1:]
    # ripetere la richiesta non crea copie
    assert depupdate.propose(repo, None)[2] == extra and _state(repo) == after


def test_propose_kind(repo, npm):
    _, _, extra = depupdate.propose(repo, "patch")
    assert [(u["name"], u["to"]) for p in extra["proposals"] for u in p["updates"]] == [
        ("alfa", "1.0.1"), ("beta", "1.0.3")]
    assert all(argv[1] == "view" for argv, _ in npm.calls)


@pytest.mark.parametrize("answer,status,code", [
    ({"missing": True, "returncode": None}, "not_run", "TOOL_NOT_INSTALLED"),
    ({"returncode": 1, "stderr": "npm error code ENOTFOUND"}, "not_run", "REGISTRY_UNREACHABLE"),
    ({"returncode": None, "timed_out": True}, "error", "TOOL_TIMEOUT"),
    ({"stdout": "ciao"}, "error", "TOOL_ERROR"), ({"stdout": "[]"}, "error", "TOOL_ERROR"),
])
def test_propose_tool_problems(repo, npm, answer, status, code):
    npm.fail["view"] = answer
    got, details, extra = depupdate.propose(repo, None)
    assert got == Status(status) and code in _codes(details) and extra["proposals"] == []


def test_propose_leaves_out_what_it_cannot_rewrite(repo, npm):
    _write(repo, {"package.json": {"dependencies": {
        "alfa": ">=1 <2", "beta": "git+https://u:segreto@h.test/x.git"}}})
    status, details, extra = depupdate.propose(repo, None)
    assert status == Status.NOT_RUN and extra["proposals"] == []
    assert _codes(details) == ["UPDATE_UNSUPPORTED"] * 2 and "segreto" not in str(details)


def test_propose_without_sources(project_root, npm):
    assert _codes(depupdate.propose(project_root, None)[1]) == ["NO_PACKAGE_SOURCES"]
    _write(project_root, {"requirements.txt": "a==1\n"})
    status, details, _ = depupdate.propose(project_root, None)
    assert status == Status.NOT_RUN and _codes(details) == ["UPDATE_UNSUPPORTED"]


def test_propose_security(repo, npm, monkeypatch):
    monkeypatch.setattr(depupdate.advisories, "scan", lambda root, files: (Status.FAIL, [], {
        "vulnerable": [
            {"package": "alfa", "version": "1.0.0", "ids": ["CVE-1"], "fixed": ["1.0.1", "2.0.0"]},
            {"package": "alfa", "version": "1.0.0", "ids": ["CVE-2"], "fixed": ["1.2.0"]},
            {"package": "beta", "version": "1.0.0", "ids": ["CVE-3"], "fixed": []}]}))
    status, details, extra = depupdate.propose(repo, "security")
    (proposal,) = extra["proposals"]
    assert [(u["name"], u["to"], u["ids"]) for u in proposal["updates"]] == [
        ("alfa", "1.2.0", ["CVE-1", "CVE-2"])]
    assert status == Status.FAIL and _codes(details) == ["VULNERABLE"] and "beta" in details[0].message


@pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib da Python 3.11")
def test_propose_uv_cargo_go(project_root, monkeypatch):
    _write(project_root, {
        "py/pyproject.toml": '[project]\nname="a"\nversion="1"\ndependencies=["requests>=2"]\n',
        "py/uv.lock": 'version = 1\n[[package]]\nname="requests"\nversion="2.0.0"\n'
                      'source = { registry = "https://pypi.org/simple" }\n',
        "rs/Cargo.toml": '[package]\nname="a"\nversion="0.1.0"\n[dependencies]\nserde="1"\n',
        "rs/Cargo.lock": '[[package]]\nname="serde"\nversion="1.0.0"\nsource="registry+x"\n',
        "go/go.mod": "module a\nrequire x.example/y v1.0.0\n", "go/go.sum": "x.example/y v1.0.0 h1:A=\n"})
    calls = []

    def run(argv, cwd, timeout_s, env=None):
        calls.append(argv)
        out = {("uv", "lock"): "Update requests v2.0.0 -> v2.1.0\nUpdate altro v1 -> v2",
               ("uv", "tree"): "a v1\n└── requests v2.0.0 (latest: v3.0.0)",
               ("cargo", "update"): "    Updating serde v1.0.0 -> v1.0.9 (available: v2.0.0)",
               ("go", "list"): '{"Path":"a","Main":true}\n{"Path":"x.example/y","Version":"v1.0.0",'
                               '"Update":{"Path":"x.example/y","Version":"v1.1.0"}}'}[tuple(argv[:2])]
        err = argv[0] == "cargo"
        return tools.ToolRun(argv[0], argv, 0, "" if err else out, out if err else "", False, False,
                             False, 0)

    monkeypatch.setattr(tools, "run", run)
    status, details, extra = depupdate.propose(project_root, None)
    assert (status, details) == (Status.PASS, [])
    assert sorted((p["ecosystem"], u["name"], u["to"], u["kind"]) for p in extra["proposals"]
                  for u in p["updates"]) == [
        ("cargo", "serde", "1.0.9", "patch"), ("cargo", "serde", "2.0.0", "major"),
        ("go", "x.example/y", "v1.1.0", "minor"),
        ("python", "requests", "2.1.0", "minor"), ("python", "requests", "3.0.0", "major")]
    assert all("--no-build" in c for c in calls if c[:2] == ["uv", "lock"])


# ---------------------------------------------------------------- apply

def test_apply_leaves_the_result_on_the_new_branch(repo, npm):
    proposal = _propose(repo, "minor")
    before = _state(repo)
    status, details, extra = depupdate.apply(repo, proposal, "deps/alfa")
    assert (status, details) == (Status.PASS, [])
    after = _state(repo)
    assert after[:3] == before[:3] and after[4:] == before[4:]  # l'albero dell'utente non cambia
    assert _git(repo, "rev-parse", "deps/alfa") == extra["commit"]
    assert _git(repo, "rev-parse", "deps/alfa^") == before[1]
    assert sorted(_git(repo, "diff", "--name-only", "main", "deps/alfa").split()) == [
        "package-lock.json", "package.json"]
    assert '"alfa": "^1.2.0"' in _git(repo, "show", "deps/alfa:package.json")
    # nessun comando npm può far partire uno script
    changed = [argv for argv, _ in npm.calls if argv[1] != "view"]
    assert [a[1] for a in changed] == ["install", "ci"]
    assert all("--ignore-scripts" in a for a in changed)


def test_apply_keeps_the_way_a_version_is_written(repo, npm):
    depupdate.apply(repo, _propose(repo, "patch", "beta"), "deps/patch")
    text = _git(repo, "show", "deps/patch:package.json")
    assert '"beta": "~1.0.3"' in text and '"alfa": "^1.0.1"' in text


def test_failed_tests_undo_everything(repo, npm):
    proposal = _propose(repo, "minor")
    _write(repo, {"rotte.txt": "1.2.0"})
    _git(repo, "commit", "-qam", "rotte")
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert status == Status.FAIL and _codes(details)[0] == "TESTS_FAILED_AFTER_UPDATE"
    assert _state(repo) == before


@pytest.mark.parametrize("step,answer,status,code", [
    ("install", {"returncode": 1, "stderr": "npm error code ERESOLVE"}, "fail", "UPDATE_FAILED"),
    ("install", {"returncode": 1, "stderr": "ENOTFOUND"}, "not_run", "REGISTRY_UNREACHABLE"),
    ("install", {"returncode": None, "timed_out": True}, "error", "TOOL_TIMEOUT"),
    ("install", {}, "fail", "UPDATE_FAILED"),  # dice di sì ma non cambia niente
    ("ci", {"returncode": 1, "stderr": "guasto"}, "fail", "UPDATE_FAILED"),
    ("ci", {"missing": True, "returncode": None}, "not_run", "TOOL_NOT_INSTALLED"),
])
def test_half_way_failures_undo_everything(repo, npm, step, answer, status, code):
    proposal = _propose(repo, "minor")
    before = _state(repo)
    npm.fail[step] = answer
    got, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert got == Status(status) and _codes(details)[0] == code
    assert _state(repo) == before


def test_unexpected_changes_and_crashes_undo_everything(repo, npm):
    proposal = _propose(repo, "minor")
    before = _state(repo)
    npm.after = lambda cwd: _write(cwd, {"src/a.js": "altro"})
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert status == Status.FAIL and "src/a.js" in details[0].message and _state(repo) == before

    def stop(cwd):
        raise KeyboardInterrupt

    npm.after = stop
    with pytest.raises(KeyboardInterrupt):
        depupdate.apply(repo, proposal, "deps/alfa")
    assert _state(repo) == before


def test_failed_commit_undoes_everything(repo, npm):
    proposal = _propose(repo, "minor")
    hook = repo / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho no >&2\nexit 1\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert status == Status.FAIL and _codes(details) == ["GIT_FAILED"] and _state(repo) == before


@pytest.mark.parametrize("path", ["src/a.js", "nuovo.txt", "node_modules.js"])
def test_dirty_tree_is_refused(repo, npm, path):
    proposal = _propose(repo, "minor")
    _write(repo, {path: "lavoro dell'utente"})
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert status == Status.FAIL and _codes(details) == ["TREE_NOT_CLEAN"]
    assert path in details[0].message and _state(repo) == before


def test_ignored_lockfile_is_refused(repo, npm):
    _git(repo, "rm", "-q", "--cached", "package-lock.json")
    _write(repo, {".gitignore": "package-lock.json\n"})
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-qm", "ignora")
    status, details, _ = depupdate.apply(repo, _propose(repo, "minor"), "deps/alfa")
    assert status == Status.FAIL and _codes(details) == ["TREE_NOT_CLEAN"]


@pytest.mark.parametrize("name", ["MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG",
                                  "rebase-merge/x", "rebase-apply/x"])
def test_operation_in_progress_is_refused(repo, npm, name):
    proposal = _propose(repo, "minor")
    _write(repo / ".git", {name: _git(repo, "rev-parse", "HEAD") + "\n"})
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert status == Status.FAIL and _codes(details) == ["GIT_OPERATION_IN_PROGRESS"]
    assert _state(repo) == before


@pytest.mark.parametrize("branch", ["-x", "main", "MAIN", "main/x", "a b", "a..b", "x.lock", "/a", "a/", "",
                                    "HEAD", "a^b", "refs/heads/x", "@{u}", "x" * 300])
def test_bad_branches(repo, npm, branch):
    proposal = _propose(repo, "minor")
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, proposal, branch)
    assert status == Status.FAIL and _codes(details) == ["BRANCH_INVALID"] and _state(repo) == before


def test_major_needs_an_approval_that_names_it(repo, npm):
    proposal = _propose(repo, "major")
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa2")
    assert status == Status.FAIL and _codes(details) == ["MAJOR_NEEDS_APPROVAL"]
    assert _state(repo) == before
    line = "npm: alfa 1.0.0 -> 2.0.0"
    assert line in details[0].message
    assert "approve" in details[0].message and "reject" in details[0].message
    assert json.loads((repo / proposal).read_text(encoding="utf-8"))["updates"][0]["approval_line"] == line
    for wrong in ("npm: @types/alfa 1.0.0 -> 2.0.0", "npm: alfa 1.0.0 -> 2.0.0-rc.1", "alfa 2.0.0",
                  "Aggiornare beta a 2.0.0 e alfa?", f"Non fare {line}", f"{line} e altro",
                  "npm: alfa 1.0.1 -> 2.0.0", "python: alfa 1.0.0 -> 2.0.0"):
        assert _codes(depupdate.apply(repo, proposal, "deps/alfa2", _approve(repo, wrong))[1]) == [
            "MAJOR_NEEDS_APPROVAL"], wrong
    for answer, code in ((None, "APPROVAL_PENDING"), ("reject", "APPROVAL_NEGATIVE"),
                         ("piu-avanti", "APPROVAL_NEGATIVE")):
        with pytest.raises(AvtError) as err:
            depupdate.apply(repo, proposal, "deps/alfa2",
                            _approve(repo, line, answer))
        assert err.value.code == code
    good = _approve(repo, f"Si può aggiornare?\n\n{line}\n")
    assert depupdate.apply(repo, proposal, "deps/alfa2", good)[0] == Status.PASS


def test_a_major_cannot_hide_behind_its_label(repo, npm):
    path = repo / _propose(repo, "major")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["kind"] = data["updates"][0]["kind"] = "patch"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert _codes(depupdate.apply(repo, path.relative_to(repo).as_posix(), "x")[1]) == [
        "MAJOR_NEEDS_APPROVAL"]


def test_stale_proposal(repo, npm):
    proposal = _propose(repo, "minor")
    _write(repo, {"package-lock.json": _lock(alfa="1.0.1", beta="1.0.0")})
    _git(repo, "commit", "-qam", "aggiornata a mano")
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert status == Status.FAIL and _codes(details) == ["PROPOSAL_STALE"]


@pytest.mark.parametrize("change", [
    {"updates": []}, {"updates": "x"}, {"directory": "../fuori"}, {"directory": "/etc"},
    {"ecosystem": "gradle"}, {"schema_version": 9},
    {"updates": [{"name": "--global", "from": "1.0.0", "to": "1.0.1"}]},
    {"updates": [{"name": "alfa", "from": "1.0.0", "to": "1.0.1 --x"}]},
    {"updates": [{"name": "alfa", "from": "1.0.0", "to": "file:/x"}]},
    {"updates": [{"name": "alfa", "from": "1.2.0", "to": "1.0.0"}]},
    {"updates": [{"name": "alfa", "from": 1, "to": None}]},
])
def test_bad_proposals(repo, npm, change):
    path = repo / _propose(repo, "minor")
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**data, **change}), encoding="utf-8")
    npm.calls.clear()
    with pytest.raises(AvtError) as err:
        depupdate.apply(repo, path.relative_to(repo).as_posix(), "deps/alfa")
    assert err.value.code == "INPUT_INVALID" and not npm.calls


def test_proposal_file_problems(repo, npm, tmp_path):
    (tmp_path / "fuori.json").write_text("{}", encoding="utf-8")
    _write(repo, {"vuota.json": "", "lista.json": "[]", "enorme.json": " " * (5 * 1024 * 1024 + 1)})
    for name, code in (("../fuori.json", "INPUT_OUTSIDE_ROOT"), ("nulla.json", "INPUT_NOT_FOUND"),
                       ("vuota.json", "INPUT_INVALID"), ("lista.json", "INPUT_INVALID"),
                       ("enorme.json", "INPUT_TOO_LARGE")):
        with pytest.raises(AvtError) as err:
            depupdate.apply(repo, name, "x")
        assert err.value.code == code


def test_without_tests_nothing_is_applied(repo, npm):
    proposal = _propose(repo, "minor")
    _config(repo, ["gitleaks"])
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert status == Status.NOT_RUN and _codes(details) == ["NO_CHECKS_CONFIGURED"]
    _config(repo, [{"name": "x", "command": ["programma-assente-xyz"]}])
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, proposal, "deps/alfa")
    assert status == Status.NOT_RUN and _state(repo) == before


def test_not_a_repository_and_no_commit(project_root, npm):
    _write(project_root, {"package.json": {"dependencies": {"alfa": "^1.0.0"}},
                          "package-lock.json": _lock(alfa="1.0.0")})
    _config(project_root, ["pytest"])
    proposal = _propose(project_root, "minor")
    env = {k: v for k, v in os.environ.items()}
    with pytest.raises(AvtError) as err:
        depupdate.apply(project_root, proposal, "x")
    assert err.value.code == "GIT_FAILED" and env == dict(os.environ)
    _git(project_root, "init", "-q")
    with pytest.raises(AvtError) as err:
        depupdate.apply(project_root, proposal, "x")
    assert err.value.code == "GIT_FAILED"


def test_detached_head_and_project_in_a_subfolder(tmp_path, npm):
    top = tmp_path / "mono"
    root = top / "servizi/web"
    _write(root, {"package.json": {"dependencies": {"alfa": "^1.0.0"}},
                  "package-lock.json": _lock(alfa="1.0.0"), "rotte.txt": "", ".team-memory/x": ""})
    _config(root, [{"name": "prova", "command": [sys.executable, "-c", CHECK]}])
    _git(top, "init", "-q", "-b", "main")
    _git(top, "config", "user.name", "Prova")
    _git(top, "config", "user.email", "prova@example.invalid")
    _git(top, "add", "servizi/web/package.json", "servizi/web/package-lock.json", "servizi/web/rotte.txt")
    _git(top, "commit", "-qm", "a")
    _git(top, "checkout", "-q", "--detach")
    before = _state(top)
    status, details, _ = depupdate.apply(root, _propose(root, "minor"), "deps/a")
    assert (status, details) == (Status.PASS, []) and _git(top, "symbolic-ref", "-q", "HEAD",
                                                          check=False) == "" == before[2]
    assert "servizi/web/package.json" in _git(top, "diff", "--name-only", "main", "deps/a")


@pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib da Python 3.11")
@pytest.mark.parametrize("committed", [False, True])
def test_uv_environment_in_git_is_not_used(repo, npm, monkeypatch, committed):
    """`uv sync` lancerebbe l'interprete di un `.venv` che sta nel repository."""
    _write(repo, {"py/pyproject.toml": '[project]\nname = "x"\nversion = "1"\ndependencies = ["requests"]\n',
                  "py/uv.lock": 'version = 1\n[[package]]\nname="requests"\nversion="2.0.0"\n',
                  **({"py/.venv/pyvenv.cfg": "home = x\n"} if committed else {})})
    _git(repo, "add", "py")
    _git(repo, "commit", "-qm", "py")
    seen = []

    def run(argv, cwd, timeout_s, env=None):
        if argv[0] != "uv":
            return npm(argv, cwd, timeout_s, env)
        seen.append((argv[1], Path(cwd), Path(env["UV_PROJECT_ENVIRONMENT"])))
        assert not seen[-1][2].exists()
        return tools.ToolRun("uv", argv, 0, "", "", False, False, False, 0)

    monkeypatch.setattr(tools, "run", run)
    assert depupdate.apply(repo, _propose(repo, "minor"), "deps/alfa")[0] == Status.PASS
    [(_, cwd, venv)] = [s for s in seen if s[0] == "sync"]
    assert cwd in venv.parents and (venv != cwd / ".venv") == committed


def test_work_happens_in_the_private_folder(repo, npm, monkeypatch, tmp_path):
    private = tmp_path / "privata"
    private.mkdir()
    monkeypatch.setattr(pkgtools, "private_temp",
                        lambda root, prefix: Path(tempfile.mkdtemp(prefix=prefix, dir=private)))
    assert depupdate.apply(repo, _propose(repo, "minor"), "deps/alfa")[0] == Status.PASS
    changed = [cwd for argv, cwd in npm.calls if argv[1] != "view"]
    assert changed and all(private in cwd.parents for cwd in changed) and not list(private.iterdir())


def test_git_variables_do_not_redirect_the_work(repo, npm, tmp_path, monkeypatch):
    other = tmp_path / "altro"
    other.mkdir()
    _git(other, "init", "-q")
    proposal = _propose(repo, "minor")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert depupdate.apply(repo, proposal, "deps/alfa")[0] == Status.PASS
    monkeypatch.delenv("GIT_DIR")
    assert "deps/alfa" in _git(repo, "branch", "--list", "deps/alfa")


def test_never_dangerous_git_commands(repo, npm, monkeypatch):
    used = []
    real = depupdate.tools.run

    def spy(argv, *rest, **kw):
        if argv[0] == "git":
            used.append(" ".join(map(str, argv)))
        return real(argv, *rest, **kw)

    monkeypatch.setattr(tools, "run", spy)
    depupdate.apply(repo, _propose(repo, "minor"), "deps/alfa")
    assert used and not [u for u in used if re.search(
        r" (push|reset|clean|checkout|stash|restore|prune)\b", u)]


def test_update_script(repo, run_script):
    code, out = run_script(SCRIPT, "--root", str(repo))
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "--root", str(repo), "propose", "--kind", "enorme")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "--root", str(repo), "propose", env={"PATH": ""})
    assert code == 3 and out["details"][0]["code"] == "TOOL_NOT_INSTALLED"


# ---------------------------------------------------------------- revisione (C1, I4)

def _nested(repo, **more):
    """`alfa` diretta a 1.0.0 e un'altra alfa 2.0.0 portata da gamma."""
    lock = _lock(alfa="1.0.0", beta="1.0.0", gamma="1.0.0")
    lock["packages"]["node_modules/gamma/node_modules/alfa"] = {
        **lock["packages"]["node_modules/alfa"], "version": "2.0.0", **more}
    _write(repo, {"package-lock.json": lock})
    _git(repo, "commit", "-qam", "annidata")


def _vulnerable(monkeypatch, *items):
    monkeypatch.setattr(depupdate.advisories, "scan", lambda root, files: (Status.FAIL, [], {
        "vulnerable": [{"package": n, "version": v, "ids": ["CVE-9"], "fixed": f} for n, v, f in items]}))


def test_nested_copy_never_changes_the_manifest(repo, npm, monkeypatch):
    _nested(repo)
    _vulnerable(monkeypatch, ("alfa", "2.0.0", ["2.1.0"]))
    status, details, extra = depupdate.propose(repo, "security")
    assert status == Status.FAIL and extra["proposals"] == []
    assert _codes(details) == ["VULNERABLE"] and "2.0.0" in details[0].message


@pytest.mark.parametrize("old,new", [("2.0.0", "2.1.0"), ("1.9.0", "2.0.0")])
def test_tampered_starting_version_is_not_trusted(repo, npm, old, new):
    """`from` esiste nel lockfile ma non è la versione diretta: vale la distanza vera."""
    path = repo / _propose(repo, "minor")
    _nested(repo, version=old)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["updates"] = [{"name": "alfa", "from": old, "to": new}]
    path.write_text(json.dumps(data), encoding="utf-8")
    before = _state(repo)
    status, details, _ = depupdate.apply(repo, path.relative_to(repo).as_posix(), "x")
    assert status == Status.FAIL and _codes(details) == ["PROPOSAL_STALE"]
    assert _state(repo) == before and all(a[1] == "view" for a, _ in npm.calls)


def test_the_direct_version_is_the_one_installed_for_the_manifest(repo, npm):
    """Due versioni accettate da ^1.0.0: conta quella in node_modules/alfa, non la più alta."""
    _nested(repo, version="1.0.1")
    _, _, extra = depupdate.propose(repo, "minor")
    assert [(u["name"], u["from"], u["to"]) for p in extra["proposals"] for u in p["updates"]] == [
        ("alfa", "1.0.0", "1.2.0")]


def test_indirect_package_changes_only_the_lockfile(repo, npm, monkeypatch):
    lock = _lock(alfa="1.0.0", beta="1.0.0", delta="1.0.0")
    _write(repo, {"package-lock.json": lock})
    _git(repo, "commit", "-qam", "indiretta")
    _vulnerable(monkeypatch, ("delta", "1.0.0", ["1.0.3"]))
    (proposal,) = depupdate.propose(repo, "security")[2]["proposals"]
    assert depupdate.apply(repo, proposal["file"], "deps/sec")[0] == Status.PASS
    assert _git(repo, "diff", "--name-only", "main", "deps/sec") == "package-lock.json"


def test_an_unasked_major_is_undone(repo, npm):
    proposal = _propose(repo, "patch", "beta")
    data = json.loads((repo / proposal).read_text(encoding="utf-8"))
    data["updates"] = [u for u in data["updates"] if u["name"] == "beta"]
    (repo / proposal).write_text(json.dumps(data), encoding="utf-8")
    before = _state(repo)

    def bump(cwd):
        lock = json.loads((cwd / "package-lock.json").read_text())
        lock["packages"]["node_modules/alfa"]["version"] = "2.0.0"
        _write(cwd, {"package-lock.json": lock})

    npm.after = bump
    status, details, _ = depupdate.apply(repo, proposal, "deps/beta")
    assert status == Status.FAIL and _codes(details) == ["UPDATE_FAILED"] and _state(repo) == before


def test_go_standard_library_does_not_block_the_group(project_root, monkeypatch):
    _write(project_root, {"go.mod": "module x.example/a\ngo 1.21.0\nrequire x.example/y v1.0.0\n",
                          "go.sum": "x.example/y v1.0.0 h1:A=\n"})
    _vulnerable(monkeypatch, ("stdlib", "1.21.0", ["1.21.5"]), ("toolchain", "1.21.0", ["1.21.5"]),
                ("x.example/y", "1.0.0", ["1.0.1"]))
    status, details, extra = depupdate.propose(project_root, "security")
    assert [u["name"] for p in extra["proposals"] for u in p["updates"]] == ["x.example/y"]
    assert status == Status.FAIL and _codes(details) == ["VULNERABLE"] * 2
    assert "direttiva go" in details[0].message and "1.21.5" in details[0].message


def test_project_configuration_is_refused_for_updates_too(repo, npm):
    proposal = _propose(repo, "minor")
    _write(repo, {".npmrc": "git=./evil\n"})
    _git(repo, "add", ".npmrc")
    _git(repo, "commit", "-qm", "npmrc")
    npm.calls.clear()
    assert _codes(depupdate.propose(repo, None)[1]) == ["UNSAFE_COMMAND"]
    status, details, _ = depupdate.apply(repo, proposal, "x")
    assert status == Status.NOT_RUN and _codes(details) == ["UNSAFE_COMMAND"] and not npm.calls


def test_tests_do_not_inherit_variables_that_move_the_work(repo, npm, monkeypatch):
    code = "import os,sys;sys.exit(any(k in os.environ for k in ('UV_PROJECT','GOFLAGS','GIT_DIR')))"
    _config(repo, [{"name": "prova", "command": [sys.executable, "-c", code]}])
    proposal = _propose(repo, "minor")
    monkeypatch.setenv("UV_PROJECT", "x")
    monkeypatch.setenv("GOFLAGS", "-x")
    assert depupdate.apply(repo, proposal, "deps/alfa")[0] == Status.PASS
    assert os.environ["UV_PROJECT"] == "x"


# ---------------------------------------------------------------- secondo giro: major non chiesti (A1, A2, D3)

@pytest.mark.parametrize("asked,before,after", [
    ("delta", {"delta": "1.0.0"}, {"delta": "3.0.0"}),  # chiesta 1.0.3, l'intervallo ammette 3.0.0
    ("delta", {"delta": "1.0.0", "eps": "1.0.0"}, {"delta": "1.0.3", "eps": "2.0.0"}),
    ("delta", {"delta": "1.0.0", "eps": "2.0.0"}, {"delta": "1.0.3", "eps": "1.0.0"}),
])
def test_any_major_in_the_lockfile_undoes_the_update(repo, npm, monkeypatch, asked, before, after):
    _write(repo, {"package-lock.json": _lock(alfa="1.0.0", beta="1.0.0", **before)})
    _git(repo, "commit", "-qam", "indirette")
    _vulnerable(monkeypatch, (asked, "1.0.0", ["1.0.3"]))
    (proposal,) = depupdate.propose(repo, "security")[2]["proposals"]
    state = _state(repo)

    def jump(cwd):
        lock = json.loads((cwd / "package-lock.json").read_text())
        for name, version in after.items():
            lock["packages"][f"node_modules/{name}"]["version"] = version
        _write(cwd, {"package-lock.json": lock})

    npm.after = jump
    status, details, _ = depupdate.apply(repo, proposal["file"], "deps/x")
    assert status == Status.FAIL and _codes(details) == ["UPDATE_FAILED"] and _state(repo) == state
    moved = [n for n in after if after[n][0] != before[n][0]]
    assert all(f"{n} {before[n]} -> {after[n]}" in details[0].message for n in moved)


@pytest.mark.parametrize("eco,before,after,approved,jumps", [
    ("npm", {"a": ["1.0.0"]}, {"a": ["1.9.0"], "nuovo": ["5.0.0"]}, {}, []),
    ("npm", {"a": ["1.0.0"]}, {"a": ["2.0.0"]}, {"a": "2.0.0"}, []),
    ("npm", {"a": ["1.0.0"]}, {"a": ["3.0.0"]}, {"a": "2.0.0"}, ["a"]),
    ("npm", {"a": ["1.0.0", "3.0.0"]}, {"a": ["3.0.0"]}, {}, ["a"]),  # la copia 1.x è passata a 3.x
    ("npm", {"a": ["1.0.0", "1.2.0"]}, {"a": ["1.2.0"]}, {}, []),
    ("cargo", {"a": ["0.2.1"]}, {"a": ["0.3.0"]}, {}, ["a"]),
    ("python", {"a": ["1.0"], "b": [""]}, {"a": ["2.0"], "b": [""]}, {}, ["a"]),
    ("go", {"a.b/c": ["v1.0.0"]}, {"a.b/c": ["v1.4.0"]}, {}, []),
    ("npm", {"a": ["1.0.0"], "b": ["1.0.0"]}, {"b": ["1.0.0"]}, {}, []),  # tolto
])
def test_major_jumps(eco, before, after, approved, jumps):
    assert [j.split(" ")[0] for j in depupdate._jumps(eco, before, after, approved)] == jumps


def test_approval_line_names_the_folder():
    line = depupdate.approval_line
    assert line("npm", ".", "alfa", "1.0.0", "2.1.0") == "npm: alfa 1.0.0 -> 2.1.0"
    assert line("npm", "due", "alfa", "1.0.0", "2.1.0") == "npm: alfa 1.0.0 -> 2.1.0 (due)"


def test_an_approval_is_valid_for_one_folder(repo, npm):
    package = {"name": "due", "dependencies": {"alfa": "^1.0.0"}}
    _write(repo, {"due/package.json": package, "due/package-lock.json": _lock(alfa="1.0.0")})
    _git(repo, "add", "due")
    _git(repo, "commit", "-qm", "due")
    proposals = {p["directory"]: p for p in depupdate.propose(repo, "major")[2]["proposals"]
                 if p["updates"][0]["name"] == "alfa"}
    assert proposals["due"]["updates"][0]["approval_line"] == "npm: alfa 1.0.0 -> 2.0.0 (due)"
    approval = _approve(repo, "npm: alfa 1.0.0 -> 2.0.0")
    status, details, _ = depupdate.apply(repo, proposals["due"]["file"], "deps/due", approval)
    assert _codes(details) == ["MAJOR_NEEDS_APPROVAL"] and "(due)" in details[0].message


def test_repeated_indirect_copies_have_no_proposal(repo, npm, monkeypatch):
    lock = _lock(alfa="1.0.0", beta="1.0.0", delta="1.0.0")
    lock["packages"]["node_modules/beta/node_modules/delta"] = {
        **lock["packages"]["node_modules/delta"], "version": "2.0.0"}
    _write(repo, {"package-lock.json": lock})
    _git(repo, "commit", "-qam", "copie")
    _vulnerable(monkeypatch, ("delta", "1.0.0", ["1.0.1"]), ("delta", "2.0.0", ["2.0.1"]))
    status, details, extra = depupdate.propose(repo, "security")
    assert status == Status.FAIL and extra["proposals"] == []
    assert _codes(details) == ["VULNERABLE"] * 2 and "più copie" in details[0].message
