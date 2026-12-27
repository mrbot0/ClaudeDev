"""`ddl-compile.py`: SQLite in memoria senza accesso ai file; PostgreSQL solo con un'immagine locale."""
import sqlite3
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from avt import ddl, ddlworker, tools
from conftest import PLUGIN_ROOT
from fakes import FakeRunner

SCRIPT = "skills/domain-modeling/scripts/ddl-compile.py"
EXAMPLE = PLUGIN_ROOT / "skills/domain-modeling/references/esempio-schema.sql"
OK = "CREATE TABLE a (id int PRIMARY KEY);\n"


def _run(root, sql, engine="sqlite"):
    (root / "s.sql").write_text(sql, encoding="utf-8", newline="")
    return ddl.check(root, "s.sql", engine)


def _errors(result):
    return [(d.code, int(d.where.rsplit(":", 1)[1])) for d in result[2] if d.severity == "error"]


def test_the_example_of_the_skill_compiles(project_root):
    status, extra, details = _run(project_root, EXAMPLE.read_text(encoding="utf-8"))
    assert status == "pass" and extra["objects"] == 4 and extra["engine"] == "sqlite"
    assert [(d.code, d.severity) for d in details] == [("TYPES_NOT_VERIFIED", "info")]


@pytest.mark.parametrize("sql,line", [
    (OK + "CREATE TABEL b (id int);", 2),
    (OK + "-- ; '\n/* ;\n */ CREATE TABLE a (id int);", 4),
    (OK + "CREATE TABLE b (x int DEFAULT 'a;\nb');\nCREATE TABLE b (y int);", 4),
    (OK + "CREATE TABLE b (a_id int REFERENCES c (id));", 2),
    (OK + "CREATE TABLE b (a_id int REFERENCES a (codice));", 2),
    (OK + "CREATE TABLE p (x int);\nCREATE TABLE b (x int REFERENCES p (x));", 3),
    (OK + "CREATE VIEW v AS SELECT nome FROM a;", 2),
    (OK + "CREATE INDEX i ON a (nome);", 2),
    (OK + "CREATE TABLE b (x text DEFAULT 'aperta);", 2),
    (OK + "\\i altro.sql\n", 2),
    (OK + "CREATE TRIGGER t AFTER INSERT ON a BEGIN SELECT 1;", 2),
])
def test_errors_have_the_line(project_root, sql, line):
    result = _run(project_root, sql)
    assert result[0] == "fail" and ("DDL_ERROR", line) in _errors(result)


def test_forward_reference_trigger_and_quoted_names(project_root):
    sql = ('BEGIN;\nCREATE TABLE b (a_id int REFERENCES "A;1");\n'
           'CREATE TABLE "A;1" (id int PRIMARY KEY, [x;y] int);\n'
           "CREATE TRIGGER t AFTER INSERT ON b BEGIN\n  UPDATE b SET a_id = CASE WHEN 1 THEN 2 END;\n"
           "  SELECT 1;\nEND;\nCREATE VIEW v AS SELECT a_id FROM b;\nCOMMIT")
    status, extra, _ = _run(project_root, sql)
    assert (status, extra["objects"]) == ("pass", 4)


@pytest.mark.parametrize("engine", ddl.ENGINES)
@pytest.mark.parametrize("sql", [
    "ATTACH DATABASE '{f}' AS x;", "VACUUM INTO '{f}';", "PRAGMA journal_mode = WAL;",
    "PRAGMA foreign_keys = ON;", "SELECT load_extension('{f}');", "SELECT 1;", "INSERT INTO a VALUES (1);",
    "WITH r AS (SELECT 1) SELECT * FROM r;", "CREATE TABLE b AS SELECT * FROM a;",
    "CREATE TABLE IF NOT EXISTS main.b AS SELECT 1;", "CREATE TEMP TABLE b (id int);",
    "CREATE TEMPORARY VIEW b AS SELECT 1;", "CREATE VIRTUAL TABLE v USING csv(filename='{f}');",
    "EXPLAIN ATTACH '{f}' AS x;", "ROLLBACK;", "DO $$ BEGIN END $$;", "COPY a FROM PROGRAM 'id';", "SET x = 1;", "ALTER TYPE s OWNER TO x;", "ALTER SEQUENCE s RESTART;",
    "/* CREATE TABLE */ DELETE FROM a;",
])
def test_only_definitions_are_accepted(project_root, monkeypatch, sql, engine):
    seen = _docker(monkeypatch, compile_=_finished) if engine == "postgres" else []
    before = sorted(p.name for p in project_root.iterdir())
    result = _run(project_root, OK + sql.format(f=(project_root / "scritto.db").as_posix()), engine)
    assert result[0] == "fail" and _errors(result) == [("DDL_ERROR", 2)]
    assert "non è una definizione di schema" in result[2][0].message
    assert sorted(p.name for p in project_root.iterdir()) == before + ["s.sql"] and not seen


def test_the_worker_denies_files_even_without_the_statement_list(tmp_path):
    """Seconda barriera: l'authorizer del processo figlio."""
    target = tmp_path / "scritto.db"
    for sql in (f"ATTACH '{target.as_posix()}' AS x", f"VACUUM INTO '{target.as_posix()}'",
                "PRAGMA journal_mode = WAL", "PRAGMA integrity_check", "SELECT load_extension('x')"):
        out = ddlworker.compile_schema([(1, "CREATE TABLE a (id int)"), (2, sql)])
        assert [line for line, _ in out["errors"]] == [2]
    assert not target.exists()


@pytest.mark.parametrize("engine", ddl.ENGINES)
@pytest.mark.parametrize("sql,line", [
    (OK + "BEGIN;\nCREATE TABLE b (id int);", 2), (OK + "COMMIT;", 2), ("BEGIN;\nBEGIN;\n" + OK + "COMMIT;", 2)])
def test_transactions_are_balanced(project_root, monkeypatch, sql, line, engine):
    if engine == "postgres":
        _docker(monkeypatch, compile_=_finished)
    assert _errors(_run(project_root, sql, engine)) == [("DDL_ERROR", line)]


@pytest.mark.parametrize("sql", ['CREATE INDEX i ON a ("inesistente");',
                                 'CREATE TABLE b (q int CHECK ("quantta" > 0));',
                                 'CREATE VIEW v AS SELECT "nmoe" FROM a;'])
def test_misspelt_quoted_name_is_not_a_string(project_root, sql):
    if not hasattr(sqlite3, "SQLITE_DBCONFIG_DQS_DDL"):
        pytest.skip("serve Python 3.12")
    assert ("DDL_ERROR", 2) in _errors(_run(project_root, OK + sql))


def test_old_python_declares_the_quotes(project_root, monkeypatch):
    real = tools.run

    def run(*args, **kw):
        out = real(*args, **kw)
        out.stdout = out.stdout.replace('"quotes": true', '"quotes": false')
        return out

    monkeypatch.setattr(tools, "run", run)
    status, _, details = _run(project_root, OK)
    assert status == "pass" and ("SQL_UNCHECKED", "warning") in [(d.code, d.severity) for d in details]


def test_table_named_like_a_pragma_and_non_ascii_names(project_root):
    assert _run(project_root, "CREATE TABLE pragma_foreign_key_list (id int primary key);"
                "CREATE TABLE pragma_table_info (x int REFERENCES pragma_foreign_key_list (id));")[0] == "pass"
    good = 'CREATE TABLE "CITTÀ" (id int primary key);\nCREATE TABLE b (c int REFERENCES "CITTÀ" (id));'
    assert _run(project_root, good)[0] == "pass"
    assert _errors(_run(project_root, good.replace('ES "CITTÀ"', 'ES "città"'))) == [("DDL_ERROR", 2)]


def test_error_after_a_rename_points_to_the_rename(project_root):
    sql = OK + "CREATE TABLE q (c int REFERENCES zz (id));\nALTER TABLE q RENAME TO z;"
    assert _errors(_run(project_root, sql)) == [("DDL_ERROR", 3)]


@pytest.mark.parametrize("sql", [
    OK + "ALTER TABLE a ADD COLUMN n INTEGER NOT NULL DEFAULT 0 CHECK (n >= 0);",
    "CREATE TABLE a (id INTEGER PRIMARY KEY) STRICT;\nALTER TABLE a ADD COLUMN n INTEGER CHECK (n > 0);",
    "CREATE TABLE b (n, tot GENERATED ALWAYS AS (n));"])
def test_valid_sqlite_definitions(project_root, sql):
    assert _run(project_root, sql)[0] == "pass"


@pytest.mark.parametrize("sql", ["", "  \n", "-- solo un commento", ";;;", "BEGIN; COMMIT;", "\ufeff",
                                 OK + "DROP TABLE a;"])
def test_a_schema_without_objects_is_not_run(project_root, sql):
    status, _, details = _run(project_root, sql)
    assert (status, details[0].code) == ("not_run", "NO_SQL_STATEMENTS")


def test_the_worker_is_killed_after_the_timeout(project_root, monkeypatch):
    monkeypatch.setattr(ddl, "TIMEOUT_S", 0.0)
    status, _, details = _run(project_root, OK)
    assert (status, details[0].code) == ("error", "TOOL_TIMEOUT")


def test_worker_that_breaks_is_an_error(project_root, monkeypatch):
    monkeypatch.setattr(tools, "run", lambda argv, cwd, timeout_s, env=None: tools.ToolRun(
        "python", argv, 1, "", "MemoryError", False, False, False, 0))
    status, _, details = _run(project_root, OK)
    assert (status, details[0].code) == ("error", "TOOL_ERROR")


def test_nul_character_is_an_error(project_root):
    assert _run(project_root, OK + "CREATE TABLE b (id int\x00);")[0] == "fail"


def test_huge_schema_is_linear(project_root):
    sql = "".join(f"CREATE TABLE t{i} (id int PRIMARY KEY, n text DEFAULT ';');\n" for i in range(5000))
    start = time.perf_counter()
    assert _run(project_root, sql)[0] == "pass"
    assert _run(project_root, OK + "/* ; */ ;" * 100_000)[0] == "pass"
    assert _run(project_root, OK + "/*" * 500_000, "postgres")[0] == "fail"
    assert _run(project_root, OK + "'" * 1_000_001)[0] == "fail"
    assert _run(project_root, "".join(f"$a{i}$ " for i in range(300_000)))[0] == "fail"
    assert time.perf_counter() - start < 20


# ---------------------------------------------------------------- PostgreSQL

class _Seen(list):
    sent = ()


def _docker(monkeypatch, images="postgres:16\n", info=None, compile_=None, cleanup=None):
    seen = _Seen()

    def run(argv, cwd, timeout_s, env=None):
        seen.append([str(a) for a in argv])
        spec = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False, "truncated": False,
                "missing": False}
        if argv[1] == "info":
            spec.update(info or {"stdout": "27.0"})
        elif argv[1] == "image":
            spec["stdout"] = images
        elif argv[1] == "run":
            folder = Path(next(a for a in seen[-1] if a.endswith(":/ddl:ro"))[:-len(":/ddl:ro")])
            seen.sent = [f.read_text(encoding="utf-8") for f in sorted(folder.iterdir())]
            assert not any(seen[-1][-2] in text for text in seen.sent)
            seen[-1].append(str(len(seen.sent)))  # solo per i sostituti: quante istruzioni
            spec.update(compile_(seen[-1]))
        elif argv[1] in ("rm", "ps"):
            spec.update((cleanup or {}).get(argv[1], {}))
        return tools.ToolRun("docker", seen[-1], duration_ms=0, **spec)

    monkeypatch.setattr(tools, "run", run)
    return seen


def _finished(argv, count=None):
    """psql stampa il segno dopo ogni istruzione riuscita."""
    return {"stdout": (argv[-3] + "\n") * (int(argv[-1]) if count is None else count)}


def test_postgres_without_docker(project_root, monkeypatch):
    FakeRunner(monkeypatch)
    status, _, details = _run(project_root, OK, "postgres")
    assert (status, [d.code for d in details]) == ("not_run", ["ENGINE_NOT_AVAILABLE"])


@pytest.mark.parametrize("change", [{"info": {"returncode": 1, "stderr": "failed to connect"}},
                                    {"images": ""}, {"images": "altro/postgres:1\n"}])
def test_postgres_engine_off_or_image_absent(project_root, monkeypatch, change):
    seen = _docker(monkeypatch, **change)
    status, _, details = _run(project_root, OK, "postgres")
    assert (status, details[0].code) == ("not_run", "ENGINE_NOT_AVAILABLE")
    assert not [a for a in seen if a[1] in ("run", "pull")]


def test_postgres_pass_needs_the_end_mark(project_root, monkeypatch):
    seen = _docker(monkeypatch, compile_=_finished)
    status, extra, details = _run(project_root, OK, "postgres")
    assert (status, details, extra["engine"]) == ("pass", [], "postgres:16")
    run = next(a for a in seen if a[1] == "run")
    assert run[run.index("--network") + 1] == "none" and run[run.index("--pull") + 1] == "never"
    assert "--rm" in run and seen[-1][1:4] == ["rm", "--force", "--volumes"]
    assert all(x in run for x in ("--memory", "--memory-swap", "--cpus", "--pids-limit"))
    mounts = [value for flag, value in zip(run, run[1:]) if flag == "--tmpfs"]
    assert {m.split(":")[0] for m in mounts} == {"/tmp", "/var/lib/postgresql", "/var/lib/postgresql/data"}
    assert all("size=" in m for m in mounts)
    assert "--read-only" in run and run[run.index("--tmpfs") + 1].startswith("/tmp:") and "size=" in run[run.index("--tmpfs") + 1]
    for compile_ in (lambda argv: {"stdout": "altro"}, lambda argv: _finished(argv, 1)):
        _docker(monkeypatch, compile_=compile_)
        assert _run(project_root, OK + "CREATE TABLE b (id int);", "postgres")[0] == "error"


def test_postgres_error_with_line(project_root, monkeypatch):
    _docker(monkeypatch, compile_=lambda argv: _finished(argv, 1) | {
        "returncode": 1, "stderr": 'NOTICE:  x\nERROR:  type "foo" does not exist\nLINE 2: x'})
    result = _run(project_root, OK + "CREATE TABLE b (\n x foo);\nCREATE TABLE c (id int);", "postgres")
    assert result[0] == "fail" and _errors(result) == [("DDL_ERROR", 3)]
    assert 'type "foo" does not exist' in result[2][0].message


@pytest.mark.parametrize("compile_,code", [
    ({"returncode": None, "timed_out": True}, "TOOL_TIMEOUT"),
    ({"returncode": 1, "stderr": "initdb: error"}, "TOOL_ERROR")])
def test_postgres_engine_failure_is_an_error(project_root, monkeypatch, compile_, code):
    _docker(monkeypatch, compile_=lambda argv: compile_)
    status, _, details = _run(project_root, OK, "postgres")
    assert (status, details[0].code) == ("error", code)


@pytest.mark.parametrize("cleanup,left", [
    ({"rm": {"returncode": 1, "stderr": "No such container"}}, False),  # `--rm` è arrivato prima
    ({"rm": {"returncode": 1}, "ps": {"stdout": "abc123\n"}}, True),
    ({"rm": {"returncode": 1}, "ps": {"returncode": 1}}, True)])
def test_postgres_cleanup(project_root, monkeypatch, cleanup, left):
    _docker(monkeypatch, compile_=_finished, cleanup=cleanup)
    status, _, details = _run(project_root, OK, "postgres")
    assert status == "pass"
    assert [(d.code, d.severity) for d in details] == [("CLEANUP_INCOMPLETE", "warning")] * left


@pytest.mark.parametrize("sql,line", [
    ("  \\q\n", 2), ("CREATE TABLE b(x text DEFAULT E'\\'');\n\\! id\n--'\n", 3),
    ("CREATE TABLE b(x int[\n\\! id\n]);", 3), ("CREATE VIEW v AS SELECT 1 `\n\\! id\n`;", 3),
    ("/* /* */ ' */\n\\! id\n--'\n", 3), ("CREATE TABLE b (x text DEFAULT 'aperta);", 2),
    ("/* /* */ aperto", 2), ("CREATE FUNCTION f() RETURNS int AS $a$ SELECT 1 $b$ LANGUAGE sql;", 2)])
def test_postgres_text_the_client_would_read_differently(project_root, monkeypatch, sql, line):
    seen = _docker(monkeypatch, compile_=_finished)
    result = _run(project_root, OK + sql, "postgres")
    assert result[0] == "fail" and ("DDL_ERROR", line) in _errors(result)
    assert not seen


def test_postgres_receives_one_statement_at_a_time(project_root, monkeypatch):
    seen = _docker(monkeypatch, compile_=_finished)
    body = "CREATE FUNCTION f() RETURNS int AS $$ SELECT 1;\n\nSELECT 2; $$ LANGUAGE sql;"
    assert _run(project_root, "BEGIN;" + OK + body + "COMMIT", "postgres")[0] == "pass"
    assert seen.sent == ["BEGIN;", OK.strip(), body, "COMMIT"]


@pytest.mark.parametrize("sql", ["COMMENT ON TABLE a IS '" + "x" * 200_000 + "';", OK.replace("a", "b") * 3000], ids=["lunga", "molte"])
def test_postgres_schema_too_large_is_not_run(project_root, monkeypatch, sql):
    seen = _docker(monkeypatch, compile_=_finished)
    status, _, details = _run(project_root, OK + sql, "postgres")
    assert (status, details[0].code) == ("not_run", "INPUT_TOO_LARGE") and not seen


@pytest.mark.skipif(not shutil.which("sh"), reason="serve sh")
def test_postgres_server_script_passes_each_statement_as_an_argument(tmp_path):
    """Lo script del contenitore con programmi finti: gli argomenti arrivano interi, nell'ordine."""
    tools_, ddl_ = tmp_path / "bin", tmp_path / "ddl"
    for folder in (tools_, ddl_):
        folder.mkdir()
    for name, text in {"initdb": "", "pg_ctl": "", "psql": 'for a in "$@"; do printf "<%s>\\n" "$a"; done'}.items():
        (tools_ / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8", newline="\n")
        (tools_ / name).chmod(0o755)
    odd = ["CREATE TABLE a (x text DEFAULT '$HOME `id` \\! id');", 'COMMENT ON TABLE a IS \'"*" $(id)\n;\';']
    for i, text in enumerate(odd):
        (ddl_ / f"{i:05d}.sql").write_text(text, encoding="utf-8", newline="\n")
    out = subprocess.run([shutil.which("sh"), "-c", ddl._SERVER, "sh", "segno", ddl_.as_posix()], capture_output=True,
                         env=os.environ | {"PATH": f"{tools_}{os.pathsep}{os.environ['PATH']}"}, timeout=30)
    assert out.returncode == 0, out.stderr
    text = out.stdout.decode().replace("\r", "")
    assert text.endswith("".join(f"<-c>\n<{sql}>\n<-c>\n<SELECT 'segno'>\n" for sql in odd))


@pytest.mark.parametrize("sql", ["CREATE TABLE b (x text DEFAULT 1E'\\'');\n\\! id\n--'\n",
                                 "CREATE TABLE b (x text DEFAULT 1.E'\\'');\n\\! id\n--'\n",
                                 "CREATE TABLE b (x text DEFAULT 1$a$ ' $a$);", "CREATE TABLE b (x text DEFAULT 1'a');",
                                 "CREATE TABLE b (x text DEFAULT x1E'a');", "CREATE TABLE b (x text DEFAULT date'2026-01-01');",
                                 "CREATE TABLE b (x text DEFAULT 1x'a');", "CREATE TABLE b (x int\x00);"], ids=range(8))
def test_postgres_string_attached_to_something_else(project_root, monkeypatch, sql):
    seen = _docker(monkeypatch, compile_=_finished)
    result = _run(project_root, OK + sql, "postgres")
    assert result[0] == "fail" and _errors(result) == [("DDL_ERROR", 2)] and not seen


@pytest.mark.parametrize("sql", [
    "CREATE TABLE b (x bit(4) DEFAULT B'0101', y numeric DEFAULT 1e10, z date DEFAULT date '2026-01-01');",
    "CREATE TABLE b (x text CHECK (x ~ E'l\\'ora \\\\d'));", "CREATE TABLE b (x text CHECK (x ~ '^\\d+$'));",
    "CREATE TABLE b (x text[] DEFAULT ARRAY['a']);", "COMMENT ON TABLE a IS 'x; y';",
    "CREATE TYPE s AS ENUM ('a');", "CREATE MATERIALIZED VIEW m AS SELECT 1;",
    "CREATE POLICY p ON a USING (true);", "ALTER TYPE v.s ADD VALUE 'b';", 'ALTER SEQUENCE "S" OWNED BY a.x;',
    "CREATE TABLE b (n int, tot int GENERATED ALWAYS AS (n) STORED);", "CREATE UNIQUE INDEX i ON a (id);", "/* /* ; */ */ DROP VIEW IF EXISTS v;",
    "CREATE OR REPLACE FUNCTION f() RETURNS int AS $x$ SELECT '\\'; $x$ LANGUAGE sql;"])
def test_postgres_valid_definitions_reach_the_engine(project_root, monkeypatch, sql):
    _docker(monkeypatch, compile_=_finished)
    assert _run(project_root, OK + sql, "postgres")[0] == "pass"


def test_cli(project_root, run_script):
    _run(project_root, OK)
    code, data = run_script(SCRIPT, "--root", str(project_root), "s.sql")
    assert (code, data["status"]) == (0, "pass") and "PostgreSQL" in data["summary"]
    code, data = run_script(SCRIPT, "--root", str(project_root), "no.sql", "--engine", "sqlite")
    assert (code, data["details"][0]["code"]) == (1, "INPUT_NOT_FOUND")
    code, data = run_script(SCRIPT, "--root", str(project_root), "s.sql", "--engine", "oracle")
    assert (code, data["details"][0]["code"]) == (2, "ARGS_INVALID")
