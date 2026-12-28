"""`terraform-run.py` e `drift.py`: piani, deriva, approvazione per la produzione."""
import hashlib
import http.server
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest
import yaml

from avt import approvals, terraform, tools
from avt.errors import AvtError

SKILL = "skills/infrastructure-as-code/scripts/"
STAGING, PRODUCTION = "infra/ambienti/staging", "infra/ambienti/produzione"
LINE = f"terraform plan: production {PRODUCTION}"
SECRET = "SuperSegreto9"


def _config(root, folders=None, **extra):
    data = {"environments": {"dev": "http://localhost:8000", "staging": "https://staging.example.test",
                             "production": "https://app.example.com"},
            "checks": {"terraform": folders or {"staging": STAGING, "production": PRODUCTION}}, **extra}
    folder = root / ".team-memory/config"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "project.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


@pytest.fixture
def infra(project_root):
    _config(project_root)
    for name in (STAGING, PRODUCTION):
        (project_root / name).mkdir(parents=True)
        (project_root / name / "main.tf").write_text("# vuoto\n", encoding="utf-8")
    return project_root


def _event(kind, **data):
    return json.dumps({"@level": "info", "type": kind, **data})


def _change(addr, action, kind="planned_change", **extra):
    return _event(kind, change={"resource": {"addr": addr}, "action": action, **extra})


def _summary(add=0, change=0, remove=0):
    return _event("change_summary", changes={"add": add, "change": change, "import": 0,
                                             "remove": remove, "operation": "plan"})


def _error(summary, detail="", filename=None):
    where = {"range": {"filename": filename, "start": {"line": 3}}} if filename else {}
    return _event("diagnostic", diagnostic={"severity": "error", "summary": summary,
                                            "detail": detail, **where})


class Terraform:
    """Risposte finte per sottocomando (`plan`, `init`, `validate`, `state`); git resta vero."""

    saved = b"piano"

    def __init__(self, monkeypatch, **answers):
        self.answers, self.calls, self.real = answers, [], tools.run
        monkeypatch.setattr(tools, "run", self)

    def __call__(self, argv, cwd, timeout_s, env=None):
        if argv[0] == "git":
            return self.real(argv, cwd, timeout_s, env)
        self.calls.append((list(argv), Path(cwd), env))
        for arg in argv:
            if arg.startswith("-out="):
                self.out_mode = os.stat(arg[5:]).st_mode & 0o777  # deve esistere già, riservato
                Path(arg[5:]).write_bytes(self.saved)
        spec = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False,
                "truncated": False, "missing": False}
        code, out = self.answers.get(argv[1], (0, ""))
        if isinstance(code, dict):
            spec.update(code)
        else:
            spec["returncode"] = code
        spec["stdout"] = out if isinstance(out, str) else "\n".join(out)
        return tools.ToolRun(name="terraform", argv=argv, duration_ms=0, **spec)


def _codes(details):
    return [d.code for d in details]


def _plan(root, env="staging", **kw):
    return terraform.plan(root, env, **kw)


# ---------------------------------------------------------------- piano

def test_plan_lists_every_destroyed_resource(infra, monkeypatch):
    tf = Terraform(monkeypatch, plan=(2, [
        _event("version", terraform="1.9.8"), _change("aws_s3_bucket.a", "delete"),
        _change('module.x.aws_db_instance.b["eu"]', "replace", reason="cannot_update"),
        _change("aws_x.c", "create"), _change("aws_x.d", "update"), _change("aws_x.e", "move"),
        _summary(2, 1, 2)]))
    status, extra, details = _plan(infra)
    assert status == "pass" and _codes(details) == ["PLAN_DESTROYS_RESOURCES"] * 2
    assert [d.where for d in details] == ["aws_s3_bucket.a", 'module.x.aws_db_instance.b["eu"]']
    assert "distrutta" in details[0].message and "sostituita" in details[1].message
    assert extra["changes"] == {"create": 1, "delete": 1, "move": 1, "replace": 1, "update": 1}
    argv, cwd, env = tf.calls[0]
    assert argv[:2] == ["terraform", "plan"] and cwd == infra / STAGING
    assert {"-input=false", "-lock=false", "-detailed-exitcode", "-json"} <= set(argv)
    assert env["CHECKPOINT_DISABLE"] == "1"
    assert "2" in terraform.plan_summary(status, extra) and "DISTRUGGE" in terraform.plan_summary(status, extra)


def test_no_apply_anywhere(infra, monkeypatch):
    tf = Terraform(monkeypatch, plan=(0, [_summary()]), state=(0, "aws_x.a"),
                   validate=(0, json.dumps({"valid": True, "diagnostics": []})))
    terraform.plan(infra, "staging")
    terraform.drift(infra, "staging")
    terraform.validate(infra, "staging")
    assert {argv[1] for argv, _, _ in tf.calls} == {"plan", "state", "init", "validate"}
    assert [argv[2] for argv, _, _ in tf.calls if argv[1] == "state"] == ["list"]


@pytest.mark.parametrize("events, code", [
    ([_change("a.b", "create")], 2),                                   # manca il riepilogo
    ([_change("a.b", "create"), _summary(0, 0, 1)], 2),                # conteggi diversi
    ([_change("a.b", "annihilate"), _summary()], 2),                   # azione ignota
    ([_event("planned_action_invocation"), _summary()], 2),            # evento ignoto
    ([_change("a.b", "create"), _summary(1)], 0),                      # uscita 0 con modifiche
    ([_event("planned_change", change={"action": "delete"}), _summary(0, 0, 1)], 2),
])
def test_unread_plan_is_never_a_pass(infra, monkeypatch, events, code):
    Terraform(monkeypatch, plan=(code, events))
    status, _, details = _plan(infra)
    assert status == "not_run" and "PLAN_NOT_READ" in _codes(details)


@pytest.mark.parametrize("answer, status, code", [
    ((2, "non json"), "error", "TOOL_ERROR"),
    ((2, "[1]"), "error", "TOOL_ERROR"),
    ((2, "[" * 100_000), "error", "TOOL_ERROR"),
    ((0, ""), "not_run", "PLAN_NOT_READ"),
    ((1, ""), "error", "TOOL_ERROR"),
    ((3, [_summary()]), "error", "TOOL_ERROR"),
    ((0, [_error("Boh"), _summary()]), "error", "TOOL_ERROR"),
    (({"truncated": True}, [_summary()]), "error", "TOOL_ERROR"),
    (({"timed_out": True, "returncode": None}, ""), "error", "TOOL_TIMEOUT"),
    (({"missing": True, "returncode": None}, ""), "not_run", "TOOL_NOT_INSTALLED"),
], ids=lambda value: str(value)[:20])
def test_tool_failures(infra, monkeypatch, answer, status, code):
    Terraform(monkeypatch, plan=answer)
    got, _, details = _plan(infra)
    assert got == status and code in _codes(details)


def test_sensitive_values_never_come_out(infra, monkeypatch):
    Terraform(monkeypatch, plan=(2, [
        _event("refresh_start", hook={"id_value": SECRET}), _change("a.b", "delete"),
        _event("outputs", outputs={"o": {"sensitive": False, "value": SECRET}}), _summary(0, 0, 1)]))
    assert SECRET not in json.dumps([_plan(infra)[1], [vars(d) for d in _plan(infra)[2]]])
    Terraform(monkeypatch, plan=(1, [_error(f"Accesso negato password={SECRET}", SECRET, "main.tf")]))
    status, extra, details = _plan(infra)
    text = json.dumps([extra, [vars(d) for d in details]])
    assert status == "error" and SECRET not in text and "Accesso negato" in text
    assert details[0].where == f"{STAGING}/main.tf:3"


@pytest.mark.parametrize("summary", [
    "Inconsistent dependency lock file", "Required plugins are not installed", "Module not installed",
    'Backend initialization required, please run "terraform init"'])
def test_missing_provider_is_not_run(infra, monkeypatch, summary):
    Terraform(monkeypatch, plan=(1, [_error(summary)]))
    status, _, details = _plan(infra)
    assert (status, _codes(details)) == ("not_run", ["PROVIDER_UNAVAILABLE"])


def test_save_keeps_the_plan_out_of_git(infra, monkeypatch):
    Terraform(monkeypatch, plan=(2, [_change("a.b", "create"), _summary(1)]))
    _, extra, _ = _plan(infra, save=True)
    digest = hashlib.sha256(b"piano").hexdigest()
    folder = infra / ".team-memory/stato/terraform"
    assert extra["plan"] == {"path": f".team-memory/stato/terraform/{digest}.tfplan", "sha256": digest}
    assert (folder / f"{digest}.tfplan").read_bytes() == b"piano"
    assert (folder / ".gitignore").read_text(encoding="utf-8") == "*\n"
    (folder / ".gitignore").write_text("# niente\n", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        _plan(infra, save=True)
    assert exc.value.code == "FOLDER_NOT_IGNORED"


def test_plan_is_private_from_the_start(infra, monkeypatch):
    tf = Terraform(monkeypatch, plan=(2, [_change("a.b", "create"), _summary(1)]))
    opened, real = [], os.open

    def spy(path, flags, mode=0o777, **kw):
        opened.append((Path(path), flags, mode))
        return real(path, flags, mode, **kw)
    monkeypatch.setattr(os, "open", spy)
    kept = infra / _plan(infra, save=True)[1]["plan"]["path"]
    assert tf.calls and not [p for p, _, _ in opened if p == kept]  # il nome finale arriva solo da `replace`
    written = [(flags, mode) for p, flags, mode in opened if p.parent == kept.parent and p.name.startswith(kept.name)]
    start = [(flags, mode) for p, flags, mode in opened if p.name == "piano"]
    for flags, mode in (*written, *start):
        assert mode == 0o600 and flags & os.O_EXCL and flags & os.O_CREAT
    assert len(written) == len(start) == 1
    assert sorted(p.name for p in kept.parent.iterdir()) == [".gitignore", kept.name]


@pytest.mark.skipif(os.name != "posix", reason="su Windows valgono le ACL, non i permessi POSIX")
def test_plan_permissions(infra, monkeypatch):
    tf = Terraform(monkeypatch, plan=(2, [_change("a.b", "create"), _summary(1)]))
    kept = infra / _plan(infra, save=True)[1]["plan"]["path"]
    assert tf.out_mode == kept.stat().st_mode & 0o777 == 0o600
    assert kept.parent.stat().st_mode & 0o777 == 0o700


def test_missing_plan_file_is_not_saved(infra, monkeypatch):
    monkeypatch.setattr(Terraform, "saved", b"")
    Terraform(monkeypatch, plan=(2, [_change("a.b", "create"), _summary(1)]))
    status, extra, details = _plan(infra, save=True)
    assert (status, extra["plan"], _codes(details)) == ("error", None, ["TOOL_ERROR"])


def test_unread_plan_is_not_saved(infra, monkeypatch):
    Terraform(monkeypatch, plan=(2, [_change("a.b", "create"), _summary(2)]))
    status, extra, _ = _plan(infra, save=True)
    assert status == "not_run" and extra["plan"] is None
    assert not (infra / ".team-memory/stato/terraform").exists()


def test_more_destroyed_resources_than_the_list_can_show(infra, monkeypatch):
    for count, expected in ((1000, "pass"), (1001, "not_run")):
        Terraform(monkeypatch, plan=(2, [*(_change(f"a.b[{n}]", "delete") for n in range(count)),
                                         _summary(0, 0, count)]))
        status, extra, details = _plan(infra, save=True)
        assert status == expected and (extra["plan"] is None) == (count > 1000)
        assert (details[0].code == "PLAN_NOT_READ") == (count > 1000)
        assert extra["changes"] == {"delete": count}


def test_addresses_are_redacted(infra, monkeypatch):
    Terraform(monkeypatch, plan=(2, [_change(f'a.b["password={SECRET}"]', "delete"), _summary(0, 0, 1)]))
    assert SECRET not in _plan(infra)[2][0].where


def test_nothing_to_save_without_changes(infra, monkeypatch):
    Terraform(monkeypatch, plan=(0, [_summary()]))
    status, extra, _ = _plan(infra, save=True)
    assert status == "pass" and extra["plan"] is None


def test_environment_cannot_change_the_command(infra, monkeypatch):
    monkeypatch.setenv("TF_CLI_ARGS_plan", "-destroy")
    monkeypatch.setenv("TF_LOG", "TRACE")
    monkeypatch.setenv("TF_DATA_DIR", "altrove")
    monkeypatch.setenv("TF_VAR_x", "1")
    tf = Terraform(monkeypatch, plan=(0, [_summary()]))
    _plan(infra)
    env = {key.upper(): value for key, value in tf.calls[0][2].items()}  # su Windows sono maiuscole
    assert env["TF_CLI_ARGS_PLAN"] is None and env["TF_LOG"] is None
    assert env["TF_DATA_DIR"] is None and "TF_VAR_X" not in env


# ---------------------------------------------------------------- ambienti e produzione

def _approval(root, question, answer="approve"):
    options = [{"id": o, "label": o, "consequences": "c"} for o in ("approve", "reject")]
    message = root / "m.md"
    message.write_text("---\n" + yaml.safe_dump({"question": question, "options": options,
                                                 "recommendation": "reject"}) + "---\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, capture_output=True)
    apr = approvals.create(root, "rilascio", "action", message)
    if answer:
        approvals.record(root, apr, answer)
    return apr


def _refused(call, *args, **kw):
    with pytest.raises(AvtError) as exc:
        call(*args, **kw)
    return exc.value.code


@pytest.mark.parametrize("call", [terraform.plan, terraform.drift])
def test_production_needs_its_own_approval(infra, monkeypatch, call):
    tf = Terraform(monkeypatch, plan=(0, [_summary()]), state=(0, "a.b"))
    assert _refused(call, infra, "production") == "PLAN_NEEDS_APPROVAL"
    for question in ("deploy production: 1.2.0", f"terraform plan: staging {STAGING}", LINE + "x",
                     f"Autorizzi-{LINE}"):
        assert _refused(call, infra, "production", approval=_approval(infra, question)) == "PLAN_NEEDS_APPROVAL"
    assert _refused(call, infra, "production", approval=_approval(infra, LINE, "reject")) == "APPROVAL_NEGATIVE"
    assert _refused(call, infra, "production", approval=_approval(infra, LINE, None)) == "APPROVAL_PENDING"
    assert tf.calls == []
    assert call(infra, "production", approval=_approval(infra, f"Leggo lo stato?\n{LINE}"))[0] == "pass"


def test_production_plan_names_the_line_to_apply(infra, monkeypatch):
    Terraform(monkeypatch, plan=(2, [_change("a.b", "create"), _summary(1)]))
    saved = _plan(infra, "production", approval=_approval(infra, LINE), save=True)[1]["plan"]
    assert saved["apply_line"] == f"terraform apply: production {PRODUCTION} {saved['sha256']}"


def test_production_under_another_name(infra, monkeypatch):
    tf = Terraform(monkeypatch)
    _config(infra, {"staging": PRODUCTION})
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"
    _config(infra, environments={"staging": "https://app.example.com", "production": "https://app.example.com"})
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"
    _config(infra, environments={"staging": "https://staging.example.test"})  # produzione non dichiarata
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"
    _config(infra)
    for name in ("pre-prod", "non-prod", "altro"):
        monkeypatch.setenv("TF_WORKSPACE", name)
        with pytest.raises(AvtError) as exc:
            _plan(infra)
        assert exc.value.code == "PLAN_NEEDS_APPROVAL"
        assert f"`terraform plan: staging {STAGING} workspace {name}`" in exc.value.message
    monkeypatch.setenv("TF_WORKSPACE", "prod")
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"
    monkeypatch.delenv("TF_WORKSPACE")
    (infra / STAGING / ".terraform").mkdir()
    (infra / STAGING / ".terraform/environment").write_text("prod-eu", encoding="utf-8")
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"
    assert tf.calls == []


def test_a_name_that_does_not_say_test_is_production(infra, monkeypatch):
    envs = {"clienti": "https://clienti.example.com", "production": "https://app.example.com"}
    folders = {"clienti": STAGING, "production": PRODUCTION}
    tf = Terraform(monkeypatch)
    _config(infra, folders, environments=envs)
    assert _refused(_plan, infra, "clienti") == "PLAN_NEEDS_APPROVAL" and tf.calls == []
    _config(infra, folders, environments=envs, release={"non_production": ["clienti"]})
    Terraform(monkeypatch, plan=(2, [_change("a.b", "create"), _summary(1)]))
    assert "apply_line" not in _plan(infra, "clienti", save=True)[1]["plan"]


def test_approval_for_one_workspace_only(infra, monkeypatch):
    Terraform(monkeypatch, plan=(0, [_summary()]))
    monkeypatch.setenv("TF_WORKSPACE", "staging")  # lo stesso nome dell'ambiente
    assert _plan(infra)[0] == "pass"
    monkeypatch.setenv("TF_WORKSPACE", "eu")
    assert _refused(_plan, infra, "production", approval=_approval(infra, LINE)) == "PLAN_NEEDS_APPROVAL"
    good = _approval(infra, f"{LINE} workspace eu")
    assert _plan(infra, "production", approval=good)[0] == "pass"


def test_folders(infra, monkeypatch):
    Terraform(monkeypatch)
    assert _refused(_plan, infra, "altro") == "ARGS_INVALID"
    assert _plan(infra, "dev")[0] == "not_run"  # nessuna cartella dichiarata
    for folders, code in (({"staging": "../fuori"}, "INPUT_OUTSIDE_ROOT"), ({"staging": "assente"}, "PATH_NOT_FOUND"),
                          ({"staging": 3}, "CONFIG_INVALID"), ([1], "CONFIG_INVALID"),
                          ({"staging": STAGING, "dev": STAGING + "/."}, "CONFIG_INVALID")):
        _config(infra, folders)
        assert _refused(_plan, infra) == code, folders
    _config(infra)
    (infra / STAGING / "main.tf").unlink()
    status, _, details = _plan(infra)
    assert (status, _codes(details)) == ("not_run", ["NO_FILES"])


def _link(target, link):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def test_two_environments_on_one_folder(infra, monkeypatch):
    tf = Terraform(monkeypatch, plan=(0, [_summary()]))
    _link(infra / STAGING, infra / "alias")
    names = [STAGING, STAGING + "/.", f"infra/../{STAGING}", "alias"]
    if os.name == "nt":
        names += [STAGING + ".", STAGING + " ", STAGING.upper()]
    for name in names:
        _config(infra, {"staging": STAGING, "production": name})
        assert _refused(_plan, infra) == "CONFIG_INVALID", name
    assert tf.calls == []
    _config(infra, {"staging": STAGING, "production": "infra/ancora-assente"})
    assert _plan(infra)[0] == "pass"


# ---------------------------------------------------------------- backend

def _backend(root, folder, data):
    path = root / folder / ".terraform/terraform.tfstate"
    path.parent.mkdir(exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def _remote(kind="s3", **config):
    return {"version": 3, "backend": {"type": kind, "config": config, "hash": 1}}


def test_shared_backend_is_refused(infra, monkeypatch):
    tf = Terraform(monkeypatch, plan=(0, [_summary()]))
    _backend(infra, STAGING, _remote(bucket="stato", key="a", secret_key=SECRET, region=None))
    _backend(infra, PRODUCTION, _remote(key="a", bucket="stato", secret_key=SECRET))
    with pytest.raises(AvtError) as exc:
        _plan(infra)
    assert exc.value.code == "CONFIG_INVALID" and SECRET not in exc.value.message
    _backend(infra, STAGING, _remote("local", path=str(infra / "comune.tfstate")))
    _backend(infra, PRODUCTION, _remote("local", path="../../../comune.tfstate"))
    assert _refused(_plan, infra) == "CONFIG_INVALID"
    assert tf.calls == []
    _backend(infra, STAGING, _remote(bucket="stato", key="b"))
    _backend(infra, PRODUCTION, _remote(bucket="stato", key="a"))
    assert _plan(infra)[0] == "pass"
    for folder in (STAGING, PRODUCTION):  # stesso testo, ma ognuno il file nella propria cartella
        _backend(infra, folder, _remote("local", path=None))
    assert _plan(infra)[0] == "pass"


@pytest.mark.parametrize("data", [
    _remote(bucket="acme-prod-stato"), _remote("remote", workspaces=[{"name": "ordini-prod"}]),
    _remote("local", path="../produzione/terraform.tfstate"), "{", "[" * 100_000, "[]", {"backend": 3},
    {"backend": {"type": "s3", "config": 3}}, {"backend": {"config": {}}}, {"state_store": {"type": "x"}},
    " " * (5 * 1024 * 1024 + 1)], ids=lambda data: str(data)[:30].strip())
def test_backend_that_may_be_production(infra, monkeypatch, data):
    tf = Terraform(monkeypatch)
    _backend(infra, STAGING, data)
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL" and tf.calls == []


def test_local_state_in_the_folder_of_another_environment(infra, monkeypatch):
    Terraform(monkeypatch)
    (infra / "infra/altra").mkdir()
    _config(infra, {"staging": STAGING, "dev": "infra/altra"})
    _backend(infra, STAGING, _remote("local", path="../../altra/x/terraform.tfstate"))
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"


@pytest.mark.parametrize("config", [
    {"path": "../altra/terraform.tfstate"}, {"path": "../../../../fuori/terraform.tfstate"},
    {"workspace_dir": "../altra"}, {"path": "eu-prod/terraform.tfstate"}, {"path": "//server/x/terraform.tfstate"}])
def test_local_state_out_of_the_environment_folder(infra, monkeypatch, config):
    tf = Terraform(monkeypatch, plan=(0, [_summary()]))
    _backend(infra, STAGING, _remote("local", **config))
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL" and tf.calls == []
    _backend(infra, STAGING, _remote("local", path="stato/terraform.tfstate"))
    assert _plan(infra)[0] == "pass"


IDENTITIES = {
    "s3": {"bucket": "stato", "key": "a/terraform.tfstate"},
    "gcs": {"bucket": "stato", "prefix": "a"},
    "azurerm": {"storage_account_name": "conto", "container_name": "stato", "key": "a"},
    "http": {"address": "https://stato.example.test/a?x=1"}}


@pytest.mark.parametrize("kind", IDENTITIES)
def test_remote_identity(infra, monkeypatch, kind):
    Terraform(monkeypatch, plan=(0, [_summary()]))
    fields = IDENTITIES[kind]

    def outcome(own, other=None):
        _backend(infra, STAGING, _remote(kind, **own))
        _backend(infra, PRODUCTION, _remote(kind, **(other or {"altro": 1})))
        try:
            return _plan(infra)[0]
        except AvtError as exc:
            assert SECRET not in exc.message
            return exc.code
    assert outcome(fields, fields) == "CONFIG_INVALID"
    noise = {"encrypt": True, "profile": "x", "password": SECRET, "endpoints": [{"s3": "y"}]}
    assert outcome({**fields, **noise}, fields) == "CONFIG_INVALID"
    # il nome da produzione conta solo nei campi identificativi
    assert outcome({**fields, "secret_key": "live-prod", "username": "prod", "lock_address": "prod"}) == "pass"
    for name in fields:
        for empty in (None, "", 3):  # mai uguale, mai indovinato
            assert outcome({**fields, name: empty}, {**fields, name: empty}) == "PLAN_NEEDS_APPROVAL", name
        changed = "https://altro.example.test/a" if kind == "http" else "altro"
        assert outcome({**fields, name: changed}, fields) == "pass", name
        named = "https://stato.example.test/prod" if kind == "http" else "eu-prod"
        assert outcome({**fields, name: named}) == "PLAN_NEEDS_APPROVAL", name


def test_same_place_written_in_two_ways(infra, monkeypatch):
    tf = Terraform(monkeypatch, plan=(1, ""))
    for kind, one, two in (
            ("gcs", {"bucket": "b", "prefix": "a/.b./"}, {"bucket": "b", "prefix": "a/.b."}),
            ("http", {"address": f"https://live:{SECRET}@Stato.example.test:443/a"},
             {"address": "https://stato.example.test/a"})):
        _backend(infra, STAGING, _remote(kind, **one))
        _backend(infra, PRODUCTION, _remote(kind, **two))
        assert _refused(_plan, infra) == "CONFIG_INVALID", kind
    _backend(infra, STAGING, _remote("gcs", bucket="b", prefix="x."))  # il punto fa parte del nome
    _backend(infra, PRODUCTION, _remote("gcs", bucket="b", prefix="x"))
    assert _plan(infra)[0] == "error" and len(tf.calls) == 1  # nessun rifiuto: Terraform parte


def test_workspaces_have_their_own_state(infra, monkeypatch):
    Terraform(monkeypatch, plan=(0, [_summary()]))
    for data in (_remote(**IDENTITIES["s3"]), _remote("local", path=str(infra / STAGING / "x.tfstate"))):
        for folder, name in ((STAGING, "staging"), (PRODUCTION, "production")):
            _backend(infra, folder, data)
            (infra / folder / ".terraform/environment").write_text(name, encoding="utf-8")
        assert _plan(infra)[0] == "pass"
    monkeypatch.setenv("TF_WORKSPACE", "staging")  # vale per questo comando, non per l'altro ambiente
    assert _plan(infra)[0] == "pass"
    monkeypatch.delenv("TF_WORKSPACE")
    for folder in (STAGING, PRODUCTION):
        _backend(infra, folder, _remote(**IDENTITIES["s3"]))
        (infra / folder / ".terraform/environment").write_text("staging", encoding="utf-8")
    for env in ("staging", "production"):  # si controlla anche quando l'approvazione serve comunque
        assert _refused(_plan, infra, env) == "CONFIG_INVALID"


def _select(root, folder, raw):
    path = root / folder / ".terraform/environment"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(raw)


@pytest.mark.parametrize("raw", [
    b"staging" + b" " * 300 + b"x", b"staging\x1f", b"a b", b"staging\nprod", b"a/b", b"..", b".", b"\xff\xfe",
    b"\xef\xbb\xbfstaging", b"(x)", b"staging" + b" " * 5000, b"x" * 5000, "è".encode()], ids=lambda raw: repr(raw[:12]))
def test_unreadable_workspace(infra, monkeypatch, raw):
    tf = Terraform(monkeypatch, plan=(0, [_summary()]), state=(0, "a.b"))
    _select(infra, STAGING, raw)
    with pytest.raises(AvtError) as exc:
        _plan(infra)
    assert exc.value.code == "PLAN_NEEDS_APPROVAL" and "il workspace non è leggibile" in exc.value.message
    # nemmeno il sì basta: non si saprebbe quale stato si legge
    line = exc.value.message.rpartition("`terraform plan: ")[2].rstrip("`")
    approval = _approval(infra, f"terraform plan: {line}")
    for call in (terraform.plan, terraform.drift):
        status, _, details = call(infra, "staging", approval=approval)
        assert (status, _codes(details)) == ("error", ["TOOL_ERROR"])
    assert tf.calls == []


@pytest.mark.parametrize("raw, name", [(None, "default"), (b"", "default"), (b"staging", "staging"),
                                       (b" \tstaging\r\n", "staging")])
def test_checked_workspace_is_the_one_used(infra, monkeypatch, raw, name):
    tf = Terraform(monkeypatch, plan=(0, [_summary()]), state=(0, "a.b"),
                   validate=(0, json.dumps({"valid": True, "diagnostics": []})))
    if raw is not None:
        _select(infra, STAGING, raw)
    assert terraform.drift(infra, "staging")[0] == _plan(infra)[0] == "pass"
    assert [env["TF_WORKSPACE"] for _, _, env in tf.calls] == [name] * 3
    tf.calls.clear()
    monkeypatch.setenv("TF_WORKSPACE", "a b")  # `init` e `validate` non leggono lo stato: non lo ricevono
    assert terraform.validate(infra, "staging")[0] == "pass"
    assert [env["TF_WORKSPACE"] for _, _, env in tf.calls] == [None, None]


def test_state_that_cannot_be_compared_with_production(infra, monkeypatch):
    changes = [_change("a.b", "delete"), _summary(0, 0, 1)]
    Terraform(monkeypatch, plan=(2, changes), state=(0, "a.b"))
    codes = lambda *a, **kw: _codes(_plan(infra, *a, **kw)[2])
    warned = ["BACKEND_NOT_COMPARED", "PLAN_DESTROYS_RESOURCES"]
    assert codes() == warned[1:]  # backend locale: la cartella è già controllata
    _backend(infra, STAGING, _remote(**IDENTITIES["s3"]))
    status, _, details = _plan(infra)
    assert (status, _codes(details)) == ("pass", warned) and "production" in details[0].message
    assert details[0].severity == "warning"
    for unknown in ("{", _remote("consul", path=SECRET), _remote(bucket=SECRET)):
        _backend(infra, PRODUCTION, unknown)
        assert codes() == warned and SECRET not in str(_plan(infra)[2])
    _backend(infra, PRODUCTION, _remote(bucket="altro", key="a"))
    assert codes() == warned[1:]
    _select(infra, PRODUCTION, b"a b")
    assert codes() == warned
    _config(infra, {"staging": STAGING})  # produzione senza cartella dichiarata
    assert codes() == warned
    _config(infra, {"staging": STAGING, "dev": PRODUCTION})  # riconosciuta dalla cartella
    assert "BACKEND_NOT_COMPARED" in codes()
    _config(infra)
    _backend(infra, STAGING, _remote("consul", path="x"))  # non identificabile: approvazione, poi avviso
    assert codes(approval=_approval(infra, f"terraform plan: staging {STAGING}")) == warned
    _backend(infra, PRODUCTION, _remote(**IDENTITIES["s3"]))
    (infra / PRODUCTION / ".terraform/environment").unlink()
    assert codes("production", approval=_approval(infra, LINE)) == warned[1:]


def test_warning_does_not_hide_a_destroyed_resource(infra, monkeypatch):
    _backend(infra, STAGING, _remote(**IDENTITIES["s3"]))
    for count, expected in ((999, "pass"), (1000, "not_run")):
        Terraform(monkeypatch, plan=(2, [*(_change(f"a.b[{n}]", "delete") for n in range(count)),
                                         _summary(0, 0, count)]))
        status, _, details = _plan(infra)
        assert status == expected and "BACKEND_NOT_COMPARED" in _codes(details)


def test_environment_variables_do_not_identify_the_state(infra, monkeypatch):
    Terraform(monkeypatch)
    monkeypatch.setenv("TF_HTTP_ADDRESS", "https://stato.example.test/a")
    _backend(infra, STAGING, _remote("http", address=None))
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"


@pytest.mark.parametrize("change, reason", [
    ({"env": "production"}, "l'ambiente"), ({"folder": "infra/prod-eu"}, "la cartella"),
    ({"workspace": "altro"}, "il workspace"), ({"backend": _remote("consul", path="x")}, "il backend non è identificabile"),
    ({"backend": _remote(bucket="acme-prod", key="a")}, "il nome nel backend"),
    ({"backend": _remote("local", path="../x")}, "lo stato è fuori dalla cartella")])
def test_the_request_says_why(infra, monkeypatch, change, reason):
    Terraform(monkeypatch)
    folder = change.get("folder", STAGING)
    (infra / folder).mkdir(exist_ok=True)
    _config(infra, {"staging": folder, "production": "infra/neutra"})
    (infra / "infra/neutra").mkdir()
    (infra / "infra/neutra/main.tf").write_text("", encoding="utf-8")
    (infra / folder / "main.tf").write_text("", encoding="utf-8")
    if "workspace" in change:
        monkeypatch.setenv("TF_WORKSPACE", change["workspace"])
    if "backend" in change:
        _backend(infra, folder, change["backend"])
    with pytest.raises(AvtError) as exc:
        _plan(infra, change.get("env", "staging"))
    motive = exc.value.message.partition("Motivo: ")[2].partition(". ")[0]
    assert motive.startswith(reason) and ";" not in motive and "acme" not in motive


def test_linked_local_state(infra, monkeypatch):
    Terraform(monkeypatch, plan=(0, [_summary()]))
    (infra / "fuori").mkdir()
    _link(infra / "fuori", infra / STAGING / "stato")
    _backend(infra, STAGING, _remote("local", path="stato/terraform.tfstate"))
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"
    (infra / STAGING / ".terraform/terraform.tfstate").unlink()  # backend predefinito, mai inizializzato
    assert _plan(infra)[0] == "pass"
    (infra / STAGING / "terraform.tfstate.d").mkdir()
    _link(infra / "fuori", infra / STAGING / "terraform.tfstate.d/staging")
    monkeypatch.setenv("TF_WORKSPACE", "staging")
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"


def test_production_nested_in_another_environment(infra, monkeypatch):
    Terraform(monkeypatch)
    (infra / STAGING / "clienti").mkdir()
    _config(infra, {"staging": STAGING, "dev": STAGING + "/clienti"})
    _backend(infra, STAGING, _remote("local", path="clienti/terraform.tfstate"))
    assert _refused(_plan, infra) == "PLAN_NEEDS_APPROVAL"


def test_backend_values_never_come_out(infra, monkeypatch):
    Terraform(monkeypatch)
    _backend(infra, STAGING, _remote(bucket="prod", access_key=SECRET))
    with pytest.raises(AvtError) as exc:
        _plan(infra)
    assert exc.value.code == "PLAN_NEEDS_APPROVAL" and SECRET not in exc.value.message


def test_linked_folder_is_refused(infra, monkeypatch):
    Terraform(monkeypatch)
    _link(infra / PRODUCTION, infra / "collegata")
    _config(infra, {"staging": "collegata"})
    assert _refused(_plan, infra) == "INPUT_UNREADABLE"


# ---------------------------------------------------------------- deriva

@pytest.mark.parametrize("answer, status, codes", [
    ((0, [_summary()]), "pass", []),
    ((0, [_change("a.b", "move", "resource_drift"), _summary()]), "pass", []),
    ((2, [_change("a.b", "update", "resource_drift"), _change("a.c", "delete", "resource_drift"), _summary()]),
     "fail", ["DRIFT_DETECTED"] * 2),
    ((2, [_summary()]), "fail", ["DRIFT_DETECTED"]),
    ((0, [_change("a.b", "update", "resource_drift"), _summary()]), "fail", ["DRIFT_DETECTED"]),
    ((1, [_error("No valid credential sources found")]), "error", ["TOOL_ERROR"]),
    ((1, [_error("Required plugins are not installed")]), "not_run", ["PROVIDER_UNAVAILABLE"]),
    ((0, ""), "not_run", ["PLAN_NOT_READ"]),
])
def test_drift_exit_codes(infra, monkeypatch, answer, status, codes):
    tf = Terraform(monkeypatch, plan=answer, state=(0, "a.b\na.c"))
    got, extra, details = terraform.drift(infra, "staging")
    assert (got, _codes(details)) == (status, codes) and extra["resources"] == 2
    assert "-refresh-only" in tf.calls[-1][0] and "-detailed-exitcode" in tf.calls[-1][0]


@pytest.mark.parametrize("answer, status, code", [
    ((0, ""), "not_run", "STATE_EMPTY"),
    ((0, 'data.aws_x.a\nmodule.m["a.b"].data.aws_x.b'), "not_run", "STATE_EMPTY"),
    (({"returncode": 1, "stderr": "No state file was found!"}, ""), "not_run", "STATE_EMPTY"),
    (({"returncode": 1, "stderr": "Error: Backend initialization\nrequired, please run"}, ""), "not_run",
     "PROVIDER_UNAVAILABLE"),
    (({"returncode": 1, "stderr": f"Error: boh password={SECRET}"}, ""), "error", "TOOL_ERROR"),
])
def test_empty_state_is_not_absence_of_drift(infra, monkeypatch, answer, status, code):
    tf = Terraform(monkeypatch, state=answer)
    got, _, details = terraform.drift(infra, "staging")
    assert (got, _codes(details)) == (status, [code]) and len(tf.calls) == 1
    assert SECRET not in details[0].message


# ---------------------------------------------------------------- validate

def _validate(root, **kw):
    return terraform.validate(root, "production", **kw)  # non legge lo stato: nessuna approvazione


def test_validate(infra, monkeypatch):
    good = json.dumps({"valid": True, "diagnostics": [{"severity": "warning", "summary": "Vecchio"}]})
    tf = Terraform(monkeypatch, validate=(0, good))
    status, _, details = _validate(infra)
    assert (status, _codes(details)) == ("pass", ["TOOL_WARNINGS"])
    argv, _, env = tf.calls[0]
    assert "-backend=false" in argv and "-lockfile=readonly" in argv
    assert any(a.startswith("-plugin-dir=") for a in argv) and env["GIT_ALLOW_PROTOCOL"] == "file"
    assert env["HTTPS_PROXY"].startswith("http://127.0.0.1:") and env["NO_PROXY"] is env["no_proxy"] is None
    assert not Path(env["TF_DATA_DIR"]).is_relative_to(infra)
    tf = Terraform(monkeypatch, validate=(0, good))
    _validate(infra, allow_download=True)
    argv, _, env = tf.calls[0]
    assert not any(a.startswith("-plugin-dir=") for a in argv) and "HTTPS_PROXY" not in env


def test_validate_errors(infra, monkeypatch):
    bad = json.dumps({"valid": False, "diagnostics": [{
        "severity": "error", "summary": "Unsupported argument", "range": {
            "filename": "../../moduli/a/main.tf", "start": {"line": 4}}, "snippet": {"code": SECRET}}]})
    for init in ((0, ""), ({"returncode": 1, "stderr": "Error: Terraform encountered problems"}, "")):
        Terraform(monkeypatch, init=init, validate=(1, bad))
        status, _, details = _validate(infra)
        assert (status, _codes(details)) == ("fail", ["VALIDATE_ERROR"])
        assert details[0].where == "infra/moduli/a/main.tf:4" and SECRET not in str(details)


@pytest.mark.parametrize("text", [
    "Error: Failed to query available provider\npackages", "Error: Failed to download module",
    "Error: Error accessing remote module registry", "Error: Failed to install provider",
    "Error: Provider dependency changes detected"])
def test_provider_that_cannot_be_downloaded(infra, monkeypatch, text):
    tf = Terraform(monkeypatch, init=({"returncode": 1, "stderr": text}, ""))
    status, _, details = _validate(infra)
    assert (status, _codes(details)) == ("not_run", ["PROVIDER_UNAVAILABLE"]) and len(tf.calls) == 1


@pytest.mark.parametrize("init, answer", [
    ((1, ""), (0, '{"valid": true, "diagnostics": []}')), ((0, ""), (0, "")), ((0, ""), (0, "[]")),
    ((0, ""), (1, '{"valid": true, "diagnostics": []}')), ((0, ""), (0, '{"valid": 1}')),
    ((0, ""), (1, '{"valid": false, "diagnostics": []}'))])
def test_unreadable_validation(infra, monkeypatch, init, answer):
    Terraform(monkeypatch, init=init, validate=answer)
    status, _, details = _validate(infra)
    assert (status, _codes(details)) == ("error", ["TOOL_ERROR"])


STATE_ERRORS = [
    f"error loading state: Failed to get state: GET http://stato.example.test/{SECRET} giving up after 1 attempt(s)",
    f'Error refreshing state: Get "https://x.test/{SECRET}": dial tcp', f'Failed to read state "{SECRET}"',
    f"Invalid backend: {SECRET}"]


@pytest.mark.parametrize("title", STATE_ERRORS)
def test_state_errors_have_a_fixed_message(infra, monkeypatch, title):
    Terraform(monkeypatch, plan=(1, [_error(title)]), init=({"returncode": 1, "stderr": f"Error: {title}"}, ""),
              state=({"returncode": 1, "stderr": f"Error: {title}"}, ""))
    for status, _, details in (_plan(infra), _validate(infra), terraform.drift(infra, "staging")):
        assert (status, _codes(details)) == ("error", ["TOOL_ERROR"])
        assert SECRET not in details[0].message and "stato non letto" in details[0].message
    for text in (f"Failed to load state: {title}", ""):  # `state list` non scrive `Error:`
        Terraform(monkeypatch, state=({"returncode": 1, "stderr": text}, ""))
        message = terraform.drift(infra, "staging")[2][0].message
        assert "stato non letto" in message and "senza titolo" not in message and SECRET not in message


def test_addresses_in_titles_are_hidden(infra, monkeypatch):
    Terraform(monkeypatch, plan=(1, [_error(f"Get https://api.test/{SECRET}?a=1 failed, s3://{SECRET}/x")]))
    message = _plan(infra)[2][0].message
    assert SECRET not in message and message.count("<indirizzo>") == 2 and "failed" in message


def test_source_lines_never_come_out(infra, monkeypatch):
    source = (f'╷\n│ Error: Missing newline\n│ after argument\n│ \n│   on main.tf line 1:\n│    1: input = "{SECRET}" oops\n'
              '│    2: input = "module not found" oops\n')
    Terraform(monkeypatch, init=({"returncode": 1, "stderr": source}, ""))
    status, _, details = _validate(infra)
    assert (status, _codes(details)) == ("error", ["TOOL_ERROR"])
    assert SECRET not in details[0].message and "Missing newline after argument" in details[0].message
    for text in (source, f'│    1: input = "{SECRET}"'):  # anche senza un titolo riconoscibile
        Terraform(monkeypatch, state=({"returncode": 1, "stderr": text}, ""))
        status, _, details = terraform.drift(infra, "staging")
        assert (status, _codes(details)) == ("error", ["TOOL_ERROR"]) and SECRET not in details[0].message


# ---------------------------------------------------------------- terraform vero, senza rete

live = pytest.mark.skipif(tools.which("terraform") is None, reason="terraform non installato")
MAIN = f"""
variable "pw" {{
  sensitive = true
  default   = "{SECRET}"
}}
resource "terraform_data" "same" {{ input = var.pw }}
resource "terraform_data" "repl" {{
  input            = "a"
  triggers_replace = "v2"
}}
output "o" {{ value = "{SECRET}" }}
"""


def _state(*names):
    def text(value):
        return None if value is None else {"value": value, "type": "string"}
    return json.dumps({"version": 4, "terraform_version": "1.9.0", "serial": 1, "outputs": {}, "check_results": None,
                       "lineage": "11111111-1111-1111-1111-111111111111", "resources": [{
                           "mode": "managed", "type": "terraform_data", "name": name,
                           "provider": 'provider["terraform.io/builtin/terraform"]', "instances": [{
                               "schema_version": 0, "attributes": {
                                   "id": name, "input": text(SECRET if name != "repl" else "a"),
                                   "output": text(SECRET if name != "repl" else "a"),
                                   "triggers_replace": text("v1" if name == "repl" else None)}}]}
                           for name in names]})


@live
def test_live_plan_drift_and_validate(infra, run_script):
    folder = infra / STAGING
    (folder / "main.tf").write_text(MAIN, encoding="utf-8")
    before = {p.name for p in folder.iterdir()}
    root, base = ("--root", str(infra)), ("--env", "staging")
    code, out = run_script(SKILL + "terraform-run.py", *root, "validate", *base)
    assert (code, out["status"]) == (0, "pass"), out
    code, out = run_script(SKILL + "drift.py", *root, *base)
    assert code == 3 and out["details"][0]["code"] == "STATE_EMPTY"
    (folder / "terraform.tfstate").write_text(_state("same", "repl", "gone"), encoding="utf-8")
    code, out = run_script(SKILL + "drift.py", *root, *base)
    assert (code, out["resources"]) == (0, 3), out
    code, out = run_script(SKILL + "terraform-run.py", *root, "plan", *base, "--save")
    assert code == 0 and SECRET not in json.dumps(out), out
    assert {d["where"]: d["code"] for d in out["details"]} == {
        "terraform_data.gone": "PLAN_DESTROYS_RESOURCES", "terraform_data.repl": "PLAN_DESTROYS_RESOURCES"}
    assert (infra / out["plan"]["path"]).is_file()
    assert {p.name for p in folder.iterdir()} == before | {"terraform.tfstate"}


@live
def test_live_errors(infra, run_script):
    folder = infra / STAGING
    root, base = ("--root", str(infra)), ("--env", "staging")
    (folder / "main.tf").write_text('resource "terraform_data" "x" {\n  inputt = 3\n}\n', encoding="utf-8")
    code, out = run_script(SKILL + "terraform-run.py", *root, "validate", *base)
    assert code == 1 and out["details"][0]["where"] == f"{STAGING}/main.tf:2"
    (folder / "main.tf").write_text('resource "random_id" "x" {\n  byte_length = 3\n}\n', encoding="utf-8")
    for command in ("validate", "plan"):
        code, out = run_script(SKILL + "terraform-run.py", *root, command, *base)
        assert code == 3 and out["details"][0]["code"] == "PROVIDER_UNAVAILABLE", out


@live
def test_live_backend_in_another_environment(infra, run_script):
    (infra / STAGING / "main.tf").write_text(
        'terraform {\n  backend "local" {\n    path = "../produzione/terraform.tfstate"\n  }\n}\n', encoding="utf-8")
    (infra / PRODUCTION / "terraform.tfstate").write_text(_state("db"), encoding="utf-8")
    subprocess.run([tools.which("terraform"), "init", "-input=false"], cwd=infra / STAGING, check=True,
                   capture_output=True, env={**os.environ, "CHECKPOINT_DISABLE": "1"})
    code, out = run_script(SKILL + "terraform-run.py", "--root", str(infra), "plan", "--env", "staging")
    assert code == 1 and out["details"][0]["code"] == "PLAN_NEEDS_APPROVAL"


@live
def test_live_syntax_error_does_not_show_the_source(infra, run_script):
    (infra / STAGING / "main.tf").write_text(
        f'resource "terraform_data" "x" {{\n  input = "{SECRET} module not found" oops\n}}\n', encoding="utf-8")
    for script, command in (("terraform-run.py", ["validate"]), ("terraform-run.py", ["plan"]), ("drift.py", [])):
        code, out = run_script(SKILL + script, "--root", str(infra), *command, "--env", "staging")
        assert code in (1, 2) and SECRET not in json.dumps(out), out


@live
def test_live_http_backend(infra, run_script, monkeypatch):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass
    seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    script = (SKILL + "drift.py", "--root", str(infra), "--env", "staging")
    try:
        monkeypatch.setenv("TF_HTTP_ADDRESS", address + "/variabile")
        for saved in (f'    address = "{address}/{SECRET}"\n    retry_max = 0\n', ""):
            (infra / STAGING / "main.tf").write_text(
                f'terraform {{\n  backend "http" {{\n{saved}  }}\n}}\n', encoding="utf-8")
            subprocess.run([tools.which("terraform"), "init", "-input=false", "-reconfigure"], cwd=infra / STAGING,
                           check=True, capture_output=True, env={**os.environ, "CHECKPOINT_DISABLE": "1"})
            seen.clear()
            out = run_script(*script)[1]
            if saved:  # la variabile non scavalca il valore salvato
                assert out["details"][-1]["code"] == "STATE_EMPTY" and set(seen) == {"/" + SECRET}
            else:  # il valore viene solo dalla variabile: nel file salvato non c'è
                assert out["details"][-1]["code"] == "PLAN_NEEDS_APPROVAL" and seen == []
        (infra / STAGING / "main.tf").write_text(
            f'terraform {{\n  backend "http" {{\n    address = "{address}/{SECRET}"\n    retry_max = 0\n  }}\n}}\n',
            encoding="utf-8")
        subprocess.run([tools.which("terraform"), "init", "-input=false", "-reconfigure"], cwd=infra / STAGING,
                       check=True, capture_output=True, env={**os.environ, "CHECKPOINT_DISABLE": "1"})
    finally:
        server.shutdown()
        server.server_close()
    code, out = run_script(*script)  # ora irraggiungibile
    assert code == 2 and "stato non letto" in out["details"][-1]["message"] and SECRET not in json.dumps(out)
    code, out = run_script(SKILL + "terraform-run.py", "--root", str(infra), "plan", "--env", "staging")
    assert code == 2 and "stato non letto" in out["details"][-1]["message"] and SECRET not in json.dumps(out)


@live
def test_live_workspace(infra, run_script):
    folder, root = infra / STAGING, ("--root", str(infra))
    (folder / "main.tf").write_text('resource "terraform_data" "same" {}\n', encoding="utf-8")
    (folder / "terraform.tfstate.d/staging").mkdir(parents=True)
    (folder / "terraform.tfstate.d/staging/terraform.tfstate").write_text(_state("same", "gone"), encoding="utf-8")
    code, out = run_script(SKILL + "drift.py", *root, "--env", "staging")
    assert code == 3 and out["workspace"] == "default"
    _select(infra, STAGING, b"staging\n")
    code, out = run_script(SKILL + "drift.py", *root, "--env", "staging")
    assert (code, out["resources"], out["workspace"]) == (0, 2, "staging"), out
    code, out = run_script(SKILL + "terraform-run.py", *root, "plan", "--env", "staging")
    assert code == 0 and [d["where"] for d in out["details"]] == ["terraform_data.gone"], out
    code, out = run_script(SKILL + "terraform-run.py", *root, "validate", "--env", "staging")
    assert code == 0, out
