import json
import os
import struct
import time
import types
import zipfile
from pathlib import Path

import pytest
from fakes import FakeRunner

from avt import playwright
from avt.errors import AvtError

PLUGIN = Path(__file__).resolve().parent.parent
LINT = "skills/playwright-testing/scripts/pw-lint.py"
TRACE = "skills/playwright-testing/scripts/pw-trace-summary.py"
RUN = "skills/playwright-testing/scripts/pw-run.py"
FLAKY = "skills/playwright-testing/scripts/pw-flaky.py"

SPEC = """import { test, expect } from '@playwright/test';

test('REQ-0010 attesa fissa', async ({ page }) => {
  await page.waitForTimeout(500);
  await expect(page.getByRole('button', { name: 'Salva' })).toBeVisible();
});

test('REQ-0011 selettori', async ({ page }) => {
  await page.locator('div > ul li:nth-child(3)').click();
  await page.locator('//div[2]').click();
  await page.locator('.a .b .c .d').click();
  await page.getByRole('link', { name: 'Ordini' }).click();
  expect(await page.title()).toBe('Ordini');
});

test('REQ-0012 export', async ({ page }) => {
  await page.getByRole('button', { name: 'Esporta' }).click();
});

test('export vuoto', async ({ page }) => {
  await expect(page.getByText('Nessun ordine')).toBeVisible();
});

test('NFR-0003 buono', async ({ page }) => {
  await expect(page.getByLabel('Email')).toBeVisible();
});
"""


def _codes(details):
    return [d.code for d in details]


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _by_code(details, code):
    return [d for d in details if d.code == code]


# ---------------------------------------------------------------- lint

def test_lint_codes(project_root):
    _write(project_root, "tests/e2e/a.spec.ts", SPEC)
    _write(project_root, "tests/e2e/helpers.ts", "page.waitForTimeout(1)\n")  # non e un test
    details = playwright.lint_path(project_root, "tests/e2e")
    fixed = _by_code(details, "FIXED_WAIT")
    assert len(fixed) == 1 and fixed[0].where == "tests/e2e/a.spec.ts:4"
    assert fixed[0].severity == "warning"
    fragile = _by_code(details, "FRAGILE_SELECTOR")
    assert [d.where for d in fragile] == ["tests/e2e/a.spec.ts:9", "tests/e2e/a.spec.ts:10",
                                          "tests/e2e/a.spec.ts:11"]
    no_assert = _by_code(details, "NO_ASSERTION")
    assert len(no_assert) == 1 and no_assert[0].severity == "error"
    assert "REQ-0012" in no_assert[0].message and no_assert[0].where == "tests/e2e/a.spec.ts:16"
    missing = _by_code(details, "MISSING_REQ_ID")
    assert len(missing) == 1 and "export vuoto" in missing[0].message
    assert missing[0].severity == "warning"
    assert set(_codes(details)) == {"FIXED_WAIT", "FRAGILE_SELECTOR", "NO_ASSERTION",
                                    "MISSING_REQ_ID"}


def test_lint_clean_and_variants(project_root):
    _write(project_root, "e2e/b.test.js", (
        "test.describe('Ordini', () => {\n"
        "  test('REQ-0001 a', async ({ page }) => {\n"
        "    await expect.soft(page.getByRole('heading')).toBeVisible();\n"
        "  });\n"
        "  test.fixme('REQ-0002 in quarantena', async () => {});\n"
        "  test(\"REQ-0003 \\\"virgolette\\\"\", async ({ page }) => {\n"
        "    await page.locator('[data-testid=\"ok\"]').click();\n"
        "    await expect(page).toHaveURL(/x/);\n"
        "  });\n"
        "});\n"))
    assert playwright.lint_path(project_root, "e2e") == []
    assert playwright.lint_path(project_root, "e2e/b.test.js") == []


def test_lint_linear(project_root):
    line = "test('" + "locator('" * 50_000 + "a" * (2 * 1024 * 1024) + "waitForTimeout"
    _write(project_root, "tests/e2e/big.spec.ts", line)
    start = time.perf_counter()
    details = playwright.lint_path(project_root, "tests/e2e")
    assert time.perf_counter() - start < 30
    assert all(len(d.message) <= 400 for d in details)


def test_lint_paths(project_root, tmp_path):
    with pytest.raises(AvtError) as exc:
        playwright.lint_path(project_root, "../fuori")
    assert exc.value.code == "INPUT_OUTSIDE_ROOT"
    with pytest.raises(AvtError) as exc:
        playwright.lint_path(project_root, str(tmp_path))
    assert exc.value.code == "INPUT_OUTSIDE_ROOT"
    with pytest.raises(AvtError) as exc:
        playwright.lint_path(project_root, "manca")
    assert exc.value.code == "PATH_NOT_FOUND" and exc.value.status == "fail"
    (project_root / "vuota").mkdir()
    assert _codes(playwright.lint_path(project_root, "vuota")) == ["NO_TEST_FILES"]
    big = project_root / "e2e" / "big.spec.ts"
    big.parent.mkdir()
    big.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    details = playwright.lint_path(project_root, "e2e")
    assert _codes(details) == ["FILE_SKIPPED", "NO_TEST_FILES"]  # S14: niente letto
    assert details[0].severity == "warning"


def test_lint_skips_links(project_root, tmp_path):
    outside = tmp_path / "fuori"
    _write(outside, "x.spec.ts", "test('senza id', () => {});\n")
    (project_root / "e2e").mkdir()
    link = project_root / "e2e" / "link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        try:  # Windows senza privilegi: una giunzione
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        except (ImportError, OSError):
            pytest.skip("collegamenti non disponibili")
    assert _codes(playwright.lint_path(project_root, "e2e")) == ["FILE_SKIPPED", "NO_TEST_FILES"]
    with pytest.raises(AvtError) as exc:
        playwright.lint_path(project_root, "e2e/link")
    assert exc.value.code == "INPUT_UNREADABLE"


def test_lint_walk_bounded(project_root, monkeypatch):
    monkeypatch.setattr(playwright, "MAX_WALK_FILES", 5)
    for i in range(10):
        _write(project_root, f"e2e/f{i}.txt", "")
    with pytest.raises(AvtError) as exc:
        playwright.lint_path(project_root, "e2e")
    assert exc.value.code == "INPUT_TOO_LARGE" and exc.value.status == "fail"


def test_lint_script(run_script, project_root):
    _write(project_root, "tests/e2e/a.spec.ts", SPEC)
    code, out = run_script(LINT, "--root", str(project_root), "--path", "tests/e2e")
    assert code == 1 and out["status"] == "fail"
    assert out["files"] == 1 and out["tests"] == 5
    _write(project_root, "ok/a.spec.ts", "test('REQ-0001 a', () => { expect(1).toBe(1); });\n")
    code, out = run_script(LINT, "--root", str(project_root), "--path", "ok")
    assert code == 0 and out["status"] == "pass" and out["details"] == []
    code, out = run_script(LINT, "--root", str(project_root), "--path", "../x")
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
    (project_root / "vuota").mkdir()
    code, out = run_script(LINT, "--root", str(project_root), "--path", "vuota")
    assert code == 3 and out["status"] == "not_run"  # S14
    assert out["details"][0]["code"] == "NO_TEST_FILES" and out["files"] == 0
    assert out["details"][0]["severity"] == "warning"  # M8: lo stato resta not_run


def test_lint_unreadable_subfolder(project_root, monkeypatch):
    _write(project_root, "e2e/ok.spec.ts", "test('REQ-1 a', () => { expect(1); });\n")
    (project_root / "e2e" / "chiusa").mkdir()
    real = os.scandir

    def scandir(path="."):
        if os.fspath(path).endswith("chiusa"):
            raise PermissionError(13, "negato", os.fspath(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    details = playwright.lint_path(project_root, "e2e")
    assert _codes(details) == ["FILE_SKIPPED"] and details[0].where == "e2e/chiusa"


def test_lint_budget_counts_read_bytes(project_root, monkeypatch):
    _write(project_root, "e2e/a.spec.ts", "test('REQ-1 a', () => { expect(1); });\n" * 10)
    real = os.lstat

    def lstat(path, *args, **kwargs):  # dimensione dichiarata falsa: si contano i byte letti
        info = real(path, *args, **kwargs)
        if os.fspath(path).endswith(".spec.ts"):
            return types.SimpleNamespace(
                st_mode=info.st_mode, st_size=0,
                st_file_attributes=getattr(info, "st_file_attributes", 0),
                st_reparse_tag=getattr(info, "st_reparse_tag", 0))
        return info

    monkeypatch.setattr(os, "lstat", lstat)
    monkeypatch.setattr(playwright, "MAX_TOTAL_BYTES", 100)
    with pytest.raises(AvtError) as exc:
        playwright.lint_path(project_root, "e2e")
    assert exc.value.code == "INPUT_TOO_LARGE"


def test_lint_segment_ends_at_describe_and_hooks(project_root):
    _write(project_root, "e2e/h.spec.ts", (
        "test('REQ-1 senza asserzioni', async () => {\n"
        "  await go();\n"
        "});\n"
        "test.afterEach(async ({ page }) => { await expect(page).toHaveURL(/x/); });\n"
        "test('REQ-2 a', async () => {});\n"
        "test.describe('blocco', () => { test('REQ-3 b', () => { expect(1); }); });\n"))
    details = playwright.lint_path(project_root, "e2e")
    assert [(d.code, d.where) for d in details] == [("NO_ASSERTION", "e2e/h.spec.ts:1"),
                                                    ("NO_ASSERTION", "e2e/h.spec.ts:5")]


# ---------------------------------------------------------------- traccia

def _lines(*objs):
    return "\n".join(json.dumps(o) for o in objs) + "\n"


TRACE_LINES = _lines(
    {"type": "context-options", "version": 6},
    {"type": "before", "callId": "call@1", "apiName": "page.goto",
     "params": {"url": "http://localhost:3000"}},
    {"type": "after", "callId": "call@1"},
    {"type": "before", "callId": "call@2", "apiName": "locator.click",
     "params": {"selector": "internal:role=button[name=\"Esporta\"i]"}},
    {"type": "console", "messageType": "error", "text": "TypeError: x is undefined"},
    {"type": "console", "messageType": "log", "text": "ciao"},
    {"type": "event", "method": "console",
     "params": {"message": {"type": "error", "text": "Errore 500"}}},
    {"type": "after", "callId": "call@2",
     "error": {"message": "Timeout 5000ms exceeded", "name": "TimeoutError"}},
    {"type": "after", "callId": "call@3", "error": {"message": "secondo errore"}},
) + "non json\n" + "[" * 100_000 + "\n"

NETWORK_LINES = _lines(
    {"type": "resource-snapshot", "snapshot": {
        "request": {"method": "GET", "url": "http://localhost:3000/api/ordini"},
        "response": {"status": 500}}},
    {"type": "resource-snapshot", "snapshot": {
        "request": {"method": "GET", "url": "http://localhost:3000/"},
        "response": {"status": 200}}},
)


def _zip(path, members, compression=zipfile.ZIP_DEFLATED):
    with zipfile.ZipFile(path, "w", compression) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_trace_summary(project_root):
    _zip(project_root / "t.zip", {"trace.trace": TRACE_LINES, "trace.network": NETWORK_LINES,
                                  "resources/a.png": b"\x89PNG"})
    extra, details = playwright.trace_summary(project_root, "t.zip")
    assert extra["failed_step"] == {"action": "locator.click",
                                    "selector": "internal:role=button[name=\"Esporta\"i]",
                                    "error": "Timeout 5000ms exceeded"}
    assert [c["text"] for c in extra["console_errors"]] == ["TypeError: x is undefined",
                                                           "Errore 500"]
    assert extra["console_errors_total"] == 2
    assert extra["failed_requests"] == [{"method": "GET",
                                         "url": "http://localhost:3000/api/ordini",
                                         "status": 500, "failure": None}]
    assert extra["failed_requests_total"] == 1
    assert extra["invalid_lines"] == 2
    assert _codes(details) == ["LINES_SKIPPED"]


def test_trace_caps(project_root):
    many = _lines(*[{"type": "console", "messageType": "error", "text": "e" * 1000}
                    for _ in range(120)])
    _zip(project_root / "t.zip", {"a/trace.trace": many})
    extra, details = playwright.trace_summary(project_root, "t.zip")
    assert len(extra["console_errors"]) == 50 and extra["console_errors_total"] == 120
    assert all(len(c["text"]) <= 200 for c in extra["console_errors"])
    assert extra["failed_step"] is None and details == []


def test_trace_hostile(project_root, monkeypatch):
    _zip(project_root / "t.zip", {"../x.trace": TRACE_LINES, "/abs.trace": TRACE_LINES,
                                  "C:/d.trace": TRACE_LINES, "ok.network": NETWORK_LINES})
    extra, details = playwright.trace_summary(project_root, "t.zip")
    assert extra["failed_step"] is None and extra["console_errors_total"] == 0
    assert extra["ignored_members"] == 3 and extra["failed_requests_total"] == 1
    assert "MEMBER_IGNORED" in _codes(details)

    # bomba di compressione: 1 GB di zeri, lettura fermata a 50 MB
    bomb = project_root / "bomb.zip"
    chunk = b"0" * (1024 * 1024)
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as zf:
        with zf.open("trace.trace", "w", force_zip64=True) as f:
            for _ in range(1024):
                f.write(chunk)
    assert bomb.stat().st_size < 10 * 1024 * 1024
    read = []
    original = playwright._read_chunks

    def spy(*args, **kwargs):
        for data in original(*args, **kwargs):
            read.append(len(data))
            yield data

    monkeypatch.setattr(playwright, "_read_chunks", spy)
    start = time.perf_counter()
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "bomb.zip")
    assert exc.value.code == "INPUT_TOO_LARGE" and exc.value.status == "fail"
    assert sum(read) <= playwright.MAX_EXTRACTED_BYTES + playwright.CHUNK_BYTES
    assert time.perf_counter() - start < 30

    (project_root / "nozip.zip").write_bytes(b"non sono uno zip")
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "nozip.zip")
    assert exc.value.code == "TRACE_INVALID" and exc.value.status == "fail"


def test_trace_corrupt_and_empty(project_root):
    path = _zip(project_root / "c.zip", {"trace.trace": TRACE_LINES * 50},
                compression=zipfile.ZIP_STORED)
    data = bytearray(path.read_bytes())
    data[200] ^= 0xFF  # dentro i dati del membro: CRC sbagliato
    path.write_bytes(bytes(data))
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "c.zip")
    assert exc.value.code == "TRACE_INVALID"
    _zip(project_root / "e.zip", {"leggimi.txt": "x"})
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "e.zip")
    assert exc.value.code == "TRACE_INVALID"
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "manca.zip")
    assert exc.value.code == "TRACE_NOT_FOUND"
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "../t.zip")
    assert exc.value.code == "INPUT_OUTSIDE_ROOT"


def test_trace_corrupt_lzma(project_root):
    lzma = pytest.importorskip("lzma")
    assert lzma
    path = _zip(project_root / "l.zip", {"trace.trace": TRACE_LINES * 20},
                compression=zipfile.ZIP_LZMA)
    data = bytearray(path.read_bytes())
    for i in range(60, 400):
        data[i] ^= 0x5A
    path.write_bytes(bytes(data))
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "l.zip")
    assert exc.value.code == "TRACE_INVALID" and exc.value.status == "fail"


def _eocd(entries, cd_size, cd_offset=0):
    return struct.pack("<4sHHHHIIH", b"PK", 0, 0, min(entries, 0xFFFF),
                       min(entries, 0xFFFF), cd_size, cd_offset, 0)


def test_trace_central_directory_guard(project_root, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("ZipFile non deve partire")

    (project_root / "many.zip").write_bytes(b"\0" * 100 + _eocd(10_001, 46 * 10_001))
    monkeypatch.setattr(zipfile, "ZipFile", boom)
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "many.zip")
    assert exc.value.code == "INPUT_TOO_LARGE"
    (project_root / "bigcd.zip").write_bytes(b"\0" * 100 + _eocd(10, 6 * 1024 * 1024))
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "bigcd.zip")
    assert exc.value.code == "INPUT_TOO_LARGE"
    # zip64: il record finale dichiara il vero numero di voci
    z64 = struct.pack("<4sQHHIIQQQQ", b"PK", 44, 45, 45, 0, 0, 20_000, 20_000,
                      100, 0)
    locator = struct.pack("<4sIQI", b"PK", 0, 100, 1)
    (project_root / "z64.zip").write_bytes(b"\0" * 100 + z64 + locator
                                           + _eocd(0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF))
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "z64.zip")
    assert exc.value.code == "INPUT_TOO_LARGE"
    (project_root / "noeocd.zip").write_bytes(b"PK" + b"x" * 1000)
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "noeocd.zip")
    assert exc.value.code == "TRACE_INVALID"
    monkeypatch.undo()
    _zip(project_root / "ok.zip", {"trace.trace": TRACE_LINES})
    extra, _ = playwright.trace_summary(project_root, "ok.zip")
    assert extra["console_errors_total"] == 2
    assert playwright.MAX_TRACE_FILE_BYTES == 200 * 1024 * 1024


def _zip64_tail(data, locator_offset=None):
    """Riscrive la coda di uno zip senza commento come zip64: record, locatore, EOCD."""
    pos = len(data) - 22
    _, _, _, _, entries, cd_size, cd_offset, _ = struct.unpack("<4sHHHHIIH", data[pos:])
    record = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, entries, entries,
                         cd_size, cd_offset)
    offset = pos if locator_offset is None else locator_offset
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, offset, 1)
    eocd = struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0,
                       0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0)
    return data[:pos] + record + locator + eocd


def test_trace_zip64_locator_offset_ignored(project_root, monkeypatch):
    # 10.001 voci vere; il locatore punta a un record finto piccolo in testa al file, ma
    # zipfile legge il record a EOCD - 76 (quello vero): la guardia deve leggere lo stesso
    many = project_root / "src.zip"
    _zip(many, {f"{i}.txt": "" for i in range(10_001)}, compression=zipfile.ZIP_STORED)
    fake = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, 1, 1, 46, 0)
    crafted = project_root / "crafted.zip"
    crafted.write_bytes(fake + _zip64_tail(many.read_bytes(), locator_offset=0))
    with zipfile.ZipFile(crafted) as zf:  # il file e davvero leggibile con 10.001 voci
        assert len(zf.infolist()) == 10_001

    def boom(*args, **kwargs):
        raise AssertionError("ZipFile non deve partire")

    monkeypatch.setattr(zipfile, "ZipFile", boom)
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "crafted.zip")
    assert exc.value.code == "INPUT_TOO_LARGE"
    # locatore presente ma nessun record zip64 a EOCD - 76: come zipfile -> TRACE_INVALID
    broken = project_root / "broken.zip"
    data = _zip64_tail(many.read_bytes())
    eocd = len(data) - 22
    broken.write_bytes(data[:eocd - 76] + b"XXXX" + data[eocd - 72:])
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "broken.zip")
    assert exc.value.code == "TRACE_INVALID"


def test_trace_zip64_with_prefix_accepted(project_root):
    src = _zip(project_root / "src.zip", {"trace.trace": TRACE_LINES})
    # il locatore conserva l'offset di prima dell'aggiunta dei 500 byte (dato vecchio)
    (project_root / "pre.zip").write_bytes(b"#" * 500 + _zip64_tail(src.read_bytes()))
    with zipfile.ZipFile(project_root / "pre.zip") as zf:
        assert zf.namelist() == ["trace.trace"]
    extra, _ = playwright.trace_summary(project_root, "pre.zip")
    assert extra["console_errors_total"] == 2


def test_trace_failure_after_many_calls(project_root):
    events = []
    for i in range(10_050):
        events.append({"type": "before", "callId": f"call@{i}", "apiName": "locator.fill",
                       "params": {"selector": f"#c{i}"}})
        events.append({"type": "after", "callId": f"call@{i}"})
    events.append({"type": "before", "callId": "call@x", "apiName": "locator.click",
                   "params": {"selector": "#salva"}})
    events.append({"type": "after", "callId": "call@x", "error": {"message": "boom"}})
    _zip(project_root / "t.zip", {"trace.trace": _lines(*events)})
    extra, _ = playwright.trace_summary(project_root, "t.zip")
    assert extra["failed_step"] == {"action": "locator.click", "selector": "#salva",
                                    "error": "boom"}


def test_trace_summary_bugs_are_not_trace_invalid(project_root, monkeypatch):
    _zip(project_root / "t.zip", {"trace.trace": TRACE_LINES})

    def broken(self, raw):
        raise ValueError("bug nel riassunto")

    monkeypatch.setattr(playwright._Summary, "line", broken)
    with pytest.raises(ValueError):
        playwright.trace_summary(project_root, "t.zip")


def test_trace_member_cap(project_root, monkeypatch):
    monkeypatch.setattr(playwright, "MAX_MEMBERS", 3)
    _zip(project_root / "m.zip", {f"{i}.txt": "x" for i in range(5)})
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "m.zip")
    assert exc.value.code == "INPUT_TOO_LARGE"


def test_trace_script(run_script, project_root):
    _zip(project_root / "t.zip", {"trace.trace": TRACE_LINES, "trace.network": NETWORK_LINES})
    code, out = run_script(TRACE, "--root", str(project_root), "--trace", "t.zip")
    assert code == 0 and out["status"] == "pass"
    assert out["failed_step"]["action"] == "locator.click"
    assert out["console_errors_total"] == 2 and out["failed_requests_total"] == 1
    (project_root / "x.zip").write_bytes(b"no")
    code, out = run_script(TRACE, "--root", str(project_root), "--trace", "x.zip")
    assert code == 1 and out["details"][0]["code"] == "TRACE_INVALID"


# ---------------------------------------------------------------- run e flaky

def _res(status="passed", message=None):
    out = {"status": status, "duration": 10, "retry": 0, "errors": []}
    if message is not None:
        out["error"] = {"message": message}
    return out


def _case(status, results, project="chromium", expected="passed"):
    return {"projectName": project, "expectedStatus": expected, "status": status,
            "results": results}


def _spec(title, line, tests, file="e2e/a.spec.ts"):
    return {"title": title, "file": file, "line": line, "column": 5, "tests": tests}


def _report(root, specs, errors=(), root_dir=None):
    file_suite = {"title": "e2e/a.spec.ts", "file": "e2e/a.spec.ts", "line": 0, "column": 0,
                  "specs": [], "suites": [{"title": "Ordini", "file": "e2e/a.spec.ts",
                                           "line": 3, "specs": specs}]}
    return json.dumps({"config": {"rootDir": root_dir or str(root / "tests")},
                       "suites": [file_suite], "errors": list(errors), "stats": {}})


def _three(root):
    return _report(root, [
        _spec("REQ-0010 lista", 4, [_case("expected", [_res()])]),
        _spec("REQ-0011 dettaglio", 8, [_case("expected", [_res()])]),
        _spec("REQ-0012 export", 12, [_case("unexpected", [
            _res("failed", "\x1b[31mError: expect(locator).toBeVisible()\x1b[39m failed")])]),
    ])


def test_run_results(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("npx", returncode=1, stdout=_three(project_root))
    status, extra, details = playwright.run(project_root, None, None)
    assert status == "fail"
    assert extra == {"passed": 2, "failed": 1, "skipped": 0, "flaky": 0,
                     "errors_outside_tests": 0}
    assert _codes(details) == ["TESTS_FAILED"]
    failed = details[0]
    assert failed.severity == "error" and failed.where == "tests/e2e/a.spec.ts:12"
    assert "Ordini › REQ-0012 export" in failed.message and "[chromium]" in failed.message
    assert "expect(locator).toBeVisible() failed" in failed.message
    assert "\x1b" not in failed.message
    argv, cwd = fake.calls[0]
    assert argv == ["npx", "--no-install", "playwright", "test", "--reporter=json"]
    assert cwd == project_root


def test_run_pass_skip_flaky(project_root, monkeypatch):
    report = _report(project_root, [
        _spec("REQ-0010 lista", 4, [_case("expected", [_res()])]),
        _spec("REQ-0011 ritenta", 8, [_case("flaky", [_res("failed", "boom"), _res()])]),
        _spec("REQ-0012 saltato", 12, [_case("skipped", [_res("skipped")], expected="skipped")]),
    ])
    FakeRunner(monkeypatch).set("npx", returncode=0, stdout=report)
    status, extra, details = playwright.run(project_root, None, None)
    assert status == "pass"
    assert extra == {"passed": 1, "failed": 0, "skipped": 1, "flaky": 1,
                     "errors_outside_tests": 0}
    assert _codes(details) == ["TEST_FLAKY"] and details[0].severity == "warning"


def test_run_path_outside_root_dir(project_root, monkeypatch, tmp_path):
    report = _report(project_root, [_spec("REQ-0012 x", 12, [_case("unexpected", [
        _res("failed", "boom")])])], root_dir=str(tmp_path / "altrove"))
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=report)
    _, _, details = playwright.run(project_root, None, None)
    assert details[0].where == "e2e/a.spec.ts:12"


def test_run_not_installed(project_root, monkeypatch):
    FakeRunner(monkeypatch)  # npx assente
    status, extra, details = playwright.run(project_root, None, None)
    assert status == "not_run" and _codes(details) == ["PLAYWRIGHT_NOT_INSTALLED"]
    FakeRunner(monkeypatch).set(
        "npx", returncode=1, stderr="npm error npx canceled due to missing packages and no YES "
        "option: [\"playwright@1.48.0\"]")
    status, _, details = playwright.run(project_root, None, None)
    assert status == "not_run" and _codes(details) == ["PLAYWRIGHT_NOT_INSTALLED"]
    browsers = _report(project_root, [_spec("REQ-0010 a", 4, [_case("unexpected", [_res(
        "failed", "browserType.launch: Executable doesn't exist at C:/ms-playwright/x")])])])
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=browsers)
    status, _, details = playwright.run(project_root, None, None)
    assert status == "not_run" and _codes(details) == ["PLAYWRIGHT_NOT_INSTALLED"]


def test_run_args(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("npx", stdout=_report(project_root, [
        _spec("REQ-0012 a", 4, [_case("expected", [_res()])])]))
    playwright.run(project_root, "REQ-0012", "chromium")
    argv = fake.calls[-1][0]
    assert argv[argv.index("--grep") + 1] == "REQ-0012"
    assert argv[argv.index("--project") + 1] == "chromium"
    playwright.run(project_root, "a;b", None)
    argv = fake.calls[-1][0]
    assert argv[argv.index("--grep") + 1] == "a;b" and "--project" not in argv
    calls = len(fake.calls)
    for project in ("chr omium", "a/b", "x" * 51, "", "-x", "è"):
        with pytest.raises(AvtError) as exc:
            playwright.run(project_root, None, project)
        assert exc.value.code == "ARGS_INVALID"
    for grep in ("-x", "a\x00b", "", "x" * 1001):
        with pytest.raises(AvtError) as exc:
            playwright.run(project_root, grep, None)
        assert exc.value.code == "ARGS_INVALID"
    assert len(fake.calls) == calls  # nessuno strumento avviato


def _repeated(root, passes_by_title, repeat=10, errors=()):
    specs = []
    for line, (title, passes) in enumerate(passes_by_title.items(), start=4):
        tests = []
        for i in range(repeat):
            ok = i < passes
            tests.append(_case("expected" if ok else "unexpected",
                               [_res() if ok else _res("failed", "boom")]))
        specs.append(_spec(title, line, tests))
    return _report(root, specs, errors)


def test_flaky(project_root, monkeypatch):
    report = _repeated(project_root, {"REQ-0001 instabile": 9, "REQ-0002 stabile": 10,
                                      "REQ-0003 rotto": 0})
    fake = FakeRunner(monkeypatch).set("npx", returncode=1, stdout=report)
    status, tests, details = playwright.flaky(project_root, ["e2e/a.spec.ts", "lista"], 10)
    assert status == "fail"
    argv = fake.calls[0][0]
    assert argv[:5] == ["npx", "--no-install", "playwright", "test", "--reporter=json"]
    assert argv[argv.index("--repeat-each") + 1] == "10" and "--retries=0" in argv
    assert argv[-2:] == ["e2e/a.spec.ts", "lista"]
    assert _codes(details) == ["FLAKY", "TESTS_FAILED"]
    assert "90%" in details[0].message and "REQ-0001" in details[0].message
    assert details[0].where == "tests/e2e/a.spec.ts:4"
    assert "REQ-0003" in details[1].message
    by_title = {t["title"]: t for t in tests}
    assert by_title["Ordini › REQ-0001 instabile"]["runs"] == 10
    assert by_title["Ordini › REQ-0001 instabile"]["passes"] == 9
    assert by_title["Ordini › REQ-0002 stabile"]["pass_rate"] == 1.0

    FakeRunner(monkeypatch).set("npx", stdout=_repeated(project_root, {"REQ-0002 s": 10}))
    status, tests, details = playwright.flaky(project_root, ["e2e/a.spec.ts"], 10)
    assert status == "pass" and details == [] and tests[0]["pass_rate"] == 1.0


def test_flaky_default_repeat_and_threshold(project_root, monkeypatch):
    # 3 ripetizioni di default, soglia 0.99: 2 su 3 e instabile
    fake = FakeRunner(monkeypatch).set("npx", returncode=1, stdout=_repeated(
        project_root, {"REQ-0001 a": 2}, repeat=3))
    status, _, details = playwright.flaky(project_root, ["a"], None)
    argv = fake.calls[0][0]
    assert argv[argv.index("--repeat-each") + 1] == "3"
    assert status == "fail" and _codes(details) == ["FLAKY"] and "66.6%" in details[0].message


def test_flaky_args(project_root, monkeypatch, tmp_path):
    fake = FakeRunner(monkeypatch).set("npx", stdout=_repeated(project_root, {"a": 1}, 1))
    for repeat in (0, -1, playwright.MAX_REPEAT + 1):
        with pytest.raises(AvtError) as exc:
            playwright.flaky(project_root, ["a"], repeat)
        assert exc.value.code == "ARGS_INVALID"
    for tests in ([], ["-x"], ["--grep=x"], ["a\x00b"], ["x" * 501],
                  ["t"] * (playwright.MAX_FLAKY_TESTS + 1)):
        with pytest.raises(AvtError) as exc:
            playwright.flaky(project_root, tests, 3)
        assert exc.value.code == "ARGS_INVALID"
    for outside in ("../fuori.spec.ts", str(tmp_path / "x.spec.ts:12"), "a/../../x.spec.ts"):
        with pytest.raises(AvtError) as exc:
            playwright.flaky(project_root, [outside], 3)
        assert exc.value.code == "INPUT_OUTSIDE_ROOT" and exc.value.status == "fail"
    assert fake.calls == []
    playwright.flaky(project_root, [str(project_root / "e2e" / "a.spec.ts:4")], 3)
    assert len(fake.calls) == 1


def test_report_garbage(project_root, monkeypatch):
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout="questo non e JSON")
    status, _, details = playwright.run(project_root, None, None)
    assert status == "error" and _codes(details) == ["TOOL_ERROR"]
    for stdout in ("[1, 2]", json.dumps({"suites": "x"}), "[" * 100_000 + "]" * 100_000,
                   json.dumps({"suites": [{"specs": [{"tests": 5}]}]})):
        FakeRunner(monkeypatch).set("npx", returncode=1, stdout=stdout)
        status, _, details = playwright.run(project_root, None, None)
        assert status == "error" and _codes(details) == ["TOOL_ERROR"], stdout[:40]
    deep: dict = {"title": "x", "specs": []}
    for _ in range(playwright.MAX_SUITE_DEPTH + 5):
        deep = {"title": "x", "specs": [], "suites": [deep]}
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=json.dumps({"suites": [deep]}))
    status, _, details = playwright.run(project_root, None, None)
    assert status == "error" and _codes(details) == ["TOOL_ERROR"]
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=_three(project_root),
                                truncated=True)
    status, _, details = playwright.run(project_root, None, None)
    assert status == "error" and _codes(details) == ["TOOL_ERROR"]
    FakeRunner(monkeypatch).set("npx", returncode=None, timed_out=True)
    status, _, details = playwright.run(project_root, None, None)
    assert status == "error" and _codes(details) == ["TOOL_TIMEOUT"]
    FakeRunner(monkeypatch).set("npx", returncode=None, stderr="Avvio non riuscito")
    status, _, details = playwright.run(project_root, None, None)
    assert status == "error" and _codes(details) == ["TOOL_ERROR"]


def test_report_noise_and_global_errors(project_root, monkeypatch):
    noisy = "[WebServer] avvio...\n" + _three(project_root) + "\n[WebServer] chiuso\n"
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=noisy)
    status, extra, _ = playwright.run(project_root, None, None)
    assert status == "fail" and extra["failed"] == 1
    empty = _report(project_root, [], errors=[{"message": "Error: No tests found"}])
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=empty)
    status, _, details = playwright.run(project_root, "REQ-9999", None)
    assert status == "not_run" and _codes(details) == ["NO_TESTS_RUN"]
    broken = _report(project_root, [], errors=[{"message": "SyntaxError in config"}])
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=broken)
    status, _, details = playwright.run(project_root, None, None)
    assert status == "error" and _codes(details) == ["TOOL_ERROR"]
    assert "SyntaxError" in details[0].message
    hook = _report(project_root, [_spec("REQ-0010 a", 4, [_case("expected", [_res()])])],
                   errors=[{"message": "Error in afterAll"}])
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=hook)
    status, _, details = playwright.run(project_root, None, None)
    assert status == "fail" and _codes(details) == ["RUN_ERROR"]


def test_report_bounds(project_root, monkeypatch):
    long = "T" * 5000
    specs = [_spec(f"{long}{i}", i + 1, [_case("unexpected", [_res("failed", "E" * 50_000)])])
             for i in range(1200)]
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=_report(project_root, specs))
    status, extra, details = playwright.run(project_root, None, None)
    assert status == "fail" and extra["failed"] == 1200
    assert len(details) == 1001 and details[-1].code == "DETAILS_TRUNCATED"
    assert all(len(d.message) <= 700 for d in details)
    monkeypatch.setattr(playwright, "MAX_REPORT_NODES", 50)
    status, _, details = playwright.run(project_root, None, None)
    assert status == "error" and _codes(details) == ["TOOL_ERROR"]


def test_parse_report(project_root):
    counts, tests = playwright.parse_report(_three(project_root))
    assert counts == {"passed": 2, "failed": 1, "skipped": 0, "flaky": 0}
    assert [t["status"] for t in tests] == ["passed", "passed", "failed"]
    assert tests[2]["file"] == "e2e/a.spec.ts" and tests[2]["line"] == 12
    with pytest.raises(AvtError) as exc:
        playwright.parse_report("nulla")
    assert exc.value.code == "TOOL_ERROR" and exc.value.status == "error"


def _main(path, monkeypatch, capsys, *argv):
    import importlib.util
    spec = importlib.util.spec_from_file_location("pw_script", PLUGIN / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr("sys.argv", [path, *argv])
    code = module.main()
    return code, json.loads(capsys.readouterr().out)


def test_run_script(project_root, monkeypatch, capsys):
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=_three(project_root))
    code, out = _main(RUN, monkeypatch, capsys, "--root", str(project_root), "--grep", "REQ")
    assert code == 1 and out["status"] == "fail"
    assert (out["passed"], out["failed"], out["skipped"], out["flaky"]) == (2, 1, 0, 0)
    assert out["details"][0]["code"] == "TESTS_FAILED"
    FakeRunner(monkeypatch)
    code, out = _main(RUN, monkeypatch, capsys, "--root", str(project_root))
    assert code == 3 and out["details"][0]["code"] == "PLAYWRIGHT_NOT_INSTALLED"
    code, out = _main(RUN, monkeypatch, capsys, "--root", str(project_root), "--project", "a b")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_flaky_script(project_root, monkeypatch, capsys):
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=_repeated(
        project_root, {"REQ-0001 a": 9, "REQ-0002 b": 10}))
    code, out = _main(FLAKY, monkeypatch, capsys, "--root", str(project_root),
                      "--tests", "e2e/a.spec.ts, lista", "--repeat", "10")
    assert code == 1 and out["status"] == "fail"
    assert out["repeat"] == 10 and out["threshold"] == 0.99 and out["tests_total"] == 2
    assert [d["code"] for d in out["details"]] == ["FLAKY"]
    code, out = _main(FLAKY, monkeypatch, capsys, "--root", str(project_root),
                      "--tests", "../x.spec.ts")
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"


def test_run_scripts_args_before_tools(run_script, project_root):
    code, out = run_script(RUN, "--root", str(project_root), "--project", "a;b")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(FLAKY, "--root", str(project_root), "--tests", "a", "--repeat", "0")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


# ---------------------------------------------------------------- fix round 1

def _cmd_launcher(monkeypatch, fake):
    """npx risolto in un lanciatore .cmd: il controllo di cmd.exe di `tools.run` vale."""
    from avt.openapi import check_argv

    def run(argv, cwd, timeout_s, env=None):
        check_argv(argv)
        return fake(argv, cwd, timeout_s, env)

    monkeypatch.setattr(playwright, "_npx", lambda root: ["C:/node/npx.cmd"])
    monkeypatch.setattr(playwright.tools, "run", run)


def test_cmd_launcher_refusal_is_error(project_root, monkeypatch):
    fake = FakeRunner().set("npx", stdout=_three(project_root))
    _cmd_launcher(monkeypatch, fake)
    with pytest.raises(AvtError) as exc:
        playwright.run(project_root, "REQ-0012|REQ-0013", None)
    assert exc.value.code == "ARGS_INVALID" and exc.value.status == "error"
    assert "cmd.exe" in exc.value.message
    with pytest.raises(AvtError) as exc:
        playwright.flaky(project_root, ["a&b"], 3)
    assert exc.value.code == "ARGS_INVALID" and exc.value.status == "error"
    assert fake.calls == []
    playwright.run(project_root, "REQ-001[23]", None)  # il ripiego documentato passa
    assert len(fake.calls) == 1


def test_npm_quiet_env(project_root, monkeypatch):
    seen = []
    fake = FakeRunner().set("npx", stdout=_three(project_root))
    monkeypatch.setattr(playwright.tools, "run",
                        lambda argv, cwd, t, env=None: (seen.append(env), fake(argv, cwd, t))[1])
    playwright.run(project_root, None, None)
    assert seen[0]["NPM_CONFIG_UPDATE_NOTIFIER"] == "false"
    assert seen[0]["PLAYWRIGHT_JSON_OUTPUT_NAME"] is None


def test_control_characters_refused(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("npx", stdout=_three(project_root))
    for grep in ("a" + chr(10) + "b", "a" + chr(13) + "b", "a" + chr(9) + "b",
                 chr(27) + "[31m"):
        with pytest.raises(AvtError) as exc:
            playwright.run(project_root, grep, None)
        assert exc.value.code == "ARGS_INVALID" and exc.value.status == "error"
    for value in ("a" + chr(10) + "b", "x" + chr(13), "a" + chr(7)):
        with pytest.raises(AvtError) as exc:
            playwright.flaky(project_root, [value], 3)
        assert exc.value.code == "ARGS_INVALID" and exc.value.status == "error"
    assert fake.calls == []


def test_not_installed_please_install(project_root, monkeypatch):
    FakeRunner(monkeypatch).set("npx", returncode=1, stderr=(
        "Error: Please install @playwright/test package to use Playwright Test."))
    status, _, details = playwright.run(project_root, None, None)
    assert status == "not_run" and _codes(details) == ["PLAYWRIGHT_NOT_INSTALLED"]


def test_flaky_rate_not_rounded(project_root, monkeypatch):
    results = [_res() for _ in range(20_000)] + [_res("failed", "boom")]
    report = _report(project_root, [_spec("REQ-0001 quasi", 4, [_case("flaky", results)])])
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=report)
    monkeypatch.setattr(playwright, "_pass_rate", lambda root: 1.0)
    status, tests, details = playwright.flaky(project_root, ["a"], 3)
    assert status == "fail" and _codes(details) == ["FLAKY"]
    assert "99.9%" in details[0].message and "100%" in details[0].message  # soglia 100%
    assert tests[0]["passes"] == 20_000 and tests[0]["runs"] == 20_001


def test_flaky_max_failures(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("npx", stdout=_repeated(project_root, {"a": 3}, 3))
    playwright.flaky(project_root, ["a"], 3)
    argv = fake.calls[0][0]
    assert "--max-failures=0" in argv and argv[-1] == "a"


def test_summaries_errors_outside_tests(project_root, monkeypatch, capsys):
    hook = _report(project_root, [_spec("REQ-0010 a", 4, [_case("expected", [_res()])])],
                   errors=[{"message": "Error in afterAll"}])
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=hook)
    code, out = _main(RUN, monkeypatch, capsys, "--root", str(project_root))
    assert code == 1 and out["errors_outside_tests"] == 1
    assert "0 test falliti" in out["summary"] and "1 errori fuori dai test" in out["summary"]
    FakeRunner(monkeypatch).set("npx", returncode=1, stdout=_repeated(
        project_root, {"REQ-0001 a": 10}, errors=[{"message": "x"}]))
    code, out = _main(FLAKY, monkeypatch, capsys, "--root", str(project_root),
                      "--tests", "a", "--repeat", "10")
    assert code == 1 and out["errors_outside_tests"] == 1
    assert "0 sempre falliti" in out["summary"]
    assert "1 errori fuori dai test" in out["summary"]
    assert [d["code"] for d in out["details"]] == ["RUN_ERROR"]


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


def test_lint_non_regular_and_unstatable_files_skipped(project_root, monkeypatch):
    body = "import { test, expect } from '@playwright/test';\n" \
           "test('REQ-0001 a', async ({ page }) => { expect(1).toBe(1); });\n"
    for name in ("a.spec.ts", "b.spec.ts", "c.spec.ts"):
        _write(project_root, f"e2e/{name}", body)
    _odd_lstat(monkeypatch, "b.spec.ts", "c.spec.ts")
    extra, details = playwright.lint(project_root, "e2e")
    skipped = {d.where: d.message for d in details if d.code == "FILE_SKIPPED"}
    assert "regolare" in skipped["e2e/b.spec.ts"]
    assert "illeggibile" in skipped["e2e/c.spec.ts"].lower()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO non disponibili")
def test_lint_real_fifo_skipped(project_root):
    _write(project_root, "e2e/a.spec.ts", "test('REQ-0001 a', () => { expect(1); });\n")
    os.mkfifo(project_root / "e2e" / "pipe.spec.ts")
    _, details = playwright.lint(project_root, "e2e")
    assert "e2e/pipe.spec.ts" in [d.where for d in details if d.code == "FILE_SKIPPED"]


def test_lint_accepts_file_and_trace_refuses_directory(project_root):
    """T1 e T2: `--path` accetta un file o una cartella; una cartella non e una traccia."""
    _write(project_root, "e2e/a.spec.ts", "test('REQ-0001 a', () => { expect(1); });\n")
    for arg in ("e2e", "e2e/a.spec.ts"):
        assert playwright.lint(project_root, arg)[0]["files"] == 1
    with pytest.raises(AvtError) as exc:
        playwright.trace_summary(project_root, "e2e")
    assert exc.value.code == "TRACE_NOT_FOUND" and exc.value.status == "fail"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="os.mkfifo assente")
def test_fifo_argument(project_root, run_script):
    os.mkfifo(project_root / "pipe")
    for args in ((LINT, "--path", "pipe"), (TRACE, "--trace", "pipe")):
        code, out = run_script(*args)
        assert code == 1 and out["status"] == "fail"
        assert out["details"][0]["code"] == "INPUT_UNREADABLE"


def test_lint_skips_keep_memory_bound(project_root, monkeypatch):
    """I file saltati dalla visita finiscono subito nei rilievi con tetto, non in una lista."""
    monkeypatch.setattr(playwright, "MAX_DETAILS", 3)
    for i in range(10):
        _write(project_root, f"e2e/f{i}.spec.ts", "")
    real = os.lstat

    def fake(path, *args, **kwargs):
        if os.fspath(path).endswith(".spec.ts"):
            raise PermissionError(13, "negato", os.fspath(path))
        return real(path, *args, **kwargs)
    monkeypatch.setattr(os, "lstat", fake)
    out = playwright._Details()
    assert playwright._test_files(project_root, project_root / "e2e", out) == []
    assert out.total == 10 and len(out.others) == 3 and len(out.ordered) == 4


@pytest.mark.skipif(os.name != "nt", reason="percorsi UNC solo su Windows")
@pytest.mark.parametrize("value", [r"\\host.invalid\share\a.spec.ts",
                                   "//host.invalid/share/a.spec.ts:12",
                                   r"\\?\UNC\host.invalid\share\a.spec.ts"])
def test_flaky_unc_filter_refused_without_filesystem_access(project_root, monkeypatch, value):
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
    with pytest.raises(AvtError) as exc:
        playwright._check_filters(project_root, [value])
    assert exc.value.code == "INPUT_OUTSIDE_ROOT" and exc.value.status == "fail"
    assert touched == []
