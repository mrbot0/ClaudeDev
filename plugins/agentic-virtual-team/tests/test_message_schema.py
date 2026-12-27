"""`message-schema.py`: messaggi di esempio contro un JSON Schema."""
import json
import os

import pytest

from avt import messages

SCRIPT = "skills/integration-engineering/scripts/message-schema.py"
SCHEMA = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object",
          "required": ["id", "tipo"], "additionalProperties": False,
          "properties": {"id": {"type": "integer"}, "tipo": {"const": "OrderCreated"}}}
GOOD = {"id": 1, "tipo": "OrderCreated"}


def _write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def _run(root, samples="campioni", schema="s.json"):
    status, details, extra = messages.check(root, schema, samples)
    return status, [d.code for d in details], details, extra


def test_valid_messages(project_root):
    _write(project_root, "s.json", SCHEMA)
    _write(project_root, "campioni/a.json", GOOD)
    _write(project_root, "campioni/sotto/b.json", GOOD)
    status, codes, _, extra = _run(project_root)
    assert (status, codes) == ("pass", []) and extra["messages_checked"] == 2


@pytest.mark.parametrize("message,text", [
    ({"id": "segreto", "tipo": "OrderCreated"}, "id: atteso integer"), ({"id": 1}, "tipo"),
    ({**GOOD, "extra": 1}, "extra"), ("", "JSON"), ("{", "JSON"), ('{"id": NaN}', "JSON"),
    ("[" * 100_000, "JSON")],
    ids=["tipo", "manca", "in_piu", "vuoto", "tronco", "nan", "profondo"])
def test_invalid_messages(project_root, message, text):
    _write(project_root, "s.json", SCHEMA)
    _write(project_root, "campioni/a.json", message)
    _write(project_root, "campioni/b.json", GOOD)
    status, codes, details, _ = _run(project_root)
    assert status == "fail" and codes == ["MESSAGE_INVALID"]
    assert details[0].where == "campioni/a.json" and text in details[0].message
    assert "segreto" not in details[0].message


def test_yaml_schema(project_root):
    _write(project_root, "s.yaml", "type: object\nrequired: [id]\n")
    _write(project_root, "campioni/a.json", {})
    assert _run(project_root, schema="s.yaml")[0] == "fail"


@pytest.mark.parametrize("schema,status,code", [
    ({"type": "object", "if": {}}, "not_run", "SCHEMA_KEYWORD_UNSUPPORTED"),
    ({"type": "oggetto"}, "fail", "SCHEMA_INVALID"), ({}, "fail", "SCHEMA_INVALID"),
    ({"title": "vuoto"}, "fail", "SCHEMA_INVALID"),
    ({"definitions": {"O": {"type": "object"}}}, "fail", "SCHEMA_INVALID"),
    ({"properties": {}, "required": []}, "fail", "SCHEMA_INVALID"),
    ({"properties": {"a": {"description": "x"}}, "additionalProperties": True}, "fail",
     "SCHEMA_INVALID"),
    ({"anyOf": [{"type": "object"}, {}]}, "fail", "SCHEMA_INVALID"),
    ({"$defs": {"O": {"title": "x"}}, "$ref": "#/$defs/O"}, "fail", "SCHEMA_INVALID"),
    ({"minLength": 0, "format": "colore"}, "fail", "SCHEMA_INVALID"), ("", "fail", "SCHEMA_INVALID"),
    ("{", "fail", "SCHEMA_INVALID"), ("[]", "fail", "SCHEMA_INVALID"),
    ({"asyncapi": "3.0.0"}, "not_run", "CONTRACT_FORMAT_UNSUPPORTED"),
    ({"openapi": "3.1.0"}, "not_run", "CONTRACT_FORMAT_UNSUPPORTED")])
def test_schema_problems(project_root, run_script, schema, status, code):
    _write(project_root, "s.json", schema)
    _write(project_root, "campioni/a.json", GOOD)
    _, out = run_script(SCRIPT, "--schema", "s.json", "--samples", "campioni")
    assert out["status"] == status and out["details"][0]["code"] == code


def test_no_samples_is_not_a_success(project_root):
    _write(project_root, "s.json", SCHEMA)
    _write(project_root, "campioni/leggimi.txt", "x")
    status, codes, details, _ = _run(project_root)
    assert status == "not_run" and codes == ["FILE_SKIPPED", "NO_SAMPLES"]


def test_huge_message(project_root):
    _write(project_root, "s.json", SCHEMA)
    _write(project_root, "campioni/a.json", '"' + "a" * 5_300_000 + '"')
    status, codes, _, _ = _run(project_root)
    assert status == "fail" and codes == ["INPUT_TOO_LARGE"]


def test_too_many_values(project_root):
    _write(project_root, "s.json", {"items": {"type": "integer"}})
    _write(project_root, "campioni/a.json", "[" + "1," * 1_100_000 + "1]")
    status, codes, _, _ = _run(project_root)
    assert status == "fail" and codes == ["INPUT_TOO_LARGE"]


def test_links_are_not_followed(project_root, tmp_path):
    _write(project_root, "s.json", SCHEMA)
    _write(project_root, "campioni/a.json", GOOD)
    (tmp_path / "fuori.json").write_text("{", encoding="utf-8")
    try:
        os.symlink(tmp_path / "fuori.json", project_root / "campioni/b.json")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    status, codes, _, _ = _run(project_root)
    assert status == "pass" and codes == ["FILE_SKIPPED"]


@pytest.mark.parametrize("schema,samples,code", [
    ("../s.json", "campioni", "INPUT_OUTSIDE_ROOT"), ("s.json", "..", "INPUT_OUTSIDE_ROOT"),
    ("manca.json", "campioni", "INPUT_NOT_FOUND"), ("s.json", "manca", "PATH_NOT_FOUND"),
    ("s.json", "campioni/a.json", "PATH_NOT_FOUND")])
def test_bad_paths(project_root, run_script, schema, samples, code):
    _write(project_root, "s.json", SCHEMA)
    _write(project_root, "campioni/a.json", GOOD)
    exit_code, out = run_script(SCRIPT, "--schema", schema, "--samples", samples)
    assert exit_code == 1 and out["details"][0]["code"] == code
