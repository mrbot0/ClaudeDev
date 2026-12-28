"""Contratto dei dati su CSV (S5) e lettore `avt.tabular`."""
import time

import pytest
import yaml

from avt import datacontract, tabular
from avt.errors import AvtError

SCRIPT = "skills/ml-engineering/scripts/data-contract.py"


@pytest.fixture
def check(project_root):
    """Controlla `rows` (righe di testo) con le regole `columns`."""
    def _check(rows, columns, name="d.csv", **top):
        (project_root / name).write_text("\n".join(rows) + "\n", encoding="utf-8")
        (project_root / "c.yaml").write_text(yaml.safe_dump({"columns": columns, **top}), encoding="utf-8")
        return datacontract.check(project_root, name, "c.yaml")
    return _check


def codes(details):
    return {d.code for d in details}


def one(check, value, **rule):
    """L'esito di una colonna `x` con un solo valore."""
    return check(["id,x", f"1,{value}"], {"id": {"type": "integer"}, "x": rule})


@pytest.mark.parametrize("word", ["NULL", "null", "NaN", "None", "n/a", "\\N", "NA", "#N/A", "#N/D", "n/d", "nil", "<NA>"])
def test_every_word_for_null_is_a_doubt(check, word):
    """Lo stesso elenco di `data-tests.py`: due letture dello stesso file non possono dire cose diverse."""
    status, _, details = one(check, word, type="string")
    assert (status, codes(details)) == ("not_run", {"NULL_AMBIGUOUS"})


def test_a_file_without_header_shows_no_value(check):
    status, _, details = check(["101,Mario Rossi,mario.rossi@example.com", "102,Anna Bianchi,anna@example.com"],
                               {"id": {"type": "integer"}, "nome": {"type": "string"}, "email": {"type": "string"}})
    said = " ".join(d.message for d in details)
    assert status == "fail" and "colonna 2 del file" in said and "intestazione" in said
    assert not any(value in said for value in ("101", "Mario", "mario", "example"))


def test_good_file(check):
    status, extra, details = check(
        ["id,eta,citta,peso", "1,30,Roma,70.5", "2,41,Oslo,", '3,25,"L\'Aquila, AQ",1e2'],
        {"id": {"type": "integer", "unique": True}, "eta": {"type": "integer", "min": 0, "max": 120},
         "citta": {"type": "string"}, "peso": {"type": "number", "required": False, "max_empty": 0.5}})
    assert status == "pass", details
    assert extra["rows"] == 3 and extra["empty"] == {"peso": 0.3333}


@pytest.mark.parametrize("value", ['"1,5"', '"1.234,56"', "NaN", "nan", "inf", "NULL", "1_000", " 1", "+1", "1.", ".5", "１", "1e999",
                                   "0x10", "007"])
def test_numbers_are_not_guessed(check, value):
    status, _, details = one(check, value, type="number")
    assert status == "fail" and codes(details) == {"CONTRACT_VIOLATION"}


@pytest.mark.parametrize("value", ["1.0", "1e3", "1.234", "true", '"1,000"'])
def test_integers_are_not_guessed(check, value):
    assert one(check, value, type="integer")[0] == "fail"


@pytest.mark.parametrize("rule,value,good", [
    ("date", "2026-02-28", True), ("date", "2026-02-30", False), ("date", "28/02/2026", False), ("date", "20260228", False),
    ("date", "2026-02-28T10:00:00", False), ("datetime", "2026-02-28T10:00:00Z", True), ("datetime", "2026-02-28 10:00", True),
    ("datetime", "2026-02-28T10:00:00.123456789+01:00", True), ("datetime", "2026-02-28", False),
    ("datetime", "1772272800", False), ("boolean", "True", True), ("boolean", "1", False), ("boolean", "si", False),
    ("number", "-0.5", True), ("integer", "-3", True), ("integer", "9" * 5000, False)])
def test_types(check, rule, value, good):
    assert (one(check, value, type=rule)[0] == "pass") is good


def test_mixed_time_zones_are_a_violation(check):
    status, _, _ = check(["x", "2026-02-28T10:00:00Z", "2026-02-28T10:00:00"], {"x": {"type": "datetime"}})
    assert status == "fail"


@pytest.mark.parametrize("value", ["NULL", "NA", "n/a", "NaN", "None", "\\N", "  NULL  "])
def test_null_text_is_not_guessed(check, value):
    """In una colonna di testo `NA` può essere la Namibia: lo dice chi scrive il contratto."""
    status, _, details = one(check, value, type="string")
    assert status == "not_run" and codes(details) == {"NULL_AMBIGUOUS"}
    assert one(check, value, type="string", allowed=[value])[0] == "pass"


def test_null_text_declared(check):
    rows, columns = ["x,y", "NA,1", "b,2"], {"x": {"type": "string"}, "y": {"type": "integer"}}
    assert check(rows, columns, null_text=[])[0] == "pass"
    assert check(rows, columns, null_text=["NA"])[0] == "fail"  # vuoto in una colonna obbligatoria


def test_empty_cells(check):
    rows = ["x,y", "1,a", "2,", "3,", "4,d"]
    x = {"type": "integer"}
    assert check(rows, {"x": x, "y": {"type": "string"}})[0] == "fail"
    assert check(rows, {"x": x, "y": {"type": "string", "required": False}})[0] == "pass"
    assert check(rows, {"x": x, "y": {"type": "string", "required": False, "max_empty": 0.5}})[0] == "pass"
    assert check(rows, {"x": x, "y": {"type": "string", "required": False, "max_empty": 0.4}})[0] == "fail"


@pytest.mark.parametrize("value", ["   ", "\t", "\u00a0"])
def test_a_cell_of_spaces_is_empty(check, value):
    rows = ["id,x"] + [f"{i},{value}" for i in range(4)]
    columns = {"id": {"type": "integer"}, "x": {"type": "string"}}
    assert check(rows, columns)[0] == "fail"
    columns["x"] = {"type": "string", "required": False, "max_empty": 0.5}
    status, extra, _ = check(rows, columns)
    assert status == "fail" and extra["empty"] == {"x": 1.0}


def test_declared_null_text_with_spaces_around(check):
    status, extra, _ = check(["x,y", " NA ,1"], {"x": {"type": "string", "required": False}, "y": {"type": "integer"}},
                             null_text=["NA"])
    assert status == "pass" and extra["empty"] == {"x": 1.0}


def test_a_rule_written_twice_is_refused(check, project_root):
    check(["a,b", "x,-5"], {"a": {"type": "string"}, "b": {"type": "integer"}})
    (project_root / "c.yaml").write_text("columns:\n  a: {type: string}\n  b: {type: integer, min: 0}\n  b: {type: integer}\n",
                                         encoding="utf-8")
    with pytest.raises(AvtError) as caught:
        datacontract.check(project_root, "d.csv", "c.yaml")
    assert caught.value.code == "INPUT_INVALID" and "riga 4" in caught.value.message


def test_unique_compares_values(check):
    assert check(["x", "1.0", "1.00"], {"x": {"type": "number", "unique": True}})[0] == "fail"
    assert check(["x,y", ",1", ",2"], {"x": {"type": "string", "unique": True, "required": False},
                                       "y": {"type": "integer"}})[0] == "pass"


def test_range_and_allowed(check):
    assert one(check, "5", type="integer", min=6)[0] == "fail"
    assert one(check, "5", type="integer", max=5)[0] == "pass"
    assert one(check, "2020-01-01", type="date", min="2020-01-02")[0] == "fail"
    assert one(check, "b", type="string", allowed=["a"])[0] == "fail"
    assert one(check, "2.0", type="number", allowed=[2])[0] == "pass"


def test_columns_must_match(check):
    x = {"x": {"type": "integer"}}
    assert check(["x,z", "1,2"], x)[0] == "fail"
    assert check(["X", "1"], x)[0] == "fail"
    assert check(["y", "1"], x)[0] == "fail"


def test_values_are_never_shown_and_details_stay_few(check):
    status, _, details = check(["x"] + ["segretissimo"] * 5000, {"x": {"type": "integer"}})
    assert status == "fail" and len(details) == 1
    assert "segretissimo" not in str(details) and "5000" in details[0].message and "2, 3, 4" in details[0].message


def test_no_rows_is_not_a_pass(check):
    status, _, details = check(["x"], {"x": {"type": "integer"}})
    assert status == "not_run" and codes(details) == {"TABLE_EMPTY"}


@pytest.mark.parametrize("columns", [
    {}, {"x": "integer"}, {"x": {}}, {"x": {"type": "int"}}, {"x": {"type": "string", "min": 1}}, {"x": {"type": "string", "regex": "a"}},
    {"x": {"type": "integer", "max_empty": 0.1}}, {"x": {"type": "integer", "required": False, "max_empty": 2}},
    {"x": {"type": "integer", "min": 3, "max": 2}}, {"x": {"type": "integer", "min": "3"}}, {"x": {"type": "string", "allowed": [True]}},
    {"x": {"type": "string", "allowed": []}}, {"x": {"type": "boolean", "allowed": ["true"]}}, {"x": {"type": "integer", "unique": "si"}}])
def test_contract_is_strict(check, columns):
    with pytest.raises(AvtError) as caught:
        check(["x", "1"], columns)
    assert caught.value.code == "INPUT_INVALID"


# ---------------------------------------------------------------- lettore

def read(root, text, name="t.csv"):
    (root / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    columns, rows = tabular.rows(root, name)
    return columns, list(rows)


def test_reader(project_root):
    assert read(project_root, "\ufeffa,b\r\n1,\"x\r\ny\"\"z\"\r\n,2\r\n") == (["a", "b"], [(2, ["1", 'x\r\ny"z']), (4, ["", "2"])])


@pytest.mark.parametrize("tail", ["\n", "\r\n\r\n", "\n  \n", "\n\n\n"])
def test_blank_lines_at_the_end_are_not_rows(project_root, tail):
    assert read(project_root, "a,b\n1,2\n" + tail)[1] == [(2, ["1", "2"])]
    assert read(project_root, "a\n1\n" + tail)[1] == [(2, ["1"])]


def test_a_blank_line_in_the_middle_is_still_wrong(project_root):
    with pytest.raises(AvtError) as caught:
        read(project_root, "a,b\n1,2\n\n3,4\n")
    assert caught.value.code == "INPUT_INVALID" and ":3:" in caught.value.message
    assert read(project_root, 'a\n1\n\n2\n""\n')[1] == [(2, ["1"]), (3, [""]), (4, ["2"]), (5, [""])]  # una colonna: celle vuote


@pytest.mark.parametrize("name,text,code,status", [
    ("t.parquet", "a,b\n1,2", "FORMAT_UNSUPPORTED", "not_run"), ("t.csv", "a;b\n1;2", "FORMAT_UNSUPPORTED", "not_run"),
    ("t.csv", "a\tb\n1\t2", "FORMAT_UNSUPPORTED", "not_run"), ("t.csv", "", "INPUT_INVALID", "fail"),
    ("t.csv", "a,a\n1,2", "INPUT_INVALID", "fail"), ("t.csv", "a,\n1,2", "INPUT_INVALID", "fail"),
    ("t.csv", "a,b\n1", "INPUT_INVALID", "fail"), ("t.csv", "a,b\n1,2,3", "INPUT_INVALID", "fail"),
    ("t.csv", 'a,b\n1,"2', "INPUT_INVALID", "fail"), ("t.csv", b"a,b\n1,\xff", "INPUT_UNREADABLE", "fail")])
def test_reader_refuses(project_root, name, text, code, status):
    with pytest.raises(AvtError) as caught:
        read(project_root, text, name)
    assert (caught.value.code, caught.value.status) == (code, status)


def test_reader_paths(project_root, monkeypatch):
    for arg, code in (("../t.csv", "INPUT_OUTSIDE_ROOT"), ("manca.csv", "INPUT_NOT_FOUND")):
        with pytest.raises(AvtError) as caught:
            tabular.rows(project_root, arg)
        assert caught.value.code == code
    monkeypatch.setattr(tabular, "MAX_ROWS", 2)
    with pytest.raises(AvtError) as caught:
        read(project_root, "a\n1\n2\n3\n")
    assert caught.value.code == "INPUT_TOO_LARGE"
    with pytest.raises(AvtError) as caught:
        read(project_root, "a\n1\n" + "\n" * 9)
    assert caught.value.code == "INPUT_TOO_LARGE"


def test_reader_refuses_links(project_root):
    (project_root / "vero.csv").write_text("a\n1\n", encoding="utf-8")
    try:
        (project_root / "t.csv").symlink_to(project_root / "vero.csv")
    except OSError:
        pytest.skip("collegamenti non permessi")
    with pytest.raises(AvtError) as caught:
        tabular.rows(project_root, "t.csv")
    assert caught.value.code == "INPUT_UNREADABLE"


def test_cost_is_linear(check):
    columns = {"id": {"type": "integer", "unique": True}, "x": {"type": "number"}, "d": {"type": "date"}}

    def cost(n):
        start = time.process_time()
        assert check(["id,x,d"] + [f"{i},{i}.5,2026-01-01" for i in range(n)], columns)[0] == "pass"
        return time.process_time() - start
    cost(1000)
    assert cost(80_000) < 12 * max(cost(20_000), 0.05)


def test_script(project_root, run_script):
    (project_root / "c.yaml").write_text("columns: {x: {type: integer}}", encoding="utf-8")
    (project_root / "d.csv").write_text("x\n1\n", encoding="utf-8")
    code, data = run_script(SCRIPT, "--data", "d.csv", "--contract", "c.yaml")
    assert code == 0 and data["rows"] == 1, data
    (project_root / "d.csv").write_text('x\n"1,5"\n', encoding="utf-8")
    code, data = run_script(SCRIPT, "--data", "d.csv", "--contract", "c.yaml")
    assert code == 1 and data["details"][0]["code"] == "CONTRACT_VIOLATION" and "virgola" in data["details"][0]["message"]
