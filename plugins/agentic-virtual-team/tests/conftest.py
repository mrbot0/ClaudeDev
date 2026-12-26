import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def project_root(tmp_path, monkeypatch):
    """Empty project folder with the AVT_* environment variables set."""
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setenv("AVT_PROJECT_ROOT", str(root))
    monkeypatch.setenv("AVT_GENERAL_MEMORY", str(tmp_path / "general-memory"))
    monkeypatch.setenv("AVT_NOW", "2026-10-17T10:00:00+02:00")
    return root


@pytest.fixture
def run_script():
    """Return a callable running a plugin script and parsing its JSON stdout."""

    def _run(script_rel, *args, env=None):
        run_env = dict(os.environ)
        for key, value in (env or {}).items():
            if value is None:
                run_env.pop(key, None)
            else:
                run_env[key] = value
        env = run_env
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / script_rel), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(
                f"stdout is not JSON (exit {proc.returncode}).\n"
                f"stdout: {proc.stdout!r}\nstderr: {proc.stderr}") from None
        return proc.returncode, data

    return _run


@pytest.fixture
def local_parameter(project_root):
    """Set a calibrated parameter only in the `local` section, with `local` as the active profile."""

    def _set(name, value):
        from avt.paths import area_path
        (area_path(project_root, "config", create=True) / "project.yaml").write_text(
            "schema_version: 1\nprofile: local\n", encoding="utf-8")
        (area_path(project_root, "calibrazione", create=True) / "parametri.yaml").write_text(
            f"profiles:\n  local:\n    {name}: {{value: {value}}}\n", encoding="utf-8")

    return _set
