import json
import os
import struct
import time
import types
import zipfile

import pytest

from avt import playwright
from avt.errors import AvtError

LINT = "skills/playwright-testing/scripts/pw-lint.py"
TRACE = "skills/playwright-testing/scripts/pw-trace-summary.py"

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
