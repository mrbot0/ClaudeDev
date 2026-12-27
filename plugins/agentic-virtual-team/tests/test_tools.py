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


def _program(folder, name, says):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (f"{name}.cmd" if os.name == "nt" else name)
    path.write_text(f"@echo off\r\necho {says}\r\n" if os.name == "nt" else f"#!/bin/sh\necho {says}\n",
                    encoding="utf-8", newline="")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize("entry", [None, "", ".", "bin"])
def test_plain_name_is_never_taken_from_the_working_folder(tmp_path, monkeypatch, entry):
    """Un `npm.cmd` messo nel progetto non parte al posto di quello installato."""
    project = tmp_path / "progetto"
    for folder in (project, project / "bin"):
        _program(folder, "avt-prova", "PROGETTO")
    monkeypatch.chdir(project)
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)  # Claude Code la imposta
    before = [] if entry is None else [entry]
    monkeypatch.setenv("PATH", os.pathsep.join([*before, os.environ["PATH"]]))
    assert tools.resolve("avt-prova", project) is None
    assert tools.run(["avt-prova"], project, 30).missing
    good = _program(tmp_path / "vero", "avt-prova", "VERO")
    monkeypatch.setenv("PATH", os.pathsep.join([*before, str(good.parent), os.environ["PATH"]]))
    assert os.path.samefile(tools.resolve("avt-prova", project), good)
    assert tools.run(["avt-prova"], project, 30).stdout.strip() == "VERO"
    # un percorso relativo dichiarato resta ammesso
    assert os.path.samefile(tools.resolve("bin/avt-prova", project), project / "bin" / good.name)


@pytest.mark.parametrize("program", [
    "//198.51.100.7/s/x.exe", "\\\\198.51.100.7\\s\\x.exe", "/\\198.51.100.7/s/x.exe", "\\/198.51.100.7\\s/x.exe",
    "\\\\?\\C:\\x.exe", "\\\\.\\pipe\\x", "//?/UNC/198.51.100.7/s/x.exe", "\\??\\UNC\\198.51.100.7\\s\\x.exe"])
def test_network_and_device_paths_never_touch_the_disk(tmp_path, monkeypatch, program):
    """Su Windows il solo cercare `//host/x` manda le credenziali a quel server."""
    touched = []
    with monkeypatch.context() as patch:
        for owner, name in ((tools.shutil, "which"), (os.path, "exists"), (os.path, "isfile"),
                            (os.path, "lexists"), (os.path, "realpath"), (os, "stat"), (os, "lstat"),
                            (os, "access"), (tools.subprocess, "Popen")):
            patch.setattr(owner, name, lambda *a, _name=name, **k: touched.append(_name))
        found, run = tools.resolve(program, tmp_path), tools.run([program], tmp_path, 30)
    assert found is None and run.missing and touched == []


@pytest.mark.skipif(os.name != "nt", reason="regole di Windows")
def test_plain_name_follows_pathext(tmp_path, monkeypatch):
    for name in ("uno", "uno.txt", "uno.cmd", "due.bat"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("PATHEXT", ".EXE;.CMD")
    assert tools.resolve("uno", tmp_path).lower() == str(tmp_path / "uno.cmd").lower()
    assert tools.resolve("uno.CMD", tmp_path).lower() == str(tmp_path / "uno.cmd").lower()
    assert tools.resolve("due", tmp_path) is None and tools.resolve("uno.txt", tmp_path) is None
    monkeypatch.chdir(tmp_path)
    assert tools.resolve(f"{tmp_path.drive}uno", tmp_path) is None  # relativo alla cartella del disco


def test_fake_runner(monkeypatch, tmp_path):
    from fakes import FakeRunner
    fake = FakeRunner(monkeypatch).set("mypy", returncode=1, stdout="err")
    run = tools.run(["C:/bin/mypy.exe", "a.py"], tmp_path, 5)
    assert run.returncode == 1 and tools.status_of(run) == "fail"
    assert tools.status_of(tools.run(["ruff"], tmp_path, 5)) == "not_run"
    assert fake.calls[0] == (["C:/bin/mypy.exe", "a.py"], tmp_path)
    assert fake.argvs("mypy") == [["C:/bin/mypy.exe", "a.py"]]


# --- fix round 1 ---------------------------------------------------------------------------

def _kill_pid(pid: int) -> None:
    import signal
    import subprocess
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=30)
        else:
            os.kill(pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass


def test_launch_error_is_error_not_missing(tmp_path):
    # Riga di comando troppo lunga (WinError 206 / E2BIG): strumento installato, avvio fallito.
    long = tools.run([sys.executable, "-c", "pass", "x" * 200_000], tmp_path, 30)
    assert long.missing is False and long.returncode is None
    assert tools.status_of(long) == "error" and "Avvio non riuscito" in long.stderr
    nul = tools.run([sys.executable, "-c", "pass", "a\x00b"], tmp_path, 30)
    assert nul.missing is False and tools.status_of(nul) == "error"


def test_detached_grandchild_keeps_returncode(tmp_path):
    code = ("import subprocess, sys; "
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
            "stdout=sys.stdout, stderr=sys.stderr); "
            "print(c.pid, flush=True)")
    t0 = time.monotonic()
    run = tools.run([sys.executable, "-c", code], tmp_path, 120)
    elapsed = time.monotonic() - t0
    try:
        assert elapsed < 30
        assert run.returncode == 0 and run.timed_out is False and run.truncated is True
        assert tools.status_of(run) == "pass"
    finally:
        _kill_pid(int(run.stdout.split()[0]))


def test_relative_program_resolved_against_cwd(tmp_path, monkeypatch):
    bindir = tmp_path / "proj" / "bin"
    bindir.mkdir(parents=True)
    if os.name == "nt":
        (bindir / "t.cmd").write_text("@echo ok\r\n", encoding="ascii")
        prog = "bin/t.cmd"
    else:
        script = bindir / "t"
        script.write_text("#!/bin/sh\necho ok\n", encoding="ascii")
        script.chmod(0o755)
        prog = "bin/t"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    run = tools.run([prog], tmp_path / "proj", 30)
    assert run.returncode == 0 and run.stdout.strip() == "ok"
    assert tools.run(["../proj/" + prog], elsewhere, 30).missing is True
    assert tools.resolve("../proj/" + prog, elsewhere) is None
    assert tools.resolve(prog, tmp_path / "proj") is not None


def test_batches():
    import subprocess
    items = [f"src/file_{i:04d}_" + "x" * 80 + ".py" for i in range(400)]
    for launcher, limit in (("C:/n/tsc.CMD", tools.CMD_LINE_LIMIT),
                            ("/usr/bin/tsc", tools.LINE_LIMIT)):
        groups = tools.batches(["tsc", "--x"], items, launcher, ["--end"])
        assert len(groups) > 1
        assert [a for g in groups for a in g[2:-1]] == items
        for g in groups:
            assert g[:2] == ["tsc", "--x"] and g[-1] == "--end"
            assert len(subprocess.list2cmdline([launcher] + g[1:])) < limit
    assert tools.batches(["tsc", "-p", "a"], [], "tsc") == [["tsc", "-p", "a"]]
    with pytest.raises(AvtError) as exc:
        tools.batches(["tsc"], ["y" * 9000], "tsc.cmd")
    assert exc.value.code == "ARGS_INVALID"


def test_declared_command():
    project = {"tools": {"mypy": ["python", "-m", "mypy"]}}
    assert tools.declared_command("mypy", project) == ["python", "-m", "mypy"]
    assert tools.declared_command("mypy", {"tools": {"mypy": "C:/Program Files/my py.cmd"}}) == [
        "C:/Program Files/my py.cmd"]
    assert tools.declared_command("mypy", {"tools": {"mypy": None}}) is None
    for wrong in ("", [], ["mypy", 1], {"cmd": "mypy"}, 3, False):
        with pytest.raises(AvtError) as exc:
            tools.declared_command("mypy", {"tools": {"mypy": wrong}})
        assert exc.value.code == "CONFIG_INVALID"
    assert tools.declared_command("mypy", None) is None
    with pytest.raises(AvtError) as exc:
        tools.declared_command("mypy", {"tools": {"mypy": ["my\x00py"]}})
    assert exc.value.code == "CONFIG_INVALID"


# --- Task 2: correzioni minori del Task 1 ------------------------------------------------------

def test_cmd_line_limit_leaves_room_for_npm_shims():
    # Gli shim npm (.cmd) aggiungono un _prog lungo: 7990 caratteri falliscono con uscita 255.
    assert tools.CMD_LINE_LIMIT == 7000
    import subprocess
    items = [f"src/f_{i:04d}_" + "x" * 60 + ".ts" for i in range(300)]
    for group in tools.batches(["tsc"], items, "C:/n/tsc.cmd"):
        assert len(subprocess.list2cmdline(["C:/n/tsc.cmd"] + group[1:])) <= 7000


def test_batches_without_launcher_uses_resolve(tmp_path, monkeypatch):
    seen = []

    def fake_resolve(program, cwd):
        seen.append((program, cwd))
        return "C:/proj/bin/tool.cmd"
    monkeypatch.setattr(tools, "resolve", fake_resolve)
    monkeypatch.setattr(tools.shutil, "which", lambda *a, **k: None)
    items = ["x" * 100] * 200
    groups = tools.batches(["bin/tool"], items, cwd=tmp_path)
    assert seen == [("bin/tool", tmp_path)]
    import subprocess
    assert len(groups) > 1  # limite dei lanciatori .cmd, non quello generale
    for g in groups:
        line = subprocess.list2cmdline(["C:/proj/bin/tool.cmd"] + g[1:])
        assert len(line) <= tools.CMD_LINE_LIMIT


def test_nul_in_program_is_error_not_missing(tmp_path):
    run = tools.run(["py\x00thon", "-c", "pass"], tmp_path, 30)
    assert run.missing is False and run.returncode is None
    assert tools.status_of(run) == "error" and "NUL" in run.stderr


def test_args_invalid_is_error_at_the_source(tmp_path):
    """S16: ARGS_INVALID e sempre `error`, anche quando nasce in `run` o `batches`."""
    for call in (lambda: tools.run(["x.cmd", "a&b"], tmp_path, 30),
                 lambda: tools.run([], tmp_path, 30),
                 lambda: tools.batches(["tsc"], ["y" * 9000], "tsc.cmd")):
        with pytest.raises(AvtError) as exc:
            call()
        assert exc.value.code == "ARGS_INVALID" and exc.value.status == "error"


@pytest.mark.skipif(os.name != "nt", reason="regola di cmd.exe")
def test_children_never_search_the_current_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    code = "import os; print(os.environ.get('NoDefaultCurrentDirectoryInExePath'))"
    for env in (None, {"X": "1"}):
        assert tools.run([sys.executable, "-c", code], tmp_path, 30, env).stdout.strip() == "1"


def test_a_refused_command_is_shown_without_its_secrets(tmp_path):
    project = {"tools": {"ansible-playbook": ["python", "-m", "x", "-e", "db_password=s3gretissima9"]}}
    with pytest.raises(AvtError) as exc:
        tools.plain_command("ansible-playbook", project, tmp_path)
    assert exc.value.code == "CONFIG_INVALID" and "s3gretissima9" not in str(exc.value) and "db_password" in str(exc.value)
