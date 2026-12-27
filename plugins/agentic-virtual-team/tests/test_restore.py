"""`restore-drill.py`: il ripristino vale solo se passa il controllo dichiarato."""
import json
import sys

import pytest

from avt import releases, restore, tools
from avt.errors import AvtError

STAGING, PROD = "https://staging.example.test", "https://app.example.com"
COMMAND = {"command": ["ripristina", "{backup}"], "verify": ["controlla", "--righe"]}


def configure(root, drill=COMMAND, **envs):
    data = {"environments": {"dev": "http://localhost:8000", "staging": STAGING, "production": PROD, **envs},
            "checks": {"restore": drill} if drill is not None else {}}
    folder = root / ".team-memory/config"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "project.yaml").write_text(json.dumps(data), encoding="utf-8")


class Fake:
    """`answers`: programma -> codice di uscita (o campi di ToolRun)."""

    def __init__(self, monkeypatch, **answers):
        self.answers, self.calls = answers, []
        monkeypatch.setattr(tools, "run", self)
        monkeypatch.setattr(tools, "resolve", lambda name, cwd: name if name in answers else None)

    def __call__(self, argv, cwd, timeout_s, env=None):
        self.calls.append((argv, env))
        answer = self.answers[argv[0]]
        answer = answer if isinstance(answer, dict) else {"returncode": answer}
        spec = {"stdout": "", "stderr": "", "timed_out": False, "truncated": False, "missing": False}
        return tools.ToolRun(argv[0], argv, duration_ms=5, **{**spec, **answer})


def codes(result):
    return [d.code for d in result[1]]


def test_restored_and_verified(project_root, monkeypatch):
    configure(project_root)
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    status, details, extra = restore.drill(project_root, "notte-2026-10-16", "staging", "1.4.0")
    assert (status, details) == ("pass", []) and [s["step"] for s in extra["steps"]] == ["restore", "verify"]
    assert fake.calls[0][0] == ["ripristina", "notte-2026-10-16"]
    assert [c[1]["AVT_TARGET_URL"] for c in fake.calls] == [STAGING, STAGING]
    assert fake.calls[1][1]["AVT_TARGET"] == "staging" and fake.calls[1][1]["AVT_BACKUP"] == "notte-2026-10-16"
    done = releases.read_outcome(project_root, releases.RESTORE)
    assert (done["status"], done["version"], done["artifact"]) == ("pass", "1.4.0", "notte-2026-10-16")


def test_exit_zero_is_not_enough(project_root, monkeypatch):
    configure(project_root)
    Fake(monkeypatch, ripristina=0, controlla={"returncode": 1, "stderr": "0 righe, password=segretissima"})
    result = restore.drill(project_root, "b1", "staging", "1.4.0")
    assert result[0] == "fail" and codes(result) == ["RESTORE_FAILED"] and result[1][0].where == "verify"
    assert "segretissima" not in str(result)
    assert releases.read_outcome(project_root, releases.RESTORE)["status"] == "fail"


def test_failed_restore_stops(project_root, monkeypatch):
    configure(project_root)
    fake = Fake(monkeypatch, ripristina=2, controlla=0)
    result = restore.drill(project_root, "b1", "staging")
    assert result[0] == "fail" and codes(result) == ["RESTORE_FAILED"] and len(fake.calls) == 1


@pytest.mark.parametrize("answer,code", [({"returncode": None, "timed_out": True}, "TOOL_TIMEOUT"),
                                         ({"returncode": None}, "TOOL_ERROR"),
                                         ({"returncode": -9}, "TOOL_ERROR")])
def test_interrupted(project_root, monkeypatch, answer, code):
    configure(project_root)
    Fake(monkeypatch, ripristina=answer, controlla=0)
    result = restore.drill(project_root, "b1", "staging")
    assert result[0] == "error" and codes(result) == [code]


def test_not_configured_or_not_installed(project_root, monkeypatch):
    fake = Fake(monkeypatch, ripristina=0)
    configure(project_root, None)
    result = restore.drill(project_root, "b1", "staging", "1.4.0")
    assert result[0] == "not_run" and codes(result) == ["NO_CHECKS_CONFIGURED"]
    assert releases.read_outcome(project_root, releases.RESTORE)["status"] == "not_run"
    configure(project_root)  # manca il programma del controllo: il ripristino non parte
    result = restore.drill(project_root, "b1", "staging")
    assert result[0] == "not_run" and codes(result) == ["TOOL_NOT_INSTALLED"] and fake.calls == []


@pytest.mark.parametrize("drill", [
    {"command": ["ripristina", "{backup}"]}, {"command": ["ripristina"], "verify": ["controlla"]},
    {"command": "ripristina {backup}", "verify": ["controlla"]}, {**COMMAND, "altro": 1},
    {"command": ["ripristina", "{backup}"], "verify": ["ripristina", "{backup}"]},
    {"command": ["{backup}"], "verify": ["controlla"]}, [], {"command": ["a", 3], "verify": ["b"]}])
def test_invalid_configuration(project_root, monkeypatch, drill):
    configure(project_root, drill)
    Fake(monkeypatch, ripristina=0, controlla=0)
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, "b1", "staging")
    assert caught.value.code == "CONFIG_INVALID"


@pytest.mark.parametrize("env,envs,code", [
    ("production", {}, "PRODUCTION_TARGET"), ("staging", {"staging": PROD}, "PRODUCTION_TARGET"),
    ("staging", {"staging": PROD + ":8443"}, "PRODUCTION_TARGET"), ("dev", {}, "TARGET_NOT_ALLOWED"),
    ("boh", {}, "ARGS_INVALID")])
def test_target(project_root, monkeypatch, env, envs, code):
    configure(project_root, **envs)
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, "b1", env, "1.4.0")
    assert caught.value.code == code and fake.calls == []
    assert releases.read_outcome(project_root, releases.RESTORE)["status"] != "pass"


@pytest.mark.parametrize("drill", [
    {"command": ["ripristina", "{backup}", "--host=app.example.com"], "verify": ["controlla"]},
    {"command": ["ripristina", "{backup}"], "verify": ["controlla", "--host=app.example.com"]}])
def test_command_naming_production(project_root, monkeypatch, drill):
    configure(project_root, drill)
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, "b1", "staging")
    assert caught.value.code == "PRODUCTION_TARGET" and fake.calls == []


@pytest.mark.parametrize("backup", ["", "--host=x", "a b", "a\nb", "x" * 301, "$(id)", "a;b", "//server/x"])
def test_backup_name(project_root, monkeypatch, backup):
    configure(project_root)
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, backup, "staging")
    assert caught.value.code == "ARGS_INVALID" and fake.calls == []


def test_empty_backup_file(project_root, monkeypatch):
    configure(project_root)
    (project_root / "vuoto.dump").write_bytes(b"")
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    result = restore.drill(project_root, "vuoto.dump", "staging")
    assert result[0] == "fail" and codes(result) == ["RESTORE_FAILED"] and fake.calls == []


def test_cli_with_real_processes(project_root, run_script):
    copy = "import shutil, sys; shutil.copy(sys.argv[1], 'ripristinato.txt')"
    check = "import sys; sys.exit(open('ripristinato.txt').read() != 'dati')"
    configure(project_root, {"command": [sys.executable, "-c", copy, "{backup}"],
                             "verify": [sys.executable, "-c", check]})
    script = "skills/observability-sre/scripts/restore-drill.py"
    (project_root / "b.dump").write_text("dati", encoding="utf-8")
    assert run_script(script, "--backup", "b.dump", "--env", "staging")[0] == 0
    (project_root / "b.dump").write_text("rotto", encoding="utf-8")
    code, data = run_script(script, "--backup", "b.dump", "--env", "staging")
    assert code == 1 and data["details"][0]["code"] == "RESTORE_FAILED"


@pytest.mark.parametrize("key", ["command", "verify"])
@pytest.mark.parametrize("form", ["ops/r.sh", "--file=ops/r.sh"])
def test_file_naming_production(project_root, monkeypatch, key, form):
    drill = {"command": ["ripristina", "{backup}"], "verify": ["controlla"]}
    drill[key] = [*drill[key], form]
    configure(project_root, drill)
    (project_root / "ops").mkdir()
    script = project_root / "ops/r.sh"
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    script.write_text("pg_restore -h staging.example.test $1", encoding="utf-8")
    assert restore.drill(project_root, "b1", "staging")[0] == "pass"
    fake.calls.clear()
    script.write_text("PGPASSWORD=segretissima pg_restore -h app.example.com $1", encoding="utf-8")
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, "b1", "staging")
    assert caught.value.code == "PRODUCTION_TARGET" and fake.calls == []
    assert "ops/r.sh" in caught.value.message and "segretissima" not in caught.value.message


def test_linked_file_is_not_trusted(project_root, monkeypatch):
    configure(project_root, {"command": ["ripristina", "{backup}", "ops/r.sh"], "verify": ["controlla"]})
    (project_root / "ops").mkdir()
    (project_root / "ops/r.sh").write_text("x", encoding="utf-8")
    fake = Fake(monkeypatch, ripristina=0, controlla=0)

    def refuse(*args, **kw):
        raise AvtError("INPUT_NOT_FOUND", "è un collegamento", status="fail")

    monkeypatch.setattr(restore.inputs, "resolve", refuse)
    with pytest.raises(AvtError):
        restore.drill(project_root, "b1", "staging")
    assert fake.calls == []


def test_backup_content_is_not_a_command(project_root, monkeypatch):
    configure(project_root)
    (project_root / "b.dump").write_text("https://app.example.com/ordini", encoding="utf-8")
    Fake(monkeypatch, ripristina=0, controlla=0)
    assert restore.drill(project_root, "b.dump", "staging")[0] == "pass"


def test_environment_naming_production(project_root, monkeypatch):
    configure(project_root)
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:segretissima@app.example.com/db")
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, "b1", "staging")
    assert caught.value.code == "PRODUCTION_TARGET" and fake.calls == []
    assert "DATABASE_URL" in caught.value.message and "segretissima" not in caught.value.message


@pytest.mark.parametrize("key", ["command", "verify"])
def test_batch_launcher_arguments(project_root, monkeypatch, key):
    drill = {"command": ["ripristina", "{backup}"], "verify": ["controlla"]}
    drill[key] = [*drill[key], "a&segretissima"]
    configure(project_root, drill)
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    monkeypatch.setattr(tools, "resolve", lambda name, cwd: name + ".cmd")
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, "b1", "staging")
    assert caught.value.code == "ARGS_INVALID" and fake.calls == []
    assert "segretissima" not in caught.value.message


@pytest.mark.parametrize("production,name,value,refused", [
    (PROD, "PATH", "/opt/app.example.com/bin", False), (PROD, "NO_PROXY", "localhost,app.example.com", False),
    (PROD, "PGHOST", "app.example.com", True),
    ("http://app", "NOME", "app", True), ("http://app", "NOME", "APP", True), ("http://app", "NOME", "app:5432", True),
    ("http://app", "NOME", "postgres://u:p@app:5432/db", True), ("http://app", "NOME", "https://app/x", True),
    ("http://app", "NOME", "my app", False), ("http://app", "NOME", "/srv/app", False),
    ("http://app", "NOME", "app-test", False), ("http://app", "NOME", "https://app.example.net", False),
    ("http://app", "NOME", "https://altro/app", False)])
def test_environment_values(project_root, monkeypatch, production, name, value, refused):
    configure(project_root, production=production)
    monkeypatch.setattr(tools, "child_env", lambda: {name: value})
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    if not refused:
        assert restore.drill(project_root, "b1", "staging")[0] == "pass"
        return
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, "b1", "staging")
    assert caught.value.code == "PRODUCTION_TARGET" and fake.calls == [] and name in caught.value.message


@pytest.mark.parametrize("where", ["staging", "argomento", "file", "ambiente", "ambiente senza punti"])
def test_ambiguous_environment_is_production(project_root, monkeypatch, where):
    """Un nome che non dice "prova" è produzione, salvo `release.non_production`."""
    address = {"staging": STAGING + ":8443", "ambiente senza punti": "http://vetrina"}.get(
        where, "https://www.example.org")
    extra = {"argomento": ["--host=www.example.org"], "file": ["r.sh"]}.get(where, [])
    configure(project_root, {"command": ["ripristina", "{backup}", *extra], "verify": ["controlla"]}, www=address)
    (project_root / "r.sh").write_text("pg_restore -h www.example.org", encoding="utf-8")
    value = {"ambiente": "postgres://u@www.example.org/db", "ambiente senza punti": "vetrina:5432"}.get(where, "x")
    monkeypatch.setattr(tools, "child_env", lambda: {"PGHOST": value})
    fake = Fake(monkeypatch, ripristina=0, controlla=0)
    with pytest.raises(AvtError) as caught:
        restore.drill(project_root, "b1", "staging")
    assert caught.value.code == "PRODUCTION_TARGET" and fake.calls == []
    file = project_root / ".team-memory/config/project.yaml"
    data = {**json.loads(file.read_text(encoding="utf-8")), "release": {"non_production": ["www"]}}
    file.write_text(json.dumps(data), encoding="utf-8")
    assert restore.drill(project_root, "b1", "staging")[0] == "pass"
