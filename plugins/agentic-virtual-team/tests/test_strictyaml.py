"""YAML dei file che decidono un esito: chiavi ripetute rifiutate, e mai il testo del file in un messaggio."""
import pytest

from avt import strictyaml
from avt.errors import AvtError


def refused(text):
    with pytest.raises(AvtError) as caught:
        strictyaml.load(text, "set dei casi")
    assert caught.value.status == "fail"
    return caught.value.code, caught.value.message


def test_a_good_map():
    assert strictyaml.load("a: 1\nb: {c: [1, 2]}\n", "x") == {"a": 1, "b": {"c": [1, 2]}}
    assert strictyaml.load("base: &b {x: 1}\nuno: {<<: *b, x: 2}\n", "x")["uno"] == {"x": 2}  # la fusione non è una ripetizione


@pytest.mark.parametrize("text,line", [
    ("a: 1\nb: 2\na: 3\n", 3), ("soglie: {f1: 0.9, f1: 0.2}\n", 1), ("a:\n  - {x: 1,\n     x: 2}\n", 3)])
def test_a_repeated_key_is_refused_with_its_line(text, line):
    code, message = refused(text)
    assert code == "INPUT_INVALID" and f"riga {line}" in message


@pytest.mark.parametrize("text", [
    "a: 'mario.rossi@azienda.it tel 347 1234567, checks: {}}\n   x: [\n", "a: 1\n  mario.rossi: @x\n", "a: !!int mario\n",
    "a: &mario.rossi 1\nb: *altro_mario\n", "a: [mario, rossi\nb: 1\n"])
def test_a_broken_file_never_shows_its_text(text):
    code, message = refused(text)
    assert code == "INPUT_INVALID" and "mario" not in message and "347" not in message


def test_the_line_of_a_broken_file_is_said():
    assert "riga 3" in refused("a: 1\nb: 2\nc: ]\n")[1]


def test_the_root_is_a_map():
    assert refused("- 1\n")[0] == "INPUT_INVALID" and refused("")[0] == "INPUT_INVALID"
    assert refused("? [1, 2]\n: x\n")[0] == "INPUT_INVALID"


def test_nested_aliases_do_not_explode():
    bomb = "a0: &a0 [1, 2]\n" + "".join(f"a{i}: &a{i} [*a{i - 1}, *a{i - 1}]\n" for i in range(1, 40))
    assert refused(bomb)[0] == "INPUT_TOO_LARGE"
