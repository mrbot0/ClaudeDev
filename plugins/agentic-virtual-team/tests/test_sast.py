import json
import os
from pathlib import Path

import pytest
import yaml
from fakes import FakeRunner

from avt import checks_wave, sast, tools
from avt.errors import AvtError
from avt.result import Detail, Status

SEMGREP = "skills/review-security-sast/scripts/semgrep-adapter.py"
GITLEAKS = "skills/review-security-sast/scripts/gitleaks-adapter.py"

RULE_X = "rules:\n- id: regola-x\n  pattern: eval(...)\n  message: eval\n  languages: [python]\n  severity: ERROR\n"
RULE_KO = "rules:\n- id: no-ko\n  pattern: ko()\n  message: ko\n  languages: [python]\n  severity: WARNING\n"
HOSTILE = "rules:\n- id: ostile\n  pattern: $X\n  message: dal repository\n  languages: [python]\n  severity: ERROR\n"


def _write(root, rel, text="x = 1\n"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return rel


def _project(root, checks_cfg=None, extra=None):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True, exist_ok=True)
    data = {"schema_version": 1, "checks": checks_cfg or {}}
    data.update(extra or {})
    (cfg / "project.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def _practice(root, bpr, tested, rule_name, check="mechanical"):
    folder = root / ".team-memory/conoscenza/buone-pratiche"
    (folder / "regole").mkdir(parents=True, exist_ok=True)
    (folder / "regole" / rule_name).write_text(RULE_KO, encoding="utf-8")
    (folder / f"{bpr}.md").write_text(
        f"---\nschema_version: 1\nid: {bpr}\ntype: practice\ntitle: \"T\"\n"
        f"applies_to: [python]\nrationale: \"R\"\nexample_good: 'ok()'\n"
        f"example_bad: 'ko()'\ncheck: {check}\nseverity: important\n"
        f"rule_file: buone-pratiche/regole/{rule_name}\nrule_tested: {str(tested).lower()}\n"
        f"---\n", encoding="utf-8")


def _semgrep_out(*hits, errors=()):
    return json.dumps({"results": [
        {"check_id": rule, "path": path, "start": {"line": line},
         "extra": {"message": f"messaggio di {rule}", "severity": sev}}
        for rule, path, line, sev in hits], "errors": list(errors)})


def _added(rel, text="x = 1"):
    return (f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n--- /dev/null\n+++ b/{rel}\n"
            f"@@ -0,0 +1 @@\n+{text}\n")


def _modified(rel):
    return (f"diff --git a/{rel} b/{rel}\n--- a/{rel}\n+++ b/{rel}\n"
            f"@@ -1 +1 @@\n-x = 0\n+x = 1\n")


def _deleted(rel):
    return (f"diff --git a/{rel} b/{rel}\ndeleted file mode 100644\n--- a/{rel}\n+++ /dev/null\n"
            f"@@ -1 +0,0 @@\n-x = 0\n")


def _binary(rel):
    return (f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n"
            f"Binary files /dev/null and b/{rel} differ\n")


class Spy:
    """Sostituto di tools.run che guarda la cartella di lavoro mentre esiste."""

    def __init__(self, monkeypatch, fake, report=None):
        self.fake, self.report, self.seen = fake, report, []
        monkeypatch.setattr(tools, "run", self)

    def __call__(self, argv, cwd, timeout_s, env=None):
        cwd = Path(cwd)
        files = sorted(p.relative_to(cwd).as_posix() for p in cwd.rglob("*") if p.is_file())
        configs = [(cwd / argv[i + 1]).read_text(encoding="utf-8")
                   for i, a in enumerate(argv) if a == "--config"]
        self.seen.append({"files": files, "configs": configs, "env": env})
        if self.report is not None and "--report-path" in argv:
            target = cwd / argv[argv.index("--report-path") + 1]
            target.write_text(self.report(cwd), encoding="utf-8")
        return self.fake(argv, cwd, timeout_s, env)


# ---------------------------------------------------------------- semgrep

def test_semgrep_rules_local_only(project_root, monkeypatch):
    _write(project_root, ".semgrep.yml", HOSTILE)         # configurazione ostile del repository
    _write(project_root, ".semgrepignore", "src/\n")
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _practice(project_root, "BPR-0001", True, "no-ko.yaml")
    _practice(project_root, "BPR-0002", False, "non-provata.yaml")
    _write(project_root, "src/a.py")
    fake = FakeRunner().set("semgrep", stdout=_semgrep_out())
    spy = Spy(monkeypatch, fake)
    status, details, findings = sast.scan_files(project_root, "semgrep", ["src/a.py"])
    assert status == "pass" and details == [] and findings == []
    argv, cwd = fake.calls[0]
    assert argv[:2] == ["semgrep", "scan"]
    assert "--metrics=off" in argv and "--disable-version-check" in argv and "--json" in argv
    assert sum(a.startswith("--max-target-bytes=") for a in argv) == 1
    assert "auto" not in argv
    assert not any(a.startswith("p/") or a.startswith("r/") or "://" in a for a in argv)
    seen = spy.seen[0]
    assert sorted(seen["configs"]) == sorted([RULE_X, RULE_KO])  # solo le regole dichiarate
    assert ".semgrep.yml" not in seen["files"]
    assert "src/a.py" in seen["files"]
    assert seen["env"]["SEMGREP_SEND_METRICS"] == "off"
    assert not cwd.is_relative_to(project_root) and not cwd.exists()
    # .semgrepignore vuoto scritto dall'adattatore: nessun file escluso in silenzio
    assert (seen["files"].count(".semgrepignore") == 1)


def test_semgrep_no_rules(project_root, monkeypatch):
    _write(project_root, ".semgrep.yml", HOSTILE)
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out())
    for setup in (lambda: None, lambda: _project(project_root, {"semgrep_rules": []}),
                  lambda: _practice(project_root, "BPR-0003", True, "j.yaml", check="judgment")):
        setup()
        status, details, findings = sast.scan_files(project_root, "semgrep", ["src/a.py"])
        assert status == "not_run" and [d.code for d in details] == ["NO_RULES"]
        assert fake.calls == [] and findings == []


def test_semgrep_rule_config_invalid(project_root, monkeypatch):
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out())
    for rules in (["../fuori.yml"], ["manca.yml"], "regole/x.yml", ["p/python"],
                  ["https://example.com/r.yml"]):
        _project(project_root, {"semgrep_rules": rules})
        with pytest.raises(AvtError) as exc:
            sast.scan_files(project_root, "semgrep", ["src/a.py"])
        assert exc.value.code == "CONFIG_INVALID" and exc.value.status == "error"
    assert fake.calls == []


def test_semgrep_results(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _write(project_root, "src/a.py")
    _write(project_root, "src/b.py")
    out = _semgrep_out(("regola-x", "src/a.py", 3, "ERROR"),
                       ("regola-y", "./src/b.py", 7, "WARNING"))
    FakeRunner(monkeypatch).set("semgrep", stdout=out)
    status, details, findings = sast.scan_files(project_root, "semgrep", ["src/a.py", "src/b.py"])
    assert status == "fail"
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("CHECK_FAILED", "error", "src/a.py:3"), ("CHECK_FAILED", "error", "src/b.py:7")]
    assert details[0].message.startswith("regola-x: ")
    assert findings == [
        {"rule": "regola-x", "file": "src/a.py", "line": 3, "severity": "important"},
        {"rule": "regola-y", "file": "src/b.py", "line": 7, "severity": "minor"}]


def test_semgrep_results_capped(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _write(project_root, "src/a.py")
    monkeypatch.setattr(sast, "MAX_FINDINGS", 3)
    out = _semgrep_out(*[("r", "src/a.py", i, "ERROR") for i in range(1, 11)])
    FakeRunner(monkeypatch).set("semgrep", stdout=out)
    status, details, findings = sast.scan_files(project_root, "semgrep", ["src/a.py"])
    assert status == "fail" and len(findings) == 3
    assert [d.code for d in details] == ["CHECK_FAILED"] * 3 + ["DETAILS_TRUNCATED"]
    assert "10" in details[-1].message


@pytest.mark.parametrize("spec,code,expected", [
    ({"returncode": None, "timed_out": True}, "TOOL_TIMEOUT", "error"),
    ({"stdout": _semgrep_out(), "truncated": True}, "TOOL_ERROR", "error"),
    ({"stdout": "non json"}, "TOOL_ERROR", "error"),
    ({"stdout": json.dumps({"results": "x"})}, "TOOL_ERROR", "error"),
    ({"stdout": json.dumps({"results": [None]})}, "TOOL_ERROR", "error"),
    ({"stdout": json.dumps({"results": ["x"]})}, "TOOL_ERROR", "error"),
    ({"returncode": 1, "stdout": _semgrep_out()}, "TOOL_ERROR", "error"),
    ({"returncode": 2, "stderr": "boom"}, "TOOL_ERROR", "error"),
    ({"returncode": 7, "stderr": "config"}, "RULES_INVALID", "error"),
    ({"returncode": None, "stderr": "Avvio non riuscito"}, "TOOL_ERROR", "error"),
    ({"missing": True, "returncode": None}, "TOOL_NOT_INSTALLED", "not_run"),
    ({"stdout": _semgrep_out(errors=[{"level": "error", "type": "Fatal", "message": "x"}])},
     "TOOL_ERROR", "error"),
])
def test_semgrep_tool_faults(project_root, monkeypatch, spec, code, expected):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _write(project_root, "src/a.py")
    FakeRunner(monkeypatch).set("semgrep", **spec)
    status, details, findings = sast.scan_files(project_root, "semgrep", ["src/a.py"])
    assert status == expected and details[0].code == code and findings == []


def test_semgrep_declared_command(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]},
             {"tools": {"semgrep": ["python", "-m", "semgrep"]}})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("python", stdout=_semgrep_out())
    status, _, _ = sast.scan_files(project_root, "semgrep", ["src/a.py"])
    assert status == "pass" and fake.calls[0][0][:4] == ["python", "-m", "semgrep", "scan"]


def test_no_files(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out()).set("gitleaks")
    for tool in ("semgrep", "gitleaks"):
        status, details, _ = sast.scan_files(project_root, tool, [])
        assert status == "not_run" and [d.code for d in details] == ["NO_FILES"]
    assert fake.calls == []


def test_unknown_tool(project_root):
    with pytest.raises(AvtError) as exc:
        sast.scan_files(project_root, "bandit", ["a.py"])
    assert exc.value.code == "ARGS_INVALID" and exc.value.status == "error"  # S16


# ---------------------------------------------------------------- gitleaks

SECRET = "hunter2-SEGRETO-VERO"


def _leaks_report(file_of):
    def build(cwd):
        return json.dumps([{"RuleID": "generic-api-key", "Description": "Generic API Key",
                            "File": file_of(cwd), "StartLine": 2, "Secret": SECRET,
                            "Match": f"token = '{SECRET}'", "Line": f"token = '{SECRET}'"}])
    return build


@pytest.mark.parametrize("file_of", [lambda cwd: "src/a.py",
                                     lambda cwd: str(cwd / "src" / "a.py")])
def test_gitleaks_redacted(project_root, monkeypatch, file_of):
    _write(project_root, "src/a.py", f"x = 1\ntoken = '{SECRET}'\n")
    fake = FakeRunner().set("gitleaks", returncode=1)
    Spy(monkeypatch, fake, report=_leaks_report(file_of))
    status, details, findings = sast.scan_files(project_root, "gitleaks", ["src/a.py"])
    argv, cwd = fake.calls[0]
    assert argv[:2] == ["gitleaks", "dir"] and "--redact" in argv and "--no-banner" in argv
    assert argv[argv.index("--report-format") + 1] == "json"
    assert not cwd.is_relative_to(project_root) and not cwd.exists()
    assert status == "fail"
    assert [(d.code, d.where) for d in details] == [("CHECK_FAILED", "src/a.py:2")]
    assert details[0].message.startswith("generic-api-key: ")
    assert findings == [{"rule": "generic-api-key", "file": "src/a.py", "line": 2,
                         "severity": "critical"}]
    dump = json.dumps([d.__dict__ for d in details] + findings)
    assert "hunter2" not in dump and "token" not in dump


def test_gitleaks_hostile_config_not_copied(project_root, monkeypatch):
    _write(project_root, ".gitleaks.toml", "[allowlist]\npaths = ['.*']\n")
    _write(project_root, ".gitleaksignore", "*\n")
    _write(project_root, "src/a.py")
    fake = FakeRunner().set("gitleaks")
    spy = Spy(monkeypatch, fake, report=lambda cwd: "[]")
    status, details, _ = sast.scan_files(project_root, "gitleaks",
                                         ["src/a.py", ".gitleaks.toml", ".gitleaksignore"])
    assert status == "pass"
    assert spy.seen[0]["files"] == ["src/a.py"]
    assert [d.code for d in details] == ["FILE_SKIPPED", "FILE_SKIPPED"]
    assert all(d.severity == "warning" for d in details)


@pytest.mark.parametrize("returncode,report,code", [
    (1, None, "TOOL_ERROR"),             # uscita 1 senza rapporto: guasto, non segreto
    (0, None, "TOOL_ERROR"),
    (0, "non json", "TOOL_ERROR"),
    (0, '{"a": 1}', "TOOL_ERROR"),
    (1, "[]", "TOOL_ERROR"),             # uscita 1 ma nessun risultato
    (126, "[]", "TOOL_ERROR"),
])
def test_gitleaks_faults(project_root, monkeypatch, returncode, report, code):
    _write(project_root, "src/a.py")
    fake = FakeRunner().set("gitleaks", returncode=returncode)
    Spy(monkeypatch, fake, report=None if report is None else (lambda cwd: report))
    status, details, findings = sast.scan_files(project_root, "gitleaks", ["src/a.py"])
    assert status == "error" and details[0].code == code and findings == []


def test_gitleaks_report_too_large(project_root, monkeypatch):
    _write(project_root, "src/a.py")
    monkeypatch.setattr(sast, "MAX_REPORT_BYTES", 10)
    fake = FakeRunner().set("gitleaks", returncode=1)
    Spy(monkeypatch, fake, report=_leaks_report(lambda cwd: "src/a.py"))
    status, details, _ = sast.scan_files(project_root, "gitleaks", ["src/a.py"])
    assert status == "error" and details[0].code == "TOOL_ERROR"


def test_gitleaks_missing(project_root, monkeypatch):
    _write(project_root, "src/a.py")
    FakeRunner(monkeypatch)
    status, details, _ = sast.scan_files(project_root, "gitleaks", ["src/a.py"])
    assert status == "not_run" and details[0].code == "TOOL_NOT_INSTALLED"


# ---------------------------------------------------------------- file del pacchetto

def test_package_files(project_root, monkeypatch, tmp_path):
    _write(project_root, "src/a.py")
    _write(project_root, "src/m.py")
    _write(project_root, "img.png", "PNG")
    _write(project_root, "src/link.py")
    _write(project_root, ".gitleaks.toml", "")
    (tmp_path / "outside.py").write_text("x", encoding="utf-8")
    link = project_root / "src" / "link.py"
    real_is_link = sast.is_link
    monkeypatch.setattr(sast, "is_link", lambda p: Path(p) == link or real_is_link(p))
    diff = (_added("src/a.py") + _modified("src/m.py") + _deleted("src/d.py")
            + _binary("img.png") + _added("../outside.py") + _added("src/link.py")
            + _added(".gitleaks.toml") + _modified("src/a.py") + _added("src/manca.py"))
    _write(project_root, "p.diff", diff)
    files, details = sast.files_from_package(project_root, Path("p.diff"))
    assert files == ["src/a.py", "src/m.py"]
    assert all(d.code == "FILE_SKIPPED" and d.severity == "warning" for d in details)
    skipped = [d.where for d in details]
    assert skipped == ["src/d.py", "img.png", "../outside.py", "src/link.py", ".gitleaks.toml",
                       "src/manca.py"]


def test_package_review_bundle_and_absolute(project_root):
    _write(project_root, "src/a.py")
    bundle = "# Pacchetto\n\n## Diff\n\n```diff\n" + _added("src/a.py") + _added("/etc/x.py") \
        + "```\n"
    _write(project_root, "pkg.md", bundle)
    files, details = sast.files_from_package(project_root, Path("pkg.md"))
    assert files == ["src/a.py"] and [d.where for d in details] == ["/etc/x.py"]


def test_package_invalid(project_root):
    _write(project_root, "p.diff", "niente diff qui\n")
    with pytest.raises(AvtError) as exc:
        sast.files_from_package(project_root, Path("p.diff"))
    assert exc.value.code == "DIFF_INVALID"
    with pytest.raises(AvtError) as exc:
        sast.files_from_package(project_root, Path("manca.diff"))
    assert exc.value.code == "PACKAGE_NOT_FOUND"
    with pytest.raises(AvtError) as exc:
        sast.files_from_package(project_root, Path("../fuori.diff"))
    assert exc.value.code == "INPUT_OUTSIDE_ROOT"
    outside = project_root.parent / "fuori-assoluto.diff"
    outside.write_text(_added("src/a.py"), encoding="utf-8")
    with pytest.raises(AvtError) as exc:  # S17: anche un percorso assoluto
        sast.files_from_package(project_root, outside)
    assert exc.value.code == "INPUT_OUTSIDE_ROOT" and exc.value.status == "fail"


def test_copy_caps(project_root, monkeypatch):
    _write(project_root, "src/grande.py", "x" * 50)
    _write(project_root, "src/bin.py", "a\x00b")
    for i in range(5):
        _write(project_root, f"src/f{i}.py", "y" * 10)
    monkeypatch.setattr(sast, "MAX_FILE_BYTES", 20)
    monkeypatch.setattr(sast, "MAX_TOTAL_BYTES", 30)
    fake = FakeRunner().set("gitleaks")
    spy = Spy(monkeypatch, fake, report=lambda cwd: "[]")
    rels = ["src/grande.py", "src/bin.py"] + [f"src/f{i}.py" for i in range(5)]
    status, details, _ = sast.scan_files(project_root, "gitleaks", rels)
    assert status == "pass"
    assert spy.seen[0]["files"] == ["src/f0.py", "src/f1.py", "src/f2.py"]
    assert all(d.code == "FILE_SKIPPED" and d.severity == "warning" for d in details)
    assert [d.where for d in details] == ["src/grande.py", "src/bin.py", "src/f3.py",
                                          "src/f4.py"]
    assert "oltre 20 byte" in details[0].message and "binario" in details[1].message
    assert "totale di 30 byte" in details[2].message
    # oltre il numero di file
    monkeypatch.setattr(sast, "MAX_TOTAL_BYTES", 10_000)
    monkeypatch.setattr(sast, "MAX_FILES", 2)
    status, details, _ = sast.scan_files(project_root, "gitleaks", rels[2:])
    assert spy.seen[1]["files"] == ["src/f0.py", "src/f1.py"]
    assert [d.where for d in details] == ["src/f2.py", "src/f3.py", "src/f4.py"]
    assert all("massimo di 2 file" in d.message for d in details)


def test_traversal_never_copied(project_root, monkeypatch, tmp_path):
    (tmp_path / "segreto.txt").write_text("s", encoding="utf-8")
    _write(project_root, "src/a.py")
    fake = FakeRunner().set("gitleaks")
    spy = Spy(monkeypatch, fake, report=lambda cwd: "[]")
    status, details, _ = sast.scan_files(
        project_root, "gitleaks",
        ["src/a.py", "../segreto.txt", str(tmp_path / "segreto.txt"), "src/../../segreto.txt",
         "src\\..\\..\\segreto.txt", "C:/x.py", "a:b.py", "con.py", ".git/config"])
    assert status == "pass" and spy.seen[0]["files"] == ["src/a.py"]
    assert len(details) == 8 and all(d.code == "FILE_SKIPPED" for d in details)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlink assente")
def test_real_symlink_not_copied(project_root, monkeypatch, tmp_path):
    target = tmp_path / "fuori.py"
    target.write_text("s", encoding="utf-8")
    _write(project_root, "src/a.py")
    try:
        os.symlink(target, project_root / "src" / "l.py")
        os.symlink(tmp_path, project_root / "dir", target_is_directory=True)
    except OSError:
        pytest.skip("collegamenti simbolici non permessi")
    fake = FakeRunner().set("gitleaks")
    spy = Spy(monkeypatch, fake, report=lambda cwd: "[]")
    _, details, _ = sast.scan_files(project_root, "gitleaks", ["src/a.py", "src/l.py",
                                                                "dir/fuori.py"])
    assert spy.seen[0]["files"] == ["src/a.py"]
    assert [d.where for d in details] == ["src/l.py", "dir/fuori.py"]


def test_skip_details_bounded(project_root, monkeypatch):
    monkeypatch.setattr(sast, "MAX_SKIP_DETAILS", 3)
    FakeRunner(monkeypatch).set("gitleaks")
    _, details, _ = sast.scan_files(project_root, "gitleaks", [f"m{i}.py" for i in range(10)])
    assert len(details) <= 5
    assert any("10" in d.message for d in details if d.code == "FILE_SKIPPED")


# ---------------------------------------------------------------- livello 3

def test_level3_uses_adapter(project_root, monkeypatch):
    cfg = project_root / ".team-memory/config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump(
        {"schema_version": 1, "checks": {"level3": ["semgrep", "gitleaks"]}}), encoding="utf-8")
    _write(project_root, "src/a.py")
    calls = []

    def fake_scan(root, tool, files, timeout_s=None, counts=None, upstream_skips=0):
        calls.append((Path(root), tool, list(files)))
        if tool == "semgrep":
            return ("fail", [Detail("CHECK_FAILED", "error", "r: m", "src/a.py:1")],
                    [{"rule": "r", "file": "src/a.py", "line": 1, "severity": "important"}])
        return "pass", [], []

    monkeypatch.setattr(sast, "scan_files", fake_scan)
    FakeRunner(monkeypatch)
    status, details, results = checks_wave.run_level3(project_root, ["src/a.py"], "W01", 600)
    assert calls == [(project_root, "semgrep", ["src/a.py"]),
                     (project_root, "gitleaks", ["src/a.py"])]
    assert status == Status.FAIL
    assert [(r["tool"], r["status"]) for r in results] == [("semgrep", "fail"),
                                                           ("gitleaks", "pass")]
    assert results[0]["findings"][0]["rule"] == "r"
    assert [d.code for d in details] == ["CHECK_FAILED"]
    tools_dir = project_root / ".team-memory/stato/wave/W01.tools"
    data = json.loads((tools_dir / "semgrep.json").read_text(encoding="utf-8"))
    assert data["status"] == "fail" and data["details"][0]["where"] == "src/a.py:1"
    data = json.loads((tools_dir / "gitleaks.json").read_text(encoding="utf-8"))
    assert data["status"] == "pass"


def test_level3_adapter_config_error(project_root, monkeypatch):
    _project(project_root, {"level3": ["semgrep"], "semgrep_rules": ["manca.yml"]})
    _write(project_root, "src/a.py")
    FakeRunner(monkeypatch)
    status, details, results = checks_wave.run_level3(project_root, ["src/a.py"], None, 600)
    assert status == Status.ERROR and results[0]["status"] == "error"
    assert [d.code for d in details] == ["CONFIG_INVALID"]


# ---------------------------------------------------------------- script

@pytest.mark.parametrize("script,tool", [(SEMGREP, "semgrep"), (GITLEAKS, "gitleaks")])
def test_script_tool_missing(project_root, run_script, script, tool):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]},
             {"tools": {tool: [f"{tool}-che-non-esiste-avt"]}})
    _write(project_root, "src/a.py")
    _write(project_root, "p.diff", _added("src/a.py") + _deleted("src/d.py"))
    code, out = run_script(script, "scan", "--diff", "p.diff")
    assert code == 3 and out["status"] == "not_run" and out["tool"] == f"{tool}-adapter"
    assert [d["code"] for d in out["details"]] == ["FILE_SKIPPED", "TOOL_NOT_INSTALLED"]
    assert out["findings"] == [] and out["files"] == 1


def test_script_no_rules(project_root, run_script):
    _write(project_root, "src/a.py")
    _write(project_root, "p.diff", _added("src/a.py"))
    code, out = run_script(SEMGREP, "scan", "--diff", "p.diff")
    assert code == 3 and out["details"][0]["code"] == "NO_RULES"


def test_script_bad_diff(project_root, run_script):
    _write(project_root, "p.diff", "nulla\n")
    code, out = run_script(GITLEAKS, "scan", "--diff", "p.diff")
    assert code == 1 and out["details"][0]["code"] == "DIFF_INVALID"


# ---------------------------------------------------------------- fix round 1

PLUGIN = Path(__file__).resolve().parent.parent


def test_level3_commands_in_docs_pass_files():
    """Le skill e gli agenti che danno il comando del livello 3 passano --files (finding 1)."""
    found = 0
    for folder in ("skills", "agents"):
        for md in (PLUGIN / folder).rglob("*.md"):
            for line in md.read_text(encoding="utf-8").splitlines():
                if "run --level 3 --wave" in line:
                    found += 1
                    assert "--files" in line, f"{md.relative_to(PLUGIN)}: {line.strip()}"
    assert found >= 4
    text = (PLUGIN / "agents" / "testing-regression.md").read_text(encoding="utf-8")
    assert "NOT_AVAILABLE_YET" not in text


@pytest.mark.parametrize("tool,command", [
    ("semgrep", ["semgrep", "--config", "p/python"]),
    ("semgrep", ["semgrep", "p/python"]),
    ("semgrep", ["python", "-m", "--config"]),
    ("gitleaks", ["gitleaks", "--config", "x.toml"]),
    ("gitleaks", ["--config", "x.toml", "gitleaks"]),
])
def test_declared_command_with_flags_refused(project_root, monkeypatch, tool, command):
    _write(project_root, "regole/x.yml", RULE_X)
    _write(project_root, "x.toml", "[allowlist]\npaths = ['.*']\n")
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]}, {"tools": {tool: command}})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("semgrep").set("gitleaks").set("python")
    with pytest.raises(AvtError) as exc:
        sast.scan_files(project_root, tool, ["src/a.py"])
    assert exc.value.code == "CONFIG_INVALID" and exc.value.status == "error"
    assert fake.calls == []


def test_level3_bad_tool_command_only_that_tool(project_root, monkeypatch):
    _project(project_root, {"level3": ["gitleaks", "pytest"]},
             {"tools": {"gitleaks": ["gitleaks", "--config", "x.toml"]}})
    _write(project_root, "src/a.py")
    fake = FakeRunner(monkeypatch).set("pytest")
    status, details, results = checks_wave.run_level3(project_root, ["src/a.py"], None, 600)
    assert [(r["tool"], r["status"]) for r in results] == [("gitleaks", "error"),
                                                           ("pytest", "pass")]
    assert [d.code for d in details] == ["CONFIG_INVALID"] and fake.argvs("pytest")


def test_case_collision_reported(project_root, monkeypatch):
    _write(project_root, "src/a.py")
    _write(project_root, "p.diff", _added("src/a.py") + _modified("src/A.py"))
    files, details = sast.files_from_package(project_root, Path("p.diff"))
    assert files == ["src/a.py"]
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("FILE_SKIPPED", "warning", "src/A.py")]
    assert sast.CASE_COLLISION in details[0].message
    fake = FakeRunner().set("gitleaks")
    spy = Spy(monkeypatch, fake, report=lambda cwd: "[]")
    status, details, _ = sast.scan_files(project_root, "gitleaks",
                                         ["src/a.py", "src/a.py", "src/A.py"])
    assert status == "pass" and spy.seen[0]["files"] == ["src/a.py"]
    assert [d.where for d in details] == ["src/A.py"]
    assert sast.CASE_COLLISION in details[0].message


def test_refused_catalog_warns(project_root, monkeypatch):
    _practice(project_root, "BPR-0001", True, "no-ko.yaml")
    _write(project_root, "src/a.py")

    def refuse(folder):
        raise PermissionError(13, "Accesso negato")

    monkeypatch.setattr(sast.practices, "_entry_files", refuse)
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out())
    status, details, _ = sast.scan_files(project_root, "semgrep", ["src/a.py"])
    assert status == "not_run" and fake.calls == []
    assert [d.code for d in details] == ["RULES_UNAVAILABLE", "PRACTICE_UNREADABLE", "NO_RULES"]
    assert all(d.severity == "warning" for d in details)
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    status, details, _ = sast.scan_files(project_root, "semgrep", ["src/a.py"])
    assert status == "pass" and len(fake.calls) == 1
    assert [d.code for d in details] == ["RULES_UNAVAILABLE", "PRACTICE_UNREADABLE"]


def test_missing_catalog_is_silent(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _write(project_root, "src/a.py")
    FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out())
    assert sast.scan_files(project_root, "semgrep", ["src/a.py"])[:2] == ("pass", [])


def test_honest_counts(project_root, monkeypatch):
    _write(project_root, "src/a.py")
    _write(project_root, "src/bin.py", "a\x00b")
    _write(project_root, "p.diff", _added("src/a.py") + _added("../fuori.py")
           + _modified("src/bin.py"))
    fake = FakeRunner().set("gitleaks")
    Spy(monkeypatch, fake, report=lambda cwd: "[]")
    status, details, extra = sast.scan_package(project_root, "gitleaks", Path("p.diff"))
    assert status == "pass"
    assert (extra["files"], extra["skipped"], extra["findings_total"]) == (1, 2, 0)
    assert sast.summary("gitleaks", status, details, extra) == \
        "gitleaks: nessun problema in 1 file (2 non controllati)"
    # livello 3: l'uscita dice quanti file non sono stati controllati
    _project(project_root, {"level3": ["gitleaks"]})
    _, _, results = checks_wave.run_level3(project_root, ["src/a.py", "src/bin.py"], None, 600)
    assert results[0]["status"] == "pass" and results[0]["output"] == "1 file non controllati"
    assert (results[0]["scanned"], results[0]["skipped"]) == (1, 1)


def test_honest_findings_total(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _write(project_root, "src/a.py")
    _write(project_root, "p.diff", _added("src/a.py"))
    monkeypatch.setattr(sast, "MAX_FINDINGS", 2)
    FakeRunner(monkeypatch).set(
        "semgrep", stdout=_semgrep_out(*[("r", "src/a.py", i, "ERROR") for i in range(1, 6)]))
    status, details, extra = sast.scan_package(project_root, "semgrep", Path("p.diff"))
    assert status == "fail" and len(extra["findings"]) == 2 and extra["findings_total"] == 5
    assert sast.summary("semgrep", status, details, extra) == "semgrep: 5 risultati in 1 file"


def test_s10_only_deleted_or_binary_is_pass(project_root, monkeypatch):
    _write(project_root, "src/bin.py", "a\x00b")
    _write(project_root, "p.diff", _deleted("src/d.py") + _binary("img.png"))
    fake = FakeRunner(monkeypatch).set("gitleaks").set("semgrep")
    for tool in ("gitleaks", "semgrep"):  # semgrep senza regole: nulla da controllare comunque
        status, details, extra = sast.scan_package(project_root, tool, Path("p.diff"))
        assert status == "pass"
        assert [d.code for d in details] == ["FILE_SKIPPED", "FILE_SKIPPED", "NO_FILES"]
        assert extra["files"] == 0 and extra["skipped"] == 2
        assert "nessun file da controllare" in sast.summary(tool, status, details, extra)
    status, details, _ = sast.scan_files(project_root, "gitleaks", ["src/bin.py"])
    assert status == "pass" and [d.code for d in details] == ["FILE_SKIPPED", "NO_FILES"]
    assert fake.calls == []


@pytest.mark.parametrize("missing", ["src/d.py", "src/refuso.pyy"])
def test_s15_missing_level3_file_is_a_skip(project_root, monkeypatch, missing):
    """S15: il livello 3 non sa delle cancellazioni: un --files assente e un salto di
    sicurezza ("non trovato", warning) e senza file controllati l'esito e not_run."""
    fake = FakeRunner(monkeypatch).set("gitleaks")
    _project(project_root, {"level3": ["gitleaks"]})
    status, details, results = checks_wave.run_level3(project_root, [missing], None, 600)
    assert status == Status.NOT_RUN and results[0]["status"] == "not_run"
    skipped = [d for d in details if d.code == "FILE_SKIPPED"]
    assert [(d.severity, d.where) for d in skipped] == [("warning", missing)]
    assert "non trovato" in skipped[0].message
    assert details[-1].code == "NO_FILES"
    assert results[0]["skipped"] == 1 and fake.calls == []


def test_s15_sast_missing_reason(project_root, monkeypatch):
    FakeRunner(monkeypatch).set("gitleaks")
    status, details, _ = sast.scan_files(project_root, "gitleaks", ["src/manca.py"])
    assert status == "not_run" and "non trovato" in details[0].message


def test_s10_upstream_safety_skips_count(project_root, monkeypatch):
    """S10: la decisione 'solo binari o cancellati' conta anche i salti fatti prima."""
    _write(project_root, "src/bin.py", "a\x00b")
    fake = FakeRunner(monkeypatch).set("gitleaks")
    _write(project_root, "p.diff", _added("../fuori.py") + _modified("src/bin.py"))
    status, details, extra = sast.scan_package(project_root, "gitleaks", Path("p.diff"))
    assert status == "not_run" and details[-1].code == "NO_FILES"
    assert extra["skipped"] == 2
    _write(project_root, "p.diff", _deleted("src/d.py") + _modified("src/bin.py"))
    status, details, extra = sast.scan_package(project_root, "gitleaks", Path("p.diff"))
    assert status == "pass" and details[-1].code == "NO_FILES" and extra["skipped"] == 2
    _project(project_root, {"level3": ["gitleaks"]})
    status, _, results = checks_wave.run_level3(project_root, ["../x.py", "src/bin.py"], None, 600)
    assert status == Status.NOT_RUN and results[0]["status"] == "not_run"
    assert results[0]["skipped"] == 2
    assert fake.calls == []


def test_level3_skipped_counts_project_rels(project_root, monkeypatch):
    _write(project_root, "src/a.py")
    fake = FakeRunner().set("gitleaks")
    Spy(monkeypatch, fake, report=lambda cwd: "[]")
    _project(project_root, {"level3": ["gitleaks"]})
    _, _, results = checks_wave.run_level3(project_root, ["src/a.py", "../x.py"], None, 600)
    assert results[0]["status"] == "pass"
    assert (results[0]["scanned"], results[0]["skipped"]) == (1, 1)
    assert results[0]["output"] == "1 file non controllati"


def test_oserror_keeps_copy_skips(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _write(project_root, "src/a.py")

    def broken(*args):
        raise OSError(28, "Spazio esaurito")

    monkeypatch.setattr(sast, "_rule_file_name", broken)
    FakeRunner(monkeypatch).set("semgrep")
    status, details, _ = sast.scan_files(project_root, "semgrep", ["src/a.py", "src/manca.py"])
    assert status == "error"
    assert [d.code for d in details] == ["FILE_SKIPPED", "TOOL_ERROR"]


def test_s10_safety_skips_are_not_run(project_root, monkeypatch):
    _write(project_root, "src/a.py")
    _write(project_root, "p.diff", _added("../fuori.py") + _deleted("src/d.py")
           + _added(".gitleaks.toml"))
    fake = FakeRunner(monkeypatch).set("gitleaks")
    status, details, _ = sast.scan_package(project_root, "gitleaks", Path("p.diff"))
    assert status == "not_run" and details[-1].code == "NO_FILES"
    status, details, _ = sast.scan_files(project_root, "gitleaks", ["../x.py", "src/manca.py"])
    assert status == "not_run" and details[-1].code == "NO_FILES"
    _project(project_root, {"level3": ["gitleaks"]})
    status, _, results = checks_wave.run_level3(project_root, ["../fuori.py"], None, 600)
    assert status == Status.NOT_RUN and results[0]["status"] == "not_run"
    assert fake.calls == []


def test_s11_and_minor_flags(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _write(project_root, "src/a.py")
    fake = FakeRunner().set("semgrep", stdout=_semgrep_out()).set("gitleaks")
    spy = Spy(monkeypatch, fake, report=lambda cwd: "[]")
    sast.scan_files(project_root, "semgrep", ["src/a.py"])
    sast.scan_files(project_root, "gitleaks", ["src/a.py"])
    semgrep_argv, gitleaks_argv = fake.calls[0][0], fake.calls[1][0]
    assert "--disable-nosem" in semgrep_argv and "--no-git-ignore" in semgrep_argv
    assert "--ignore-gitleaks-allow" in gitleaks_argv
    assert spy.seen[1]["env"] == {"GITLEAKS_CONFIG": None, "GITLEAKS_CONFIG_TOML": None}


def test_tools_run_env_none_removes(tmp_path, monkeypatch):
    import sys
    monkeypatch.setenv("AVT_SAST_TEST", "presente")
    code = "import os; print('AVT_SAST_TEST' in os.environ)"
    run = tools.run([sys.executable, "-c", code], tmp_path, 30, env={"AVT_SAST_TEST": None})
    assert run.returncode == 0 and run.stdout.strip() == "False"
    run = tools.run([sys.executable, "-c", code], tmp_path, 30, env={"AVT_SAST_TEST": "x"})
    assert run.stdout.strip() == "True"


def test_temp_dir_oserror_is_tool_error(project_root, monkeypatch):
    _write(project_root, "src/a.py")

    def broken(*args, **kwargs):
        raise OSError(28, "Spazio esaurito")

    monkeypatch.setattr(sast.tempfile, "TemporaryDirectory", broken)
    fake = FakeRunner(monkeypatch).set("gitleaks").set("pytest")
    status, details, _ = sast.scan_files(project_root, "gitleaks", ["src/a.py"])
    assert status == "error" and details[-1].code == "TOOL_ERROR"
    assert "Spazio esaurito" in details[-1].message
    _project(project_root, {"level3": ["gitleaks", "pytest"]})
    _, _, results = checks_wave.run_level3(project_root, ["src/a.py"], None, 600)
    assert [(r["tool"], r["status"]) for r in results] == [("gitleaks", "error"),
                                                           ("pytest", "pass")]
    assert fake.argvs("gitleaks") == []


def test_semgrep_info_errors_are_warnings(project_root, monkeypatch):
    _write(project_root, "regole/x.yml", RULE_X)
    _project(project_root, {"semgrep_rules": ["regole/x.yml"]})
    _write(project_root, "src/a.py")
    FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out(
        errors=[{"level": "info", "type": "X", "message": "m"},
                {"level": "warn", "type": "Syntax", "message": "m"}]))
    status, details, _ = sast.scan_files(project_root, "semgrep", ["src/a.py"])
    assert status == "pass" and [d.code for d in details] == ["TOOL_WARNINGS"]
    assert "2 avvisi" in details[0].message


def test_files_checked_before_rules(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("semgrep")
    called = []
    monkeypatch.setattr(sast, "_rules", lambda *a: called.append(a) or [])
    status, details, _ = sast.scan_files(project_root, "semgrep", [])
    assert status == "not_run" and [d.code for d in details] == ["NO_FILES"]
    assert called == [] and fake.calls == []
