"""Regole di normalizzazione (Q11): ciò che una regola non copre resta una differenza."""
import pytest

from avt import normalize
from avt.errors import AvtError

TOL = 1e-9


def rules(**data):
    return normalize.parse_rules(data, TOL, "regole.yaml")


def same(old, new, **data):
    r = rules(**data)
    encode = lambda t: t if isinstance(t, bytes) else t.encode("utf-8")  # noqa: E731
    return normalize.compare(normalize.prepare(encode(old), r), normalize.prepare(encode(new), r), r).where is None


def test_without_rules_every_byte_counts():
    assert same("a\n", "a\n")
    assert not same("a\n", "a\r\n")
    assert not same('{"a": 1}', '{"a":1}')
    assert not same(b"\xe8", b"\xe9")  # due byte non UTF-8 diversi non diventano lo stesso carattere
    assert not same(b"\xe8", "\ufffd")


def test_tolerance_only_for_numbers_with_a_point():
    on = {"float_tolerance": True}
    assert same("[0.30000000000000004]", "[0.3]", **on)
    assert not same("[0.30001]", "[0.3]", **on)
    assert not same("[9007199254740993]", "[9007199254740992]", **on)
    assert not same("[1]", "[1.0]", **on)
    assert not same('["0.30000000000000004"]', '["0.3"]', **on)
    assert not same("[1000000000001]", "[1000000000002]", **on)


def test_negative_zero_is_not_zero():
    assert not same("[-0.0]", "[0.0]", float_tolerance=True)
    assert not same("[-0]", "[0]", float_tolerance=True)
    assert same("[-0.0]", "[-0.00]", float_tolerance=True)


def test_huge_decimals_do_not_collapse():
    on = {"float_tolerance": True}
    assert not same("[1e400]", "[2e400]", **on)  # in virgola mobile sarebbero entrambi infinito
    assert not same("[1e-400]", "[2e-400]", **on)
    assert not same("[1e999999999999999999999]", "[2e999999999999999999999]", **on)
    assert same("[1.0e400]", "[1.00000000000001e400]", **on)


def test_nan_equals_only_nan():
    on = {"float_tolerance": True}
    assert same("[NaN]", "[ NaN ]", **on)
    assert not same("[NaN]", "[null]", **on)
    assert not same("[NaN]", "[0.0]", **on)
    assert not same("[Infinity]", "[-Infinity]", **on)


def test_booleans_are_not_numbers():
    assert not same("[true]", "[1]", whitespace=True)
    assert not same("[false]", "[0]", whitespace=True)


def test_tolerance_accepts_text_from_yaml_and_refuses_wide_values():
    assert same("[1.0]", "[1.0000001]", float_tolerance="1e-6")  # YAML legge 1e-6 come testo
    for bad in (1, 0, -1e-9, "x", float("nan"), [1]):
        with pytest.raises(AvtError) as exc:
            rules(float_tolerance=bad)
        assert exc.value.code == "INPUT_INVALID"


def test_timestamps_keep_shape_and_offset():
    on = {"timestamps": True}
    assert same("creato 2026-01-02T03:04:05Z", "creato 2026-12-31T23:59:59Z", **on)
    assert not same("2026-01-02T03:04:05Z", "2026-01-02 03:04:05Z", **on)
    assert not same("2026-01-02T03:04:05Z", "2026-01-02T03:04:05+02:00", **on)
    assert not same("2026-01-02T03:04:05Z", "2026-13-02T03:04:05Z", **on)
    assert not same("scade 2026-01-02", "scade 2026-01-03", **on)  # una data senza ora è un dato


def test_timestamps_only_at_given_paths():
    on = {"timestamps": ["/creato"]}
    old = '{"creato": "2026-01-02T03:04:05Z", "scade": "2026-01-02T03:04:05Z"}'
    assert same(old, old.replace('"creato": "2026-01-02', '"creato": "2026-01-09'), **on)
    assert not same(old, old.replace('"scade": "2026-01-02', '"scade": "2026-01-09'), **on)
    assert not same(old, old.replace('"creato": "2026-01-02T03:04:05Z"', '"creato": null'), **on)
    assert same('{"creato": 1700000000}', '{"creato": 1700000009}', **on)
    assert not same('{"creato": 1700000000}', '{"creato": 1700000000000}', **on)


A, B, C = (c * 8 + "-1111-4111-8111-" + c * 12 for c in "abc")


def test_uuids_keep_references_and_nil():
    assert same(f"{A} {A}", f"{B} {B}", uuids=True)
    assert not same(f"{A} {A}", f"{B} {C}", uuids=True)
    assert not same(A, "00000000-0000-0000-0000-000000000000", uuids=True)
    assert not same(A, B.upper(), uuids=True)


def test_unordered_is_a_multiset():
    on = {"unordered": ["/righe"]}
    assert same('{"righe": [1, 2, 2]}', '{"righe": [2, 1, 2]}', **on)
    assert not same('{"righe": [1, 2, 2]}', '{"righe": [1, 1, 2]}', **on)
    assert not same('{"altre": [1, 2]}', '{"altre": [2, 1]}', **on)
    nested = {"unordered": ["/", "/*/t"]}
    assert same('[{"t": [1, 2]}, {"t": [3]}]', '[{"t": [3]}, {"t": [2, 1]}]', **nested)


def test_unordered_with_tolerance():
    on = {"unordered": ["/"], "float_tolerance": 1e-6}
    assert same("[1.0, 2.0]", "[2.0000001, 1.0000001]", **on)
    assert not same("[1.0, 1.0, 2.0]", "[1.0000001, 2.0000001, 2.0000001]", **on)


def test_too_many_unordered_items_are_declared():
    r = rules(unordered=["/"], float_tolerance=1e-6)
    one, two = (("[" + ",".join(f"{i}.{tail}" for i in range(400)) + "]").encode() for tail in ("0", "00000001"))
    with pytest.raises(normalize.NotComparable):
        normalize.compare(normalize.prepare(one, r), normalize.prepare(two, r), r)


def test_whitespace_only_at_line_ends():
    assert same("a  \r\nb\n\n", "a\nb", whitespace=True)
    assert not same("a b", "a  b", whitespace=True)
    assert not same(" a", "a", whitespace=True)
    assert same('{"a": 1}', '{"a":1}', whitespace=True)
    assert not same('{"a": "x "}', '{"a": "x"}', whitespace=True)


def test_invalid_byte_is_not_its_escape():
    assert not same(b'["\x80"]', '["\\udc80"]', whitespace=True)


def test_duplicate_keys_are_compared_as_text():
    assert not same('{"a": 1, "a": 2}', '{"a": 2}', whitespace=True)


def test_deep_json_falls_back_to_text():
    deep = "[" * 5000 + "]" * 5000
    assert not same(deep, deep + " x", whitespace=True)
    assert same(deep, deep + "\n", whitespace=True)


def test_counts_and_unused_rules():
    r = rules(timestamps=True, uuids=True, unordered=["/x"])
    out = normalize.prepare(b'{"a": "2026-01-02T03:04:05Z", "x": [2, 1]}', r)
    assert out.counts == {"timestamps": 1, "unordered": 1}


@pytest.mark.parametrize("data", [{"regex": "x"}, {"unordered": True}, {"unordered": ["x"]}, {"timestamps": "si"},
                                  {"whitespace": 1}, {"unordered": ["/" + "a/" * 40]}, {"uuids": []}])
def test_rules_are_closed(data):
    with pytest.raises(AvtError) as exc:
        normalize.parse_rules(data, TOL, "regole.yaml")
    assert exc.value.code == "INPUT_INVALID" and exc.value.status == "fail"


def test_long_blank_line_is_linear():
    import time
    start = time.perf_counter()
    same(" " * 1_000_000 + "x", " " * 1_000_000 + "y", whitespace=True, timestamps=True, uuids=True)
    assert time.perf_counter() - start < 5


def test_nested_unordered_with_tolerance_is_bounded():
    import json
    import time
    r = rules(unordered=["/", "/*"], float_tolerance=1e-6)
    sides = []
    for side in (0, 1):
        step = -1 if side else 1
        rows = [[float(j + 1) + side * 1e-7 for j in range(60)][::step] + [1000.5 * (i + 1) + side * 1e-6]
                for i in range(60)]
        sides.append(normalize.prepare(json.dumps(rows[::step]).encode(), r))
    start = time.perf_counter()
    with pytest.raises(normalize.NotComparable):
        normalize.compare(*sides, r)
    assert time.perf_counter() - start < 20


def test_aligned_number_is_text_not_json():
    assert not same("       1\n", "1\n", whitespace=True)
    assert same("0.30000000000000004\r\n", "0.3\n", float_tolerance=True)


def test_replaced_values_and_keys_are_reported():
    out = normalize.prepare(f'{{"{A}": "{B}"}}'.encode(), rules(uuids=True, whitespace=True))
    assert [value for _, value in out.values] == [B] and out.variable_keys == 1
