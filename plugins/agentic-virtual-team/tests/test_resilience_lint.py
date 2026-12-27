"""`resilience-lint.py`: le regole Semgrep della skill e il loro uso con l'adattatore."""
import json
import re
import shutil

import pytest
import yaml
from conftest import PLUGIN_ROOT

from avt import resilience, tools
from fakes import FakeRunner

SCRIPT = "skills/integration-engineering/scripts/resilience-lint.py"
RULES = yaml.safe_load(resilience.RULES_FILE.read_text(encoding="utf-8"))["rules"]
EXAMPLES = resilience.RULES_FILE.parent
SUFFIX = {"python": [".py"], "javascript": [".js", ".ts"]}
MARK = re.compile(r"(?:#|//) (ruleid|ok): ([a-z-]+)")


def _marks(suffix):
    """{(ruleid|ok, regola, riga successiva al commento)} di un file di esempi."""
    lines = (EXAMPLES / f"resilience{suffix}").read_text(encoding="utf-8").splitlines()
    return {(m[1], m[2], n + 1) for n, line in enumerate(lines, 1) if (m := MARK.search(line))}


def _out(*results, errors=(), scanned=("a.py",)):
    return json.dumps({"errors": list(errors), "paths": {"scanned": list(scanned)}, "results": [
        {"check_id": f"rules.{rule}", "path": path, "start": {"line": line},
         "extra": {"severity": "ERROR", "message": message}}
        for rule, path, line, message in results]})


# ---------------------------------------------------------------- regole

def test_rules_shape():
    assert len({r["id"] for r in RULES}) == len(RULES)
    for rule in RULES:
        assert set(rule) - {"patterns", "pattern-either", "pattern"} == {
            "id", "languages", "severity", "message"}
        assert rule["languages"] in (["python"], ["javascript", "typescript"])
        code = rule["message"].split(":")[0]
        assert code in resilience.CODES
        assert rule["id"].startswith(code.lower().replace("_", "-"))
    for language in SUFFIX:
        own = {r["message"].split(":")[0] for r in RULES if language in r["languages"]}
        assert own == set(resilience.CODES)


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r["id"])
def test_every_rule_has_good_and_bad_examples(rule):
    for suffix in SUFFIX[rule["languages"][0]]:
        kinds = {kind for kind, name, _ in _marks(suffix) if name == rule["id"]}
        assert kinds == {"ruleid", "ok"}, suffix


@pytest.mark.parametrize("suffix,kind,rule,text", [
    (".py", "ruleid", "no-timeout-python-requests", "requests.delete(url, timeout=None)"),
    (".py", "ruleid", "no-timeout-python-requests", "session.get(url, timeout=None)"),
    (".py", "ruleid", "no-timeout-python-aiohttp", "aiohttp.ClientSession(timeout=None)"),
    (".py", "ruleid", "unhandled-error-python-status", "return response.json()"),
    (".js", "ruleid", "no-timeout-js-axios", "axios(url)"),
    (".js", "ruleid", "no-timeout-js-axios", "axios({ url })"),
    (".js", "ok", "no-timeout-js-axios", "axios({ url, timeout: 5000 })"),
    (".js", "ruleid", "unhandled-error-js-status", "return response.json()"),
])
def test_examples_cover(suffix, kind, rule, text):
    lines = (EXAMPLES / f"resilience{suffix}").read_text(encoding="utf-8").splitlines()
    assert any(text in lines[n - 1] for k, name, n in _marks(suffix) if (k, name) == (kind, rule))


def test_retry_rule_exclusions():
    """Un limite scritto con `raise X from Y`, l'input utente e l'uscita a condizione."""
    rule = next(r for r in RULES if r["id"] == "unbounded-retry-python-loop")
    excluded = "\n".join(p["pattern-not"] for p in rule["patterns"] if "pattern-not" in p)
    for text in ("raise $X from $Y", "input(...)", "if $C:"):
        assert text in excluded
    swallowed = next(r for r in RULES if r["id"] == "unhandled-error-python-swallowed")
    assert "except $E as $N:" in str(swallowed)


def test_examples_name_only_known_rules():
    names = {r["id"] for r in RULES}
    assert {name for s in (".py", ".js", ".ts") for _, name, _ in _marks(s)} <= names


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep non installato")
@pytest.mark.parametrize("suffix", [".py", ".js", ".ts"])
def test_rules_with_real_semgrep(tmp_path, suffix):
    name = f"resilience{suffix}"
    shutil.copy(EXAMPLES / name, tmp_path / name)
    shutil.copy(resilience.RULES_FILE, tmp_path / "rule.yaml")
    run = tools.run(["semgrep", "scan", "--json", "--metrics=off", "--disable-version-check",
                     "--disable-nosem", "--config", "rule.yaml", name], tmp_path, 300)
    data = json.loads(run.stdout)
    assert data["errors"] == []
    hits = {(r["check_id"].split(".")[-1], r["start"]["line"]) for r in data["results"]}
    assert hits == {(rule, line) for kind, rule, line in _marks(suffix) if kind == "ruleid"}


# ---------------------------------------------------------------- script

@pytest.fixture
def code(project_root):
    (project_root / "a.py").write_text("import requests\nrequests.get('x')\n", encoding="utf-8")
    (project_root / "b.ts").write_text("fetch('x')\n", encoding="utf-8")
    return project_root


def test_findings_become_codes(code, monkeypatch):
    fake = FakeRunner(monkeypatch).set("semgrep", returncode=0, stdout=_out(
        ("no-timeout-python-requests", "a.py", 2, "NO_TIMEOUT: manca il timeout"),
        ("unhandled-error-js-catch", "b.ts", 1, "UNHANDLED_ERROR: errore ignorato"), scanned=["a.py", "./b.ts"]))
    status, details, extra = resilience.lint(code, ["a.py", "b.ts"])
    assert status == "fail" and extra["files_checked"] == 2
    assert [(d.code, d.severity, d.message, d.where) for d in details] == [
        ("NO_TIMEOUT", "error", "manca il timeout", "a.py:2"),
        ("UNHANDLED_ERROR", "error", "errore ignorato", "b.ts:1")]
    argv = fake.argvs("semgrep")[0]
    configs = [argv[i + 1] for i, a in enumerate(argv) if a == "--config"]
    assert len(configs) == 1 and configs[0].endswith(".yml") and "--metrics=off" in argv


def test_project_rules_are_not_mixed_in(code, monkeypatch):
    cfg = code / ".team-memory/config"
    cfg.mkdir(parents=True)
    (code / "mie.yml").write_text("rules: []\n", encoding="utf-8")
    (cfg / "project.yaml").write_text("checks: {semgrep_rules: [mie.yml]}\n", encoding="utf-8")
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_out())
    assert resilience.lint(code, ["a.py"])[0] == "pass"
    assert fake.argvs("semgrep")[0].count("--config") == 1


def test_missing_semgrep_is_not_run(code, monkeypatch):
    FakeRunner(monkeypatch)
    status, details, _ = resilience.lint(code, ["a.py"])
    assert status == "not_run" and [d.code for d in details] == ["TOOL_NOT_INSTALLED"]


@pytest.mark.parametrize("spec,expected", [
    ({"returncode": 7, "stderr": "bad"}, "RULES_INVALID"), ({"returncode": 2}, "TOOL_ERROR"),
    ({"stdout": "x"}, "TOOL_ERROR"), ({"timed_out": True, "returncode": None}, "TOOL_TIMEOUT")])
def test_tool_faults(code, monkeypatch, spec, expected):
    FakeRunner(monkeypatch).set("semgrep", **spec)
    status, details, _ = resilience.lint(code, ["a.py"])
    assert status == "error" and details[0].code == expected


def test_other_languages_are_declared(code, monkeypatch):
    (code / "c.go").write_text("package a\n", encoding="utf-8")
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_out())
    status, details, _ = resilience.lint(code, ["a.py", "c.go"])
    assert status == "pass" and [(d.code, d.where) for d in details] == [("FILE_SKIPPED", "c.go")]
    status, details, _ = resilience.lint(code, ["c.go"])
    assert status == "not_run" and [d.code for d in details] == ["FILE_SKIPPED", "NO_FILES"]
    assert len(fake.calls) == 1


@pytest.mark.parametrize("out", [_out(), json.dumps({"results": [], "errors": []}),
                                 json.dumps({"results": [], "paths": {"scanned": [None]}})])
def test_files_semgrep_did_not_scan(code, monkeypatch, out):
    FakeRunner(monkeypatch).set("semgrep", stdout=out)
    status, details, extra = resilience.lint(code, ["b.ts"])
    assert status == "not_run" and extra["files_checked"] == 0
    assert [(d.code, d.where) for d in details] == [("FILE_SKIPPED", "b.ts")]
    assert "b.ts" in resilience.summary(status, details, extra)


def test_module_typescript_is_refused(code, monkeypatch):
    (code / "c.mts").write_text("fetch('x')\n", encoding="utf-8")
    FakeRunner(monkeypatch).set("semgrep", stdout=_out(scanned=["c.mts"]))
    status, details, _ = resilience.lint(code, ["c.mts"])
    assert status == "not_run" and [d.code for d in details] == ["FILE_SKIPPED", "NO_FILES"]


def test_huge_file_is_declared(code, monkeypatch):
    (code / "g.py").write_text("#" * 5_300_000, encoding="utf-8")
    FakeRunner(monkeypatch).set("semgrep", stdout=_out())
    status, details, _ = resilience.lint(code, ["g.py"])
    assert status == "not_run" and [d.code for d in details] == ["FILE_SKIPPED", "NO_FILES"]


@pytest.mark.parametrize("name,expected", [
    ("../x.py", "INPUT_OUTSIDE_ROOT"), ("manca.py", "PATH_NOT_FOUND"), ("", "PATH_NOT_FOUND")])
def test_bad_paths(code, run_script, name, expected):
    exit_code, out = run_script(SCRIPT, "--files", "a.py", name)
    assert exit_code == 1 and out["details"][0]["code"] == expected


def test_link_is_refused(code, run_script, tmp_path):
    (tmp_path / "fuori.py").write_text("", encoding="utf-8")
    try:
        (code / "l.py").symlink_to(tmp_path / "fuori.py")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    assert run_script(SCRIPT, "--files", "l.py")[1]["details"][0]["code"] == "INPUT_UNREADABLE"


def test_script_without_semgrep(code, run_script):
    cfg = code / ".team-memory/config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text("tools: {semgrep: [semgrep-che-non-esiste-avt]}\n",
                                      encoding="utf-8")
    exit_code, out = run_script(SCRIPT, "--files", "a.py")
    assert exit_code == 3 and out["status"] == "not_run"
    assert (PLUGIN_ROOT / SCRIPT).is_file()
