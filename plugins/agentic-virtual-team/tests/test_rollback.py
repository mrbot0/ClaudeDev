"""Piano di rollback (piano 2D, P5)."""
import json
import subprocess

import pytest
from test_releases import ask, check, code, flow, outcomes, settings, start

from avt import clock, flows, releases, rollback

SCRIPT = "skills/deployment-strategy/scripts/rollback-plan-check.py"
IMAGE = "app@sha256:" + "a" * 64
DRILL = """## Prova in staging

| Data | Versione | Esito |
|---|---|---|
| 2026-10-16 | 1.4.0 | riuscita |

"""
PLAN = """# Piano di rollback

## Rilascio

| Voce | Valore |
|---|---|
| Versione | 1.4.0 |
| Versione precedente | 1.3.0 |

## Passi del rollback

| Passo | Comando | Verifica |
|---|---|---|
| Traffico alla 1.3.0 | `make traffico V=1.3.0` | health-check.py verde |

""" + DRILL + """## Migrazioni dati

| Migrazione | Reversibile | Approvazione |
|---|---|---|
| nessuna | - | - |
"""
NONE = "| nessuna | - | - |"


def put(root, version, result, env="production", at="2026-10-17T10:00:00+02:00", digests=("a",)):
    """Un rilascio nel registro, come lo scrive release-record.py."""
    row = {"env": env, "version": version, "at": at}
    production = env == "production"
    rows = [{**row, "event": "start", "production": production, "approval": "APR-0001" if production else None,
             "migrations": [], "artifacts": [{"artifact": IMAGE, "digest": d * 64} for d in digests]}]
    rows += [{**row, "event": "finish", "result": result}] if result else []
    with open(root / releases.LOG, "a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(r) + "\n" for r in rows)


def both_in_staging(root):
    (root / releases.LOG).unlink()
    put(root, "1.4.0", "ok", "staging", "2026-10-15T10:00:00+02:00", ("a", "b"))


@pytest.fixture
def run(project_root):
    subprocess.run(["git", "init", "-q", str(project_root)], check=True)
    flow(project_root)
    put(project_root, "1.4.0", "ok", "staging", "2026-10-15T10:00:00+02:00")

    def _run(text=PLAN, artifact=None):
        (project_root / "piano.md").write_text(text, encoding="utf-8")
        status, details, _ = rollback.check(project_root, "piano.md", [artifact] if artifact else [])
        return status, [d.code for d in details]
    return _run


def test_valid_plan_is_recorded(run, project_root):
    assert run() == ("pass", []) and releases.read_outcome(project_root, "rollback") is None
    assert run(artifact=IMAGE)[0] == "pass"
    assert releases.read_outcome(project_root, "rollback")["status"] == "pass"
    run(PLAN.replace(DRILL, ""), IMAGE)
    assert releases.read_outcome(project_root, "rollback")["status"] == "fail"


@pytest.mark.parametrize("spoil,expected", [
    (lambda p: p.write_text(PLAN.replace("| Versione | 1.4.0 |", "| Versione | da definire |"),
                            encoding="utf-8"), None),
    (lambda p: p.write_text("", encoding="utf-8"), None),
    (lambda p: p.unlink(), "ROLLBACK_PLAN_MISSING"),
    (lambda p: p.write_bytes(b" " * (6 * 1024 * 1024)), "INPUT_TOO_LARGE")],
    ids=["versione", "vuoto", "assente", "enorme"])
def test_a_failed_check_always_replaces_the_old_outcome(run, project_root, spoil, expected):
    images = [IMAGE, IMAGE.replace("a" * 64, "b" * 64)]
    both_in_staging(project_root)
    run()
    assert rollback.check(project_root, "piano.md", images)[0] == "pass"
    assert [releases.read_outcome(project_root, "rollback", i)["status"] for i in images] == ["pass"] * 2
    spoil(project_root / "piano.md")
    if expected:
        assert code(rollback.check, project_root, "piano.md", images) == expected
    else:
        assert rollback.check(project_root, "piano.md", images)[0] == "fail"
    assert [releases.read_outcome(project_root, "rollback", i)["status"] for i in images] == ["fail"] * 2


def test_an_unexpected_error_replaces_it_too(run, project_root, monkeypatch):
    run(artifact=IMAGE)

    def boom(*args):
        raise RuntimeError
    monkeypatch.setattr(rollback.mdtable, "parse", boom)
    with pytest.raises(RuntimeError):
        run(artifact=IMAGE)
    assert releases.read_outcome(project_root, "rollback")["status"] == "error"


@pytest.mark.parametrize("artifact", [None, IMAGE])
def test_a_drill_the_register_does_not_know(run, project_root, artifact):
    log = project_root / releases.LOG
    log.unlink()
    assert run(artifact=artifact) == ("fail", ["ROLLBACK_NOT_TESTED_IN_STAGING"])
    put(project_root, "1.3.0", "ok", "staging")  # un'altra versione, o un altro ambiente
    put(project_root, "1.4.0", "ok", "collaudo", "2026-10-15T10:00:00+02:00")
    assert run(artifact=artifact) == ("fail", ["ROLLBACK_NOT_TESTED_IN_STAGING"])


def test_a_drill_before_the_release_in_staging(run, project_root, monkeypatch):
    (project_root / releases.LOG).unlink()
    settings(project_root, '{staging: "https://s.example.test"}')
    outcomes(project_root, artifact=IMAGE, names=releases.BEFORE_STAGING)
    assert start(project_root, "staging", artifacts=[IMAGE]) == []  # 2026-10-17
    assert run() == ("fail", ["ROLLBACK_NOT_TESTED_IN_STAGING"])  # prova del 16
    assert run(PLAN.replace("2026-10-16", "2026-10-17")) == ("pass", [])


OTHER = "app@sha256:" + "b" * 64
REBUILT = "ROLLBACK_NOT_TESTED_IN_STAGING"


@pytest.fixture
def builds(run, project_root, monkeypatch):
    """La 1.4.0 in staging il 15, ricostruita il 17 alle 10; `drill(data, artefatto)` controlla il piano."""
    (project_root / releases.LOG).unlink()
    settings(project_root, '{staging: "https://s.example.test"}')
    for day, image in (("15", IMAGE), ("17", OTHER)):
        monkeypatch.setenv("AVT_NOW", f"2026-10-{day}T10:00:00+02:00")
        outcomes(project_root, artifact=image, names=releases.BEFORE_STAGING)
        assert start(project_root, "staging", artifacts=[image]) == []
        releases.finish(project_root, "ok")
    monkeypatch.setenv("AVT_NOW", "2026-10-18T10:00:00+02:00")
    return lambda day, artifact=None: run(PLAN.replace("2026-10-16", day), artifact)


@pytest.mark.parametrize("day,artifact,ok", [
    ("2026-10-16", OTHER, False),  # provata prima della ricostruzione
    ("2026-10-16", None, False),  # senza artefatto vale quello che sta in staging
    ("2026-10-16", IMAGE, True), ("2026-10-18", OTHER, True), ("2026-10-18", None, True),
    ("2026-10-18", IMAGE, False),
    ("2026-10-17", OTHER, False),  # quel giorno c'erano tutti e due: serve l'ora
    ("2026-10-17 09:59", OTHER, False), ("2026-10-17 10:00", OTHER, True), ("2026-10-17 09:59", IMAGE, True),
    ("2026-10-18", "app@sha256:" + "c" * 64, False), ("2026-10-14", IMAGE, False)])
def test_the_drill_is_of_these_bytes(builds, day, artifact, ok):
    assert builds(day, artifact) == (("pass", []) if ok else ("fail", [REBUILT]))


@pytest.mark.parametrize("day,expected", [
    ("2026-10-17 10:01", "PARSE_ERROR"), ("2026-10-17 25:00", "PARSE_ERROR"), ("2026-10-17 10:00", None)])
def test_the_hour_of_the_drill(run, day, expected):
    codes = run(PLAN.replace("2026-10-16", day))[1]
    assert expected in codes if expected else codes == []


# ---------------------------------------------------------------- il primo rilascio
FIRST = PLAN.replace("| Versione precedente | 1.3.0 |", "| Versione precedente | nessuna |")


@pytest.mark.parametrize("version,result,ok", [
    (None, None, True), ("1.4.0", "failed", True), ("1.4.0", "rolled-back", True), ("1.4.0", None, True),
    ("1.3.0", "ok", False), ("1.4.0", "ok", False), ("1.3.0", None, False)])
def test_no_version_before_the_first_release(run, project_root, version, result, ok):
    if version:
        put(project_root, version, result)
    assert run(FIRST) == (("pass", []) if ok else ("fail", ["ROLLBACK_PLAN_INCOMPLETE"]))


def test_the_release_itself_has_a_version(run):
    assert run(PLAN.replace("| Versione | 1.4.0 |", "| Versione | nessuna |")) == ("fail", ["PARSE_ERROR"])


@pytest.mark.parametrize("old,new", [
    ("| Versione precedente | nessuna |", "| Versione precedente | 0.0.0 |"),
    ("| Versione precedente | nessuna |", "| Versione precedente | v0.0 |"),
    ("| Versione precedente | nessuna |", "| Versione precedente | - |"),
    ("| Versione precedente | nessuna |\n", "\n"),
    ("| Versione | 1.4.0 |", "| Versione | nessuna |")])
def test_the_first_release_is_said_in_one_way(run, old, new):
    status, codes = run(FIRST.replace(old, new))
    assert status == "fail" and "PARSE_ERROR" in codes


@pytest.mark.parametrize("text", [
    PLAN.replace("## Rilascio", "Attenzione: la migrazione 0042 è irreversibile.\n\n## Rilascio"),
    PLAN.replace("# Piano di rollback", "# Piano di rollback\n\nirreversible migration: 0042 (1.4.0)", 1),
    PLAN.replace("## Rilascio", "<!-- 0042 NON REVERSIBILE -->\n\n## Rilascio"),
    PLAN.replace("## Rilascio", "0042 irreve&#114;sibile\n\n## Rilascio"),
    PLAN.replace("health-check.py verde", "la 0042 è irreversibile"),
    PLAN + "\n# Note\n\nLa 0042 non è reversibile\n"])
def test_a_migration_declared_elsewhere(run, text):
    assert run(text) == ("fail", ["PARSE_ERROR"])


@pytest.mark.parametrize("row", [
    "| Traffico <!-- | `make x` | --> | a mano | si vede |",
    "| Traffico <!-- | `make x` --> | a mano | si vede |",
    "| Traffico <!--\n| `x` | `make x` | --> | a mano | si vede |"])
def test_a_comment_cannot_hide_a_missing_command(run, row):
    status, codes = run(PLAN.replace("| Traffico alla 1.3.0 | `make traffico V=1.3.0` | health-check.py verde |", row))
    assert status == "fail" and {"ROLLBACK_PLAN_INCOMPLETE", "PARSE_ERROR"} & set(codes)


@pytest.mark.parametrize("old,new", [
    (DRILL, ""),
    ("| 2026-10-16 | 1.4.0 | riuscita |", "| 2026-10-16 | 1.3.0 | riuscita |"),
    ("| 2026-10-16 | 1.4.0 | riuscita |", "| 2026-10-16 | 1.4.0 | fallita |"),
    ("| riuscita |", "| riuscita |\n| 2026-10-17 | 1.4.0 | fallita |"),
    ("| riuscita |", "| riuscita |\n| 2026-10-16 | 1.4.0 | fallita |")])
def test_untested_plan(run, old, new):
    assert run(PLAN.replace(old, new)) == ("fail", ["ROLLBACK_NOT_TESTED_IN_STAGING"])


@pytest.mark.parametrize("old,new,expected", [
    ("`make traffico V=1.3.0`", "da definire", "ROLLBACK_PLAN_INCOMPLETE"),
    ("| 2026-10-16 |", "| 2026-10-18 |", "PARSE_ERROR"),
    ("| 2026-10-16 |", "| ieri |", "PARSE_ERROR"),
    ("riuscita", "quasi", "PARSE_ERROR"),
    ("| Versione precedente | 1.3.0 |", "| Versione precedente | 1.4.0 |", "PARSE_ERROR"),
    ("| Versione precedente | 1.3.0 |\n", "", "PARSE_ERROR"),
    ("| Versione | 1.4.0 |", "| Versione | da definire |", "PARSE_ERROR"),
    (NONE, "| - | - | - |", "PARSE_ERROR"),
    (NONE, "| 0042 | forse | - |", "PARSE_ERROR"),
    (NONE, NONE + "\n| 0042 | sì | - |", "PARSE_ERROR")])
def test_incomplete_plan(run, old, new, expected):
    status, found = run(PLAN.replace(old, new))
    assert status == "fail" and expected in found


@pytest.mark.parametrize("cell", [
    "make traffico V=1.3.0", "tornare indietro", "``", "` `", "**make x**", "`nessun comando`", "`nessuno`",
    "`TODO: scrivere`", "`TODO`", "`da definire`", "`...`", "`\u200b`", "`make\u200b x`", "`&nbsp;`", "`<br>`",
    "`<comando>`", "`make x` e poi si vede", "`-`", "`#`"])
def test_a_command_is_a_command(run, cell):
    status, found = run(PLAN.replace("`make traffico V=1.3.0`", cell))
    assert status == "fail" and set(found) == {"ROLLBACK_PLAN_INCOMPLETE"}


@pytest.mark.parametrize("cell", [
    "`./rollback.sh 1.3.0`", "`kubectl rollout undo deploy/web`", "`cat x \\| sh`", "`$DEPLOY 1.3.0`",
    "`C:\\bin\\x.exe`"])
def test_real_commands(run, cell):
    assert run(PLAN.replace("`make traffico V=1.3.0`", cell)) == ("pass", [])


@pytest.mark.parametrize("cell", ["", "-", "&nbsp;", "<br>", "\u200b", "da definire"])
def test_every_step_has_its_check(run, cell):
    assert run(PLAN.replace("health-check.py verde", cell)) == ("fail", ["ROLLBACK_PLAN_INCOMPLETE"])


@pytest.mark.parametrize("text", [
    PLAN + "\nLa 0042 elimina le note: irreversibile.\n",
    PLAN + "\n<!-- 0042: no -->\n",
    PLAN + "\n```sql\nDROP TABLE note;\n```\n",
    PLAN + "\n### Irreversibili\n\n0042 elimina note: no\n",
    PLAN + "\n- 0042 elimina note\n",
    PLAN.replace(NONE, NONE + " <!-- 0042: no -->"),
    PLAN.replace(NONE, "<!--\n| 0042 | no | - |\n-->\n" + NONE),
    PLAN.replace("## Migrazioni dati\n", "## Migrazioni dati\n\nDa decidere con il cliente.\n")],
    ids=["testo", "commento", "blocco", "sottotitolo", "lista", "in-riga", "righe", "prima"])
def test_nothing_but_the_table_in_the_migrations(run, text):
    status, found = run(text)
    assert status == "fail" and set(found) == {"PARSE_ERROR"}


def test_text_after_the_migrations_section(run):
    assert run(PLAN + "\n# Note\n\nTesto libero.\n") == ("pass", [])


@pytest.mark.parametrize("text", ["", "testo", "<!--", "|" * 100_000, "## Rilascio\n" * 5000],
                         ids=["vuoto", "testo", "commento", "barre", "sezioni"])
def test_hostile_text(run, text):
    assert run(text)[0] == "fail"


def test_reversible_migration(run):
    assert run(PLAN.replace(NONE, "| 0042 | sì | - |")) == ("pass", [])


def test_irreversible_migration(run, project_root):
    line = rollback.migration_line("0042", "1.4.0")

    def plan(apr):
        return run(PLAN.replace(NONE, f"| 0042 | no | {apr} |"))
    assert plan("-") == ("fail", ["BACKUP_NOT_VERIFIED", "MIGRATION_APPROVAL_MISSING"])
    releases.write_outcome(project_root, "restore-drill", "restore-drill", "1.3.0", "backup", "pass")
    good = ask(project_root, f"Procedo?\n{line}")
    assert plan(good) == ("fail", ["BACKUP_NOT_VERIFIED"])
    releases.write_outcome(project_root, "restore-drill", "restore-drill", "1.4.0", "backup", "pass")
    assert plan(good) == ("pass", [])
    for tool, status in (("restore-drill", "fail"), ("sbom", "pass")):
        releases.write_outcome(project_root, "restore-drill", tool, "1.4.0", "backup", status)
        assert plan(good) == ("fail", ["BACKUP_NOT_VERIFIED"])
    releases.write_outcome(project_root, "restore-drill", "restore-drill", "1.4.0", "backup", "pass")
    for question, answer in ((f"Procedo?\n{releases.deploy_line('1.4.0', 'a' * 64)}", "approve"),
                             (f"Procedo?\n{line}\n{releases.deploy_line('1.4.0', 'a' * 64)}", "approve"),
                             (f"Procedo?\n{line}\n{releases.deploy_line('1.4.0', 'a' * 64, 'prod-eu')}", "approve"),
                             (f"Procedo?\n{line}\n{releases.deploy_line('1.5.0', 'a' * 64)}", "approve"),
                             (f"Procedo?\n{rollback.migration_line('0042', '1.5.0')}", "approve"),
                             (f"Procedo?\n{line}", "reject")):
        assert plan(ask(project_root, question, answer)) == ("fail", ["MIGRATION_APPROVAL_MISSING"])


@pytest.fixture
def migration(run, project_root):
    """(approva, controlla): la migrazione 0042 con il backup già provato."""
    line = rollback.migration_line("0042", "1.4.0")
    releases.write_outcome(project_root, "restore-drill", "restore-drill", "1.4.0", "backup", "pass")

    def yes(answer="approve", name="0042"):
        return ask(project_root, "Procedo?\n" + line.replace("0042", name), answer)
    return yes, lambda apr, artifact=None: run(PLAN.replace(NONE, f"| 0042 | no | {apr} |"), artifact)


@pytest.mark.parametrize("name,answer,ok", [
    ("0042", "reject", False), ("0042", None, False), ("0042", "approve", True),
    ("0043", "reject", True), ("0043", None, True)])
def test_a_later_request_for_the_same_migration(migration, name, answer, ok):
    yes, plan = migration
    apr = yes()
    yes(answer, name)
    assert plan(apr) == (("pass", []) if ok else ("fail", ["MIGRATION_APPROVAL_MISSING"]))


def test_a_migration_approved_in_an_older_flow(migration, monkeypatch):
    yes, plan = migration
    apr = yes()
    monkeypatch.setattr(flows, "run_start", lambda root: clock.parse_iso("2026-10-17T10:00:01+02:00"))
    assert plan(apr) == ("fail", ["MIGRATION_APPROVAL_MISSING"])


def test_the_migration_yes_is_spent_by_the_release(migration, project_root):
    settings(project_root, '{staging: "https://s.example.test", production: "https://app.example.com"}')
    yes, plan = migration
    apr = yes()
    outcomes(project_root, artifact=IMAGE)
    assert start(project_root, "staging", artifacts=[IMAGE]) == []
    releases.finish(project_root, "ok")
    text = PLAN.replace("2026-10-16", "2026-10-17").replace(NONE, f"| 0042 | no | {apr} |")
    (project_root / "piano.md").write_text(text, encoding="utf-8")
    for _ in range(2):  # rilanciarlo non consuma il sì
        assert rollback.check(project_root, "piano.md", [IMAGE])[0] == "pass"
    deploy = ask(project_root, "Pubblico?\n" + releases.deploy_line("1.4.0", "a" * 64))
    assert check(project_root, artifacts=[IMAGE], approval=deploy) == []
    assert start(project_root, artifacts=[IMAGE], approval=deploy) == []
    assert rollback.check(project_root, "piano.md")[0] == "fail"


def test_without_git_the_migration_is_an_error(project_root):
    line = rollback.migration_line("0042", "1.4.0")
    releases.write_outcome(project_root, "restore-drill", "restore-drill", "1.4.0", "backup", "pass")
    apr = ask(project_root, f"Procedo?\n{line}")
    (project_root / "piano.md").write_text(PLAN.replace(NONE, f"| 0042 | no | {apr} |"), encoding="utf-8")
    assert code(rollback.check, project_root, "piano.md") == "GIT_FAILED"


def test_the_plan_of_the_skill_is_valid(run):
    from pathlib import Path
    skill = Path(__file__).resolve().parent.parent / "skills/deployment-strategy/SKILL.md"
    plan = skill.read_text(encoding="utf-8").split("```markdown\n")[1].split("```")[0]
    assert run(plan.replace("2026-12-26", "2026-10-16")) == ("pass", [])


def test_script(run, run_script, project_root):
    both_in_staging(project_root)
    run()
    other = IMAGE.replace("a" * 64, "b" * 64)
    assert run_script(SCRIPT, "--plan", "piano.md", "--artifact", IMAGE, "--artifact", other)[0] == 0
    assert releases.read_outcome(project_root, "rollback", other)["status"] == "pass"
    assert run_script(SCRIPT, "--plan", "piano.md")[0] == 0
    exit_code, out = run_script(SCRIPT, "--plan", "manca.md")
    assert exit_code == 1 and out["details"][0]["code"] == "ROLLBACK_PLAN_MISSING"
