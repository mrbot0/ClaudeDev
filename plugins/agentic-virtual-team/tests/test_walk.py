"""avt.walk: una sola visita di cartelle, limitata e senza seguire collegamenti."""
import os
import stat

import pytest

from avt.walk import bounded_walk


def _touch(root, *rels):
    for rel in rels:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")


def _rels(root, found):
    return [path.relative_to(root).as_posix() for path, _ in found]


def _js(name):
    return name.endswith(".js")


def _walk(root, base, skipped, max_entries=100, **kwargs):
    return bounded_walk(root, base, accept=_js, max_entries=max_entries, skipped=skipped,
                        **kwargs)


def _dir_link(link, target):
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        try:  # Windows senza privilegi: una giunzione
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        except (ImportError, OSError):
            pytest.skip("collegamenti non disponibili")


def _fake_mode(monkeypatch, name, mode):
    """`os.lstat` vede il file `name` con il tipo `mode`."""
    real = os.lstat

    def fake(path, *args, **kwargs):
        info = real(path, *args, **kwargs)
        if os.path.basename(os.fspath(path)) == name:
            return os.stat_result((mode | 0o644,) + tuple(info)[1:10], {
                k: getattr(info, k, 0) for k in ("st_file_attributes", "st_reparse_tag")})
        return info
    monkeypatch.setattr(os, "lstat", fake)


def test_walk_accepts_and_orders(tmp_path):
    _touch(tmp_path, "d/b.js", "d/a.js", "d/c.txt", "d/z/1.js", "d/m/2.js", "fuori.js")
    skipped = []
    found, truncated = _walk(tmp_path, tmp_path / "d", skipped)
    assert _rels(tmp_path, found) == ["d/a.js", "d/b.js", "d/m/2.js", "d/z/1.js"]
    assert all(info.st_size == 1 for _, info in found)
    assert truncated is False and skipped == []


def test_walk_links_skipped(tmp_path, monkeypatch):
    _touch(tmp_path, "altrove/x.js", "d/a.js", "d/link.js")
    _dir_link(tmp_path / "d" / "cartella", tmp_path / "altrove")
    _fake_mode(monkeypatch, "link.js", stat.S_IFLNK)
    skipped = []
    found, truncated = _walk(tmp_path, tmp_path / "d", skipped)
    assert _rels(tmp_path, found) == ["d/a.js"] and truncated is False
    assert [(d.code, d.severity, d.message, d.where) for d in skipped] == [
        ("FILE_SKIPPED", "warning", "Collegamento non seguito", "d/cartella"),
        ("FILE_SKIPPED", "warning", "Collegamento non seguito", "d/link.js")]


def test_walk_skip_dir_counts_without_detail(tmp_path):
    _touch(tmp_path, "d/a.js", "d/no/b.js")
    _dir_link(tmp_path / "d" / "no2", tmp_path / "d" / "no")
    skipped = []
    found, truncated = _walk(tmp_path, tmp_path / "d", skipped, max_entries=3,
                             skip_dir=lambda n: n.startswith("no"))
    assert _rels(tmp_path, found) == ["d/a.js"]
    assert truncated is False and skipped == []
    # le cartelle saltate contano: con un tetto di 2 il file non si raggiunge
    assert _walk(tmp_path, tmp_path / "d", skipped, max_entries=2,
                 skip_dir=lambda n: n.startswith("no")) == ([], True)


def test_walk_truncated(tmp_path):
    _touch(tmp_path, *(f"d/f{i:02}.js" for i in range(20)))
    found, truncated = _walk(tmp_path, tmp_path / "d", [], max_entries=5)
    assert truncated is True
    assert _rels(tmp_path, found) == [f"d/f{i:02}.js" for i in range(5)]
    found, truncated = _walk(tmp_path, tmp_path / "d", [], max_entries=20)
    assert truncated is False and len(found) == 20  # esattamente al tetto: visita completa


def test_walk_unreadable_dir(tmp_path, monkeypatch):
    _touch(tmp_path, "d/a.js", "d/chiusa/b.js", "d/z/c.js")
    real = os.scandir

    def scandir(path="."):
        if os.fspath(path).endswith("chiusa"):
            raise PermissionError(13, "negato", os.fspath(path))
        return real(path)
    monkeypatch.setattr(os, "scandir", scandir)
    skipped = []
    found, truncated = _walk(tmp_path, tmp_path / "d", skipped)
    assert _rels(tmp_path, found) == ["d/a.js", "d/z/c.js"] and truncated is False
    assert [(d.code, d.message, d.where) for d in skipped] == [
        ("FILE_SKIPPED", "Cartella illeggibile", "d/chiusa")]


def test_walk_unreadable_file(tmp_path, monkeypatch):
    _touch(tmp_path, "d/a.js", "d/rotto.js", "d/rotto.txt")
    real = os.lstat

    def fake(path, *args, **kwargs):
        if os.path.basename(os.fspath(path)).startswith("rotto"):
            raise PermissionError(13, "negato", os.fspath(path))
        return real(path, *args, **kwargs)
    monkeypatch.setattr(os, "lstat", fake)
    skipped = []
    found, _ = _walk(tmp_path, tmp_path / "d", skipped)
    assert _rels(tmp_path, found) == ["d/a.js"]
    assert [(d.message, d.where) for d in skipped] == [("File illeggibile", "d/rotto.js")]


def test_walk_non_regular_mode(tmp_path, monkeypatch):
    """Come `test_walk_non_regular`, anche dove le FIFO non esistono."""
    _touch(tmp_path, "d/a.js", "d/pipe.js")
    _fake_mode(monkeypatch, "pipe.js", stat.S_IFIFO)
    skipped = []
    found, _ = _walk(tmp_path, tmp_path / "d", skipped)
    assert _rels(tmp_path, found) == ["d/a.js"]
    assert [(d.message, d.where) for d in skipped] == [
        ("Non e un file regolare", "d/pipe.js")]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO non disponibili")
def test_walk_non_regular(tmp_path):
    _touch(tmp_path, "d/a.js")
    os.mkfifo(tmp_path / "d" / "pipe.js")
    skipped = []
    found, _ = _walk(tmp_path, tmp_path / "d", skipped)
    assert _rels(tmp_path, found) == ["d/a.js"]
    assert [(d.message, d.where) for d in skipped] == [
        ("Non e un file regolare", "d/pipe.js")]
