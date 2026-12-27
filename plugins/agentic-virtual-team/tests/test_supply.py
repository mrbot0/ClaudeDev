"""`advisories.py` e `license-check.py`: osv-scanner è sempre finto."""
import json

import pytest
from fakes import FakeRunner

from avt import advisories, licenses
from avt.errors import AvtError
from avt.result import Status

ADVISORIES = "skills/dependency-management/scripts/advisories.py"
LICENSE = "skills/dependency-management/scripts/license-check.py"

REPORT = {"results": [{"source": {"path": "/x/package-lock.json", "type": "lockfile"}, "packages": [{
    "package": {"name": "alfa", "version": "1.0.0", "ecosystem": "npm"},
    "vulnerabilities": [
        {"id": "GHSA-1", "aliases": ["CVE-2026-1"], "affected": [
            {"package": {"name": "alfa", "ecosystem": "npm"},
             "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "1.0.4"}]}]},
            {"package": {"name": "altro", "ecosystem": "npm"},
             "ranges": [{"events": [{"fixed": "9.9.9"}]}]}]}],
    "groups": [{"ids": ["GHSA-1"], "aliases": ["CVE-2026-1", "GHSA-1"], "max_severity": "7.5"}]}]}]}


def _lock(root):
    (root / "package.json").write_text('{"dependencies": {"alfa": "^1.0.0"}}', encoding="utf-8")
    (root / "package-lock.json").write_text(json.dumps({"lockfileVersion": 3, "packages": {
        "node_modules/alfa": {"version": "1.0.0"}}}), encoding="utf-8")


def _codes(details):
    return [d.code for d in details]


def test_vulnerable(project_root, monkeypatch):
    _lock(project_root)
    fake = FakeRunner(monkeypatch).set("osv-scanner", returncode=1, stdout=json.dumps(REPORT))
    status, details, extra = advisories.check(project_root, "package.json")
    assert status == Status.FAIL and _codes(details) == ["VULNERABLE"]
    assert extra["vulnerable"] == [{"package": "alfa", "version": "1.0.0", "ecosystem": "npm",
                                    "ids": ["CVE-2026-1", "GHSA-1"], "severity": "7.5",
                                    "fixed": ["1.0.4"], "source": "package-lock.json"}]
    # il manifest npm si controlla attraverso il suo lockfile
    assert fake.calls[0][0] == ["osv-scanner", "--format", "json", "--lockfile=package-lock.json"]


def test_exit_zero_with_vulnerabilities_is_still_a_failure(project_root, monkeypatch):
    _lock(project_root)
    FakeRunner(monkeypatch).set("osv-scanner", stdout=json.dumps(REPORT))
    assert advisories.check(project_root, "package-lock.json")[0] == Status.FAIL


def test_clean(project_root, monkeypatch):
    _lock(project_root)
    FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    assert advisories.check(project_root, "package-lock.json")[:2] == (Status.PASS, [])


@pytest.mark.parametrize("kw,status,code", [
    ({"missing": True, "returncode": None}, "not_run", "TOOL_NOT_INSTALLED"),
    ({"returncode": None, "timed_out": True}, "error", "TOOL_TIMEOUT"),
    ({"returncode": 0, "stdout": "ok"}, "error", "TOOL_ERROR"),
    ({"returncode": 0, "stdout": ""}, "error", "TOOL_ERROR"),
    ({"returncode": 0, "stdout": "[]"}, "error", "TOOL_ERROR"),
    ({"returncode": 1, "stdout": '{"results": []}'}, "error", "TOOL_ERROR"),
    ({"returncode": 1, "stdout": '{"results": [3]}'}, "error", "TOOL_ERROR"),
    ({"returncode": 127, "stderr": "guasto"}, "error", "TOOL_ERROR"),
    ({"returncode": -9}, "error", "TOOL_ERROR"),
    ({"returncode": 127, "stderr": "dial tcp: lookup api.osv.dev: no such host"}, "not_run",
     "REGISTRY_UNREACHABLE"),
    ({"returncode": 128, "stderr": "no package sources found"}, "not_run", "NO_PACKAGE_SOURCES"),
    ({"returncode": 1, "stdout": '{"results": [{"pack', "truncated": True}, "fail", "VULNERABLE"),
])
def test_tool_problems_are_never_pass(project_root, monkeypatch, kw, status, code):
    _lock(project_root)
    FakeRunner(monkeypatch).set("osv-scanner", **kw)
    got, details, _ = advisories.check(project_root, "package-lock.json")
    assert got == Status(status) and _codes(details)[0] == code


def test_manifest_argument(project_root, monkeypatch, tmp_path):
    fake = FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    (tmp_path / "package-lock.json").write_text("{}", encoding="utf-8")
    for arg, code in (("../package-lock.json", "INPUT_OUTSIDE_ROOT"), ("nulla", "INPUT_NOT_FOUND")):
        with pytest.raises(AvtError) as err:
            advisories.check(project_root, arg)
        assert err.value.code == code
    (project_root / "package.json").write_text("{}", encoding="utf-8")
    status, details, _ = advisories.check(project_root, "package.json")
    assert status == Status.NOT_RUN and _codes(details) == ["NO_PACKAGE_SOURCES"]
    (project_root / "a.csproj").write_text("<Project/>", encoding="utf-8")
    status, details, _ = advisories.check(project_root, "a.csproj")
    assert status == Status.NOT_RUN and _codes(details) == ["ECOSYSTEM_UNSUPPORTED"]
    assert not fake.calls
    (project_root / "requirements-dev.txt").write_text("a==1\n", encoding="utf-8")
    advisories.check(project_root, "requirements-dev.txt")
    assert fake.calls[0][0][-1] == "--lockfile=requirements.txt:requirements-dev.txt"


def test_declared_exceptions_are_shown(project_root, monkeypatch):
    _lock(project_root)
    (project_root / "osv-scanner.toml").write_text("[[IgnoredVulns]]\n", encoding="utf-8")
    FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    status, details, _ = advisories.check(project_root, "package-lock.json")
    assert status == Status.NOT_RUN and _codes(details) == ["ADVISORY_EXCEPTIONS"]


def test_advisories_script(project_root, run_script):
    code, out = run_script(ADVISORIES, "--root", str(project_root))
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    _lock(project_root)
    code, out = run_script(ADVISORIES, "--root", str(project_root), "--manifest", "package-lock.json",
                           env={"PATH": ""})
    assert code == 3 and out["details"][0]["code"] == "TOOL_NOT_INSTALLED"


# ---------------------------------------------------------------- licenze

OK, NO, BOH = "compatible", "incompatible", "unknown"


@pytest.mark.parametrize("dependency,project,expected", [
    ("MIT", "proprietary", OK), ("mit", "Apache-2.0", OK), ("Apache-2.0", "MIT", OK),
    ("Apache-2.0", "GPL-2.0-only", NO), ("Apache-2.0", "GPL-2.0-or-later", OK),
    ("Apache-2.0", "GPL-3.0-only", OK), ("GPL-3.0-only", "MIT", NO),
    ("GPL-2.0", "GPL-3.0-only", NO), ("GPL-2.0+", "GPL-3.0-only", OK),
    ("GPL-3.0-only", "GPL-2.0-only", NO), ("AGPL-3.0-only", "proprietary", NO),
    ("AGPL-3.0-only", "GPL-3.0-only", OK), ("GPL-3.0-or-later", "AGPL-3.0-or-later", OK),
    ("LGPL-2.1-or-later", "proprietary", OK), ("LGPL-3.0-only", "GPL-2.0-only", NO),
    ("MPL-2.0", "MIT", OK), ("MPL-2.0", "GPL-2.0-only", OK), ("EPL-2.0", "GPL-3.0-only", NO),
    ("BSD-4-Clause", "GPL-3.0-only", NO), ("BUSL-1.1", "proprietary", NO),
    ("SSPL-1.0", "SSPL-1.0", OK),
    # espressioni
    ("MIT OR GPL-3.0-only", "proprietary", OK), ("MIT AND GPL-3.0-only", "proprietary", NO),
    ("GPL-3.0-only OR Boh-1.0", "MIT", BOH), ("MIT OR Boh-1.0", "MIT", OK),
    ("MIT AND Boh-1.0", "MIT", BOH), ("GPL-3.0-only AND Boh-1.0", "MIT", NO),
    ("MIT OR Apache-2.0 AND GPL-3.0-only", "MIT", OK),
    ("(MIT OR Apache-2.0) AND GPL-3.0-only", "MIT", NO),
    ("GPL-2.0-only WITH Classpath-exception-2.0", "proprietary", OK),
    ("GPL-2.0-only WITH Boh-exception", "proprietary", BOH),
    ("Apache-2.0 WITH LLVM-exception", "GPL-2.0-only", OK),
    ("MIT WITH Classpath-exception-2.0", "MIT", BOH),
    ("Apache-2.0", "MIT OR GPL-2.0-only", NO),
    # mai compatibile per difetto
    ("", "MIT", BOH), ("Boh-1.0", "MIT", BOH), ("MIT", "Boh-1.0", BOH), ("NOASSERTION", "MIT", BOH),
    ("UNLICENSED", "MIT", BOH), ("LicenseRef-X", "MIT", BOH), ("LicenseRef-X", "LicenseRef-X", BOH),
    ("SEE LICENSE IN LICENSE", "MIT", BOH), ("MIT/Apache-2.0", "MIT", BOH), ("MIT MIT", "MIT", BOH),
    ("(MIT", "MIT", BOH), ("MIT)", "MIT", BOH), ("AND", "MIT", BOH), ("MIT OR", "MIT", BOH),
    pytest.param("(" * 300 + "MIT" + ")" * 300, "MIT", BOH, id="annidata"),
    pytest.param("MIT OR " * 200_000 + "MIT", "MIT", BOH, id="enorme"),
])
def test_licenses(dependency, project, expected):
    assert licenses.compare(dependency, project).verdict == expected


def test_conditions_are_told():
    assert "LGPL" in " ".join(licenses.compare("LGPL-2.1-only", "proprietary").notes)
    assert licenses.compare("GPL-3.0-only", "GPL-2.0-or-later").notes


@pytest.mark.parametrize("dependency,exit_code,code", [
    ("MIT", 0, None), ("GPL-3.0-only", 1, "LICENSE_INCOMPATIBLE"), ("Boh", 1, "LICENSE_UNKNOWN")])
def test_license_script(project_root, run_script, dependency, exit_code, code):
    got, out = run_script(LICENSE, "--root", str(project_root), "--license", dependency,
                          "--project-license", "MIT")
    assert got == exit_code and [d["code"] for d in out["details"]] == ([code] if code else [])


def test_license_script_arguments(project_root, run_script):
    code, out = run_script(LICENSE, "--root", str(project_root), "--license", "MIT")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


# ---------------------------------------------------------------- revisione (I2, I3, licenze)

@pytest.mark.parametrize("text", ["requests\n", "a==1\ndjango>=2\n", "a==1.*\n",
                                  "a==1\nb @ git+https://h.test/b.git\n"])
def test_unpinned_requirements_are_not_checked(project_root, monkeypatch, text):
    """osv-scanner legge `requests` come versione 0.0.0: il suo "nessuna vulnerabilità" non vale."""
    fake = FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    (project_root / "requirements.txt").write_text(text, encoding="utf-8")
    status, details, _ = advisories.check(project_root, "requirements.txt")
    assert status == Status.NOT_RUN and _codes(details) == ["NO_PACKAGE_SOURCES"] and not fake.calls


def test_unpinned_entries_of_an_included_file_count(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    (project_root / "requirements.txt").write_text("a==1\n-r requirements-b.txt\n", encoding="utf-8")
    (project_root / "requirements-b.txt").write_text("b\n", encoding="utf-8")
    assert advisories.check(project_root, "requirements.txt")[0] == Status.NOT_RUN and not fake.calls


@pytest.mark.skipif(licenses is None or advisories.deps.tomllib is None, reason="tomllib da 3.11")
def test_exceptions_are_listed_and_never_pass(project_root, monkeypatch):
    _lock(project_root)
    config = project_root / "osv-scanner.toml"
    config.write_text('[[IgnoredVulns]]\nid = "CVE-7"\nreason = "non raggiungibile"\n'
                      '[[PackageOverrides]]\nname = "beta"\nignore = true\n', encoding="utf-8")
    fake = FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    status, details, extra = advisories.check(project_root, "package-lock.json")
    assert status == Status.NOT_RUN and _codes(details) == ["ADVISORY_EXCEPTIONS"]
    assert "CVE-7 (non raggiungibile)" in details[0].message and "beta" in details[0].message
    assert [e["id"] for e in extra["exceptions"]] == ["CVE-7", "beta"]
    fake.set("osv-scanner", returncode=1, stdout=json.dumps(REPORT))
    assert advisories.check(project_root, "package-lock.json")[0] == Status.FAIL
    fake.set("osv-scanner", stdout='{"results": []}')
    config.write_text("rotto [", encoding="utf-8")
    assert advisories.check(project_root, "package-lock.json")[0] == Status.NOT_RUN
    config.write_text('[[PackageOverrides]]\nname = "x"\nlicense.override = ["MIT"]\n', encoding="utf-8")
    assert advisories.check(project_root, "package-lock.json")[0] == Status.PASS


@pytest.mark.parametrize("text,shown", [
    ('[[ignoredvulns]]\nID = "CVE-7"\nReason = "perché"\n', "CVE-7 (perché)"),
    ('[[packageOverrides]]\nName = "beta"\nIGNORE = true\n', "beta"),
    ('[[PACKAGEOVERRIDES]]\nname = "beta"\nVulnerability.Ignore = true\n', "beta"),
    ('goversionoverride = "1.0"\n', "GoVersionOverride"),
    ('NuovaChiave = true\n', "nuovachiave"),
    ('"IgnoredVuln\u017f" = [{id = "CVE-7"}]\n', "ignoredvuln"),  # per Go `\u017f` vale `s`
    ('[[PackageOverrides]]\nname = "x"\nnuova = 1\nlicense.override = ["MIT"]\n', "nuova"),
    ('[[PackageOverrides]]\nname = "x"\nlicense.nuova = 1\n', "license.nuova"),
    ('[[PackageOverrides]]\nname = "x"\nignore = false\nIgnore = true\n', "non si legge"),
    ('IgnoredVulns = []\nignoredVulns = [{id = "CVE-7"}]\n', "non si legge"),
])
def test_exception_keys_are_read_like_osv_scanner(project_root, monkeypatch, text, shown):
    """osv-scanner non distingue le maiuscole; una chiave sconosciuta vale come eccezione."""
    _lock(project_root)
    (project_root / "osv-scanner.toml").write_text(text, encoding="utf-8")
    FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    status, details, _ = advisories.check(project_root, "package-lock.json")
    assert status == Status.NOT_RUN and _codes(details) == ["ADVISORY_EXCEPTIONS"]
    assert shown in details[0].message


def test_osv_settings_that_hide_nothing(project_root, monkeypatch):
    _lock(project_root)
    (project_root / "osv-scanner.toml").write_text(
        'scanGoModVersion = true\nIgnoredVulns = []\n[[packageoverrides]]\nName = "x"\nEcosystem = "npm"\n'
        'License.Override = ["MIT"]\nReason = "r"\n', encoding="utf-8")
    FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    assert advisories.check(project_root, "package-lock.json")[0] == Status.PASS


def test_python_2_license_and_agpl_network_note():
    assert licenses.compare("Python-2.0", "GPL-2.0-only").verdict == NO
    assert licenses.compare("Python-2.0", "MIT").verdict == OK
    assert "in rete" in " ".join(licenses.compare("AGPL-3.0-only", "GPL-2.0-or-later").notes)


# ---------------------------------------------------------------- secondo giro: file inclusi (C)

@pytest.mark.parametrize("files", [
    {"requirements.txt": "-r base.txt\na==1\n", "base.txt": "django\n"},
    {"requirements.txt": "-rbase.txt\na==1\n", "base.txt": "django\n"},
    {"requirements.txt": "--requirement=base.txt\na==1\n", "base.txt": "django\n"},
    {"requirements.txt": "-r altro/uno.txt\na==1\n", "altro/uno.txt": "-r due.txt\n",
     "altro/due.txt": "django>=2\n"},
    {"requirements.txt": "-r https://x.example/r.txt\na==1\n"},
    {"requirements.txt": "-r file:///x/r.txt\na==1\n"},
    {"requirements.txt": "git+https://g.example/a.git\na==1\n"},
    {"requirements.txt": "https://g.example/a.zip\na==1\n"},
    {"requirements.txt": "-r manca.txt\na==1\n"},
])
def test_every_included_entry_must_be_checkable(project_root, monkeypatch, files):
    fake = FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    for name, text in files.items():
        path = project_root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    status, details, _ = advisories.check(project_root, "requirements.txt")
    assert status == Status.NOT_RUN and _codes(details) == ["NO_PACKAGE_SOURCES"] and not fake.calls


def test_exact_includes_and_unrelated_files_do_not_block(project_root, monkeypatch):
    FakeRunner(monkeypatch).set("osv-scanner", stdout='{"results": []}')
    for name, text in {"requirements.txt": "-e .\n-rbase.txt\na==1 ; python_version >= '3.8'\n",
                       "base.txt": "b==2\n", "requirements-altro.txt": "django\n",
                       "setup.py": "from setuptools import setup\nsetup(name='a')\n"}.items():
        (project_root / name).write_text(text, encoding="utf-8")
    assert advisories.check(project_root, "requirements.txt")[0] == Status.PASS
