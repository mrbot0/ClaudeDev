"""`signature.py verify`: una firma vale solo per l'identità e l'emittente attesi. cosign finto."""
import pytest

from avt import releases, signature
from avt.errors import AvtError
from fakes import FakeRunner

WHO = "https://github.com/acme/app/.github/workflows/release.yml@refs/tags/v1.4.0"
ISSUER = "https://token.actions.githubusercontent.com"
ART, BUNDLE = "dist/app.tar.gz", "dist/app.tar.gz.sigstore.json"
IMAGE = "ghcr.io/acme/app@sha256:" + "a" * 64
SIGNED = f'schema_version: 1\nrelease: {{signer: {{identity: "{WHO}", issuer: "{ISSUER}"}}}}\n'
OTHER = ("Error: none of the expected identities matched what was in the certificate, got subjects "
         "[https://github.com/mallory/x/.github/workflows/r.yml@refs/heads/main]")


@pytest.fixture
def project(project_root):
    folder = project_root / ".team-memory/config"
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text(SIGNED, encoding="utf-8")
    (project_root / "dist").mkdir()
    for name in (ART, BUNDLE):
        (project_root / name).write_text("x", encoding="utf-8")
    return project_root


def verify(root, artifact=ART, bundle=BUNDLE, identity=WHO, issuer=ISSUER, version=None):
    return signature.verify(root, artifact, bundle, identity, issuer, version)


def test_valid_file(project, monkeypatch):
    fake = FakeRunner(monkeypatch).set("cosign", stderr="Verified OK")
    assert verify(project, version="1.4.0")[0] == "pass"
    argv = fake.argvs("cosign")[0]
    assert argv[1] == "verify-blob" and f"--certificate-identity={WHO}" in argv
    assert f"--certificate-oidc-issuer={ISSUER}" in argv and not any("regexp" in a for a in argv)
    done = releases.read_outcome(project, "signature")
    assert (done["status"], done["version"], done["artifact"]) == ("pass", "1.4.0", ART)


def test_valid_image(project, monkeypatch):
    fake = FakeRunner(monkeypatch).set("cosign")
    assert verify(project, IMAGE, None)[0] == "pass"
    assert fake.argvs("cosign")[0][1] == "verify" and fake.argvs("cosign")[0][-1] == IMAGE


@pytest.mark.parametrize("stderr", [
    OTHER, OTHER + " connection refused", "Error: invalid signature when validating ASN.1 encoded signature",
    "Error: qualcosa di nuovo", "Error: no signatures found"])
def test_other_identity_or_bad_signature(project, monkeypatch, stderr):
    FakeRunner(monkeypatch).set("cosign", returncode=1, stderr=stderr)
    status, details, _ = verify(project, version="1.4.0")
    assert status == "fail" and [d.code for d in details] == ["SIGNATURE_INVALID"]
    assert releases.read_outcome(project, "signature")["status"] == "fail"


@pytest.mark.parametrize("answer,status,code", [
    ({"missing": True, "returncode": None}, "not_run", "TOOL_NOT_INSTALLED"),
    ({"returncode": 1, "stderr": "Get https://rekor.sigstore.dev: no such host"}, "not_run",
     "REGISTRY_UNREACHABLE"),
    ({"returncode": 1, "stderr": "Error: unknown flag: --bundle"}, "error", "TOOL_ERROR"),
    ({"timed_out": True, "returncode": None}, "error", "TOOL_TIMEOUT")])
def test_not_verified(project, monkeypatch, answer, status, code):
    FakeRunner(monkeypatch).set("cosign", **answer)
    result = verify(project)
    assert result[0] == status and [d.code for d in result[1]] == [code]


@pytest.mark.parametrize("change", [
    {"identity": ""}, {"identity": "acme"}, {"identity": "a b@c"}, {"identity": ".*@acme.it"},
    {"issuer": ""}, {"issuer": "http://token.example"}, {"issuer": "https://*.example.com"},
    {"bundle": None}, {"artifact": IMAGE}, {"artifact": "ghcr.io/acme/app:1.4.0"},
    {"bundle": "../b.json"}])
def test_refused_before_starting(project, monkeypatch, change):
    fake = FakeRunner(monkeypatch).set("cosign")
    with pytest.raises(AvtError):
        verify(project, **change)
    assert fake.calls == []


def declare(root, text):
    (root / ".team-memory/config/project.yaml").write_text(f"schema_version: 1\n{text}\n", encoding="utf-8")


def test_the_outcome_keeps_the_signer(project, monkeypatch):
    FakeRunner(monkeypatch).set("cosign")
    verify(project, version="1.4.0")
    assert releases.read_outcome(project, "signature")["signer"] == {"identity": WHO, "issuer": ISSUER}


@pytest.mark.parametrize("args,config,code", [
    ({"identity": WHO.replace("acme", "mallory")}, None, "SIGNER_MISMATCH"),
    ({"issuer": "https://accounts.google.com"}, None, "SIGNER_MISMATCH"),
    ({}, "", "SIGNER_NOT_DECLARED"), ({}, "release: {platforms: [linux/amd64]}", "SIGNER_NOT_DECLARED"),
    ({}, "release: {signer: acme}", "CONFIG_INVALID")])
def test_only_the_declared_signer_is_recorded(project, monkeypatch, args, config, code):
    fake = FakeRunner(monkeypatch).set("cosign")
    if config is not None:
        declare(project, config)
    with pytest.raises(AvtError) as caught:
        verify(project, version="1.4.0", **args)
    assert caught.value.code == code and "release.signer" in caught.value.message
    assert caught.value.status == ("error" if code == "CONFIG_INVALID" else "fail")
    assert releases.read_outcome(project, "signature") is None and fake.calls == []
    assert verify(project, **args)[0] == "pass"  # senza --version la verifica è libera
    assert releases.read_outcome(project, "signature") is None


def test_the_declared_identity_follows_the_version(project, monkeypatch):
    FakeRunner(monkeypatch).set("cosign")
    declare(project, SIGNED.split("\n")[1].replace("1.4.0", "{version}"))
    assert verify(project, version="1.4.0")[0] == "pass"
    assert releases.read_outcome(project, "signature")["signer"]["identity"] == WHO
    with pytest.raises(AvtError) as caught:  # la firma della 1.4.0 non vale per la 1.5.0
        verify(project, version="1.5.0")
    assert caught.value.code == "SIGNER_MISMATCH"


def test_trust_cannot_come_from_the_environment(project, monkeypatch):
    seen = {}

    class Runner(FakeRunner):
        def __call__(self, argv, cwd, timeout_s, env=None):
            seen.update(env)
            return super().__call__(argv, cwd, timeout_s, env)

    monkeypatch.setenv("SIGSTORE_ROOT_FILE", "x.pem")
    monkeypatch.setenv("COSIGN_EXPERIMENTAL", "1")
    monkeypatch.setenv("TUF_ROOT", "x")
    Runner(monkeypatch).set("cosign")
    verify(project)
    assert seen["SIGSTORE_ROOT_FILE"] is None and seen["COSIGN_EXPERIMENTAL"] is None
    assert seen["TUF_ROOT"] is None


def test_cli_requires_identity(project, run_script):
    code, data = run_script("skills/supply-chain/scripts/signature.py", "verify", "--artifact", ART,
                            "--bundle", BUNDLE)
    assert code == 2 and data["details"][0]["code"] == "ARGS_INVALID"
    code, data = run_script("skills/supply-chain/scripts/signature.py", "verify", "--artifact", ART,
                            "--bundle", BUNDLE, "--identity", WHO, "--issuer", ISSUER, env={"PATH": ""})
    assert code == 3 and data["details"][0]["code"] == "TOOL_NOT_INSTALLED"


@pytest.mark.parametrize("version", ["1.4.0", None])
@pytest.mark.parametrize("returncode", [0, 1])
def test_artifact_rebuilt_while_verifying(project, monkeypatch, version, returncode):
    class Runner(FakeRunner):
        def __call__(self, *args, **kw):
            (project / ART).write_text("ricostruito", encoding="utf-8")
            return super().__call__(*args, **kw)

    Runner(monkeypatch).set("cosign", returncode=returncode)
    with pytest.raises(AvtError) as caught:
        verify(project, version=version)
    assert (caught.value.code, str(caught.value.status)) == ("INPUT_UNREADABLE", "error")
    assert releases.read_outcome(project, "signature") is None
