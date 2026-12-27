"""`avt.jsonschema_lite`: validatore di un sottoinsieme dichiarato di JSON Schema."""
import datetime
import time

import pytest

from avt import jsonschema_lite as js
from avt.errors import AvtError


def bad(value, schema, document=None, **kw):
    """Le parole chiave violate da `value`."""
    return [v.keyword for v in js.Schemas(document).violations(value, schema, **kw)]


def found(schema, document=None):
    return [(p.kind, p.keyword) for p in js.Schemas(document).problems(schema)]


@pytest.mark.parametrize("schema,good,wrong", [
    ({"type": "string"}, "a", 1),
    ({"type": "integer"}, 1.0, 1.5),
    ({"type": "integer"}, 0, True),
    ({"type": "number"}, 1, "1"),
    ({"type": ["string", "null"]}, None, 3),
    ({"type": "boolean"}, False, 0),
    ({"enum": [1, "a", {"x": [1]}]}, {"x": [1.0]}, True),
    ({"const": 0}, 0.0, False),
    ({"minLength": 2, "maxLength": 3}, "abc", "a"),
    ({"maxLength": 1}, "é", "ab"),
    ({"minimum": 1}, 1, 0),
    ({"exclusiveMinimum": 1}, 1.1, 1),
    ({"exclusiveMaximum": 1}, 0.9, 1),
    ({"maximum": 3}, 3, 4),
    ({"multipleOf": 0.01}, 19.99, 19.999),
    ({"multipleOf": 0.1}, 1e300, 0.25),
    ({"items": {"type": "integer"}}, [1, 2], [1, "a"]),
    ({"prefixItems": [{"type": "string"}], "items": False}, ["a"], ["a", 1]),
    ({"minItems": 1}, [1], []),
    ({"maxItems": 1}, [1], [1, 2]),
    ({"uniqueItems": True}, [1, True, "1"], [{"a": 1, "b": 2}, {"b": 2, "a": 1}]),
    ({"required": ["a"]}, {"a": None}, {}),
    ({"properties": {"a": {"type": "string"}}}, {"b": 1}, {"a": 1}),
    ({"properties": {"a": {}}, "additionalProperties": False}, {"a": 1}, {"b": 1}),
    ({"patternProperties": {"^x-": {"type": "string"}}, "additionalProperties": False},
     {"x-a": "1"}, {"x-a": 1}),
    ({"additionalProperties": {"type": "integer"}}, {"a": 1}, {"a": "1"}),
    ({"minProperties": 1}, {"a": 1}, {}),
    ({"maxProperties": 1}, {"a": 1}, {"a": 1, "b": 2}),
    ({"allOf": [{"type": "integer"}, {"minimum": 3}]}, 3, 2),
    ({"anyOf": [{"type": "integer"}, {"type": "string"}]}, "a", None),
    ({"oneOf": [{"type": "integer"}, {"minimum": 3}]}, 2, 5),
    ({"not": {"type": "string"}}, 1, "a"),
    ({"pattern": "^[A-Z]{3}-[0-9]+$"}, "ABC-12", "abc-12"),
    ({"format": "date"}, "2026-02-28", "2026-02-30"),
    ({"format": "date-time"}, "2026-02-28T10:00:00Z", "2026-02-28 10:00"),
    ({"format": "uuid"}, "123e4567-e89b-12d3-a456-426614174000", "123"),
    ({"format": "email"}, "a@example.com", "a"),
    ({"format": "ipv4"}, "10.0.0.1", "10.0.0.256"),
    ({"format": "uri"}, "https://example.com/a", "/a"),
    ({"format": "int32"}, 2 ** 31 - 1, 2 ** 31),
    (True, 1, None),
])
def test_keywords(schema, good, wrong):
    assert found(schema) == []
    assert bad(good, schema) == []
    if schema is not True:
        assert bad(wrong, schema)


def test_boolean_false_schema():
    assert bad(1, False) == ["false"]


def test_constraints_ignore_other_types():
    schema = {"minLength": 3, "minimum": 5, "minItems": 2, "required": ["a"], "pattern": "x",
              "format": "date"}
    assert bad(True, schema) == []


def test_violation_says_where_and_never_the_value():
    out = js.Schemas().violations({"righe": [{"n": "segreto-123"}]}, {"properties": {
        "righe": {"items": {"properties": {"n": {"type": "integer"}}}}}})
    assert [(v.path, v.keyword) for v in out] == [("righe[0].n", "type")]
    assert "segreto" not in out[0].message


@pytest.mark.parametrize("keyword,value", [
    ("if", {}), ("dependentRequired", {}), ("contains", {}), ("propertyNames", {}),
    ("unevaluatedProperties", False), ("$dynamicRef", "#a"), ("inventata", 1)])
def test_unknown_keyword_is_reported(keyword, value):
    assert found({"properties": {"a": {keyword: value}}}) == [("unsupported", keyword)]


def test_annotations_and_extensions_are_not_problems():
    assert found({"title": "a", "description": "b", "example": 1, "deprecated": True, "x-a": 1,
                  "readOnly": True, "$comment": "c", "discriminator": {"propertyName": "t"}}) == []


@pytest.mark.parametrize("schema", [
    {"type": "testo"}, {"type": 3}, {"required": "a"}, {"properties": []}, {"minLength": -1},
    {"minimum": "1"}, {"multipleOf": 0}, {"enum": "a"}, {"allOf": []}, {"items": 3}, "stringa",
    {"pattern": "("}, {"$ref": "#/manca"}, {"required": [1]}, {"properties": {True: {}}}, None])
def test_malformed_schema(schema):
    assert [k for k, _ in found(schema)] == ["invalid"]


def test_unknown_format_is_a_note():
    assert found({"format": "codice-fiscale"}) == [("note", "format")]
    assert found({"format": "password"}) == []


def test_refs_and_recursion():
    doc = {"$defs": {"nodo": {"type": "object", "required": ["v"], "properties": {
        "v": {"type": "integer"}, "figli": {"items": {"$ref": "#/$defs/nodo"}}}}},
        "$ref": "#/$defs/nodo"}
    assert found(doc, doc) == []
    assert bad({"v": 1, "figli": [{"v": 2, "figli": []}]}, doc, doc) == []
    assert bad({"v": 1, "figli": [{"figli": []}]}, doc, doc) == ["required"]


def test_ref_that_only_points_to_itself():
    doc = {"$defs": {"a": {"$ref": "#/$defs/b"}, "b": {"$ref": "#/$defs/a"}}}
    assert ("invalid", "$ref") in found({"$ref": "#/$defs/a"}, doc)
    loop = {"$defs": {"a": {"allOf": [{"$ref": "#/$defs/a"}]}}}
    with pytest.raises(AvtError) as exc:
        js.Schemas(loop).violations(1, {"$ref": "#/$defs/a"})
    assert exc.value.code == "SCHEMA_INVALID"


def test_external_ref_is_unsupported():
    assert found({"$ref": "altro.yaml#/A"}) == [("unsupported", "$ref")]


def test_openapi_30_dialect():
    doc = {"openapi": "3.0.3", "components": {"schemas": {"S": {"type": "string"}}}}
    assert bad(None, {"type": "string", "nullable": True}, doc) == []
    assert bad(None, {"type": "string"}, doc) == ["type"]
    assert bad(5, {"maximum": 5, "exclusiveMaximum": True}, doc) == ["exclusiveMaximum"]
    assert found({"exclusiveMaximum": 5}, doc) == [("invalid", "exclusiveMaximum")]
    # accanto a $ref in 3.0 le altre chiavi non valgono: si dichiara
    assert found({"$ref": "#/components/schemas/S", "maxLength": 1}, doc) == [
        ("unsupported", "maxLength")]
    assert found({"$ref": "#/components/schemas/S", "description": "x"}, doc) == []


def test_openapi_31_dialect():
    doc = {"openapi": "3.1.0", "components": {"schemas": {"S": {"type": "string"}}}}
    assert bad("ab", {"$ref": "#/components/schemas/S", "maxLength": 1}, doc) == ["maxLength"]
    assert found({"nullable": True}, doc) == [("unsupported", "nullable")]
    assert found({"exclusiveMaximum": True}, doc) == [("invalid", "exclusiveMaximum")]


def test_unknown_dialect():
    doc = {"$schema": "https://example.com/mio", "type": "string"}
    assert ("unsupported", "$schema") in found(doc, doc)
    old = {"$schema": "http://json-schema.org/draft-07/schema#", "type": "string"}
    assert found(old, old) == []


def test_read_only_and_write_only():
    base = {"properties": {"id": {"readOnly": True}, "pw": {"writeOnly": True}}}
    schema = {"allOf": [base, {"required": ["id", "pw"]}]}
    assert bad({"pw": "x"}, schema, direction="request") == []
    assert bad({"id": 1}, schema, direction="response") == []
    assert bad({}, schema) == ["required", "required"]


def test_yaml_dates_are_strings():
    assert bad(datetime.date(2026, 1, 2), {"type": "string", "format": "date"}) == []
    when = datetime.datetime(2026, 1, 2, tzinfo=datetime.timezone.utc)
    assert bad(when, {"type": "string", "format": "date-time"}) == []


def test_not_finite_numbers_are_not_json():
    assert bad(float("nan"), {"type": "number"}) == ["type"]
    assert bad(float("inf"), {}) == ["type"]


# ---------------------------------------------------------------- pattern

@pytest.mark.parametrize("pattern,good,wrong", [
    ("^a|b$", "ab", "cbc"), ("a.c", "xabcx", "a\nc"), ("^(ab)+$", "abab", "aba"),
    (r"^\d{2,3}$", "123", "1"), ("^[^a-c]+$", "xyz", "xaz"), (r"^\w+@\w+\.it$", "a@b.it", "a@b"),
    ("^$", "", "a"), ("^a$", "a", "a\n"), ("^[a-z0-9]+(-[a-z0-9]+)*$", "a-b-c", "a--b"),
    (r"\bciao\b", "di ciao a", "ciaone"), (r"^\S+$", "a", "a b"), ("^(?:a|b)?c$", "c", "abc"),
    (r"^\d$", "1", "٣"), ("^a{0}b$", "b", "ab"), ("^x*?y$", "xxy", "xx"),
])
def test_patterns(pattern, good, wrong):
    assert found({"pattern": pattern}) == []
    assert bad(good, {"pattern": pattern}) == []
    assert bad(wrong, {"pattern": pattern}) == ["pattern"]


@pytest.mark.parametrize("pattern", [
    r"(a)\1", "(?=a)b", "(?i)a", r"\p{L}+", "a{5000}{5000}", r"a\Z", "(?<y>a)", "[^]", "[]a]",
    "^{,3}$", "a{,3}", r"\cA", r"\u{1F600}", "(?P<n>a)", r"\a"])
def test_unsupported_patterns_are_declared(pattern):
    assert found({"pattern": pattern}) == [("unsupported", "pattern")]


@pytest.mark.parametrize("pattern", ["(", "a)", "[a", "a\\", "a{2,1}"])
def test_patterns_wrong_in_every_dialect(pattern):
    assert found({"pattern": pattern}) == [("invalid", "pattern")]


def test_space_class_is_the_ecmascript_one():
    for char in "\t\n\v\f\r \xa0\u1680\u2000\u2028\u3000\ufeff":
        assert bad(char, {"pattern": r"^\s$"}) == []
    for char in "\x1c\x1f\x85\u200b":
        assert bad(char, {"pattern": r"^\s$"}) == ["pattern"]
        assert bad(char, {"pattern": r"^\S$"}) == []


def test_huge_numbers():
    huge = 10 ** 400
    assert found({"maximum": huge, "multipleOf": huge}) == []
    assert bad(huge, {"maximum": 1.5}) == ["maximum"]
    assert bad(1.5, {"maximum": huge}) == []


def test_yaml_timestamp_written_with_a_space():
    value = datetime.datetime(2026, 1, 2, 10, 0)
    assert bad(value, {"pattern": "^[0-9-]+ [0-9:]+$"}) == []
    assert bad(value, {"pattern": "^[0-9-]+T[0-9:]+$"}) == []
    assert bad(value, {"pattern": "^x$"}) == ["pattern"]


def test_const_is_not_in_draft_04():
    doc = {"$schema": "http://json-schema.org/draft-04/schema#"}
    assert found({"const": 1}, doc) == [("unsupported", "const")]


def test_pattern_cannot_explode():
    start = time.monotonic()
    assert bad("a" * 5000 + "!", {"pattern": "^(a+)+$"}) == ["pattern"]
    assert bad("a" * 5000 + "!", {"pattern": "a*a*a*a*b"}) == ["pattern"]
    assert time.monotonic() - start < 5


# ---------------------------------------------------------------- tetti

def _cost(call):
    start = time.monotonic()
    with pytest.raises(AvtError) as exc:
        call()
    assert exc.value.code == "INPUT_TOO_LARGE" and time.monotonic() - start < 20


def test_exponential_schema_is_stopped():
    defs = {f"s{i}": {"anyOf": [{"$ref": f"#/$defs/s{i + 1}"}] * 2} for i in range(40)}
    defs["s40"] = {"type": "string"}
    _cost(lambda: js.Schemas({"$defs": defs}).violations(1, {"$ref": "#/$defs/s0"}))


def test_deep_value_is_stopped():
    value = []
    for _ in range(100_000):
        value = [value]
    schema = {"items": {"$ref": "#"}}
    _cost(lambda: js.Schemas(schema).violations(value, schema))
    _cost(lambda: js.Schemas().violations([value], {"uniqueItems": True}))


def test_deep_schema_is_walked():
    schema = {"type": "string"}
    for _ in range(50_000):
        schema = {"items": schema}
    assert found(schema) == []


def test_violations_are_capped():
    out = js.Schemas().violations(["x"] * 5000, {"items": {"type": "integer"}})
    assert len(out) == js.MAX_VIOLATIONS


def test_reachable_lists_every_subschema_once():
    doc = {"$defs": {"a": {"type": "string", "example": "x"}},
           "properties": {"p": {"$ref": "#/$defs/a"}, "q": {"$ref": "#/$defs/a"}}}
    assert [w for w, s in js.Schemas(doc).reachable(doc) if "example" in s] == ["#/$defs/a"]
