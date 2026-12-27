"""`pii-scan.py`: dati personali nei file di test, senza mai mostrarne il valore."""
import json
import os
import random
import time
import uuid

import pytest

from avt import piiscan
from avt.errors import AvtError

SCRIPT = "skills/test-data/scripts/pii-scan.py"
IBAN = "IT60X0542811101000000123456"
CARD = "4242 4242 4242 4242"
TAX = "RSSMRA85T10A562S"
PHONE = "+39 333 1234567"
EMAIL = "mario.rossi@gmail.com"


def _write(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def _scan(root, *targets):
    status, extra, details = piiscan.scan(root, list(targets) or ["tests/data"])
    return status, extra, details


def _codes(details):
    return [d.code for d in details]


@pytest.mark.parametrize("kind,value", [("iban", IBAN), ("card", CARD), ("tax_code", TAX),
                                        ("phone", PHONE), ("email", EMAIL)])
def test_each_kind_is_found_and_never_shown(project_root, kind, value):
    _write(project_root, "tests/data/a.csv", f"id;x\n1;{value}\n")
    status, extra, details = _scan(project_root)
    assert status == "fail" and _codes(details) == ["PII_FOUND"]
    assert details[0].severity == "error" and details[0].where == "tests/data/a.csv:2"
    assert extra["found"] == {kind: 1}
    shown = json.dumps([extra, [d.__dict__ for d in details]])
    for piece in value.replace("@", " ").split():
        assert piece not in shown
    assert "gmail" not in shown and "3456" not in shown and "4567" not in shown


@pytest.mark.parametrize("domain", [
    "example.com", "example.org", "example.net", "mail.example.com", "a.test", "x.example",
    "y.invalid", "localhost", "EXAMPLE.COM", "example.com."])
def test_reserved_domains_are_not_personal(project_root, domain):
    _write(project_root, "tests/data/a.json", json.dumps({"e": f"utente@{domain}"}))
    assert _scan(project_root)[0] == "pass"


@pytest.mark.parametrize("domain", [
    "example.com.evil.it", "notexample.com", "example.co", "test.it", "a.b.c.d.e.f.g.h.test.it",
    "localhost.it"])
def test_similar_domains_are_personal(project_root, domain):
    _write(project_root, "tests/data/a.json", json.dumps({"e": f"utente@{domain}"}))
    assert _scan(project_root)[0] == "fail"


def test_long_local_part_beside_another_address(project_root):
    text = f"{'m' * 90}@gmail.com,finto@example.com"
    _write(project_root, "tests/data/a.txt", text)
    assert _scan(project_root)[0] == "fail"


def _kinds(text):
    return [kind for _, _, kind in piiscan.find(text)]


@pytest.mark.parametrize("text", [
    "2026-12-03", "03-12-2026 10:15", "31-12-2026 23:59:59", "03.12.2026 10:15", "0.123456789", "3.141592653",
    "45.0612345678", "331.1234567", "0.3331234567", "1700000000000", "1700000000000000", "logo@2x.png",
    "icona@dark.svg", "react@18.2.0", "constructor(@Inject() x", "git@github.com:a/b.git",
    "ssh://git@github.com/a", "postgresql://u:p@db:5432/x", "https://x.io/@scope/pkg", "npm/@babel/core", "a @ b",
    "id-3331234567", "a3331234567", "3331234567-1", "33312345678", "3111234567", "1234567812345670",
    "4006381333931", "5500 0000 0000 0005", "d41d8cd98f00b204e9800998ecf8427e", "mario@test"])
def test_ordinary_values_are_not_personal(text):
    assert _kinds(text) == []


@pytest.mark.parametrize("text,kind", [
    ("333/1234567", "phone"), ("(333) 1234567", "phone"), ("+39 333 1234567", "phone"),
    ("00393331234567", "phone"), ("+39 02 123456", "phone"), ("0039 02-1234567", "phone"),
    ("(+39) 347.123.4567", "phone"), ("3331234567", "phone"), ("333 12 34 567", "phone"),
    ("333-123-4567", "phone"), ('"3331234567",', "phone"), ("chiama 3331234567.", "phone"),
    ("3331234567 12", "phone"),
    ("rssmra85t10a562s", "tax_code"), ("it60x0542811101000000123456", "iban"),
    ("IT60 X054 2811 1010 0000 0123 456 nota", "iban"), ("IT60-X054-2811-1010-0000-0123-456", "iban"),
    ("DE89370400440532013000", "iban"), ("NO9386011117947", "iban"),
    ("4111111111111111", "card"), ("4111.1111.1111.1111", "card"), ("378282246310005", "card"),
    ("3782 822463 10005", "card"), ("5555555555554444", "card"), ("2223003122003222", "card"),
    ("6011111111111117", "card"), ("30569309025904", "card"), ("1 2 3 4111 1111 1111 1111", "card"),
    ("mario%40rossi.it", "email"), ('"mario\\u0040rossi.it"', "email"), ("mario@rossi.it.", "email"),
    ("mario@rossi.it:pass", "email"), ("mario@2x.it", "email"), ("legit@rossi.it:x", "email"),
    ("mario@xn--caff-8oa.xn--p1ai", "email"), ("a@example.com,mario@rossi.it", "email")])
def test_personal_values_are_found(text, kind):
    assert _kinds(text) == [kind]


@pytest.mark.parametrize("make,limit", [
    (lambda r: str(1_700_000_000_000 + r.randrange(10 ** 11)), 0),
    (lambda r: "%.10f" % r.uniform(36, 47), 0), (lambda r: "%.9f" % r.random(), 0),
    (lambda r: "%040x" % r.getrandbits(160), 1e-4), (lambda r: "%064x" % r.getrandbits(256), 1e-4),
    (lambda r: "%032x" % r.getrandbits(128), 1e-4), (lambda r: str(uuid.UUID(int=r.getrandbits(128))), 1e-4)],
    ids=["epoch-ms", "coordinate", "decimali", "sha1", "sha256", "md5", "uuid"])
def test_false_alarm_rate(make, limit):
    rng = random.Random(1)
    assert sum(bool(_kinds(make(rng))) for _ in range(20_000)) / 20_000 <= limit


def test_clean_file_passes_and_counts(project_root):
    _write(project_root, "tests/data/a.json", '[{"id": 1, "nome": "tavolo"}]')
    status, extra, details = _scan(project_root)
    assert (status, details) == ("pass", []) and extra["files"] == 1 and extra["found"] == {}


def test_empty_folder_is_not_run(project_root):
    (project_root / "tests/data").mkdir(parents=True)
    status, _, details = _scan(project_root)
    assert status == "not_run" and _codes(details) == ["NO_FILES"]


@pytest.mark.parametrize("name,data", [("a.png", b"\x89PNG\x00\x00"), ("b.txt", b"a" * (5 * 2 ** 20 + 1))],
                         ids=["binario", "enorme"])
def test_binary_and_huge_files_are_declared_and_never_pass(project_root, name, data):
    _write(project_root, f"tests/data/{name}", data)
    _write(project_root, "tests/data/ok.txt", "tavolo")
    status, extra, details = _scan(project_root)
    assert status == "not_run" and _codes(details) == ["FILE_SKIPPED"]
    assert details[0].where == f"tests/data/{name}" and extra["files"] == 1
    _write(project_root, "tests/data/z.txt", EMAIL)
    assert _scan(project_root)[0] == "fail"  # il dato trovato vince sul file saltato


def test_nul_after_the_probe_is_still_binary(project_root):
    _write(project_root, "tests/data/a.txt", b"a" * 9000 + b"\x00")
    assert _scan(project_root)[0] == "not_run"


def test_utf16_and_latin1_text_is_read(project_root):
    _write(project_root, "tests/data/a.csv", f"x;{EMAIL}".encode("utf-16"))
    _write(project_root, "tests/data/b.csv", f"citt\xe0;{EMAIL}".encode("latin-1"))
    status, extra, _ = _scan(project_root)
    assert status == "fail" and extra["found"] == {"email": 2} and extra["files"] == 2


def test_links_are_declared(project_root, tmp_path):
    outside = _write(tmp_path, "fuori.txt", EMAIL)
    (project_root / "tests/data").mkdir(parents=True)
    _write(project_root, "tests/data/ok.txt", "tavolo")
    try:
        os.symlink(outside, project_root / "tests/data/link.txt")
    except OSError:
        pytest.skip("collegamenti non permessi")
    status, _, details = _scan(project_root)
    assert status == "not_run" and _codes(details) == ["FILE_SKIPPED"]
    with pytest.raises(AvtError) as exc:
        _scan(project_root, "tests/data/link.txt")
    assert exc.value.code == "INPUT_UNREADABLE"


def test_personal_data_in_a_file_name_is_found_and_hidden(project_root):
    _write(project_root, f"tests/data/{EMAIL}/a.png", b"\x00")
    status, _, details = _scan(project_root)
    assert status == "fail" and set(_codes(details)) == {"PII_FOUND", "FILE_SKIPPED"}
    assert "mario" not in json.dumps([d.__dict__ for d in details])


def test_walk_limit_is_declared(project_root, monkeypatch):
    monkeypatch.setattr(piiscan, "MAX_ENTRIES", 2)
    for name in "abc":
        _write(project_root, f"tests/data/{name}.txt", "tavolo")
    status, _, details = _scan(project_root)
    assert status == "not_run" and _codes(details) == ["WALK_TRUNCATED"]


def test_same_file_twice_counts_once(project_root):
    _write(project_root, "tests/data/a.txt", EMAIL)
    status, extra, details = _scan(project_root, "tests/data", "tests/data/a.txt")
    assert status == "fail" and extra["files"] == 1 and len(details) == 1


@pytest.mark.parametrize("line", [
    f"{EMAIL} ", f"{IBAN} ", "@", "a@", "0 ", "4242 ", "a@b ", ".", "a.", "IT60 ", "@a", "@a.", "+39 ", "333 ", "%40a.b", "IT60"])
def test_linear_time_on_one_huge_line(project_root, line):
    _write(project_root, "tests/data/a.txt", line * (4 * 2 ** 20 // len(line)))
    start = time.perf_counter()
    _scan(project_root)
    assert time.perf_counter() - start < 20


def test_cli(project_root, run_script):
    _write(project_root, "tests/data/a.txt", EMAIL)
    base = ("--root", str(project_root), "--path")
    code, out = run_script(SCRIPT, *base, "tests/data")
    assert code == 1 and out["details"][0]["code"] == "PII_FOUND" and EMAIL not in json.dumps(out)
    assert run_script(SCRIPT, *base, "assente")[1]["details"][0]["code"] == "PATH_NOT_FOUND"
    assert run_script(SCRIPT, *base, "..")[1]["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
    assert run_script(SCRIPT, "--root", str(project_root))[0] == 2
