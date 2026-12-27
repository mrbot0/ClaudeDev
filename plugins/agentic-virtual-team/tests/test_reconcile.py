"""`totals-reconcile.py`: i totali del modello analitico confrontati con la fonte."""
import copy
import csv
import sqlite3
import time
from decimal import Decimal

import pytest
import yaml

from avt import dataverify, reconcile
from avt.errors import AvtError

SCRIPT = "skills/bi-reporting/scripts/totals-reconcile.py"
METRIC = {"name": "ricavi_netti", "definition": "righe fatturate, resi esclusi, senza IVA", "unit": "EUR", "aggregate": "sum",
          "model": {"table": "vendite", "column": "importo"}, "source": {"table": "righe_fattura", "column": "imponibile"},
          "dimensions": ["mese", {"model": "area", "source": "zona"}]}
ROWS = [("2026-01", "N", "0.10"), ("2026-01", "N", "0.20"), ("2026-01", "S", "5"), ("2026-02", "N", "-7.25")]


def _csv(root, folder, table, header, rows):
    (root / folder).mkdir(exist_ok=True)
    with open(root / folder / f"{table}.csv", "w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows([header, *rows])


def _run(root, model=ROWS, source=ROWS, metrics=None, files=None, **kw):
    if model is not None:
        _csv(root, "modello", "vendite", ("mese", "area", "importo"), model)
    if source is not None:
        _csv(root, "fonte", "righe_fattura", ("mese", "zona", "imponibile"), source)
    names = []
    for number, items in enumerate(files or [metrics or [METRIC]]):
        names.append(f"metriche{number}.yaml")
        text = items if isinstance(items, str) else yaml.safe_dump({"metrics": items}, allow_unicode=True)
        (root / names[-1]).write_text(text, encoding="utf-8")
    kw = {"model_null": None, "source_null": None, "model_decimal": None, "source_decimal": None, **kw}
    return reconcile.run(root, kw.pop("model_path", "modello"), kw.pop("source_path", "fonte"), names, **kw)


def _metric(**change):
    out = copy.deepcopy(METRIC)
    out.update(change)
    return {key: value for key, value in out.items() if value is not None}


def _codes(result, severity="error"):
    return [d.code for d in result[2] if d.severity == severity]


def test_same_totals(project_root):
    status, extra, details = _run(project_root, source=ROWS[::-1])  # 0.10 + 0.20 in virgola mobile non fa 0.30
    assert (status, details) == ("pass", [])
    assert extra["metrics"] == [{"metric": "ricavi_netti", "model_rows": 4, "source_rows": 4, "groups": 3, "different": 0,
                                 "within_tolerance": 0, "total_equal": True}]


def test_split_rows_still_reconcile(project_root):
    assert _run(project_root, model=[("2026-01", "N", "0.3"), *ROWS[2:]])[0] == "pass"


def test_a_cent_is_a_difference(project_root):
    result = _run(project_root, model=[("2026-01", "N", "0.31"), *ROWS[2:]])
    assert result[0] == "fail" and set(_codes(result)) == {"TOTALS_MISMATCH"}
    text = str([d.message for d in result[2]])
    assert "riga 2" in text and "di più" in text and "0.31" not in text and "2026-01" not in text


def test_equal_total_different_groups(project_root):
    moved = [("2026-01", "N", "0.10"), ("2026-01", "S", "0.20"), *ROWS[2:]]
    status, extra, details = _run(project_root, model=moved)
    assert status == "fail" and extra["metrics"][0]["total_equal"] is True and extra["metrics"][0]["different"] == 2
    assert "totale" in details[0].message and "compensano" in details[0].message


def test_group_on_one_side_only(project_root):
    result = _run(project_root, model=[*ROWS, ("2026-03", "N", "0")])
    assert result[0] == "fail" and "manca nella fonte" in result[2][1].message
    result = _run(project_root, model=ROWS[:3])
    assert result[0] == "fail" and "manca nel modello" in result[2][1].message


def test_dimensions_written_in_two_ways(project_root):
    result = _run(project_root, model=[(f"{a}-01", b, c) for a, b, c in ROWS])
    assert result[0] == "fail" and "nessun gruppo in comune" in result[2][0].message


def test_tolerance_is_declared(project_root):
    near = [("2026-01", "N", "0.31"), ("2026-01", "S", "5.01"), ("2026-02", "N", "-7.24")]
    assert _run(project_root, model=near)[0] == "fail"
    status, extra, details = _run(project_root, model=near, metrics=[_metric(tolerance="0.01")])
    assert status == "pass" and extra["metrics"][0]["within_tolerance"] == 3
    # tre scarti nello stesso verso possono essere un caso: il totale fuori tolleranza si dice, il verso no
    assert [(d.code, d.severity) for d in details] == [("TOTALS_MISMATCH", "warning")] and "verso" not in details[0].message


@pytest.mark.parametrize("up,down,status", [(11, 0, "fail"), (10, 0, "pass"), (60, 40, "pass"), (70, 30, "fail"), (30, 70, "fail")])
def test_small_differences_on_the_same_side(project_root, up, down, status):
    """Un arrotondamento sbaglia in su e in giù quasi alla pari: oltre 3,3 radici di n non è un caso (p < 0,001)."""
    source = [(f"g{i}", "N", "1") for i in range(up + down)]
    model = [(a, b, "1.01" if i < up else "0.99") for i, (a, b, _) in enumerate(source)]
    result = _run(project_root, model=model, source=source, metrics=[_metric(tolerance="0.01")])
    assert result[0] == status and [d.code for d in result[2]] == ["TOTALS_MISMATCH"]
    message = result[2][0].message
    assert f"in {up} gruppi e di meno in {down}." in message if status == "fail" else "verso" not in message


def test_groups_that_differ_only_in_case_or_spaces(project_root):
    rows = [("2026-01", "N", "1"), ("2026-01", "Sud", "2"), ("2026-01", "Est Europa", "3")]
    other = [("2026-01", "N", "1"), ("2026-01", "SUD ", "2"), ("2026-01", "est  europa", "3")]
    result = _run(project_root, model=rows, source=other)
    assert result[0] == "fail" and "maiuscole" in result[2][0].message and "2 gruppi" in result[2][0].message
    assert "maiuscole" not in _run(project_root, model=rows, source=[*rows[:2], ("2026-01", "Ovest", "3")])[2][0].message


@pytest.mark.parametrize("aggregate", ["sum", "count", "count_distinct"])
def test_no_value_at_all_proves_nothing(project_root, aggregate):
    empty = [(a, b, "") for a, b, _ in ROWS]
    status, extra, details = _run(project_root, model=empty, source=empty, metrics=[_metric(aggregate=aggregate)])
    assert status == "not_run" and [d.code for d in details if d.code != "NULLS_FOUND"] == ["NOT_ENOUGH_DATA"]
    assert _run(project_root, model=empty, metrics=[_metric(aggregate=aggregate)])[0] == "fail"  # la differenza si vede
    zero = [(a, b, "0") for a, b, _ in ROWS]
    assert _run(project_root, model=empty, source=zero)[0] == "not_run" and _run(project_root, model=zero, source=zero)[0] == "pass"


def test_without_dimensions_only_the_total_is_compared(project_root):
    status, _, details = _run(project_root, metrics=[_metric(dimensions=[])])
    assert (status, [d.code for d in details]) == ("pass", ["NOT_COMPARED"])


# ------------------------------------------------------------ numeri: nessuno si indovina

@pytest.mark.parametrize("cell,without,point,comma", [
    ("1.234", "NUMBER_AMBIGUOUS", "1.234", "NUMBER_INVALID"),  # milleduecentotrentaquattro, o uno e 234 millesimi
    ("1,5", "NUMBER_AMBIGUOUS", "NUMBER_INVALID", "1.5"),
    ("1,234", "NUMBER_AMBIGUOUS", "NUMBER_INVALID", "1.234"),
    ("1.234,56", "NUMBER_AMBIGUOUS", "NUMBER_INVALID", "NUMBER_INVALID"),  # il separatore delle migliaia non si legge mai
    ("1,234.56", "NUMBER_AMBIGUOUS", "NUMBER_INVALID", "NUMBER_INVALID"),
    ("1.234.567", "NUMBER_AMBIGUOUS", "NUMBER_INVALID", "NUMBER_INVALID"),
    ("1234.5", "1234.5", "1234.5", "NUMBER_INVALID"), ("0.125", "0.125", "0.125", "NUMBER_INVALID"),
    ("-.5", "-0.5", "-0.5", "NUMBER_INVALID"), ("1234.567", "1234.567", "1234.567", "NUMBER_INVALID"),
    ("-12", "-12", "-12", "-12"), (" 12 ", "12", "12", "12"), ("007", "7", "7", "7"),
    ("NaN", *["NUMBER_INVALID"] * 3), ("inf", *["NUMBER_INVALID"] * 3), ("1e5", *["NUMBER_INVALID"] * 3),
    ("12 €", *["NUMBER_INVALID"] * 3), ("1 234", *["NUMBER_INVALID"] * 3), ("(5)", *["NUMBER_INVALID"] * 3),
    ("+5", *["NUMBER_INVALID"] * 3), ("٣", *["NUMBER_INVALID"] * 3), ("1.", *["NUMBER_INVALID"] * 3),
    ("9" * 41, *["NUMBER_INVALID"] * 3), ("", None, None, None),
    ("NULL", *["NULL_AMBIGUOUS"] * 3), ("\\N", *["NULL_AMBIGUOUS"] * 3),
    ("NA", *["NULL_AMBIGUOUS"] * 3), ("#N/A", *["NULL_AMBIGUOUS"] * 3)])
def test_cells(cell, without, point, comma):
    for decimal, expected in ((None, without), (".", point), (",", comma)):
        found = reconcile.number(b"T" + cell.encode(), decimal, sure=False)
        assert found == (expected if expected is None or expected.isupper() else Decimal(expected)), decimal


def test_cells_with_a_declared_null_or_from_sqlite():
    assert reconcile.number(b"TNULL", None, sure=True) == "NUMBER_INVALID"
    assert reconcile.number(b"N", None, sure=False) is None
    assert reconcile.number(b"I12", None, sure=True) == 12
    assert reconcile.number(b"F0.1", None, sure=True) == Decimal("0.1")
    assert reconcile.number(b"F1e-07", None, sure=True) == Decimal("0.0000001")
    for cell in (b"Finf", b"F1e+300", b"Bab"):
        assert reconcile.number(cell, None, sure=True) == "NUMBER_INVALID"


def test_unreadable_numbers_stop_the_metric(project_root):
    result = _run(project_root, model=[*ROWS, ("2026-02", "N", "NaN")], source=[*ROWS, ("2026-02", "N", "NaN")])
    assert result[0] == "fail" and _codes(result) == ["NUMBER_INVALID"] * 2
    assert "righe: 6" in result[2][0].message and result[1]["metrics"][0]["total_equal"] is None


def test_ambiguous_numbers_are_not_compared(project_root):
    rows = [("2026-01", "N", "1.234")]
    status, _, details = _run(project_root, model=rows, source=rows)
    assert (status, {d.code for d in details}) == ("not_run", {"NUMBER_AMBIGUOUS"})
    assert _run(project_root, model=rows, source=[("2026-01", "N", "1,234")], model_decimal=".", source_decimal=",")[0] == "pass"


def test_empty_cells_add_nothing_and_are_told(project_root):
    status, _, details = _run(project_root, model=[*ROWS, ("2026-02", "N", "")])
    assert status == "pass" and [(d.code, d.severity) for d in details] == [("NULLS_FOUND", "warning")]


def test_null_word(project_root):
    rows = [*ROWS, ("2026-02", "N", "NULL")]
    assert _run(project_root, model=rows)[0] == "not_run"
    assert _run(project_root, model=rows, model_null="NULL")[0] == "pass"
    grouped = [*ROWS, ("NULL", "N", "1")]
    status, _, details = _run(project_root, model=grouped, source=[*ROWS, ("", "N", "1")])
    assert (status, [d.code for d in details]) == ("not_run", ["NULL_AMBIGUOUS"])
    assert _run(project_root, model=grouped, source=[*ROWS, ("", "N", "1")], model_null="NULL")[0] == "pass"


def test_a_declared_marker_that_never_appears(project_root):
    rows = [*ROWS, ("\\N", "N", "1")]
    status, _, details = _run(project_root, model=rows, source=rows, model_null="X", source_null="\\N")
    assert status == "fail"  # il testo \\N del modello non è il NULL della fonte
    assert "NULL_AMBIGUOUS" in [d.code for d in details]
    status, _, details = _run(project_root, model=rows, source=rows, model_null="X", source_null="X")
    assert (status, [d.code for d in details]) == ("not_run", ["NULL_AMBIGUOUS"] * 2) and "mai" in details[0].message
    count = _metric(aggregate="count", dimensions=["mese"], model={"table": "vendite", "column": "area"},
                    source={"table": "righe_fattura", "column": "zona"})
    named = [(a, "NA", c) for a, _, c in ROWS]
    assert _run(project_root, model=named, source=named, model_null="", source_null="", metrics=[count])[0] == "not_run"
    assert _run(project_root, model_null="X", source_null="X")[0] == "pass"  # nessuna parola dubbia: non serviva
    # `\\N` accanto a un marcatore che c'è: la colonna S/N della fonte non lo giustifica
    rows.append(("X", "N", "1"))
    status, _, details = _run(project_root, model=rows, source=rows, model_null="X", source_null="X")
    assert (status, [d.code for d in details]) == ("not_run", ["NULL_AMBIGUOUS"] * 2)


# ------------------------------------------------------------ altre aggregazioni e SQLite

def test_count_and_distinct(project_root):
    count = _metric(name="righe", aggregate="count", tolerance=None)
    distinct = _metric(name="mesi", aggregate="count_distinct", model={"table": "vendite", "column": "mese"},
                       source={"table": "righe_fattura", "column": "mese"}, dimensions=[{"model": "area", "source": "zona"}])
    status, extra, _ = _run(project_root, metrics=[count, distinct])
    assert status == "pass" and [m["total_equal"] for m in extra["metrics"]] == [True, None]
    status, extra, _ = _run(project_root, model=[*ROWS, ROWS[0]], metrics=[count, distinct])
    assert status == "fail" and [m["different"] for m in extra["metrics"]] == [1, 0]


def _db(root, name, tables):
    con = sqlite3.connect(root / name)
    for table, (ddl, rows) in tables.items():
        con.execute(f"CREATE TABLE {table} ({ddl})")
        con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)
    con.commit()
    con.close()


def test_sqlite_model_against_a_csv_source(project_root):
    _db(project_root, "bi.db", {"vendite": ("mese TEXT, area TEXT, importo REAL", ROWS)})
    assert _run(project_root, model=None, model_path="bi.db")[0] == "pass"


def test_model_and_source_in_the_same_database(project_root):
    _db(project_root, "bi.db", {"vendite": ("mese TEXT, area TEXT, importo TEXT", ROWS),
                               "righe_fattura": ("mese TEXT, zona TEXT, imponibile TEXT", ROWS)})
    assert _run(project_root, model=None, source=None, model_path="bi.db", source_path="bi.db")[0] == "pass"
    same = _metric(source={"table": "Vendite", "column": "importo"}, dimensions=["mese"])
    result = _run(project_root, model=None, source=None, model_path="bi.db", source_path="bi.db", metrics=[same])
    assert result[0] == "fail" and _codes(result) == ["INPUT_INVALID"]


def test_the_time_limit_restarts_at_every_read(project_root, monkeypatch):
    _db(project_root, "bi.db", {"vendite": ("mese TEXT, area TEXT, importo TEXT", ROWS)})
    calls, allow = [], dataverify._Sqlite.allow
    monkeypatch.setattr(dataverify._Sqlite, "allow", lambda self, size: (calls.append(size), allow(self, size)))
    assert _run(project_root, model=None, model_path="bi.db", metrics=[METRIC, _metric(name="altra")])[0] == "pass"
    assert len(calls) == 3


def test_floating_point_column_is_told(project_root):
    _db(project_root, "bi.db", {"vendite": ("mese TEXT, area TEXT, importo REAL",
                                            [("2026-01", "N", 0.1 + 0.2), *ROWS[2:]])})
    result = _run(project_root, model=None, model_path="bi.db")
    assert result[0] == "fail" and "virgola mobile" in result[2][0].message


def test_empty_tables_prove_nothing(project_root):
    status, _, details = _run(project_root, model=[], source=[])
    assert (status, [d.code for d in details]) == ("not_run", ["TABLE_EMPTY"])
    assert _run(project_root, model=[])[0] == "fail"


# ------------------------------------------------------------ definizione unica

@pytest.mark.parametrize("change,word", [
    ({"aggregate": "count"}, "aggregate"), ({"unit": "USD"}, "unit"), ({"definition": "con IVA"}, "definition"),
    ({"model": {"table": "vendite", "column": "lordo"}}, "model"), ({"tolerance": "1"}, "tolerance"), ({"dimensions": ["mese"]}, "dimensions"),
    ({"name": "Ricavi Netti", "unit": "USD"}, "unit")])
def test_two_definitions(project_root, change, word):
    for files in ([[METRIC, _metric(**change)]], [[METRIC], [_metric(**change)]]):
        status, extra, details = _run(project_root, files=files)
        assert status == "fail" and [d.code for d in details] == ["METRIC_AMBIGUOUS"] and word in details[0].message
        assert extra["metrics"] == []


def test_the_same_definition_twice(project_root):
    again = _metric(name="Ricavi netti", definition="righe fatturate,  resi esclusi, senza IVA", tolerance="0.00")
    status, extra, details = _run(project_root, files=[[METRIC], [again]])
    assert status == "pass" and [(d.code, d.severity) for d in details] == [("METRIC_AMBIGUOUS", "warning")]
    assert len(extra["metrics"]) == 1


@pytest.mark.parametrize("change", [
    {"name": None}, {"name": 5}, {"definition": None}, {"unit": ""}, {"aggregate": "avg"}, {"model": None}, {"model": {"table": "vendite"}},
    {"model": {"table": "../x", "column": "a"}}, {"dimensions": None}, {"dimensions": "mese"}, {"dimensions": [1]},
    {"dimensions": ["mese", "MESE"]}, {"dimensions": [{"model": "a"}]}, {"tolerance": 0.01}, {"tolerance": "0,01"}, {"tolerance": "-1"},
    {"filtro": "x"}])
def test_malformed_metrics(project_root, change):
    with pytest.raises(AvtError) as error:
        _run(project_root, metrics=[_metric(**change)])
    assert (error.value.code, error.value.status) == ("INPUT_INVALID", "fail")


@pytest.mark.parametrize("text", ["", "metrics: []", "metrics: 1", "metrics: [1]", "metrics: [{}]\nmetrics: [{}]"])
def test_malformed_file(project_root, text):
    with pytest.raises(AvtError) as error:
        _run(project_root, files=[text])
    assert error.value.code == "INPUT_INVALID"


def test_missing_column_and_table(project_root):
    result = _run(project_root, metrics=[_metric(model={"table": "vendite", "column": "lordo"}),
                                         _metric(name="altra", source={"table": "assente", "column": "a"})])
    assert result[0] == "fail" and _codes(result) == ["COLUMN_MISSING", "INPUT_NOT_FOUND"]


def test_too_many_groups(project_root, monkeypatch):
    monkeypatch.setattr(reconcile, "MAX_GROUPS", 2)
    result = _run(project_root)
    assert result[0] == "fail" and _codes(result) == ["INPUT_TOO_LARGE"]


def test_many_different_groups_are_summed_up(project_root):
    rows = [(f"g{i}", "N", "1") for i in range(500)]
    status, extra, details = _run(project_root, model=[(a, b, "2") for a, b, _ in rows], source=rows)
    assert status == "fail" and extra["metrics"][0]["different"] == 500 and len(details) == 1 + reconcile.MAX_SHOWN


def test_cost_is_linear(project_root):
    rows = [(f"m{i % 5000}", "N", f"{i}.{i % 100:02}") for i in range(200_000)]
    start = time.process_time()
    assert _run(project_root, model=rows, source=rows[::-1], model_decimal=".", source_decimal=".")[0] == "pass"
    assert time.process_time() - start < 15


def test_script(run_script, project_root):
    _run(project_root)
    args = ("--model", "modello", "--source", "fonte", "--metrics", "metriche0.yaml")
    code, out = run_script(SCRIPT, *args)
    assert (code, out["status"]) == (0, "pass") and "1 metriche" in out["summary"]
    _run(project_root, model=ROWS[:3])
    code, out = run_script(SCRIPT, *args, "--model-decimal", ".", "--source-null", "")
    assert (code, out["details"][0]["code"]) == (1, "TOTALS_MISMATCH")
    code, out = run_script(SCRIPT, *args, "--model-decimal", ";")
    assert (code, out["details"][0]["code"]) == (2, "ARGS_INVALID")
