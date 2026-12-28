"""Registro dei rilasci, esiti dei controlli e checklist (piano 2D, P1, P2, P6)."""
import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from avt import approvals, clock, flows, releases
from avt.errors import AvtError
from avt.paths import area_path

CHECKLIST = "skills/release-gate/scripts/release-checklist.py"
RECORD = "skills/release-gate/scripts/release-record.py"
IMAGE = "registry.example.test/app@sha256:" + "a" * 64
WEB = "registry.example.test/web:1.4.0@sha256:" + "b" * 64
YES = "Pubblico?\ndeploy production: 1.4.0 <A>"  # <A>: l'impronta di IMAGE
TOOLS = {"sbom": "syft", "sbom-scan": "osv-scanner", "signature": "cosign", "smoke": "health-check",
         "rollback": "rollback-plan-check", "restore-drill": "restore-drill"}
CONFIG = """schema_version: 1
environments:
  dev: "http://localhost:8000"
  staging: "https://staging.example.test"
  production: "https://app.example.com"
"""
SIGNER = {"identity": "https://github.com/acme/app/.github/workflows/release.yml@refs/tags/v1.4.0",
          "issuer": "https://token.actions.githubusercontent.com"}
LINUX = "linux/amd64"
RELEASE = f"""release:
  platforms: [{LINUX}]
  signer: {json.dumps(SIGNER)}
"""


@pytest.fixture
def project(project_root):
    subprocess.run(["git", "init", "-q", str(project_root)], check=True)
    (area_path(project_root, "config", create=True) / "project.yaml").write_text(CONFIG + RELEASE, encoding="utf-8")
    flow(project_root)
    return project_root


def flow(root, at="2026-10-16T08:00:00+02:00"):
    """Un flusso registrato: senza, nessun sì apre la produzione."""
    (area_path(root, "stato", create=True) / "flusso.json").write_text(json.dumps({"recorded": at}), encoding="utf-8")


def ask(root, question, answer="approve", kind="action", phase="rilascio"):
    message = root / "messaggio.md"
    body = "".join(f"  {line}\n" for line in question.replace("<A>", "sha256:" + "a" * 64).split("\n"))
    message.write_text("---\nquestion: |\n" + body + "options:\n"
                       "  - {id: approve, label: Sì, consequences: Si rilascia}\n"
                       "  - {id: solo-staging, label: Solo staging, consequences: Si aspetta}\n"
                       "  - {id: reject, label: No, consequences: Si ferma}\n"
                       "recommendation: approve\n---\nTesto\n", encoding="utf-8")
    apr = approvals.create(root, phase, kind, message)
    if answer:
        approvals.record(root, apr, answer)
    return apr


def code(call, *args, **kwargs):
    with pytest.raises(AvtError) as err:
        call(*args, **kwargs)
    return err.value.code


def outcomes(root, version="1.4.0", artifact=IMAGE, status="pass", names=tuple(releases.OUTCOMES),
             platforms=(LINUX,)):
    for name in names:
        image = name in releases.PER_PLATFORM and "@sha256:" in artifact
        for platform in platforms if image else [None]:
            releases.write_outcome(root, name, TOOLS[name], version, artifact, status, platform=platform,
                                   signer=SIGNER if name == "signature" else None)


def codes(details):
    return [d.code for d in details]


def start(root, env="production", version="1.4.0", artifacts=(IMAGE,), approval=None):
    details, extra = releases.start(root, env, version, list(artifacts), approval)
    assert ("release" in extra) == (not details)
    return codes(details)


def check(root, env="production", version="1.4.0", artifacts=(IMAGE,), approval=None):
    return codes(releases.checklist(root, env, version, list(artifacts), approval)[0])


def staged(root, version="1.4.0", artifacts=(IMAGE,), result="ok"):
    """Tutti gli esiti e il rilascio concluso in staging: in produzione manca solo il sì."""
    for artifact in artifacts:
        outcomes(root, version, artifact)
    assert start(root, "staging", version, artifacts) == []
    if result:
        releases.finish(root, result, "staging")


def settings(root, environments, extra=RELEASE):
    (area_path(root, "config", create=True) / "project.yaml").write_text(
        f"schema_version: 1\nenvironments: {environments}\n{extra}", encoding="utf-8")


# ---------------------------------------------------------------- esiti

def test_outcome_round_trip(project):
    path = releases.write_outcome(project, "signature", "cosign", "1.4.0", IMAGE, "pass")
    assert path == project / f".team-memory/stato/rilascio/signature/{'a' * 32}.json"
    expected = {"tool": "cosign", "version": "1.4.0", "artifact": IMAGE, "status": "pass",
                "at": "2026-10-17T10:00:00+02:00", "digest": "a" * 64}
    assert (releases.read_outcome(project, "signature") == releases.read_outcome(project, "signature", IMAGE)
            == expected)
    assert releases.read_outcome(project, "smoke") is None
    assert releases.read_outcome(project, "signature", WEB) is None


@pytest.mark.parametrize("name,tool,version,artifact,status", [
    ("../x", "t", "1", IMAGE, "pass"), ("nul", "t", "1", IMAGE, "pass"), ("a", "T x", "1", IMAGE, "pass"),
    ("a", "t", "1 0", IMAGE, "pass"), ("a", "t", "1\n", IMAGE, "pass"), ("a", "t", "", IMAGE, "pass"),
    ("a", "t", "1", " ", "pass"), ("a", "t", "1", "x\ny", "pass"), ("a", "t", "1", IMAGE, "ok"),
    ("a", "t", 1.4, IMAGE, "pass"), ("a", "t", "1", None, "pass")])
def test_outcome_refuses_bad_values(project, name, tool, version, artifact, status):
    assert code(releases.write_outcome, project, name, tool, version, artifact, status) == "ARGS_INVALID"


@pytest.mark.parametrize("text", [
    "", "{", "[]", "{}", "[" * 100_000, "\udcff",
    '{"tool":"t","version":"1","artifact":"a","status":"ok","at":"2026-10-17T10:00:00Z","digest":"D"}',
    '{"tool":"t","version":"1","artifact":"a","status":"pass","at":"2026-10-17","digest":"D"}',
    '{"tool":"t","version":"1","artifact":"a","status":"pass","at":"2026-10-17T10:00:00Z","digest":"b"}',
    '{"tool":"t","version":"1","artifact":"a","status":"pass","at":"2026-10-17T10:00:00Z","digest":"E"}'],
    ids=["vuoto", "aperto", "lista", "mappa", "annidato", "byte", "stato", "data", "impronta", "coda"])
def test_corrupt_outcome_is_never_absent(project, text):
    path = releases.write_outcome(project, "signature", "cosign", "1.4.0", IMAGE, "pass")
    path.write_bytes(text.replace('"D"', f'"{"a" * 64}"').replace(
        '"E"', f'"{"a" * 32 + "b" * 32}"').encode("utf-8", "surrogateescape"))
    assert code(releases.read_outcome, project, "signature", IMAGE) == "STATE_CORRUPT"
    if '"E"' not in text:
        assert code(releases.read_outcome, project, "signature") == "STATE_CORRUPT"


def test_an_outcome_that_cannot_be_written(project, monkeypatch):
    outcomes(project)

    def full(path, text):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(releases, "atomic_write_text", full)
    for status in ("pass", "fail"):
        with pytest.raises(AvtError) as err:
            releases.write_outcome(project, "signature", "cosign", "1.4.0", IMAGE, status)
        assert (err.value.code, err.value.status) == ("STATE_WRITE_FAILED", "error")
        assert "stato/rilascio/signature" in err.value.message
    assert check(project, "staging") == ["SIGNATURE_INVALID"]  # l'esito vecchio non resta valido


def test_every_artifact_gets_its_outcome(project, monkeypatch):
    built = project / "app.tar.gz"
    built.write_bytes(b"x")
    items = releases.identify(project, [IMAGE, WEB, "app.tar.gz"])
    outcomes(project)
    outcomes(project, artifact=WEB, status="fail", names=["smoke"])
    real = releases.atomic_write_text

    def broken(path, text):
        if IMAGE in text:
            raise OSError(28, "No space left on device")
        real(path, text)
    monkeypatch.setattr(releases, "atomic_write_text", broken)
    built.write_bytes(b"y")  # cambiato durante il controllo: ciò che c'è ora non l'ha controllato nessuno
    with pytest.raises(AvtError) as err:
        releases.write_outcomes(project, "smoke", "1.4.0", items, "pass")
    assert err.value.code == "STATE_WRITE_FAILED"
    assert releases.read_outcome(project, "smoke", IMAGE) is None
    assert releases.read_outcome(project, "smoke", WEB)["status"] == "pass"
    assert releases.read_outcome(project, "smoke", "app.tar.gz")["status"] == "error"


def test_a_deep_project_folder(tmp_path):
    root = tmp_path
    while len(str(root)) < 125:
        root = root / "cartella"[:max(1, 124 - len(str(root)))]
    root.mkdir(parents=True)
    path = releases.write_outcome(root, "restore-drill", "restore-drill", "1.4.0", "copia", "pass")
    assert path.is_file() and releases.read_outcome(root, "restore-drill")["status"] == "pass"


def test_huge_outcome(project):
    path = releases.write_outcome(project, "signature", "cosign", "1.4.0", IMAGE, "pass")
    path.write_bytes(b" " * (6 * 1024 * 1024))
    assert code(releases.read_outcome, project, "signature") == "STATE_CORRUPT"


def test_a_link_in_the_state_folder_is_refused(project, tmp_path):
    outside = tmp_path / "fuori"
    outside.mkdir()
    link = project / ".team-memory/stato/rilascio"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if done.returncode:
            pytest.skip("collegamenti non disponibili")
    assert code(releases.write_outcome, project, "signature", "cosign", "1.4.0", IMAGE, "pass") == "STATE_CORRUPT"
    assert list(outside.iterdir()) == []


def test_the_content_is_the_identity(project, monkeypatch):
    built = project / "dist/app.tar.gz"
    built.parent.mkdir()
    built.write_bytes(b"x")
    outcomes(project, artifact="dist/app.tar.gz")
    # stesso contenuto: né un'altra scrittura del percorso né la data contano
    for same in ("dist/app.tar.gz", "./dist/app.tar.gz", str(built), "dist/../dist/app.tar.gz"):
        assert check(project, "staging", artifacts=[same]) == [], same
    if os.name == "nt":
        assert check(project, "staging", artifacts=["dist\\app.tar.gz"]) == []
    monkeypatch.setenv("AVT_NOW", "2026-10-17T14:00:00+02:00")
    os.utime(built, (1792234800, 1792234800))  # 13:00, dopo i controlli
    assert check(project, "staging", artifacts=["dist/app.tar.gz"]) == []
    # contenuto diverso con la data di prima
    built.write_bytes(b"y")
    os.utime(built, (1700000000, 1700000000))
    assert check(project, "staging", artifacts=["dist/app.tar.gz"]) == [
        "SBOM_MISSING", "SBOM_SCAN_MISSING", "SIGNATURE_INVALID"]


def test_outcomes_of_several_artifacts_live_together(project):
    outcomes(project)
    assert check(project, "staging", artifacts=[IMAGE, WEB]) == [
        "SBOM_MISSING", "SBOM_SCAN_MISSING", "SIGNATURE_INVALID"]
    outcomes(project, artifact=WEB)
    assert check(project, "staging", artifacts=[IMAGE, WEB]) == []
    outcomes(project, artifact=WEB, status="fail", names=["signature"])
    details = releases.checklist(project, "staging", "1.4.0", [IMAGE, WEB])[0]
    assert [(d.code, d.where) for d in details] == [("SIGNATURE_INVALID", WEB)]


def test_the_last_outcome_counts_whatever_the_artifact(project, monkeypatch):
    outcomes(project, artifact="copia-1", names=[releases.RESTORE])
    outcomes(project, artifact="copia-2", status="fail", names=[releases.RESTORE])
    assert releases.read_outcome(project, releases.RESTORE)["status"] == "fail"  # stesso secondo
    monkeypatch.setenv("AVT_NOW", "2026-10-17T11:00:00+02:00")
    outcomes(project, artifact="copia-1", names=[releases.RESTORE])
    assert releases.read_outcome(project, releases.RESTORE)["artifact"] == "copia-1"


def test_a_missing_artifact_never_hides_the_real_error(project):
    outcomes(project, artifact="sparito.tar.gz", status="error", names=["sbom"])
    assert code(outcomes, project, artifact="sparito.tar.gz", names=["sbom"]) == "INPUT_NOT_FOUND"


# ---------------------------------------------------------------- ambienti di produzione

@pytest.mark.parametrize("name", [
    "esercizio", "produzione", "main", "public", "release", "online", "clienti", "eu-west", "PROD", "go-live",
    "live", "prodotto-demo", "staging-prod", "dev-live", "testimonials", "locale", "devops"])
def test_in_doubt_it_is_production(project, name):
    settings(project, f'{{staging: "https://s.example.test", {name}: "https://x.example.test"}}')
    outcomes(project)
    assert "PROD_APPROVAL_MISSING" in start(project, name)


@pytest.mark.parametrize("name", [
    "dev", "dev2", "Development", "test", "qa-3", "staging", "stage_eu", "collaudo", "preview/12", "preprod",
    "pre-prod", "pre-prod-eu", "local"])
def test_the_closed_list_of_test_environments(project, name):
    settings(project, f'{{"{name}": "https://s.example.test", production: "https://app.example.com"}}')
    outcomes(project)
    assert start(project, name) == []


def test_declared_non_production(project):
    envs = '{prodotto-demo: "https://d.example.test", production: "https://app.example.com"}'
    settings(project, envs, RELEASE + "  non_production: [prodotto-demo]\n")
    outcomes(project)
    assert start(project, "prodotto-demo") == []
    # stesso host della produzione: la dichiarazione non basta
    settings(project, '{demo: "https://APP.example.com:443/x", production: "https://app.example.com"}',
             RELEASE + "  non_production: [demo]\n")
    assert "PROD_APPROVAL_MISSING" in start(project, "demo")
    for bad in ("release: {non_production: [production]}", "release: {non_production: [prod-eu]}",
                "release: {non_production: demo}", "release: {non_production: [1]}", "release: demo"):
        settings(project, envs, bad + "\n")
        assert code(start, project, "production") == "CONFIG_INVALID", bad


def test_an_alias_of_production_is_production(project):
    settings(project, '{staging: "https://APP.example.com:443/x", production: "https://app.example.com"}')
    outcomes(project)
    assert "PROD_APPROVAL_MISSING" in start(project, "staging")
    assert code(start, project, "https://app.example.com") == "ARGS_INVALID"
    settings(project, '{staging: "https://utente@x.example.com", production: "https://app.example.com"}')
    assert code(start, project, "staging") == "TARGET_NOT_ALLOWED"


@pytest.mark.parametrize("value,expected", [
    ("null", []), ('""', []), ("{url: x}", "TARGET_NOT_ALLOWED"), ("[x]", "TARGET_NOT_ALLOWED")])
def test_undeclared_production_does_not_stop_staging(project, value, expected):
    settings(project, f'{{staging: "https://s.example.test", production: {value}}}')
    outcomes(project)
    assert (code(start, project, "staging") if expected else start(project, "staging")) == expected


def test_more_productions_name_the_environment_in_the_line(project):
    settings(project, '{staging: "https://s.example.test", prod-eu: "https://eu.example.com", '
                      'prod-us: "https://us.example.com"}')
    staged(project)
    generic = ask(project, YES)
    assert start(project, "prod-eu", approval=generic) == ["PROD_APPROVAL_MISSING"]
    europe = ask(project, "Pubblico?\ndeploy production: 1.4.0 prod-eu <A>")
    assert start(project, "prod-us", approval=europe) == ["PROD_APPROVAL_MISSING"]
    assert start(project, "prod-eu", approval=europe) == []


# ---------------------------------------------------------------- il sì

@pytest.mark.parametrize("question,kind,answer,expected", [
    (YES, "action", "approve", None),
    (YES, "approval", "approve", None),
    ("Pubblico?\ndeploy production: 1.4.1 <A>", "action", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico?\ndeploy production: 1.4.0-rc1 <A>", "approval", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico?\ndeploy production: 1.4.0 staging <A>", "approval", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico-deploy production: 1.4.0 <A>", "action", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico?\nDeploy production: 1.4.0 <A>", "action", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico?\ndeploy staging: 1.4.0", "action", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico?\ngit push: h/a/b ramo", "action", "approve", "APPROVAL_MISMATCH"),
    ("Approvi il rilascio?", "approval", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico?\ndeploy production: 1.4.0", "action", "approve", "APPROVAL_MISMATCH"),  # senza impronta
    ("Pubblico?\ndeploy production: 1.4.0 sha256:" + "b" * 64, "action", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico?\ndeploy production: 1.4.0 sha256:" + "a" * 63, "action", "approve", "APPROVAL_MISMATCH"),
    ("Pubblico?\ndeploy production: 1.4.0 sha256:" + "A" * 64, "action", "approve", "APPROVAL_MISMATCH"),
    (YES, "action", "solo-staging", "APPROVAL_NEGATIVE"),
    (YES, "approval", "reject", "APPROVAL_NEGATIVE"),
    (YES, "action", None, "APPROVAL_PENDING"),
    (YES, "notification", None, "APPROVAL_NOT_FOUND")])
def test_only_the_exact_yes_opens_production(project, question, kind, answer, expected):
    staged(project)
    apr = ask(project, question, answer, kind)
    details, extra = releases.start(project, "production", "1.4.0", [IMAGE], apr)
    if expected is None:
        assert details == [] and extra["release"]["approval"] == apr
        return
    assert codes(details) == ["PROD_APPROVAL_MISSING"] and details[0].message.startswith(expected)
    assert details[0].severity == "error"
    assert releases.production_releases(project) == []


def test_production_needs_an_approval(project):
    staged(project)
    assert start(project) == start(project, approval="APR-0099") == ["PROD_APPROVAL_MISSING"]


@pytest.mark.parametrize("question,answer,kind,stops", [
    ("Pubblico?\ndeploy production: 1.5.0 <A>", "reject", "action", True),
    ("Pubblico?\nDeploy Production: 1.5.0 <A>", "reject", "action", True),
    ("Pubblico?\ndeploy production: 1.5.0 <A>", None, "action", True),
    ("Approvi il rilascio?", "reject", "approval", True),
    ("Pubblico?\ndeploy production: 1.5.0 <A>", "approve", "action", False),
    ("Scansione?\nzap full: https://s.example.test", "reject", "action", False)])
def test_a_later_refusal_cancels_the_yes(project, question, answer, kind, stops):
    staged(project)
    apr = ask(project, YES)
    ask(project, question, answer, kind)
    expected = ["PROD_APPROVAL_MISSING"] if stops else []
    assert check(project, approval=apr) == start(project, approval=apr) == expected


def test_a_yes_of_an_older_flow_does_not_count(project, monkeypatch):
    staged(project)
    apr = ask(project, YES)
    monkeypatch.setattr(flows, "run_start", lambda root: clock.parse_iso("2026-10-17T10:00:01+02:00"))
    details = releases.start(project, "production", "1.4.0", [IMAGE], apr)[0]
    assert codes(details) == ["PROD_APPROVAL_MISSING"] and "flusso precedente" in details[0].message
    monkeypatch.setattr(flows, "run_start", lambda root: clock.parse_iso("2026-10-17T10:00:00+02:00"))
    assert start(project, approval=apr) == []


def test_without_a_flow_no_yes_opens_production(project):
    staged(project)
    apr = ask(project, YES)
    (project / ".team-memory/stato/flusso.json").unlink()
    details = releases.start(project, "production", "1.4.0", [IMAGE], apr)[0]
    assert codes(details) == ["PROD_APPROVAL_MISSING"]
    assert details[0].message.startswith("FLOW_NOT_RECORDED: ") and "flow-profile.py" in details[0].message
    flow(project)
    assert start(project, approval=apr) == []


def test_an_approval_is_used_once(project):
    staged(project)
    apr = ask(project, YES)
    assert start(project, approval=apr) == []
    releases.finish(project, "rolled-back")
    details = releases.start(project, "production", "1.4.0", [IMAGE], apr)[0]
    assert codes(details) == ["PROD_APPROVAL_MISSING"] and details[0].message.startswith("APPROVAL_STALE")


def test_a_lost_register_does_not_give_the_yes_back(project):
    staged(project)
    apr = ask(project, YES)
    assert start(project, approval=apr) == []
    (project / releases.LOG).unlink()
    staged(project)
    assert start(project, approval=apr) == ["PROD_APPROVAL_MISSING"]


def test_the_register_alone_knows_a_used_yes(project):
    staged(project)
    apr = ask(project, YES)
    path = area_path(project, "approvazioni") / f"{apr}.md"
    before = path.read_bytes()
    assert start(project, approval=apr) == []
    path.write_bytes(before)
    releases.finish(project, "ok")
    assert start(project, approval=apr) == ["PROD_APPROVAL_MISSING"]


def test_a_committed_approval_does_not_count(project):
    staged(project)
    apr = ask(project, YES)
    subprocess.run(["git", "-C", str(project), "add", "-A"], check=True)
    assert "APPROVAL_COMMITTED" in releases.start(project, "production", "1.4.0", [IMAGE], apr)[0][0].message


def test_without_git_it_is_an_error_not_a_refusal(project_root):
    settings(project_root, '{staging: "https://s.example.test", production: "https://app.example.com"}')
    staged(project_root)
    apr = ask(project_root, YES)
    for call in (releases.checklist, releases.start):
        with pytest.raises(AvtError) as err:
            call(project_root, "production", "1.4.0", [IMAGE], apr)
        assert err.value.code == "GIT_FAILED"


def test_test_environments_take_no_approval(project):
    outcomes(project)
    assert code(start, project, "staging", approval="APR-0001") == "ARGS_INVALID"
    assert code(check, project, "staging", approval="APR-0001") == "ARGS_INVALID"


# ---------------------------------------------------------------- registro

def test_register(project):
    assert releases.production_releases(project) is None and releases.deployed(project, "staging") is None
    outcomes(project)
    assert start(project, "staging") == []
    assert start(project, "staging") == ["RELEASE_OPEN"]
    assert releases.deployed(project, "staging") is None  # non ancora concluso
    releases.finish(project, "failed")
    assert releases.deployed(project, "staging") is None
    staged(project, artifacts=[IMAGE, WEB])
    assert releases.deployed(project, "staging")["version"] == "1.4.0"
    apr = ask(project, "Pubblico?\n" + releases.checklist(
        project, "production", "1.4.0", [IMAGE, WEB])[1]["approval_line"])
    assert start(project, approval=apr, artifacts=[WEB, IMAGE]) == []
    assert start(project, "staging") == []
    assert code(releases.finish, project, "ok") == "ARGS_INVALID"  # due in corso
    releases.finish(project, "ok", "staging")
    assert releases.production_releases(project)[0]["result"] is None
    releases.finish(project, "ok")
    assert code(releases.finish, project, "ok") == "RELEASE_NOT_OPEN"
    assert releases.production_releases(project) == [{
        "env": "production", "version": "1.4.0", "approval": apr, "at": "2026-10-17T10:00:00+02:00",
        "approval_line": releases.deploy_line("1.4.0", releases.release_digest(
            [{"digest": "a" * 64}, {"digest": "b" * 64}])),
        "production": True, "migrations": [], "result": "ok", "finished_at": "2026-10-17T10:00:00+02:00",
        "ends": ["2026-10-17T10:00:00+02:00"],
        "artifacts": [{"artifact": WEB, "digest": "b" * 64}, {"artifact": IMAGE, "digest": "a" * 64}]}]


def published(root, version, result="ok"):
    """In produzione, passando da staging, con il suo sì."""
    staged(root, version)
    assert start(root, version=version, approval=ask(root, YES.replace("1.4.0", version))) == []
    if result:
        releases.finish(root, result, "production")


def test_a_rollback_after_the_end(project):
    published(project, "1.3.0")
    published(project, "1.4.0")
    row = releases.finish(project, "rolled-back", "production")
    assert (row["event"], row["env"], row["version"], row["result"]) == (
        "finish", "production", "1.4.0", "rolled-back")
    assert [r["result"] for r in releases.production_releases(project)] == ["ok", "rolled-back"]
    assert releases.deployed(project, "production") is None
    # due di fila no, e nemmeno una fine diversa
    for result in releases.RESULTS:
        assert code(releases.finish, project, result, "production") == "RELEASE_NOT_OPEN"
    assert start(project, approval="APR-0002") == ["PROD_APPROVAL_MISSING"]  # non apre nulla
    published(project, "1.5.0", result=None)
    assert releases.in_production(project, "production")[1] == "1.3.0"


@pytest.mark.parametrize("end,row,left", [
    ("ok", ("1.3.0", "rolled-back"), "ok"),  # di un'altra versione
    ("ok", ("1.4.0", "failed"), "ok"), ("failed", ("1.4.0", "rolled-back"), "failed")])
def test_a_stray_row_does_not_change_a_closed_release(project, end, row, left):
    staged(project, result=end)
    with open(project / releases.LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"event": "finish", "env": "staging", "version": row[0], "result": row[1],
                                 "at": "2026-10-17T10:00:00+02:00"}) + "\n")
    assert [r["result"] for r in releases.releases(project)] == [left]


def test_a_late_rollback_wants_the_environment(project):
    published(project, "1.4.0")  # chiusi bene staging e produzione
    assert code(releases.finish, project, "rolled-back") == "ARGS_INVALID"
    releases.finish(project, "rolled-back", "staging")
    assert releases.deployed(project, "staging") is None
    assert releases.finish(project, "rolled-back")["env"] == "production"  # resta un solo candidato
    assert code(releases.finish, project, "rolled-back") == "RELEASE_NOT_OPEN"


@pytest.mark.parametrize("result", ["ok", "failed"])
def test_only_a_rollback_changes_a_closed_release(project, result):
    staged(project)
    assert code(releases.finish, project, result, "staging") == "RELEASE_NOT_OPEN"


def test_a_failed_release_has_no_late_rollback(project):
    staged(project, result="failed")
    assert code(releases.finish, project, "rolled-back") == "RELEASE_NOT_OPEN"


def test_an_open_release_comes_before_a_late_rollback(project):
    published(project, "1.4.0", result=None)
    assert releases.finish(project, "rolled-back")["env"] == "production"  # quello in corso
    assert releases.deployed(project, "staging")["version"] == "1.4.0"


def test_a_name_of_environment_that_is_not_text(project):
    settings(project, '{1: "https://uno.example.test", production: "https://app.example.com"}')
    for env in ("1", "production"):
        with pytest.raises(AvtError) as err:
            releases.checklist(project, env, "1.4.0", [IMAGE])
        assert err.value.code == "CONFIG_INVALID" and "virgolette" in err.value.message
    settings(project, '{"1": "https://uno.example.test", production: "https://app.example.com"}')
    assert "ARGS_INVALID" not in check(project, "1")


@pytest.mark.parametrize("production", [False, True])
def test_an_open_release_in_a_renamed_environment(project, production):
    old = "production" if production else "staging"
    if production:
        published(project, "1.4.0", result=None)
    else:
        staged(project, result=None)
    settings(project, '{collaudo: "https://nuovo.example.test", prod: "https://altro.example.com"}')
    details = releases.checklist(project, "collaudo", "1.4.0", [IMAGE])[0]
    assert codes(details) == ["RELEASE_OPEN"] and f"finish --env {old}" in details[0].message
    assert releases.finish(project, "failed", old)["env"] == old
    assert start(project, "collaudo") == []


# ---------------------------------------------------------------- piattaforme, firmatario, salute
ARM = "linux/arm64"
TWO = RELEASE.replace(LINUX, f"{LINUX}, {ARM}")
ENVS = '{staging: "https://s.example.test", production: "https://app.example.com"}'


@pytest.mark.parametrize("name", ["sbom", "sbom-scan"])
def test_every_platform_has_its_outcome(project, name):
    settings(project, ENVS, TWO)
    outcomes(project)
    details = releases.checklist(project, "staging", "1.4.0", [IMAGE])[0]
    assert codes(details) == ["SBOM_MISSING", "SBOM_SCAN_MISSING"] and all(ARM in d.message for d in details)
    outcomes(project, platforms=[ARM])
    assert check(project, "staging") == []
    # il `pass` scritto dopo per una piattaforma non copre il `fail` dell'altra
    outcomes(project, status="fail", names=[name], platforms=[ARM])
    outcomes(project, names=[name], platforms=[LINUX])
    assert start(project, "staging") == [releases.OUTCOMES[name][1]]


def test_an_image_wants_the_declared_platforms(project):
    outcomes(project)
    settings(project, ENVS, RELEASE.replace(f"  platforms: [{LINUX}]\n", ""))
    details = releases.checklist(project, "staging", "1.4.0", [IMAGE])[0]
    assert codes(details) == ["PLATFORMS_NOT_DECLARED"] and "release.platforms" in details[0].message
    (project / "app.tgz").write_bytes(b"x")  # un file non ha piattaforme
    outcomes(project, artifact="app.tgz")
    assert check(project, "staging", artifacts=["app.tgz"]) == []
    assert check(project, "staging", artifacts=["app.tgz", IMAGE]) == ["PLATFORMS_NOT_DECLARED"]


@pytest.mark.parametrize("value", ["[]", "linux/amd64", "[linux]", "[LINUX/amd64]", "[1]", "{a: b}", "['linux/a-b']",
                                   '[linux/amd64, ""]'])
def test_malformed_platforms(project, value):
    settings(project, ENVS, RELEASE.replace(f"[{LINUX}]", value))
    assert code(check, project, "staging") == "CONFIG_INVALID"


def test_an_image_outcome_says_its_platform(project):
    for name in releases.PER_PLATFORM:
        assert code(releases.write_outcome, project, name, TOOLS[name], "1.4.0", IMAGE, "pass") == "ARGS_INVALID"
        path = releases.write_outcome(project, name, TOOLS[name], "1.4.0", IMAGE, "pass", platform="linux/arm/v7")
        assert path.name == f"{'a' * 19}-linux-arm-v7.json"  # 32 caratteri in tutto: il percorso non si allunga
        found = releases.read_outcome(project, name, IMAGE, "linux/arm/v7")
        assert found["platform"] == "linux/arm/v7" and found == releases.read_outcome(project, name)
        path.rename(path.with_name(f"{'a' * 20}-linux-amd64.json"))  # un file rinominato non cambia piattaforma
        assert code(releases.read_outcome, project, name, IMAGE, LINUX) == "STATE_CORRUPT"


@pytest.mark.parametrize("change", [{"identity": SIGNER["identity"] + "-rc"}, {"issuer": "https://altro.example"}])
def test_the_signer_is_the_declared_one(project, change):
    outcomes(project)
    extra = releases.checklist(project, "staging", "1.4.0", [IMAGE])[1]
    assert extra["signer"] == SIGNER and extra["checks"]["signature"] == "pass"
    settings(project, ENVS, RELEASE.replace(json.dumps(SIGNER), json.dumps({**SIGNER, **change})))
    details = releases.checklist(project, "staging", "1.4.0", [IMAGE])[0]
    assert codes(details) == start(project, "staging") == ["SIGNATURE_INVALID"]
    assert "release.signer" in details[0].message


def test_an_outcome_without_its_signer(project):
    outcomes(project)
    releases.write_outcome(project, "signature", "cosign", "1.4.0", IMAGE, "pass")
    assert check(project, "staging") == ["SIGNATURE_INVALID"]


def test_the_signer_must_be_declared(project):
    outcomes(project)
    settings(project, ENVS, f"release: {{platforms: [{LINUX}]}}\n")
    details, extra = releases.checklist(project, "staging", "1.4.0", [IMAGE])
    assert codes(details) == ["SIGNER_NOT_DECLARED"] and extra["signer"] is None
    assert "release.signer" in details[0].message


@pytest.mark.parametrize("value", ["acme", "{}", "[]", "{identity: a}", '{identity: "", issuer: b}',
                                   "{identity: 1, issuer: b}", "{identity: a, issuer: b, altro: c}"])
def test_malformed_signer(project, value):
    settings(project, ENVS, f"release: {{platforms: [{LINUX}], signer: {value}}}\n")
    assert code(check, project, "staging") == "CONFIG_INVALID"


def test_the_smoke_test_is_of_the_last_release_in_staging(project, monkeypatch):
    def at(clock_time):
        monkeypatch.setenv("AVT_NOW", f"2026-10-17T{clock_time}+02:00")
    at("11:00:00")
    staged(project)
    apr = ask(project, YES)
    assert check(project, approval=apr) == []
    releases.finish(project, "rolled-back", "staging")
    at("12:00:00")
    assert start(project, "staging") == []
    at("12:05:00")
    releases.finish(project, "ok")
    for moment in ("12:00:00", "12:04:59"):  # prima della fine: provava ciò che c'era prima
        at(moment)
        outcomes(project, names=["smoke"])
        at("12:10:00")
        assert check(project, approval=apr) == start(project, approval=apr) == ["SMOKE_FAILED"], moment
    at("12:05:00")
    outcomes(project, names=["smoke"])
    at("12:10:00")
    assert check(project, approval=apr) == []  # e la prova del ritorno indietro, più vecchia, resta valida
    at("13:00:00")
    assert start(project, "staging") == []  # rilasciata un'altra volta: conta l'ultima
    releases.finish(project, "ok")
    assert check(project, approval=apr) == ["SMOKE_FAILED"]


def test_open_releases(project):
    assert releases.open_releases(project) == []  # nessun registro
    staged(project)
    assert releases.open_releases(project) == []
    assert start(project, approval=ask(project, YES)) == []
    assert start(project, "staging") == []
    settings(project, '{collaudo: "https://nuovo.example.test"}')  # nomi non più dichiarati
    before = (project / releases.LOG).read_bytes()
    at = "2026-10-17T10:00:00+02:00"
    assert releases.open_releases(project) == [
        {"env": "production", "version": "1.4.0", "at": at, "production": True},
        {"env": "staging", "version": "1.4.0", "at": at, "production": False}]
    releases.finish(project, "failed", "staging")
    assert [r["env"] for r in releases.open_releases(project)] == ["production"]
    assert (project / releases.LOG).read_bytes().startswith(before)
    (project / releases.LOG).write_text("{", encoding="utf-8")
    assert code(releases.open_releases, project) == "STATE_CORRUPT"


def test_one_release_at_a_time_on_the_same_service(project):
    settings(project, '{staging: "https://s.example.test", test: "http://S.example.test/b", '
                      'qa: "https://q.example.test"}')
    outcomes(project)
    assert start(project, "staging") == []
    assert start(project, "test") == ["RELEASE_OPEN"]
    assert start(project, "qa") == []


@pytest.mark.parametrize("line", [
    "{", "[]", '{"event":"start","env":"production"}', "\x00",
    '{"event":"start","env":"staging","version":"1","production":false,"approval":null,'
    '"at":"2026-10-17T10:00:00+02:00"}',
    '{"event":"start","env":"staging","version":"1","production":false,"approval":null,"migrations":[],'
    '"at":"2026-10-17T10:00:00+02:00"}',
    '{"event":"start","env":"staging","version":"1","production":false,"approval":null,"migrations":[],'
    '"artifacts":[{"artifact":"a","digest":"b"}],"at":"2026-10-17T10:00:00+02:00"}',
    '{"event":"start","env":"staging","version":"1","production":false,"approval":null,"migrations":[],'
    '"approval_line":1,"artifacts":[{"artifact":"a","digest":"' + "a" * 64 + '"}],'
    '"at":"2026-10-17T10:00:00+02:00"}'])
def test_a_corrupt_register_stops(project, line):
    staged(project)
    with open(project / releases.LOG, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    apr = ask(project, YES)
    assert code(start, project, approval=apr) == code(check, project, approval=apr) == "STATE_CORRUPT"
    assert code(releases.production_releases, project) == "STATE_CORRUPT"


def test_six_processes_one_release(project):
    staged(project)
    apr = ask(project, YES)
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), RECORD)

    def launch(_):
        return subprocess.run([sys.executable, script, "start", "--env", "production", "--version", "1.4.0",
                               "--artifact", IMAGE, "--approval", apr], capture_output=True).returncode
    with ThreadPoolExecutor(6) as pool:
        found = list(pool.map(launch, range(6)))
    assert sorted(found) == [0, 1, 1, 1, 1, 1] and len(releases.production_releases(project)) == 1


def test_the_register_is_locked(project, monkeypatch):
    held = []

    class Lock:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            held.append(self.path)

        def __exit__(self, *args):
            held.pop()
    real_read, real_write = releases._read_log, releases._append
    monkeypatch.setattr(releases, "file_lock", Lock)
    monkeypatch.setattr(releases, "_read_log", lambda root: held.append(held[0]) or held.pop() and real_read(root))
    monkeypatch.setattr(releases, "_append", lambda *a: (held[0], real_write(*a))[1])
    outcomes(project)
    details, _ = releases.start(project, "staging", "1.4.0", [IMAGE])  # senza blocco: IndexError
    assert details == []
    releases.finish(project, "ok")


# ---------------------------------------------------------------- un cancello solo

def test_complete_checklist(project):
    staged(project)
    apr = ask(project, YES)
    details, extra = releases.checklist(project, "production", "1.4.0", [IMAGE], apr)
    assert details == [] and set(extra["checks"].values()) == {"pass"} and len(extra["checks"]) == 7
    assert extra["approval_line"] == "deploy production: 1.4.0 sha256:" + "a" * 64


def test_empty_checklist(project):
    expected = ["SBOM_MISSING", "SBOM_SCAN_MISSING", "SIGNATURE_INVALID", "SMOKE_FAILED",
                "ROLLBACK_PLAN_MISSING", "VERSION_NOT_DEPLOYED", "PROD_APPROVAL_MISSING"]
    assert check(project) == start(project) == expected
    assert check(project, "staging") == start(project, "staging") == expected[:3]
    assert releases.production_releases(project) is None


@pytest.mark.parametrize("name", list(releases.OUTCOMES))
def test_start_repeats_every_check(project, name):
    staged(project)
    apr = ask(project, YES)
    outcomes(project, status="fail", names=[name])
    assert start(project, approval=apr) == [releases.OUTCOMES[name][1]]


@pytest.mark.parametrize("prepare", [
    lambda p: None,
    lambda p: staged(p, result=None),
    lambda p: staged(p, result="failed"),
    lambda p: staged(p, result="rolled-back"),
    lambda p: (staged(p), staged(p, result="failed")),
    lambda p: staged(p, version="1.3.0"),
    lambda p: staged(p, artifacts=[WEB]),
    lambda p: staged(p, artifacts=[IMAGE, WEB])],
    ids=["mai", "in-corso", "fallito", "annullato", "poi-fallito", "altra-versione", "altro", "di-piu"])
def test_production_wants_the_same_release_in_staging(project, prepare):
    prepare(project)
    outcomes(project)
    apr = ask(project, YES)
    assert start(project, approval=apr) == ["VERSION_NOT_DEPLOYED"]


def test_staging_may_have_moved_on(project):
    staged(project)
    staged(project, version="1.5.0", artifacts=[WEB])
    assert start(project, approval=ask(project, YES)) == []


def test_the_yes_is_for_these_bytes(project):
    built = project / "app.tar.gz"
    built.write_bytes(b"x")
    staged(project, artifacts=["app.tar.gz"])
    line = releases.checklist(project, "production", "1.4.0", ["app.tar.gz"])[1]["approval_line"]
    assert line == "deploy production: 1.4.0 sha256:" + hashlib.sha256(b"x").hexdigest()
    apr = ask(project, "Pubblico?\n" + line)
    assert check(project, artifacts=["app.tar.gz"], approval=apr) == []
    built.write_bytes(b"y")  # stessa versione ricostruita dopo il sì, e di nuovo in staging
    staged(project, artifacts=["app.tar.gz"])
    details, extra = releases.start(project, "production", "1.4.0", ["app.tar.gz"], apr)
    assert codes(details) == ["PROD_APPROVAL_MISSING"] and "APPROVAL_MISMATCH" in details[0].message
    assert extra["approval_line"] != line and extra["approval_line"] in details[0].message
    built.write_bytes(b"x")
    staged(project, artifacts=["app.tar.gz"])
    assert start(project, artifacts=["app.tar.gz"], approval=apr) == []


def test_the_order_of_the_artifacts_does_not_matter(project):
    staged(project, artifacts=[IMAGE, WEB])
    both = hashlib.sha256(("a" * 64 + "\n" + "b" * 64).encode()).hexdigest()
    lines = {releases.checklist(project, "production", "1.4.0", items)[1]["approval_line"]
             for items in ([IMAGE, WEB], [WEB, IMAGE], [WEB, IMAGE, WEB])}
    assert lines == {f"deploy production: 1.4.0 sha256:{both}"}
    apr = ask(project, "Pubblico?\n" + lines.pop())
    assert check(project, artifacts=[IMAGE, WEB], approval=apr) == []
    assert start(project, artifacts=[WEB, IMAGE], approval=apr) == []


MIGRATION = "irreversible migration: 0042 (1.4.0)"


def with_migration(root, apr):
    """L'esito del piano di rollback, che dichiara il sì alla migrazione."""
    releases.write_outcomes(root, "rollback", "1.4.0", releases.identify(root, [IMAGE]), "pass",
                            [{"approval": apr, "line": MIGRATION}])
    outcomes(root, artifact="copia-1", names=[releases.RESTORE])


@pytest.mark.parametrize("version,tool,status", [
    ("1.4.0", "restore-drill", "fail"), ("1.4.0", "restore-drill", "not_run"),
    ("1.3.0", "restore-drill", "pass"), ("1.4.0", "altro", "pass")])
def test_the_gate_looks_again_at_the_backup(project, version, tool, status):
    staged(project)
    with_migration(project, ask(project, "Migro?\n" + MIGRATION))
    apr = ask(project, YES)
    assert check(project, approval=apr) == []
    releases.write_outcome(project, releases.RESTORE, tool, version, "copia-1", status)
    assert check(project, approval=apr) == start(project, approval=apr) == ["BACKUP_NOT_VERIFIED"]


def test_a_backup_never_tried(project):
    staged(project)
    with_migration(project, ask(project, "Migro?\n" + MIGRATION))
    for path in (project / ".team-memory/stato/rilascio/restore-drill").iterdir():
        path.unlink()
    assert check(project, approval=ask(project, YES)) == ["BACKUP_NOT_VERIFIED"]


def test_the_gate_asks_again_for_the_migration(project):
    staged(project)
    migration = ask(project, "Migro?\n" + MIGRATION)
    with_migration(project, migration)
    apr = ask(project, YES)
    for _ in range(2):  # ripetere la checklist non consuma i due sì
        assert check(project, approval=apr) == []
    assert start(project, approval=apr) == []
    assert releases.releases(project)[-1]["migrations"] == [migration]
    releases.finish(project, "failed")
    again = ask(project, YES)
    assert start(project, approval=again) == ["MIGRATION_APPROVAL_MISSING"]  # servito al primo tentativo
    path = area_path(project, "approvazioni") / f"{migration}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("used:", "altro:"), encoding="utf-8")
    assert start(project, approval=again) == ["MIGRATION_APPROVAL_MISSING"]  # lo sa anche il registro


@pytest.mark.parametrize("answer", ["reject", None])
def test_a_migration_refused_after_the_plan(project, answer):
    staged(project)
    with_migration(project, ask(project, "Migro?\n" + MIGRATION))
    ask(project, "Ripensandoci?\n" + MIGRATION, answer)
    details = releases.start(project, "production", "1.4.0", [IMAGE], ask(project, YES))[0]
    assert codes(details) == ["MIGRATION_APPROVAL_MISSING"]


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize("version,status,expected", [
    (None, "pass", ["SBOM_SCAN_MISSING"]), ("1.3.0", "pass", ["SBOM_SCAN_MISSING"]),
    ("1.4.0", "fail", ["SBOM_SCAN_FAILED"]), ("1.4.0", "not_run", ["SBOM_SCAN_FAILED"]),
    ("1.4.0", "error", ["SBOM_SCAN_FAILED"]), ("1.4.0", "pass", [])])
def test_vulnerability_scan_is_required(project, env, version, status, expected):
    staged(project)
    path = releases.write_outcome(project, "sbom-scan", "osv-scanner", version or "1", IMAGE, status,
                                  platform=LINUX)
    if version is None:
        path.unlink()
    apr = ask(project, YES) if env == "production" else None
    assert check(project, env, approval=apr) == expected


def test_an_outcome_is_worth_only_with_its_tool(project):
    outcomes(project)
    folder = project / ".team-memory/stato/rilascio"
    copied = folder / f"signature/{'a' * 32}.json"
    copied.write_bytes((folder / f"smoke/{'a' * 32}.json").read_bytes())
    assert check(project, "staging") == ["SIGNATURE_INVALID"]


def test_future_outcomes_do_not_count(project, monkeypatch):
    monkeypatch.setenv("AVT_NOW", "2027-10-17T10:00:00+02:00")
    outcomes(project)
    monkeypatch.setenv("AVT_NOW", "2026-10-17T10:00:00+02:00")
    assert len(check(project, "staging")) == 3


@pytest.mark.parametrize("artifact,expected", [
    ("app:1.4.0", {"INPUT_NOT_FOUND", "INPUT_UNREADABLE"}), ("../x", {"INPUT_OUTSIDE_ROOT"}),
    ("app:latest", {"INPUT_NOT_FOUND", "INPUT_UNREADABLE"}),
    ("sha256:" + "a" * 64, {"INPUT_NOT_FOUND", "INPUT_UNREADABLE"}),
    ("dist/app.tgz#sha256:" + "a" * 64, {"INPUT_NOT_FOUND", "INPUT_UNREADABLE"}),
    ("app@sha256:" + "a" * 63, {"INPUT_NOT_FOUND", "INPUT_UNREADABLE"})])
def test_artifact_must_be_fixed(project, artifact, expected):
    assert code(check, project, "staging", artifacts=[artifact]) in expected
    assert code(start, project, "staging", artifacts=[artifact]) in expected


def test_artifacts_are_required(project):
    assert code(start, project, "staging", artifacts=[]) == "ARGS_INVALID"
    assert code(start, project, "staging", artifacts=[IMAGE] * 51) == "ARGS_INVALID"


# ---------------------------------------------------------------- script

def test_scripts(project, run_script):
    exit_code, out = run_script(CHECKLIST, "check", "--env", "production", "--version", "1.4.0",
                                "--artifact", IMAGE)
    assert exit_code == 1 and out["production"] is True and len(out["details"]) == 7
    args = ("--version", "1.4.0", "--artifact", IMAGE, "--artifact", WEB)
    exit_code, out = run_script(RECORD, "start", "--env", "production", *args)
    assert exit_code == 1 and out["details"][-1]["code"] == "PROD_APPROVAL_MISSING"
    outcomes(project)
    outcomes(project, artifact=WEB)
    exit_code, out = run_script(RECORD, "start", "--env", "staging", *args)
    assert exit_code == 0 and out["release"]["production"] is False and len(out["release"]["artifacts"]) == 2
    exit_code, out = run_script(RECORD, "finish", "--result", "ok")
    assert exit_code == 0 and out["release"]["version"] == "1.4.0"
    rows = (project / releases.LOG).read_text(encoding="utf-8").splitlines()
    assert [json.loads(row)["event"] for row in rows] == ["start", "finish"]
