import sys

import pytest
import yaml
from fakes import FakeRunner

from avt import checks, checks_target, checks_wave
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
    status, details, results = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.PASS and details == []
    assert _rel(fake.argvs("pytest")[0]) == ["pytest", "tests/test_a.py"]
    assert _rel(fake.argvs("mypy")[0]) == ["mypy", "src/a.py"]
    assert all(cwd == project_root for _, cwd in fake.calls)
    assert [r["tool"] for r in results] == ["pytest-module", "mypy"]
    assert all(r["status"] == "pass" for r in results)

    fake.set("mypy", returncode=1, stdout="src/a.py:1: error: tipo")
    status, details, results = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.FAIL and [d.code for d in details] == ["CHECK_FAILED"]
    assert "tipo" in details[0].message and results[1]["status"] == "fail"

    fake._prepared.pop("mypy")  # mypy assente
    status, details, results = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.NOT_RUN and [d.code for d in details] == ["TOOL_NOT_INSTALLED"]
    assert results[1]["status"] == "not_run"


def test_level2_related_tests_variants(project_root, monkeypatch):
    _project(project_root, {"python": ["pytest-module"]})
    _write(project_root, "pkg/b.py")
    _write(project_root, "pkg/test_b.py")
    _write(project_root, "tests/unit/test_b.py")
    _write(project_root, "tests/test_c.py")
    fake = FakeRunner(monkeypatch).set("pytest")
    status, _, _ = checks_wave.run_level2(project_root, ["pkg/b.py", "tests/test_c.py"], 300)
    assert status == Status.PASS
    argv = _rel(fake.argvs("pytest")[0])
    assert argv[0] == "pytest"
    assert sorted(argv[1:]) == ["pkg/test_b.py", "tests/test_c.py", "tests/unit/test_b.py"]


def test_level2_no_related_tests(project_root, monkeypatch):
    _project(project_root, {"python": ["pytest-module", "mypy"]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mypy")
    status, details, results = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert [(d.code, d.severity) for d in details] == [("NO_RELATED_TESTS", "warning")]
    assert fake.argvs("pytest") == [] and status == Status.PASS
    assert [r["tool"] for r in results] == ["mypy"]


def test_level2_custom_cmd(project_root, monkeypatch):
    _project(project_root, {"python": [{"name": "lint2", "cmd": ["mytool", "--strict", "{files}"]}]})
    _write(project_root, "src/a.py")
    _write(project_root, "src/b.py")
    fake = FakeRunner(monkeypatch).set("mytool")
    status, _, results = checks_wave.run_level2(project_root, ["src/a.py", "src/b.py"], 300)
    assert status == Status.PASS and results[0]["tool"] == "lint2"
    assert _rel(fake.argvs("mytool")[0]) == ["mytool", "--strict", "src/a.py", "src/b.py"]


def test_level2_typescript(project_root, monkeypatch):
    _project(project_root, {"typescript": ["tsc", "vitest-module"]})
    _write(project_root, "web/tsconfig.json", "{}")
    _write(project_root, "web/src/x.ts", "export {}\n")
    fake = FakeRunner(monkeypatch).set("tsc").set("vitest")
    status, _, _ = checks_wave.run_level2(project_root, ["web/src/x.ts"], 300)
    assert status == Status.PASS
    assert _rel(fake.argvs("tsc")[0]) == ["tsc", "--noEmit", "-p", "web/tsconfig.json"]
    assert _rel(fake.argvs("vitest")[0]) == ["vitest", "related", "--run", "web/src/x.ts"]


def test_level2_timeout_and_error(project_root, monkeypatch):
    _project(project_root, {"python": ["mypy"]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mypy", returncode=None, timed_out=True)
    status, details, _ = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.ERROR and details[0].code == "TOOL_TIMEOUT"
    fake.set("mypy", returncode=None)  # avvio fallito
    status, details, _ = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.ERROR and details[0].code == "TOOL_ERROR"


def test_level2_config_errors(project_root, monkeypatch):
    FakeRunner(monkeypatch)
    _write(project_root, "src/a.py")
    _project(project_root, {"python": ["pylint-x"]})
    with pytest.raises(AvtError) as exc:
        checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert exc.value.code == "TOOL_UNKNOWN"
    _project(project_root, {"python": [{"name": "a", "cmd": "mytool"}]})
    with pytest.raises(AvtError) as exc:
        checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert exc.value.code == "CONFIG_INVALID"


def test_level2_nothing_configured_and_skipped(project_root, monkeypatch, tmp_path):
    FakeRunner(monkeypatch)
    _project(project_root, {"python": ["mypy"]})
    outside = tmp_path / "out.py"
    outside.write_text("x", encoding="utf-8")
    _write(project_root, "n.md", "x")
    status, details, results = checks_wave.run_level2(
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


# --- fix round 1 ---------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["command", "cmd"])
def test_level2_custom_command_key_and_alias(project_root, monkeypatch, key):
    _project(project_root, {"python": [{"name": "lint2", key: ["mytool", "{files}", "--end"]}]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mytool")
    status, _, results = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.PASS and results[0]["tool"] == "lint2"
    assert _rel(fake.argvs("mytool")[0]) == ["mytool", "src/a.py", "--end"]


@pytest.mark.parametrize("entry", [
    {"name": "x", "command": ["mytool"], "cmd": ["mytool"]},
    {"name": "x", "command": ["my\x00tool"]},
    {"name": "x", "command": ["mytool", "{files}", "{files}"]},
    {"name": "x", "command": ["{files}", "--strict"]},
])
def test_level2_custom_command_invalid(project_root, monkeypatch, entry):
    FakeRunner(monkeypatch)
    _write(project_root, "src/a.py")
    _project(project_root, {"python": [entry]})
    with pytest.raises(AvtError) as exc:
        checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert exc.value.code == "CONFIG_INVALID"


def test_level2_declared_tool_command(project_root, monkeypatch):
    _project(project_root, {"python": ["mypy"]}, {"tools": {"mypy": ["python", "-m", "mypy"]}})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("python")
    checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert _rel(fake.argvs("python")[0]) == ["python", "-m", "mypy", "src/a.py"]


def _many_files(root, count=600):
    return [_write(root, f"src/modulo_con_un_nome_lungo_{i:04d}_" + "q" * 30 + ".py")
            for i in range(count)]


def test_level2_batches_and_aggregates(project_root, monkeypatch):
    from avt import tools
    _project(project_root, {"python": ["mypy"]})
    rels = _many_files(project_root)
    fake = FakeRunner(monkeypatch).set("mypy")
    status, details, results = checks_wave.run_level2(project_root, rels, 300)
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
    status, details, results = checks_wave.run_level2(project_root, rels, 300)
    assert status == Status.FAIL and results[0]["status"] == "fail"
    assert [d.code for d in details] == ["CHECK_FAILED"] and "src/x.py" in details[0].message


def test_level2_args_invalid_is_tool_error_and_continues(project_root, monkeypatch):
    from avt import tools
    _project(project_root, {"python": [{"name": "bad", "command": ["bad", "{files}"]}, "mypy"]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mypy")

    def runner(argv, cwd, timeout_s, env=None):
        if argv[0] == "bad":
            raise AvtError("ARGS_INVALID", "Argomento non ammesso per bad.cmd: a&b")
        return fake(argv, cwd, timeout_s, env)
    monkeypatch.setattr(tools, "run", runner)
    status, details, results = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.ERROR
    assert [(r["tool"], r["status"]) for r in results] == [("bad", "error"), ("mypy", "pass")]
    assert [d.code for d in details] == ["TOOL_ERROR"] and "a&b" in details[0].message


def test_level2_single_oversized_item_is_tool_error(project_root, monkeypatch):
    from avt import tools
    _project(project_root, {"python": ["mypy"]})
    _write(project_root, "src/" + "a" * 60 + ".py")
    FakeRunner(monkeypatch).set("mypy")
    monkeypatch.setattr(tools, "LINE_LIMIT", 40)
    status, details, results = checks_wave.run_level2(
        project_root, ["src/" + "a" * 60 + ".py"], 300)
    assert status == Status.ERROR and results[0]["status"] == "error"
    assert details[0].code == "TOOL_ERROR"


def test_level2_launch_error_real_process(project_root):
    # Comando reale troppo lungo per la riga di comando: TOOL_ERROR, mai TOOL_NOT_INSTALLED.
    _project(project_root, {"python": [{"name": "real", "command": [
        sys.executable, "-c", "pass", "z" * 200_000, "{files}"]}]})
    _write(project_root, "src/a.py")
    status, details, results = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.ERROR and results[0]["status"] == "error"
    assert [d.code for d in details] == ["TOOL_ERROR"]


def test_level2_fail_then_timeout_keeps_both(project_root, monkeypatch):
    from avt import tools
    _project(project_root, {"python": ["mypy"]})
    rels = _many_files(project_root)
    fake = FakeRunner(monkeypatch).set("mypy")
    seen = []

    def runner(argv, cwd, timeout_s, env=None):
        seen.append(argv)
        run = fake(argv, cwd, timeout_s, env)
        if len(seen) == 1:
            run.returncode, run.stdout = 1, "src/x.py:1: error"
        else:
            run.returncode, run.timed_out = None, True
        return run
    monkeypatch.setattr(tools, "run", runner)
    status, details, results = checks_wave.run_level2(project_root, rels, 300)
    assert status == Status.FAIL and results[0]["status"] == "fail"
    assert [d.code for d in details] == ["CHECK_FAILED", "TOOL_TIMEOUT"]
    assert "non controllat" in details[1].message


# --- Livelli 3 e 4 (Task 2) --------------------------------------------------------------------

GATE = "skills/wave-exit-gate/scripts/wave-gate.py"
WAVE = "---\nschema_version: 1\ntype: wave\nid: W01\nname: base\n---\n\n## Obiettivo\nBase.\n"
ENVS = {"dev": "http://localhost:8000", "staging": "https://staging.example.test",
        "production": "https://app.example.com", "alias": "HTTPS://App.Example.com/"}
ALLOW = ["http://localhost:8000", "https://staging.example.test", "https://app.example.com"]


def _config(root, checks_cfg, extra=None):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True, exist_ok=True)
    data = {"schema_version": 1, "checks": checks_cfg}
    data.update(extra or {})
    (cfg / "project.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def _tools_dir(root, wave="W01"):
    return root / ".team-memory" / "stato" / "wave" / f"{wave}.tools"


def _gate_codes(run_script, root):
    _, out = run_script(GATE, "--root", str(root), "check", "--wave", "W01")
    return [(d["code"], d["where"]) for d in out["details"]]


def test_level3_writes_tool_results(project_root, monkeypatch, run_script):
    import json
    _config(project_root, {"level3": ["pytest"]})
    _write(project_root, "docs/waves/wave-01-base.md", WAVE)
    assert ("REQUIRED_TOOL_NOT_RUN", "pytest") in _gate_codes(run_script, project_root)
    fake = FakeRunner(monkeypatch).set("pytest")
    status, details, results = checks_wave.run_level3(project_root, None, "W01", 600)
    assert status == Status.PASS and details == []
    assert fake.argvs("pytest") == [["pytest"]] and fake.calls[0][1] == project_root
    data = json.loads((_tools_dir(project_root) / "pytest.json").read_text(encoding="utf-8"))
    assert {"tool", "version", "status", "summary", "details", "duration_ms"} <= set(data)
    assert data["tool"] == "pytest" and data["status"] == "pass" and data["wave"] == "W01"
    codes = _gate_codes(run_script, project_root)
    assert ("REQUIRED_TOOL_NOT_RUN", "pytest") not in codes
    assert ("TESTS_FAILING", "pytest") not in codes

    fake.set("pytest", returncode=1, stdout="1 failed")
    status, details, _ = checks_wave.run_level3(project_root, None, "W01", 600)
    assert status == Status.FAIL and [d.code for d in details] == ["CHECK_FAILED"]
    data = json.loads((_tools_dir(project_root) / "pytest.json").read_text(encoding="utf-8"))
    assert data["status"] == "fail" and data["details"][0]["code"] == "CHECK_FAILED"
    assert ("TESTS_FAILING", "pytest") in _gate_codes(run_script, project_root)


def test_level3_without_wave_writes_nothing(project_root, monkeypatch):
    _config(project_root, {"level3": ["pytest"]})
    FakeRunner(monkeypatch).set("pytest")
    status, _, _ = checks_wave.run_level3(project_root, None, None, 600)
    assert status == Status.PASS and not (project_root / ".team-memory" / "stato").exists()


def test_level3_empty(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch)
    for cfg in ({"level3": []}, {}):
        _config(project_root, cfg)
        status, details, results = checks_wave.run_level3(project_root, None, "W01", 600)
        assert status == Status.NOT_RUN and results == [] and fake.calls == []
        assert [d.code for d in details] == ["NO_CHECKS_CONFIGURED"]
        assert not _tools_dir(project_root).exists()


@pytest.mark.parametrize("wave", ["../x", "W1", "W01/../W02", "w01", ""])
def test_level3_wave_invalid(project_root, monkeypatch, wave):
    _config(project_root, {"level3": ["pytest"]})
    fake = FakeRunner(monkeypatch).set("pytest")
    with pytest.raises(AvtError) as exc:
        checks_wave.run_level3(project_root, None, wave, 600)
    assert exc.value.code == "ARGS_INVALID" and fake.calls == []
    assert not (project_root / ".team-memory" / "stato").exists()


def test_level3_known_tools(project_root, monkeypatch):
    import json
    _config(project_root, {"level3": ["pytest", "vitest", "osv-scanner", "semgrep", "gitleaks"]},
            {"tools": {"pytest": ["python", "-m", "pytest"]}})
    fake = FakeRunner(monkeypatch).set("python").set("vitest").set("osv-scanner")
    status, details, results = checks_wave.run_level3(project_root, None, "W01", 600)
    assert fake.argvs("python") == [["python", "-m", "pytest"]]
    assert fake.argvs("vitest") == [["vitest", "run"]]
    assert fake.argvs("osv-scanner") == [["osv-scanner", "--format", "json", "-r", "."]]
    # adattatori (K11): senza --files non parte nulla (i file si controllano prima delle regole)
    assert fake.argvs("semgrep") == [] and fake.argvs("gitleaks") == []
    assert [(r["tool"], r["status"]) for r in results] == [
        ("pytest", "pass"), ("vitest", "pass"), ("osv-scanner", "pass"),
        ("semgrep", "not_run"), ("gitleaks", "not_run")]
    assert [d.code for d in details] == ["NO_FILES", "NO_FILES"]
    assert status == Status.NOT_RUN
    data = json.loads((_tools_dir(project_root) / "semgrep.json").read_text(encoding="utf-8"))
    assert data["status"] == "not_run" and data["details"][0]["code"] == "NO_FILES"
    assert set(checks_wave.LEVEL3_TOOLS) == {"pytest", "vitest", "semgrep", "gitleaks",
                                             "osv-scanner", "openapi-lint"}


def test_level3_tool_missing_and_timeout(project_root, monkeypatch):
    _config(project_root, {"level3": ["pytest", "vitest"]})
    FakeRunner(monkeypatch).set("vitest", returncode=None, timed_out=True)
    status, details, _ = checks_wave.run_level3(project_root, None, "W01", 600)
    assert [d.code for d in details] == ["TOOL_NOT_INSTALLED", "TOOL_TIMEOUT"]
    assert status == Status.ERROR


GOOD_CONTRACT = """openapi: 3.0.3
info: {title: t, version: '1'}
paths:
  /ordini:
    get:
      responses:
        '200':
          description: ok
          content:
            application/json:
              example: {a: 1}
"""


def test_level3_openapi_lint(project_root, monkeypatch):
    _config(project_root, {"level3": ["openapi-lint"]})
    fake = FakeRunner(monkeypatch)
    status, details, results = checks_wave.run_level3(project_root, None, "W01", 600)
    assert status == Status.NOT_RUN and results[0]["status"] == "not_run"
    assert [d.code for d in details] == ["NO_CHECKS_CONFIGURED"]
    contracts = ".team-memory/progetto/contratti/"
    _write(project_root, contracts + "api.yaml", GOOD_CONTRACT)
    _write(project_root, contracts + "eventi.json", '{"$schema": "x", "type": "object"}')
    status, details, results = checks_wave.run_level3(project_root, None, "W01", 600)
    assert status == Status.PASS, details
    assert results[0]["files"] == [contracts + "api.yaml"] and fake.calls == []
    _write(project_root, contracts + "rotto.yaml", "openapi: 3.0.3\ninfo: [\n")
    status, details, results = checks_wave.run_level3(project_root, None, "W01", 600)
    assert status == Status.FAIL and [d.code for d in details] == ["CHECK_FAILED"]
    assert "rotto.yaml" in details[0].message


def test_level3_custom_entries(project_root, monkeypatch):
    _config(project_root, {"level3": [{"name": "e2e", "command": ["mytool", "--all", "{files}"]}]})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("mytool")
    status, _, results = checks_wave.run_level3(project_root, ["src/a.py"], "W01", 600)
    assert status == Status.PASS and results[0]["tool"] == "e2e"
    assert _rel(fake.argvs("mytool")[0]) == ["mytool", "--all", "src/a.py"]
    assert (_tools_dir(project_root) / "e2e.json").is_file()
    status, _, _ = checks_wave.run_level3(project_root, None, "W01", 600)
    assert fake.argvs("mytool")[1] == ["mytool", "--all"]


@pytest.mark.parametrize("level3", [
    ["pylint-x"],
    [{"name": "../x", "command": ["mytool"]}],
    [{"name": "a b", "command": ["mytool"]}],
    ["pytest", {"name": "pytest", "command": ["mytool"]}],
    ["pytest", "pytest"],
    [{"name": "x", "command": ["{files}"]}],
    [{"name": "NUL", "command": ["mytool"]}],
    [{"name": "com1.x", "command": ["mytool"]}],
    "pytest",
])
def test_level3_config_invalid(project_root, monkeypatch, level3):
    _config(project_root, {"level3": level3})
    fake = FakeRunner(monkeypatch).set("pytest").set("mytool")
    with pytest.raises(AvtError) as exc:
        checks_wave.run_level3(project_root, None, "W01", 600)
    assert exc.value.code in ("CONFIG_INVALID", "TOOL_UNKNOWN") and fake.calls == []
    assert not _tools_dir(project_root).exists()


def test_level3_results_dir_link_refused(project_root, monkeypatch, tmp_path):
    _config(project_root, {"level3": ["pytest"]})
    FakeRunner(monkeypatch).set("pytest")
    outside = tmp_path / "fuori"
    outside.mkdir()
    wave_dir = project_root / ".team-memory" / "stato" / "wave"
    wave_dir.mkdir(parents=True)
    try:
        (wave_dir / "W01.tools").symlink_to(outside, target_is_directory=True)
    except OSError:
        import os
        import subprocess
        if os.name != "nt":
            pytest.skip("collegamenti simbolici non disponibili")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(wave_dir / "W01.tools"), str(outside)],
                       check=True, capture_output=True)
    with pytest.raises(AvtError) as exc:
        checks_wave.run_level3(project_root, None, "W01", 600)
    assert exc.value.code == "CONFIG_INVALID" and list(outside.iterdir()) == []


def test_wavegate_reads_custom_entry_names(project_root, monkeypatch):
    from avt import wavegate
    _config(project_root, {"level3": [{"name": "e2e", "command": ["mytool"]}]})
    _write(project_root, "docs/waves/wave-01-base.md", WAVE)
    codes = [(d.code, d.where) for d in wavegate.check(project_root, "W01")]
    assert ("REQUIRED_TOOL_NOT_RUN", "e2e") in codes
    FakeRunner(monkeypatch).set("mytool")
    checks_wave.run_level3(project_root, None, "W01", 600)
    codes = [(d.code, d.where) for d in wavegate.check(project_root, "W01")]
    assert ("REQUIRED_TOOL_NOT_RUN", "e2e") not in codes


def test_level4_target_rules(project_root, monkeypatch):
    _config(project_root, {"level4": ["zap-baseline"]},
            {"environments": ENVS, "dast_allowlist": ALLOW})
    fake = FakeRunner(monkeypatch).set("zap-baseline")
    for target in ("production", "alias"):
        status, details, results = checks_target.run_level4(project_root, target, 600)
        assert status == Status.FAIL and results == [] and fake.calls == []
        assert [d.code for d in details] == ["TARGET_NOT_ALLOWED"]
    status, details, results = checks_target.run_level4(project_root, "staging", 600)
    assert status == Status.PASS and details == []
    argv = fake.argvs("zap-baseline")[0]
    assert argv[:3] == ["zap-baseline.py", "-t", "https://staging.example.test"]
    assert argv[3:] == ["-J", "report.json"]
    with pytest.raises(AvtError) as exc:
        checks_target.run_level4(project_root, "qa", 600)
    assert exc.value.code == "ARGS_INVALID"
    _config(project_root, {"level4": ["zap-baseline"]},
            {"environments": ENVS, "dast_allowlist": ["http://localhost:8000"]})
    fake.calls.clear()
    status, details, _ = checks_target.run_level4(project_root, "staging", 600)
    assert status == Status.FAIL and [d.code for d in details] == ["TARGET_NOT_ALLOWED"]
    assert fake.calls == []
    _config(project_root, {"level4": ["zap-baseline"]}, {"environments": ENVS})
    status, details, _ = checks_target.run_level4(project_root, "dev", 600)
    assert status == Status.FAIL and [d.code for d in details] == ["TARGET_NOT_ALLOWED"]
    assert fake.calls == []


def test_level4_missing_config(project_root, monkeypatch):
    _config(project_root, {"level4": ["k6", "cosign", "syft"]},
            {"environments": ENVS, "dast_allowlist": ALLOW})
    fake = FakeRunner(monkeypatch).set("k6").set("cosign").set("syft")
    status, details, results = checks_target.run_level4(project_root, "staging", 600)
    assert [(r["tool"], r["status"]) for r in results] == [
        ("k6", "not_run"), ("cosign", "not_run"), ("syft", "pass")]
    assert [d.code for d in details] == ["NO_CHECKS_CONFIGURED", "NO_CHECKS_CONFIGURED"]
    assert status == Status.NOT_RUN and fake.argvs("k6") == [] and fake.argvs("cosign") == []
    assert fake.argvs("syft") == [["syft", "dir:.", "-o", "json"]]
    assert set(checks_target.LEVEL4_TOOLS) == {"zap-baseline", "k6", "syft", "cosign"}


def test_level4_configured_tools(project_root, monkeypatch):
    _write(project_root, "perf/load.js", "export default function () {}\n")
    _write(project_root, "dist/a.tgz", "a")
    _write(project_root, "dist/a.tgz.sig", "s")
    _write(project_root, "cosign.pub", "k")
    _config(project_root, {"level4": ["k6", "cosign"], "k6_script": "perf/load.js",
                           "cosign": [{"artifact": "dist/a.tgz", "signature": "dist/a.tgz.sig",
                                       "key": "cosign.pub"}]},
            {"environments": ENVS, "dast_allowlist": ALLOW})
    fake = FakeRunner(monkeypatch).set("k6").set("cosign")
    status, details, _ = checks_target.run_level4(project_root, "staging", 600)
    assert status == Status.PASS, details
    k6 = _rel(fake.argvs("k6")[0])
    assert k6[:3] == ["k6", "run", "--out"] and k6[3].startswith("json=")
    assert k6[4:] == ["perf/load.js"]
    assert _rel(fake.argvs("cosign")[0]) == [
        "cosign", "verify-blob", "--key", "cosign.pub", "--signature", "dist/a.tgz.sig",
        "dist/a.tgz"]


@pytest.mark.parametrize("extra", [
    {"k6_script": "../fuori.js"},
    {"k6_script": "manca.js"},
    {"cosign": [{"artifact": "dist/a.tgz"}]},
    {"cosign": "dist/a.tgz"},
])
def test_level4_bad_tool_config(project_root, monkeypatch, extra):
    _write(project_root, "dist/a.tgz", "a")
    _config(project_root, {"level4": ["k6", "cosign"], **extra},
            {"environments": ENVS, "dast_allowlist": ALLOW})
    fake = FakeRunner(monkeypatch).set("k6").set("cosign")
    with pytest.raises(AvtError) as exc:
        checks_target.run_level4(project_root, "staging", 600)
    assert exc.value.code == "CONFIG_INVALID" and fake.calls == []


def test_level4_empty(project_root, monkeypatch):
    _config(project_root, {"level4": []}, {"environments": ENVS, "dast_allowlist": ALLOW})
    FakeRunner(monkeypatch)
    status, details, results = checks_target.run_level4(project_root, "staging", 600)
    assert status == Status.NOT_RUN and results == []
    assert [d.code for d in details] == ["NO_CHECKS_CONFIGURED"]


def test_cli_levels(project_root, run_script):
    ok = [sys.executable, "-c", "import sys; sys.exit(0)"]
    _config(project_root, {"level3": [{"name": "pyok", "command": ok}],
                           "level4": [{"name": "probe", "command": ok + ["{url}"]}]},
            {"environments": ENVS, "dast_allowlist": ALLOW})
    code, out = run_script(SCRIPT, "--root", str(project_root),
                           "run", "--level", "3", "--wave", "W01")
    assert code == 0 and out["status"] == "pass" and out["results"][0]["tool"] == "pyok"
    assert (_tools_dir(project_root) / "pyok.json").is_file()
    code, out = run_script(SCRIPT, "--root", str(project_root),
                           "run", "--level", "4", "--target", "staging")
    assert code == 0 and out["status"] == "pass" and out["results"][0]["tool"] == "probe"
    code, out = run_script(SCRIPT, "--root", str(project_root),
                           "run", "--level", "4", "--target", "production")
    assert code == 1 and out["details"][0]["code"] == "TARGET_NOT_ALLOWED"
    for args in (["--level", "4"], ["--level", "3", "--wave", "../x"],
                 ["--level", "3", "--target", "staging"],
                 ["--level", "4", "--target", "staging", "--wave", "W01"]):
        code, out = run_script(SCRIPT, "--root", str(project_root), "run", *args)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID", args


def test_level3_interrupted_run_leaves_not_run(project_root, monkeypatch):
    import json
    from avt import tools
    _config(project_root, {"level3": ["pytest", "vitest"]})
    fake = FakeRunner(monkeypatch).set("pytest").set("vitest")
    checks_wave.run_level3(project_root, None, "W01", 600)

    def broken(argv, cwd, timeout_s, env=None):
        if fake.argvs("pytest"):
            raise RuntimeError("interrotto")
        return fake(argv, cwd, timeout_s, env)
    monkeypatch.setattr(tools, "run", broken)
    with pytest.raises(RuntimeError):
        checks_wave.run_level3(project_root, None, "W01", 600)
    for name in ("pytest", "vitest"):
        data = json.loads((_tools_dir(project_root) / f"{name}.json").read_text(encoding="utf-8"))
        assert data["status"] == "not_run" and data["details"][0]["code"] == "RUN_INCOMPLETE"


# --- Fix round 1 (Task 2) ----------------------------------------------------------------------

PROD = "https://app.example.com"


@pytest.mark.parametrize("candidate", [
    "https://app.example.com:443",
    "https://x@app.example.com",
    "https://app.example.com/altro/percorso",
    "https://app.example.com./",
    "http://app.example.com",
    "http://app.example.com:80/",
    "https://app.example.com?x=1",
    "https://APP.example.COM",
    "https://app.example.com\\@evil.test",
    "https://app.example.com:99999",
    "https://[::1",
    "ftp://staging.example.test",
    "https://user:pw@staging.example.test",
])
def test_level4_production_guard_bypasses(project_root, monkeypatch, candidate):
    envs = {"production": PROD, "cand": candidate}
    _config(project_root, {"level4": ["syft"]},
            {"environments": envs, "dast_allowlist": [candidate, PROD]})
    fake = FakeRunner(monkeypatch).set("syft")
    status, details, results = checks_target.run_level4(project_root, "cand", 600)
    assert status == Status.FAIL and results == [] and fake.calls == []
    assert [d.code for d in details] == ["TARGET_NOT_ALLOWED"]


def test_level4_production_guard_idna(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("syft")
    for prod, cand in (("https://bücher.example", "https://xn--bcher-kva.example"),
                       ("https://xn--bcher-kva.example", "https://BÜCHER.example./x")):
        _config(project_root, {"level4": ["syft"]},
                {"environments": {"production": prod, "cand": cand}, "dast_allowlist": [cand]})
        status, details, _ = checks_target.run_level4(project_root, "cand", 600)
        assert status == Status.FAIL and details[0].code == "TARGET_NOT_ALLOWED"
    assert fake.calls == []


@pytest.mark.parametrize("envs", [
    {"production": {"url": PROD}, "staging": "https://staging.example.test"},
    {"production": "non un url", "staging": "https://staging.example.test"},
    {"Production": 42, "staging": "https://staging.example.test"},
    {"Production": "https://staging.example.test:443/", "staging": "https://staging.example.test"},
])
def test_level4_production_entry_unusable_or_recased(project_root, monkeypatch, envs):
    _config(project_root, {"level4": ["syft"]},
            {"environments": envs, "dast_allowlist": ["https://staging.example.test"]})
    fake = FakeRunner(monkeypatch).set("syft")
    status, details, _ = checks_target.run_level4(project_root, "staging", 600)
    assert status == Status.FAIL and details[0].code == "TARGET_NOT_ALLOWED"
    assert fake.calls == []


def test_level4_production_by_name_any_case(project_root, monkeypatch):
    _config(project_root, {"level4": ["syft"]},
            {"environments": {"PRODUCTION": "https://other.example.test"},
             "dast_allowlist": ["https://other.example.test"]})
    fake = FakeRunner(monkeypatch).set("syft")
    status, details, _ = checks_target.run_level4(project_root, "PRODUCTION", 600)
    assert status == Status.FAIL and details[0].code == "TARGET_NOT_ALLOWED"
    assert fake.calls == []


def test_level4_allowlist_by_scheme_host_port(project_root, monkeypatch):
    envs = {"production": PROD, "staging": "https://Staging.example.test./api?v=1",
            "other": "https://staging.example.test:8443"}
    _config(project_root, {"level4": ["syft"]},
            {"environments": envs, "dast_allowlist": ["https://staging.example.test:443/"]})
    fake = FakeRunner(monkeypatch).set("syft")
    status, _, _ = checks_target.run_level4(project_root, "staging", 600)
    assert status == Status.PASS and len(fake.calls) == 1
    status, details, _ = checks_target.run_level4(project_root, "other", 600)
    assert status == Status.FAIL and details[0].code == "TARGET_NOT_ALLOWED"
    assert len(fake.calls) == 1


def test_level4_zap_exit_codes(project_root, monkeypatch):
    _config(project_root, {"level4": ["zap-baseline"]},
            {"environments": ENVS, "dast_allowlist": ALLOW})
    fake = FakeRunner(monkeypatch)
    for rc, status, codes in ((0, Status.PASS, []),
                              (1, Status.FAIL, ["CHECK_FAILED"]),
                              (2, Status.PASS, ["WARNINGS_FOUND"]),
                              (3, Status.ERROR, ["TOOL_ERROR"])):
        fake.set("zap-baseline", returncode=rc, stdout=f"esito {rc}")
        got, details, results = checks_target.run_level4(project_root, "staging", 600)
        assert got == status and [d.code for d in details] == codes, rc
        if rc == 2:
            assert details[0].severity == "warning" and "esito 2" in details[0].message
            assert results[0]["status"] == "pass"


def test_level4_custom_entry_has_no_exit_map(project_root, monkeypatch):
    _config(project_root, {"level4": [{"name": "zap-baseline", "command": ["myzap", "{url}"]}]},
            {"environments": ENVS, "dast_allowlist": ALLOW})
    FakeRunner(monkeypatch).set("myzap", returncode=2)
    status, details, _ = checks_target.run_level4(project_root, "staging", 600)
    assert status == Status.FAIL and [d.code for d in details] == ["CHECK_FAILED"]


def test_level3_osv_exit_codes(project_root, monkeypatch):
    import json
    _config(project_root, {"level3": ["osv-scanner"]})
    fake = FakeRunner(monkeypatch)
    for rc, status, codes in ((0, Status.PASS, []), (1, Status.FAIL, ["CHECK_FAILED"]),
                              (128, Status.NOT_RUN, ["NO_PACKAGE_SOURCES"]),
                              (2, Status.FAIL, ["CHECK_FAILED"])):
        fake.set("osv-scanner", returncode=rc, stdout="x")
        got, details, _ = checks_wave.run_level3(project_root, None, "W01", 600)
        assert got == status and [d.code for d in details] == codes, rc
    data = json.loads((_tools_dir(project_root) / "osv-scanner.json").read_text(encoding="utf-8"))
    assert data["status"] == "fail"
    assert set(checks.EXIT_CODES) == {"zap-baseline", "osv-scanner", "pytest", "mypy", "syft"}


def test_level3_openapi_lint_deadline(project_root, monkeypatch):
    _config(project_root, {"level3": ["openapi-lint"]})
    _write(project_root, ".team-memory/progetto/contratti/api.yaml", GOOD_CONTRACT)
    FakeRunner(monkeypatch)
    status, details, results = checks_wave.run_level3(project_root, None, "W01", 0.0)
    assert status == Status.ERROR and results[0]["output"] == "TOOL_TIMEOUT"
    assert [d.code for d in details] == ["TOOL_TIMEOUT"]


def test_level3_openapi_lint_bounded_and_clipped(project_root, monkeypatch):
    from avt.text import MAX_TEXT_CHARS
    _config(project_root, {"level3": ["openapi-lint"]})
    for i in range(40):
        _write(project_root, f".team-memory/progetto/contratti/c{i:02d}.yaml",
               "openapi: 3.0.3\n" + "x" * 5000 + ": [\n")
    seen = []
    real = checks_wave._trim
    monkeypatch.setattr(checks_wave, "_trim", lambda text: seen.append(text) or real(text))
    FakeRunner(monkeypatch)
    status, _, results = checks_wave.run_level3(project_root, None, None, 600)
    assert status == Status.FAIL
    lines = seen[0].splitlines()
    assert len(lines) <= checks._MAX_LINES
    assert all(len(line) <= 2 * MAX_TEXT_CHARS + 40 for line in lines)


def test_level3_openapi_key_top_level_only(project_root, monkeypatch):
    _config(project_root, {"level3": ["openapi-lint"]})
    base = ".team-memory/progetto/contratti/"
    _write(project_root, base + "schema.yaml", "type: object\nproperties:\n  openapi: {type: string}\n")
    _write(project_root, base + "schema.json",
           '{\n  "type": "object",\n  "properties": {\n    "openapi": {"type": "string"}\n  }\n}')
    FakeRunner(monkeypatch)
    status, details, results = checks_wave.run_level3(project_root, None, None, 600)
    assert status == Status.NOT_RUN and [d.code for d in details] == ["NO_CHECKS_CONFIGURED"]
    _write(project_root, base + "api.json", '{\n  "openapi": "3.0.3"\n}')
    status, _, results = checks_wave.run_level3(project_root, None, None, 600)
    assert results[0]["files"] == [base + "api.json"]


def test_level2_error_then_timeout_reports_timeout(project_root, monkeypatch):
    from avt import tools
    _project(project_root, {"python": ["mypy"]})
    rels = _many_files(project_root)
    fake = FakeRunner(monkeypatch).set("mypy")
    seen = []

    def runner(argv, cwd, timeout_s, env=None):
        seen.append(argv)
        run = fake(argv, cwd, timeout_s, env)
        if len(seen) == 1:
            run.returncode, run.stderr = None, "Avvio non riuscito"
        else:
            run.returncode, run.timed_out = None, True
        return run
    monkeypatch.setattr(tools, "run", runner)
    status, details, results = checks_wave.run_level2(project_root, rels, 300)
    assert status == Status.ERROR and results[0]["timed_out"] is True
    assert [d.code for d in details] == ["TOOL_ERROR", "TOOL_TIMEOUT"]


def test_level4_relative_launcher_resolved_against_root(project_root, monkeypatch):
    from pathlib import Path

    from avt import tools
    _config(project_root, {"level4": ["zap-baseline"]},
            {"environments": ENVS, "dast_allowlist": ALLOW,
             "tools": {"zap-baseline": ["bin/zap-baseline.py"]}})
    seen = []

    def fake_resolve(program, cwd):
        seen.append((program, Path(cwd)))
        return str(Path(cwd) / program) if Path(cwd) == project_root else None
    monkeypatch.setattr(tools, "resolve", fake_resolve)
    fake = FakeRunner(monkeypatch).set("zap-baseline")
    status, _, _ = checks_target.run_level4(project_root, "staging", 600)
    assert status == Status.PASS
    argv, cwd = fake.calls[0]
    assert Path(argv[0]) == project_root / "bin/zap-baseline.py" and cwd != project_root
    assert seen[0] == ("bin/zap-baseline.py", project_root)


@pytest.mark.parametrize("command", [["python", "zap-full-scan.py"], ["zap-baseline.py", "-t", "https://x.it"],
                                     ["zap"]])
def test_level4_zap_command_ends_with_its_script(project_root, monkeypatch, command):
    """Un'opzione in coda cambierebbe bersaglio, un altro script la modalita."""
    _config(project_root, {"level4": ["zap-baseline"]},
            {"environments": ENVS, "dast_allowlist": ALLOW, "tools": {"zap-baseline": command}})
    fake = FakeRunner(monkeypatch)
    with pytest.raises(AvtError) as exc:
        checks_target.run_level4(project_root, "staging", 600)
    assert exc.value.code == "CONFIG_INVALID" and not fake.calls


def test_cli_target_clipped(project_root, run_script):
    long = "p" * 5000
    _config(project_root, {"level4": ["syft"]},
            {"environments": {long: "https://x.example.test"}, "dast_allowlist": []})
    code, out = run_script(SCRIPT, "--root", str(project_root),
                           "run", "--level", "4", "--target", long)
    assert code == 1 and out["details"][0]["code"] == "TARGET_NOT_ALLOWED"
    assert len(out["summary"]) < 400 and len(out["details"][0]["message"]) < 600


def test_level1_uses_overall(project_root, monkeypatch):
    calls = []
    real = checks._overall
    monkeypatch.setattr(checks, "_overall", lambda results: calls.append(results) or real(results))
    cfg = project_root / ".team-memory/config"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump(
        {"schema_version": 1, "checks": {"level1": {"python": [
            {"name": "ok", "command": [sys.executable, "-c", "pass", "{file}"]}]}}}),
        encoding="utf-8")
    _write(project_root, "src/a.py")
    status, _, results = checks.run_level1(project_root, ["src/a.py"], 60)
    assert status == Status.PASS and calls == [results]


# ---------------------------------------------------------------- codici di uscita (R16, I2)
@pytest.mark.parametrize("rc,status,codes", [
    (127, Status.ERROR, ["TOOL_ERROR"]), (129, Status.ERROR, ["TOOL_ERROR"]),
    (255, Status.ERROR, ["TOOL_ERROR"]), (3221225477, Status.ERROR, ["TOOL_ERROR"]),
    (128, Status.NOT_RUN, ["NO_PACKAGE_SOURCES"]), (1, Status.FAIL, ["CHECK_FAILED"])])
def test_level3_osv_crash_codes_are_errors(project_root, monkeypatch, rc, status, codes):
    _config(project_root, {"level3": ["osv-scanner"]})
    FakeRunner(monkeypatch).set("osv-scanner", returncode=rc, stdout="x")
    got, details, _ = checks_wave.run_level3(project_root, None, None, 600)
    assert got == status and [d.code for d in details] == codes


@pytest.mark.parametrize("rc,status,codes", [
    (1, Status.FAIL, ["CHECK_FAILED"]), (2, Status.FAIL, ["CHECK_FAILED"]),
    (3, Status.ERROR, ["TOOL_ERROR"]), (4, Status.ERROR, ["TOOL_ERROR"]),
    (5, Status.NOT_RUN, ["NO_TESTS_COLLECTED"])])
def test_level3_pytest_exit_codes(project_root, monkeypatch, rc, status, codes):
    _config(project_root, {"level3": ["pytest"]})
    FakeRunner(monkeypatch).set("pytest", returncode=rc, stdout="esito")
    got, details, results = checks_wave.run_level3(project_root, None, None, 600)
    assert got == status and [d.code for d in details] == codes
    assert results[0]["status"] == status.value


@pytest.mark.parametrize("rc,status,codes", [
    (1, Status.FAIL, ["CHECK_FAILED"]), (2, Status.FAIL, ["CHECK_FAILED"]),
    (3, Status.ERROR, ["TOOL_ERROR"]), (4, Status.ERROR, ["TOOL_ERROR"]),
    (5, Status.NOT_RUN, ["NO_TESTS_COLLECTED"])])
def test_level2_pytest_module_exit_codes(project_root, monkeypatch, rc, status, codes):
    _project(project_root, {"python": ["pytest-module"]})
    _write(project_root, "src/a.py")
    _write(project_root, "tests/test_a.py")
    FakeRunner(monkeypatch).set("pytest", returncode=rc, stdout="esito")
    got, details, _ = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert got == status and [d.code for d in details] == codes


@pytest.mark.parametrize("rc,status,codes", [
    (1, Status.FAIL, ["CHECK_FAILED"]), (2, Status.ERROR, ["TOOL_ERROR"])])
def test_level2_mypy_exit_codes(project_root, monkeypatch, rc, status, codes):
    _project(project_root, {"python": ["mypy"]})
    _write(project_root, "src/a.py")
    FakeRunner(monkeypatch).set("mypy", returncode=rc, stdout="esito")
    got, details, _ = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert got == status and [d.code for d in details] == codes


def test_level2_custom_entry_has_no_exit_map(project_root, monkeypatch):
    _project(project_root, {"python": [{"name": "mypy", "command": ["mymypy", "{files}"]}]})
    _write(project_root, "src/a.py")
    FakeRunner(monkeypatch).set("mymypy", returncode=2)
    got, details, _ = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert got == Status.FAIL and [d.code for d in details] == ["CHECK_FAILED"]


@pytest.mark.parametrize("rc", [1, 2, 127, -9])
def test_level4_syft_nonzero_is_error(project_root, monkeypatch, rc):
    _config(project_root, {"level4": ["syft"]},
            {"environments": ENVS, "dast_allowlist": ALLOW})
    FakeRunner(monkeypatch).set("syft", returncode=rc, stdout="boom")
    got, details, _ = checks_target.run_level4(project_root, "staging", 600)
    assert got == Status.ERROR and [d.code for d in details] == ["TOOL_ERROR"]


def test_level2_language_without_tools_is_reported(project_root, monkeypatch):
    """I6: un linguaggio con file cambiati ma senza strumenti non si salta in silenzio."""
    _project(project_root, {"python": ["mypy"]})
    _write(project_root, "a.ts", "let x = 1\n")
    _write(project_root, "b.py")
    _write(project_root, "c.tsx", "let y = 1\n")
    fake = FakeRunner(monkeypatch).set("mypy")
    status, details, results = checks_wave.run_level2(project_root, ["a.ts", "b.py", "c.tsx"], 300)
    assert status == Status.PASS and [r["tool"] for r in results] == ["mypy"]
    assert _rel(fake.argvs("mypy")[0]) == ["mypy", "b.py"]
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("NO_CHECKS_CONFIGURED", "warning", "a.ts, c.tsx")]
    assert "typescript" in details[0].message


def test_level2_nothing_configured_single_detail(project_root, monkeypatch):
    FakeRunner(monkeypatch)
    _project(project_root, {"python": ["mypy"]})
    _write(project_root, "a.ts", "let x = 1\n")
    status, details, results = checks_wave.run_level2(project_root, ["a.ts"], 300)
    assert status == Status.NOT_RUN and results == []
    assert [d.code for d in details] == ["NO_CHECKS_CONFIGURED"]


def test_level3_openapi_non_regular_contract_skipped(project_root, monkeypatch):
    """M5: un contratto che non e un file regolare (FIFO) non si apre: FILE_SKIPPED."""
    import os
    import stat as _stat
    _config(project_root, {"level3": ["openapi-lint"]})
    _write(project_root, ".team-memory/progetto/contratti/api.yaml", GOOD_CONTRACT)
    _write(project_root, ".team-memory/progetto/contratti/pipe.yaml", GOOD_CONTRACT)
    _write(project_root, ".team-memory/progetto/contratti/rotto.yaml", GOOD_CONTRACT)
    real = os.lstat

    def fake(path, *a, **k):
        name = os.path.basename(os.fspath(path))
        if name == "rotto.yaml":
            raise PermissionError(13, "negato", os.fspath(path))
        info = real(path, *a, **k)
        if name == "pipe.yaml":
            return os.stat_result((_stat.S_IFIFO | 0o644,) + tuple(info)[1:10], {
                k: getattr(info, k, 0) for k in ('st_file_attributes', 'st_reparse_tag')})
        return info
    monkeypatch.setattr(os, "lstat", fake)
    status, details, results = checks_wave.run_level3(project_root, None, None, 600)
    assert status == Status.ERROR and results[0]["status"] == "error"  # T6
    assert results[0]["files"] == [".team-memory/progetto/contratti/api.yaml"]
    skipped = {d.where: d.message for d in details if d.code == "FILE_SKIPPED"}
    assert "regolare" in skipped[".team-memory/progetto/contratti/pipe.yaml"]
    assert "illeggibile" in skipped[".team-memory/progetto/contratti/rotto.yaml"]


def test_level3_openapi_yaml_file_with_json_text(project_root, monkeypatch):
    """M6: un .yaml scritto in JSON (`{` iniziale) si riconosce come il JSON."""
    import json
    _config(project_root, {"level3": ["openapi-lint"]})
    base = ".team-memory/progetto/contratti/"
    _write(project_root, base + "api.yaml", json.dumps(yaml.safe_load(GOOD_CONTRACT)))
    _write(project_root, base + "schema.yml",
           json.dumps({"type": "object", "properties": {"openapi": {"type": "string"}}}))
    FakeRunner(monkeypatch)
    status, _, results = checks_wave.run_level3(project_root, None, None, 600)
    assert results[0]["files"] == [base + "api.yaml"] and status == Status.PASS


def _wave_result(root, tool="openapi-lint"):
    import json
    return json.loads((_tools_dir(root) / f"{tool}.json").read_text(encoding="utf-8"))


def test_level3_contracts_walk_truncated(project_root, monkeypatch):
    """T4: contratti non visitati non passano il gate: `CONFIG_INVALID`, mai un `pass`."""
    _config(project_root, {"level3": ["openapi-lint"]})
    base = ".team-memory/progetto/contratti/"
    for name in ("a.yaml", "b.yaml", "c.yaml"):
        _write(project_root, base + name, GOOD_CONTRACT)
    status, _, _ = checks_wave.run_level3(project_root, None, "W01", 600)
    assert status == Status.PASS and _wave_result(project_root)["status"] == "pass"
    monkeypatch.setattr(checks_wave, "MAX_WALK_ENTRIES", 2)
    with pytest.raises(AvtError) as exc:
        checks_wave.run_level3(project_root, None, "W01", 600)
    assert exc.value.code == "CONFIG_INVALID" and "2 voci" in exc.value.message
    assert _wave_result(project_root)["status"] == "not_run"  # il pass di prima non resta


def _dir_link(link, target):
    import os
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        try:  # Windows senza privilegi: una giunzione
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        except (ImportError, OSError):
            pytest.skip("collegamenti non disponibili")


@pytest.mark.parametrize("good", [True, False])
@pytest.mark.parametrize("kind", ["link", "unreadable"])
def test_level3_skipped_contract_is_error(project_root, tmp_path, monkeypatch, kind, good):
    """T6: una voce saltata sotto contratti/ -> `error` fino al file per il gate, coi dettagli;
    i contratti leggibili si controllano lo stesso."""
    import os
    _config(project_root, {"level3": ["openapi-lint"]})
    base = ".team-memory/progetto/contratti/"
    (project_root / base).mkdir(parents=True, exist_ok=True)
    if good:
        _write(project_root, base + "api.yaml", GOOD_CONTRACT)
    if kind == "link":
        (tmp_path / "altrove").mkdir()
        _dir_link(project_root / base / "altri", tmp_path / "altrove")
        where = base + "altri"
    else:
        where = _write(project_root, base + "rotto.yaml", GOOD_CONTRACT)
        real = os.lstat

        def fake(path, *a, **k):
            if os.path.basename(os.fspath(path)) == "rotto.yaml":
                raise PermissionError(13, "negato", os.fspath(path))
            return real(path, *a, **k)
        monkeypatch.setattr(os, "lstat", fake)
    linted = []
    real_load = checks_wave.openapi.load
    monkeypatch.setattr(checks_wave.openapi, "load",
                        lambda root, rel: linted.append(rel) or real_load(root, rel))
    status, details, results = checks_wave.run_level3(project_root, None, "W01", 600)
    assert status == Status.ERROR and results[0]["status"] == "error"
    assert linted == results[0]["files"] == ([base + "api.yaml"] if good else [])
    assert [(d.code, d.where) for d in details] == [("FILE_SKIPPED", where), ("TOOL_ERROR", None)]
    saved = _wave_result(project_root)
    assert saved["status"] == "error" and "1 voci" in saved["output"]
    assert [d["code"] for d in saved["details"]] == ["FILE_SKIPPED", "TOOL_ERROR"]


def test_level3_skipped_contract_keeps_lint_problems(project_root, tmp_path):
    """T6: con una voce saltata lo stato e `error`, ma i problemi trovati restano nell'uscita."""
    _config(project_root, {"level3": ["openapi-lint"]})
    base = ".team-memory/progetto/contratti/"
    _write(project_root, base + "api.json", "{")
    (tmp_path / "altrove").mkdir()
    _dir_link(project_root / base / "altri", tmp_path / "altrove")
    status, details, results = checks_wave.run_level3(project_root, None, None, 600)
    assert status == Status.ERROR and results[0]["status"] == "error"
    assert "api.json: CONTRACT_INVALID" in results[0]["output"]
    assert [d.code for d in details] == ["FILE_SKIPPED", "TOOL_ERROR"]


def test_level2_warnings_survive_many_skips(project_root, monkeypatch):
    """Oltre 1.000 voci saltate sotto tests/ non nascondono gli altri avvisi del livello 2."""
    from avt import walk
    _project(project_root, {"python": ["pytest-module"]})
    _write(project_root, "src/a.py")
    _write(project_root, "b.ts", "let x = 1\n")
    for i in range(1100):
        (project_root / "tests" / f"link{i:04}").mkdir(parents=True)
    real = walk.is_link
    monkeypatch.setattr(walk, "is_link", lambda p: p.name.startswith("link") or real(p))
    monkeypatch.setattr(checks_wave, "MAX_WALK_ENTRIES", 1050)
    FakeRunner(monkeypatch)
    _, details, _ = checks_wave.run_level2(project_root, ["src/a.py", "b.ts"], 300)
    assert [d.code for d in details[:4]] == [
        "WALK_TRUNCATED", "NO_RELATED_TESTS", "NO_CHECKS_CONFIGURED", "FILE_SKIPPED"]
    assert details[1].where == "src/a.py"
    assert "nella parte visitata di tests/" in details[1].message
    assert details[-1].code == "DETAILS_TRUNCATED" and len(details) == 1001


def test_level2_test_index_walk_truncated(project_root, monkeypatch):
    """L3: oltre il tetto di voci la ricerca dei test si ferma con un avviso."""
    _project(project_root, {"python": ["pytest-module", "mypy"]})
    _write(project_root, "src/a.py")
    for name in ("test_a.py", "test_b.py", "test_c.py"):
        _write(project_root, f"tests/{name}")
    monkeypatch.setattr(checks_wave, "MAX_WALK_ENTRIES", 2)
    fake = FakeRunner(monkeypatch).set("pytest").set("mypy")
    status, details, results = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.PASS and [r["tool"] for r in results] == ["pytest-module", "mypy"]
    assert _rel(fake.argvs("pytest")[0]) == ["pytest", "tests/test_a.py"]
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("WALK_TRUNCATED", "warning", "tests")]
    assert "oltre 2 voci: visita interrotta" in details[0].message


def test_walk_skips_reported_at_levels_2_and_3(project_root, monkeypatch):
    """L3: i collegamenti sotto tests/ e contratti/ non si seguono e ora si segnalano."""
    import os
    import stat as _stat
    base = ".team-memory/progetto/contratti/"
    _config(project_root, {"level2": {"python": ["pytest-module"]}, "level3": ["openapi-lint"]})
    _write(project_root, "src/a.py")
    _write(project_root, "tests/test_a.py")
    _write(project_root, "tests/unit/test_a.py")
    _write(project_root, base + "api.yaml", GOOD_CONTRACT)
    _write(project_root, base + "link.yaml", GOOD_CONTRACT)
    real = os.lstat

    def fake_lstat(path, *a, **k):
        info = real(path, *a, **k)
        rel = os.fspath(path).replace("\\", "/")
        if rel.endswith(("unit/test_a.py", "link.yaml")):
            return os.stat_result((_stat.S_IFLNK | 0o644,) + tuple(info)[1:10])
        return info
    monkeypatch.setattr(os, "lstat", fake_lstat)
    fake = FakeRunner(monkeypatch).set("pytest")
    status, details, _ = checks_wave.run_level2(project_root, ["src/a.py"], 300)
    assert status == Status.PASS
    assert _rel(fake.argvs("pytest")[0]) == ["pytest", "tests/test_a.py"]
    assert [(d.code, d.where) for d in details] == [("FILE_SKIPPED", "tests/unit/test_a.py")]
    status, details, results = checks_wave.run_level3(project_root, None, None, 600)
    assert status == Status.ERROR and results[0]["files"] == [base + "api.yaml"]  # T6
    assert [(d.code, d.where) for d in details] == [
        ("FILE_SKIPPED", base + "link.yaml"), ("TOOL_ERROR", None)]


# ---------------------------------------------------------------- host canonici (L7, T10)
def _target(root, monkeypatch, production, cand, allow=None):
    """(stato, messaggio, comandi avviati) del livello 4 verso `cand`, ammesso in dast_allowlist."""
    _config(root, {"level4": ["syft"]},
            {"environments": {"production": production, "cand": cand},
             "dast_allowlist": [cand] if allow is None else allow})
    fake = FakeRunner(monkeypatch).set("syft")
    status, details, _ = checks_target.run_level4(root, "cand", 600)
    if status == Status.FAIL:
        assert [d.code for d in details] == ["TARGET_NOT_ALLOWED"]
    return status, details[0].message if details else "", fake.calls


@pytest.mark.parametrize("cand", [
    "http://2130706433/", "http://0x7f.1/", "http://0X7F.1/",
    "http://127.1/", "http://127.0.1/", "http://0x7f000001/", "http://127.0.0.1./",
    "http://127.1./", "http://[::ffff:127.0.0.1]/", "http://[::FFFF:7f00:1]/",
])
def test_target_url_canonical_hosts(project_root, monkeypatch, cand):
    status, message, calls = _target(project_root, monkeypatch, "http://127.0.0.1/", cand)
    assert status == Status.FAIL and "stesso host" in message and calls == []
    # la forma insolita puo stare anche dalla parte di production
    status, message, calls = _target(project_root, monkeypatch, cand, "http://127.0.0.1/")
    assert status == Status.FAIL and "stesso host" in message and calls == []


def test_target_url_canonical_hosts_ipv6(project_root, monkeypatch):
    for prod, cand in (("http://[::1]/", "http://[0:0:0:0:0:0:0:1]/"),
                       ("http://[0:0:0:0:0:0:0:1]/", "http://[::1]:443/"),
                       ("https://[2001:DB8::a]/", "https://[2001:db8:0::000A]/")):
        status, message, calls = _target(project_root, monkeypatch, prod, cand)
        assert status == Status.FAIL and "stesso host" in message and calls == []


@pytest.mark.parametrize("cand,hint", [
    ("http://staging.example.com%2e/", "%"),
    ("http://h%41st/", "%"),
    ("http://[fe80::1%25eth0]/", "zona"),
    ("http://b\u00fccher.example/", "xn--"),
    ("http://\uff11\uff12\uff17.0.0.1/", "ASCII"),
    ("http://127\u30020.0.1/", "ASCII"),
    ("http://256.1.1.1/", "IPv4"),
    ("http://08.1.1.1/", "IPv4"),
    # zero iniziale: ottale per alcuni programmi, decimale per altri
    ("http://0177.0.0.1/", "zeri iniziali"),
    ("http://010.0.0.1/", "zeri iniziali"),
    ("http://127.0.0.01/", "zeri iniziali"),
    ("http://127.0.0.00/", "zeri iniziali"),
    ("http://1.2.3.4.5/", "IPv4"),
    ("http://4294967296/", "IPv4"),
    ("http://127.0.65536/", "IPv4"),
    ("http://127.0x/", "IPv4"),
    ("http://127..1/", "etichetta"),
    ("http://[v1.x]/", None),
    ("http://[::1]x/", None),
])
def test_target_url_canonical_hosts_refused(project_root, monkeypatch, cand, hint):
    status, message, calls = _target(project_root, monkeypatch, "http://127.0.0.1/", cand)
    assert status == Status.FAIL and calls == [] and "stesso host" not in message
    assert "l'URL di cand" in message and "dast_allowlist" not in message
    assert hint is None or hint in message


def test_target_url_canonical_hosts_allowlist(project_root, monkeypatch):
    status, _, calls = _target(project_root, monkeypatch, "http://127.0.0.1/",
                               "http://10.0.0.1:8080", ["http://0x0a.0.0.1:8080"])
    assert status == Status.PASS and len(calls) == 1
    # un host xn-- e un nome la cui ultima etichetta non e un numero restano ammessi
    for cand in ("https://xn--bcher-kva.example/", "http://staging.example.0x7g/"):
        status, _, calls = _target(project_root, monkeypatch, "http://127.0.0.1/", cand)
        assert status == Status.PASS and len(calls) == 1
    # una voce illeggibile non ammette nulla, e il messaggio dice come correggerla
    status, message, calls = _target(project_root, monkeypatch, "http://127.0.0.1/",
                                     "https://xn--bcher-kva.example/",
                                     ["https://b\u00fccher.example/"])
    assert status == Status.FAIL and calls == []
    assert "dast_allowlist" in message and "xn--" in message


def test_target_url_canonical_hosts_production_unreadable(project_root, monkeypatch):
    for prod, hint in (("https://b\u00fccher.example/", "xn--"), ("http://256.1.1.1/", "IPv4"),
                       ("http://010.0.0.1/", "zeri iniziali")):
        status, message, calls = _target(project_root, monkeypatch, prod,
                                         "https://staging.example.test")
        assert status == Status.FAIL and calls == []
        assert "production" in message and hint in message
        assert "impossibile escludere la produzione" in message


def test_target_url_ambiguous_octal_in_allowlist(project_root, monkeypatch):
    for cand in ("http://8.0.0.1/", "http://10.0.0.1/"):
        status, message, calls = _target(project_root, monkeypatch, "http://127.0.0.1/", cand,
                                         ["http://010.0.0.1/"])
        assert status == Status.FAIL and calls == []
        assert "dast_allowlist" in message and "zeri iniziali" in message


@pytest.mark.parametrize("raw,checked", [
    ("http://staging.example.com:8080/app?x=1", "http://staging.example.com:8080/app?x=1"),
    ("https://staging.example.com", "https://staging.example.com"),
    ("https://staging.example.com/?", "https://staging.example.com/?"),
    ("https://staging.example.com?x=%2e#a?b", "https://staging.example.com?x=%2e#a?b"),
    ("http://staging.example.com/a//b/../c#/pagina", "http://staging.example.com/a//b/../c#/pagina"),
    (" HTTPS://Staging.Example.com.:443/App?X=1 ", "https://staging.example.com/App?X=1"),
    ("http://staging.example.com:443/", "http://staging.example.com:443/"),
    ("http://staging.example.com:/a", "http://staging.example.com/a"),
    ("http://0x0a.1:8080/a", "http://10.0.0.1:8080/a"),
    ("http://10.0.0.0/", "http://10.0.0.0/"),
    ("http://[::ffff:10.0.0.1]/a", "http://10.0.0.1/a"),
    ("http://[2001:DB8:0::1]:8080/a", "http://[2001:db8::1]:8080/a"),
    ("https://[2001:db8::1]:443", "https://[2001:db8::1]"),
])
def test_level4_tools_get_the_checked_address(project_root, monkeypatch, raw, checked):
    """Uno strumento non deve rileggere a modo suo un indirizzo scritto in forma insolita."""
    from avt import tools
    _write(project_root, "load.js", "")
    _config(project_root, {"level4": ["zap-baseline", "k6",
                                      {"name": "mio", "command": ["mytool", "{url}"]}],
                           "k6_script": "load.js"},
            {"environments": {"production": "http://127.0.0.1", "cand": raw},
             "dast_allowlist": [raw]})
    fake = FakeRunner().set("zap-baseline").set("k6").set("mytool")
    envs = []

    def runner(argv, cwd, timeout_s, env=None):
        envs.append(env)
        return fake(argv, cwd, timeout_s, env)
    monkeypatch.setattr(tools, "run", runner)
    status, details, _ = checks_target.run_level4(project_root, "cand", 600)
    assert status == Status.PASS, details
    assert fake.argvs("zap-baseline")[0][1:3] == ["-t", checked]
    assert fake.argvs("mytool")[0] == ["mytool", checked]
    assert [e for e in envs if e] == [{"AVT_TARGET_URL": checked}]


# ---------------------------------------------------------------- contratti riconosciuti (T7)
CONTRACTS = ".team-memory/progetto/contratti/"
_NESTED = "type: object\nproperties:\n  openapi: {type: string}\n"


def _lint_only(root, name, data):
    """Livello 3 con il solo openapi-lint e il solo file `name` (byte) in progetto/contratti/."""
    _config(root, {"level3": ["openapi-lint"]})
    path = root / CONTRACTS / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    status, _, results = checks_wave.run_level3(root, None, None, 600)
    return status, results[0]


@pytest.mark.parametrize("text,contract", [
    ("{a: 1}", False),
    ("{a: openapi}", False),
    ('{openapi: 3.0.0, info: {title: t, version: "1"}, paths: {}}', True),
    ('--- {openapi: 3.0.0, info: {title: t, version: "1"}, paths: {}}', True),
    ("# nota\n---\nopenapi: 3.0.3\n", True),
    ("  openapi: 3.0.3\n  info: {title: t, version: '1'}\n", True),
    ("? openapi\n: 3.0.3\n", True),
    ('{"type": "object",\n"openapi": "3.0.3"}', True),
    (_NESTED, False),
    ("testo: |\n  esempio\n  openapi: 3.0.3\n", False),
    ("- openapi\n", False),
])
def test_flow_style_yaml_not_a_contract(project_root, text, contract):
    status, res = _lint_only(project_root, "x.yaml", text.encode("utf-8"))
    assert res["files"] == ([CONTRACTS + "x.yaml"] if contract else [])
    assert (status == Status.NOT_RUN) is (not contract)


def test_flow_style_yaml_invalid_json_stays_a_contract(project_root):
    status, res = _lint_only(project_root, "y.json", b"{bad")
    assert status == Status.FAIL and res["files"] == [CONTRACTS + "y.json"]
    assert "CONTRACT_INVALID" in res["output"]


def test_contract_utf8_bom(project_root):
    data = b"\xef\xbb\xbf" + GOOD_CONTRACT.encode("utf-8")
    status, res = _lint_only(project_root, "x.yaml", data)
    assert status == Status.PASS and res["files"] == [CONTRACTS + "x.yaml"]


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be", "utf-32"])
def test_contract_utf16_is_reported_never_skipped(project_root, encoding):
    """`openapi.load` legge solo UTF-8: il contratto risulta non valido, non assente."""
    status, res = _lint_only(project_root, "x.yaml", GOOD_CONTRACT.encode(encoding))
    assert status == Status.FAIL and res["files"] == [CONTRACTS + "x.yaml"]
    assert "CONTRACT_INVALID" in res["output"]


def test_utf16_yaml_with_nested_key_is_not_a_contract(project_root):
    status, res = _lint_only(project_root, "x.yaml", _NESTED.encode("utf-16"))
    assert status == Status.NOT_RUN and res["files"] == []


@pytest.mark.parametrize("text", [
    "a: [openapi\n",
    "a: 1\n--- \nopenapi: 3.0.3\n",  # due documenti
    "a: " + "[" * 5000 + "openapi",
    'a: !!int ""\nb: openapi\n',  # PyYAML solleva IndexError
    "a: !!timestamp openapi\n",  # PyYAML solleva AttributeError
    "a: !!bool openapi\n",  # PyYAML solleva KeyError
], ids=["sequenza", "documenti", "annidato", "int", "timestamp", "bool"])
def test_unparseable_yaml_with_the_word_is_a_contract(project_root, text):
    status, res = _lint_only(project_root, "x.yaml", text.encode("utf-8"))
    assert status == Status.FAIL and res["files"] == [CONTRACTS + "x.yaml"]
    assert "CONTRACT_INVALID" in res["output"]


def test_unparseable_yaml_without_the_word_is_not_a_contract(project_root):
    status, res = _lint_only(project_root, "x.yaml", b"a: [1\n")
    assert status == Status.NOT_RUN and res["files"] == []


@pytest.mark.parametrize("first,line", [
    ("a0: &a0 [x, x]", "a{0}: &a{0} [{1}]"),
    ("a0: &a0 {k: 1}", "a{0}: &a{0}\n  <<: [{1}]"),  # chiavi di fusione: PyYAML le copia
], ids=["alias", "fusione"])
def test_yaml_alias_bomb_with_the_word_is_a_contract(project_root, first, line):
    import time
    lines = ["# openapi", first]
    for i in range(1, 13):
        lines.append(line.format(i, ", ".join([f"*a{i - 1}"] * 10)))
    start = time.monotonic()
    status, res = _lint_only(project_root, "x.yaml", "\n".join(lines).encode("utf-8"))
    assert time.monotonic() - start < 20
    assert status == Status.FAIL and res["files"] == [CONTRACTS + "x.yaml"]
    assert "INPUT_TOO_LARGE" in res["output"]


def test_contract_recognition_stops_at_the_deadline(project_root, monkeypatch):
    """Il riconoscimento legge i file: anche questo sta nel tempo massimo del livello 3."""
    _config(project_root, {"level3": ["openapi-lint"]})
    for i in range(3):
        _write(project_root, f"{CONTRACTS}s{i}.yaml", _NESTED)

    def no_parse(path):
        raise AssertionError("file letto oltre il tempo")
    monkeypatch.setattr(checks_wave, "_is_openapi", no_parse)
    status, details, results = checks_wave.run_level3(project_root, None, None, 0.0)
    assert status == Status.ERROR and results[0]["output"] == "TOOL_TIMEOUT"
    assert [d.code for d in details] == ["TOOL_TIMEOUT"]


# ---------------------------------------------------------------- processi uccisi da un segnale (L8b)
@pytest.mark.parametrize("tool", sorted(checks.EXIT_CODES))
def test_exit_entry_negative_code(tool):
    from avt.tools import ToolRun
    run = ToolRun(name=tool, argv=[tool], returncode=-9, stdout="", stderr="", timed_out=False,
                  truncated=False, missing=False, duration_ms=0)
    assert checks.exit_entry(checks.EXIT_CODES[tool], run) == ("error", "TOOL_ERROR")
    assert checks.exit_entry(None, run) is None
    assert checks._run_status(run) == "fail"  # senza mappa vale la regola generale


@pytest.mark.parametrize("tool,status,code", [
    ("osv-scanner", Status.ERROR, "TOOL_ERROR"), ("pytest", Status.ERROR, "TOOL_ERROR"),
    ("vitest", Status.FAIL, "CHECK_FAILED")])
def test_level3_negative_code(project_root, monkeypatch, tool, status, code):
    _config(project_root, {"level3": [tool]})
    FakeRunner(monkeypatch).set(tool, returncode=-9)
    got, details, _ = checks_wave.run_level3(project_root, None, None, 600)
    assert got == status and [d.code for d in details] == [code]


# ---------------------------------------------------------------- chiave `openapi` con escape YAML
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
@pytest.mark.parametrize("key", [r'"open\x61pi"', r'"\u006fpenapi"', '"open\\\n  api"'],
                         ids=["x61", "u006f", "a-capo"])
def test_escaped_openapi_key_is_a_contract(project_root, key, encoding):
    # `? chiave`: solo una chiave esplicita puo andare a capo
    text = "? " + key + "\n: 3.0.3\ninfo: {title: t, version: '1'}\npaths: {}\n"
    assert "openapi" not in text and yaml.safe_load(text)["openapi"] == "3.0.3"
    _, res = _lint_only(project_root, "x.yaml", text.encode(encoding))
    assert res["files"] == [CONTRACTS + "x.yaml"]


@pytest.mark.parametrize("text", [
    'pattern: "\\\\d+"\n', "percorso: C:\\dati\n", 'a: {"open\\x61pi": 1}\n'])
def test_yaml_with_a_backslash_is_not_a_contract(project_root, text):
    status, res = _lint_only(project_root, "x.yaml", text.encode("utf-8"))
    assert status == Status.NOT_RUN and res["files"] == []


def test_unparseable_yaml_with_a_backslash_is_a_contract(project_root):
    status, res = _lint_only(project_root, "x.yaml", b'"open\\x61pi": [1\n')
    assert status == Status.FAIL and res["files"] == [CONTRACTS + "x.yaml"]
    assert "CONTRACT_INVALID" in res["output"]


@pytest.mark.parametrize("first,line", [
    ("a0: &a0 [x, x]", "a{0}: &a{0} [{1}]"),
    ("a0: &a0 {k: 1}", "a{0}: &a{0}\n  <<: [{1}]"),
], ids=["alias", "fusione"])
def test_yaml_alias_bomb_with_a_backslash_is_bounded(project_root, first, line):
    import time
    lines = ["# \\", first]
    for i in range(1, 13):
        lines.append(line.format(i, ", ".join([f"*a{i - 1}"] * 10)))
    start = time.monotonic()
    status, res = _lint_only(project_root, "x.yaml", "\n".join(lines).encode("utf-8"))
    assert time.monotonic() - start < 20
    assert status == Status.FAIL and "INPUT_TOO_LARGE" in res["output"]


def test_oversized_yaml_with_a_backslash_is_not_parsed(project_root, monkeypatch):
    def no_parse(data):
        raise AssertionError("file oltre il tetto letto come YAML")
    monkeypatch.setattr(checks_wave.openapi, "parse", no_parse)
    data = b"# \\" + b"x" * checks_wave.MAX_INPUT_BYTES
    status, res = _lint_only(project_root, "x.yaml", data)
    assert status == Status.FAIL and "INPUT_TOO_LARGE" in res["output"]


def test_level3_overflowing_yaml_does_not_stop_the_level(project_root, monkeypatch):
    """Un valore fuori scala nel YAML da `fail` a `openapi-lint`; lo strumento dopo gira."""
    _config(project_root, {"level3": ["openapi-lint", "pytest"]})
    _write(project_root, ".team-memory/progetto/contratti/x.yaml", 'note: "\\UFFFFFFFF"\n')
    FakeRunner(monkeypatch).set("pytest")
    status, _, results = checks_wave.run_level3(project_root, None, "W01", 600)
    assert status == Status.FAIL
    assert [(r["tool"], r["status"]) for r in results] == [
        ("openapi-lint", "fail"), ("pytest", "pass")]


@pytest.mark.parametrize("host", ["10.0.0.1;x", "10.0.0.1,x", "10.0.0.1&x", '"10.0.0.1"',
                                  "<10.0.0.1>", "a!b.example"])
def test_endpoint_refuses_odd_host_characters(host):
    endpoint, hint = checks_target._read_endpoint(f"http://{host}/")
    assert endpoint is None and "lettere, cifre" in hint


@pytest.mark.parametrize("host", ["my_host", "a-b.example", "xn--bcher-kva.example", "10.0.0.2"])
def test_endpoint_keeps_ordinary_hosts(host):
    assert checks_target._read_endpoint(f"http://{host}/")[0] == ("http", host, 80)
