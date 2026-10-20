import os
import sys
import time

import pytest

from avt import tools
from avt.errors import AvtError


def _alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # un processo zombie non e vivo
        with open(f"/proc/{pid}/stat", encoding="ascii") as fh:
            return fh.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


def test_run_missing_tool(tmp_path):
    run = tools.run(["no-such-tool-avt-xyz", "--version"], tmp_path, 30)
    assert run.missing is True and run.returncode is None
    assert run.name == "no-such-tool-avt-xyz"
    assert tools.status_of(run) == "not_run"


def test_run_pass_and_fail(tmp_path):
    ok = tools.run([sys.executable, "-c", "print('ciao')"], tmp_path, 30)
    assert ok.returncode == 0 and ok.stdout.strip() == "ciao" and not ok.truncated
    assert tools.status_of(ok) == "pass" and ok.duration_ms >= 0
    ko = tools.run([sys.executable, "-c",
                    "import sys; sys.stderr.write('male'); sys.exit(3)"], tmp_path, 30)
    assert ko.returncode == 3 and ko.stderr == "male"
    assert tools.status_of(ko) == "fail"


def test_run_uses_cwd_and_env(tmp_path):
    code = "import os; print(os.getcwd()); print(os.environ['AVT_TOOLS_TEST'])"
    run = tools.run([sys.executable, "-c", code], tmp_path, 30, env={"AVT_TOOLS_TEST": "x1"})
    lines = run.stdout.splitlines()
    assert os.path.normcase(lines[0]) == os.path.normcase(str(tmp_path)) and lines[1] == "x1"


def test_run_timeout_kills_tree(tmp_path):
    code = ("import subprocess, sys, time; "
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
            "print(c.pid, flush=True); time.sleep(60)")
    t0 = time.monotonic()
    run = tools.run([sys.executable, "-c", code], tmp_path, 1)
    assert time.monotonic() - t0 < 10
    assert run.timed_out is True and tools.status_of(run) == "error"
    child = int(run.stdout.split()[0])
    deadline = time.monotonic() + 30
    while _alive(child) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(child)


def test_run_output_capped(tmp_path):
    code = ("import sys\n"
            "chunk = b'x' * 65536\n"
            "for _ in range(80): sys.stdout.buffer.write(chunk)\n"
            "sys.stdout.flush()\n")
    t0 = time.monotonic()
    run = tools.run([sys.executable, "-c", code], tmp_path, 60)
    assert time.monotonic() - t0 < 30
    assert run.returncode == 0 and not run.timed_out
    assert run.truncated is True
    assert 0 < len(run.stdout) <= tools.MAX_TOOL_OUTPUT


def test_run_stderr_capped_independently(tmp_path):
    code = ("import sys\n"
            "for _ in range(40): sys.stderr.buffer.write(b'e' * 65536)\n"
            "print('fine')\n")
    run = tools.run([sys.executable, "-c", code], tmp_path, 60)
    assert run.truncated is True and len(run.stderr) <= tools.MAX_TOOL_OUTPUT
    assert run.stdout.strip() == "fine"


def test_run_cmd_metachar(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(tools.subprocess, "Popen",
                        lambda *a, **k: started.append(a) or pytest.fail("avviato"))
    with pytest.raises(AvtError) as exc:
        tools.run(["x.cmd", "a&b"], tmp_path, 30)
    assert exc.value.code == "ARGS_INVALID" and started == []


def test_which(tmp_path):
    assert tools.which("no-such-tool-avt-xyz") is None
    assert tools.which(os.path.basename(sys.executable)) is not None
    project = {"tools": {"mytool": [sys.executable, "-m", "mytool"]}}
    assert tools.which("mytool", project) is not None
    assert tools.which("mytool", {"tools": {"mytool": ["no-such-tool-avt-xyz"]}}) is None


def test_fake_runner(monkeypatch, tmp_path):
    from fakes import FakeRunner
    fake = FakeRunner(monkeypatch).set("mypy", returncode=1, stdout="err")
    run = tools.run(["C:/bin/mypy.exe", "a.py"], tmp_path, 5)
    assert run.returncode == 1 and tools.status_of(run) == "fail"
    assert tools.status_of(tools.run(["ruff"], tmp_path, 5)) == "not_run"
    assert fake.calls[0] == (["C:/bin/mypy.exe", "a.py"], tmp_path)
    assert fake.argvs("mypy") == [["C:/bin/mypy.exe", "a.py"]]
