"""`installer-test.py`: installa, aggiorna e toglie un programma, solo in un ambiente usa e getta."""
import json
import os
import shutil
import sys

import pytest

from avt import codesign, installertest, tools
from avt.errors import AvtError

SCRIPT = "skills/desktop-engineering/scripts/installer-test.py"
ALL = ["install", "verify", "update", "verify_update", "uninstall"]
CALLS = ["verify", "install", "verify", "verify_update", "update", "verify_update", "uninstall"]
STEPS = ["before_install", "install", "verify", "before_update", "update", "verify_update", "uninstall"]


@pytest.fixture
def place(project_root, tmp_path, monkeypatch):
    """Il posto in cui il finto installer scrive; ambiente dichiarato usa e getta, nessun processo vero.
    `CLAUDECODE` si toglie: questi test girano anche dentro Claude Code."""
    monkeypatch.setenv("AVT_DISPOSABLE", "1")
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.setattr(codesign, "current_system", lambda: "windows")
    monkeypatch.setattr(installertest, "GRACE_S", 0.0)
    return tmp_path / "Programmi" / "Ordini"


def plan(place, **changes):
    steps = {key: [key, "--silent"] for key in ALL}
    return {k: v for k, v in {**steps, "paths": [str(place)], **changes}.items() if v is not None}


def configure(root, declared, system="windows"):
    folder = root / ".team-memory/config"
    folder.mkdir(parents=True, exist_ok=True)
    data = {} if declared is None else {"desktop": {"installer": {system: declared}}}
    (folder / "project.yaml").write_text(json.dumps(data), encoding="utf-8")


class Fake:
    """Un installer finto: `install` crea la cartella con la versione, `update` la cambia, `uninstall` la toglie.
    `answers` cambia l'esito di un passo che dovrebbe riuscire; `lax` elenca le verifiche che riescono sempre."""

    def __init__(self, monkeypatch, place, keep=None, creates=True, updates=True, lax=(), **answers):
        self.place, self.keep, self.creates, self.updates = place, keep, creates, updates
        self.lax, self.answers, self.calls = lax, answers, []
        monkeypatch.setattr(tools, "run", self)

    def act(self, step):
        """Il codice d'uscita del passo, eseguito davvero sulla cartella."""
        version = self.place / "versione"
        if step == "install" and self.creates:
            self.place.mkdir(parents=True)
            version.write_text("1")
        elif step == "update" and self.updates:
            version.write_text("2")
        elif step == "uninstall":
            shutil.rmtree(self.place, ignore_errors=True)
            if self.keep:
                self.place.mkdir(parents=True)
                (self.place / self.keep).write_text("x")
        elif step.startswith("verify") and step not in self.lax:
            wanted = "1" if step == "verify" else "2"
            return 0 if version.is_file() and version.read_text() == wanted else 1
        return 0

    def __call__(self, argv, cwd, timeout_s, env=None):
        self.calls.append(argv[0])
        code = self.act(argv[0])
        answer = self.answers.get(argv[0], 0) if code == 0 else code
        answer = answer if isinstance(answer, dict) else {"returncode": answer}
        spec = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False, "truncated": False, "missing": False}
        return tools.ToolRun(argv[0], argv, duration_ms=5, **{**spec, **answer})


def codes(result):
    return [d.code for d in result[1]]


def test_whole_cycle(project_root, place, monkeypatch):
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place)
    result = installertest.check(project_root)
    assert (result[0], codes(result), fake.calls) == ("pass", [], CALLS)
    assert [s["step"] for s in result[2]["steps"]] == STEPS and result[2]["system"] == "windows"


@pytest.mark.parametrize("lax,stops", [(["verify"], 1), (["verify", "verify_update"], 1), (["verify_update"], 4)])
@pytest.mark.parametrize("updates", [True, False])
def test_verification_that_proves_nothing(project_root, place, monkeypatch, lax, stops, updates):
    """Una verifica che riesce anche prima del passo che deve provare non prova nulla."""
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place, lax=lax, updates=updates)
    result = installertest.check(project_root)
    assert (result[0], codes(result), result[1][0].where) == ("fail", ["VERIFY_PROVES_NOTHING"], lax[0])
    assert fake.calls == CALLS[:stops]


def test_update_that_does_nothing(project_root, place, monkeypatch):
    configure(project_root, plan(place))
    Fake(monkeypatch, place, updates=False)
    result = installertest.check(project_root)
    assert (result[0], codes(result), result[1][0].where) == ("fail", ["INSTALL_FAILED"], "verify_update")


@pytest.mark.parametrize("answer,code", [({"returncode": None, "timed_out": True}, "TOOL_TIMEOUT"),
                                         ({"returncode": None, "stderr": "elevazione"}, "TOOL_ERROR")])
def test_interrupted_before_the_install(project_root, place, monkeypatch, answer, code):
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place, lax=["verify"], verify=answer)
    result = installertest.check(project_root)
    assert (result[0], codes(result), fake.calls) == ("error", [code], ["verify"])


def test_verification_program_installed_by_the_installer(project_root, place, monkeypatch):
    """Prima dell'installazione il programma non c'è: è la risposta giusta."""
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place)
    absent = tools.ToolRun("verify", [], None, "", "", False, False, True, 0)
    monkeypatch.setattr(tools, "run", lambda argv, *a, **k: absent if argv[0] == "verify" and not place.exists()
                        else fake(argv, *a, **k))
    assert installertest.check(project_root)[0] == "pass"


@pytest.mark.parametrize("agent", ["1", "0", "x"])
def test_nothing_starts_when_an_agent_launches_it(project_root, place, monkeypatch, agent):
    """Claude Code mette `CLAUDECODE` nei comandi che lancia: `AVT_DISPOSABLE` là non conta."""
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place)
    monkeypatch.setenv("CLAUDECODE", agent)
    result = installertest.check(project_root)
    assert (result[0], codes(result), fake.calls) == ("not_run", ["ENVIRONMENT_NOT_DISPOSABLE"], [])
    assert "agente" in result[1][0].message
    monkeypatch.setenv("CLAUDECODE", "")
    assert installertest.check(project_root)[0] == "pass"


@pytest.mark.parametrize("value", [None, "", "0", "true", " 1", "1 ", "01", "yes"])
def test_nothing_starts_outside_a_disposable_environment(project_root, place, monkeypatch, value):
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place)
    monkeypatch.setattr(tools, "resolve", lambda *a: pytest.fail("non deve nemmeno cercare i programmi"))
    monkeypatch.delenv("AVT_DISPOSABLE") if value is None else monkeypatch.setenv("AVT_DISPOSABLE", value)
    result = installertest.check(project_root)
    assert (result[0], codes(result), fake.calls) == ("not_run", ["ENVIRONMENT_NOT_DISPOSABLE"], [])
    assert result[2]["steps"] == [] and not place.exists()


def test_the_project_cannot_declare_itself_disposable(project_root, place, monkeypatch):
    monkeypatch.delenv("AVT_DISPOSABLE")
    configure(project_root, plan(place))
    (project_root / ".env").write_text("AVT_DISPOSABLE=1\n")
    config = project_root / ".team-memory/config/project.yaml"
    config.write_text(json.dumps({**json.loads(config.read_text()), "env": {"AVT_DISPOSABLE": "1"}}))
    fake = Fake(monkeypatch, place)
    assert installertest.check(project_root)[0] == "not_run" and fake.calls == []


@pytest.mark.parametrize("declared,system", [(None, "windows"), ("altro", "macos")])
def test_not_declared_for_this_system(project_root, place, monkeypatch, declared, system):
    configure(project_root, plan(place) if declared else None, system)
    fake = Fake(monkeypatch, place)
    result = installertest.check(project_root)
    assert (result[0], codes(result), fake.calls) == ("not_run", ["NO_CHECKS_CONFIGURED"], [])
    assert result[2]["other_systems"] == (["macos"] if declared else [])


def test_update_not_declared(project_root, place, monkeypatch):
    configure(project_root, plan(place, update=None, verify_update=None))
    fake = Fake(monkeypatch, place)
    result = installertest.check(project_root)
    assert (result[0], codes(result)) == ("not_run", ["UPDATE_NOT_TESTED"])
    assert fake.calls == ["verify", "install", "verify", "uninstall"]


def test_update_not_declared_does_not_hide_a_failure(project_root, place, monkeypatch):
    configure(project_root, plan(place, update=None, verify_update=None))
    Fake(monkeypatch, place, keep="config.ini")
    result = installertest.check(project_root)
    assert result[0] == "fail" and set(codes(result)) == {"UPDATE_NOT_TESTED", "INSTALL_LEFTOVERS"}


@pytest.mark.parametrize("step", ALL)
def test_failed_step_stops(project_root, place, monkeypatch, step):
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place, **{step: {"returncode": 1603, "stderr": "errore, password=segretissima"}})
    result = installertest.check(project_root)
    assert (result[0], codes(result), result[1][0].where) == ("fail", ["INSTALL_FAILED"], step)
    assert [s["step"] for s in result[2]["steps"]] == STEPS[:STEPS.index(step) + 1]
    assert "1603" in result[1][0].message and "segretissima" not in str(result)


def test_restart_required(project_root, place, monkeypatch):
    """3010 per Windows vuol dire riuscito, ma da completare con un riavvio: lo provano i passi dopo."""
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place, install=3010, uninstall=3010)
    result = installertest.check(project_root)
    assert (result[0], codes(result), fake.calls) == ("pass", ["RESTART_REQUIRED"] * 2, CALLS)
    Fake(monkeypatch, place, uninstall=3010, keep="in-uso.dll")
    assert installertest.check(project_root)[0] == "fail"


@pytest.mark.parametrize("answers", [{"install": 1641}, {"verify": 3010}])
def test_other_codes_are_failures(project_root, place, monkeypatch, answers):
    configure(project_root, plan(place))
    Fake(monkeypatch, place, **answers)
    result = installertest.check(project_root)
    assert (result[0], codes(result)) == ("fail", ["INSTALL_FAILED"])


def test_restart_code_only_on_windows(project_root, place, monkeypatch):
    monkeypatch.setattr(codesign, "current_system", lambda: "linux")
    configure(project_root, plan(place), "linux")
    Fake(monkeypatch, place, install=3010)
    assert installertest.check(project_root)[0] == "fail"


@pytest.mark.parametrize("step", ALL)
@pytest.mark.parametrize("answer,code", [({"returncode": None, "timed_out": True}, "TOOL_TIMEOUT"),
                                         ({"returncode": None, "stderr": "elevazione"}, "TOOL_ERROR")])
def test_interrupted(project_root, place, monkeypatch, step, answer, code):
    configure(project_root, plan(place))
    Fake(monkeypatch, place, **{step: answer})
    result = installertest.check(project_root)
    assert (result[0], codes(result), result[1][0].where) == ("error", [code], step)


def test_missing_programs(project_root, place, monkeypatch):
    configure(project_root, plan(place))
    missing = {"returncode": None, "missing": True}
    Fake(monkeypatch, place, install=missing)
    shutil.rmtree(place, ignore_errors=True)
    result = installertest.check(project_root)
    assert (result[0], codes(result)) == ("not_run", ["TOOL_NOT_INSTALLED"])
    shutil.rmtree(place)
    Fake(monkeypatch, place, uninstall=missing)  # il programma che toglie l'app lo porta l'installer
    result = installertest.check(project_root)
    assert (result[0], codes(result), result[1][0].where) == ("fail", ["INSTALL_FAILED"], "uninstall")


def test_leftovers(project_root, place, monkeypatch):
    configure(project_root, plan(place))
    Fake(monkeypatch, place, keep="config.ini")
    result = installertest.check(project_root)
    assert (result[0], codes(result)) == ("fail", ["INSTALL_LEFTOVERS"])
    assert "config.ini" in result[1][0].message


def test_uninstaller_that_ends_later(project_root, place, monkeypatch):
    """I programmi di disinstallazione NSIS tornano subito e finiscono in un altro processo."""
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place, keep="uninst.exe")
    monkeypatch.setattr(installertest, "GRACE_S", 30.0)
    monkeypatch.setattr(installertest.time, "sleep", lambda s: shutil.rmtree(fake.place, ignore_errors=True))
    assert installertest.check(project_root)[0] == "pass"


def test_installer_that_does_nothing(project_root, place, monkeypatch):
    configure(project_root, plan(place))
    Fake(monkeypatch, place, creates=False)
    result = installertest.check(project_root)
    assert (result[0], codes(result), result[1][0].where) == ("fail", ["INSTALL_FAILED"], "verify")


@pytest.mark.parametrize("creates", [True, False])
def test_verification_that_creates_the_paths(project_root, place, monkeypatch, creates):
    """La verifica crea la cartella prima dell'installazione: la sua presenza non prova più l'installer."""
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place, creates=creates)

    def run(argv, *args, **kw):
        if argv[0] == "verify" and not place.exists():
            place.mkdir(parents=True)
            (place / "versione").write_text("1")  # la seconda volta la verifica riesce
            return tools.ToolRun("verify", argv, 1, "", "", False, False, False, 0)
        return fake(argv, *args, **kw)
    monkeypatch.setattr(tools, "run", run)
    result = installertest.check(project_root)
    assert (result[0], codes(result), result[1][0].where) == ("not_run", ["ENVIRONMENT_NOT_CLEAN"], "verify")
    assert fake.calls == [] and "verify" in result[1][0].message


def test_wrong_paths(project_root, place, monkeypatch):
    configure(project_root, plan(place, paths=[str(place), str(place.parent / "Dati")]))
    Fake(monkeypatch, place)
    result = installertest.check(project_root)
    assert (result[0], codes(result), result[1][0].where) == ("fail", ["INSTALL_FAILED"], "paths")


def test_already_there_before(project_root, place, monkeypatch):
    configure(project_root, plan(place))
    place.mkdir(parents=True)
    fake = Fake(monkeypatch, place)
    result = installertest.check(project_root)
    assert (result[0], codes(result), fake.calls) == ("not_run", ["ENVIRONMENT_NOT_CLEAN"], [])
    assert place.is_dir()  # non si cancella nulla


@pytest.mark.parametrize("changes", [
    {"install": None}, {"verify": None}, {"uninstall": None}, {"paths": None}, {"paths": []}, {"paths": "C:/x"},
    {"paths": [""]}, {"paths": ["relativo/x"]}, {"paths": ["//server/x"]}, {"paths": ["\\\\server\\x"]},
    {"paths": ["C:/a\x00b"]}, {"paths": ["C:/x"] * 51}, {"paths": ["%AVT_NON_ESISTE%/x"]}, {"paths": [3]},
    {"install": "msiexec /i app.msi"}, {"install": []}, {"install": ["a", 3]}, {"install": ["a", ""]},
    {"update": None}, {"verify_update": None}, {"verify_update": ["verify", "--silent"]},
    {"update": ["install", "--silent"]}, {"uninstall": ["%AVT_NON_ESISTE%/unins.exe"]}, {"pulisci": ["rm", "-rf"]},
    {"paths": ["%AVT_VUOTA%/x"]}, {"paths": ["%AVT_VUOTA%/"]}, {"paths": ["$AVT_VUOTA/x"]}, {"paths": ["${AVT_VUOTA}/x"]},
    {"paths": ["%AVT_SPAZI%/x"]}, {"uninstall": ["%AVT_VUOTA%/unins.exe"]}, {"paths": ["~/x"]}, {"paths": ["~altri/x"]}])
def test_bad_configuration(project_root, place, monkeypatch, changes):
    monkeypatch.setenv("AVT_VUOTA", "")  # vuota vale come assente: darebbe un percorso dalla radice del disco
    monkeypatch.setenv("AVT_SPAZI", "  ")
    monkeypatch.setenv("USERPROFILE", "")
    monkeypatch.setenv("HOME", "")
    configure(project_root, plan(place, **changes))
    fake = Fake(monkeypatch, place)
    with pytest.raises(AvtError) as err:
        installertest.check(project_root)
    assert err.value.code == "CONFIG_INVALID" and fake.calls == []


def test_configuration_is_checked_even_if_not_disposable(project_root, place, monkeypatch):
    monkeypatch.delenv("AVT_DISPOSABLE")
    configure(project_root, plan(place, install=None))
    with pytest.raises(AvtError):
        installertest.check(project_root)


@pytest.mark.parametrize("variable", ["%AVT_PROVA%", "$AVT_PROVA", "${AVT_PROVA}", "~"])
def test_variables_in_programs_and_paths(project_root, place, monkeypatch, variable):
    for name in ("AVT_PROVA", "USERPROFILE", "HOME"):
        monkeypatch.setenv(name, str(place.parent))
    configure(project_root, plan(place, paths=[f"{variable}/Ordini"], uninstall=["uninstall", f"{variable}/x"]))
    seen = []
    fake = Fake(monkeypatch, place)
    monkeypatch.setattr(tools, "run", lambda argv, *a, **k: seen.append(argv) or fake(argv, *a, **k))
    assert installertest.check(project_root)[0] == "pass"
    assert seen[-1][1] == f"{variable}/x"  # solo il programma si espande, gli argomenti restano come scritti


@pytest.mark.skipif(os.name != "nt", reason="percorsi di Windows")
def test_path_without_a_drive(project_root, place):
    configure(project_root, plan(place, paths=["\\Ordini"]))
    with pytest.raises(AvtError) as err:
        installertest.check(project_root)
    assert err.value.code == "CONFIG_INVALID"


def test_many_leftovers_are_bounded(project_root, place, monkeypatch):
    configure(project_root, plan(place))
    fake = Fake(monkeypatch, place)

    def run(argv, *args, **kw):
        out = fake(argv, *args, **kw)
        if argv[0] == "uninstall":
            place.mkdir(parents=True)
            for i in range(1200):
                (place / f"f{i}-{'n' * 60}").touch()
        return out
    monkeypatch.setattr(tools, "run", run)
    result = installertest.check(project_root)
    assert result[0] == "fail" and len(result[1][0].message) < 1000


SETUP = """
import pathlib, shutil, sys
place, step, value = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
if step == "scrivi":
    place.mkdir(exist_ok=True)
    (place / "versione").write_text(value)
elif step == "verifica":
    sys.exit((place / "versione").read_text() != value)
elif step == "togli":
    shutil.rmtree(place)
elif step == "crea" and not place.exists():  # una verifica che scrive: fallisce solo la prima volta
    place.mkdir()
    sys.exit(1)
"""


def everywhere(root, place, **changes):
    """Comandi innocui, uguali per ogni sistema: creano e tolgono una cartella del test."""
    (root / "setup.py").write_text(SETUP, encoding="utf-8")

    def run(*args):
        return [sys.executable, "setup.py", str(place), *args]
    declared = {"install": run("scrivi", "1"), "verify": run("verifica", "1"), "update": run("scrivi", "2"),
                "verify_update": run("verifica", "2"), "uninstall": run("togli", "-"), "paths": [str(place)], **changes}
    configure(root, declared)
    config = root / ".team-memory/config/project.yaml"
    config.write_text(json.dumps({"desktop": {"installer": dict.fromkeys(("windows", "macos", "linux"), declared)}}))
    return run


@pytest.mark.parametrize("env", [{"AVT_DISPOSABLE": None, "CLAUDECODE": None}, {"AVT_DISPOSABLE": "1", "CLAUDECODE": "1"},
                                 {"AVT_DISPOSABLE": None, "CLAUDECODE": "1"}])
def test_script_never_installs_here(project_root, tmp_path, run_script, env):
    everywhere(project_root, tmp_path / "Ordini")
    code, out = run_script(SCRIPT, env=env)
    assert (code, out["status"], out["details"][0]["code"]) == (3, "not_run", "ENVIRONMENT_NOT_DISPOSABLE")
    assert out["steps"] == [] and not (tmp_path / "Ordini").exists()
    code, out = run_script(SCRIPT, "--disposable", env=env)  # nessuna opzione la sostituisce
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID" and not (tmp_path / "Ordini").exists()


def test_script_with_harmless_commands(project_root, tmp_path, run_script):
    """Il ciclo intero con processi veri e un installer finto."""
    place, env = tmp_path / "Ordini", {"AVT_DISPOSABLE": "1", "CLAUDECODE": None}
    run = everywhere(project_root, place)
    code, out = run_script(SCRIPT, env=env)
    assert (code, out["status"], [s["step"] for s in out["steps"]]) == (0, "pass", STEPS) and not place.exists()
    nothing = run("nulla", "a")
    everywhere(project_root, place, verify=nothing, update=run("nulla", "b"), verify_update=run("nulla", "c"))
    code, out = run_script(SCRIPT, env=env)
    assert (code, out["details"][0]["code"], place.exists()) == (1, "VERIFY_PROVES_NOTHING", False)
    everywhere(project_root, place, verify=run("crea", "-"), install=run("nulla", "a"))
    code, out = run_script(SCRIPT, env=env)
    assert (code, out["details"][0]["code"], len(out["steps"])) == (3, "ENVIRONMENT_NOT_CLEAN", 1)
