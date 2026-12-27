"""`registry-check.py`: ultima versione stabile dai registri pubblici. Nessuna richiesta vera: ogni
risposta e finta."""
import gzip
import json
import time
import tracemalloc

import pytest

from avt import deps, httpget, pkgorigin, registries
from avt.errors import AvtError

SCRIPT = "skills/external-knowledge/scripts/registry-check.py"


class Net:
    """Al posto di `httpget.get`: risposte preparate per indirizzo, richieste registrate."""

    def __init__(self, monkeypatch):
        self.asked, self.answers = [], {}
        monkeypatch.setattr(httpget, "get", self)

    def set(self, url, body=b"", status=200, pairs=(), truncated=False):
        if not isinstance(body, bytes):
            body = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.answers[url] = httpget.Response(status, list(pairs), body, truncated)

    def __call__(self, url, headers=None, **_):
        self.asked.append(url)
        if url not in self.answers:
            raise httpget.RequestFailed("ConnectionRefusedError: rete assente")
        return self.answers[url]


@pytest.fixture
def net(monkeypatch):
    for name in ("GOPRIVATE", "GONOPROXY", "GONOSUMDB"):
        monkeypatch.delenv(name, raising=False)
    return Net(monkeypatch)


PYPI = "https://pypi.org/pypi/fastapi/json"


def _pypi(version="0.121.0", **info):
    return {"info": {"version": version, "yanked": False, "license_expression": "MIT", **info},
            "releases": {}, "urls": [{"upload_time_iso_8601": "2026-09-01T10:00:00.000000Z"}]}


def _check(root, ecosystem, package, public=True):
    return registries.check(root, ecosystem, package, public)


def _code(root, ecosystem, package, public=True):
    with pytest.raises(AvtError) as exc:
        registries.check(root, ecosystem, package, public)
    return exc.value.code, exc.value.status


# ---------------------------------------------------------------- risposte valide
def test_pypi(project_root, net):
    net.set(PYPI, _pypi())
    status, details, extra = _check(project_root, "pypi", "FastAPI")
    assert status == "pass" and details == [] and net.asked == [PYPI]
    assert extra["latest_stable"] == "0.121.0" and extra["license"] == "MIT"
    assert extra["released"] == "2026-09-01" and extra["checked"] == "2026-10-17"
    assert extra["source_url"] == PYPI


def test_npm_scoped_and_deprecated(project_root, net):
    net.set("https://registry.npmjs.org/@types%2Fnode/latest",
            {"version": "24.1.0", "license": "MIT", "deprecated": "usa altro " * 100})
    status, details, extra = _check(project_root, "npm", "@types/node")
    assert status == "pass" and extra["latest_stable"] == "24.1.0"
    assert [(d.code, d.severity) for d in details] == [("PACKAGE_DEPRECATED", "warning")]
    assert len(details[0].message) < 300


def test_crates(project_root, net):
    net.set("https://crates.io/api/v1/crates/serde", {
        "crate": {"max_stable_version": "1.0.228", "newest_version": "2.0.0-rc1"},
        "versions": [{"num": "1.0.228", "license": "MIT OR Apache-2.0",
                      "created_at": "2025-09-27T16:51:35Z"}]})
    _, _, extra = _check(project_root, "crates", "serde")
    assert (extra["latest_stable"], extra["license"], extra["released"]) == (
        "1.0.228", "MIT OR Apache-2.0", "2025-09-27")


def test_go_escapes_capitals(project_root, net):
    net.set("https://proxy.golang.org/github.com/!burnt!sushi/toml/@latest",
            {"Version": "v1.5.0", "Time": "2025-03-18T00:00:00Z"})
    _, _, extra = _check(project_root, "go", "github.com/BurntSushi/toml")
    assert extra["latest_stable"] == "v1.5.0"


def _nuget_entry(version, **more):
    return {"catalogEntry": {"version": version, "listed": True, **more}}


NUGET = "https://api.nuget.org/v3/registration5-gz-semver2/newtonsoft.json/index.json"


def test_nuget_skips_unlisted_and_prerelease(project_root, net):
    page = NUGET.replace("index.json", "page/1/2.json")
    index = {"items": [{"@id": page}, {"items": [_nuget_entry("14.0.0-beta1"),
                                                  _nuget_entry("99.0.0", listed=False)]}]}
    net.set(NUGET, gzip.compress(json.dumps(index).encode()))
    net.set(page, {"items": [_nuget_entry("9.0.1"), _nuget_entry("13.0.4.1", licenseExpression="MIT"),
                             _nuget_entry("13.0.4")]})
    _, _, extra = _check(project_root, "nuget", "Newtonsoft.Json")
    assert extra["latest_stable"] == "13.0.4.1" and extra["license"] == "MIT"


def test_nuget_page_on_another_host_is_not_asked(project_root, net):
    net.set(NUGET, {"items": [{"@id": "https://evil.example/page.json"}]})
    assert _code(project_root, "nuget", "Newtonsoft.Json") == ("RESPONSE_INVALID", "not_run")
    assert net.asked == [NUGET]


def test_nuget_gzip_bomb(project_root, net):
    net.set(NUGET, gzip.compress(b" " * (registries.MAX_UNPACKED_BYTES + 1)))
    assert _code(project_root, "nuget", "Newtonsoft.Json") == ("RESPONSE_INVALID", "not_run")


MAVEN = "https://repo1.maven.org/maven2/com/google/guava/guava/maven-metadata.xml"


def _maven(*found):
    return ("<metadata><versioning><versions>" + "".join(f"<version>{v}</version>" for v in found)
            + "</versions></versioning></metadata>")


@pytest.mark.parametrize("found, expected", [
    (("9.0", "10.0", "10.1-rc1", "11.0-SNAPSHOT"), "10.0"),
    (("23.0", "33.0.0-android", "33.0.0-jre"), "33.0.0-jre"),
    (("5.0.0.Alpha1", "4.0.0.Final"), "4.0.0.Final"),
    (("1.0", "2.0-M1"), "1.0"), (("2024.1", "2025.2"), "2025.2")])
def test_maven(project_root, net, found, expected):
    net.set(MAVEN, _maven(*found))
    _, _, extra = _check(project_root, "maven", "com.google.guava:guava")
    assert extra["latest_stable"] == expected


@pytest.mark.parametrize("found, release, expected", [
    (("2.20.0", "20030203.000550"), "2.20.0", "2.20.0"),
    (("1.0", "1.1", "202401.1", "202609.1"), "202609.1", "202609.1"),
    (("1.0", "1.1", "202609.1"), None, None), (("1.0", "1.1", "202609.1"), "1.0", None),
    (("1.0", "202609.1"), "9.9", None)])
def test_maven_dates_and_numbers(project_root, net, found, release, expected):
    text = _maven(*found)
    if release:
        text = text.replace("<versions>", f"<release>{release}</release><versions>")
    net.set(MAVEN, text)
    if expected:
        assert _check(project_root, "maven", "com.google.guava:guava")[2][
            "latest_stable"] == expected
    else:
        assert _code(project_root, "maven", "com.google.guava:guava")[0] == "RESPONSE_INVALID"


@pytest.mark.parametrize("body", [{"items": []}, {"items": [{"items": []}]}])
def test_nuget_empty_index(project_root, net, body):
    net.set(NUGET, body)
    assert _code(project_root, "nuget", "Newtonsoft.Json") == ("RESPONSE_INVALID", "not_run")


def test_npm_messages(project_root, net):
    url = "https://registry.npmjs.org/x/latest"
    net.set(url, {"version": "2.0.0-beta.1"})
    assert "latest" in _check(project_root, "npm", "x")[1][0].message
    net.set(url, {"version": "2.0.0", "deprecated": True, "license": {"type": "MIT"}})
    _, details, extra = _check(project_root, "npm", "x")
    assert [d.code for d in details] == ["PACKAGE_DEPRECATED"] and extra["deprecated"]
    assert extra["license"] == "MIT"


def test_maven_unknown_qualifier_is_declared(project_root, net):
    net.set(MAVEN, _maven("1.0", "2.0-boh"))
    assert _code(project_root, "maven", "com.google.guava:guava") == ("RESPONSE_INVALID", "not_run")


def test_maven_entities_refused(project_root, net):
    net.set(MAVEN, '<!DOCTYPE x [<!ENTITY a "1.0">]>' + _maven("&a;"))
    assert _code(project_root, "maven", "com.google.guava:guava")[0] == "RESPONSE_INVALID"


# ---------------------------------------------------------------- mai "aggiornato" senza certezza
@pytest.mark.parametrize("ecosystem, package, url, body", [
    ("pypi", "fastapi", PYPI, _pypi("1.0.0rc1")),
    ("pypi", "fastapi", PYPI, _pypi(yanked=True)),
    ("npm", "x", "https://registry.npmjs.org/x/latest", {"version": "1.0.0-beta.1"}),
    ("crates", "x", "https://crates.io/api/v1/crates/x", {"crate": {"max_stable_version": None}}),
    ("go", "github.com/a/x", "https://proxy.golang.org/github.com/a/x/@latest",
     {"Version": "v0.0.0-20260101000000-abcdefabcdef"}),
    ("nuget", "Newtonsoft.Json", NUGET, {"items": [{"items": [_nuget_entry("1.0.0-a")]}]}),
    ("maven", "com.google.guava:guava", MAVEN, _maven("1.0-alpha")),
])
def test_only_prereleases(project_root, net, ecosystem, package, url, body):
    net.set(url, body)
    status, details, extra = _check(project_root, ecosystem, package)
    assert status == "fail" and [d.code for d in details] == ["NO_STABLE_VERSION"]
    assert extra["latest_stable"] is None


@pytest.mark.parametrize("body", [b"", b"{", b"[]", b"null", b"\xff\xfe", b"{}", b'{"info": []}',
                                  b'{"info": {"version": 3}}', b'{"info": {"version": "latest!"}}',
                                  pytest.param(b"[" * 200_000, id="annidata")])
def test_malformed(project_root, net, body):
    net.set(PYPI, body)
    assert _code(project_root, "pypi", "fastapi") == ("RESPONSE_INVALID", "not_run")


@pytest.mark.parametrize("status, code", [
    (404, "PACKAGE_NOT_FOUND"), (410, "PACKAGE_NOT_FOUND"), (403, "REGISTRY_UNREACHABLE"),
    (429, "REGISTRY_UNREACHABLE"), (500, "REGISTRY_UNREACHABLE")])
def test_statuses(project_root, net, status, code):
    net.set(PYPI, _pypi(), status=status)
    assert _code(project_root, "pypi", "fastapi") == (code, "not_run")


def test_redirect_is_not_followed(project_root, net):
    net.set(PYPI, status=302, pairs=[("Location", "https://evil.example/fastapi")])
    assert _code(project_root, "pypi", "fastapi") == ("REGISTRY_UNREACHABLE", "not_run")
    assert net.asked == [PYPI]


def test_no_network(project_root, net):
    assert _code(project_root, "pypi", "fastapi") == ("REGISTRY_UNREACHABLE", "not_run")


def test_truncated_answer_uses_only_complete_members(project_root, net):
    text = json.dumps(_pypi())
    net.set(PYPI, text[:text.index('"urls"')], truncated=True)
    assert _check(project_root, "pypi", "fastapi")[2]["latest_stable"] == "0.121.0"
    net.set(PYPI, text[:30], truncated=True)
    assert _code(project_root, "pypi", "fastapi") == ("RESPONSE_INVALID", "not_run")


def test_huge_answer_is_linear(project_root, net):
    net.set(MAVEN, _maven(*(f"1.{i}" for i in range(40_000))))
    start = time.perf_counter()
    assert _check(project_root, "maven", "com.google.guava:guava")[2][
        "latest_stable"] == "1.39999"
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize("ecosystem, package", [
    ("pypi", "../x"), ("pypi", "a/b"), ("pypi", "a?b=1"), ("pypi", ""), ("npm", "@a/../b"),
    ("npm", "a#b"), ("npm", "x" * 300), ("crates", "a b"), ("go", "nohost/x"), ("go", "a.io/../x"),
    ("nuget", ".."), ("maven", "guava"), ("maven", "a..b:c"), ("maven", "a:.."),
    ("pypi", "fastapi\n")])
def test_bad_names_never_leave(project_root, net, ecosystem, package):
    assert _code(project_root, ecosystem, package) == ("ARGS_INVALID", "error")
    assert net.asked == []


# ---------------------------------------------------------------- pacchetti privati
def _write(root, files):
    if deps.tomllib is None and any(n.lower().endswith((".toml", "pipfile", "cargo.lock", "uv.lock",
                                                        "poetry.lock", "/config")) for n in files):
        pytest.skip("tomllib da Python 3.11")
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("ecosystem, package, files", [
    ("npm", "@acme/ui", {".npmrc": "@acme:registry=https://npm.acme.test/\n"}),
    ("npm", "ui", {".npmrc": "registry=https://npm.acme.test/\n",
                   "package.json": '{"dependencies": {"ui": "1.0.0"}}'}),
    ("npm", "ui", {".npmrc": "registry=${NPM_REGISTRY}\n",
                   "package.json": '{"dependencies": {"ui": "1.0.0"}}'}),
    ("npm", "ui", {".yarnrc.yml": 'npmRegistryServer: "https://npm.acme.test"\n',
                   "yarn.lock": "", "package.json": '{"dependencies": {"ui": "1.0.0"}}'}),
    ("npm", "ui", {"package.json": '{"dependencies": {"ui": "git+https://git.acme.test/ui.git"}}'}),
    ("pypi", "acme_core", {"requirements.txt":
                           "--extra-index-url https://u:p@pypi.acme.test/simple\nacme-core==1\n"}),
    ("pypi", "acme-core", {"pyproject.toml": '[project]\nname="a"\ndependencies=["acme_core"]\n'
                           '[[tool.uv.index]]\nname="x"\nurl="https://pypi.acme.test/simple"\n'}),
    ("pypi", "acme-core", {"pyproject.toml": '[tool.poetry.dependencies]\nacme-core="1"\n'
                           '[[tool.poetry.source]]\nname="x"\nurl="https://pypi.acme.test/simple"\n'}),
    ("pypi", "acme-core", {"Pipfile": '[[source]]\nurl = "https://pypi.acme.test/simple"\n'
                           '[packages]\nacme-core = "*"\n'}),
    ("pypi", "acme-core", {"pip.conf": "[global]\nextra-index-url =\n  https://pypi.org/simple\n"
                           "  https://pypi.acme.test/simple\n", "requirements.txt": "acme-core==1"}),
    ("crates", "acme", {"Cargo.toml": '[package]\nname="a"\n[dependencies]\n'
                        'acme = { version = "1", registry = "corp" }\n'}),
    ("crates", "acme", {".cargo/config.toml": '[source.corp]\nregistry = "https://c.acme.test"\n',
                        "Cargo.toml": '[package]\nname="a"\n[dependencies]\nacme = "1"\n'}),
    ("go", "a.io/x", {"go.mod": "module m\nrequire a.io/x v1.0.0\nreplace a.io/x => ../x\n"}),
    ("nuget", "Acme.Core", {"NuGet.Config": '<add key="x" value="https://n.acme.test/v3/index.json"/>',
                            "a.csproj": '<PackageReference Include="acme.core" />'}),
    ("maven", "com.acme:core", {"pom.xml": "<project><repositories><repository><url>https://m.acme.test"
                                "</url></repository></repositories></project>"}),
    ("maven", "com.acme:core", {"build.gradle.kts": 'maven { url = uri("https://m.acme.test") }\n'
                                'implementation("com.acme:core:1.0")'}),
])
def test_private_packages_are_not_asked(project_root, net, ecosystem, package, files):
    _write(project_root, files)
    assert _code(project_root, ecosystem, package, False) == ("PRIVATE_REGISTRY", "not_run")
    assert net.asked == []


LOCK_NPM = json.dumps({"lockfileVersion": 3, "packages": {
    "": {"name": "app"}, "p/lib": {"name": "@acme/lib"},
    "node_modules/ui": {"version": "1.0.0", "resolved": "https://npm.acme.test/ui/-/ui-1.0.0.tgz"},
    "node_modules/@types/node": {
        "version": "1.0.0", "resolved": "https://registry.npmjs.org/@types/node/-/node-1.0.0.tgz"}}})
POETRY = ('[[package]]\nname = "acme-core"\nversion = "1.0"\n[package.source]\ntype = "legacy"\n'
          'url = "https://pypi.acme.test/simple"\n\n[[package]]\nname = "fastapi"\nversion = "1"\n')
UV = ('[[package]]\nname = "acme-core"\nsource = { registry = "https://pypi.acme.test/simple" }\n'
      '[[package]]\nname = "fastapi"\nsource = { registry = "https://pypi.org/simple" }\n'
      '[[package]]\nname = "mio"\nsource = { editable = "." }\n')
CARGO = ('[[package]]\nname = "acme"\nsource = "registry+https://c.acme.test/index"\n'
         '[[package]]\nname = "interno"\nversion = "0.1.0"\n[[package]]\nname = "serde"\n'
         'source = "registry+https://github.com/rust-lang/crates.io-index"\n')
YARN = ('ui@1.0.0:\n  version "1.0.0"\n  resolved "https://npm.acme.test/ui/-/ui-1.0.0.tgz#a"\n\n'
        '"@types/node@^1":\n  resolved "https://registry.yarnpkg.com/@types/node/-/node-1.tgz#b"\n')
BERRY = ('"ui@npm:^1":\n  resolution: "ui@npm:1.0.0::__archiveUrl=https%3A%2F%2Fnpm.acme.test%2Fui"\n'
         '"@acme/lib@workspace:p/lib":\n  resolution: "@acme/lib@workspace:p/lib"\n')
PNPM = "packages:\n\n  /ui@1.0.0:\n    resolution: {tarball: https://npm.acme.test/ui.tgz}\n"


@pytest.mark.parametrize("ecosystem, package, files", [
    ("npm", "ui", {"package-lock.json": LOCK_NPM}), ("npm", "@acme/lib", {"package-lock.json": LOCK_NPM}),
    ("npm", "ui", {"yarn.lock": YARN}), ("npm", "ui", {"yarn.lock": BERRY}),
    ("npm", "@acme/lib", {"yarn.lock": BERRY}), ("npm", "ui", {"pnpm-lock.yaml": PNPM}),
    ("npm", "ui", {"bun.lock": '"ui": ["ui@1.0.0", "https://npm.acme.test/ui.tgz", {}, ""],\n'}),
    ("pypi", "Acme_Core", {"poetry.lock": POETRY}), ("pypi", "acme-core", {"uv.lock": UV}),
    ("pypi", "mio", {"uv.lock": UV}), ("crates", "acme", {"Cargo.lock": CARGO}),
    ("pypi", "acme", {"Pipfile.lock": json.dumps({
        "_meta": {"sources": [{"name": "x", "url": "https://pypi.acme.test/simple"}]},
        "default": {"acme": {"index": "x"}}})}),
    ("crates", "interno", {"Cargo.lock": CARGO}),
    ("npm", "acme-app", {"package.json": '{"name": "acme-app", "private": true}'}),
    ("npm", "@acme/lib", {"p/lib/package.json": '{"name": "@acme/lib"}'}),
    ("pypi", "acme.app", {"pyproject.toml": '[project]\nname = "acme-app"\n'}),
    ("pypi", "acme-app", {"pyproject.toml": '[tool.poetry]\nname = "acme-app"\n'}),
    ("pypi", "acme-app", {"setup.cfg": "[metadata]\nname = acme-app\n"}),
    ("pypi", "acme-app", {"setup.py": "setup(name='acme-app')"}),
    ("crates", "acme", {"x/Cargo.toml": '[package]\nname = "acme"\n'}),
    ("go", "github.com/acme/app/v2", {"go.mod": "module github.com/acme/app\n"}),
    ("nuget", "Acme.Core", {"src/Acme.Core.csproj": "<Project/>"}),
    ("maven", "com.acme:app", {"pom.xml": '<project xmlns="http://maven.apache.org/POM/4.0.0"><parent>'
                               "<groupId>com.acme</groupId></parent><artifactId>app</artifactId>"
                               "</project>"}),
    ("maven", "com.acme:core", {"settings.gradle": "rootProject.name = 'app'\ninclude ':core'\n",
                                "build.gradle": "group = 'com.acme'\n"}),
    ("npm", "@acme/new", {".npmrc": "@acme:registry=https://npm.acme.test/\n"}),
])
def test_proved_private_even_with_public(project_root, net, ecosystem, package, files):
    _write(project_root, files)
    assert _code(project_root, ecosystem, package, True) == ("PRIVATE_REGISTRY", "not_run")
    assert net.asked == []


NPM_NO_ORIGIN = json.dumps({"packages": {"node_modules/ui": {"version": "1.0.0"}}})


@pytest.mark.parametrize("ecosystem, package, files", [
    ("pypi", "fastapi", {}), ("npm", "react", {}), ("crates", "log", {}), ("go", "github.com/a/b", {}),
    ("nuget", "Newtonsoft.Json", {}), ("maven", "com.google.guava:guava", {}),
    # dichiarato, ma nessuna origine scritta
    ("pypi", "fastapi", {"requirements.txt": "-i https://pypi.org/simple\nfastapi==0.1\n"}),
    ("pypi", "fastapi", {"poetry.lock": POETRY}), ("npm", "ui", {"package-lock.json": NPM_NO_ORIGIN}),
    ("npm", "ui", {"bun.lock": '"ui": ["ui@1.0.0", "", {}, "sha512-x"],\n'}),
    ("go", "github.com/a/b", {"go.mod": "module x.io/y\nrequire github.com/a/b v1.0.0\n",
                              "go.sum": "github.com/a/b v1.0.0 h1:x=\n"}),
    # nel lockfile c'è un altro pacchetto
    ("npm", "@types/altro", {"package-lock.json": LOCK_NPM}), ("npm", "react", {"yarn.lock": "x"}),
    # l'indirizzo pubblico è di un pacchetto con un altro nome
    ("npm", "alias", {"package-lock.json": json.dumps({"packages": {"node_modules/alias": {
        "resolved": "https://registry.npmjs.org/react/-/react-1.tgz"}}})}),
])
def test_not_shown_public_needs_a_declaration(project_root, net, ecosystem, package, files):
    _write(project_root, files)
    with pytest.raises(AvtError) as exc:
        _check(project_root, ecosystem, package, False)
    assert (exc.value.code, exc.value.status) == ("PRIVATE_REGISTRY", "not_run")
    assert "--public" in exc.value.message and net.asked == []
    assert _code(project_root, ecosystem, package) == ("REGISTRY_UNREACHABLE", "not_run")
    assert len(net.asked) == 1


@pytest.mark.parametrize("ecosystem, package, files", [
    ("npm", "@types/node", {"package-lock.json": LOCK_NPM}), ("npm", "@types/node", {"yarn.lock": YARN}),
    ("pypi", "FastAPI", {"uv.lock": UV}), ("crates", "serde", {"Cargo.lock": CARGO})])
def test_lockfile_proves_public(project_root, net, ecosystem, package, files):
    _write(project_root, files)
    assert _code(project_root, ecosystem, package, False)[0] == "REGISTRY_UNREACHABLE"


@pytest.mark.parametrize("ecosystem, package, files", [
    ("npm", "@acme/new", {".yarnrc.yml": "npmScopes:\n  acme:\n    npmRegistryServer: '${CORP}'\n"}),
    ("npm", "@acme/new", {".yarnrc": '"@acme:registry" "https://npm.acme.test"\n'}),
    ("npm", "@acme/new", {"pnpm-workspace.yaml": 'registries:\n  "@acme": https://npm.acme.test/\n'}),
    ("npm", "@acme/new", {"bunfig.toml": '[install.scopes]\nacme = "https://npm.acme.test"\n'}),
    ("pypi", "acme-core", {"pyproject.toml": '[tool.uv.sources]\nacme-core = { index = "corp" }\n'}),
    ("pypi", "acme-core", {"pyproject.toml": '[tool.uv.sources.acme_core]\nindex = "corp"\n'}),
    ("pypi", "acme-core", {"pyproject.toml": "[tool.poetry.dependencies]\n"
                           'acme-core = {version = "1", source = "corp"}\n'}),
    ("pypi", "acme-core", {"Pipfile": '[[source]]\nname = "pypi"\nurl = "https://p.acme.test/simple"\n'
                           '[packages]\nacme-core = {version = "*", index = "pypi"}\n'}),
    ("crates", "acme", {"Cargo.toml": '[dependencies.acme]\nversion = "1"\nregistry = "corp"\n'}),
    ("nuget", "Acme.Core", {"nuget.config": '<configuration><packageSources><add key="corp" value='
                            '"https://n.acme.test/v3"/></packageSources><packageSourceMapping>'
                            '<packageSource key="corp"><package pattern="Acme.*"/></packageSource>'
                            "</packageSourceMapping></configuration>"}),
    ("maven", "com.acme:core", {"build.gradle": "repositories {\n maven {\n  url 'https://m.acme.test'\n"
                                "  content { includeGroup 'com.acme' }\n }\n mavenCentral()\n}\n"}),
    ("maven", "com.acme.x:core", {"build.gradle.kts": "exclusiveContent {\n forRepository { maven { url = "
                                  'uri(repo) } }\n filter { includeGroupByRegex("com\\\\.acme.*") }\n}\n'}),
])
def test_declared_private_for_the_package(project_root, net, ecosystem, package, files):
    _write(project_root, files)
    assert _code(project_root, ecosystem, package) == ("PRIVATE_REGISTRY", "not_run")
    assert net.asked == []


@pytest.mark.parametrize("ecosystem, package, files", [
    # registro interno per tutto: il pacchetto dichiarato pubblico si chiede
    ("npm", "react", {".npmrc": "registry=https://npm.acme.test/\n"}),
    ("npm", "@types/node", {".npmrc": "@acme:registry=https://npm.acme.test/\n"}),
    ("npm", "@types/node", {".npmrc": "@types:registry=https://registry.npmjs.org/\n"}),
    ("pypi", "fastapi", {"requirements.txt": "-i https://p.acme.test/simple\nfastapi==0.1\n"}),
    ("pypi", "fastapi", {"Pipfile": '[[source]]\nname = "pypi"\nurl = "https://pypi.org/simple"\n'
                         '[packages]\nfastapi = {version = "*", index = "pypi"}\n'}),
    ("maven", "com.google.guava:guava", {"build.gradle": "group = 'com.acme'\n", "settings.gradle":
                                         "include ':guava'\n"}),
    ("maven", "com.google.x:y", {"build.gradle": "maven { url 'https://m.acme.test' }\ngoogle {\n content"
                                 ' { includeGroup("com.google.x") }\n}\n'}),
])
def test_declaration_is_enough(project_root, net, ecosystem, package, files):
    _write(project_root, files)
    assert _code(project_root, ecosystem, package)[0] == "REGISTRY_UNREACHABLE"


PIPFILE = ('[[source]]\nurl = "https://pypi.org/simple"\nname = "pypi"\n[[source]]\n'
           'url = "https://pypi.acme.test/simple"\nname = "corp"\n[packages]\n'
           'fastapi = {version = "*", index = "pypi"}\nacme-core = {version = "*", index = "corp"}\n')
UV_INDEX = ('[tool.uv.sources]\nfastapi = { index = "main" }\nacme-core = [{ index = "corp" }]\n'
            '[[tool.uv.index]]\nurl = "https://pypi.org/simple"\nname = "main"\n'
            '[[tool.uv.index]]\nurl = "https://pypi.acme.test/simple"\nname = "corp"\n')
ANDROID = {"settings.gradle.kts": 'rootProject.name = "MyApp"\ninclude(":core")\n'}
ALIAS = '[dependencies]\nx = { version = "1", package = "acme", registry = "corp" }\n'
ALIAS_TABLE = '[target.x.dependencies.x]\npackage = "acme"\nregistry = "corp"\n'
SCOPES = '[install.scopes]\n"@acme" = { url = "https://npm.acme.test/", token = "x" }\n'


@pytest.mark.parametrize("ecosystem, package, files, code", [
    ("pypi", "fastapi", {"Pipfile": PIPFILE}, "REGISTRY_UNREACHABLE"),
    ("pypi", "acme-core", {"Pipfile": PIPFILE}, "PRIVATE_REGISTRY"),
    ("pypi", "fastapi", {"pyproject.toml": UV_INDEX}, "REGISTRY_UNREACHABLE"),
    ("pypi", "acme-core", {"pyproject.toml": UV_INDEX}, "PRIVATE_REGISTRY"),
    ("npm", "@acme/ui", {"bunfig.toml": SCOPES}, "PRIVATE_REGISTRY"),
    ("npm", "@acme/ui", {"bunfig.toml": '[install.scopes]\n"@acme" = "https://npm.acme.test/"\n'},
     "PRIVATE_REGISTRY"),
    ("crates", "acme", {"Cargo.toml": ALIAS}, "PRIVATE_REGISTRY"),
    ("crates", "acme", {"Cargo.toml": ALIAS_TABLE}, "PRIVATE_REGISTRY"),
    ("maven", "androidx.core:core", ANDROID, "REGISTRY_UNREACHABLE"),
    ("pypi", "acme", {"uv.lock": '[[package]]\nname = "acme"\nsource = { registry = "../indice" }\n'},
     "PRIVATE_REGISTRY"),
])
def test_tables_whatever_the_order(project_root, net, ecosystem, package, files, code):
    _write(project_root, files)
    assert _code(project_root, ecosystem, package)[0] == code


@pytest.mark.parametrize("name, config, proved", [
    ("config.toml", '[source.crates-io]\nreplace-with = "corp"\n[source.corp]\n'
                    'registry = "https://c.acme.test"\n', False),
    ("config", '[source.crates-io]\nreplace-with = "v"\n[source.v]\ndirectory = "vendor"\n', False),
    ("config.toml", "rotto", False), ("config.toml", "[build]\njobs = 2\n", True),
    ("config.toml", '[source.crates-io]\nreplace-with = "s"\n[source.s]\n'
                    'registry = "sparse+https://index.crates.io/"\n', True)])
def test_cargo_source_replacement(project_root, net, name, config, proved):
    _write(project_root, {f".cargo/{name}": config, "Cargo.lock": CARGO})
    assert _code(project_root, "crates", "serde", False)[0] == (
        "REGISTRY_UNREACHABLE" if proved else "PRIVATE_REGISTRY")
    assert _code(project_root, "crates", "serde")[0] == "REGISTRY_UNREACHABLE"


@pytest.mark.parametrize("broken", ["parser", "text"])
def test_unread_toml_proves_nothing(project_root, net, monkeypatch, broken):
    _write(project_root, {"uv.lock": UV + ("[rotto" if broken == "text" else "")})
    if broken == "parser":
        monkeypatch.setattr(deps, "tomllib", None)
    assert _code(project_root, "pypi", "fastapi", False)[0] == "PRIVATE_REGISTRY"
    net.set(PYPI, _pypi())
    assert [(d.code, d.where) for d in _check(project_root, "pypi", "fastapi")[1]] == [
        ("FILE_SKIPPED", "uv.lock")]


@pytest.mark.parametrize("ecosystem, name, text", [
    ("pypi", "uv.lock", "package = 3"), ("pypi", "uv.lock", "package = [3]"),
    ("pypi", "Pipfile.lock", '{"_meta": {"sources": 3}}'), ("pypi", "Pipfile.lock", '{"_meta": 3}'),
    ("npm", "package-lock.json", "[]"), ("npm", "package.json", "3"),
    ("nuget", "nuget.config", "<!DOCTYPE x><a/>")])
def test_odd_shapes_are_unread(project_root, net, ecosystem, name, text):
    _write(project_root, {name: text})
    package, url, body = {"pypi": ("fastapi", PYPI, _pypi()), "npm": (
        "x", "https://registry.npmjs.org/x/latest", {"version": "1.0.0"}), "nuget": (
        "Newtonsoft.Json", NUGET, {"items": [{"items": [_nuget_entry("1.0.0")]}]})}[ecosystem]
    net.set(url, body)
    assert [d.code for d in _check(project_root, ecosystem, package)[1]] == ["FILE_SKIPPED"]


@pytest.mark.parametrize("names", [900, 4000])
def test_long_yarn_header_is_linear(project_root, net, names):
    _write(project_root, {"yarn.lock": ",".join(f"a{i}@1" for i in range(names)) + ":\n"
                          + "  resolved https://registry.yarnpkg.com/a1/-/a1-1.tgz\n" * 40_000})
    start = time.perf_counter()
    _code(project_root, "npm", "x")
    assert time.perf_counter() - start < 5


def test_blank_go_mod_is_linear(project_root, net):
    _write(project_root, {"go.mod": "\n" * 200_000 + "x"})
    start = time.perf_counter()
    _code(project_root, "go", "github.com/a/b")
    assert time.perf_counter() - start < 5


def test_scope_from_the_environment(project_root, net, monkeypatch):
    monkeypatch.setenv("npm_config_@acme:registry", "https://npm.acme.test/")
    assert _code(project_root, "npm", "@acme/new")[0] == "PRIVATE_REGISTRY"


def test_unreadable_file_is_declared(project_root, net):
    (project_root / "bun.lockb").write_bytes(b"\0\1")
    assert _code(project_root, "npm", "x", False)[0] == "PRIVATE_REGISTRY"
    net.set("https://registry.npmjs.org/x/latest", {"version": "1.0.0"})
    status, details, _ = _check(project_root, "npm", "x")
    assert status == "pass" and [(d.code, d.severity, d.where) for d in details] == [
        ("FILE_SKIPPED", "warning", "bun.lockb")]


@pytest.mark.parametrize("pattern, package", [
    ("git.acme.test", "git.acme.test/a/b"), ("*.acme.test,x.io/y", "git.acme.test/a"),
    ("x.io/y", "x.io/y/z")])
def test_goprivate(project_root, net, monkeypatch, pattern, package):
    monkeypatch.setenv("GOPRIVATE", pattern)
    assert _code(project_root, "go", package) == ("PRIVATE_REGISTRY", "not_run")


def test_huge_configuration_is_linear(project_root, net):
    _write(project_root, {"pyproject.toml": "[" + "a" * 1_000_000 + "]\n" + "b = 1\n" * 300_000
                          + "x" * 1_000_000, "requirements.txt": "fastapi==0.1\n"})
    net.set(PYPI, _pypi())
    start = time.perf_counter()
    assert _check(project_root, "pypi", "fastapi")[0] == "pass"
    assert time.perf_counter() - start < 15


def test_message_hides_credentials(project_root, net):
    _write(project_root, {"requirements.txt":
                          "-i https://utente:SEGRETO1@pypi.acme.test/simple\nacme==1\n"})
    with pytest.raises(AvtError) as exc:
        _check(project_root, "pypi", "acme", False)
    assert "SEGRETO1" not in exc.value.message


# ---------------------------------------------------------------- script
def test_script_contract(project_root, run_script):
    """Un nome non valido si ferma prima della rete."""
    code, data = run_script(SCRIPT, "--ecosystem", "pypi", "--package", "a/b")
    assert code == 2 and data["details"][0]["code"] == "ARGS_INVALID"
    code, data = run_script(SCRIPT, "--ecosystem", "rubygems", "--package", "a")
    assert code == 2


def test_script_private(project_root, run_script):
    _write(project_root, {".npmrc": "@acme:registry=https://npm.acme.test/\n"})
    code, data = run_script(SCRIPT, "--ecosystem", "npm", "--package", "@acme/ui")
    assert code == 3 and data["details"][0]["code"] == "PRIVATE_REGISTRY"


def _bomb(levels=7):
    """Alias annidati: poche righe, 10**levels valori se qualcuno li espande."""
    lines = ["l0: &l0 [x, x, x, x, x, x, x, x, x, x]"]
    lines += [f"l{i}: &l{i} [" + ", ".join([f"*l{i - 1}"] * 10) + "]" for i in range(1, levels)]
    return "\n".join(lines) + "\n"


def _bounded(call):
    """Il risultato di `call`, che non deve espandere gli alias: poca memoria e poco tempo."""
    start = time.perf_counter()
    tracemalloc.start()
    try:
        return call()
    finally:
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert peak < 20_000_000 and time.perf_counter() - start < 10


@pytest.mark.parametrize("name, text, private", [
    (".yarnrc.yml", "npmScopes:\n  acme:\n    npmRegistryServer: *l6\n", True),
    (".yarnrc.yml", "npmScopes:\n  acme: *l6\n", True),
    ("pnpm-workspace.yaml", 'registries:\n  "@acme": *l6\n', True),
    ("pnpm-workspace.yaml", "registries: *l6\n", False)])
def test_yaml_aliases_are_not_expanded(project_root, net, name, text, private):
    _write(project_root, {name: _bomb() + text})
    reason, _ = _bounded(lambda: pkgorigin.refusal(project_root, "npm", "@acme/ui", True))
    assert (reason is not None) == private


@pytest.mark.parametrize("text", [
    "npmScopes:\n  12:\n    npmRegistryServer: https://npm.acme.test\n",
    "a0: &a0 {x: 1}\n" + "".join(f"a{i}: &a{i} {{<<: [" + ", ".join([f"*a{i - 1}"] * 10) + "]}\n"
                                 for i in range(1, 7))])
def test_yaml_scope_or_merge_not_understood_is_unread(project_root, net, text):
    _write(project_root, {".yarnrc.yml": text})
    assert [d.code for d in pkgorigin.refusal(project_root, "npm", "react", True)[1]] == ["FILE_SKIPPED"]


@pytest.mark.parametrize("scope", ["12", "2026-01-01", "true", "0x0c"])
def test_scope_that_is_not_text_blocks_every_scoped_name(project_root, net, scope):
    _write(project_root, {".yarnrc.yml": f"npmScopes:\n  {scope}:\n    npmRegistryServer: https://npm.acme.test\n"})
    assert pkgorigin.refusal(project_root, "npm", "@12/ui", True)[0]
    assert pkgorigin.refusal(project_root, "npm", "react", True)[0] is None
