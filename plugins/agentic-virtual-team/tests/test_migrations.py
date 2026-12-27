"""Migrazioni (M7): prova su un ambiente non di produzione e analisi del rischio dell'SQL."""
import json
import os
import subprocess
import sys
import time

import pytest
import yaml

from avt import checks_target, migrations
from avt.errors import AvtError

DRYRUN = "skills/data-engineering/scripts/migration-dryrun.py"
SAFETY = "skills/data-engineering/scripts/migration-safety.py"
ENVS = {"staging": "http://localhost:8000", "production": "https://app.example.com"}

# Un finto strumento di migrazione: annota passo, ambiente e argomenti; il resto lo dice `modo`.
TOOL = """
import json, os, subprocess, sys, time
passo, modo = sys.argv[1], sys.argv[2]
with open("registro.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps([passo, os.environ.get("AVT_TARGET"), sys.argv[3:]]) + "\\n")
if modo == "lento":
    # un figlio vivo deve essere fermato insieme al comando
    figlio = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    with open("processi.txt", "w") as f:
        f.write(f"{os.getpid()} {figlio.pid}")
    time.sleep(60)
if modo == "credenziali":
    print("connessione a postgres://avt:s3gr3t0/x@db.local/app")
    print("password=pippo-pluto altro")
    print("variabile " + os.environ.get("APP_DB_PASSWORD", ""))
if modo == "enorme":
    print("riga di registro\\n" * 200000)
    print("ERRORE FINALE")
print("fine", passo)
sys.exit(3 if modo in ("rotto", "credenziali") else 0)
"""


@pytest.fixture
def migration_project(project_root):
    """Progetto con `checks.migrations` che lancia il finto strumento."""

    def _make(apply="ok", rollback="ok", envs=ENVS, migrations_cfg=None, extra=()):
        (project_root / "strumento.py").write_text(TOOL, encoding="utf-8")
        if migrations_cfg is None:
            migrations_cfg = {step: [sys.executable, "strumento.py", step, mode, *extra]
                              for step, mode in (("apply", apply), ("rollback", rollback))}
        config = project_root / ".team-memory" / "config"
        config.mkdir(parents=True, exist_ok=True)
        (config / "project.yaml").write_text(yaml.safe_dump(
            {"schema_version": 1, "environments": envs, "checks": {"migrations": migrations_cfg}}),
            encoding="utf-8")
        return project_root

    return _make


def _log(root):
    path = root / "registro.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _codes(out):
    return [d["code"] for d in out["details"]]


# ---------------------------------------------------------------- migration-dryrun.py

def test_dryrun_applies_then_rolls_back(migration_project, run_script):
    root = migration_project(extra=["a b", "$(whoami)", ";"])
    code, out = run_script(DRYRUN, "--target", "staging")
    assert code == 0 and out["status"] == "pass" and out["details"] == []
    # argomenti intatti: nessuna shell li ha interpretati
    assert _log(root) == [["apply", "staging", ["a b", "$(whoami)", ";"]],
                          ["rollback", "staging", ["a b", "$(whoami)", ";"]]]
    assert [(s["step"], s["status"]) for s in out["steps"]] == [("apply", "pass"),
                                                                ("rollback", "pass")]
    assert out["target"] == "staging"


def test_dryrun_apply_failure_stops_before_rollback(migration_project, run_script):
    root = migration_project(apply="rotto")
    code, out = run_script(DRYRUN, "--target", "staging")
    assert code == 1 and _codes(out) == ["MIGRATION_FAILED"]
    assert [line[0] for line in _log(root)] == ["apply"]
    assert "fine apply" in out["steps"][0]["output"]


def test_dryrun_rollback_failure(migration_project, run_script):
    root = migration_project(rollback="rotto")
    code, out = run_script(DRYRUN, "--target", "staging")
    assert code == 1 and _codes(out) == ["ROLLBACK_FAILED"]
    assert [line[0] for line in _log(root)] == ["apply", "rollback"]


def test_dryrun_not_configured_is_not_run(migration_project, run_script):
    migration_project(migrations_cfg={})
    code, out = run_script(DRYRUN, "--target", "staging")
    assert code == 3 and out["status"] == "not_run" and _codes(out) == ["NO_CHECKS_CONFIGURED"]


def test_dryrun_shell_string_is_invalid(migration_project, run_script):
    migration_project(migrations_cfg={"apply": "alembic upgrade head", "rollback": ["x"]})
    code, out = run_script(DRYRUN, "--target", "staging")
    assert code == 2 and _codes(out) == ["CONFIG_INVALID"]


@pytest.mark.parametrize("envs, target, expected", [
    (ENVS, "production", "PRODUCTION_TARGET"),
    ({**ENVS, " Production": "http://localhost:1"}, " Production", "PRODUCTION_TARGET"),
    ({**ENVS, "prod-eu": "http://localhost:1"}, "prod-eu", "PRODUCTION_TARGET"),
    ({**ENVS, "alias": "http://APP.example.com.:80/x"}, "alias", "PRODUCTION_TARGET"),
    # la produzione ha un altro nome: conta lo stesso
    ({"staging": "https://a.example.com", "prod": "https://a.example.com",
      "production": "https://b.example.com"}, "staging", "PRODUCTION_TARGET"),
    # nel dubbio si rifiuta
    ({"staging": "http://localhost:1", "production": None}, "staging", "TARGET_NOT_ALLOWED"),
    ({**ENVS, "test-db": "postgres://u:segretissima@db/x"}, "test-db", "TARGET_NOT_ALLOWED"),
    ({"staging": "https://staging.example.test"}, "staging", "TARGET_NOT_ALLOWED"),
])
def test_dryrun_refuses_target(migration_project, run_script, envs, target, expected):
    root = migration_project(envs=envs)
    code, out = run_script(DRYRUN, "--target", target)
    assert code == 1 and out["status"] == "fail" and _codes(out) == [expected]
    assert _log(root) == [] and "segretissima" not in json.dumps(out)


@pytest.mark.parametrize("envs, target", [
    ({"dev": "http://127.0.0.1:8000"}, "dev"),  # nessuna produzione dichiarata: solo locale
    ({"dev": "http://[::1]:8000"}, "dev"),
    ({**ENVS, "pre-prod": "https://pre.example.com"}, "pre-prod"),
    ({**ENVS, "preprod": "https://pre.example.com"}, "preprod"),
])
def test_dryrun_allows_target(migration_project, envs, target):
    migration_project(envs=envs)
    project = yaml.safe_load(yaml.safe_dump({"environments": envs}))
    migrations.check_target(project, target)


def test_dryrun_refuses_a_name_that_does_not_say_test():
    envs = {**ENVS, "clienti": "https://clienti.example.com", "www": None}
    with pytest.raises(AvtError) as exc:
        migrations.check_target({"environments": envs}, "clienti")
    assert exc.value.code == "PRODUCTION_TARGET" and "release.non_production" in exc.value.message
    migrations.check_target({"environments": envs, "release": {"non_production": ["clienti"]}}, "clienti")
    migrations.check_target({"environments": envs}, "staging")  # `www` non ha ancora un indirizzo


@pytest.mark.parametrize("name, production", [
    ("proddb", True), ("prodeu", True), ("prod-non-prod-x", True), ("pre-live-prod", True),
    ("PRD", True), ("live-eu", True), ("eu_prod", True), ("preview-prod", True),
    ("pre-prod", False), ("PreProd2", False), ("non_prod", False), ("nonprod", False),
    ("staging", False), ("delivery", False), ("olive", False),
])
def test_production_names(name, production):
    assert checks_target.looks_like_production(name) is production


@pytest.mark.parametrize("args", [["--target", "ignoto"], ["--target", ""], []])
def test_dryrun_bad_arguments(migration_project, run_script, args):
    root = migration_project()
    code, out = run_script(DRYRUN, *args)
    assert code == 2 and _codes(out) == ["ARGS_INVALID"] and _log(root) == []


@pytest.mark.parametrize("missing", ["apply", "rollback"])
def test_dryrun_missing_tool_starts_nothing(migration_project, run_script, missing):
    """Senza il comando di ritorno l'ambiente resterebbe migrato: non si applica niente."""
    cfg = {step: [sys.executable, "strumento.py", step, "ok"] for step in ("apply", "rollback")}
    cfg[missing] = ["strumento-che-non-esiste-avt"]
    root = migration_project(migrations_cfg=cfg)
    code, out = run_script(DRYRUN, "--target", "staging")
    assert code == 3 and _codes(out) == ["TOOL_NOT_INSTALLED"] and _log(root) == []


def _alive(pid):
    if os.name == "nt":
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                                text=True, errors="replace").stdout
        return str(pid) in listed.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_dryrun_timeout(migration_project, run_script):
    root = migration_project(apply="lento")
    start = time.monotonic()
    code, out = run_script(DRYRUN, "--target", "staging", env={"AVT_CHECK_TIMEOUT_S": "8"})
    assert code == 2 and out["status"] == "error" and _codes(out) == ["TOOL_TIMEOUT"]
    assert time.monotonic() - start < 40
    assert [line[0] for line in _log(root)] == ["apply"]  # il ritorno indietro non parte
    pids = [int(pid) for pid in (root / "processi.txt").read_text().split()]
    deadline = time.monotonic() + 10
    while any(map(_alive, pids)) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert len(pids) == 2 and not any(map(_alive, pids))


def test_dryrun_output_without_credentials(migration_project, run_script):
    migration_project(apply="credenziali")
    code, out = run_script(DRYRUN, "--target", "staging", env={"APP_DB_PASSWORD": "valore-env-9"})
    text = json.dumps(out)
    assert code == 1 and "db.local/app" in text and "variabile" in text
    for secret in ("s3gr3t0", "pippo-pluto", "valore-env-9"):
        assert secret not in text


def test_dryrun_output_is_clipped(migration_project, run_script):
    migration_project(apply="enorme")
    code, out = run_script(DRYRUN, "--target", "staging")
    assert code == 0 and len(json.dumps(out)) < 10_000
    step = out["steps"][0]
    # oltre 2 MiB si conserva l'inizio: la coda mostrata non e la coda vera, e lo si dice
    assert "ERRORE FINALE" not in step["output"]
    assert step["truncated"] is True and "la parte finale manca" in step["output"]
    assert "truncated" not in out["steps"][1]


@pytest.mark.parametrize("text, secret", [
    ("postgres://u:p@ss@db/x", "p@ss"),
    ("mysql+pymysql://root:tr0ub4dor@db", "tr0ub4dor"),
    ("jdbc:sqlserver://h;user=a;password=due parole;x=1", "due parole"),
    ('{"password": "a\\"b c", "x": 1}', "b c"),
    ("PGPASSWORD='segreto uno'", "segreto uno"),
    ("api_key: abc123def", "abc123def"),
    ("Authorization: Bearer eyJabc.def", "eyJabc"),
    ("CREATE USER x IDENTIFIED BY 'hunter2'", "hunter2"),
    ("ALTER ROLE x WITH PASSWORD 'hunter2'", "hunter2"),
    ("mysql --password hunter2 -h db", "hunter2"),
    ("postgres://u:tagliat", "tagliat"),
])
def test_redact(text, secret):
    assert secret not in migrations.redact(text)


def test_redact_keeps_useful_text_and_is_linear():
    message = 'ERROR: relation "ordini" does not exist, see https://docs.example.com/a?b=c'
    assert migrations.redact(message) == message
    for piece in ("://", "password=", "password", "password=\"", "a@", "bearer ", "'"):
        start = time.perf_counter()
        migrations.redact(piece * (1_000_000 // len(piece)))
        assert time.perf_counter() - start < 5, piece


# ---------------------------------------------------------------- analisi SQL

def scan(text, dialect=None):
    return [(f.code, f.line) for f in migrations.scan_sql(text, dialect).findings]


D, L, Y, U, N = ("DESTRUCTIVE_OPERATION", "LOCKING_OPERATION", "DYNAMIC_SQL", "SQL_UNREADABLE",
                 "SQL_UNCHECKED")
P, M, S = ("postgres", "mysql", "sqlserver")


# istruzioni che solo questi dialetti leggono cosi; le altre di DESTRUCTIVE valgono in tutti
ONLY = {
    "/*!50000 DROP TABLE t */;": {M},
    r"SELECT 'it\'s; '; DROP TABLE t; SELECT 'x';": {M},
    r"SELECT 'C:\'; DROP TABLE t; SELECT 'x';": {P, S},
    r"SELECT E'it\'s; '; DROP TABLE t; SELECT 'x';": {P, M},
    r"SELECT E'C:\\'; DROP TABLE t; SELECT 'x';": {P, M, S},
    r"DO $$ BEGIN EXECUTE E'SELECT \'a;\'; DROP TABLE t'; END $$;": {P},
    "SELECT [it's]; DROP TABLE t;": {S},
    "SELECT `it's`; DROP TABLE t;": {M},
    "SELECT $$it's$$; DROP TABLE t;": {P},
    "/* a /* b */ '; */ DROP TABLE t;": {P, S},
    "/* a /* b */ DROP TABLE t; -- */": {M},
    "SELECT 1; SELECT 5--1; DROP TABLE t;": {M},
    "# nota: it's\nDROP TABLE t;": {M},
    "COPY t FROM stdin;\nit's\tuno\n\\.\nDROP TABLE t;": {P},
}


@pytest.mark.parametrize("sql", [
    *ONLY,
    "DROP TABLE ordini;",
    "drop\n  table if exists ordini",
    "DROP/**/TABLE ordini;",
    "ALTER TABLE t DROP COLUMN c;",
    "ALTER TABLE t DROP c;",
    "ALTER TABLE t ADD a int, DROP COLUMN b;",
    "TRUNCATE ordini;",
    "TRUNCATE TABLE ordini;",
    "DELETE FROM ordini;",
    "DELETE FROM ordini WHERE 1=1;",
    "DELETE FROM ordini WHERE true;",
    "DELETE FROM a USING (SELECT id FROM b WHERE x = 1) s;",
    "WITH v AS (DELETE FROM a RETURNING *) SELECT * FROM v WHERE id = 1;",
    "UPDATE ordini SET stato = 'x';",
    "UPDATE ordini SET n = (SELECT 1 FROM b WHERE b.id = 1);",
    "UPDATE t SET nota = 'WHERE';",
    "UPDATE t SET a = 1 -- WHERE id = 1\n;",
    "ALTER TABLE t ALTER COLUMN c TYPE bigint;",
    "ALTER TABLE t ALTER c TYPE bigint USING c::bigint;",
    'ALTER TABLE t ALTER COLUMN "c d" SET DATA TYPE text;',
    "ALTER TABLE t ALTER COLUMN c varchar(10) NULL;",
    "ALTER TABLE t ALTER COLUMN [c d] varchar(10) NULL;",
    "ALTER TABLE t MODIFY COLUMN c bigint;",
    "ALTER TABLE `t` CHANGE `a` `b` bigint;",
    "ALTER TABLE t RENAME COLUMN a TO b;",
    "ALTER TABLE t RENAME TO u;",
    "RENAME TABLE a TO b;",
    "EXEC sp_rename 't.a', 'b', 'COLUMN';",
    "CREATE OR REPLACE TABLE t (id int);",
    "DO $$ BEGIN DROP TABLE t; END $$;",
    "DO $a$ BEGIN EXECUTE $b$ DROP TABLE t $b$; END $a$;",
    "EXECUTE 'DROP TABLE ' || nome;",
    "EXEC(N'DELETE FROM t');",
    "DECLARE @s nvarchar(max) = N'DROP TABLE t'; EXEC sp_executesql @s;",
    "SET @s = 'DROP TABLE t'; PREPARE q FROM @s;",
    "SELECT 'it''s'; DROP TABLE t;",
    'SELECT "a;b"; DROP TABLE t;',
    "SET NOCOUNT ON\nDELETE t\n",
    "DELETE FROM a\nDELETE FROM b WHERE id = 1",
    "DELETE FROM a\nSELECT * FROM b WHERE id = 1",
    "COMMIT DROP TABLE t",
    "DELIMITER //\nCREATE PROCEDURE p() BEGIN SELECT 1; END//\nDROP TABLE t//\nDELIMITER ;",
    "MERGE INTO a USING b ON a.i = b.i WHEN NOT MATCHED BY SOURCE THEN DELETE;",
    "CREATE INDEX CONCURRENTLY i ON t (c); DROP INDEX i;",
])
def test_destructive_seen(sql):
    """Senza dialetto e, da solo, in ogni dialetto che legge l'istruzione cosi."""
    assert D in [code for code, _ in scan(sql)], sql
    for dialect in ONLY.get(sql, {P, M, S}):
        assert D in [code for code, _ in scan(sql, dialect)], (dialect, sql)


@pytest.mark.parametrize("where", [
    "WHERE 1=1 RETURNING *", "WHERE (1=1)", "WHERE ((1 = 1))", "WHERE 1", "WHERE 1 LIMIT 10",
    "WHERE true OR id=1", "WHERE id=1 OR 1=1", "WHERE 1=1\nSELECT 1", "WHERE 1=1 AND 2=2",
    "WHERE 'a'='a'", "WHERE id = id", "WHERE NOT false", "WHERE 1<2", "WHERE 1=1\nPRINT 'x'",
])
def test_where_always_true(where):
    for dialect in (P, M, S):
        for start in ("DELETE FROM t", "UPDATE t SET a = 2"):
            assert D in [code for code, _ in scan(f"{start} {where}", dialect)], (dialect, where)


@pytest.mark.parametrize("where", [
    "WHERE 1=1 AND id=3", "WHERE id=1 OR id=2", "WHERE id = 1 RETURNING *", "WHERE 1=2",
    "WHERE id = id2", "WHERE (id = 1) LIMIT 10", "WHERE id IN (1, 2)", "WHERE 1 = id",
    "WHERE NOT deleted", "WHERE attivo", "WHERE a BETWEEN 1 AND 2", "WHERE false",
])
def test_where_that_limits(where):
    for dialect in (P, M, S):
        assert scan(f"DELETE FROM t {where}", dialect) == [], (dialect, where)


@pytest.mark.parametrize("dialect, sql, expected", [
    # rinomine chiamate con lo schema o tra parentesi quadre
    (S, "EXEC sys.sp_rename 't.a', 'b', 'COLUMN'", D),
    (S, "EXEC [sp_rename] 't.a', 'b'", D),
    (S, "EXEC @esito = sp_rename 't.a', 'b'", D),
    # riscritture e blocchi
    (M, "ALTER TABLE t CONVERT TO CHARACTER SET utf8mb4", D),
    (M, "REPLACE INTO t VALUES (1)", D),
    (P, "ALTER TABLE t ADD CONSTRAINT e EXCLUDE USING gist (c WITH &&)", L),
    (P, "ALTER TABLE t ADD COLUMN id bigserial", L),
    (P, "ALTER TABLE t ADD COLUMN id bigint GENERATED ALWAYS AS IDENTITY", L),
    (P, "ALTER TABLE t ADD COLUMN x int GENERATED ALWAYS AS (a + 1) STORED", L),
    (P, "ALTER TABLE t ADD COLUMN c uuid DEFAULT gen_random_uuid()", L),
    (P, "ALTER TABLE t ADD COLUMN c uuid NOT NULL DEFAULT gen_random_uuid()", L),
    (S, "ALTER TABLE t ADD c uniqueidentifier NOT NULL DEFAULT NEWID()", L),
    (P, "REINDEX TABLE t", L), (P, "REINDEX (VERBOSE) INDEX i", L),
    (P, "VACUUM FULL t", L), (P, "VACUUM (FULL, ANALYZE) t", L), (P, "CLUSTER t USING i", L),
    (S, "ALTER INDEX i ON t REBUILD", L), (S, "ALTER INDEX ALL ON t REBUILD", L),
    (S, "ALTER TABLE t REBUILD", L),
    # ADD senza `;` seguito da un'altra istruzione
    (S, "ALTER TABLE t ADD c int NOT NULL\nINSERT INTO x DEFAULT VALUES", L),
    (S, "ALTER TABLE t ADD c int NOT NULL\nDECLARE @x AS int", L),
    # lo schema predefinito si riconosce, un altro no
    (P, "CREATE TABLE a.t (i int); CREATE INDEX i ON t (i)", L),
    (M, "ALTER TABLE t ADD KEY i (c)", L),
    (S, "IF 1 = 2 CREATE TABLE t (a int)\nCREATE INDEX i ON t (a)", L),
    # un ritorno a capo da solo chiude il commento, e questo COPY non legge da stdin
    (P, "-- x\rDROP TABLE t;", D),
    (P, "COPY stdin FROM '/x'; DROP TABLE t;\n\\.\n", D),
    (P, "\\echo a \\\\ DROP TABLE t;", D),
    # testi uniti: si legge il risultato
    (S, "EXEC('DR' + 'OP TABLE t')", D),
    # cio che non si sa giudicare
    (S, "EXEC('ALTER TABLE t ' + @a)", Y), (S, "EXEC(N'ALTER TABLE t ' + @a + N' x')", Y),
    (S, "EXEC dbo.svuota_tutto 'ordini'", Y), (S, "EXEC dbo.svuota_tutto", Y),
    (P, "DO $$ BEGIN EXECUTE cmd USING 'x'; END $$", Y),
    (P, "DO $$ BEGIN EXECUTE quote_ident('a') || cmd; END $$", Y),
    (P, "DO $$ BEGIN EXECUTE format('%s TABLE %I', a, t); END $$", Y),
    (P, "DO $$ BEGIN EXECUTE 'ALTER TABLE t ' || a; END $$", Y),
    (P, "CALL svuota_tutto('ordini')", Y), (M, "CALL svuota_tutto('ordini')", Y),
    (P, "\\i altro.sql\nSELECT 1;", Y), (P, "SELECT 1;\n\\ir altro.sql\n", Y),
    (P, "SELECT format('%s', t) FROM x \\gexec\n", Y), (P, "\\set a 1 \\i b.sql", Y),
    (S, ":r altro.sql\nGO\nSELECT 1", Y), (M, "source altro.sql\nSELECT 1;", Y),
    (M, "\\. altro.sql\nSELECT 1;", Y),
    (P, "REVOKE ALL ON t FROM x", N), (S, "DENY SELECT ON t TO x", N),
    (P, "MERGE INTO t USING s ON t.i = s.i WHEN MATCHED THEN UPDATE SET a = 1", N),
    (P, "LOCK TABLE t", N), (P, "REFRESH MATERIALIZED VIEW v", N), (M, "OPTIMIZE TABLE t", N),
    (S, "BULK INSERT t FROM 'x'", N), (S, "$(comando) TABLE t", N),
    (S, "DBCC SHRINKFILE (1)", N),
    (P, "ALTER TABLE t SET UNLOGGED", N), (P, "ALTER TABLE t DISABLE TRIGGER ALL", N),
    (M, "ALTER TABLE t ENGINE=InnoDB", N), (S, "ALTER TABLE t SWITCH TO u", N),
    (P, "ALTER TABLE t ADD FOREIGN KEY (a) REFERENCES b (id)", N),
    (P, "ALTER TABLE t ADD COLUMN a int REFERENCES b (id)", N),
    (P, "ALTER TABLE t ADD CONSTRAINT k CHECK (a > 0)", N),
])
def test_seen_in_its_dialect(dialect, sql, expected):
    assert expected in [code for code, _ in scan(sql, dialect)], sql
    assert expected in [code for code, _ in scan(sql)], sql


@pytest.mark.parametrize("dialect, sql", [
    (S, "BEGIN TRY\nBEGIN TRAN;\nCREATE TABLE [dbo].[U] ([id] INT);\n"
        "CREATE NONCLUSTERED INDEX [i] ON [dbo].[U] ([id]);\nCOMMIT TRAN;\nEND TRY\n"
        "BEGIN CATCH\nIF @@TRANCOUNT > 0\nBEGIN\nROLLBACK TRAN;\nEND;\nTHROW\nEND CATCH"),
    (S, "BEGIN TRANSACTION\nCREATE TABLE t (a int)\nCREATE INDEX i ON t (a)\nCOMMIT"),
    (P, "ALTER TABLE t ADD key text"),
    (P, "CREATE TABLE public.t (id int); CREATE INDEX i ON t (id);"),
    (P, "CREATE TABLE t (id int); CREATE INDEX i ON public.t (id);"),
    (S, "CREATE TABLE t (id int); CREATE INDEX i ON [dbo].[t] (id);"),
    (M, "ALTER TABLE t ADD COLUMN c int NOT NULL, ALGORITHM=INSTANT"),
    (P, "ALTER TABLE t ADD COLUMN c timestamptz NOT NULL DEFAULT now()"),
    (P, "ALTER TABLE t ADD COLUMN c varchar(9) DEFAULT 'x'::varchar(9)"),
    (P, "ALTER TABLE t ADD CONSTRAINT f FOREIGN KEY (a) REFERENCES b (id) NOT VALID"),
    (S, "ALTER INDEX i ON t REBUILD WITH (ONLINE = ON)"),
    (P, "REINDEX TABLE CONCURRENTLY t"), (P, "VACUUM t"),
    (P, "\\set ON_ERROR_STOP on\nSELECT 1;"),
    (S, "EXEC sp_executesql N'SELECT @x', N'@x int', @x = 1"), (S, "EXEC('SELECT 1')"),
    (P, "DO $$ BEGIN EXECUTE 'SELECT 1'; END $$"), (S, "SELECT 1\nGO 5\nSELECT 2"),
    (M, "DELIMITER $$\nCREATE PROCEDURE p() BEGIN SELECT 1; END$$\nDELIMITER ;"),
])
def test_no_finding_in_its_dialect(dialect, sql):
    assert scan(sql, dialect) == [], sql


@pytest.mark.parametrize("sql", [
    "CREATE INDEX i ON t (c);",
    "CREATE UNIQUE INDEX IF NOT EXISTS i ON public.t (c);",
    "CREATE NONCLUSTERED INDEX i ON t (c) WITH (FILLFACTOR = 80);",
    "ALTER TABLE t ADD INDEX i (c);",
    "ALTER TABLE t ADD CONSTRAINT u UNIQUE (c);",
    "ALTER TABLE t ADD PRIMARY KEY (c);",
    "ALTER TABLE t ADD COLUMN c int NOT NULL;",
    "ALTER TABLE t ADD c int NOT NULL, ADD d int DEFAULT 1;",
    "ALTER TABLE t ADD c int NOT NULL DEFAULT 1, d int NOT NULL;",
    "ALTER TABLE t ADD (c int NOT NULL, d int NOT NULL DEFAULT 1);",
    "ALTER TABLE t ADD c int NOT NULL UPDATE t SET d = 1 WHERE id = 1",
    "ALTER TABLE t ADD COLUMN IF NOT EXISTS c int NOT NULL;",
    "ALTER TABLE t ADD serial varchar(9) NOT NULL;",
    "ALTER TABLE t ALTER COLUMN c SET NOT NULL;",
    "CREATE INDEX i ON t (c)\nCREATE INDEX j ON t (d) WITH (ONLINE = ON)",
    "CREATE TABLE IF NOT EXISTS t (c int); CREATE INDEX i ON t (c);",
    "IF 1 = 1 BEGIN CREATE TABLE a (c int); CREATE TABLE t (c int); END\nGO\n"
    "CREATE INDEX i ON t (c);",
])
def test_locking_seen(sql):
    codes = [code for code, _ in scan(sql)]
    assert L in codes and D not in codes, sql


@pytest.mark.parametrize("sql", [
    "SELECT 1;",
    "-- DROP TABLE t;\nSELECT 1;",
    "/* DROP TABLE t; */ SELECT 1;",
    "SELECT 'DROP TABLE t; DELETE FROM t';",
    "INSERT INTO t (a) VALUES ('UPDATE t SET a = 1');",
    'SELECT "drop", "delete" FROM t;',
    "DELETE FROM t WHERE id = 1;",
    "DELETE FROM t WHERE id IN (SELECT id FROM b);",
    "UPDATE t SET a = CASE WHEN b THEN 1 ELSE 2 END WHERE id = 1;",
    "UPDATE t SET a = (SELECT 1) WHERE id = 1;",
    "CREATE TABLE t (id int REFERENCES a ON DELETE CASCADE ON UPDATE SET NULL);",
    "CREATE TABLE t (m timestamp DEFAULT now() ON UPDATE CURRENT_TIMESTAMP);",
    "CREATE TRIGGER g AFTER INSERT OR UPDATE OR DELETE ON t FOR EACH ROW EXECUTE FUNCTION f();",
    "CREATE TRIGGER g ON t AFTER INSERT, UPDATE, DELETE AS SELECT 1;",
    "CREATE POLICY p ON t FOR DELETE USING (a = 1);",
    "GRANT SELECT, UPDATE, DELETE, TRUNCATE ON t TO ruolo;",
    "GRANT EXECUTE ON FUNCTION f() TO ruolo;",
    "SELECT * FROM t FOR UPDATE SKIP LOCKED;",
    "INSERT INTO t VALUES (1) ON CONFLICT (id) DO UPDATE SET a = 1;",
    "INSERT INTO t VALUES (1) ON DUPLICATE KEY UPDATE a = 1;",
    "SELECT TRUNCATE(a, 2) FROM t;",
    "UPDATE STATISTICS t;",
    "CREATE TEMP TABLE x (a int) ON COMMIT DROP;",
    "CREATE INDEX CONCURRENTLY i ON t (c);",
    "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS i ON t (c);",
    "CREATE INDEX i ON t (c) WITH (ONLINE = ON);",
    "CREATE INDEX i ON t (c) ALGORITHM = INPLACE LOCK = NONE;",
    "ALTER TABLE t ADD INDEX i (c), ALGORITHM=INPLACE, LOCK=NONE;",
    "ALTER TABLE t ADD CONSTRAINT u UNIQUE USING INDEX i;",
    "CREATE TABLE t (c int); CREATE INDEX i ON t (c); ALTER TABLE t ADD d int NOT NULL;",
    "BEGIN; CREATE TABLE t (c int); CREATE INDEX i ON t (c); COMMIT;",
    "ALTER TABLE t ADD COLUMN c int;",
    "ALTER TABLE t ADD COLUMN c int NOT NULL DEFAULT 0;",
    "ALTER TABLE t ADD c int CONSTRAINT d DEFAULT 0 NOT NULL;",
    "ALTER TABLE t ADD CONSTRAINT k CHECK (c IS NOT NULL) NOT VALID;",
    "ALTER TABLE t ALTER COLUMN c DROP NOT NULL;",
    "ALTER TABLE t ALTER COLUMN c SET DEFAULT 1;",
    "ALTER TABLE t ALTER COLUMN c DROP DEFAULT;",
    "ALTER TABLE t RENAME CONSTRAINT a TO b;",
    "CREATE FUNCTION f() RETURNS int AS $$ SELECT 1 $$ LANGUAGE sql;",
])
def test_no_finding(sql):
    assert scan(sql) == [], sql


def test_dollar_text_is_data_in_postgres():
    sql = "SELECT $$ DROP TABLE t $$;"
    assert scan(sql, "postgres") == []
    assert scan(sql) == [(D, 1)]  # senza dialetto: falso allarme spiegato
    assert "letto come mysql, sqlserver" in migrations.scan_sql(sql, None).findings[0].message


def test_lines_many_statements_and_go():
    sql = "SELECT 1; DROP TABLE a; DELETE FROM b;\n\nCREATE INDEX i\n  ON c (d)\nGO\nDELETE\nFROM e\ngo 2\n"
    assert scan(sql) == [(D, 1), (D, 1), (L, 3), (D, 6)]
    body = "SELECT 1;\nDO $$\nBEGIN\n  TRUNCATE a;\nEND $$;\n"
    assert scan(body) == [(D, 4)]


def test_messages_hide_literals_and_name_the_reading():
    found = migrations.scan_sql("UPDATE utenti SET password = 'Segreta1';", None).findings
    assert "Segreta1" not in found[0].message and "utenti" in found[0].message
    found = migrations.scan_sql('UPDATE utenti SET password = "Segreta1";', None).findings
    assert found and "Segreta1" not in found[0].message
    found = migrations.scan_sql("/*!50000 DROP TABLE t */;", None).findings
    assert "mysql" in found[0].message
    assert scan("/*!50000 DROP TABLE t */;", "postgres") == []


@pytest.mark.parametrize("sql", ["SELECT 'aperta; DROP TABLE t;", "SELECT 1; /* aperto",
                                 "SELECT $$ aperto", 'SELECT "aperto'])
def test_unterminated_text(sql):
    assert U in [code for code, _ in scan(sql, "postgres")]


def test_dynamic_sql_not_visible():
    assert scan("EXECUTE comando;") == [(Y, 1)]
    assert scan("EXEC dbo.pulisci @giorni = 3;", "sqlserver") == [(Y, 1)]
    nested = "SELECT 1"
    for i in range(12):
        nested = f"DO $t{i}$ {nested} $t{i}$"
    assert U in [code for code, _ in scan(nested, "postgres")]


@pytest.mark.parametrize("piece", [
    "DROP TABLE t;", "a ", "(", ")", "DELETE FROM a ", "'", "''", "/*", "--", "$a$", "$", "go ",
    "\ngo", "[", "`", '"', "\\", "ALTER TABLE t ADD c int NOT NULL,", "CREATE INDEX ",
    "EXECUTE 'a'", "DO $a$ ", "/*! ", "CREATE ", "@a = 'x' ", "COPY a FROM stdin;", "a.",
    "CREATE INDEX ON a.a.a.", "EXEC('a'+", "\\echo ", "\\i ", "DELETE FROM a WHERE 1=1 OR ",
    "WHERE (", "ALTER TABLE t ADD c int DEFAULT f(", "\r--"])
def test_cost_is_linear(piece):
    def cost(size):
        text = piece * (size // len(piece))
        start = time.perf_counter()
        migrations.scan_sql(text, None)
        return time.perf_counter() - start

    small, large = cost(60_000), cost(480_000)
    assert large < max(8 * small * 4, 2.0), (small, large)


# ---------------------------------------------------------------- migration-safety.py

def test_safety_script(project_root, run_script):
    (project_root / "db").mkdir()
    (project_root / "db/1.sql").write_bytes(b"\xef\xbb\xbfCREATE TABLE a (id int);\r\n")
    (project_root / "db/2.sql").write_text("SELECT 1;\nDROP TABLE a;\n", encoding="utf-8")
    code, out = run_script(SAFETY, "db/1.sql")
    assert code == 0 and out["status"] == "pass" and out["details"] == []
    assert out["files"] == [{"path": "db/1.sql", "statements": 1}]
    code, out = run_script(SAFETY, "db/1.sql", str(project_root / "db/2.sql"))
    assert code == 1 and _codes(out) == [D] and out["details"][0]["where"] == "db/2.sql:2"
    code, out = run_script(SAFETY, "db/1.sql", "--dialect", "oracle")
    assert code == 2 and _codes(out) == ["ARGS_INVALID"]


@pytest.mark.parametrize("databases, expected", [
    (["postgresql"], ["postgres"]), (["MariaDB", "mssql"], ["mysql", "sqlserver"]),
    (["postgresql", "oracle"], ["postgres", "mysql", "sqlserver"]),
    ([], ["postgres", "mysql", "sqlserver"]), ("x", ["postgres", "mysql", "sqlserver"]),
])
def test_safety_dialect_from_project(project_root, run_script, databases, expected):
    config = project_root / ".team-memory" / "config"
    config.mkdir(parents=True)
    (config / "project.yaml").write_text(
        yaml.safe_dump({"stack": {"databases": databases}}), encoding="utf-8")
    (project_root / "a.sql").write_text("SELECT 1;", encoding="utf-8")
    assert run_script(SAFETY, "a.sql")[1]["dialects"] == expected
    assert run_script(SAFETY, "a.sql", "--dialect", "mysql")[1]["dialects"] == ["mysql"]


@pytest.mark.parametrize("text", ["", "  \n", "-- solo un commento\n", ";;\n"])
def test_safety_empty_is_not_run(project_root, run_script, text):
    (project_root / "v.sql").write_text(text, encoding="utf-8")
    code, out = run_script(SAFETY, "v.sql")
    assert code == 3 and out["status"] == "not_run" and _codes(out) == ["NO_SQL_STATEMENTS"]


def test_safety_dynamic_only_warns(project_root, run_script):
    (project_root / "a.sql").write_text("EXEC dbo.p;", encoding="utf-8")
    code, out = run_script(SAFETY, "a.sql")
    assert code == 0 and [d["severity"] for d in out["details"]] == ["warning"]
    assert "1 da leggere" in out["summary"]  # l'avviso si vede anche nel riassunto
    (project_root / "a.sql").write_text("SELECT 1;", encoding="utf-8")
    assert "Nessun rilievo tra quelli controllati" in run_script(SAFETY, "a.sql")[1]["summary"]


def test_safety_hostile_inputs(project_root, tmp_path, run_script):
    outside = tmp_path / "fuori.sql"
    outside.write_text("DROP TABLE a;", encoding="utf-8")
    (project_root / "u16.sql").write_bytes("DROP TABLE a;".encode("utf-16"))
    (project_root / "nul.sql").write_bytes("DROP TABLE a;".encode("utf-16-le"))
    (project_root / "big.sql").write_bytes(b"-" * (5 * 1024 * 1024 + 1))
    cases = [("../fuori.sql", "INPUT_OUTSIDE_ROOT"), (str(outside), "INPUT_OUTSIDE_ROOT"),
             ("manca.sql", "INPUT_NOT_FOUND"), (".", "INPUT_NOT_FOUND"),
             ("u16.sql", "INPUT_UNREADABLE"), ("nul.sql", "INPUT_UNREADABLE"),
             ("big.sql", "INPUT_TOO_LARGE")]
    for arg, expected in cases:
        code, out = run_script(SAFETY, arg)
        assert code == 1 and out["status"] == "fail" and _codes(out) == [expected], arg


def test_safety_link_refused(project_root, tmp_path):
    target = tmp_path / "vera"
    target.mkdir()
    (target / "a.sql").write_text("SELECT 1;", encoding="utf-8")
    link = project_root / "db"
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        try:
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        except (ImportError, OSError):
            pytest.skip("collegamenti non disponibili")
    with pytest.raises(AvtError) as exc:
        migrations.check_files(project_root, ["db/a.sql"], None)
    assert exc.value.code == "INPUT_UNREADABLE"


def test_safety_details_are_capped(project_root, run_script):
    (project_root / "m.sql").write_text("DROP TABLE a;\n" * 1500, encoding="utf-8")
    code, out = run_script(SAFETY, "m.sql")
    assert code == 1 and len(out["details"]) == 1001
    assert out["details"][-1]["code"] == "DETAILS_TRUNCATED"
    assert "1500" in out["details"][-1]["message"]


# ---------------------------------------------------------------- SQL nascosto al lettore
@pytest.mark.parametrize("dialect,sql,code", [
    # psql esegue i comandi tra apici inversi e riusa le variabili come testo SQL
    ("postgres", "\\echo `psql -c 'DROP TABLE t'`\nSELECT 1;", "DYNAMIC_SQL"),
    ("postgres", "\\set x DROP\nALTER TABLE t :x COLUMN c;", "DYNAMIC_SQL"),
    ("postgres", "\\set ECHO DROP\nALTER TABLE t :ECHO COLUMN c;", "DYNAMIC_SQL"),
    ("postgres", "\\echo 'a\nDROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    # il server puo saltare o eseguire un commento condizionale: valgono tutte e due le letture
    ("mysql", "/*!99999 ' */ DROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("mysql", "/*M! ' */ DROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("mysql", "/*!99999 -- */ DROP TABLE t;", "DESTRUCTIVE_OPERATION"),
    ("mysql", "DELETE FROM t /*!99999 WHERE id = 1 */;", "DESTRUCTIVE_OPERATION"),
    ("postgres", "COPY t FROM PROGRAM 'curl x';", "DYNAMIC_SQL"),
    ("postgres", "COPY (SELECT 1) TO PROGRAM 'sh';", "DYNAMIC_SQL"),
    ("postgres", "DO $$ BEGIN COPY t FROM PROGRAM 'sh'; END $$;", "DYNAMIC_SQL"),
    ("postgres", "COPY t TO '/etc/x';", "SQL_UNCHECKED"),
    # versioni diverse nello stesso file: un server ne esegue solo alcune
    ("mysql", "/*!80000 DELETE FROM t */ /*!99999 WHERE id = 1 */;", "DESTRUCTIVE_OPERATION"),
    ("mysql", "/*!50000 ' */ /*!99999 ' */ DROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("mysql", "/*M!100500 DELETE FROM t */ /*M!110000 WHERE id = 1 */;", "DESTRUCTIVE_OPERATION"),
    # chi salta il commento salta anche quello che contiene
    ("mysql", "/*!99999 /* */ ' */ DROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("mysql", "".join(f"/*!8{i:04d} SELECT 1 */;" for i in range(40)), "SQL_UNREADABLE"),
    # argomenti di psql: virgolette con escape, righe intere, testo mai chiuso
    ("postgres", "\\echo 'it\\'s' \\\\ DROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("postgres", "\\echo \"'\" \\\\ DROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("postgres", "\\echo ' \\\\ DROP TABLE t;\nSELECT 1;", "SQL_UNREADABLE"),
    ("postgres", "\\! echo \\ '\nDROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("postgres", "SELECT 1 \\g | cat \\ '\nDROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("postgres", "SELECT 1 \\out | cat \\ '\nDROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("postgres", "SELECT 1 \\g (format=csv) | cat \\ x", "SQL_UNREADABLE"),
    ("postgres", "\\C 'it\\'s'\nDROP TABLE t; -- '", "DESTRUCTIVE_OPERATION"),
    ("postgres", "\\set 1 '; DROP TABLE t'\nSELECT 1 :1;", "DYNAMIC_SQL"),
    ("postgres", "\\set '1' x\nSELECT 1 :1;", "DYNAMIC_SQL"),
    # per MySQL `/*M!` e un commento qualunque; le soglie contano anche nei testi composti
    ("mysql", "/*M!100500 /* */ DROP TABLE t; -- */", "DESTRUCTIVE_OPERATION"),
    ("mysql", "/*M!999999 /* */ DROP TABLE t; /* */ */", "DESTRUCTIVE_OPERATION"),
    ("mysql", "PREPARE s FROM '/\\*!80000 DROP TABLE t */';", "DESTRUCTIVE_OPERATION"),
    ("mysql", "PREPARE s FROM '/*\\!80000 DROP TABLE t */';", "DESTRUCTIVE_OPERATION"),
    # una variabile di psql diventa SQL ovunque sia definita
    ("postgres", "\\set QUIET true\nDELETE FROM t WHERE :QUIET;", "DYNAMIC_SQL"),
    ("postgres", "ALTER TABLE :\"nome\" ADD c int;", "DYNAMIC_SQL"),
    ("postgres", "SELECT :'valore';", "DYNAMIC_SQL"), ("postgres", "SELECT a:::b;", "DYNAMIC_SQL"),
])
def test_hidden_sql_is_reported(dialect, sql, code):
    assert code in {f.code for f in migrations.scan_sql(sql, dialect).findings}


@pytest.mark.parametrize("dialect,sql", [
    ("postgres", "\\set ON_ERROR_STOP on\n\\echo 'creo la tabella'\n\\timing on\nSELECT 1;"),
    ("mysql", "/*!40101 SET character_set_client = utf8 */;\nSELECT 'a';"),
    ("postgres", "COPY t FROM stdin;\n1\n\\.\nSELECT copy FROM t;"),
    ("postgres", "SELECT a::text, b[1:2], ':x' FROM t; -- :y"),
    ("postgres", "DO $$ DECLARE n int := 1; BEGIN PERFORM a[n:m]; END $$;"),
    ("mysql", "/*!40101 SET NAMES utf8 */;\n/*!80016 SET x = 1 */;"),
])
def test_common_dump_lines_are_quiet(dialect, sql):
    assert migrations.scan_sql(sql, dialect).findings == []


def test_lone_carriage_return_is_refused(project_root):
    path = project_root / "a.sql"
    path.write_bytes(b"-- x\r'\nDROP TABLE t; -- '\n")
    with pytest.raises(AvtError) as err:
        migrations.check_files(project_root, ["a.sql"], "mysql")
    assert err.value.code == "INPUT_UNREADABLE"
    path.write_bytes(b"-- x\r\nSELECT 1;\r\n")
    assert migrations.check_files(project_root, ["a.sql"], "mysql")[1] == []


def test_conditional_comments_and_psql_lines_are_linear():
    start = time.perf_counter()
    for text in ("/*!99999 /* */ " * 20000, "/*!80000 ' */ " * 20000, "\\echo '" * 20000,
                 "\\echo " + "'a'" * 40000 + "'", ":" * 60000 + "a", "\\echo \"" * 20000):
        migrations.scan_sql(text, None)
    assert time.perf_counter() - start < 30
