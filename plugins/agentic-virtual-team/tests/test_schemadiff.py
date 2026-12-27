"""`schema-diff.py`: schema di partenza e di destinazione secondo una mappa dei tipi dichiarata."""
import time

import pytest

from avt import schemadiff
from avt.errors import AvtError

SCRIPT = "skills/database-porting/scripts/schema-diff.py"
MAP = """source: oracle
target: postgres
types:
  VARCHAR2(n): varchar(n)
  VARCHAR2(n CHAR): varchar(n)
  NUMBER(p,s): numeric(p,s)
  NUMBER(10,0): bigint
  NUMBER: numeric
  DATE: timestamp(0)
  CLOB: text
"""
SRC = """CREATE TABLE app.clienti (
  id NUMBER(10,0) NOT NULL,
  nome VARCHAR2(50 CHAR) DEFAULT 'x' NOT NULL,
  saldo NUMBER(12,2),
  nato DATE,
  CONSTRAINT pk PRIMARY KEY (id), CONSTRAINT uq UNIQUE (nome)
);
CREATE TABLE ordini (id NUMBER(10,0) PRIMARY KEY, cliente NUMBER(10,0) REFERENCES app.clienti (id) ON DELETE CASCADE);
ALTER TABLE ordini ADD CONSTRAINT ck CHECK (id > 0);
COMMENT ON TABLE ordini IS 'x';
"""
DST = """create table clienti (
  nome character varying(50) not null default 'x' unique, id int8 primary key,
  nato timestamp(0) without time zone, saldo decimal(12, 2)
);
create table if not exists ordini (id bigint, cliente bigint, primary key (id), check (id > 0));
alter table only ordini add constraint fk foreign key (cliente) references clienti on delete cascade;
"""


def _diff(root, source=SRC, target=DST, types=MAP):
    for name, text in (("s.sql", source), ("t.sql", target), ("m.yaml", types)):
        (root / name).write_text(text, encoding="utf-8")
    return schemadiff.check(root, "s.sql", "t.sql", "m.yaml")


def _codes(result, severity="error"):
    return [d.code for d in result[2] if d.severity == severity]


def test_equivalent_schema(project_root):
    status, extra, details = _diff(project_root)
    assert (status, details) == ("pass", [])
    assert extra["tables"] == 2 and extra["columns"] == 6


@pytest.mark.parametrize("old,new,code", [
    ("decimal(12, 2)", "decimal(12, 3)", "TYPE_MISMATCH"),
    ("id int8 primary", "id smallint primary", "TYPE_MISMATCH"),
    ("without time zone", "with time zone", "TYPE_MISMATCH"),
    (", saldo decimal(12, 2)", "", "COLUMN_MISSING"),
    (" unique,", ",", "CONSTRAINT_MISSING"),
    ("not null default 'x'", "default 'x'", "CONSTRAINT_MISSING"),
    (" default 'x'", "", "CONSTRAINT_MISSING"),
    (" on delete cascade", "", "CONSTRAINT_MISSING"),
    (", check (id > 0)", "", "CONSTRAINT_MISSING"),
    (" primary key,", " not null,", "CONSTRAINT_MISSING"),
])
def test_one_difference(project_root, old, new, code):
    assert old in DST
    status, _, details = _diff(project_root, target=DST.replace(old, new))
    assert status == "fail" and _codes((0, 0, details)) == [code]


def test_missing_table_and_foreign_key(project_root):
    status, _, details = _diff(project_root, target=DST.split("alter")[0])
    assert status == "fail" and _codes((0, 0, details)) == ["CONSTRAINT_MISSING"]
    result = _diff(project_root, target=DST.split("create table if")[0])
    assert _codes(result) == ["COLUMN_MISSING"] and result[2][0].where == "ordini"


def test_type_without_an_entry_is_never_guessed(project_root):
    status, _, details = _diff(project_root, types=MAP.replace("  DATE: timestamp(0)\n", ""))
    assert status == "fail" and _codes((0, 0, details)) == ["TYPE_MISMATCH"]
    assert "mappa" in details[0].message


def test_extra_in_target_is_a_warning(project_root):
    result = _diff(project_root, target=DST + "alter table ordini add column nota text not null;\ncreate table log (a int);")
    assert result[0] == "pass" and _codes(result, "warning") == ["SCHEMA_EXTRA", "SCHEMA_EXTRA"]


def test_changed_expression_is_not_judged(project_root):
    target = DST.replace("id > 0", "id >= 1").replace("default 'x'", "default lower('X')")
    result = _diff(project_root, target=target)
    assert result[0] == "not_run" and _codes(result, "warning") == ["SQL_UNCHECKED", "SQL_UNCHECKED"]
    pairs = MAP + "expressions: {clienti.nome: {\"'x'\": lower('X')}, id > 0: (ID >= 1), SYSDATE: LOCALTIMESTAMP(0)}\n"
    status, _, details = _diff(project_root, target=target, types=pairs)
    assert status == "pass" and [d.code for d in details] == ["EXPRESSION_DECLARED", "EXPRESSION_UNUSED", "EXPRESSION_DECLARED"]
    shown = " ".join(d.message for d in details)
    assert "LOWER" in shown and "clienti.nome" in shown and "volte: ordini" in shown and "SYSDATE" in details[1].message


def _one(root, dialect, old, new, types, extra=""):
    listed = "".join(f"  {line}\n" for line in types)
    return _diff(root, old, new, f"source: {dialect}\ntarget: postgres\ntypes:\n{listed}{extra}")


NUM = ["NUMBER(p,s): numeric(p,s)", "NUMBER: numeric", "VARCHAR2(n): varchar(n)"]


@pytest.mark.parametrize("old, new, status", [
    ("0", "1", "fail"), ("0", "0.0", "pass"), ("(-1)", "'-1'::integer", "not_run"), ("7", "'7'::numeric", "not_run"),
    ("1", "true", "pass"), ("1", "false", "fail"), ("7", "null", "fail"), ("null", "null::numeric", "pass"),
    ("1", "abs(1)", "not_run"), ("1+1", "2", "not_run"), ("'NO'", "'SI'", "fail"), ("'NO'", "'NO'::character varying", "pass"),
    ("'a'", "'A'", "fail"), ("'NO'", "'NO'::character varying(1)", "not_run"),
    ("'NO'", "'NO'::varchar(5)", "pass"), ("'NO'", "'NO'::char", "not_run"), ("'NO'", "'NO'::text", "not_run"),
    ("q'[l'ora]'", "'l''ora'", "pass"),
    ("N'x'", "'x'", "pass"), ("''", "''", "fail"), ("'Y'", "true", "not_run")])
def test_default_values(project_root, old, new, status):
    # `''` in Oracle è NULL: nella destinazione diventa un testo vuoto che prima non c'era
    result = _one(project_root, "oracle", f"create table t (a varchar2(5) default {old} not null)",
                  f"create table t (a varchar(5) default {new} not null)", NUM)
    expected = "pass" if old == "''" else status
    assert result[0] == expected
    if old == "''":
        assert _codes(result, "warning") == ["SCHEMA_EXTRA"]
    if status == "fail" and old != "''":
        assert _codes(result) == ["CONSTRAINT_MISSING"]


def test_escaped_text_of_mysql(project_root):
    result = _one(project_root, "mysql", "create table t (a varchar(9) default 'l\\'ora')",
                  "create table t (a varchar(9) default 'l''ora')", ["VARCHAR(n): varchar(n)"])
    assert (result[0], result[2]) == ("pass", [])


def test_check_replaced_by_another(project_root):
    old = "create table t (a number(5,0), check (a > 0))"
    more = _one(project_root, "oracle", old, "create table t (a numeric(5,0), check (a > -100), check (a < 9))", NUM)
    assert more[0] == "not_run" and "SCHEMA_EXTRA" in _codes(more, "warning")


@pytest.mark.parametrize("dialect, old, new, types, status", [
    ("oracle", "a number(5,0) default 7", "a numeric(5,0) generated always as identity", NUM, "fail"),
    ("mssql", "a int identity(1000,10)", "a integer generated always as identity", ["INT: integer"], "fail"),
    ("mssql", "a int identity(1000,1)", "a integer generated always as identity", ["INT: integer"], "not_run"),
    ("postgres", "a int, unique nulls not distinct (a)", "a int, unique (a)", ["int: int"], "fail"),
    ("postgres", "a int not null, unique nulls not distinct (a)", "a int not null, unique (a)", ["int: int"], "pass"),
    ("mssql", "a int identity(1000,10)", "a integer generated by default as identity (start with 5000 increment by 10)",
     ["INT: integer"], "pass"),
    ("oracle", "a number(5,0) generated by default as identity minvalue 1 maxvalue 9999999999999999999999999999 increment by 1 "
     "start with 1 cache 20 noorder nocycle nokeep noscale", "a numeric(5,0) generated by default as identity", NUM, "pass"),
    ("oracle", "a number(5,0) generated by default as identity cycle", "a numeric(5,0) generated by default as identity", NUM,
     "not_run"),
    ("sqlite", "a integer primary key", "a bigint primary key", ["INTEGER: bigint"], "fail"),
    ("sqlite", "a integer, primary key (a)", "a bigint primary key", ["INTEGER: bigint"], "fail"),
    ("sqlite", "a integer primary key", "a bigserial primary key", ["INTEGER: bigint"], "pass"),
    ("sqlite", "a integer, b integer, primary key (a, b)", "a bigint, b bigint, primary key (a, b)", ["INTEGER: bigint"], "pass"),
    ("mysql", "a varchar(200) not null, unique key u (a(10))", "a varchar(200) not null unique", ["VARCHAR(n): varchar(n)"],
     "fail"),
    ("oracle", "a number primary key, unique (a)", "a numeric primary key", NUM, "pass"),
    ("mssql", "a int, unique (a)", "a integer unique", ["INT: integer"], "fail"),
    ("mssql", "a int, unique (a)", "a integer, unique nulls not distinct (a)", ["INT: integer"], "pass"),
    ("oracle", "a number unique", "a numeric unique", NUM, "pass"),
    ("oracle", "a number, b number, unique (a, b)", "a numeric, b numeric, unique (a, b)", NUM, "not_run"),
    ("mysql", "a varchar(9) collate utf8mb4_0900_ai_ci", "a varchar(9)", ["VARCHAR(n): varchar(n)"], "not_run"),
    ("mssql", "a int, b as (a*2)", "a integer", ["INT: integer"], "not_run"),
])
def test_losses_that_were_silent(project_root, dialect, old, new, types, status):
    result = _one(project_root, dialect, f"create table t ({old})", f"create table t ({new})", types)
    assert result[0] == status, result[2]
    assert status == "pass" or result[2]


def test_collation_declared_in_the_map(project_root):
    result = _one(project_root, "mysql", "create table t (a varchar(9)) ENGINE=InnoDB AUTO_INCREMENT=5 DEFAULT CHARSET=utf8mb4 "
                  "COLLATE=utf8mb4_bin", "create table t (a varchar(9))", ["VARCHAR(n): varchar(n)"],
                  "expressions: {COLLATE utf8mb4_bin: COLLATE DEFAULT}\n")
    assert result[0] == "pass" and _codes(result, "warning") == ["EXPRESSION_DECLARED"]


@pytest.mark.parametrize("old, new, status", [
    ("", "temp ", "fail"), ("", "unlogged ", "fail"), ("global temporary ", "", "not_run"),
    ("global temporary ", "temporary ", "not_run")])
def test_temporary_tables(project_root, old, new, status):
    result = _one(project_root, "oracle", f"create {old}table t (a number)", f"create {new}table t (a numeric)", NUM)
    assert result[0] == status


def test_unknown_table_option_is_not_a_pass(project_root):
    assert _one(project_root, "oracle", "create table t (a number) partition by hash (a)", "create table t (a numeric)", NUM
                )[0] == "not_run"


@pytest.mark.parametrize("rule, old, new, status", [
    ("VARCHAR2(n): varchar(10)", "varchar2(4000)", "varchar(10)", "not_run"),
    ("VARCHAR2(n): varchar(10)", "varchar2(9)", "varchar(10)", "pass"),
    ("VARCHAR2(n): text", "varchar2(4000)", "text", "pass"),
    ("NUMBER(p,s): integer", "number(38,10)", "integer", "not_run"),
    ("NUMBER(p,s): integer", "number(9,0)", "integer", "pass"),
    ("NUMBER(p,s): integer", "number(10,0)", "integer", "not_run"),
    ("NUMBER(p,s): bigint", "number(18,0)", "bigint", "pass"),
    ("NUMBER(p,s): numeric(p,2)", "number(9,4)", "numeric(9,2)", "not_run"),
    ("TIMESTAMP(n): timestamp", "timestamp(9)", "timestamp", "not_run"),
    ("TIMESTAMP(n): timestamp(3)", "timestamp(3)", "timestamp(3)", "pass"),
    ("BOH(n): text", "boh(3)", "text", "pass"),
    ("BOH(n): uuid", "boh(3)", "uuid", "not_run"),
    ("ENUM(...): text", "enum('a','b')", "text", "not_run"),
    ("ENUM('a','b'): text", "enum('a','b')", "text", "pass"),
])
def test_placeholder_that_disappears(project_root, rule, old, new, status):
    result = _one(project_root, "oracle", f"create table t (a {old})", f"create table t (a {new})", [rule])
    assert result[0] == status, result[2]
    assert ("TYPE_LOSSY" in _codes(result, "warning")) == (status == "not_run")


@pytest.mark.parametrize("dialect, rule, old, new, lossy", [
    ("oracle", "NUMBER: integer", "number", "integer", True),
    ("oracle", "NUMBER: numeric(9,2)", "number", "numeric(9,2)", True),
    ("oracle", "NUMBER: numeric", "number", "numeric", False),
    ("oracle", "NUMBER(*,0): integer", "number(*,0)", "integer", True),
    ("oracle", "INTEGER: integer", "integer", "integer", True),
    ("mysql", "DECIMAL: bigint", "decimal", "bigint", False),
    ("mysql", "INT: integer", "int", "integer", False),
    ("oracle", "CLOB: varchar(10)", "clob", "varchar(10)", True),
    ("oracle", "CLOB: text", "clob", "text", False),
    ("mssql", "NVARCHAR(MAX): varchar(10)", "nvarchar(max)", "varchar(10)", True),
    ("mssql", "NVARCHAR(MAX): text", "nvarchar(max)", "text", False),
    ("postgres", "varchar: varchar(5)", "varchar", "varchar(5)", True),
    ("mysql", "TINYTEXT: varchar(255)", "tinytext", "varchar(255)", False),
    ("oracle", "DATE: date", "date", "date", True),
    ("oracle", "DATE: timestamp(0)", "date", "timestamp(0)", False),
    ("mysql", "DATE: date", "date", "date", False),
    ("oracle", "TIMESTAMP(n) WITH TIME ZONE: timestamp(n)", "timestamp(6) with time zone", "timestamp(6)", True),
    ("oracle", "TIMESTAMP WITH TIME ZONE: timestamp", "timestamp with time zone", "timestamp", True),
    ("oracle", "TIMESTAMP(n) WITH TIME ZONE: timestamptz(n)", "timestamp(6) with time zone", "timestamptz(6)", False),
    ("mssql", "DATETIMEOFFSET: timestamp", "datetimeoffset", "timestamp", True),
    ("postgres", "timestamptz: timestamp", "timestamptz", "timestamp", True),
])
def test_type_without_a_limit_that_gets_one(project_root, dialect, rule, old, new, lossy):
    result = _one(project_root, dialect, f"create table t (a {old})", f"create table t (a {new})", [rule])
    assert result[0] == "pass" and _codes(result, "warning") == ["TYPE_LOSSY"] * lossy, result[2]


DUMP = """CREATE TABLE public.c (
    id bigint NOT NULL,
    d numeric(5,2) DEFAULT 0.00
);
ALTER TABLE public.c OWNER TO marco;
"""
IDENTITY = """ALTER TABLE public.c ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.c_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
"""
SERIAL = """CREATE SEQUENCE public.c_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER TABLE public.c_id_seq OWNER TO marco;
ALTER SEQUENCE public.c_id_seq OWNER TO marco;
ALTER SEQUENCE public.c_id_seq OWNED BY public.c.id;
ALTER TABLE ONLY public.c ALTER COLUMN id SET DEFAULT nextval('public.c_id_seq'::regclass);
"""
PG = ["bigint: bigint", "numeric(p,s): numeric(p,s)"]


@pytest.mark.parametrize("old, new, status", [
    (IDENTITY, IDENTITY, "pass"), (SERIAL, SERIAL, "pass"), (IDENTITY, SERIAL, "pass"), (SERIAL, IDENTITY, "pass"),
    (IDENTITY, "", "fail"), (SERIAL, "", "fail"),
    (SERIAL, SERIAL.replace("BY 1", "BY 2"), "fail"), (IDENTITY.replace("WITH 1", "WITH 50"), SERIAL, "not_run"),
    # una sequenza che nessuna colonna usa non è confrontata: si dichiara
    (SERIAL, IDENTITY + "CREATE SEQUENCE altra;", "not_run"), (SERIAL, SERIAL + "ALTER SEQUENCE c_id_seq RESTART;", "not_run")])
def test_numbering_of_pg_dump(project_root, old, new, status):
    result = _one(project_root, "postgres", DUMP + old, DUMP + new, PG)
    assert result[0] == status, result[2]
    assert status != "pass" or not result[2]


def test_default_set_by_alter(project_root):
    old = DUMP + "ALTER TABLE ONLY public.c ALTER d SET DEFAULT 5;"
    assert _one(project_root, "postgres", old, DUMP.replace("0.00", "5"), PG)[0] == "pass"
    assert _one(project_root, "postgres", old, DUMP, PG)[0] == "fail"


@pytest.mark.parametrize("more", [
    "ALTER TABLE c ALTER COLUMN id TYPE bigint;", "ALTER TABLE c ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE c ALTER manca SET DEFAULT 1;", "ALTER TABLE c ADD CONSTRAINT x EXCLUDE USING gist (d WITH =);"])
def test_alter_not_read_never_makes_a_failure(project_root, more):
    old = DUMP.replace("0.00\n", "0.00, e bigint default 1, unique (id)\n") + IDENTITY
    result = _one(project_root, "postgres", old, DUMP + more, PG)
    assert result[0] == "not_run" and _codes(result) == []
    assert {"COLUMN_MISSING", "CONSTRAINT_MISSING"} <= set(_codes(result, "warning"))
    other = _one(project_root, "postgres", old + "create table z (a bigint);", DUMP + more, PG)
    assert other[0] == "fail" and _codes(other) == ["COLUMN_MISSING"]


def test_literals_are_declared_for_one_column(project_root):
    old = "create table t (a number(5,0) default 0, b number(5,0) default 0)"
    new = "create table t (a numeric(5,0) default 1, b numeric(5,0) default 1)"
    result = _one(project_root, "oracle", old, new, NUM, 'expressions: {T.a: {"0": "1"}}\n')
    assert result[0] == "fail" and [d.where for d in result[2] if d.severity == "error"] == ["t.b"]
    result = _one(project_root, "oracle", old, new, NUM, 'expressions: {t.a: {"0": "1"}, t.b: {0: 1}, t.c: {0: 1}}\n')
    assert result[0] == "pass" and _codes(result, "warning") == ["EXPRESSION_DECLARED"] * 2 + ["EXPRESSION_UNUSED"]


def test_places_of_a_declared_pair_have_a_limit(project_root):
    old = ", ".join(f"c{i} date default sysdate" for i in range(30))
    new = ", ".join(f"c{i} timestamp(0) default localtimestamp(0)" for i in range(30))
    result = _one(project_root, "oracle", f"create table t ({old})", f"create table t ({new})", ["DATE: timestamp(0)"],
                  "expressions: {SYSDATE: localtimestamp(0)}\n")
    message = result[2][0].message
    assert result[0] == "pass" and "30 volte" in message and "t.c19" in message and "t.c20" not in message


@pytest.mark.parametrize("column, old, new, status", [
    ("decimal(12,2)", "'0.00'", "0", "pass"), ("decimal(12,2)", "'0.00'", "'0'::numeric", "pass"),
    ("decimal(12,2)", "'0.01'", "0", "fail"), ("varchar(9)", "'0.00'", "0", "not_run"), ("varchar(9)", "'0.0'", "'0'", "fail")])
def test_number_written_as_text(project_root, column, old, new, status):
    result = _one(project_root, "mysql", f"create table t (a {column} default {old})", "create table t (a "
                  f"{column} default {new})", ["DECIMAL(p,s): numeric(p,s)", "VARCHAR(n): varchar(n)"])
    assert result[0] == status, result[2]


def test_always_that_becomes_by_default_is_declared(project_root):
    old = "create table t (a number(5,0) generated always as identity)"
    new = "create table t (a numeric(5,0) generated {} as identity)"
    result = _one(project_root, "oracle", old, new.format("by default"), NUM)
    assert result[0] == "pass" and _codes(result, "warning") == ["CONSTRAINT_MISSING"]
    assert _one(project_root, "oracle", old, new.format("always"), NUM)[2] == []


@pytest.mark.parametrize("kind, status", [
    ("pg_catalog.numeric(5,0)", "pass"), ("altro.numeric(5,0)", "fail"), ("altro.int", "fail")])
def test_type_of_another_schema(project_root, kind, status):
    result = _one(project_root, "oracle", "create table t (a number(5,0))", f"create table t (a {kind})", [
        "NUMBER(p,s): ['numeric(p,s)', integer]"])
    assert result[0] == status


def test_bytes_of_db2_keep_their_length(project_root):
    result = _one(project_root, "db2", "create table t (a varchar(5) for bit data)", "create table t (a bytea)",
                  ["VARCHAR(n) FOR BIT DATA: bytea"])
    assert (result[0], result[2]) == ("pass", [])


def test_declared_type_that_is_too_small_is_a_warning(project_root):
    result = _one(project_root, "oracle", "create table t (a number(10,0))", "create table t (a integer)",
                  ["NUMBER(10,0): [integer, bigint]"])
    assert result[0] == "pass" and _codes(result, "warning") == ["TYPE_LOSSY"]


def test_pg_dump_and_ssms(project_root):
    status, _, details = _one(project_root, "oracle", "create table t (id number not null, a varchar2(5) default 'x' not null)",
                              """\\restrict AbCd
SET statement_timeout = 0;
SELECT pg_catalog.set_config('search_path', '', false);
CREATE TABLE public.t (
    id numeric NOT NULL,
    a character varying(5) DEFAULT 'x'::character varying NOT NULL
);
ALTER TABLE public.t OWNER TO marco;
ALTER TABLE ONLY public.t OWNER TO marco;
\\unrestrict AbCd
""", NUM)
    assert (status, details) == ("pass", [])
    status, _, details = _one(project_root, "mssql", """CREATE TABLE [dbo].[t]([id] [int] NOT NULL PRIMARY KEY)
GO
ALTER TABLE [dbo].[t]  WITH CHECK ADD  CONSTRAINT [FK] FOREIGN KEY([id]) REFERENCES [dbo].[t] ([id])
GO
ALTER TABLE [dbo].[t] CHECK CONSTRAINT [FK]
GO
""", "create table t (id integer primary key references t (id))", ["INT: integer"])
    assert (status, details) == ("pass", [])


def test_foreign_key_to_a_composite_primary_key(project_root):
    tables = "create table p (a number, b number, primary key (a, b)); create table f (x number, y number, foreign key (x, y) "
    tail = "references p{})"
    old, new = tables + tail.format(""), (tables + tail.format("(a, b)")).replace("number", "numeric")
    assert _one(project_root, "oracle", old, new, NUM)[0] == "pass"
    assert _one(project_root, "oracle", old, new.replace("p(a, b)", "p(b, a)"), NUM)[0] == "fail"


@pytest.mark.parametrize("extra", [
    "ALTER TABLE ordini DROP COLUMN cliente;", "CREATE UNIQUE INDEX i ON ordini (cliente);", "DROP TABLE ordini;",
    "CREATE TABLE z AS SELECT 1 a;", "CREATE VIEW v AS SELECT 1;", "ALTER TABLE ordini RENAME TO o;",
    "DO $$ BEGIN END $$;", "CREATE TABLE z (LIKE ordini);", "ALTER TABLE manca ADD a text;",
    "CREATE TABLE z (a text boh);", "ALTER TABLE ordini ADD COLUMN a text, DROP COLUMN id;",
    "CREATE TABLE z (a int) INHERITS (ordini);", "CREATE TABLE ordini (a int);", 'CREATE TABLE z ("A" int, a int);'])
def test_statement_not_read_is_not_a_pass(project_root, extra):
    status, _, details = _diff(project_root, target=DST + extra)
    assert status == "not_run" and "SQL_UNCHECKED" in _codes((0, 0, details), "warning")


def test_sql_server_script(project_root):
    status, _, details = _diff(project_root, """SET ANSI_NULLS ON
GO
CREATE TABLE [dbo].[Righe](
\t[Id] [int] IDENTITY(1,1) NOT NULL,
\t[Nome] [nvarchar](max) COLLATE Latin1_General_CI_AS NULL,
\t[Data] [datetime] NOT NULL CONSTRAINT [df] DEFAULT (getdate()),
 CONSTRAINT [PK] PRIMARY KEY CLUSTERED ([Id] ASC) WITH (PAD_INDEX = OFF) ON [PRIMARY]
) ON [PRIMARY]
GO
ALTER TABLE [dbo].[Righe] WITH CHECK ADD CONSTRAINT [u] UNIQUE ([Data])
GO
""", "create table righe (id integer generated by default as identity primary key, nome text, "
     "data timestamp(3) not null unique default localtimestamp(3));",
     "source: mssql\ntarget: postgres\ntypes: {int: integer, NVARCHAR(MAX): text, datetime: timestamp(3)}\n"
     "expressions: {getdate(): localtimestamp(3), COLLATE Latin1_General_CI_AS: COLLATE DEFAULT}\n")
    assert status == "pass" and [d.code for d in details] == ["EXPRESSION_DECLARED"] * 2


def test_oracle_metadata_export(project_root):
    source = """CREATE TABLE "V"."C" ("ID" NUMBER(10,0) NOT NULL ENABLE, "D" DATE, CONSTRAINT "PK" PRIMARY KEY ("ID")
      USING INDEX PCTFREE 10 INITRANS 2 MAXTRANS 255 COMPUTE STATISTICS
      STORAGE(INITIAL 65536 NEXT 1048576) TABLESPACE "USERS"  ENABLE, UNIQUE ("D") USING INDEX "I" ENABLE
      ) SEGMENT CREATION IMMEDIATE PCTFREE 10 PCTUSED 40 NOCOMPRESS LOGGING TABLESPACE "USERS";"""
    target = "create table c (id bigint primary key, d timestamp(0) unique);"
    status, _, details = _diff(project_root, source, target)
    assert (status, details) == ("pass", [])
    # un vincolo disattivato non garantisce nulla
    assert _diff(project_root, source.replace('"I" ENABLE', '"I" DISABLE'), target)[0] == "not_run"


def test_mysql_dump(project_root):
    source = """CREATE TABLE `r` (`id` int(11) unsigned NOT NULL AUTO_INCREMENT, `s` enum('a','b') DEFAULT NULL,
      `k` tinyint(1) NOT NULL COMMENT 'x', PRIMARY KEY (`id`), UNIQUE KEY `u` (`s`,`k`), KEY `i` (`k`)
    ) ENGINE=InnoDB AUTO_INCREMENT=5 DEFAULT CHARSET=utf8mb4;"""
    target = "create table r (id bigint generated always as identity primary key, s stato, k boolean not null, unique (k, s));"
    types = "source: mysql\ntarget: postgres\ntypes: {INT(n) UNSIGNED: bigint, \"ENUM('a','b')\": stato, TINYINT(1): boolean}\n"
    status, _, details = _diff(project_root, source, target, types)
    assert status == "pass" and "indici" in details[0].message and len(details) == 1
    result = _diff(project_root, source, target.replace(" generated always as identity", ""), types)
    assert _codes(result) == ["CONSTRAINT_MISSING"]


@pytest.mark.parametrize("types", [
    "", "types: {A: b}\n", "source: oracle\ntarget: postgres\n", "source: boh\ntarget: postgres\ntypes: {A: b}\n",
    "source: oracle\ntarget: postgres\ntypes: {A(n): b(m)}\n", "source: oracle\ntarget: postgres\ntypes: {A: 3}\n",
    "source: oracle\ntarget: postgres\ntypes: {'A;B': c}\n", "source: oracle\ntarget: postgres\ntypes: {A(n): b, A(m): c}\n",
    "source: oracle\ntarget: postgres\ntypes: []\n", MAP + "espressioni: {}\n", MAP + "expressions: []\n",
    MAP + "expressions: {A: ''}\n", MAP + "expressions: {A: [b]}\n", MAP + "expressions: {a: b, A: c}\n",
    MAP + "expressions: {0: 1}\n", MAP + "expressions: {\"'S'\": 'true'}\n", MAP + "expressions: {0: f(1)}\n",
    MAP + "expressions: {f(1): \"'x'::text\"}\n", MAP + "expressions: {t: {0: 1}}\n", MAP + "expressions: {t.a: {}}\n",
    MAP + "expressions: {t.a: {0: 1}, T.A: {2: 3}}\n", MAP + "expressions: {t.a: {0: {1: 2}}}\n"])
def test_bad_type_map(project_root, types):
    with pytest.raises(AvtError) as err:
        _diff(project_root, types=types)
    assert err.value.code == "INPUT_INVALID"


def test_empty_and_unclosed(project_root):
    status, _, details = _diff(project_root, source="-- vuoto\n")
    assert status == "not_run" and "NO_SQL_STATEMENTS" in _codes((0, 0, details), "warning")
    assert _codes(_diff(project_root, target="create table a (b text default 'x")) == ["SQL_UNREADABLE"]


def test_linear(project_root):
    begin = time.perf_counter()
    big = ", ".join(f"c{i} NUMBER(10,0)" for i in range(20_000))
    status, extra, _ = _diff(project_root, f"CREATE TABLE t ({big});", f"CREATE TABLE t ({big.replace('NUMBER(10,0)', 'bigint')});")
    assert status == "pass" and extra["columns"] == 20_000
    _diff(project_root, target="create table t (a int check (" + "(" * 100_000 + ")" * 100_000 + "));")
    assert time.perf_counter() - begin < 15


def test_many_foreign_keys_are_linear(project_root):
    keys = [", add ".join(f"foreign key (a) references p{c}" for c in cols) for cols in (
        [""] * 8000, [f"(x{i})" for i in range(8000)])]
    old, new = (f"create table t (a int); alter table t add {k};" for k in keys)
    begin = time.perf_counter()
    result = _diff(project_root, old, new, "source: postgres\ntarget: postgres\ntypes: {int: int}\n")
    assert result[0] == "not_run" and time.perf_counter() - begin < 4


def test_script(project_root, run_script):
    _diff(project_root)
    args = ["--root", str(project_root), "--source", "s.sql", "--target", "t.sql"]
    assert run_script(SCRIPT, *args, "--type-map", "m.yaml")[0] == 0
    code, out = run_script(SCRIPT, *args)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert run_script(SCRIPT, *args, "--type-map", "no.yaml")[1]["details"][0]["code"] == "INPUT_NOT_FOUND"
