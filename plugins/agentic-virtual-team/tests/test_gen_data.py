"""`gen-data.py`: dati sintetici riproducibili da JSON Schema e contratti OpenAPI."""
import hashlib
import json
import os
import re
import time

import pytest
import yaml

from avt import gendata, piiscan
from avt.errors import AvtError
from avt.jsonschema_lite import Schemas

SCRIPT = "skills/test-data/scripts/gen-data.py"
ORDER = {
    "type": "object", "required": ["id", "stato", "righe", "email"], "additionalProperties": False,
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "codice": {"type": "string", "pattern": "^ORD-[0-9]{4}[A-Z]?$"},
        "stato": {"enum": ["bozza", "inviato", "chiuso"]},
        "email": {"type": "string", "format": "email"},
        "creato": {"type": "string", "format": "date-time"},
        "giorno": {"type": "string", "format": "date"},
        "note": {"type": ["string", "null"], "maxLength": 50},
        "totale": {"type": "number", "minimum": 0, "maximum": 9999.99, "multipleOf": 0.01},
        "righe": {"type": "array", "minItems": 1, "maxItems": 4, "items": {"$ref": "#/$defs/riga"}}},
    "$defs": {"riga": {"type": "object", "required": ["quantita"], "properties": {
        "quantita": {"type": "integer", "minimum": 1, "maximum": 99}, "omaggio": {"type": "boolean"}}}}}


def _save(root, schema, name="s.json"):
    (root / name).write_text(schema if isinstance(schema, str) else json.dumps(schema), encoding="utf-8")
    return name


def _gen(root, schema, seed=1, rows=20, edge=False, out=None):
    return gendata.generate(root, _save(root, schema) if not isinstance(schema, str) else schema,
                            seed, rows, edge, out)


def _rows(root, schema, **kw):
    status, extra, details = _gen(root, schema, **kw)
    assert status == "pass", details
    return extra["data"]


def _refused(root, schema, **kw):
    """Codici del rifiuto, sia come eccezione sia come rilievi."""
    try:
        status, extra, details = _gen(root, schema, **kw)
    except AvtError as exc:
        assert exc.status == "fail"
        return [exc.code]
    assert status == "fail" and "data" not in extra
    return [d.code for d in details if d.severity == "error"]


# ---------------------------------------------------------------- dati validi

@pytest.mark.parametrize("edge", [False, True])
def test_rows_respect_the_schema_and_have_no_personal_data(project_root, edge):
    rows = _rows(project_root, ORDER, rows=200, edge=edge)
    assert len(rows) >= 200 and len({json.dumps(r) for r in rows}) > 150
    for row in rows:
        assert Schemas(ORDER).violations(row, ORDER) == []
        assert row["email"].endswith("@example.com")
    assert piiscan.find(json.dumps(rows, ensure_ascii=False)) == []
    assert {r["stato"] for r in rows} == {"bozza", "inviato", "chiuso"}


@pytest.mark.parametrize("schema", [
    {"type": "integer"}, {"type": "integer", "minimum": -5, "maximum": -5}, {"type": "integer", "multipleOf": 1.5},
    {"type": "integer", "format": "int64"}, {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 0.001},
    {"type": "number", "minimum": 1e300}, {"type": "number", "multipleOf": 0.07, "maximum": -3},
    {"type": "string", "minLength": 7, "maxLength": 7}, {"type": "string", "maxLength": 0},
    {"type": "string", "pattern": "^[^@ ]+@[^@ ]+$"}, {"type": "string", "pattern": "^https?://"},
    {"type": "string", "pattern": "^(a|bb)+c$", "minLength": 9, "maxLength": 12},
    {"type": "string", "pattern": "^[à-ü]{3}$"}, {"type": "string", "pattern": "\\d{3}"},
    {"type": "string", "pattern": "^\\d+$", "minLength": 40}, {"type": "string", "pattern": "^$|^x{5}$"},
    {"type": "string", "format": "ipv4"}, {"type": "string", "format": "ipv6"},
    {"type": "string", "format": "uri"}, {"type": "string", "format": "byte"},
    {"type": "string", "format": "email", "maxLength": 15}, {"type": "string", "format": "password"},
    {"type": ["null", "boolean"]}, {"const": {"a": [1, None]}}, {"enum": [1, "a", None]},
    {"type": "array", "items": {"enum": [1, 2, 3]}, "uniqueItems": True, "minItems": 3},
    {"type": "array", "prefixItems": [{"type": "integer"}, {"type": "string"}], "items": False, "minItems": 2},
    {"type": "object", "additionalProperties": {"type": "integer"}, "minProperties": 2},
    {"type": "object", "patternProperties": {"^x-[a-z]{3}$": {"type": "integer"}},
     "additionalProperties": False, "minProperties": 1},
    {"type": "object", "required": ["libera"]},
    {"allOf": [{"properties": {"a": {"type": "integer"}}, "required": ["a"]},
               {"properties": {"a": {"minimum": 5}, "b": {"type": "string"}}, "required": ["b"]}]},
    {"oneOf": [{"type": "integer", "minimum": 0}, {"type": "integer", "maximum": 10}]},
    {"anyOf": [{"type": "string", "maxLength": 3}, {"type": "boolean"}]},
    {"type": "integer", "minimum": 0, "maximum": 3, "not": {"enum": [0, 1, 2]}}], ids=range(34))
@pytest.mark.parametrize("edge", [False, True])
def test_each_keyword(project_root, schema, edge):
    rows = _rows(project_root, schema, rows=30, edge=edge)
    assert len(rows) >= 30
    for row in rows:
        assert Schemas(schema).violations(row, schema) == []


def test_edge_cases_are_present(project_root):
    schema = {"type": "object", "required": ["nome"], "properties": {
        "nome": {"type": "string", "maxLength": 30}, "saldo": {"type": "number", "minimum": -10, "maximum": 10},
        "quantita": {"type": "integer", "minimum": 0}, "nato": {"type": "string", "format": "date"},
        "tag": {"type": "array", "maxItems": 3, "items": {"type": "string"}}}}
    _, extra, _ = _gen(project_root, schema, rows=1, edge=True)
    edge = extra["data"][1:]
    assert extra["edge_rows"] == len(edge) > 0
    names = [r["nome"] for r in edge]
    assert "" in names and any(len(n) == 30 for n in names)
    assert any(ord(c) > 0xFFFF for n in names for c in n) and any("'" in n and "<" in n for n in names)
    balances = [r.get("saldo") for r in edge]
    assert {0, 10, -10} <= set(balances)
    assert 0 in [r.get("quantita") for r in edge] and all(r.get("quantita", 0) >= 0 for r in edge)
    assert {"9999-12-31", "2000-02-29"} <= {r.get("nato") for r in edge}
    assert {0, 3} <= {len(r["tag"]) for r in edge if "tag" in r} and any(set(r) == {"nome"} for r in edge)


def test_edge_rows_try_another_branch(project_root):
    """Il ramo 0 di `oneOf` va scartato (null sta anche nell'ultimo): non e uno schema impossibile."""
    schema = {"oneOf": [{"enum": [None]}, {"type": "integer"}, {"enum": [None, "a"]}]}
    assert None not in _rows(project_root, schema, edge=True)


def test_unique_items_with_equal_edges(project_root):
    """Zero e minimo coincidono: il secondo elemento deve poter cambiare valore."""
    schema = {"type": "array", "minItems": 3, "uniqueItems": True,
              "items": {"type": "number", "minimum": 0.477, "maximum": 0.5}}
    assert all(len(set(row)) == len(row) >= 3 for row in _rows(project_root, schema, edge=True))


@pytest.mark.parametrize("text", [
    {"pattern": r"^[a-z0-9]+@[a-z]+\.[a-z]+$"}, {"pattern": r"^https?://[a-z]+\.com$"},
    {"format": "email", "minLength": 30}, {"format": "uri", "minLength": 80},
    {"format": "byte", "minLength": 100}, {"format": "byte", "minLength": 6, "maxLength": 8}],
    ids=["email", "url", "email-min", "uri-min", "byte-min", "byte-min-max"])
def test_common_patterns_and_long_formats(project_root, text):
    assert len(_rows(project_root, {"type": "string", **text})) >= 5


def test_recursive_optional_properties_stay_small(project_root):
    node = {"type": "object", "properties": {k: {"$ref": "#/$defs/n"} for k in "abcdefgh"}}
    rows = _rows(project_root, {"$defs": {"n": node}, "$ref": "#/$defs/n"}, edge=True)
    assert rows and max(len(json.dumps(row)) for row in rows) < 100_000


def test_huge_edge_case_is_declared(project_root):
    _, extra, details = _gen(project_root, {"type": "string", "maxLength": 10 ** 9}, edge=True)
    assert [(d.code, d.severity) for d in details] == [("EDGE_CASE_SKIPPED", "info")]


# ---------------------------------------------------------------- stessi byte

def test_same_bytes_for_any_hash_seed(project_root, run_script):
    _save(project_root, ORDER)
    args = ("--root", str(project_root), "--schema", "s.json", "--seed", "42", "--rows", "50", "--edge-cases")
    seen = set()
    for i, hash_seed in enumerate(("0", "1", "12345")):
        out = f"tests/data/o{i}.json"
        code, result = run_script(SCRIPT, *args, "--out", out, env={"PYTHONHASHSEED": hash_seed})
        assert code == 0 and result["path"] == out and "data" not in result
        data = (project_root / out).read_bytes()
        assert hashlib.sha256(data).hexdigest() == result["sha256"]
        seen.add(data)
    assert len(seen) == 1 and b"\r" not in seen.pop()


def test_bytes_are_frozen(project_root):
    """Cambia solo con `gendata.VERSION`: se fallisce senza un cambio voluto, i dati di test gia
    generati nei progetti non sono piu riproducibili."""
    _, extra, _ = _gen(project_root, ORDER, seed=42, rows=50, edge=True)
    assert (gendata.VERSION, extra["sha256"]) == (
        "1.0.0", "996e8a0bfe25030030cb83cd58f9a8dbe79b6974a16bd5092a080476f90048e3")


def test_seed_and_rows(project_root):
    ten = _rows(project_root, ORDER, seed=7, rows=10)
    assert _rows(project_root, ORDER, seed=7, rows=20)[:10] == ten
    assert _rows(project_root, ORDER, seed=8, rows=10) != ten


# ---------------------------------------------------------------- schemi non utilizzabili

@pytest.mark.parametrize("schema", [
    {"type": "string", "propertyNames": {}}, {"type": "string", "pattern": "(?=a)b"}, {"type": "testo"},
    {"$ref": "altro.json"}, {"$ref": "#/$defs/no"}, {}, {"title": "x"}, [], "", "{", "a: [",
    {"type": "object", "properties": {"a": {"if": {}}}}], ids=range(12))
def test_unusable_schema(project_root, schema):
    name = _save(project_root, schema)
    assert set(_refused(project_root, name)) == {"SCHEMA_INVALID"}


def test_unknown_format_is_a_note(project_root):
    status, _, details = _gen(project_root, {"type": "string", "format": "targa"})
    assert status == "pass" and [(d.code, d.severity) for d in details] == [("SCHEMA_KEYWORD_UNSUPPORTED", "info")]


@pytest.mark.parametrize("schema", [
    {"type": "integer", "minimum": 5, "maximum": 4}, {"type": "string", "minLength": 5, "maxLength": 4},
    {"type": "integer", "exclusiveMinimum": 1, "exclusiveMaximum": 2}, {"enum": []},
    {"allOf": [{"type": "string"}, {"type": "integer"}]}, {"type": "string", "pattern": "^a$", "minLength": 2},
    {"type": "array", "items": {"type": "boolean"}, "uniqueItems": True, "minItems": 3},
    {"type": "object", "required": ["a"], "additionalProperties": False}, {"not": {"type": "string"}, "type": "string"},
    {"type": "object", "maxProperties": 1, "required": ["a", "b"]},
    {"type": "object", "required": ["a"], "properties": {"a": {"$ref": "#"}}}, {"allOf": [{"$ref": "#"}]},
    {"type": "string", "pattern": "a$b"}], ids=range(13))
def test_impossible_constraints(project_root, schema):
    assert _refused(project_root, schema) == ["SCHEMA_INVALID"]


def test_recursive_schema_ends(project_root):
    tree = {"$ref": "#/$defs/nodo", "$defs": {"nodo": {"type": "object", "required": ["nome", "figli"], "properties": {
        "nome": {"type": "string"}, "figli": {"type": "array", "items": {"$ref": "#/$defs/nodo"}},
        "padre": {"$ref": "#/$defs/nodo"}}}}}
    assert any(r["figli"] for r in _rows(project_root, tree))
    either = {"$defs": {"e": {"oneOf": [{"type": "object", "required": ["s", "d"], "additionalProperties": False,
              "properties": {"s": {"$ref": "#/$defs/e"}, "d": {"$ref": "#/$defs/e"}}}, {"type": "integer"}]}},
              "$ref": "#/$defs/e"}
    assert len(_rows(project_root, either, edge=True)) > 20


@pytest.mark.parametrize("schema", [
    {"type": "string", "minLength": 10 ** 9}, {"type": "array", "minItems": 10 ** 9, "items": {"type": "null"}},
    {"type": "string", "pattern": "^a{4000}$", "minLength": 4000},
    {"type": "object", "minProperties": 10 ** 9}], ids=range(4))
def test_size_has_a_limit(project_root, schema):
    start = time.perf_counter()
    assert _refused(project_root, schema, rows=10_000)[0] in ("INPUT_TOO_LARGE", "SCHEMA_INVALID")
    assert time.perf_counter() - start < 60


@pytest.mark.parametrize("rows", [0, -1, 10_001])
def test_rows_limits(project_root, rows):
    with pytest.raises(AvtError) as exc:
        _gen(project_root, ORDER, rows=rows)
    assert exc.value.code == "ARGS_INVALID"


def test_time_is_linear_in_rows(project_root):
    def spent(rows):
        start = time.perf_counter()
        _gen(project_root, ORDER, rows=rows)
        return time.perf_counter() - start
    spent(10)
    assert spent(2000) < 25 * max(spent(200), 0.02)


# ---------------------------------------------------------------- dati personali

@pytest.mark.parametrize("schema", [
    {"type": "string", "enum": ["mario.rossi@gmail.com"]}, {"const": "+39 333 1234567"},
    {"type": "string", "pattern": "^\\+39 3[0-9]{9}$"},
    {"type": "object", "required": ["m@gmail.com"], "properties": {"m@gmail.com": {"type": "integer"}}}])
def test_schema_that_forces_personal_data(project_root, schema):
    with pytest.raises(AvtError) as exc:
        _gen(project_root, schema)
    assert exc.value.code == "PII_FOUND" and exc.value.status == "fail"
    assert "gmail" not in exc.value.message and "333" not in exc.value.message


def test_iban_and_card_patterns_give_invalid_numbers(project_root):
    schema = {"type": "object", "required": ["iban", "carta"], "properties": {
        "iban": {"type": "string", "pattern": "^IT[0-9]{2}[A-Z][0-9]{22}$"},
        "carta": {"type": "string", "pattern": "^4[0-9]{15}$"}}}
    for row in _rows(project_root, schema, rows=300):
        assert re.fullmatch("4[0-9]{15}", row["carta"]) and piiscan.find(json.dumps(row)) == []


# ---------------------------------------------------------------- contratti e file

def test_openapi_schema_by_pointer(project_root):
    doc = {"openapi": "3.0.3", "info": {"title": "t", "version": "1"}, "paths": {}, "components": {"schemas": {
        "Base": {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer", "format": "int32"}}},
        "Ordine": {"allOf": [{"$ref": "#/components/schemas/Base"}, {"type": "object", "properties": {
            "nota": {"type": "string", "nullable": True}}}]}}}}
    (project_root / "api.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")
    assert all(isinstance(r["id"], int) for r in _rows(project_root, "api.yaml#/components/schemas/Ordine"))
    with pytest.raises(AvtError) as exc:
        _gen(project_root, "api.yaml")
    assert exc.value.code == "SCHEMA_INVALID" and "Ordine" in exc.value.message
    assert _refused(project_root, "api.yaml#/components/schemas/No") == ["SCHEMA_INVALID"]
    _save(project_root, {"swagger": "2.0"}, "v2.json")
    with pytest.raises(AvtError) as exc:
        _gen(project_root, "v2.json#/definitions/A")
    assert (exc.value.code, exc.value.status) == ("CONTRACT_FORMAT_UNSUPPORTED", "not_run")


def test_yaml_dates_become_text(project_root):
    (project_root / "s.yaml").write_text("type: string\nenum: [2026-01-01]\n", encoding="utf-8")
    assert _rows(project_root, "s.yaml")[0] == "2026-01-01"


def test_input_limits(project_root, tmp_path):
    (tmp_path / "fuori.json").write_text("{}", encoding="utf-8")
    _save(project_root, " " * (5 * 2 ** 20 + 1), "enorme.json")
    assert _refused(project_root, "../fuori.json") == ["INPUT_OUTSIDE_ROOT"]
    assert _refused(project_root, "enorme.json") == ["INPUT_TOO_LARGE"]
    assert _refused(project_root, "no.json") == ["INPUT_NOT_FOUND"]
    try:
        os.symlink(tmp_path / "fuori.json", project_root / "link.json")
    except OSError:
        return
    assert _refused(project_root, "link.json") == ["INPUT_UNREADABLE"]


@pytest.mark.parametrize("out,code", [
    ("dati.json", "ARGS_INVALID"), ("tests/data/a.py", "ARGS_INVALID"), ("tests/data/../a.json", "ARGS_INVALID"),
    ("tests/data/nul.json", "ARGS_INVALID"), ("../a.json", "INPUT_OUTSIDE_ROOT")])
def test_output_only_in_tests_data(project_root, out, code):
    with pytest.raises(AvtError) as exc:
        _gen(project_root, ORDER, out=out)
    assert exc.value.code == code and not (project_root / "tests").exists()


def test_output_never_replaces_other_content(project_root):
    out = "tests/data/a.json"
    _gen(project_root, ORDER, out=out)
    first = (project_root / out).read_bytes()
    assert _gen(project_root, ORDER, out=out)[0] == "pass"
    assert _refused(project_root, ORDER, seed=2, out=out) == ["OUTPUT_EXISTS"]
    assert (project_root / out).read_bytes() == first


def test_generated_file_passes_pii_scan(project_root, run_script):
    _save(project_root, ORDER)
    root = ("--root", str(project_root))
    assert run_script(SCRIPT, *root, "--schema", "s.json", "--seed", "3", "--rows", "500", "--edge-cases",
                      "--out", "tests/data/a.json")[0] == 0
    assert run_script("skills/test-data/scripts/pii-scan.py", *root, "--path", "tests/data")[0] == 0
    assert run_script(SCRIPT, *root, "--schema", "s.json", "--rows", "5")[0] == 2  # il seme e obbligatorio
