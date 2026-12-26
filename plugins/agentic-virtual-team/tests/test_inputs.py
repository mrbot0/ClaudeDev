import codecs
import os
import stat
import subprocess
import threading
import time
from pathlib import Path

import pytest

from avt import inputs
from avt.errors import AvtError


def _link_dir(link, target):
    """Collegamento a una cartella: simbolico, o giunzione su Windows; altrimenti skip."""
    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                              capture_output=True)
        if done.returncode == 0:
            return
    pytest.skip("collegamenti non creabili")


def _raises(code, func, *args, **kwargs):
    with pytest.raises(AvtError) as exc:
        func(*args, **kwargs)
    assert exc.value.code == code
    assert exc.value.status == "fail"
    return exc.value


def _resolve(root, arg, kind="file"):
    return inputs.resolve(root, arg, kind=kind, label="Input", missing_code="NOT_THERE")


def test_resolve_relative_and_absolute(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "b.md").write_text("x", encoding="utf-8")
    relative = _resolve(tmp_path, "a/b.md")
    absolute = _resolve(tmp_path, str(tmp_path / "a" / "b.md"))
    assert relative == absolute
    assert relative == (tmp_path, tmp_path / "a" / "b.md")


def test_resolve_outside(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "x.md").write_text("x", encoding="utf-8")
    error = _raises("INPUT_OUTSIDE_ROOT", _resolve, root, "../x.md")
    assert "Input" in error.message and "../x.md" in error.message
    _raises("INPUT_OUTSIDE_ROOT", _resolve, root, str(tmp_path / "x.md"))


def test_resolve_link_segment(tmp_path):
    root = tmp_path / "root"
    real = root / "real"
    real.mkdir(parents=True)
    (real / "f.md").write_text("x", encoding="utf-8")
    _link_dir(root / "link", real)
    _raises("INPUT_UNREADABLE", _resolve, root, "link/f.md")
    _raises("INPUT_UNREADABLE", _resolve, root, str(root / "link" / "f.md"))
    _raises("INPUT_UNREADABLE", _resolve, root, "link", kind="dir")
    assert _resolve(root, "real/f.md") == (root, real / "f.md")


def test_resolve_root_given_through_link(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "f.md").write_text("x", encoding="utf-8")
    _link_dir(tmp_path / "alias", real)
    root, path = _resolve(tmp_path / "alias", str(real / "f.md"))
    assert path.read_text(encoding="utf-8") == "x"
    assert path.relative_to(root).as_posix() == "f.md"
    # un collegamento interno resta rifiutato anche se la radice passa da un altro nome
    inner = real / "inner"
    inner.mkdir()
    (inner / "g.md").write_text("x", encoding="utf-8")
    _link_dir(real / "lin", inner)
    _raises("INPUT_UNREADABLE", _resolve, tmp_path / "alias", str(real / "lin" / "g.md"))
    _raises("INPUT_UNREADABLE", _resolve, real, str(tmp_path / "alias" / "lin" / "g.md"))
    root, path = _resolve(real, str(tmp_path / "alias" / "inner" / "g.md"))
    assert path.relative_to(root).as_posix() == "inner/g.md"


def test_resolve_kinds(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "f.md").write_text("x", encoding="utf-8")
    _raises("NOT_THERE", _resolve, tmp_path, "f.md", kind="dir")
    _raises("NOT_THERE", _resolve, tmp_path, "d", kind="file")  # T2
    _raises("NOT_THERE", _resolve, tmp_path, "missing.md")
    _raises("NOT_THERE", _resolve, tmp_path, "missing", kind="dir")
    assert _resolve(tmp_path, "d", kind="dir") == (tmp_path, tmp_path / "d")


def test_resolve_impossible_names(tmp_path):
    """Un nome che non puo esistere e un file mancante, mai un'eccezione non gestita."""
    (tmp_path / "f.md").write_text("x", encoding="utf-8")
    nul = "a" + chr(0) + "b"
    _raises("NOT_THERE", _resolve, tmp_path, nul)
    _raises("INPUT_OUTSIDE_ROOT", _resolve, tmp_path, "../" + nul)
    _raises("NOT_THERE", _resolve, tmp_path, "f.md/x")
    _raises("NOT_THERE", _resolve, tmp_path, "a*b")


def test_resolve_os_error(tmp_path, monkeypatch):
    (tmp_path / "f.md").write_text("x", encoding="utf-8")

    def denied(path):
        raise PermissionError(13, "negato")

    monkeypatch.setattr(inputs, "is_link", denied)
    _raises("INPUT_UNREADABLE", _resolve, tmp_path, "f.md")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="os.mkfifo assente")
def test_resolve_fifo(tmp_path):
    os.mkfifo(tmp_path / "pipe")
    outcome = {}

    def call():
        try:
            _resolve(tmp_path, "pipe")
        except AvtError as exc:
            outcome["code"] = exc.code

    worker = threading.Thread(target=call, daemon=True)
    started = time.monotonic()
    worker.start()
    worker.join(1)
    assert not worker.is_alive() and time.monotonic() - started < 1
    assert outcome["code"] == "INPUT_UNREADABLE"
    with pytest.raises(AvtError) as exc:
        inputs.read_text(tmp_path, "pipe", label="Input", missing_code="NOT_THERE")
    assert exc.value.code == "INPUT_UNREADABLE"


def test_read_text(tmp_path, monkeypatch):
    (tmp_path / "bom.md").write_bytes(codecs.BOM_UTF8 + b"ciao")
    path, text = inputs.read_text(tmp_path, "bom.md", label="Input", missing_code="NOT_THERE")
    assert (path, text) == (tmp_path / "bom.md", "ciao")

    monkeypatch.setattr(inputs, "MAX_INPUT_BYTES", 8)
    (tmp_path / "big.md").write_bytes(b"x" * 9)
    (tmp_path / "edge.md").write_bytes(b"x" * 8)
    _raises("INPUT_TOO_LARGE", inputs.read_text, tmp_path, "big.md", label="Input",
            missing_code="NOT_THERE")
    assert inputs.read_text(tmp_path, "edge.md", label="Input",
                            missing_code="NOT_THERE")[1] == "x" * 8

    (tmp_path / "bad.md").write_bytes(b"\xff\xfe")
    _raises("INPUT_UNREADABLE", inputs.read_text, tmp_path, "bad.md", label="Input",
            missing_code="NOT_THERE", errors="strict")
    replacement = chr(0xFFFD)
    assert replacement in inputs.read_text(tmp_path, "bad.md", label="Input",
                                           missing_code="NOT_THERE")[1]
    _raises("NOT_THERE", inputs.read_text, tmp_path, "missing.md", label="Input",
            missing_code="NOT_THERE")
    _raises("INPUT_OUTSIDE_ROOT", inputs.read_text, tmp_path, "../x.md", label="Input",
            missing_code="NOT_THERE")


def test_resolve_final_file_symlink(tmp_path):
    (tmp_path / "f.md").write_text("x", encoding="utf-8")
    try:
        (tmp_path / "f-link.md").symlink_to(tmp_path / "f.md")
    except (OSError, NotImplementedError):
        pytest.skip("collegamenti a file non creabili")
    _raises("INPUT_UNREADABLE", _resolve, tmp_path, "f-link.md")


def test_resolve_final_segment_is_checked(tmp_path, monkeypatch):
    """Il segmento finale si controlla come gli altri (portabile, senza creare collegamenti)."""
    (tmp_path / "d").mkdir()
    final = tmp_path / "d" / "f.md"
    final.write_text("x", encoding="utf-8")
    monkeypatch.setattr(inputs, "is_link", lambda path: Path(path) == final)
    _raises("INPUT_UNREADABLE", _resolve, tmp_path, "d/f.md")


def test_resolve_relative_root(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "x.md").write_text("x", encoding="utf-8")
    (root / "f.md").write_text("x", encoding="utf-8")
    monkeypatch.chdir(root)
    _raises("INPUT_OUTSIDE_ROOT", _resolve, Path("."), "../x.md")
    base, path = _resolve(Path("."), "f.md")
    assert path.relative_to(base).as_posix() == "f.md"


def test_resolve_kind_any(tmp_path):
    """T1: file regolare o cartella."""
    (tmp_path / "d").mkdir()
    (tmp_path / "f.md").write_text("x", encoding="utf-8")
    assert _resolve(tmp_path, "d", kind="any") == (tmp_path, tmp_path / "d")
    assert _resolve(tmp_path, "f.md", kind="any") == (tmp_path, tmp_path / "f.md")
    _raises("NOT_THERE", _resolve, tmp_path, "missing", kind="any")
    _raises("INPUT_OUTSIDE_ROOT", _resolve, tmp_path, "../x", kind="any")


def test_resolve_not_regular(tmp_path, monkeypatch):
    """FIFO simulata (anche su Windows): `file` e `any` la rifiutano, per `dir` manca."""
    pipe = tmp_path / "pipe"
    pipe.write_text("x", encoding="utf-8")
    real = os.lstat

    def fake(path, *args, **kwargs):
        info = real(path, *args, **kwargs)
        if Path(path) != pipe:
            return info
        return os.stat_result((stat.S_IFIFO | 0o644,) + tuple(info)[1:])

    monkeypatch.setattr(os, "lstat", fake)
    for kind in ("file", "any"):
        _raises("INPUT_UNREADABLE", _resolve, tmp_path, "pipe", kind=kind)
    _raises("NOT_THERE", _resolve, tmp_path, "pipe", kind="dir")


windows_only = pytest.mark.skipif(os.name != "nt", reason="regole dei percorsi di Windows")


@windows_only
@pytest.mark.parametrize("arg", [
    r"\\host.invalid\share\x.md", "//host.invalid/share/x.md",
    r"\\?\UNC\host.invalid\share\x.md", r"\\.\pipe\x", r"\\?\C:\x.md"])
def test_unc_refused_without_filesystem_access(tmp_path, monkeypatch, arg):
    """Un percorso UNC o di dispositivo si rifiuta prima di toccarlo (niente SMB)."""
    touched = []

    def watch(owner, name):
        real = getattr(owner, name)

        def call(path, *args, **kwargs):
            if str(path).startswith(("\\\\", "//")):
                touched.append((name, str(path)))
                raise AssertionError(f"{name} su un percorso UNC: {path}")
            return real(path, *args, **kwargs)

        monkeypatch.setattr(owner, name, call)

    watch(Path, "resolve")
    watch(os, "stat")
    watch(os, "lstat")
    watch(os.path, "samefile")
    for kind in ("file", "dir", "any"):
        _raises("INPUT_OUTSIDE_ROOT", _resolve, tmp_path, arg, kind=kind)
    assert touched == []


@windows_only
def test_unc_root_accepts_its_own_share(monkeypatch):
    """Radice su una condivisione: stesso drive a meno delle maiuscole, non rifiutato."""
    monkeypatch.setattr(inputs, "is_link", lambda path: False)
    monkeypatch.setattr(os, "lstat", lambda path: os.stat_result((stat.S_IFREG,) + (0,) * 9))
    root = Path(r"\\host.invalid\share\prj")
    assert _resolve(root, r"\\HOST.invalid\Share\prj\a.md")[0] == root


@windows_only
@pytest.mark.parametrize("arg", ["f.md:stream", "f.md::$DATA", "d:x/f.md", "f.md.", "f.md ",
                                 "dir./f.md", "dir /f.md"])
def test_windows_segment_aliases_refused(tmp_path, arg):
    """Flussi alternativi e nomi che Windows accorcia (punto o spazio finale)."""
    (tmp_path / "f.md").write_text("x", encoding="utf-8")
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "f.md").write_text("x", encoding="utf-8")
    _raises("INPUT_UNREADABLE", _resolve, tmp_path, "./" + arg)
    _raises("INPUT_UNREADABLE", _resolve, tmp_path, str(tmp_path) + "/" + arg)


@windows_only
def test_windows_device_name_refused(tmp_path):
    _raises("INPUT_UNREADABLE", _resolve, tmp_path, "NUL")


@pytest.mark.parametrize("replacement", ["file", "missing"])
def test_read_text_swap_between_check_and_open(tmp_path, monkeypatch, replacement):
    """Il file aperto deve essere quello controllato."""
    path, other = tmp_path / "f.md", tmp_path / "other.md"
    path.write_text("buono", encoding="utf-8")
    other.write_text("altro", encoding="utf-8")
    real = os.open
    swapped = []

    def swap(name, flags, *args, **kwargs):
        if Path(name) == path and not swapped:
            swapped.append(True)
            os.replace(path, tmp_path / "old.md")
            if replacement == "file":
                os.replace(other, path)
        return real(name, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap)
    _raises("INPUT_UNREADABLE", inputs.read_text, tmp_path, "f.md", label="Input",
            missing_code="NOT_THERE")
    assert swapped


def test_read_text_is_bounded(tmp_path, monkeypatch):
    """Si chiedono al massimo `MAX_INPUT_BYTES + 1` byte, qualunque sia la dimensione."""
    monkeypatch.setattr(inputs, "MAX_INPUT_BYTES", 8)
    (tmp_path / "big.md").write_bytes(b"x" * 100)
    real, sizes = os.fdopen, []

    class Recorder:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.handle.close()

        def fileno(self):
            return self.handle.fileno()

        def read(self, size=-1):
            sizes.append(size)
            return self.handle.read(size)

    monkeypatch.setattr(os, "fdopen", lambda *a, **k: Recorder(real(*a, **k)))
    _raises("INPUT_TOO_LARGE", inputs.read_text, tmp_path, "big.md", label="Input",
            missing_code="NOT_THERE")
    assert sizes == [9]


def test_read_text_universal_newlines(tmp_path):
    """Come la lettura in modo testo dei chiamanti: CRLF e CR diventano LF."""
    (tmp_path / "crlf.md").write_bytes(b"a\r\nb\rc\n")
    assert inputs.read_text(tmp_path, "crlf.md", label="Input",
                            missing_code="NOT_THERE")[1] == "a\nb\nc\n"


@pytest.mark.parametrize("kind", ["dir", "any"])
def test_resolve_root_itself_through_symlink(tmp_path, monkeypatch, kind):
    """L'argomento e la radice, data attraverso un collegamento simbolico (simulato)."""
    real = os.lstat

    def fake(path, *args, **kwargs):
        info = real(path, *args, **kwargs)
        if Path(path) != tmp_path:
            return info
        return os.stat_result((stat.S_IFLNK | 0o777,) + tuple(info)[1:])

    monkeypatch.setattr(os, "lstat", fake)
    for arg in (".", str(tmp_path)):
        assert _resolve(tmp_path, arg, kind=kind) == (tmp_path, tmp_path)
    _raises("NOT_THERE", _resolve, tmp_path, ".", kind="file")


def test_read_text_closes_descriptor_when_fdopen_fails(tmp_path, monkeypatch):
    (tmp_path / "f.md").write_text("x", encoding="utf-8")
    real, opened = os.open, []

    def spy(*args, **kwargs):
        opened.append(real(*args, **kwargs))
        return opened[-1]

    def broken(*args, **kwargs):
        raise OSError(12, "memoria esaurita")

    monkeypatch.setattr(os, "open", spy)
    monkeypatch.setattr(os, "fdopen", broken)
    _raises("INPUT_UNREADABLE", inputs.read_text, tmp_path, "f.md", label="Input",
            missing_code="NOT_THERE")
    assert len(opened) == 1
    with pytest.raises(OSError):
        os.fstat(opened[0])
