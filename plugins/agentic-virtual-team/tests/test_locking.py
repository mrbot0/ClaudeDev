import multiprocessing
import os
import time

import pytest

from cvt.errors import CvtError
from cvt.locking import atomic_write_text, create_exclusive, file_lock


def test_create_exclusive_once(tmp_path):
    p = tmp_path / "a" / "x.lock"
    assert create_exclusive(p, "1") is True
    assert create_exclusive(p, "2") is False
    assert p.read_text(encoding="utf-8") == "1"


def _worker(target_str, counter_str, n):
    from pathlib import Path
    target, counter = Path(target_str), Path(counter_str)
    for _ in range(n):
        with file_lock(target, timeout_s=60):
            value = int(counter.read_text())
            counter.write_text(str(value + 1))


def test_file_lock_serializes_processes(tmp_path):
    target = tmp_path / "state.json"
    counter = tmp_path / "counter.txt"
    counter.write_text("0")
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_worker, args=(str(target), str(counter), 25)) for _ in range(8)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(120)
        assert p.exitcode == 0
    assert int(counter.read_text()) == 200
    assert not (tmp_path / "state.json.lock").exists()


def test_stale_lock_is_stolen(tmp_path, capsys):
    target = tmp_path / "state.json"
    lock = tmp_path / "state.json.lock"
    lock.write_text("old")
    old = time.time() - 120
    os.utime(lock, (old, old))
    with file_lock(target, timeout_s=1):
        assert lock.exists()
    assert not lock.exists()
    assert "lock" in capsys.readouterr().err.lower()


def test_lock_timeout(tmp_path):
    target = tmp_path / "state.json"
    lock = tmp_path / "state.json.lock"
    lock.write_text("fresh")
    with pytest.raises(CvtError) as exc:
        with file_lock(target, timeout_s=0.2):
            pass
    assert exc.value.code == "STATE_LOCKED"
    assert lock.exists()  # non appartiene a noi: non va rimosso


def test_lock_released_on_exception(tmp_path):
    target = tmp_path / "state.json"
    with pytest.raises(ValueError):
        with file_lock(target):
            raise ValueError("boom")
    assert not (tmp_path / "state.json.lock").exists()


def test_atomic_write_unicode(tmp_path):
    p = tmp_path / "sub" / "m.md"
    text = "perché è così 🚀\nriga2\n"
    atomic_write_text(p, text)
    assert p.read_bytes() == text.encode("utf-8")  # LF, niente BOM
    atomic_write_text(p, "nuovo")
    assert p.read_text(encoding="utf-8") == "nuovo"
    assert [x.name for x in p.parent.iterdir()] == ["m.md"]


def _steal_worker(target_str, marker_str):
    from pathlib import Path
    target, marker = Path(target_str), Path(marker_str)
    for _ in range(5):
        with file_lock(target, timeout_s=60):
            if not create_exclusive(marker, "x"):
                raise SystemExit(3)  # sezione critica sovrapposta
            time.sleep(0.01)
            marker.unlink()


def test_concurrent_stale_steal_never_overlaps(tmp_path):
    target = tmp_path / "state.json"
    lock = tmp_path / "state.json.lock"
    lock.write_text("old")
    old = time.time() - 120
    os.utime(lock, (old, old))
    marker = tmp_path / "inside.marker"
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_steal_worker, args=(str(target), str(marker))) for _ in range(8)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(120)
        assert p.exitcode == 0
    assert not lock.exists()
    assert not marker.exists()
    assert not (tmp_path / "state.json.lock.steal").exists()


def test_create_exclusive_write_failure_leaves_no_file(tmp_path, monkeypatch):
    target = tmp_path / "x.lock"
    real_fdopen = os.fdopen

    class _Broken:
        def __init__(self, f):
            self._f = f

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._f.close()

        def write(self, _):
            raise OSError("disco pieno")

    monkeypatch.setattr(os, "fdopen", lambda *a, **k: _Broken(real_fdopen(*a, **k)))
    with pytest.raises(OSError):
        create_exclusive(target, "token")
    monkeypatch.undo()
    assert not target.exists()
    assert create_exclusive(target, "token") is True
