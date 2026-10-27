import sys
import time

import pytest
import yaml

from avt.checks import language_of, run_level1, tool_specs
from avt.errors import AvtError
from avt.result import Status


def _project(root, level1):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text(
        yaml.safe_dump({"schema_version": 1, "checks": {"level1": level1}}), encoding="utf-8")


OK = [sys.executable, "-c", "import sys; sys.exit(0)", "{file}"]
KO = [sys.executable, "-c", "import sys; print('E501 riga troppo lunga'); sys.exit(1)", "{file}"]
SLOW = [sys.executable, "-c", "import time; time.sleep(5)", "{file}"]


def _py(root):
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    return str(root / "a.py")


def test_language_of():
    assert language_of("A.PY") == "python" and language_of("x.tsx") == "typescript"
    assert language_of("x.mjs") == "javascript" and language_of("x.md") is None


def test_pass_and_fail(project_root):
    _project(project_root, {"python": [{"name": "ok", "command": OK}, {"name": "ko", "command": KO}]})
    status, details, results = run_level1(project_root, [_py(project_root)])
    assert status == Status.FAIL and [d.code for d in details] == ["CHECK_FAILED"]
    assert "E501" in results[1]["output"] and results[0]["status"] == "pass"


def test_all_pass(project_root):
    _project(project_root, {"python": [{"name": "ok", "command": OK}]})
    status, details, _ = run_level1(project_root, [_py(project_root)])
    assert status == Status.PASS and details == []


def test_missing_tool_is_not_run_never_pass(project_root):
    _project(project_root, {"python": [{"name": "x", "command": ["no-such-tool-xyz", "{file}"]}]})
    status, details, results = run_level1(project_root, [_py(project_root)])
    assert status == Status.NOT_RUN and details[0].code == "TOOL_NOT_INSTALLED"
    assert results[0]["status"] == "not_run"


def test_timeout_is_error(project_root):
    _project(project_root, {"python": [{"name": "slow", "command": SLOW}]})
    path = _py(project_root)
    t0 = time.monotonic()
    status, details, results = run_level1(project_root, [path], timeout_s=0.5)
    assert status == Status.ERROR and details[0].code == "TOOL_TIMEOUT"
    assert results[0]["output"] == "TOOL_TIMEOUT"
    assert time.monotonic() - t0 < 4


def test_no_tools_for_language(project_root):
    _project(project_root, {"python": [{"name": "ok", "command": OK}]})
    (project_root / "n.md").write_text("x", encoding="utf-8")
    status, details, _ = run_level1(project_root, [str(project_root / "n.md")])
    assert status == Status.NOT_RUN and details[0].code == "NO_CHECKS_CONFIGURED"


def test_skipped_files(project_root, tmp_path):
    _project(project_root, {"python": [{"name": "ok", "command": OK}]})
    outside = tmp_path / "out.py"
    outside.write_text("x", encoding="utf-8")
    status, details, _ = run_level1(
        project_root, [str(outside), str(project_root / "missing.py"), _py(project_root)])
    assert status == Status.PASS
    assert [d.code for d in details] == ["FILE_SKIPPED", "FILE_SKIPPED"]
    # M1: come al livello 2: avviso, motivo "non trovato", percorso tagliato
    assert all(d.severity == "warning" for d in details)
    assert "fuori dalla radice" in details[0].message and "non trovato" in details[1].message
    long = "x" * 5000 + ".py"
    _, details, _ = run_level1(project_root, [long])
    assert len(details[0].where) < 1000 and len(details[0].message) < 1200


def test_unknown_tool_name(project_root):
    _project(project_root, {"python": ["pylint-x"]})
    with pytest.raises(AvtError) as exc:
        run_level1(project_root, [_py(project_root)])
    assert exc.value.code == "TOOL_UNKNOWN"


def test_invalid_command(project_root):
    with pytest.raises(AvtError) as exc:
        tool_specs({"checks": {"level1": {"python": [{"name": "a", "command": ["x"]}]}}}, "python")
    assert exc.value.code == "CONFIG_INVALID"


def test_known_tool_specs():
    specs = tool_specs({"checks": {"level1": {"python": ["ruff"]}}}, "python")
    assert specs == [("ruff", ["ruff", "check", "--quiet", "{file}"])]
    assert tool_specs({}, "python") == []


def test_cli_levels(project_root, run_script):
    script = "skills/deterministic-checks/scripts/run-checks.py"
    code, out = run_script(script, "run", "--level", "4")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(script, "run", "--level", "1")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_run_tool_timeout_kills_grandchild(tmp_path):
    from avt.checks import run_tool
    code = ("import subprocess, sys, time; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)']); "
            "time.sleep(10)")
    f = tmp_path / "a.py"
    f.write_text("x", encoding="utf-8")
    t0 = time.monotonic()
    res = run_tool("gc", [sys.executable, "-c", code, "{file}"], f, 0.5)
    assert res["status"] == "error" and res["output"] == "TOOL_TIMEOUT"
    assert time.monotonic() - t0 < 4


def test_total_deadline_shared_by_all_tools(project_root):
    _project(project_root, {"python": [{"name": "s1", "command": SLOW},
                                       {"name": "s2", "command": SLOW}]})
    t0 = time.monotonic()
    status, details, results = run_level1(project_root, [_py(project_root)], timeout_s=1.5)
    assert time.monotonic() - t0 < 2.7  # per-tool timeouts would need >= 3 s
    assert status == Status.ERROR and len(results) == 2
    assert all(r["output"] == "TOOL_TIMEOUT" for r in results)
    assert [d.code for d in details] == ["TOOL_TIMEOUT", "TOOL_TIMEOUT"]


def test_check_timeout_env_default_and_invalid():
    from avt.checks import timeout_from_env
    assert timeout_from_env({}) == 25.0
    assert timeout_from_env({"AVT_CHECK_TIMEOUT_S": "3.5"}) == 3.5
    for bad in ("0", "-1", "nan", "inf", "abc"):
        with pytest.raises(AvtError) as exc:
            timeout_from_env({"AVT_CHECK_TIMEOUT_S": bad})
        assert exc.value.code == "CONFIG_INVALID"
