"""`sbom.py` e `sbom-scan.py`: inventario e vulnerabilità di un artefatto. Programmi finti."""
import json
import os

import pytest

from avt import releases, sbom, tools
from avt.errors import AvtError
from fakes import tool_name

DIGEST = "sha256:" + "a" * 64
IMAGE = f"ghcr.io/acme/app@{DIGEST}"
ART = "dist/app.tar.gz"
FOUND = "Scanned sbom.cdx.json file and found {} packages\n"


def lib(name="alfa", version="1.0.0", kind="npm", **kw):
    return {"type": "library", "name": name, "version": version,
            "purl": f"pkg:{kind}/{name}@{version}", **kw}


def bom(*components, **kw):
    return {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": list(components), **kw}


class Fake:
    """syft e osv-scanner finti: scrivono l'SBOM chiesto e registrano i comandi."""

    def __init__(self, monkeypatch, document=None, **answer):
        self.document, self.answer, self.calls, self.seen = document, answer, [], []
        monkeypatch.setattr(tools, "run", self)

    def __call__(self, argv, cwd, timeout_s, env=None):
        self.calls.append((argv, cwd, env))
        if self.document is not None and tool_name(argv) == "syft":
            text = self.document if isinstance(self.document, str) else json.dumps(self.document)
            (cwd / argv[argv.index("-o") + 1].split("=")[1]).write_text(text, encoding="utf-8")
        self.seen = sorted(os.listdir(cwd))
        spec = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False, "truncated": False,
                "missing": False, **self.answer}
        return tools.ToolRun(tool_name(argv), argv, duration_ms=1, **spec)


@pytest.fixture
def project(project_root):
    folder = project_root / ".team-memory/config"
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text("schema_version: 1\n", encoding="utf-8")
    (project_root / "dist").mkdir()
    (project_root / ART).write_bytes(b"contenuto")
    return project_root


def codes(result):
    return [(d.code, d.severity) for d in result[1]]


def save(root, document, name="s.cdx.json"):
    (root / name).write_text(json.dumps(document), encoding="utf-8")
    return name


# ---------------------------------------------------------------- sbom

def test_generates_and_saves(project, monkeypatch):
    fake = Fake(monkeypatch, bom(lib(), lib("beta")))
    status, details, extra = sbom.generate(project, ART)
    assert (status, details, extra["components"]) == ("pass", [], 2)
    assert json.loads((project / extra["sbom"]).read_text(encoding="utf-8"))["bomFormat"] == "CycloneDX"
    argv, cwd, _ = fake.calls[0]
    assert argv[:2] == ["syft", "scan"] and argv[2] == f"file:{project / ART}"
    assert cwd != project  # un .syft.yaml del progetto escluderebbe dei componenti


def test_image_by_digest_only(project, monkeypatch):
    fake = Fake(monkeypatch, bom(lib()))
    status, _, extra = sbom.generate(project, IMAGE, platform="linux/arm64")
    argv = fake.calls[0][0]
    assert status == "pass" and argv[2] == f"registry:{IMAGE}" and extra["platform"] == "linux/arm64"
    assert argv[argv.index("--platform") + 1] == "linux/arm64"
    for artifact, platform in ((IMAGE, None), (IMAGE, "arm64"), (IMAGE, "--x/y"), (ART, "linux/amd64")):
        with pytest.raises(AvtError) as caught:
            sbom.generate(project, artifact, platform=platform)
        assert caught.value.code == "ARGS_INVALID"
    for bad in ("ghcr.io/acme/app:1.4.0", "--config=x@" + DIGEST):
        with pytest.raises(AvtError):
            sbom.generate(project, bad)
    assert len(fake.calls) == 1


@pytest.mark.parametrize("document", [
    bom(), {"bomFormat": "CycloneDX"}, bom({"type": "file", "name": "a.txt"}),
    bom({"type": "operating-system", "name": "debian", "version": "12"})])
def test_empty_sbom_is_not_a_success(project, monkeypatch, document):
    Fake(monkeypatch, document)
    result = sbom.generate(project, ART)
    assert result[0] == "not_run" and codes(result) == [("SBOM_EMPTY", "warning")]
    assert not (project / ".team-memory/stato/sbom").exists()


@pytest.mark.parametrize("document", ["", "{", "[]", "{}", '{"bomFormat": "CycloneDX", "components": 3}',
                                      '{"bomFormat": "CycloneDX", "components": [3]}',
                                      pytest.param("[" * 100000, id="annidato")])
def test_unreadable_output(project, monkeypatch, document):
    Fake(monkeypatch, document)
    result = sbom.generate(project, ART)
    assert result[0] == "error" and codes(result) == [("SBOM_FAILED", "error")]


@pytest.mark.parametrize("answer,status,code", [
    ({"missing": True, "returncode": None}, "not_run", "TOOL_NOT_INSTALLED"),
    ({"timed_out": True, "returncode": None}, "error", "TOOL_TIMEOUT"),
    ({"returncode": 1, "stderr": "no such host"}, "not_run", "REGISTRY_UNREACHABLE"),
    ({"returncode": 1, "stderr": "boom password=segretissima"}, "error", "SBOM_FAILED")])
def test_tool_problems(project, monkeypatch, answer, status, code):
    Fake(monkeypatch, bom(lib()), **answer)
    result = sbom.generate(project, ART)
    assert result[0] == status and [d.code for d in result[1]] == [code]
    assert "segretissima" not in str(result)


def test_spdx_root_package_does_not_count(project, monkeypatch):
    root = {"name": "app", "SPDXID": "SPDXRef-DocumentRoot"}
    Fake(monkeypatch, {"spdxVersion": "SPDX-2.3", "packages": [root]})
    assert codes(sbom.generate(project, ART, "spdx")) == [("SBOM_EMPTY", "warning")]
    ref = {"referenceType": "purl", "referenceLocator": "pkg:npm/alfa@1.0.0"}
    Fake(monkeypatch, {"spdxVersion": "SPDX-2.3", "packages": [
        root, {"name": "alfa", "versionInfo": "1.0.0", "externalRefs": [ref]}]})
    status, _, extra = sbom.generate(project, ART, "spdx")
    assert status == "pass" and extra["sbom"].endswith(".spdx.json")


def test_syft_variables_removed(project, monkeypatch):
    monkeypatch.setenv("SYFT_EXCLUDE", "**")
    fake = Fake(monkeypatch, bom(lib()))
    sbom.generate(project, ART)
    assert fake.calls[0][2]["SYFT_EXCLUDE"] is None


@pytest.mark.parametrize("artifact,code", [("../fuori.tgz", "INPUT_OUTSIDE_ROOT"),
                                           ("dist", "INPUT_NOT_FOUND"), ("manca", "INPUT_NOT_FOUND")])
def test_artifact_path(project, monkeypatch, artifact, code):
    Fake(monkeypatch, bom(lib()))
    with pytest.raises(AvtError) as caught:
        sbom.generate(project, artifact)
    assert caught.value.code == code


# ---------------------------------------------------------------- scansione

def osv(*groups):
    return json.dumps({"results": [{"packages": [
        {"package": {"name": n, "version": "1.0.0", "ecosystem": "npm"},
         "vulnerabilities": [{"id": i}], "groups": [{"ids": [i], "max_severity": s}]}
        for n, i, s in groups]}]})


def test_scan_clean(project, monkeypatch):
    fake = Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(1))
    result = sbom.scan(project, save(project, bom(lib())))
    assert result[0] == "pass" and result[1] == []
    assert fake.seen == ["sbom.cdx.json"]  # nessun osv-scanner.toml accanto: nessuna eccezione


@pytest.mark.parametrize("severity,status,level", [
    ("9.8", "fail", "error"), ("7.0", "fail", "error"), ("", "fail", "error"),
    ("alta", "fail", "error"), ("nan", "fail", "error"), ("6.9", "pass", "warning")])
def test_scan_severity(project, monkeypatch, severity, status, level):
    Fake(monkeypatch, returncode=1, stdout=osv(("alfa", "GHSA-1", severity)), stderr=FOUND.format(1))
    result = sbom.scan(project, save(project, bom(lib())))
    assert result[0] == status and codes(result) == [("VULNERABLE", level)]


@pytest.mark.parametrize("answer,code", [
    ({"missing": True, "returncode": None}, "TOOL_NOT_INSTALLED"),
    ({"returncode": 127, "stderr": "dial tcp: lookup api.osv.dev: no such host"}, "REGISTRY_UNREACHABLE"),
    ({"stdout": '{"results": []}', "stderr": FOUND.format(1) + "connection refused"},
     "REGISTRY_UNREACHABLE"),
    ({"returncode": 127, "stderr": "no offline version of the OSV database is available"},
     "VULN_DB_UNAVAILABLE"),
    ({"stdout": '{"results": []}',
      "stderr": FOUND.format(1) + "could not load db for npm ecosystem"}, "VULN_DB_UNAVAILABLE"),
    ({"returncode": 128}, "NO_PACKAGE_SOURCES"),
    ({"stdout": '{"results": []}', "stderr": FOUND.format(0)}, "COMPONENT_NOT_CHECKED"),
    ({"stdout": '{"results": []}'}, "COMPONENT_NOT_CHECKED")])
def test_scan_that_proves_nothing_is_not_run(project, monkeypatch, answer, code):
    Fake(monkeypatch, **answer)
    result = sbom.scan(project, save(project, bom(lib())))
    assert result[0] == "not_run" and code in [d.code for d in result[1]]


def test_components_the_database_cannot_know(project, monkeypatch):
    Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(1))
    for other in (lib("x", kind="generic"), {"type": "library", "name": "senza-purl", "version": "1"},
                  {"type": "library", "name": "x", "purl": "pkg:npm/x"}):
        result = sbom.scan(project, save(project, bom(lib(), other)))
        assert result[0] == "not_run" and codes(result) == [("COMPONENT_NOT_CHECKED", "warning")]
    fake = Fake(monkeypatch)
    assert sbom.scan(project, save(project, bom(lib("x", kind="generic"))))[0] == "not_run"
    assert fake.calls == []


def test_vulnerability_wins_over_gaps(project, monkeypatch):
    Fake(monkeypatch, returncode=1, stdout=osv(("alfa", "GHSA-1", "9")), stderr=FOUND.format(1))
    result = sbom.scan(project, save(project, bom(lib(), lib("x", kind="generic"))))
    assert result[0] == "fail"


def test_scan_empty_or_invalid_sbom(project, monkeypatch):
    fake = Fake(monkeypatch)
    assert codes(sbom.scan(project, save(project, bom()))) == [("SBOM_EMPTY", "warning")]
    with pytest.raises(AvtError) as caught:
        sbom.scan(project, save(project, {"x": 1}))
    assert caught.value.code == "INPUT_INVALID" and fake.calls == []


def test_unreadable_scan_output(project, monkeypatch):
    Fake(monkeypatch, stdout="ciao")
    assert sbom.scan(project, save(project, bom(lib())))[0] == "error"


def test_huge_nested_sbom(project):
    node = lib()
    for _ in range(50):
        node = lib("n", components=[node])
    assert len(sbom.components(bom(node))) == 51


# ---------------------------------------------------------------- esito registrato

def test_outcome(project, monkeypatch):
    Fake(monkeypatch, bom(lib()))
    status, _, extra = sbom.generate(project, ART, version="1.4.0")
    done = releases.read_outcome(project, "sbom")
    assert (done["status"], done["version"], done["artifact"]) == ("pass", "1.4.0", ART)
    Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(1))
    assert sbom.scan(project, extra["sbom"], ART, "1.4.0")[0] == "pass"
    assert releases.read_outcome(project, "sbom-scan")["status"] == "pass"
    # l'SBOM di un artefatto ricostruito non prova più nulla
    (project / ART).write_bytes(b"altro")
    with pytest.raises(AvtError) as caught:
        sbom.scan(project, extra["sbom"], ART, "1.4.0")
    assert caught.value.code == "SBOM_MISMATCH"
    assert releases.read_outcome(project, "sbom-scan")["status"] == "fail"
    # un esito negativo sostituisce quello buono
    Fake(monkeypatch, missing=True, returncode=None)
    sbom.generate(project, ART, version="1.4.0")
    assert releases.read_outcome(project, "sbom")["status"] == "not_run"


def made(root, monkeypatch, platform, *found, version="1.4.0"):
    Fake(monkeypatch, bom(*found))
    return sbom.generate(root, IMAGE, version=version, platform=platform)[2]["sbom"]


def scanned(root, platform):
    found = releases.read_outcome(root, "sbom-scan", IMAGE, platform)
    return found and found["status"]


def test_outcomes_of_an_image_are_for_each_platform(project, monkeypatch):
    amd = made(project, monkeypatch, "linux/amd64", lib())
    arm = made(project, monkeypatch, "linux/arm/v7", lib("beta"))
    assert amd != arm and "-linux-amd64." in amd and "-linux-arm-v7." in arm
    for platform in ("linux/amd64", "linux/arm/v7"):
        assert releases.read_outcome(project, "sbom", IMAGE, platform)["status"] == "pass"
    Fake(monkeypatch, returncode=1, stdout=osv(("beta", "GHSA-1", "9.8")), stderr=FOUND.format(1))
    status, _, extra = sbom.scan(project, arm, IMAGE, "1.4.0")
    assert (status, extra["platform"]) == ("fail", "linux/arm/v7")
    Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(1))
    assert sbom.scan(project, amd, IMAGE, "1.4.0")[0] == "pass"
    assert (scanned(project, "linux/amd64"), scanned(project, "linux/arm/v7")) == ("pass", "fail")
    # un SBOM che non si può generare toglie il buono della sua piattaforma, non delle altre
    Fake(monkeypatch, missing=True, returncode=None)
    sbom.generate(project, IMAGE, version="1.4.0", platform="linux/amd64")
    assert releases.read_outcome(project, "sbom", IMAGE, "linux/amd64")["status"] == "not_run"
    assert releases.read_outcome(project, "sbom", IMAGE, "linux/arm/v7")["status"] == "pass"


def test_an_sbom_cannot_change_platform(project, monkeypatch):
    """L'impronta accanto all'SBOM vale anche per la piattaforma: rinominare i due file non basta."""
    amd = made(project, monkeypatch, "linux/amd64", lib())
    arm = amd.replace("amd64", "arm64")
    for suffix in ("", ".sha256"):
        (project / (arm + suffix)).write_bytes((project / (amd + suffix)).read_bytes())
    fake = Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(1))
    for args in ((IMAGE, "1.4.0"), ()):
        with pytest.raises(AvtError) as caught:
            sbom.scan(project, arm, *args)
        assert caught.value.code == "SBOM_MISMATCH"
    assert scanned(project, "linux/arm64") == "fail" and scanned(project, "linux/amd64") is None
    assert fake.calls == []
    assert sbom.scan(project, amd)[0] == "pass"


def test_an_image_scan_wants_the_sbom_of_a_platform(project, monkeypatch):
    amd = made(project, monkeypatch, "linux/amd64", lib())
    plain = amd.replace("-linux-amd64", "")
    (project / plain).write_bytes((project / amd).read_bytes())
    for name in (plain, "s.cdx.json"):
        save(project, bom(lib()))
        with pytest.raises(AvtError) as caught:
            sbom.scan(project, name, IMAGE, "1.4.0")
        assert (caught.value.code, caught.value.status) == ("SBOM_MISMATCH", "fail")
    assert releases.read_outcome(project, "sbom-scan") is None


def test_version_and_artifact_go_together(project):
    with pytest.raises(AvtError) as caught:
        sbom.scan(project, "s.cdx.json", ART, None)
    assert caught.value.code == "ARGS_INVALID"


def test_cli_with_a_real_process(project, run_script, tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "fakesyft.py").write_text(
        "import sys\nout = sys.argv[sys.argv.index('-o') + 1].split('=')[1]\n"
        f"open(out, 'w').write({json.dumps(bom(lib()))!r})\n", encoding="utf-8")
    import sys
    (project / ".team-memory/config/project.yaml").write_text(
        json.dumps({"tools": {"syft": [sys.executable, "-m", "fakesyft"]}}), encoding="utf-8")
    code, data = run_script("skills/supply-chain/scripts/sbom.py", "--artifact", ART, "--version",
                            "1.4.0", env={"PYTHONPATH": str(fake)})
    assert (code, data["status"], data["components"]) == (0, "pass", 1), data
    code, data = run_script("skills/supply-chain/scripts/sbom-scan.py", "--sbom", data["sbom"],
                            env={"PATH": str(fake)})
    assert code == 3 and data["details"][0]["code"] == "TOOL_NOT_INSTALLED"


# ---------------------------------------------------------------- SBOM modificato, componenti non coperti

def test_sbom_changed_after_generation(project, monkeypatch):
    Fake(monkeypatch, bom(lib("log4j"), lib("beta")))
    rel = sbom.generate(project, ART, version="1.4.0")[2]["sbom"]
    path = project / rel
    good = path.read_bytes()
    fake = Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(2))
    assert sbom.scan(project, rel, ART, "1.4.0")[0] == "pass"
    path.write_text(json.dumps(bom(lib("beta"))), encoding="utf-8")
    for args in ((ART, "1.4.0"), ()):  # anche senza artefatto: l'impronta c'è
        with pytest.raises(AvtError) as caught:
            sbom.scan(project, rel, *args)
        assert caught.value.code == "SBOM_MISMATCH"
    assert releases.read_outcome(project, "sbom-scan")["status"] == "fail" and len(fake.calls) == 1
    path.write_bytes(good)
    (project / (rel + ".sha256")).unlink()  # impronta mancante: non si sa che cosa ha scritto syft
    with pytest.raises(AvtError) as caught:
        sbom.scan(project, rel, ART, "1.4.0")
    assert caught.value.code == "SBOM_MISMATCH"


@pytest.mark.parametrize("purl,known", [
    ("pkg:deb/debian/x@1?distro=debian-12", True), ("pkg:deb/ubuntu/x@1", True),
    ("pkg:apk/alpine/x@1", True), ("pkg:apk/wolfi/x@1", True), ("pkg:rpm/redhat/x@1", True),
    ("pkg:rpm/rocky/x@1", True), ("pkg:rpm/sles/x@1", True), ("pkg:rpm/azurelinux/x@1", True), ("pkg:rpm/opensuse/x@1", True), ("pkg:npm/%40acme/x@1", True),
    ("pkg:rpm/amzn/x@1?distro=amzn-2", False), ("pkg:rpm/fedora/x@1", False), ("pkg:rpm/ol/x@1", False),
    ("pkg:deb/kali/x@1", False), ("pkg:deb/x@1", False), ("pkg:apk/boh/x@1", False)])
def test_distributions_known_to_osv(purl, known):
    found = sbom.components(bom({"type": "library", "name": "x", "version": "1", "purl": purl}))
    assert [c.checkable for c in found] == [known]


@pytest.mark.parametrize("line,status", [
    ("Filtered 1 local/unscannable package/s from the scan.", "not_run"),
    ("Filtered 2 ignored package/s from the scan.", "not_run"),
    ("Filtered 0 local/unscannable package/s from the scan.", "pass")])
def test_packages_filtered_by_the_scanner(project, monkeypatch, line, status):
    Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(1) + line)
    result = sbom.scan(project, save(project, bom(lib())))
    assert result[0] == status and [d.code for d in result[1]] == ["COMPONENT_NOT_CHECKED"] * (status != "pass")
    # anche accanto a una vulnerabilità che non blocca
    Fake(monkeypatch, returncode=1, stdout=osv(("alfa", "GHSA-1", "3")), stderr=FOUND.format(1) + line)
    assert sbom.scan(project, save(project, bom(lib())))[0] == status


def test_partial_count(project, monkeypatch):
    Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(1))
    result = sbom.scan(project, save(project, bom(lib(), lib("beta"))))
    assert result[0] == "not_run" and codes(result) == [("COMPONENT_NOT_CHECKED", "warning")]
    # con una vulnerabilità che non blocca il conteggio parziale vale lo stesso
    Fake(monkeypatch, returncode=1, stdout=osv(("alfa", "GHSA-1", "3")), stderr=FOUND.format(1))
    assert sbom.scan(project, save(project, bom(lib(), lib("beta"))))[0] == "not_run"


def test_scanner_command_and_environment(project, monkeypatch):
    monkeypatch.setenv("OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY", "x")
    fake = Fake(monkeypatch, stdout='{"results": []}', stderr=FOUND.format(1))
    sbom.scan(project, save(project, bom(lib())))
    argv, _, env = fake.calls[0]
    assert argv == ["osv-scanner", "scan", "source", "--format", "json", "-L", "sbom.cdx.json"]
    assert env["OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY"] is None


def test_platform_in_capitals(project):
    with pytest.raises(AvtError) as caught:
        sbom.generate(project, IMAGE, platform="LINUX/amd64")
    assert caught.value.code == "ARGS_INVALID" and "minuscolo" in caught.value.message


def rebuilt(monkeypatch, project, change):
    """Lo strumento finto lavora mentre qualcuno ricostruisce l'artefatto."""
    inner = tools.run

    def run(*args, **kw):
        change(project / ART)
        return inner(*args, **kw)

    monkeypatch.setattr(tools, "run", run)


@pytest.mark.parametrize("change", [lambda p: p.write_bytes(b"ricostruito"), lambda p: p.unlink()],
                         ids=["riscritto", "tolto"])
@pytest.mark.parametrize("version", ["1.4.0", None])
def test_artifact_rebuilt_while_generating(project, monkeypatch, change, version):
    Fake(monkeypatch, bom(lib()))
    rebuilt(monkeypatch, project, change)
    with pytest.raises(AvtError) as caught:
        sbom.generate(project, ART, version=version)
    assert (caught.value.code, str(caught.value.status)) == ("INPUT_UNREADABLE", "error")
    assert releases.read_outcome(project, "sbom") is None
    # nemmeno l'SBOM resta: porterebbe l'impronta del file di prima
    assert not (project / ".team-memory/stato/sbom").exists()


@pytest.mark.parametrize("answer", [{"stdout": '{"results": []}', "stderr": FOUND.format(1)},
                                    {"returncode": None, "timed_out": True}])
def test_artifact_rebuilt_while_scanning(project, monkeypatch, answer):
    Fake(monkeypatch, bom(lib()))
    made = sbom.generate(project, ART)[2]["sbom"]
    Fake(monkeypatch, **answer)
    rebuilt(monkeypatch, project, lambda p: p.write_bytes(b"ricostruito"))
    with pytest.raises(AvtError) as caught:
        sbom.scan(project, made, ART, "1.4.0")
    assert (caught.value.code, str(caught.value.status)) == ("INPUT_UNREADABLE", "error")
    assert releases.read_outcome(project, "sbom-scan") is None
