import sys

import pytest
import yaml
from fakes import FakeRunner

from avt import checks
from avt.errors import AvtError
from avt.result import Status

SCRIPT = "skills/deterministic-checks/scripts/run-checks.py"


def _project(root, level2, extra=None):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True, exist_ok=True)
    data = {"schema_version": 1, "checks": {"level2": level2}}
    data.update(extra or {})
    (cfg / "project.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def _write(root, rel, text="x = 1\n"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return rel


def _rel(argv):
    return [a.replace("\\", "/") for a in argv]


def test_level2_python(project_root, monkeypatch):
    _project(project_root, {"python": ["pytest-module", "mypy"]})
    _write(project_root, "src/a.py")
    _write(project_root, "tests/test_a.py")
    fake = FakeRunner(monkeypatch).set("pytest").set("mypy")
    status, details, results = checks.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.PASS and details == []
    assert _rel(fake.argvs("pytest")[0]) == ["pytest", "tests/test_a.py"]
    assert _rel(fake.argvs("mypy")[0]) == ["mypy", "src/a.py"]
    assert all(cwd == project_root for _, cwd in fake.calls)
    assert [r["tool"] for r in results] == ["pytest-module", "mypy"]
    assert all(r["status"] == "pass" for r in results)

    fake.set("mypy", returncode=1, stdout="src/a.py:1: error: tipo")
    status, details, results = checks.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.FAIL and [d.code for d in details] == ["CHECK_FAILED"]
    assert "tipo" in details[0].message and results[1]["status"] == "fail"

    fake._prepared.pop("mypy")  # mypy assente
    status, details, results = checks.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.NOT_RUN and [d.code for d in details] == ["TOOL_NOT_INSTALLED"]
    assert results[1]["status"] == "not_run"


def test_level2_related_tests_variants(project_root, monkeypatch):
    _project(project_root, {"python": ["pytest-module"]})
    _write(project_root, "pkg/b.py")
    _write(project_root, "pkg/test_b.py")
    _write(project_root, "tests/unit/test_b.py")
    _write(project_root, "tests/test_c.py")
    fake = FakeRunner(monkeypatch).set("pytest")
    status, _, _ = checks.run_level2(project_root, ["pkg/b.py", "tests/test_c.py"], 300)
    assert status == Status.PASS
    argv = _rel(fake.argvs("pytest")[0])
    assert argv[0] == "pytest"
    assert sorted(argv[1:]) == ["pkg/test_b.py", "tests/test_c.py", "tests/unit/test_b.py"]


def test_level2_no_related_tests(project_root, monkeypatch):
    _project(project_root, {"python": ["pytest-module", "mypy"]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mypy")
    status, details, results = checks.run_level2(project_root, ["src/a.py"], 300)
    assert [(d.code, d.severity) for d in details] == [("NO_RELATED_TESTS", "warning")]
    assert fake.argvs("pytest") == [] and status == Status.PASS
    assert [r["tool"] for r in results] == ["mypy"]


def test_level2_custom_cmd(project_root, monkeypatch):
    _project(project_root, {"python": [{"name": "lint2", "cmd": ["mytool", "--strict", "{files}"]}]})
    _write(project_root, "src/a.py")
    _write(project_root, "src/b.py")
    fake = FakeRunner(monkeypatch).set("mytool")
    status, _, results = checks.run_level2(project_root, ["src/a.py", "src/b.py"], 300)
    assert status == Status.PASS and results[0]["tool"] == "lint2"
    assert _rel(fake.argvs("mytool")[0]) == ["mytool", "--strict", "src/a.py", "src/b.py"]


def test_level2_typescript(project_root, monkeypatch):
    _project(project_root, {"typescript": ["tsc", "vitest-module"]})
    _write(project_root, "web/tsconfig.json", "{}")
    _write(project_root, "web/src/x.ts", "export {}\n")
    fake = FakeRunner(monkeypatch).set("tsc").set("vitest")
    status, _, _ = checks.run_level2(project_root, ["web/src/x.ts"], 300)
    assert status == Status.PASS
    assert _rel(fake.argvs("tsc")[0]) == ["tsc", "--noEmit", "-p", "web/tsconfig.json"]
    assert _rel(fake.argvs("vitest")[0]) == ["vitest", "related", "--run", "web/src/x.ts"]


def test_level2_timeout_and_error(project_root, monkeypatch):
    _project(project_root, {"python": ["mypy"]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mypy", returncode=None, timed_out=True)
    status, details, _ = checks.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.ERROR and details[0].code == "TOOL_TIMEOUT"
    fake.set("mypy", returncode=None)  # avvio fallito
    status, details, _ = checks.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.ERROR and details[0].code == "TOOL_ERROR"


def test_level2_config_errors(project_root, monkeypatch):
    FakeRunner(monkeypatch)
    _write(project_root, "src/a.py")
    _project(project_root, {"python": ["pylint-x"]})
    with pytest.raises(AvtError) as exc:
        checks.run_level2(project_root, ["src/a.py"], 300)
    assert exc.value.code == "TOOL_UNKNOWN"
    _project(project_root, {"python": [{"name": "a", "cmd": "mytool"}]})
    with pytest.raises(AvtError) as exc:
        checks.run_level2(project_root, ["src/a.py"], 300)
    assert exc.value.code == "CONFIG_INVALID"


def test_level2_nothing_configured_and_skipped(project_root, monkeypatch, tmp_path):
    FakeRunner(monkeypatch)
    _project(project_root, {"python": ["mypy"]})
    outside = tmp_path / "out.py"
    outside.write_text("x", encoding="utf-8")
    _write(project_root, "n.md", "x")
    status, details, results = checks.run_level2(
        project_root, [str(outside), "missing.py", "n.md"], 300)
    assert status == Status.NOT_RUN and results == []
    assert [d.code for d in details] == ["FILE_SKIPPED", "FILE_SKIPPED", "NO_CHECKS_CONFIGURED"]


def test_timeout_from_env_level_default():
    assert checks.timeout_from_env({}, default=300.0) == 300.0
    assert checks.timeout_from_env({"AVT_CHECK_TIMEOUT_S": "7"}, default=300.0) == 7.0


def test_cli_level2(project_root, run_script):
    ok = [sys.executable, "-c", "import sys; sys.exit(0)", "{files}"]
    _project(project_root, {"python": [{"name": "pyok", "cmd": ok}]})
    _write(project_root, "src/a.py")
    code, out = run_script(SCRIPT, "--root", str(project_root),
                           "run", "--level", "2", "--files", "src/a.py")
    assert code == 0 and out["status"] == "pass"
    assert out["results"][0]["tool"] == "pyok" and out["results"][0]["status"] == "pass"
    code, out = run_script(SCRIPT, "--root", str(project_root), "run", "--level", "2")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "--root", str(project_root), "run", "--level", "3")
    assert code == 3 and out["details"][0]["code"] == "LEVEL_NOT_AVAILABLE"


# --- fix round 1 ---------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["command", "cmd"])
def test_level2_custom_command_key_and_alias(project_root, monkeypatch, key):
    _project(project_root, {"python": [{"name": "lint2", key: ["mytool", "{files}", "--end"]}]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mytool")
    status, _, results = checks.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.PASS and results[0]["tool"] == "lint2"
    assert _rel(fake.argvs("mytool")[0]) == ["mytool", "src/a.py", "--end"]


@pytest.mark.parametrize("entry", [
    {"name": "x", "command": ["mytool"], "cmd": ["mytool"]},
    {"name": "x", "command": ["my\x00tool"]},
    {"name": "x", "command": ["mytool", "{files}", "{files}"]},
])
def test_level2_custom_command_invalid(project_root, monkeypatch, entry):
    FakeRunner(monkeypatch)
    _write(project_root, "src/a.py")
    _project(project_root, {"python": [entry]})
    with pytest.raises(AvtError) as exc:
        checks.run_level2(project_root, ["src/a.py"], 300)
    assert exc.value.code == "CONFIG_INVALID"


def test_level2_declared_tool_command(project_root, monkeypatch):
    _project(project_root, {"python": ["mypy"]}, {"tools": {"mypy": ["python", "-m", "mypy"]}})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("python")
    checks.run_level2(project_root, ["src/a.py"], 300)
    assert _rel(fake.argvs("python")[0]) == ["python", "-m", "mypy", "src/a.py"]


def _many_files(root, count=600):
    return [_write(root, f"src/modulo_con_un_nome_lungo_{i:04d}_" + "q" * 30 + ".py")
            for i in range(count)]


def test_level2_batches_and_aggregates(project_root, monkeypatch):
    from avt import tools
    _project(project_root, {"python": ["mypy"]})
    rels = _many_files(project_root)
    fake = FakeRunner(monkeypatch).set("mypy")
    status, details, results = checks.run_level2(project_root, rels, 300)
    calls = fake.argvs("mypy")
    assert status == Status.PASS and len(calls) > 1 and results[0]["batches"] == len(calls)
    assert sorted(a for argv in calls for a in argv[1:]) == sorted(rels)
    assert len(results) == 1 and results[0]["files_total"] == len(rels)

    seen = []

    def second_fails(argv, cwd, timeout_s, env=None):
        seen.append(argv)
        run = fake(argv, cwd, timeout_s, env)
        if len(seen) == 2:
            run.returncode, run.stdout = 1, "src/x.py:1: error"
        return run
    monkeypatch.setattr(tools, "run", second_fails)
    status, details, results = checks.run_level2(project_root, rels, 300)
    assert status == Status.FAIL and results[0]["status"] == "fail"
    assert [d.code for d in details] == ["CHECK_FAILED"] and "src/x.py" in details[0].message


def test_level2_args_invalid_is_tool_error_and_continues(project_root, monkeypatch):
    from avt import tools
    _project(project_root, {"python": [{"name": "bad", "command": ["bad", "{files}"]}, "mypy"]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mypy")

    def runner(argv, cwd, timeout_s, env=None):
        if argv[0] == "bad":
            raise AvtError("ARGS_INVALID", "Argomento non ammesso per bad.cmd: a&b", status="fail")
        return fake(argv, cwd, timeout_s, env)
    monkeypatch.setattr(tools, "run", runner)
    status, details, results = checks.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.ERROR
    assert [(r["tool"], r["status"]) for r in results] == [("bad", "error"), ("mypy", "pass")]
    assert [d.code for d in details] == ["TOOL_ERROR"] and "a&b" in details[0].message


def test_level2_single_oversized_item_is_tool_error(project_root, monkeypatch):
    from avt import tools
    _project(project_root, {"python": ["mypy"]})
    _write(project_root, "src/" + "a" * 60 + ".py")
    FakeRunner(monkeypatch).set("mypy")
    monkeypatch.setattr(tools, "LINE_LIMIT", 40)
    status, details, results = checks.run_level2(project_root, ["src/" + "a" * 60 + ".py"], 300)
    assert status == Status.ERROR and results[0]["status"] == "error"
    assert details[0].code == "TOOL_ERROR"


def test_level2_launch_error_real_process(project_root):
    # Comando reale troppo lungo per la riga di comando: TOOL_ERROR, mai TOOL_NOT_INSTALLED.
    _project(project_root, {"python": [{"name": "real", "command": [
        sys.executable, "-c", "pass", "z" * 200_000, "{files}"]}]})
    _write(project_root, "src/a.py")
    status, details, results = checks.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.ERROR and results[0]["status"] == "error"
    assert [d.code for d in details] == ["TOOL_ERROR"]
