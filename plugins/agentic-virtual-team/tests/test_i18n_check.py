"""`i18n-check.py`: chiavi, segnaposto e messaggi ICU dei file di traduzione."""
import json
import os
import time

import pytest

from avt import i18n

SCRIPT = "skills/review-localization/scripts/i18n-check.py"


def _write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return name


def _check(root, base, *others, icu=False, ext="json"):
    names = [_write(root, f"l{i}/m.{ext}", data) for i, data in enumerate((base, *others))]
    return i18n.check(root, names[0], names[1:], icu)


def _found(result):
    return [(d.code, d.severity, d.where) for d in result[2]]


def _codes(result, severity="error"):
    return [d.code for d in result[2] if d.severity == severity]


# ---------------------------------------------------------------- parse_icu

@pytest.mark.parametrize("text,names", [
    ("", set()), ("Ciao", set()), ("Ciao {name}", {"name"}), ("{0} e { b }", {"0", "b"}),
    ("{n, number}", {"n"}), ("{d, date, ::yyyyMMdd}", {"d"}),
    ("{d, date, yyyy 'e {' MM}", {"d"}),
    ("{n, plural, one {# file} other {# file}}", {"n"}),
    ("{n, plural, offset:1 =0{nessuno} one{{a}} other{{a} e altri #}}", {"n", "a"}),
    ("{n,plural,other{{g, select, male{{x}} other{{y}}}}} fine {z}", {"n", "g", "x", "y", "z"}),
    ("{p, selectordinal, one{#st} two{#nd} few{#rd} other{#th}}", {"p"}),
    ("l'utente", set()), ("l''{name}", {"name"}), ("'{name}'", set()), ("'{' {x} '}'", {"x"}),
    ("dell'{name}", set()),  # la trappola: l'apostrofo davanti a `{` rende testo tutto il resto
    ("'{it''s}' {x}", {"x"}), ("fine '", set()), ("# '# {x}", {"x"}),
    ("{n, plural, other{'#' {x}}}", {"n", "x"}), ("{n, plural, other{'#{x}'}}", {"n"}),
    ("{città}", {"città"}), ("{n, plural, offset:1=0{x} other{y}}", {"n"}),
    ("{n, plural, offset:-1 =-1{x} other{y}}", {"n"}), ("{a} }", {"a"})])
def test_parse_icu(text, names):
    assert i18n.parse_icu(text) == names


@pytest.mark.parametrize("text", [
    "{", "{}", "{ }", "{a", "{a b}", "{a.b}", "{{a}}", "{n, plural}", "{n, plural,}",
    "{n, plural, }", "{n, plural, other}", "{n, plural, other{x}", "{n, plurale, other{x}}",
    "{n, plural, uno{x} other{x}}", "{n, plural, other{x} other{y}}", "{n, plural, x other{y}}",
    "{g, select, =1{x} other{y}}", "{g, select, offset:1 other{y}}", "{n, choice, 0#a|1#b}",
    "{n, number, }", "{n, number, {}", "{n, }", "{n, plural, other{dell'{x}}}"])
def test_parse_icu_rejects(text):
    with pytest.raises(i18n.IcuError):
        i18n.parse_icu(text)


@pytest.mark.parametrize("text", [
    "{n,plural,other{" * 100_000, "{n,plural,other{" * 100_000 + "}}" * 100_000,
    "'" * 1_000_001, "'{''" * 300_000, "{" * 1_000_000, "{" + " " * 1_000_000,
    "{a}" * 300_000, "{n, plural, other" + " " * 1_000_000, "{n, number, " + "{" * 1_000_000],
    ids=range(9))
def test_parse_icu_is_linear(text):
    start = time.perf_counter()
    try:
        i18n.parse_icu(text)
    except i18n.IcuError:
        pass
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize("text", [
    "{" * 1_000_000, "{" + " " * 1_000_000, "{{" + " " * 1_000_000, "{ " * 500_000,
    "%" * 1_000_000, "%0" * 500_000, "%" + "0" * 1_000_000, "%(" * 500_000,
    "%" + "a" * 1_000_000, "{{a" * 300_000, "9%" * 500_000, "%{" * 500_000],
    ids=range(12))
def test_plain_placeholders_are_linear(text):
    start = time.perf_counter()
    i18n.compare({"a": text}, {"a": text})
    assert time.perf_counter() - start < 5


# ---------------------------------------------------------------- chiavi

def test_same_keys_pass(project_root):
    result = _check(project_root, {"a": {"b": "x"}, "c": ["y"]}, {"a": {"b": "z"}, "c": ["w"]})
    assert (result[0], result[2]) == ("pass", [])
    assert result[1]["keys"] == 2 and result[1]["files"] == [{"file": "l1/m.json", "keys": 2}]


def test_missing_and_extra(project_root):
    result = _check(project_root, {"a": {"b": "x", "c": "y"}}, {"a": {"b": "x"}, "z": "k"})
    assert result[0] == "fail"
    assert _found(result) == [("KEY_MISSING", "error", "l1/m.json: a.c"),
                              ("KEY_EXTRA", "warning", "l1/m.json: z")]
    assert _check(project_root, {"a": "x"}, {"a": "x", "b": "y"})[0] == "pass"
    assert _codes(_check(project_root, {"a": "x"}, {"a": {"b": "y"}})) == ["KEY_MISSING"]


def test_empty_translation_is_missing(project_root):
    assert _codes(_check(project_root, {"a": "x"}, {"a": "  "})) == ["KEY_MISSING"]
    assert _check(project_root, {"a": ""}, {"a": ""})[0] == "pass"


@pytest.mark.parametrize("text", [
    '{"a": "x", "a": "y"}', '{"a": {"b": "x"}, "a": {"c": "x"}}', '{"a": {"b": "1"}, "a.b": "2"}'])
def test_duplicate_json_keys(project_root, text):
    result = _check(project_root, text, text)
    assert result[0] == "fail" and set(_codes(result)) == {"KEY_DUPLICATE"}
    assert {d.where.split(":")[0] for d in result[2]} == {"l0/m.json", "l1/m.json"}


def test_duplicate_yaml_keys_have_a_line(project_root):
    text = "a: x\nb: y\na: z\n"
    result = _check(project_root, "a: x\nb: y\n", text, ext="yaml")
    assert _found(result) == [("KEY_DUPLICATE", "error", "l1/m.yaml:3")]
    merged = "base: &b {x: '1', y: '2'}\nc:\n  <<: *b\n  x: '3'\nd:\n  <<: *b\n"
    assert _check(project_root, merged, merged, ext="yaml")[0] == "pass"


@pytest.mark.parametrize("value", [1, 1.5, True, None])
def test_values_that_are_not_text(project_root, value):
    result = _check(project_root, {"a": "x"}, {"a": value})
    assert _codes(result) == ["VALUE_NOT_TEXT"]
    result = _check(project_root, {"a": value}, {"a": value})
    assert result[0] == "pass" and _codes(result, "warning") == ["VALUE_NOT_TEXT"]


def test_yaml_locale_root_is_removed(project_root):
    for name in ("config/en.yml", "config/en/m.yml"):
        _write(project_root, name, "en:\n  a: x\n")
    for name in ("config/pt-BR.yml", "config/devise.pt_BR.yml", "config/pt-BR/m.yml"):
        _write(project_root, name, "pt-BR:\n  a: y\n")
        assert i18n.check(project_root, "config/en.yml", [name], False)[0] == "pass"
    _write(project_root, "config/it.yml", "fr:\n  a: y\n")
    result = i18n.check(project_root, "config/en.yml", ["config/it.yml"], False)
    assert _codes(result) == ["KEY_MISSING"]


def test_yaml_boolean_key_and_time_value(project_root):
    result = _check(project_root, "'no': x\nt: '12:30'\n", "no: x\nt: 12:30\n", ext="yaml")
    assert sorted(_codes(result)) == ["KEY_MISSING", "VALUE_NOT_TEXT"]


# ---------------------------------------------------------------- plurali per chiave

def test_plural_keys(project_root):
    base = {"f_one": "{{count}} file", "f_other": "{{count}} files"}
    full = {"f_one": "Un file", "f_few": "{{count}} f", "f_other": "{{count}} file"}
    result = _check(project_root, base, full)
    assert result[0] == "pass" and _codes(result, "warning") == ["PLACEHOLDER_MISMATCH"]
    result = _check(project_root, base, {"f_other": "{{count}} f"})  # giapponese: solo `other`
    assert result[0] == "pass" and _codes(result, "warning") == ["KEY_MISSING"]
    result = _check(project_root, base, {"f_one": "{{count}} f"})
    assert _codes(result) == ["PLURAL_FORM_MISSING"]
    assert _codes(_check(project_root, base, {})) == ["KEY_MISSING"]
    result = _check(project_root, base, {**base, "f_many": "{{conto}} f"})
    assert _codes(result) == ["PLACEHOLDER_MISMATCH"]
    nested = {"f": {"one": "a", "other": "b"}}
    assert _codes(_check(project_root, nested, {"f": {"one": "a"}})) == ["PLURAL_FORM_MISSING"]


# ---------------------------------------------------------------- segnaposto

@pytest.mark.parametrize("base,other", [
    ("{name}", "{nome}"), ("{name}", "x"), ("x", "{name}"), ("{{name}}", "{name}"),
    ("{{name}}", "{{ nome }}"), ("%{name}", "{name}"), ("${name}", "{name}"), ("%s", "x"),
    ("%s %d", "%d %s"), ("%s", "%d"), ("%s", "%s %s"), ("%(n)s", "%(m)s"), ("%(n)s", "%(n)d"),
    ("%1$s", "%2$s"), ("%name%", "%nome%"), ("{} {}", "{}"), ("{0}", "{1}"),
    ("%s %d", "%1$d %2$s"), ("{} {}", "{0} {2}")])
def test_placeholder_mismatch(project_root, base, other):
    assert _codes(_check(project_root, {"a": base}, {"a": other})) == ["PLACEHOLDER_MISMATCH"]


@pytest.mark.parametrize("base,other", [
    ("{a} {b}", "{b} {a}"), ("{{a}}", "{{ a }}"), ("{{a, number}}", "{{a, currency}}"),
    ("{{- a}}", "{{a}}"), ("{u.name}", "{u.name}"), ("{n:.2f}", "{n:.1f}"), ("%.2f", "%5.1f"),
    ("%1$s %2$s", "%2$s %1$s"), ("100% safe", "100% sicuro"), ("%d%%", "%d %%"),
    ("%s of %s", "%2$s di %1$s"), ("%1$s", "%s"), ("{} of {}", "{1} di {0}"), ("{}", "{0}"),
    ("20%-off", "20%-Rabatt"), ("%dh%dm", "%dh%dm"), ("%name%", "x %name%"), ("%@", "%@")])
def test_placeholders_kept(project_root, base, other):
    result = _check(project_root, {"a": base}, {"a": other})
    assert (result[0], result[2]) == ("pass", [])


@pytest.mark.parametrize("text", ["{", "a } b", "{{a | date}}", "{a b}", "{n, plurale, other{x}}",
                                  "100%ig", "20%off", "%B %d, %Y", "%n%", "Tipo '{x}'",
                                  "Profilo dell'{utente}"])
def test_unreadable_message_without_icu_is_declared(project_root, text):
    result = _check(project_root, {"a": text, "b": "x"}, {"a": text, "b": "y"})
    assert result[0] == "not_run" and _codes(result) == []
    assert _codes(result, "warning") == ["MESSAGE_NOT_CHECKED"] * 2
    assert result[1]["unchecked"] == 2


# ---------------------------------------------------------------- ICU

PLURAL = "{n, plural, one{# file} other{# files}}"


def test_icu_rules(project_root):
    base = {"a": PLURAL, "b": "{x}"}
    assert _check(project_root, base, {"a": "{n, plural, other{# f}}", "b": "{x}"})[0] == "pass"
    result = _check(project_root, base, {"a": PLURAL, "b": "{x"})
    assert _found(result) == [("ICU_INVALID", "error", "l1/m.json: b")]
    result = _check(project_root, base, {"a": "{n, plural, one{# f}}", "b": "{x}"})
    assert _codes(result) == ["PLURAL_FORM_MISSING"]
    result = _check(project_root, base, {"a": "{n, plural, uno{# f} altro{# f}}", "b": "{x}"})
    assert _codes(result) == ["ICU_INVALID"]
    result = _check(project_root, base, {"a": PLURAL, "b": "dell'{x}"})
    assert _codes(result) == ["PLACEHOLDER_MISMATCH"] and "apostrofo" in result[2][0].message


def test_swapped_printf_suggests_positions(project_root):
    result = _check(project_root, {"a": "%s has %d"}, {"a": "%d di %s"})
    assert _codes(result) == ["PLACEHOLDER_MISMATCH"] and "%2$s" in result[2][0].message


def test_date_formats_are_not_compared(project_root):
    result = _check(project_root, {"a": "%B %d, %Y", "b": "%b %d"}, {"a": "%e. %B %Y", "b": "%d/%m"})
    assert result[0] == "not_run" and _codes(result) == []
    # le graffe si confrontano lo stesso
    assert _codes(_check(project_root, {"a": "%B {x}"}, {"a": "%B {y}"})) == ["PLACEHOLDER_MISMATCH"]


def test_apostrophe_before_a_brace(project_root):
    """Senza ICU dichiarato non si sa se l'apostrofo nasconde il segnaposto."""
    base, other = {"a": "{u}'s profile"}, {"a": "Profilo dell'{u}"}
    result = _check(project_root, base, other)
    assert result[0] == "not_run" and "--icu" in result[2][0].message
    assert _codes(_check(project_root, base, other, icu=True)) == ["PLACEHOLDER_MISMATCH"]
    # la stessa trappola nella base e nella traduzione: nessuna differenza, ma si dice
    assert _check(project_root, other, other, icu=True)[0] == "not_run"
    assert _check(project_root, {"a": "Tipo '{x}'"}, {"a": "Type '{x}'"}, icu=True)[0] == "pass"
    assert _check(project_root, {"a": "{{u}}"}, {"a": "dell'{{u}}"})[0] == "pass"


@pytest.mark.parametrize("text", ["l'<b>{x}</b>", "{x, spellout}", "{x, duration}", "{x} }"])
def test_icu_that_libraries_read_differently(project_root, text):
    result = _check(project_root, {"a": "{x} %d", "b": "y"}, {"a": "{x} %d", "b": "y", "c": text},
                    icu=True)
    result = (result[0], result[1], [d for d in result[2] if d.code != "KEY_EXTRA"])
    assert result[0] == "not_run" and _codes(result, "warning") == ["MESSAGE_NOT_CHECKED"]


@pytest.mark.parametrize("base,other,word", [
    ("{n, plural, one{{u} has # file} other{{u} has # files}}",
     "{n, plural, one{{u} ha # file} other{ha dei file}}", "other"),
    ("{u} {n, plural, other{#}}", "{n, plural, one{{u} #} other{#}}", "other"),
    ("{g, select, a{{u}} other{{n, plural, other{{u}}}}}",
     "{g, select, a{{u}} other{{n, plural, one{{u}} other{#}}}}", "other"),
    (PLURAL, "{n} file", "tipo"), ("{d, date, short}", "{d}", "tipo"),
    ("{d}", "{d, number}", "tipo"), ("{n, plural, other{#}}", "{n, select, other{x}}", "tipo")])
def test_icu_losses_are_warnings(project_root, base, other, word):
    result = _check(project_root, {"a": base}, {"a": other}, icu=True)
    assert result[0] == "pass" and _codes(result, "warning") == ["PLACEHOLDER_MISMATCH"]
    assert word in result[2][0].message


@pytest.mark.parametrize("base,other", [
    ("{n, plural, one{one {u}} other{#}}", "{n, plural, one{uno} other{# {u}}}"),
    ("{n, plural, one{a} other{{n, number}}}", "{n, plural, one{a} other{#}}"),
    ("{n, plural, one{a} other{{n}}}", "{n, plural, other{#}}"),
    ("{d, date, short}", "{d, date, long}")])
def test_icu_accepted_changes(project_root, base, other):
    result = _check(project_root, {"a": base}, {"a": other}, icu=True)
    assert (result[0], result[2]) == ("pass", [])


def test_deep_messages_with_many_names_are_linear():
    n = 30_000
    text = "".join(f"{{a{i},plural,other{{" for i in range(n)) + "}}" * n
    start = time.perf_counter()
    i18n.compare({"a": text}, {"a": text})
    assert time.perf_counter() - start < 5


def test_icu_anywhere_makes_every_message_icu(project_root):
    result = _check(project_root, {"a": "x", "b": "{"}, {"a": "x", "b": "y"}, {"a": PLURAL, "b": "z"})
    assert ("ICU_INVALID", "error", "l0/m.json: b") in _found(result) and result[1]["icu"] is True
    assert _check(project_root, {"a": "{"}, {"a": "x"}, icu=True)[0] == "fail"
    assert _check(project_root, {"a": "{{p, number}}"}, {"a": "{{p, number}}"})[1]["icu"] is False


def test_translated_select_cases(project_root):
    base = {"a": "{g, select, male{lui} other{loro}}"}
    result = _check(project_root, base, {"a": "{g, select, maschio{lui} other{loro}}"})
    assert _codes(result) == ["PLACEHOLDER_MISMATCH"]
    assert _check(project_root, base, {"a": "{g, select, other{loro}}"})[0] == "pass"


# ---------------------------------------------------------------- file

def test_not_utf8(project_root):
    for data in ('{"a": "perché"}'.encode("cp1252"), '{"a": "x"}'.encode("utf-16")):
        result = _check(project_root, {"a": "x"}, data)
        assert result[0] == "fail" and _codes(result) == ["ENCODING_INVALID"]
    assert _check(project_root, {"a": "x"}, b"\xef\xbb\xbf" + b'{"a": "x"}')[0] == "pass"


@pytest.mark.parametrize("data", ["", " ", "{", "[]", '"x"', "null", '{"a": "x"} y',
                                  pytest.param('{"a":' * 100_000, id="annidato"),
                                  pytest.param('{"a":' * 150 + '"x"' + "}" * 150, id="profondo")])
def test_malformed_files(project_root, data):
    result = _check(project_root, {"a": "x"}, data, {"a": "y"})
    assert result[0] == "fail" and _codes(result) == ["INPUT_INVALID"]
    assert [f["file"] for f in result[1]["files"]] == ["l2/m.json"]  # gli altri si controllano


def test_base_without_keys(project_root, run_script):
    _write(project_root, "en.json", {"a": "x"})
    code, data = run_script(SCRIPT, "--base", "en.json", "--other", "./en.json")
    assert (code, data["details"][0]["code"]) == (2, "ARGS_INVALID")
    _write(project_root, "en.json", "{}")
    _write(project_root, "it.json", "{}")
    code, data = run_script(SCRIPT, "--base", "en.json", "--other", "it.json")
    assert (code, data["details"][0]["code"]) == (1, "INPUT_INVALID")


def test_yaml_alias_bombs(project_root):
    bomb = "a0: &a0 {x: 'y'}\n" + "".join(
        f"a{i}: &a{i} {{l: *a{i - 1}, r: *a{i - 1}}}\n" for i in range(1, 60))
    for text in (bomb, "a: &a\n  b: *a\n  c: *a\n"):
        result = _check(project_root, "a: x\n", text, ext="yaml")
        assert result[0] == "fail" and _codes(result)[0] in ("INPUT_TOO_LARGE", "INPUT_INVALID")


def test_script_statuses(project_root, run_script, tmp_path):
    _write(project_root, "en.json", {"a": "{x}"})
    _write(project_root, "it.json", {"a": "{x} è"})
    _write(project_root, "it.po", "")
    code, data = run_script(SCRIPT, "--base", "en.json", "--other", "it.json")
    assert (code, data["status"], data["keys"]) == (0, "pass", 1)
    code, data = run_script(SCRIPT, "--base", "en.json", "--other", "it.json", "it.po")
    assert (code, [d["code"] for d in data["details"]]) == (3, ["FORMAT_UNSUPPORTED"])
    code, data = run_script(SCRIPT, "--base", "it.po", "--other", "it.json")
    assert (code, [d["code"] for d in data["details"]]) == (3, ["FORMAT_UNSUPPORTED"])
    code, data = run_script(SCRIPT, "--base", "en.json", "--other", "fr.json", "it.json")
    assert (code, [d["code"] for d in data["details"]]) == (1, ["INPUT_NOT_FOUND"])
    (tmp_path / "x.json").write_text("{}", encoding="utf-8")
    code, data = run_script(SCRIPT, "--base", "en.json", "--other", str(tmp_path / "x.json"))
    assert (code, [d["code"] for d in data["details"]]) == (1, ["INPUT_OUTSIDE_ROOT"])
    assert run_script(SCRIPT, "--base", "en.json")[0] == 2
    _write(project_root, "big.json", " " * (5 * 1024 * 1024 + 1))
    code, data = run_script(SCRIPT, "--base", "en.json", "--other", "big.json")
    assert (code, [d["code"] for d in data["details"]]) == (1, ["INPUT_TOO_LARGE"])


def test_link_is_refused(project_root):
    _write(project_root, "en.json", {"a": "x"})
    try:
        os.symlink(project_root / "en.json", project_root / "it.json")
    except OSError:
        pytest.skip("collegamenti non permessi")
    assert _codes(i18n.check(project_root, "en.json", ["it.json"], False)) == ["INPUT_UNREADABLE"]


def test_large_files_are_linear_and_capped(project_root):
    base = {f"k{i}": "testo {x}" for i in range(100_000)}
    start = time.perf_counter()
    result = _check(project_root, base, {"z": "x"})
    assert time.perf_counter() - start < 10
    assert result[0] == "fail" and len(result[2]) == 1001
    assert result[2][-1].code == "DETAILS_TRUNCATED"
