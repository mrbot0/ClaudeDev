"""`data-verify.py`: gli stessi dati in due file SQLite o in due cartelle di esportazioni CSV."""
import hashlib
import random
import sqlite3
import time
from contextlib import closing

import pytest

from avt import dataverify
from avt.errors import AvtError

SCRIPT = "skills/database-porting/scripts/data-verify.py"
ROWS = [("1", "Anna", "10.50"), ("2", "Bruno\ncon a capo", "\\N"), ("3", 'Carla "C"', "0")]


def _csv(root, folder, rows, header=("id", "nome", "saldo"), name="clienti", encoding="utf-8"):
    import csv
    (root / folder).mkdir(exist_ok=True)
    with open(root / folder / f"{name}.csv", "w", newline="", encoding=encoding) as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _db(root, name, rows, ddl="CREATE TABLE clienti (id INTEGER PRIMARY KEY, nome TEXT, saldo REAL)"):
    path = root / name
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute(ddl)
    con.executemany(f"INSERT INTO clienti VALUES ({','.join('?' * len(rows[0]))})" if rows else "SELECT 1", rows or [()])
    con.commit()
    con.close()
    return path


def _verify(root, source="a", target="b", tables="clienti", sample=20, null="\\N", keys=("clienti=id",)):
    return dataverify.verify(root, source, target, tables, sample, null, list(keys))


def _codes(result, severity="error"):
    return [d.code for d in result[2] if d.severity == severity]


def test_same_rows_in_another_order(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", [(r[2], r[0], r[1]) for r in reversed(ROWS)], header=("SALDO", "ID", "Nome"))
    status, extra, details = _verify(project_root)
    assert (status, details) == ("pass", [])
    assert extra["tables"] == [{"table": "clienti", "source_rows": 3, "target_rows": 3, "same": True}]


def test_missing_row(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", ROWS[:2])
    result = _verify(project_root)
    assert result[0] == "fail" and _codes(result) == ["ROW_COUNT_MISMATCH", "SAMPLE_MISMATCH"]
    assert "3" in result[2][1].message


def test_duplicate_in_place_of_another_row(project_root):
    rows = [("x", "1"), ("x", "1"), ("y", "2"), ("y", "2")]
    _csv(project_root, "a", rows, header=("a", "b"))
    _csv(project_root, "b", [("x", "1")] * 3 + [("y", "2")], header=("a", "b"))
    assert _codes(_verify(project_root, keys=())) == ["CHECKSUM_MISMATCH"]
    _csv(project_root, "b", [("x", "1")] * 4, header=("a", "b"))  # con uno XOR passerebbe
    assert _codes(_verify(project_root, keys=())) == ["CHECKSUM_MISMATCH"]


def test_changed_value_names_the_column_not_the_value(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", [ROWS[0], ROWS[1], ("3", "Dora", "0")])
    result = _verify(project_root)
    assert _codes(result) == ["CHECKSUM_MISMATCH", "SAMPLE_MISMATCH"]
    assert "nome" in result[2][1].message and "Dora" not in str(result) and "Carla" not in str(result)


def test_values_do_not_slide_between_columns(project_root):
    _csv(project_root, "a", [("1", "ab", "c")])
    _csv(project_root, "b", [("1", "a", "bc")])
    assert "CHECKSUM_MISMATCH" in _codes(_verify(project_root))


def _raw(root, folder, data, name="clienti"):
    (root / folder).mkdir(exist_ok=True)
    (root / folder / f"{name}.csv").write_bytes(data.encode())


def _pair(root, a, b, **kw):
    _raw(root, "a", a)
    _raw(root, "b", b)
    return _verify(root, **{"keys": (), **kw})


def test_null_and_empty(project_root):
    assert "CHECKSUM_MISMATCH" in _codes(_pair(project_root, "id,a,b\n1,,\\N\n", "id,a,b\n1,\\N,\n"))
    same = "id,a,b\n1,,\\N\n"
    assert _pair(project_root, same, same)[0] == "pass"
    status, _, details = _verify(project_root, null=None)
    assert status == "not_run" and [d.code for d in details] == ["NULL_AMBIGUOUS"]


@pytest.mark.parametrize("null, a, b", [
    ("", "1,,\n2,\"\",x\n", "1,\"\",\n2,\"\",x\n"),          # NULL diventato testo vuoto
    ("\\N", "1,\\N,\n", "1,\"\\N\",\n"),                     # NULL diventato il testo \N
    ("\\N", "1,\\N,x\n", "1,,x\n")])
def test_null_that_becomes_text(project_root, null, a, b):
    assert "CHECKSUM_MISMATCH" in _codes(_pair(project_root, "id,a,b\n" + a, "id,a,b\n" + b, null=null))


@pytest.mark.parametrize("null, a, b", [
    ("\\N", "1,\n2,x\n", "1,\"\"\n2,x\n"),   # i NULL della partenza sono campi vuoti, il marcatore non c'è
    ("\\N", "1,\"\"\n", "1,\"\"\n"),         # tutto tra virgolette: anche i NULL
    ("", "1,\n2,x\n", "1,\n2,x\n"),          # mai un "" : chi esporta potrebbe non distinguere
    ("", "1,\"\"\n", "1,\"\"\n")])
def test_unproven_marker_is_not_a_pass(project_root, null, a, b):
    status, _, details = _pair(project_root, "id,n\n" + a, "id,n\n" + b, null=null)
    assert status == "not_run" and [d.code for d in details] == ["NULL_AMBIGUOUS"]


@pytest.mark.parametrize("rows, warned", [
    ('"1",""\n"2","x"\n', 2),      # testi vuoti e nessun NULL: un avviso per file
    ('"1",\n"2","x"\n', 0),        # NULL e nessun testo vuoto
    ('"1",\n"2",""\n', 0),         # gli uni e gli altri
    ('"1","a\nb"\n"2","c"\n', 0),
    ('"1","a\nb"\n"2",""\n', 2)])
def test_everything_quoted_proves_the_empty_marker(project_root, rows, warned):
    status, _, details = _pair(project_root, "id,n\n" + rows, '"id","n"\n' + rows, null="")
    assert status == "pass" and [(d.code, d.severity) for d in details] == [("NULL_NOT_PROVEN", "warning")] * warned


def test_null_not_proven_names_the_file_and_the_columns(project_root):
    names = [f"c{i:02}" for i in range(60)]
    empty = ",".join(names) + '\n"x"' + ',""' * 59 + "\n"
    details = _pair(project_root, empty, empty.replace('"x",""', '"x",'), null="")[2]
    found = [d for d in details if d.code == "NULL_NOT_PROVEN"]
    assert len(found) == 1 and "a/clienti.csv" in found[0].message and "QUOTE_ALL" in found[0].message
    assert "c00" not in found[0].message and "c01, c02" in found[0].message
    assert "c20" in found[0].message and "c21" not in found[0].message and "altre 39" in found[0].message


def test_everything_quoted_still_sees_a_lost_null(project_root):
    result = _pair(project_root, 'id,n\n"1",\n', 'id,n\n"1",""\n', null="")
    assert _codes(result) == ["CHECKSUM_MISMATCH"] and _codes(result, "warning") == ["NULL_NOT_PROVEN"]


@pytest.mark.parametrize("a, b, null", [
    ('"1",""\n"2","x"\n', '1,""\n2,x\n', ""),          # la prova vale per file: la destinazione non ce l'ha
    ('1,""\n2,x\n', '"1",""\n"2","x"\n', ""),
    ('"1",""\n"2",x\n', '"1",""\n"2",x\n', ""),        # un solo campo senza virgolette
    ('"",""\n', '"",""\n', ""), (",\n", ",\n", ""),     # solo campi vuoti: nessuna prova
    ('"1",""\n', '"1",""\n', "\\N"), ('"1",""\n', '"1",""\n', None)])
def test_no_proof_when_a_field_is_not_quoted(project_root, a, b, null):
    status, _, details = _pair(project_root, '"id","n"\n' + a, '"id","n"\n' + b, null=null)
    assert status == "not_run" and "NULL_AMBIGUOUS" in [d.code for d in details]
    assert "FORCE_QUOTE" in details[0].message


def test_empty_marker_when_both_forms_are_there(project_root):
    data = 'id,n\n1,\n2,""\n'
    assert _pair(project_root, data, 'id,n\r\n2,""\r\n1,\r\n', null="")[0] == "pass"


@pytest.mark.parametrize("a, b", [
    ('1,"a\nb"\n', '1,"a\r\nb"\n'), ("1,a \n", "1,a\n"), ('1,"a""b"\n', "1,ab\n"), ("1,è\n", "1,e\u0300\n")])
def test_text_is_compared_exactly(project_root, a, b):
    assert "CHECKSUM_MISMATCH" in _codes(_pair(project_root, "id,n\n" + a, "id,n\n" + b))


def test_quotes_are_only_a_way_to_write(project_root):
    assert _pair(project_root, 'id,n\n1,"a,\n""b"""\n2,x', '"id","n"\r\n"2","x"\r\n"1","a,\n""b"""\r\n')[0] == "pass"


def test_single_column_with_empty_rows(project_root):
    assert "ROW_COUNT_MISMATCH" in _codes(_pair(project_root, "n\na\n\n", "n\na\n"))


def test_key_and_table_names(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", [ROWS[0], ROWS[1], ("3", "Dora", "0")])
    assert "SAMPLE_MISMATCH" in _codes(_verify(project_root, keys=["CLIENTI=ID"]))
    ddl = 'CREATE TABLE "ordini vecchi" (id INTEGER PRIMARY KEY)'
    for name in ("a.db", "b.db"):
        con = sqlite3.connect(project_root / name)
        con.execute(ddl)
        con.execute('INSERT INTO "ordini vecchi" VALUES (1)')
        con.commit()
        con.close()
    assert _verify(project_root, "a.db", "b.db", "ordini vecchi", null=None, keys=())[0] == "pass"


def test_extra_table_in_the_target(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", ROWS)
    _csv(project_root, "b", ROWS, name="scarti")
    result = _verify(project_root)
    assert result[0] == "pass" and _codes(result, "warning") == ["SCHEMA_EXTRA"] and "scarti" in result[2][0].message


def test_same_source_and_target(project_root):
    _csv(project_root, "a", ROWS)
    for target in ("a", "./a/"):
        with pytest.raises(AvtError) as err:
            _verify(project_root, "a", target)
        assert err.value.code == "ARGS_INVALID"


def test_wide_header_is_linear(project_root):
    names = [f"c{i}" for i in range(20_000)]
    begin = time.perf_counter()
    result = _pair(project_root, ",".join(names) + "\n" + "1," * 19_999 + "1\n",
                   ",".join(reversed(names)) + "\n" + "1," * 19_999 + "1\n")
    assert result[0] == "pass" and time.perf_counter() - begin < 3


def test_sample_memory_has_a_ceiling(project_root, monkeypatch):
    monkeypatch.setattr(dataverify, "_MAX_CELLS", 3000)
    _csv(project_root, "a", [(str(i), "a", "x") for i in range(20_000)])
    _csv(project_root, "b", [(str(i), "b", "x") for i in range(20_000)])
    result = _verify(project_root, sample=1000)
    assert "SAMPLE_INCOMPLETE" in _codes(result, "warning")
    assert 0 < _codes(result).count("SAMPLE_MISMATCH") <= 1000


def test_null_not_declared_but_counts_differ(project_root):
    _csv(project_root, "a", [("1", "", "x")])
    _csv(project_root, "b", [("1", "", "x"), ("2", "", "x")])
    assert _codes(_verify(project_root, null=None)) == ["ROW_COUNT_MISMATCH", "SAMPLE_MISMATCH"]


def test_duplicate_key(project_root):
    _csv(project_root, "a", [("1", "a", "x"), ("1", "b", "x")])
    _csv(project_root, "b", [("1", "a", "x"), ("1", "c", "x")])
    result = _verify(project_root)
    assert _codes(result) == ["CHECKSUM_MISMATCH"] and _codes(result, "warning") == ["KEY_DUPLICATE"]


def test_columns(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", [r[:2] for r in ROWS], header=("id", "nome"))
    assert _codes(_verify(project_root)) == ["COLUMN_MISSING"]
    _csv(project_root, "b", [(*r, "1") for r in ROWS], header=("id", "nome", "saldo", "nuova"))
    result = _verify(project_root)
    assert result[0] == "pass" and _codes(result, "warning") == ["SCHEMA_EXTRA"]


@pytest.mark.parametrize("data", [
    b"", b"id,nome,saldo\n1,a\n", b'id,nome,saldo\n1,"a,b\n', b"id,id,saldo\n1,2,3\n", b"id,ID,saldo\n1,2,3\n",
    b"id;nome;saldo\n1;a;2\n", b'id,nome,saldo\n1,a"b,2\n', b'id,nome,saldo\n1, "a",2\n', b'id,nome,saldo\n1,"a"b,2\n',
    b"id,nome,saldo\n\n", b"id,,saldo\n1,2,3\n"])
def test_malformed_csv(project_root, data):
    _csv(project_root, "a", ROWS)
    (project_root / "b").mkdir()
    (project_root / "b/clienti.csv").write_bytes(data)
    result = _verify(project_root)
    assert result[0] == "fail" and _codes(result) == ["INPUT_INVALID"]


def test_not_utf8(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", [("1", "perché", "2")], encoding="latin-1")
    assert _codes(_verify(project_root)) == ["INPUT_UNREADABLE"]
    _csv(project_root, "b", ROWS, encoding="utf-8-sig")
    assert _verify(project_root)[0] == "pass"


def test_missing_table_does_not_stop_the_others(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", ROWS)
    _csv(project_root, "a", ROWS, name="ordini")
    status, extra, details = _verify(project_root, tables="ordini,clienti")
    assert status == "fail" and [d.code for d in details] == ["INPUT_NOT_FOUND"]
    assert extra["tables"][0]["table"] == "clienti"


def test_tables_left_out_and_empty(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "a", ROWS, name="ordini")
    _csv(project_root, "b", ROWS)
    result = _verify(project_root)
    assert result[0] == "pass" and _codes(result, "warning") == ["TABLES_NOT_COMPARED"]
    _csv(project_root, "a", [])
    _csv(project_root, "b", [])
    result = _verify(project_root)
    assert result[0] == "not_run" and "TABLES_NOT_COMPARED" in _codes(result, "warning")


@pytest.mark.parametrize("kw", [
    {"tables": ""}, {"tables": "../x"}, {"tables": "a,,b"}, {"tables": "clienti,clienti"}, {"sample": -1},
    {"keys": ["clienti"]}, {"keys": ["altra=id"]}, {"keys": ["clienti=id", "clienti=nome"]}, {"sample": 10**6}])
def test_bad_arguments(project_root, kw):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", ROWS)
    with pytest.raises(AvtError) as err:
        _verify(project_root, **kw)
    assert err.value.code == "ARGS_INVALID"


def test_unknown_key_column(project_root):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", ROWS)
    assert _codes(_verify(project_root, keys=["clienti=manca"])) == ["INPUT_INVALID"]


def test_sqlite_equal_and_different(project_root):
    rows = [(1, "Anna", 1.5), (2, None, -0.0), (3, "", 2.0)]
    a, _ = _db(project_root, "a.db", rows), _db(project_root, "b.db", rows[::-1])
    before = hashlib.sha256(a.read_bytes()).hexdigest()
    assert _verify(project_root, "a.db", "b.db", null=None, keys=())[0] == "pass"
    _db(project_root, "b.db", [rows[0], (2, "", -0.0), rows[2]])
    result = _verify(project_root, "a.db", "b.db", null=None, keys=())
    assert _codes(result) == ["CHECKSUM_MISMATCH", "SAMPLE_MISMATCH"] and "chiave 2" in result[2][1].message
    assert hashlib.sha256(a.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in project_root.iterdir()) == ["a.db", "b.db"]


def test_sqlite_type_of_a_value_counts(project_root):
    ddl = "CREATE TABLE clienti (id INTEGER PRIMARY KEY, v)"
    _db(project_root, "a.db", [(1, 1)], ddl)
    for value in ("1", 1.0, b"1"):
        _db(project_root, "b.db", [(1, value)], ddl)
        assert "CHECKSUM_MISMATCH" in _codes(_verify(project_root, "a.db", "b.db", null=None, keys=()))


def test_sqlite_open_journal_is_refused(project_root):
    _db(project_root, "a.db", [(1, "a", 1.0)])
    _db(project_root, "b.db", [(1, "a", 1.0)])
    (project_root / "b.db-wal").write_bytes(b"x")
    with pytest.raises(AvtError) as err:
        _verify(project_root, "a.db", "b.db", null=None)
    assert err.value.code == "INPUT_INVALID" and "-wal" in err.value.message


def test_sqlite_persistent_journal(project_root):
    for name in ("a.db", "b.db"):
        con = sqlite3.connect(project_root / name)
        con.execute("PRAGMA journal_mode=PERSIST")
        con.execute("CREATE TABLE clienti (id INTEGER PRIMARY KEY)")
        con.execute("INSERT INTO clienti VALUES (1)")
        con.commit()
        con.close()
    journal = project_root / "b.db-journal"
    assert journal.stat().st_size
    assert _verify(project_root, "a.db", "b.db", null=None, keys=())[0] == "pass"
    journal.write_bytes(b"\xd9\xd5\x05\xf9 \xa1c\xd7" + journal.read_bytes()[8:])
    with pytest.raises(AvtError) as err:
        _verify(project_root, "a.db", "b.db", null=None, keys=())
    assert err.value.code == "INPUT_INVALID"


def test_sqlite_only_real_tables(project_root):
    _db(project_root, "a.db", [(1, "a", 1.0)])
    path = _db(project_root, "b.db", [(1, "a", 1.0)])
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE clienti RENAME TO vera")
    con.execute("CREATE VIEW clienti AS SELECT * FROM vera")
    con.commit()
    con.close()
    assert _codes(_verify(project_root, "a.db", "b.db", null=None)) == ["INPUT_NOT_FOUND"]


def _computed(root, column, rows=1):
    """Due file uguali con la colonna calcolata `column`."""
    for name in ("a.db", "b.db"):
        (root / name).unlink(missing_ok=True)
        with closing(sqlite3.connect(root / name)) as con:
            con.execute(f"CREATE TABLE clienti (id INTEGER PRIMARY KEY{column if column[0] == ',' else ''})")
            con.executemany("INSERT INTO clienti (id) VALUES (?)", ((i,) for i in range(rows)))
            if column[0] != ",":  # aggiunta dopo non si calcola qui, ma solo in lettura
                con.execute(f"ALTER TABLE clienti ADD COLUMN {column}")
            con.commit()


@pytest.mark.parametrize("column, rows", [
    ("v AS (zeroblob(200000000))", 200),
    ("".join(f", v{i} AS (zeroblob(90000))" for i in range(1900)), 3),
    # SQLite non guarda l'orologio in mezzo a un'espressione: queste durerebbero decine di secondi
    ("v AS (" + "+".join(f"instr(zeroblob({80000 + i}), zeroblob(40000)||x'01')" for i in range(900)) + ")", 1),
    # il modello di LIKE è ricorsivo: esaurisce lo stack e il processo muore
    ("v AS (replace(hex(zeroblob(20000)),'0','a') LIKE replace(hex(zeroblob(12000)),'0','%a')||'b')", 1),
], ids=["valore", "colonne", "tempo", "stack"])
def test_sqlite_computed_columns_are_not_evaluated(project_root, column, rows):
    _computed(project_root, column, rows)
    start = time.monotonic()
    result = _verify(project_root, "a.db", "b.db", null=None)
    assert result[0] == "not_run" and _codes(result, "warning") == ["COLUMN_NOT_COMPARED"]
    assert result[1]["tables"][0]["same"] is None and time.monotonic() - start < 3


def test_sqlite_stored_columns_next_to_a_computed_one(project_root):
    _computed(project_root, ", v AS (id * 2), s TEXT AS (hex(id)) STORED", 9)
    assert _verify(project_root, "a.db", "b.db", null=None)[0] == "not_run"
    ddl = "CREATE TABLE clienti (id INTEGER PRIMARY KEY, v, s TEXT)"
    rows = [(i, 0, str(i).encode().hex()) for i in range(9)]
    _db(project_root, "b.db", rows, ddl)  # calcolata solo nella partenza
    result = _verify(project_root, "a.db", "b.db", null=None)
    assert result[0] == "not_run" and _codes(result, "warning") == ["COLUMN_NOT_COMPARED"]
    _db(project_root, "b.db", [*rows[:8], (8, 0, "x")], ddl)
    result = _verify(project_root, "a.db", "b.db", null=None)
    assert result[0] == "fail" and _codes(result) == ["CHECKSUM_MISMATCH", "SAMPLE_MISMATCH"]
    _db(project_root, "b.db", [(i, r[2]) for i, r in enumerate(rows)], "CREATE TABLE clienti (id INTEGER PRIMARY KEY, s TEXT)")
    assert _codes(_verify(project_root, "a.db", "b.db", null=None)) == ["COLUMN_MISSING"]


def test_sqlite_key_that_is_computed(project_root):
    _computed(project_root, "v AS (id)", 2)
    assert _codes(_verify(project_root, "a.db", "b.db", null=None, keys=("clienti=v",))) == ["INPUT_INVALID"]
    _db(project_root, "a.db", [(1, 1), (2, 3)], "CREATE TABLE clienti (id INTEGER PRIMARY KEY, v)")
    result = _verify(project_root, "a.db", "b.db", null=None, keys=("clienti=v",))
    assert result[0] == "fail" and _codes(result) == ["CHECKSUM_MISMATCH"]


@pytest.mark.skipif(not hasattr(sqlite3.Connection, "setlimit"), reason="serve Python 3.11")
def test_sqlite_long_stored_value(project_root, monkeypatch):
    monkeypatch.setattr(dataverify, "MAX_VALUE_BYTES", 5000)
    for name in ("a.db", "b.db"):
        _db(project_root, name, [(1, "x" * 6000, 1.0)])
    result = _verify(project_root, "a.db", "b.db", null=None)
    assert result[0] == "fail" and _codes(result) == ["INPUT_TOO_LARGE"] and "5000 byte" in result[2][0].message


def test_sqlite_has_a_time_limit(project_root, monkeypatch):
    monkeypatch.setattr(dataverify, "_SECONDS", 0.1)
    monkeypatch.setattr(dataverify, "_SECONDS_PER_MIB", 0)
    for name in ("a.db", "b.db"):
        _db(project_root, name, [(i, "x", 1.0) for i in range(100_000)])
    start = time.monotonic()
    result = _verify(project_root, "a.db", "b.db", null=None)
    assert result[0] == "fail" and _codes(result) == ["INPUT_TOO_LARGE"] and "secondi" in result[2][0].message
    assert time.monotonic() - start < 2


@pytest.mark.parametrize("data", [b"", b"non sqlite", b"SQLite format 3\x00" + b"\xff" * 5000])
def test_not_a_database(project_root, data):
    _db(project_root, "a.db", [(1, "a", 1.0)])
    (project_root / "b.db").write_bytes(data)
    try:
        assert set(_codes(_verify(project_root, "a.db", "b.db", null=None))) == {"INPUT_INVALID"}
    except AvtError as exc:
        assert exc.code == "INPUT_INVALID"


def test_mixed_sources_and_containment(project_root, tmp_path):
    _db(project_root, "a.db", [(1, "a", 1.0)])
    _csv(project_root, "b", ROWS)
    with pytest.raises(AvtError) as err:
        _verify(project_root, "a.db", "b")
    assert err.value.code == "INPUT_INVALID"
    with pytest.raises(AvtError) as err:
        _verify(project_root, str(tmp_path), "b")
    assert err.value.code == "INPUT_OUTSIDE_ROOT"


def test_key_that_may_be_personal_is_not_shown(project_root):
    _csv(project_root, "a", [("anna@ditta.it", "a", "1")])
    _csv(project_root, "b", [("anna@ditta.it", "b", "1")])
    result = _verify(project_root)
    assert "SAMPLE_MISMATCH" in _codes(result) and "anna" not in str(result)


def test_one_different_row_among_many_is_found(project_root):
    rows = [(str(i), f"nome {i}", "1") for i in range(60_000)]
    _csv(project_root, "a", rows)
    changed = list(rows)
    changed[41_234] = ("41234", "altro", "1")
    random.Random(1).shuffle(changed)
    _csv(project_root, "b", changed)
    begin = time.perf_counter()
    result = _verify(project_root)
    assert time.perf_counter() - begin < 15
    assert _codes(result) == ["CHECKSUM_MISMATCH", "SAMPLE_MISMATCH"] and "41234" in result[2][1].message


def test_script(project_root, run_script):
    _csv(project_root, "a", ROWS)
    _csv(project_root, "b", ROWS[:1])
    args = ["--root", str(project_root), "--source", "a", "--target", "b"]
    code, out = run_script(SCRIPT, *args, "--tables", "clienti", "--null", "\\N", "--key", "clienti=id", "--sample", "1")
    assert code == 1 and [d["code"] for d in out["details"]] == ["ROW_COUNT_MISMATCH", "SAMPLE_MISMATCH"]
    assert run_script(SCRIPT, *args)[1]["details"][0]["code"] == "ARGS_INVALID"
