"""Registrazioni ripulite prima di diventare casi (Q13)."""
import json
import subprocess
import time

import pytest

SCRIPT = "skills/port-equivalence/scripts/input-capture.py"


@pytest.fixture
def capture(project_root, run_script):
    def _run(lines, out="casi", raw=False):
        text = lines if raw else "\n".join(json.dumps(x, ensure_ascii=False) for x in lines)
        (project_root / "reg.jsonl").write_text(text, encoding="utf-8")
        code, data = run_script(SCRIPT, "--source", "reg.jsonl", "--out", out)
        folder = project_root / out
        files = {p.name: p.read_text(encoding="utf-8") for p in sorted(folder.iterdir())} if folder.is_dir() else {}
        return code, data, files
    return _run


def codes(data):
    return {d["code"] for d in data["details"]}


def test_email_and_secret_are_replaced(capture):
    code, data, files = capture(
        '{"input": {"email": "mario.rossi@azienda.it", "password": "Segreta123", "n": 1.10}}\n'
        '{"input": "da mario.rossi@azienda.it a luca@azienda.it token=abcdef123456"}', raw=True)
    text = "".join(files.values())
    assert code == 0, data
    assert "azienda" not in text and "Segreta123" not in text and "abcdef123456" not in text
    first = json.loads(files["case-0001.json"])
    assert first["email"] in files["case-0002.txt"]  # stesso valore, stesso segnaposto
    assert "1.10" in files["case-0001.json"]  # il numero resta scritto com'era
    assert len({w for w in files["case-0002.txt"].split() if "@" in w}) == 2
    assert "NAMES_NOT_CHECKED" in codes(data)
    assert "azienda" not in json.dumps(data) and "Segreta123" not in json.dumps(data)


def test_other_kinds_numbers_and_keys(capture):
    code, data, files = capture([{"input": {
        "tel": 3331234567, "iban": "IT60X0542811101000000123456", "cf": "RSSMRA85T10A562S",
        "carta": "4111 1111 1111 1111", "anna@azienda.it": 1, "pin_token": 12345}}])
    assert code == 0, data
    text = files["case-0001.json"]
    for secret in ("3331234567", "IT60", "RSSMRA", "4111", "anna", "12345"):
        assert secret not in text
    assert isinstance(json.loads(text)["tel"], int)


def test_json_inside_a_text_stays_json(capture):
    inner = '{"password": "Segreta123", "a": 1}'
    code, _, files = capture([{"input": inner}, {"input": '{"a":  1}'}])
    assert code == 0
    assert json.loads(files["case-0001.txt"])["a"] == 1 and "Segreta123" not in files["case-0001.txt"]
    assert files["case-0002.txt"] == '{"a":  1}'  # niente da togliere: identico


def test_leftover_data_blocks_everything(capture, monkeypatch, project_root):
    from avt import inputcapture
    (project_root / "reg.jsonl").write_text('{"input": "a"}\n{"input": "x@azienda.it"}\n', encoding="utf-8")
    monkeypatch.setattr(inputcapture.Anonymizer, "text", lambda self, value: value)
    status, _, details = inputcapture.capture(project_root, "reg.jsonl", "casi")
    assert status == "fail" and [d.code for d in details] == ["PII_NOT_REMOVED"]
    assert "azienda" not in details[0].message
    assert not (project_root / "casi").exists()


def test_duplicates_are_dropped(capture):
    code, data, files = capture([{"input": "a"}, {"input": "a"}, {"input": "b"}])
    assert code == 0 and len(files) == 2 and data["duplicates"] == 1


@pytest.mark.parametrize("text", ["{", '{"altro": 1}', "[1]", '{"input": 1, "input": 2}', '{"input": "\\ud800"}'])
def test_malformed_line_writes_nothing(capture, text):
    code, data, files = capture('{"input": "x"}\n' + text, raw=True)
    assert code == 1 and codes(data) == {"INPUT_INVALID"} and files == {}


def test_empty_recording(capture):
    code, data, files = capture("\n\n", raw=True)
    assert code == 3 and codes(data) == {"NO_FILES"} and files == {}


def test_existing_folder_and_outside_root(capture, project_root, run_script):
    (project_root / "casi").mkdir()
    (project_root / "casi" / "vecchio.txt").write_text("x", encoding="utf-8")
    code, data, _ = capture([{"input": "a"}])
    assert code == 1 and codes(data) == {"OUTPUT_EXISTS"}
    code, data = run_script(SCRIPT, "--source", "reg.jsonl", "--out", "../fuori")
    assert code == 1 and codes(data) == {"INPUT_OUTSIDE_ROOT"}
    code, data = run_script(SCRIPT, "--source", "../reg.jsonl", "--out", "x")
    assert code == 1 and codes(data) == {"INPUT_OUTSIDE_ROOT"}


SID = "a8f3e2b19c7d6e5f"


@pytest.mark.parametrize("value", [
    {"cookie": f"sid={SID}; theme=x"}, {"session_id": SID}, json.dumps({"session_id": SID}), {"JSESSIONID": [SID]}, {"pin": "12345", "a": SID[:0]},
    {"cookies": {"sid": SID}}, {"headers": [{"name": "Cookie", "value": f"sid={SID}"}]}, {"x": {"session_id": SID}},
    {"Authorization": f"Basic {SID}"}, {"x": json.dumps({"JSESSIONID": SID})}, f"Cookie: sid={SID}; theme=x"])
def test_session_and_cookie_values_are_removed(capture, value):
    code, data, files = capture([{"input": value}])
    assert code == 0, data
    assert "12345" not in "".join(files.values())
    assert SID not in "".join(files.values()) and SID not in json.dumps(data)


def test_leftover_secret_blocks_everything(project_root, monkeypatch):
    from avt import inputcapture
    (project_root / "reg.jsonl").write_text(json.dumps({"input": {"a": {"session_id": [SID]}}}), encoding="utf-8")
    monkeypatch.setattr(inputcapture.Anonymizer, "_is_secret_name", lambda self, key: False)
    status, extra, _ = inputcapture.capture(project_root, "reg.jsonl", "coperti")  # il controllo finale lo copre
    assert status == "pass" and extra["secret_keys"] == {"session_id": 1}
    assert SID not in (project_root / "coperti" / "case-0001.json").read_text(encoding="utf-8")
    monkeypatch.setattr(inputcapture.Anonymizer, "leftovers", lambda self, node, name="": node)
    status, _, details = inputcapture.capture(project_root, "reg.jsonl", "casi")
    assert status == "fail" and [d.code for d in details] == ["PII_NOT_REMOVED"] and SID not in details[0].message
    assert not (project_root / "casi").exists()


CLAIM = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"


def test_honest_recordings_are_not_blocked(capture):
    code, data, files = capture([{"input": {CLAIM: "mario@acme.it"}}, {"input": {"http://schema.org/id": "@id"}},
                                 {"input": {"mysql_args": "-P 3306", "n": 1}}])
    assert code == 0, data
    one, two, three = (json.loads(text) for text in files.values())
    assert one == {CLAIM: "persona1@anonimo.example"} and two == {"http://schema.org/id": "@id"}
    assert three == {"mysql_args": "***", "n": 1}  # il residuo si copre e si conta
    assert data["secrets"] == 1 and data["secret_keys"] == {"mysql_args": 1}


def test_leftover_inside_json_text_is_covered(capture):
    code, data, files = capture([{"input": json.dumps({"mysql_args": "-P 3306", "n": 1})}])
    assert code == 0 and json.loads(files["case-0001.txt"]) == {"mysql_args": "***", "n": 1}


def test_covered_keys_are_listed(capture):
    long = "x" * 100 + "_token"
    code, data, _ = capture([{"input": {"authorization_amount": 120, "password": {"a": "x", "b": "y"}}},
                             {"input": {"authorization_amount": 7, "mario@acme.it token": "z", long: "w",
                                        "headers": [{"name": "Cookie", "value": "a=b"}]}}])
    assert code == 0, data
    keys = data["secret_keys"]
    assert keys["authorization_amount"] == 2 and keys["password"] == 2 and keys["Cookie"] == 1
    assert "acme" not in json.dumps(data) and all(len(key) <= 80 for key in keys)
    assert sum(keys.values()) == 7


def test_leftover_in_a_text_does_not_wipe_the_text(capture):
    """Il segnaposto di un'email dopo «password» sembra a sua volta una password."""
    code, data, files = capture([{"input": "ordine 7, password mario@acme.it\nriga due"}])
    assert code == 0 and files["case-0001.txt"].startswith("ordine 7, password ***"), files
    assert files["case-0001.txt"].endswith("\nriga due") and data["secrets"] == 1


@pytest.mark.parametrize("value", [
    {"rawHeaders": ["Accept", "*/*", "Cookie", f"sid={SID}", "Host", "x"]}, {"headers": [["Cookie", f"sid={SID}"], ["Host", "x"]]},
    [["Set-Cookie", [f"sid={SID}", "a=b"]]], ["session_id", SID], json.dumps({"h": ["X-Session-Id", SID]}),
    ["password", SID], ["pin", 73914]])
def test_name_and_value_in_a_list(capture, value):
    code, data, files = capture([{"input": value}])
    text = "".join(files.values())
    assert code == 0 and SID not in text and "73914" not in text and data["secrets"] >= 1, files
    assert ("Host" in text) == ("Host" in json.dumps(value))


def test_private_key_split_in_lines_is_covered(capture):
    value = {"righe": ["-----BEGIN PRIVATE KEY-----", f"MIIEvQ{SID}", "-----END PRIVATE KEY-----"], "n": 1}
    code, data, cases = capture([{"input": value}])
    assert code == 0 and SID not in json.dumps([data, cases])


def test_sentence_in_a_list_is_not_a_name(capture):
    value = ["non trovo più il cookie", "apri le impostazioni", "Cookie", "token", "resta"]
    code, _, files = capture([{"input": value}])
    assert code == 0 and json.loads(files["case-0001.json"]) == [*value[:3], "***", "resta"]


def test_final_check_reads_names_in_a_list(project_root, monkeypatch):
    from avt import inputcapture
    (project_root / "reg.jsonl").write_text(json.dumps({"input": ["password", "Segreta123"]}), encoding="utf-8")
    monkeypatch.setattr(inputcapture.Anonymizer, "_is_secret_name", lambda self, key: False)
    status, extra, _ = inputcapture.capture(project_root, "reg.jsonl", "coperti")
    assert status == "pass" and extra["secret_keys"] == {"password": 1}
    monkeypatch.setattr(inputcapture.Anonymizer, "leftovers", lambda self, node, name="": node)
    status, _, details = inputcapture.capture(project_root, "reg.jsonl", "casi")
    assert status == "fail" and [d.code for d in details] == ["PII_NOT_REMOVED"]


def test_looking_for_names_is_linear():
    from avt import inputcapture
    for text in ("cookie" * 15_000, "cookie-" * 13_000, "token" + "a" * 90_000, "cookie" + "'" * 90_000):
        start = time.monotonic()
        inputcapture.visible(text)
        inputcapture.may_hide_secret(text)
        assert time.monotonic() - start < 2, text[:20]
    assert "Zk9vQ2rT" not in inputcapture.visible("cookie_" + "x" * 60 + ": Zk9vQ2rT")


def test_recording_that_git_would_commit_is_declared(capture, project_root):
    lines = [{"input": "a@example.com"}]
    assert "FOLDER_NOT_IGNORED" not in codes(capture(lines, out="uno")[1])  # non è un repository
    subprocess.run(["git", "init", "-q", str(project_root)], check=True)
    code, data, files = capture(lines, out="due")
    found = [d for d in data["details"] if d["code"] == "FOLDER_NOT_IGNORED"]
    assert code == 0 and {d["where"] for d in found} == {"reg.jsonl", "due"}
    assert all(d["severity"] == "warning" and "git add" in d["message"] for d in found)
    assert files["case-0001.txt"] == "a@example.com"  # un dominio riservato agli esempi non è di nessuno
    (project_root / ".gitignore").write_text("reg.jsonl\n/tre/\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(project_root), "add", "-f", "reg.jsonl"], check=True)
    message, = [d["message"] for d in capture(lines, out="tre")[1]["details"] if d["code"] == "FOLDER_NOT_IGNORED"]
    assert "git rm -r --cached" in message  # già seguito: `.gitignore` non lo toglie
    subprocess.run(["git", "-C", str(project_root), "rm", "-q", "--cached", "reg.jsonl"], check=True)
    assert "FOLDER_NOT_IGNORED" not in codes(capture(lines, out="tre")[1])


@pytest.mark.parametrize("text", ["('password', 'Zk9vQ2rT')", "riga ('api_key', 'Zk9vQ2rT') fine"])
def test_pair_on_one_line_is_not_shown(text):
    from avt import inputcapture
    assert "Zk9vQ2rT" not in inputcapture.visible(text) or inputcapture.may_hide_secret(text)
