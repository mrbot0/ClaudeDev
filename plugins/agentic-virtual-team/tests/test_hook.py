import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import plugin_checks as pc

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_ROOT / "skills/deterministic-checks/scripts/run-checks.py"

OK = [sys.executable, "-c", "import sys; sys.exit(0)", "{file}"]
KO = [sys.executable, "-c", "import sys; print('E501 riga troppo lunga'); sys.exit(1)", "{file}"]
SLOW = [sys.executable, "-c", "import time; time.sleep(5)", "{file}"]


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "progetto con spazi"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    return root


def _team(root, command):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump(
        {"schema_version": 1, "checks": {"level1": {"python": [{"name": "t", "command": command}]}}}),
        encoding="utf-8")


def _hook(root, payload, stdin=None, extra_env=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", AVT_PROJECT_ROOT=str(root))
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.update(extra_env or {})
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "run", "--level", "1", "--from-hook"],
        input=stdin if stdin is not None else json.dumps(payload),
        capture_output=True, text=True, encoding="utf-8", env=env)
    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr
    return json.loads(proc.stdout)


def _payload(root, tool="Edit", name="a.py"):
    return {"tool_name": tool, "tool_input": {"file_path": str(root / name)},
            "cwd": str(root), "hook_event_name": "PostToolUse"}


def test_hook_block_on_fail(proj):
    _team(proj, KO)
    out = _hook(proj, _payload(proj))
    assert out["decision"] == "block" and "E501" in out["reason"]


def test_hook_silent_on_pass(proj):
    _team(proj, OK)
    assert _hook(proj, _payload(proj)) == {}


def test_hook_silent_without_team(proj):
    assert _hook(proj, _payload(proj)) == {}


def test_hook_silent_outside_project(proj, tmp_path):
    _team(proj, KO)
    other = tmp_path / "altro"
    other.mkdir()
    (other / "b.py").write_text("x", encoding="utf-8")
    assert _hook(proj, _payload(other, name="b.py")) == {}


def test_hook_silent_on_deleted_file(proj):
    _team(proj, KO)
    (proj / "a.py").unlink()
    assert _hook(proj, _payload(proj)) == {}


def test_hook_silent_on_bad_stdin(proj):
    _team(proj, KO)
    assert _hook(proj, None, stdin="non json") == {}


def test_hook_other_tool_ignored(proj):
    _team(proj, KO)
    assert _hook(proj, _payload(proj, tool="Read")) == {}


def test_hook_error_adds_context(proj):
    _team(proj, SLOW)
    out = _hook(proj, _payload(proj), extra_env={"AVT_CHECK_TIMEOUT_S": "0.5"})
    ctx = out["hookSpecificOutput"]
    assert ctx["hookEventName"] == "PostToolUse" and "TOOL_TIMEOUT" in ctx["additionalContext"]


def test_hook_root_falls_back_to_cwd(proj):
    _team(proj, KO)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("AVT_PROJECT_ROOT", None)
    env.pop("CLAUDE_PROJECT_DIR", None)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "run", "--level", "1", "--from-hook"],
        input=json.dumps(_payload(proj)), capture_output=True, text=True,
        encoding="utf-8", env=env)
    assert json.loads(proc.stdout)["decision"] == "block"


@pytest.mark.skipif(os.name != "nt", reason="percorsi Windows")
def test_hook_windows_path_case(proj):
    _team(proj, KO)
    p = str(proj / "a.py").replace("/", "\\")
    p = p[0].lower() + p[1:]
    payload = _payload(proj)
    payload["tool_input"]["file_path"] = p
    assert _hook(proj, payload)["decision"] == "block"


def test_hooks_json_is_valid():
    assert pc.check_hooks(PLUGIN_ROOT / "hooks" / "hooks.json", PLUGIN_ROOT) == []


def test_hook_total_budget_for_two_slow_tools(proj):
    import time
    cfg = proj / ".team-memory/config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump({"schema_version": 1, "checks": {"level1": {
        "python": [{"name": "s1", "command": SLOW}, {"name": "s2", "command": SLOW}]}}}),
        encoding="utf-8")
    t0 = time.monotonic()
    out = _hook(proj, _payload(proj), extra_env={"AVT_CHECK_TIMEOUT_S": "2"})
    assert time.monotonic() - t0 < 3.7  # per-tool timeouts would need >= 4 s
    assert "TOOL_TIMEOUT" in out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("bad", ["0", "-5", "nan"])
def test_hook_invalid_budget_reports_error_context(proj, bad):
    _team(proj, OK)
    out = _hook(proj, _payload(proj), extra_env={"AVT_CHECK_TIMEOUT_S": bad})
    assert "AVT_CHECK_TIMEOUT_S" in out["hookSpecificOutput"]["additionalContext"]
