import gzip
import os
from pathlib import Path

import pytest
import yaml

from avt import bundle
from avt.errors import AvtError

SCRIPT = "skills/frontend-engineering/scripts/bundle-size.py"


def _write(root: Path, rel: str, data: bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _gz(data: bytes) -> int:
    return len(gzip.compress(data, compresslevel=9, mtime=0))


def _params(root: Path, name: str, value) -> None:
    base = root / ".team-memory" / "calibrazione"
    base.mkdir(parents=True, exist_ok=True)
    (base / "parametri.yaml").write_text(
        yaml.safe_dump({"profiles": {"cloud": {name: {"value": value}}}}), encoding="utf-8")


def _link_dir(target: Path, link: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        try:  # Windows senza privilegi: una giunzione
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        except (ImportError, OSError):
            pytest.skip("collegamenti non disponibili")


def _bundle(root: Path) -> dict[str, bytes]:
    files = {
        "dist/app.js": (b"function saluta(nome){return 'ciao '+nome}\n" * 400)
        + os.urandom(3000),
        "dist/assets/vendor.mjs": os.urandom(20000),
        "dist/assets/style.css": b".a{color:red}\n" * 2000,
        "dist/index.html": os.urandom(50000),  # non conta
        "dist/app.js.map": os.urandom(50000),  # non conta
    }
    for rel, data in files.items():
        _write(root, rel, data)
    return files


def test_bundle_under_and_over(project_root, run_script):
    files = _bundle(project_root)
    counted = {k: v for k, v in files.items() if k.endswith((".js", ".mjs", ".css"))}
    total_bytes = sum(_gz(v) for v in counted.values())
    expected_kb = round(total_bytes / 1024, 2)

    extra, details = bundle.measure(project_root, "dist", 1000)
    assert extra["total_kb"] == expected_kb
    assert extra["limit_kb"] == 1000
    assert extra["files_total"] == 3
    assert {f["path"] for f in extra["files"]} == set(counted)
    sizes = [f["gzip_kb"] for f in extra["files"]]
    assert sizes == sorted(sizes, reverse=True)
    assert extra["files"][0]["path"] == "dist/assets/vendor.mjs"
    assert details == []

    code, out = run_script(SCRIPT, "--build", "dist", "--limit-kb", "1000")
    assert code == 0 and out["status"] == "pass" and out["total_kb"] == expected_kb

    limit = expected_kb / 2
    code, out = run_script(SCRIPT, "--build", "dist", "--limit-kb", str(limit))
    assert code == 1 and out["status"] == "fail"
    assert [d["code"] for d in out["details"]] == ["BUNDLE_TOO_LARGE"]
    assert "dist/assets/vendor.mjs" in out["details"][0]["message"]
    assert out["limit_kb"] == limit and out["total_kb"] == expected_kb


def test_bundle_top_files_capped(project_root, monkeypatch):
    for i in range(60):
        _write(project_root, f"dist/c{i:02d}.js", os.urandom(100 + i * 10))
    extra, details = bundle.measure(project_root, "dist", 1)
    assert extra["files_total"] == 60 and len(extra["files"]) == bundle.MAX_LISTED_FILES == 50
    assert extra["files"][0]["path"] == "dist/c59.js"
    assert [d.code for d in details] == ["BUNDLE_TOO_LARGE"]
    message = details[0].message
    assert "dist/c59.js" in message and "dist/c50.js" in message and "dist/c49.js" not in message


def test_bundle_default_limit(project_root, run_script):
    _bundle(project_root)
    extra, _ = bundle.measure(project_root, "dist", None)
    assert extra["limit_kb"] == 300
    code, out = run_script(SCRIPT, "--build", "dist")
    assert code == 0 and out["limit_kb"] == 300

    _params(project_root, "frontend.bundle_max_kb", 1)
    code, out = run_script(SCRIPT, "--build", "dist")
    assert code == 1 and out["limit_kb"] == 1
    assert out["details"][0]["code"] == "BUNDLE_TOO_LARGE"


@pytest.mark.parametrize("value", [0, -5, 10 ** 9, float("nan"), float("inf")])
def test_bundle_parameter_invalid(project_root, value):
    _bundle(project_root)
    _params(project_root, "frontend.bundle_max_kb", value)
    with pytest.raises(AvtError) as exc:
        bundle.measure(project_root, "dist", None)
    assert exc.value.code == "PARAMETER_INVALID" and exc.value.status == "error"


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "1e12", "abc"])
def test_bundle_limit_invalid(project_root, run_script, value):
    _bundle(project_root)
    code, out = run_script(SCRIPT, "--build", "dist", f"--limit-kb={value}")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_bundle_hostile(project_root, tmp_path, run_script, monkeypatch):
    # collegamento verso fuori: saltato, mai seguito
    outside = tmp_path / "fuori"
    _write(outside, "segreto.js", os.urandom(5000))
    _write(project_root, "dist/app.js", b"console.log(1)\n")
    _link_dir(outside, project_root / "dist" / "link")
    extra, details = bundle.measure(project_root, "dist", 300)
    assert [d.code for d in details] == ["FILE_SKIPPED"]
    assert details[0].severity == "warning" and details[0].where == "dist/link"
    assert [f["path"] for f in extra["files"]] == ["dist/app.js"]
    with pytest.raises(AvtError) as exc:
        bundle.measure(project_root, "dist/link", 300)
    assert exc.value.code == "INPUT_UNREADABLE" and exc.value.status == "fail"

    # fuori dalla radice (S13)
    code, out = run_script(SCRIPT, "--build", "../x")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
    code, out = run_script(SCRIPT, "--build", str(outside))
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"

    # cartella assente, o un file al posto della cartella
    code, out = run_script(SCRIPT, "--build", "manca")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "BUILD_NOT_FOUND"
    with pytest.raises(AvtError) as exc:
        bundle.measure(project_root, "dist/app.js", 300)
    assert exc.value.code == "BUILD_NOT_FOUND" and exc.value.status == "fail"

    # 10.001 file
    many = project_root / "big"
    many.mkdir()
    for i in range(10_001):
        (many / f"f{i}.js").touch()
    code, out = run_script(SCRIPT, "--build", "big")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "INPUT_TOO_LARGE"
    (many / "f0.js").unlink()  # 10.000 file: ancora ammessi
    extra, details = bundle.measure(project_root, "big", 300)
    assert extra["files_total"] == 10_000 and len(extra["files"]) == 50


def test_bundle_byte_budget_and_chunks(project_root, monkeypatch):
    _write(project_root, "dist/a.js", b"a" * 5000)
    _write(project_root, "dist/b.js", b"b" * 5000)
    reads = []
    original = bundle._read_chunks

    def spy(*args, **kwargs):
        for data in original(*args, **kwargs):
            reads.append(len(data))
            yield data

    monkeypatch.setattr(bundle, "_read_chunks", spy)
    monkeypatch.setattr(bundle, "CHUNK_BYTES", 1024)
    extra, _ = bundle.measure(project_root, "dist", 300)
    assert max(reads) <= 1024 and sum(reads) == 10_000
    assert extra["total_kb"] == round((_gz(b"a" * 5000) + _gz(b"b" * 5000)) / 1024, 2)

    reads.clear()
    monkeypatch.setattr(bundle, "MAX_TOTAL_BYTES", 6000)
    with pytest.raises(AvtError) as exc:
        bundle.measure(project_root, "dist", 300)
    assert exc.value.code == "INPUT_TOO_LARGE" and exc.value.status == "fail"
    assert sum(reads) <= 6000 + 1024


def test_bundle_no_counted_files_is_not_run(project_root, run_script):
    _write(project_root, "dist/index.html", b"<html></html>")
    code, out = run_script(SCRIPT, "--build", "dist")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "NO_BUNDLE_FILES"
    assert out["details"][0]["severity"] == "warning"  # M8: lo stato resta not_run
    assert out["total_kb"] == 0 and out["files"] == []


def _odd_lstat(monkeypatch, fifo: str, broken: str):
    """`os.lstat` che vede `fifo` come una FIFO e non riesce a leggere `broken` (M5)."""
    import stat as _stat
    real = os.lstat

    def fake(path, *a, **k):
        name = os.path.basename(os.fspath(path))
        if name == broken:
            raise PermissionError(13, "negato", os.fspath(path))
        info = real(path, *a, **k)
        if name == fifo:
            return os.stat_result((_stat.S_IFIFO | 0o644,) + tuple(info)[1:10], {
                k: getattr(info, k, 0) for k in ('st_file_attributes', 'st_reparse_tag')})
        return info
    monkeypatch.setattr(os, "lstat", fake)


def test_non_regular_and_unstatable_files_skipped(project_root, monkeypatch):
    for name in ("a.js", "b.js", "c.js"):
        _write(project_root, f"dist/{name}", b"var a = 1;\n" * 10)
    _odd_lstat(monkeypatch, "b.js", "c.js")
    extra, details = bundle.measure(project_root, "dist", 300)
    assert [f["path"] for f in extra["files"]] == ["dist/a.js"]
    skipped = {d.where: d.message for d in details if d.code == "FILE_SKIPPED"}
    assert "regolare" in skipped["dist/b.js"] and "illeggibile" in skipped["dist/c.js"].lower()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO non disponibili")
def test_real_fifo_skipped(project_root):
    _write(project_root, "dist/a.js", b"var a = 1;\n")
    os.mkfifo(project_root / "dist" / "pipe.js")
    extra, details = bundle.measure(project_root, "dist", 300)
    assert extra["files_total"] == 1
    assert [d.where for d in details if d.code == "FILE_SKIPPED"] == ["dist/pipe.js"]


def test_limit_is_always_float(project_root):
    """M10: `limit_kb` esce sempre come numero decimale (300 -> 300.0)."""
    assert isinstance(bundle.limit(project_root, 300), float)
    assert isinstance(bundle.limit(project_root, None), float)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="os.mkfifo assente")
def test_fifo_argument(project_root, run_script):
    """Una FIFO al posto della cartella di build: la cartella manca."""
    os.mkfifo(project_root / "pipe")
    code, out = run_script(SCRIPT, "--build", "pipe")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "BUILD_NOT_FOUND"


def test_paths_relative_when_root_has_another_name(project_root, tmp_path):
    """Argomento assoluto attraverso un altro nome della radice: percorsi sempre relativi."""
    _write(project_root, "dist/app.js", b"var a = 1;\n")
    _link_dir(project_root, tmp_path / "alias")
    extra, details = bundle.measure(project_root, str(tmp_path / "alias" / "dist"), 300)
    assert details == [] and [f["path"] for f in extra["files"]] == ["dist/app.js"]
