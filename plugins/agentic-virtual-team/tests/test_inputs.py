import codecs
import os
import subprocess
import threading
import time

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
    # anche il segmento finale: file collegamento, o in mancanza una cartella collegamento
    try:
        (root / "f-link.md").symlink_to(real / "f.md")
        _raises("INPUT_UNREADABLE", _resolve, root, "f-link.md")
    except (OSError, NotImplementedError):
        pass
    _raises("INPUT_UNREADABLE", _resolve, root, "link", kind="dir")
    assert _resolve(root, "real/f.md") == (root, real / "f.md")


def test_resolve_root_given_through_link(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "f.md").write_text("x", encoding="utf-8")
    _link_dir(tmp_path / "alias", real)
    root, path = _resolve(tmp_path / "alias", str(real / "f.md"))
    assert path.read_text(encoding="utf-8") == "x"
    assert path.is_relative_to(root)


def test_resolve_kinds(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "f.md").write_text("x", encoding="utf-8")
    _raises("NOT_THERE", _resolve, tmp_path, "f.md", kind="dir")
    error = _raises("INPUT_UNREADABLE", _resolve, tmp_path, "d", kind="file")
    assert "file regolare" in error.message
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
