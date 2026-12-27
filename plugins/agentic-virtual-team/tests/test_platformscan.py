"""`platform-scan.py`: codice legato a un sistema operativo o a un'architettura."""
import time

import pytest

from avt import platformscan
from avt.errors import AvtError

SCRIPT = "skills/platform-porting/scripts/platform-scan.py"
ALL = "windows,linux,macos,arm64"


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


def _scan(root, files, targets=ALL):
    _write(root, files)
    return platformscan.scan(root, "src", targets)


def _found(result):
    return [(d.code, d.where) for d in result[2] if d.code in platformscan.CODES]


def test_portable_code_passes(project_root):
    status, extra, details = _scan(project_root, {
        "src/a.py": "from pathlib import Path\nimport subprocess\nP = Path.home() / 'x'\n"
                    "subprocess.run(['git', 'status'], shell=False)\n",
        "src/b.js": "const p = require('path').join(dir, 'x');\nconst m = /a/.exec(s);\n"})
    assert (status, details) == ("pass", [])
    assert extra["files"] == 2


def test_comments_and_docstrings_are_not_code(project_root):
    result = _scan(project_root, {
        "src/a.py": '"""Legge /etc/passwd."""\n# C:\\Users\\x e os.system\ndef f():\n'
                    '    """Usa /usr/bin/x."""\n    return 1  # /etc/hosts\n',
        "src/b.ts": "// /etc/passwd\n/* C:\\\\Windows\\\\x process.platform */\nexport const a = 1;\n"})
    assert result[0] == "pass" and result[2] == []


@pytest.mark.parametrize("name,line,code", [
    ("a.py", "x = 'C:\\\\Users\\\\marco'", "HARDCODED_PATH"),
    ("a.py", "x = 'D:/dati/x.csv'", "HARDCODED_PATH"),
    ("a.py", r"x = '\\\\server\\quota'", "HARDCODED_PATH"),
    ("a.py", "x = f'/var/log/{n}.log'", "HARDCODED_PATH"),
    ("a.js", "const x = `/etc/app/${n}`;", "HARDCODED_PATH"),
    ("a.js", 'const x = "C:\\\\temp";', "HARDCODED_PATH"),
    ("a.py", "import os; os.system('ls')", "SHELL_SPECIFIC"),
    ("a.py", "from os import popen as p; p('ls')", "SHELL_SPECIFIC"),
    ("a.py", "import subprocess as s; s.run(c, shell=True)", "SHELL_SPECIFIC"),
    ("a.py", "import subprocess as s; s.run(['bash', '-c', c])", "SHELL_SPECIFIC"),
    ("a.js", "const cp = require('child_process'); cp.exec(c);", "SHELL_SPECIFIC"),
    ("a.mjs", "import { execSync } from 'node:child_process';", "SHELL_SPECIFIC"),
    ("a.js", "require('child_process').spawn(c, { shell: true });", "SHELL_SPECIFIC"),
    ("a.js", "const {spawn} = require('child_process'); spawn('cmd.exe', a);", "SHELL_SPECIFIC"),
    ("a.py", "import winreg", "OS_API"),
    ("a.py", "from win32com.client import Dispatch", "OS_API"),
    ("a.py", "import os; os.fork()", "OS_API"),
    ("a.py", "import sys; ok = sys.platform == 'x'", "OS_API"),
    ("a.js", "if (process.platform === 'x') f();", "OS_API"),
    ("a.py", "import platform; platform.machine()", "ARCH_SPECIFIC"),
    ("a.py", "import struct; struct.pack('l', 1)", "ARCH_SPECIFIC"),
    ("a.py", "u = f'app-linux-amd64-{v}'", "ARCH_SPECIFIC"),
    ("a.js", "const a = process.arch;", "ARCH_SPECIFIC"),
    ("a.ts", "import { platform as p } from 'node:os';", "OS_API"),
    ("a.js", "const { arch } = require('os');", "ARCH_SPECIFIC"),
    ("a.js", "f(require('os').platform());", "OS_API"),
    ("a.js", "const { platform } = process;", "OS_API"),
    ("a.py", "import ctypes; ctypes.CDLL(n)", "NATIVE_DEPENDENCY"),
    ("a.js", "const m = require('./build/motore.node');", "NATIVE_DEPENDENCY"),
    ("a.py", "import os; p = os.path.join('/tmp', 'x')", "HARDCODED_PATH"),
    ("a.py", "cfg = '/etc'", "HARDCODED_PATH"),
    ("a.py", "cfg = 'cp x /usr && ls'", "HARDCODED_PATH"),
    ("a.js", "const p = path.join('/tmp', 'x');", "HARDCODED_PATH"),
    ("a.js", "const p = '\\x2ftmp/x';", "HARDCODED_PATH"),
    ("a.js", "const p = 'C:\\u005cdati';", "HARDCODED_PATH"),
    ("a.js", "const p = String.raw`C:\\temp`;", "HARDCODED_PATH"),
    ("a.py", "import multiprocessing as m; m.set_start_method('fork')", "OS_API"),
    ("a.py", "from multiprocessing import get_context; get_context(method='fork')", "OS_API"),
    ("a.py", "from os import *; fork()", "OS_API"),
    ("a.py", "from subprocess import *; run(c, shell=True)", "SHELL_SPECIFIC"),
    ("a.py", "import importlib; importlib.import_module('fcntl')", "OS_API"),
    ("a.py", "m = __import__('winreg')", "OS_API"),
])
def test_occurrence_is_a_warning_to_judge(project_root, name, line, code):
    status, _, details = _scan(project_root, {f"src/{name}": "\n" + line + "\n"})
    assert status == "not_run"
    assert (code, f"src/{name}:2") in _found((0, 0, details))
    assert {d.severity for d in details} == {"warning"}


def test_win32_is_a_system_not_an_architecture(project_root):
    result = _scan(project_root, {"src/a.py": "import sys\nx = sys.platform == 'win32'\n"})
    assert [code for code, _ in _found(result)] == ["OS_API"]


def test_struct_with_explicit_order_is_portable(project_root):
    assert _scan(project_root, {"src/a.py": "import struct\nstruct.pack('<l', 1)\nstruct.unpack('!H', b)\n"})[0] == "pass"


@pytest.mark.parametrize("text", [
    "u = 'https://esempio.test/usr/x'", "u = 'src/etc/x'", "u = '/utenti/1'", "u = 'http://a'",
    "import re; re.compile(x)", "u = '/home'", "u = '/tmpl'", "u = '/etc-x'", "import sys; n = sys.maxsize",
    "import multiprocessing as m; m.set_start_method('spawn')",
    "import re; re.compile(r'(?s:/\\*.*?\\*/)')", "import re; re.compile(r'(?-i:/x)|(?i:\\d+)')"])
def test_not_a_system_path(project_root, text):
    assert _found(_scan(project_root, {"src/a.py": text + "\n"})) == []


@pytest.mark.parametrize("text", ["'scelta b:\\n'", "'x:\\t1'", "`voce a:\\\n`", '"a:\\u0041"'])
def test_escapes_of_javascript_are_not_paths(project_root, text):
    assert _scan(project_root, {"src/a.js": f"const a = {text};\n"})[0] == "pass"


def test_occurrence_valid_on_every_target_is_not_reported(project_root):
    files = {"src/a.py": "import fcntl\nx = '/usr/share/x'\n", "src/run.sh": "ls\n"}
    assert _scan(project_root, files, "linux,macos")[0] == "pass"
    assert len(_found(platformscan.scan(project_root, "src", "linux,windows"))) == 3
    _write(project_root, {"src/a.py": "x = '/proc/self/maps'\n"})
    assert len(_found(platformscan.scan(project_root, "src", "linux,macos"))) == 1


def test_files_that_are_platform_specific_by_themselves(project_root):
    result = _scan(project_root, {"src/a.py": "x = 1\n", "src/avvia.bat": "dir\n", "src/m.dll": b"MZ\x00",
                                  "src/v.s": "nop\n", "src/lib.so.1.2": b"\x7fELF", "src/binding.gyp": "{}"})
    assert set(_found(result)) == {
        ("SHELL_SPECIFIC", "src/avvia.bat"), ("NATIVE_DEPENDENCY", "src/m.dll"), ("ARCH_SPECIFIC", "src/v.s"),
        ("NATIVE_DEPENDENCY", "src/lib.so.1.2"), ("NATIVE_DEPENDENCY", "src/binding.gyp")}


def test_unread_language_is_declared(project_root):
    status, extra, details = _scan(project_root, {"src/a.py": "x = 1\n", "src/m.go": "package m\n", "src/x.vb": "x"})
    assert status == "not_run" and [d.code for d in details] == ["PARSER_MISSING"]
    assert extra["not_read"] == ["src/m.go", "src/x.vb"]


def test_scripts_without_extension_are_declared(project_root):
    status, extra, details = _scan(project_root, {
        "src/a.py": "x = 1\n", "src/avvia": "#!/bin/sh\nls /etc\n", "src/Dockerfile": "FROM x\n", "src/api.Dockerfile": "FROM x\n",
        "src/Dockerfile.dev": "FROM x\n", "src/Makefile": "a:\n", "src/LICENSE": "testo\n", "src/dati.txt": "x\n"})
    assert status == "not_run" and [d.code for d in details] == ["PARSER_MISSING"]
    assert sorted(extra["not_read"]) == ["src/Dockerfile", "src/Dockerfile.dev", "src/Makefile", "src/api.Dockerfile", "src/avvia"]


@pytest.mark.parametrize("name,text", [("a.py", "def (:\n"), ("a.py", b"x = '\xff'\n"),
                                       ("a.jsx", "const a = <p>l'ora</p>; f('/etc/x')\n"), ("a.py", "x\x00=1")])
def test_file_not_read_for_sure(project_root, name, text):
    status, _, details = _scan(project_root, {f"src/{name}": text})
    assert status == "not_run" and "PARSE_ERROR" in [d.code for d in details]


def test_empty_folder_and_single_file(project_root):
    (project_root / "src").mkdir()
    assert platformscan.scan(project_root, "src", ALL)[0] == "not_run"
    _write(project_root, {"src/a.py": "x = 1\n"})
    assert platformscan.scan(project_root, "src/a.py", ALL)[0] == "pass"


@pytest.mark.parametrize("targets", ["", "beos", "windows,,linux", "aws"])
def test_targets_are_a_closed_set(project_root, targets):
    _write(project_root, {"src/a.py": "x = 1\n"})
    with pytest.raises(AvtError) as err:
        platformscan.scan(project_root, "src", targets)
    assert err.value.code == "ARGS_INVALID"


def test_outside_root_and_link(project_root, tmp_path):
    with pytest.raises(AvtError) as err:
        platformscan.scan(project_root, str(tmp_path), ALL)
    assert err.value.code == "INPUT_OUTSIDE_ROOT"
    _write(project_root, {"src/a.py": "x = 1\n", "altro/b.py": "x = '/etc/x'\n"})
    try:
        (project_root / "src/l").symlink_to(project_root / "altro", target_is_directory=True)
    except OSError:
        pytest.skip("collegamenti non permessi")
    status, _, details = platformscan.scan(project_root, "src", ALL)
    assert status == "not_run" and [d.code for d in details] == ["FILE_SKIPPED"]


def test_linear_time_and_secret_not_shown(project_root):
    begin = time.perf_counter()
    status, _, details = _scan(project_root, {
        "src/a.py": "x = '" + "/etc" * 200_000 + "'\n", "src/b.js": "process." * 100_000 + "\n" + "'\n" * 50_000})
    assert time.perf_counter() - begin < 10
    begin = time.perf_counter()
    _scan(project_root, {"src/a.py": "x = [" + "'/etc/x',\n" * 60_000 + "]\n"})
    assert time.perf_counter() - begin < 5
    _write(project_root, {"src/c.py": "u = '/etc/x?password=Segretissima1'\n"})
    assert "Segretissima1" not in str(platformscan.scan(project_root, "src", ALL)[2])


def test_script(project_root, run_script):
    _write(project_root, {"src/a.py": "import winreg\n"})
    code, out = run_script(SCRIPT, "--root", str(project_root), "--path", "src", "--targets", "linux")
    assert code == 3 and out["details"][0]["code"] == "OS_API" and out["found"] == {"OS_API": 1}
    assert run_script(SCRIPT, "--root", str(project_root), "--path", "src", "--targets", "windows")[0] == 0
    assert run_script(SCRIPT, "--root", str(project_root))[1]["details"][0]["code"] == "ARGS_INVALID"
