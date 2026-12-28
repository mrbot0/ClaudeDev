"""`data-tests.py`: prove sulle tabelle di un modello analitico, in SQLite o CSV."""
import csv
import sqlite3
import time

import pytest
import yaml

from avt import datatests
from avt.errors import AvtError
from test_inputs import _link_dir

SCRIPT = "skills/bi-reporting/scripts/data-tests.py"
SALES = [("1", "1", "C1", "pagato", "10.50"), ("1", "2", "C1", "pagato", "3"), ("2", "1", "C2", "reso", "-4")]
CLIENTS = [("C1", "Anna Bianchi"), ("C2", "Bruno Neri")]
HEAD = ("ordine", "riga", "cliente", "stato", "importo")
TESTS = {"tables": {
    "vendite": [{"not_null": ["cliente", "importo"]}, {"unique": ["ordine", "riga"]},
                {"relationship": {"columns": ["cliente"], "table": "clienti", "to": ["id"]}},
                {"accepted_values": {"column": "stato", "values": ["pagato", "reso"]}}, {"row_count": {"min": 1}}],
    "clienti": [{"unique": ["id"]}]}}


def _csv(root, name, header, rows):
    (root / "dati").mkdir(exist_ok=True)
    with open(root / "dati" / f"{name}.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerows([header, *rows])


def _sqlite(root, sales, clients=CLIENTS, ddl="ordine INTEGER, riga INTEGER, cliente TEXT, stato TEXT, importo NUMERIC"):
    path = root / "dati.db"
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute(f"CREATE TABLE vendite ({ddl})")
    con.execute("CREATE TABLE clienti (id TEXT, nome TEXT)")
    con.executemany("INSERT INTO vendite VALUES (?,?,?,?,?)", sales)
    con.executemany("INSERT INTO clienti VALUES (?,?)", clients)
    con.commit()
    con.close()


def _run(root, sales=SALES, clients=CLIENTS, tests=TESTS, null=None, data="dati"):
    if data == "dati":
        _csv(root, "vendite", HEAD, sales)
        _csv(root, "clienti", ("id", "nome"), clients)
    (root / "prove.yaml").write_text(tests if isinstance(tests, str) else yaml.safe_dump(tests, sort_keys=False), encoding="utf-8")
    return datatests.run(root, data, "prove.yaml", null)


def _one(root, kind, args, sales, **kw):
    return _run(root, sales, tests={"tables": {"vendite": [{kind: args}]}}, **kw)


def _codes(result, severity="error"):
    return [d.code for d in result[2] if d.severity == severity]


def test_good_data(project_root):
    status, extra, details = _run(project_root)
    assert (status, details, extra["errors"], extra["untested"]) == ("pass", [], 0, [])
    assert extra["tables"] == [{"table": "vendite", "rows": 3, "tests": 5}, {"table": "clienti", "rows": 2, "tests": 1}]


def test_good_data_in_sqlite(project_root):
    _sqlite(project_root, SALES)
    assert _run(project_root, data="dati.db")[0] == "pass"


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_cells(project_root, value):
    result = _one(project_root, "not_null", ["cliente", "importo"], [*SALES, ("3", "1", value, "pagato", value)])
    assert result[0] == "fail" and _codes(result) == ["NULLS_FOUND"] * 2
    assert "cliente" in result[2][0].message and "righe: 5" in result[2][0].message


def test_null_in_sqlite(project_root):
    _sqlite(project_root, [*SALES, (3, 1, None, "pagato", 1), (4, 1, "", "pagato", 1)])
    result = _one(project_root, "not_null", ["cliente"], [], data="dati.db")
    assert _codes(result) == ["NULLS_FOUND"] and "2 " in result[2][0].message and "righe: 4, 5" in result[2][0].message


@pytest.mark.parametrize("word", ["NULL", "null", "NaN", "None", "n/a", "\\N", "NA", "#N/A", "#N/D", "n/d", "nil", "<NA>"])
def test_a_word_for_null_is_not_guessed(project_root, word):
    rows = [*SALES, ("3", "1", word, "pagato", "1")]
    status, _, details = _one(project_root, "not_null", ["cliente"], rows)
    assert (status, [d.code for d in details]) == ("not_run", ["NULL_AMBIGUOUS"])
    # dichiarato: è un NULL
    assert _codes(_one(project_root, "not_null", ["cliente"], rows, null=word)) == ["NULLS_FOUND"]
    # dichiarato un altro marcatore, che nei dati c'è: è un testo, ma si dice. `\\N` non è mai un testo qualunque
    status, _, details = _one(project_root, "not_null", ["cliente"], [*rows, ("4", "1", "C1", "pagato", "<vuoto>")], null="<vuoto>")
    assert (status, details[0].code) == ("not_run" if word == "\\N" else "pass", "NULL_AS_TEXT")


@pytest.mark.parametrize("null", ["N", ""])
def test_a_declared_marker_that_never_appears(project_root, null):
    """Senza virgolette la shell passa `\\N` come `N`: il marcatore vero diventerebbe un testo."""
    rows = [*SALES, ("3", "1", "\\N", "pagato", "1")]
    status, _, details = _one(project_root, "not_null", ["cliente"], rows, null=null)
    assert (status, sorted(d.code for d in details)) == ("not_run", ["NULL_AMBIGUOUS", "NULL_AS_TEXT"])
    assert "mai" in str(details) and _one(project_root, "not_null", ["cliente"], SALES, null=null)[::2] == ("pass", [])
    # una colonna S/N fa comparire il marcatore sbagliato, ma `\\N` non è mai un testo qualunque
    rows.append(("4", "1", "C1", "pagato", null))
    assert _one(project_root, "not_null", ["cliente"], rows, null=null)[0] == "not_run"


def test_a_quoted_word_is_a_text(project_root):
    """Un'esportazione con tutto tra virgolette tranne i NULL (FORCE_QUOTE *) dice da sola che `NA` è Napoli."""
    _run(project_root)
    (project_root / "dati" / "vendite.csv").write_text('"cliente","riga"\n"NA","1"\n', encoding="utf-8")
    (project_root / "prove.yaml").write_text("tables: {vendite: [{not_null: [cliente]}]}", encoding="utf-8")
    status, _, details = datatests.run(project_root, "dati", "prove.yaml", "")
    assert (status, [d.code for d in details]) == ("pass", ["NULL_AS_TEXT"])


def test_null_word_in_sqlite_is_text_and_is_told(project_root):
    _sqlite(project_root, [*SALES, (3, 1, "NULL", "pagato", 1)])
    status, _, details = _one(project_root, "not_null", ["cliente"], [], data="dati.db")
    assert (status, [d.code for d in details]) == ("pass", ["NULL_AS_TEXT"])


def test_duplicate_composite_key(project_root):
    result = _one(project_root, "unique", ["ordine", "riga"], [*SALES, SALES[1], SALES[1]])
    assert result[0] == "fail" and _codes(result) == ["DUPLICATE_KEYS"]
    assert "2 righe" in result[2][0].message and "righe: 5, 6" in result[2][0].message


def test_composite_key_with_an_empty_part(project_root):
    """In SQL (1, NULL) e (1, NULL) sono chiavi diverse: il doppione resterebbe nascosto."""
    rows = [*SALES, ("3", "", "C1", "pagato", "1"), ("3", "", "C1", "pagato", "1")]
    result = _one(project_root, "unique", ["ordine", "riga"], rows)
    assert result[0] == "fail" and _codes(result) == ["NULLS_FOUND"] and "righe: 5, 6" in result[2][0].message
    status, _, details = _one(project_root, "unique", {"columns": ["ordine", "riga"], "allow_null": True}, rows)
    assert status == "pass" and [(d.code, d.severity) for d in details] == [("NULLS_FOUND", "warning")]


def test_values_do_not_slide_between_key_columns(project_root):
    rows = [("1", "11", "C1", "pagato", "1"), ("11", "1", "C1", "pagato", "1")]
    assert _one(project_root, "unique", ["ordine", "riga"], rows)[0] == "pass"


def test_same_number_in_two_sqlite_types_is_the_same_key(project_root):
    _sqlite(project_root, [(1, 1, "C1", "pagato", 1), (1.0, 1, "C1", "pagato", 1)], ddl="ordine, riga, cliente, stato, importo")
    assert _codes(_one(project_root, "unique", ["ordine"], [], data="dati.db")) == ["DUPLICATE_KEYS"]
    # da 1e16 in su la virgola mobile si scrive con l'esponente
    _sqlite(project_root, [(10 ** 16, 1, "C1", "pagato", 1), (1e16, 1, "C1", "pagato", 1)], ddl="ordine, riga, cliente, stato, importo")
    assert _codes(_one(project_root, "unique", ["ordine"], [], data="dati.db")) == ["DUPLICATE_KEYS"]


def test_relationship(project_root):
    link = {"columns": ["cliente"], "table": "clienti", "to": ["id"]}
    result = _one(project_root, "relationship", link, [*SALES, ("3", "1", "C9", "pagato", "1")])
    assert result[0] == "fail" and _codes(result) == ["RELATIONSHIP_BROKEN"] and "C9" not in str(result)
    status, _, details = _one(project_root, "relationship", link, [*SALES, ("3", "1", "", "pagato", "1")])
    assert status == "pass" and [(d.code, d.severity) for d in details] == [("NULLS_FOUND", "warning")]


def test_accepted_values(project_root):
    accepted = {"column": "stato", "values": ["pagato", "reso"]}
    result = _one(project_root, "accepted_values", accepted, [*SALES, ("3", "1", "C1", "Pagato", "1")])
    assert result[0] == "fail" and _codes(result) == ["VALUE_NOT_ACCEPTED"] and "Pagato" not in str(result)
    status, _, details = _one(project_root, "accepted_values", {"column": "stato", "values": ["pagato", "reso", "None"]},
                              [*SALES, ("3", "1", "C1", "None", "1")])
    assert (status, details) == ("pass", [])
    _sqlite(project_root, [*SALES, (3, 1, "C1", "None", 1)])  # scritto nell'elenco è un valore: nessun avviso
    tests = {"tables": {"vendite": [{"accepted_values": {"column": "stato", "values": ["pagato", "reso", "None"]}}]}}
    assert _run(project_root, tests=tests, data="dati.db")[2] == []


@pytest.mark.parametrize("limits,status", [({"min": 3, "max": 3}, "pass"), ({"min": 4}, "fail"), ({"max": 2}, "fail")])
def test_row_count(project_root, limits, status):
    result = _one(project_root, "row_count", limits, SALES)
    assert result[0] == status and _codes(result) == ([] if status == "pass" else ["ROW_COUNT_MISMATCH"])


def test_empty_table_proves_nothing(project_root):
    status, _, details = _one(project_root, "row_count", {"min": 0}, [])
    assert (status, [(d.code, d.severity) for d in details]) == ("pass", [("TABLE_EMPTY", "warning")])  # ammesso, ma si vede
    assert {d.code for d in _one(project_root, "row_count", {"min": 1}, [])[2]} == {"ROW_COUNT_MISMATCH", "TABLE_EMPTY"}
    status, _, details = _one(project_root, "not_null", ["cliente"], [])
    assert (status, [d.code for d in details]) == ("not_run", ["TABLE_EMPTY"])
    assert _one(project_root, "row_count", {"max": 0}, [])[0] == "pass"
    assert _codes(_one(project_root, "row_count", {"min": 1}, [])) == ["ROW_COUNT_MISMATCH"]


def test_missing_table_and_column(project_root):
    result = _run(project_root, tests={"tables": {"assente": [{"not_null": ["a"]}], "vendite": [{"not_null": ["sconto"]}]}})
    assert result[0] == "fail" and _codes(result) == ["INPUT_NOT_FOUND", "COLUMN_MISSING"]
    link = {"columns": ["cliente"], "table": "clienti", "to": ["codice"]}
    assert _codes(_one(project_root, "relationship", link, SALES)) == ["COLUMN_MISSING"]


def test_without_a_header_the_first_row_is_not_shown(project_root):
    _csv(project_root, "vendite", ("1", "Anna Bianchi"), [("2", "Bruno Neri")])
    _csv(project_root, "clienti", ("id", "nome"), CLIENTS)
    (project_root / "prove.yaml").write_text("tables: {vendite: [{not_null: [cliente]}]}", encoding="utf-8")
    result = datatests.run(project_root, "dati", "prove.yaml", None)
    assert _codes(result) == ["COLUMN_MISSING"] and "Anna" not in str(result)


def test_computed_column_is_not_read(project_root):
    path = project_root / "dati.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE vendite (a INTEGER, b INTEGER AS (a * 2) VIRTUAL)")
    con.execute("INSERT INTO vendite(a) VALUES (1)")
    con.commit()
    con.close()
    status, _, details = _one(project_root, "not_null", ["b"], [], data="dati.db")
    assert (status, [d.code for d in details]) == ("not_run", ["COLUMN_NOT_COMPARED"])


def test_untested_tables_are_listed(project_root):
    assert _one(project_root, "not_null", ["cliente"], SALES)[1]["untested"] == ["clienti"]


def test_too_many_keys_are_declared(project_root, monkeypatch):
    monkeypatch.setattr(datatests, "MAX_KEYS", 2)
    status, _, details = _one(project_root, "unique", ["ordine", "riga"], SALES)
    assert (status, [d.code for d in details]) == ("not_run", ["SAMPLE_INCOMPLETE"])
    link = {"columns": ["cliente"], "table": "clienti", "to": ["id"]}
    result = _one(project_root, "relationship", link, SALES, clients=[*CLIENTS, ("C3", "x")])
    assert result[0] == "not_run" and _codes(result, "warning") == ["SAMPLE_INCOMPLETE"]


@pytest.mark.parametrize("tests", [
    "", "[]", "tables: {}", "tables: {vendite: []}", "tables: {vendite: {not_null: [a]}}", "tables: {'../x': [{not_null: [a]}]}",
    "tables: {vendite: [{not_null: []}]}", "tables: {vendite: [{not_null: [a, A]}]}", "tables: {vendite: [{boh: [a]}]}",
    "tables: {vendite: [{not_null: [a], unique: [a]}]}", "tables: {vendite: [{not_null: a}]}",
    "tables: {vendite: [{row_count: {}}]}", "tables: {vendite: [{row_count: {min: '1'}}]}", "tables: {vendite: [{row_count: {min: 2, max: 1}}]}",
    "tables: {vendite: [{relationship: {columns: [a, b], table: t, to: [c]}}]}", "tables: {vendite: [{unique: {columns: [a], x: 1}}]}",
    "tables: {vendite: [{unique: {columns: [a], allow_null: 1}}]}",
    "tables: {vendite: [{accepted_values: {column: a, values: [SI, NO]}}]}",  # NO è falso
    "tables: {vendite: [{accepted_values: {column: a, values: [010]}}]}",  # 010 è 8
    "tables: {vendite: [{not_null: [a]}], vendite: [{not_null: [b]}]}", "tables: {vendite: [{not_null: [a]}], Vendite: [{not_null: [b]}]}",
    "tables: {vendite: [{not_null: [a]}]}\naltro: 1"])
def test_malformed_tests(project_root, tests):
    with pytest.raises(AvtError) as error:
        _run(project_root, tests=tests)
    assert (error.value.code, error.value.status) == ("INPUT_INVALID", "fail")


def test_broken_csv(project_root):
    _run(project_root)
    (project_root / "dati" / "vendite.csv").write_text("ordine,riga,cliente,stato,importo\n1,2\n", encoding="utf-8")
    result = datatests.run(project_root, "dati", "prove.yaml", None)
    assert result[0] == "fail" and "INPUT_INVALID" in _codes(result)


def test_paths(project_root, tmp_path):
    _run(project_root)
    (tmp_path / "fuori").mkdir()
    for data, code in (("../fuori", "INPUT_OUTSIDE_ROOT"), ("assente", "INPUT_NOT_FOUND"), ("prove.yaml", "INPUT_INVALID")):
        with pytest.raises(AvtError) as error:
            datatests.run(project_root, data, "prove.yaml", None)
        assert error.value.code == code


def test_a_linked_folder_is_refused(project_root):
    _run(project_root)
    _link_dir(project_root / "copia", project_root / "dati")
    with pytest.raises(AvtError) as error:
        datatests.run(project_root, "copia", "prove.yaml", None)
    assert error.value.code == "INPUT_UNREADABLE"


def test_cost_is_linear(project_root):
    rows = [(str(i), "1", "C1", "pagato", "1") for i in range(200_000)]
    start = time.process_time()
    assert _run(project_root, rows)[0] == "pass"
    assert time.process_time() - start < 15


def test_script(run_script, project_root):
    _run(project_root)
    code, out = run_script(SCRIPT, "--data", "dati", "--tests", "prove.yaml")
    assert (code, out["status"]) == (0, "pass") and "6 prove" in out["summary"]
    _run(project_root, [*SALES, SALES[0]])
    code, out = run_script(SCRIPT, "--data", "dati", "--tests", "prove.yaml", "--null", "\\N")
    assert (code, out["details"][0]["code"]) == (1, "DUPLICATE_KEYS")
