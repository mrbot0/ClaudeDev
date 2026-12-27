import json
import os
import time

import pytest

from avt import deps

needs_toml = pytest.mark.skipif(deps.tomllib is None, reason="tomllib da Python 3.11")


def _write(root, files):
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, (dict, list)):
            content = json.dumps(content)
        path.write_bytes(content.encode("utf-8"))


def _read(root, files, name=None):
    _write(root, files)
    found = [e for e in deps.detect(root) if name is None or e.name == name]
    assert len(found) == 1, found
    return deps.read(root, found[0])


def _declared(manifest):
    return [(d.name, d.spec, d.scope) for d in manifest.declared]


def _codes(manifest):
    return [d.code for d in manifest.problems]


# ---------------------------------------------------------------- detect
def test_detect_nothing(project_root):
    assert deps.detect(project_root) == []
    assert deps.scan(project_root) == ([], [])


def test_detect_every_ecosystem(project_root):
    _write(project_root, {
        "package.json": {}, "package-lock.json": {}, "pyproject.toml": "", "requirements.txt": "",
        "requirements-dev.txt": "", "srv/Cargo.toml": "", "srv/Cargo.lock": "", "go/go.mod": "",
        "go/go.sum": "", "java/pom.xml": "", "kt/build.gradle.kts": "", "net/App.csproj": "",
        "web/package.json": {}, "web/pnpm-lock.yaml": "", "old/package.json": {}, "old/yarn.lock": "",
        "node_modules/x/package.json": {}, "srv/target/x/Cargo.toml": "", "vendor/go.mod": "",
    })
    found = {(e.directory, e.name): e for e in deps.detect(project_root)}
    assert sorted(found) == [
        (".", "npm"), (".", "python"), ("go", "go"), ("java", "maven"), ("kt", "gradle"),
        ("net", "nuget"), ("old", "yarn"), ("srv", "cargo"), ("web", "pnpm")]
    assert found[(".", "npm")].manifests == ("package.json",)
    assert found[(".", "npm")].lockfiles == ("package-lock.json",)
    assert found[(".", "python")].manifests == (
        "pyproject.toml", "requirements-dev.txt", "requirements.txt")
    assert {n for (_, n), e in found.items() if not e.supported} == {
        "maven", "gradle", "nuget", "pnpm", "yarn"}


def test_unsupported_ecosystem(project_root):
    m = _read(project_root, {"pom.xml": "<project/>"})
    assert (m.declared, m.locked) == ([], [])
    assert [(d.code, d.severity, d.where) for d in m.problems] == [
        ("ECOSYSTEM_UNSUPPORTED", "warning", "pom.xml")]
    assert "ECOSYSTEM_UNSUPPORTED" in deps.NOT_RUN_CODES


def test_detect_walk_truncated(project_root, monkeypatch):
    _write(project_root, {"a/x": "", "b/x": "", "package.json": {}})
    monkeypatch.setattr(deps, "MAX_WALK_ENTRIES", 2)
    assert [d.code for d in deps.scan(project_root)[1]] == ["WALK_TRUNCATED"]


# ---------------------------------------------------------------- npm
LOCK3 = {"lockfileVersion": 3, "packages": {
    "": {"name": "app", "dependencies": {"a": "^1.0.0"}},
    "node_modules/a": {"version": "1.2.0", "resolved": "https://registry.npmjs.org/a.tgz",
                       "license": "MIT"},
    "node_modules/@s/b": {"version": "2.0.0"},
    "node_modules/a/node_modules/@s/b": {"version": "1.0.0"},
    "node_modules/c/node_modules/@s/b": {"version": "1.0.0"},
    "node_modules/foo": {"name": "bar", "version": "3.0.0"},
    "node_modules/g": {"version": "1.0.0", "resolved": "git+ssh://git@github.com/x/g.git#abc"},
    "node_modules/web": {"resolved": "packages/web", "link": True},
    "packages/web": {"name": "web", "version": "0.1.0"},
}}


def test_npm(project_root):
    m = _read(project_root, {
        "package.json": {
            "dependencies": {"a": "^1.0.0", "foo": "npm:bar@^3", "web": "*",
                             "g": "git+https://user:tok@github.com/x/g.git"},
            "devDependencies": {"@s/b": "2.0.0"}, "optionalDependencies": {"o": "1"},
            "peerDependencies": {"react": ">=18", "vue": "3"},
            "peerDependenciesMeta": {"vue": {"optional": True}}},
        "package-lock.json": LOCK3})
    assert m.problems == [] and m.unlocked == ()
    assert _declared(m) == [
        ("a", "^1.0.0", "runtime"), ("bar", "^3", "runtime"), ("web", "*", "runtime"),
        ("g", "git+https://***@github.com/x/g.git", "runtime"), ("@s/b", "2.0.0", "dev"),
        ("o", "1", "optional"), ("react", ">=18", "runtime"), ("vue", "3", "optional")]
    by_key = {d.key: d for d in m.declared}
    assert by_key["foo"].name == "bar" and by_key["foo"].file == "package.json"
    assert by_key["g"].source == "git" and by_key["a"].source == "registry"
    assert by_key["react"].group == "peerDependencies" and by_key["a"].line is None
    assert m.versions() == {"a": ["1.2.0"], "@s/b": ["1.0.0", "2.0.0"], "bar": ["3.0.0"],
                            "g": ["1.0.0"], "web": ["0.1.0"]}
    locked = {(p.name, p.version): p for p in m.locked}
    assert len(locked) == len(m.locked) == 6
    assert locked[("a", "1.2.0")].license == "MIT"
    assert locked[("g", "1.0.0")].source == "git" and locked[("web", "0.1.0")].source == "path"


@pytest.mark.parametrize("version", [1, 2])
def test_npm_older_locks(project_root, version):
    lock = {"lockfileVersion": version, "dependencies": {
        "a": {"version": "1.0.0", "requires": {"b": "1"},
              "dependencies": {"b": {"version": "1.0.0"}}},
        "b": {"version": "2.0.0"}, "foo": {"version": "npm:@x/bar@3.0.0"},
        "l": {"version": "file:lib/l"}}}
    if version == 2:
        lock["packages"] = LOCK3["packages"]
    m = _read(project_root, {"package.json": {}, "package-lock.json": lock})
    if version == 2:
        assert m.versions()["a"] == ["1.2.0"] and "l" not in m.versions()
    else:
        assert m.versions() == {"a": ["1.0.0"], "b": ["1.0.0", "2.0.0"], "@x/bar": ["3.0.0"],
                                "l": [""]}


def test_npm_workspaces_share_the_root_lock(project_root):
    m = _read(project_root, {
        "package.json": {"workspaces": ["packages/*"]}, "package-lock.json": LOCK3,
        "packages/web/package.json": {"dependencies": {"a": "1"}},
        "examples/x/package.json": {"dependencies": {"zz": "1"}}})
    assert [(d.name, d.file) for d in m.declared] == [
        ("zz", "examples/x/package.json"), ("a", "packages/web/package.json")]
    assert m.unlocked == ("examples/x/package.json",)


def test_npm_without_lock(project_root):
    m = _read(project_root, {"package.json": {"dependencies": {"a": "1"}}})
    assert m.unlocked == ("package.json",) and m.locked == [] and m.problems == []


@pytest.mark.parametrize("text", [
    "", "{", "[]", "3", '{"dependencies": []}', '{"dependencies": {"a": 1}}',
    '{"dependencies": {"": "1"}}', "[" * 200_000, '{"a": ' * 100_000, "9" * 5000],
    ids=range(10))
def test_npm_malformed_manifest(project_root, text):
    m = _read(project_root, {"package.json": text})
    assert m.declared == [] and _codes(m) == ["INPUT_INVALID"]
    assert m.problems[0].severity == "error" and m.problems[0].where == "package.json"


@pytest.mark.parametrize("lock", [
    "", "[]", {"lockfileVersion": 9, "packages": {}}, {"lockfileVersion": 3},
    {"lockfileVersion": 3, "packages": []}, {"lockfileVersion": 1, "dependencies": [1]},
    {"lockfileVersion": 3, "packages": {"node_modules/a": 1}},
    {"lockfileVersion": 3, "packages": {"node_modules/a": {"version": 1}}},
    {"lockfileVersion": 1, "dependencies": {"a": {"version": None}}}])
def test_npm_malformed_lock(project_root, lock):
    m = _read(project_root, {"package.json": {"dependencies": {"a": "1"}}, "package-lock.json": lock})
    assert _codes(m) == ["INPUT_INVALID"] and m.problems[0].where == "package-lock.json"
    assert m.locked == [] and len(m.declared) == 1


def test_npm_v1_lock_nested_deeply(project_root):
    node = {"version": "1.0.0"}
    for _ in range(200):
        node = {"version": "1.0.0", "dependencies": {"a": node}}
    m = _read(project_root, {"package.json": {}, "package-lock.json": {
        "lockfileVersion": 1, "dependencies": {"a": node}}})
    assert m.versions() == {"a": ["1.0.0"]} and len(m.locked) == 1


# ---------------------------------------------------------------- python
@needs_toml
def test_pyproject_pep621_and_uv(project_root):
    m = _read(project_root, {"pyproject.toml": """
[project]
name = "app"
dependencies = ["Flask_Login[x] >=2,<3 ; python_version > '3.9'", "requests",
                "tool @ https://u:p@h.example/t.whl", "mia.lib"]
[project.optional-dependencies]
pdf = ["ReportLab~=4.0"]
[dependency-groups]
test = ["pytest>=8", {include-group = "lint"}]
lint = ["ruff==0.5.0"]
[tool.uv]
dev-dependencies = ["mypy"]
[tool.uv.sources]
mia-lib = {workspace = true}
""", "uv.lock": """
version = 1
[[package]]
name = "app"
source = { editable = "." }
[[package]]
name = "flask-login"
version = "2.1"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "numpy"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "numpy"
version = "2.0"
source = { git = "https://x/y" }
"""})
    assert m.problems == [] and m.unlocked == ()
    assert _declared(m) == [
        ("flask-login", ">=2,<3", "runtime"), ("requests", "", "runtime"),
        ("tool", "https://***@h.example/t.whl", "runtime"), ("mia-lib", "", "runtime"),
        ("reportlab", "~=4.0", "optional"), ("pytest", ">=8", "dev"), ("ruff", "==0.5.0", "dev"),
        ("mypy", "", "dev")]
    first = m.declared[0]
    assert (first.key, first.marker) == ("Flask_Login", "python_version > '3.9'")
    assert [d.source for d in m.declared[2:4]] == ["url", "path"]
    assert (m.declared[4].group, m.declared[5].group) == ("pdf", "test")
    assert m.versions()["numpy"] == ["1.0", "2.0"]
    assert [p.source for p in m.locked] == ["path", "registry", "registry", "git"]


@needs_toml
def test_poetry(project_root):
    m = _read(project_root, {"pyproject.toml": """
[tool.poetry.dependencies]
python = "^3.10"
Django = "^5.0"
psycopg = {version = "^3", optional = true}
lib = {git = "https://t0ken@github.com/x/lib.git"}
np = [{version = "1", python = "<3.11"}, {version = "2", python = ">=3.11"}]
[tool.poetry.group.docs.dependencies]
sphinx = "*"
[tool.poetry.dev-dependencies]
black = "*"
""", "poetry.lock": """
[[package]]
name = "Django"
version = "5.0.1"
[[package]]
name = "lib"
version = "0.1"
[package.source]
type = "git"
url = "https://github.com/x/lib.git"
"""})
    assert m.problems == [] and m.unlocked == ()
    assert _declared(m) == [
        ("django", "^5.0", "runtime"), ("psycopg", "^3", "optional"),
        ("lib", "https://***@github.com/x/lib.git", "runtime"), ("np", "1", "runtime"),
        ("np", "2", "runtime"), ("sphinx", "*", "dev"), ("black", "*", "dev")]
    assert [d.marker for d in m.declared if d.name == "np"] == ["python <3.11", "python >=3.11"]
    assert [(p.name, p.version, p.source) for p in m.locked] == [
        ("django", "5.0.1", "registry"), ("lib", "0.1", "git")]


@needs_toml
def test_poetry_enriching_project_is_not_a_duplicate(project_root):
    m = _read(project_root, {"pyproject.toml": """
[project]
dependencies = ["Django>=5"]
[tool.poetry.dependencies]
django = {version = "^5", source = "privata"}
extra = "1"
"""})
    assert [d.name for d in m.declared] == ["django", "extra"]


@needs_toml
def test_uv_workspace(project_root):
    member = '[project]\nname = "m"\ndependencies = ["a"]\n'
    m = _read(project_root, {
        "pyproject.toml": '[project]\nname = "root"\n', "libs/m/pyproject.toml": member,
        "fuori/pyproject.toml": member,
        "uv.lock": '[[package]]\nname = "m"\nversion = "1"\nsource = {editable = "libs/m"}\n'})
    assert m.unlocked == ("fuori/pyproject.toml",)


def test_requirements(project_root):
    _write(project_root, {"requirements.txt": (
        "\ufeff# commento\n"
        "-i https://u:segreto@pypi.example/simple\n"
        "\n"
        "Foo_Bar[a,b]==1.0 \\\n"
        "    --hash=sha256:aaaa \\\n"
        "    --hash=sha256:bbbb  # nota\n"
        "baz >= 2 ; python_version < '3.12'\r\n"
        "url-pkg @ https://h.example/x#frammento\n"
        "-e git+https://tok@github.com/x/y.git@main#egg=Y_pkg&subdirectory=s\n"
        "-e .\n"
        "./wheels/loc_pkg-1.0-py3-none-any.whl\n"
        "https://h.example/z.zip\n"
        "-r altri/base.txt\n"
        "-c vincoli.txt\n"
        "paren (>=1)\n"
        "wild==1.*"),
        "altri/base.txt": "inner==3\n-r ../requirements.txt\n-r base.txt\n",
        "vincoli.txt": "solo-vincolo==9\nbaz==2.5\n",
        "requirements-dev.txt": "-r requirements.txt\npytest\n"})
    [eco] = deps.detect(project_root)
    m = deps.read(project_root, eco)
    got = [(d.name, d.spec, d.scope, d.file, d.line) for d in m.declared]
    r = "requirements.txt"
    assert got == [
        ("foo-bar", "==1.0", "runtime", r, 4), ("baz", ">= 2", "runtime", r, 7),
        ("url-pkg", "https://h.example/x#frammento", "runtime", r, 8),
        ("y-pkg", "git+https://***@github.com/x/y.git@main#egg=Y_pkg&subdirectory=s", "runtime", r, 9),
        ("loc-pkg", "./wheels/loc_pkg-1.0-py3-none-any.whl", "runtime", r, 11),
        ("paren", ">=1", "runtime", r, 15), ("wild", "==1.*", "runtime", r, 16),
        ("inner", "==3", "runtime", "altri/base.txt", 1),
        ("pytest", "", "dev", "requirements-dev.txt", 2)]
    assert m.declared[1].marker == "python_version < '3.12'"
    assert [d.source for d in m.declared[2:5]] == ["url", "git", "path"]
    assert m.versions() == {"foo-bar": ["1.0"], "inner": ["3"], "solo-vincolo": ["9"], "baz": ["2.5"]}
    assert [(d.code, d.severity, d.where) for d in m.problems] == [
        ("DEPENDENCY_UNNAMED", "info", r + ":10"), ("DEPENDENCY_UNNAMED", "warning", r + ":12")]
    assert "segreto" not in repr(m) and "tok@" not in repr(m)


def test_requirements_bad_includes(project_root, tmp_path):
    (tmp_path / "fuori.txt").write_text("segreto==1\n", encoding="utf-8")
    m = _read(project_root, {"requirements.txt": (
        "-r ../fuori.txt\n-r manca.txt\n-r https://h.example/r.txt\n--requirement=ok.txt\n"
        "!!\n-r\nfoo bar\n"), "ok.txt": "a==1\n"})
    assert [d.name for d in m.declared] == ["a"]
    assert [(d.code, d.where) for d in m.problems] == [
        ("FILE_SKIPPED", "requirements.txt:3"), ("INPUT_INVALID", "requirements.txt:5"),
        ("INPUT_INVALID", "requirements.txt:6"), ("INPUT_INVALID", "requirements.txt:7"),
        ("INPUT_OUTSIDE_ROOT", "requirements.txt:1"), ("INPUT_NOT_FOUND", "requirements.txt:2")]


def test_requirements_long_include_chain(project_root):
    files = {f"r{i}.txt": f"-r r{i + 1}.txt\np{i}==1\n" for i in range(1500)}
    m = _read(project_root, {**files, "r1500.txt": "", "requirements.txt": "-r r0.txt\n"})
    assert len(m.declared) == 1500 and m.problems == []


def test_toml_reader_missing(project_root, monkeypatch):
    monkeypatch.setattr(deps, "tomllib", None)
    m = _read(project_root, {"pyproject.toml": "[project]\n", "requirements.txt": "a==1\n"})
    assert [d.name for d in m.declared] == ["a"]
    assert [(d.code, d.where) for d in m.problems] == [("PARSER_MISSING", "pyproject.toml")]
    assert "3.11" in m.problems[0].message and "PARSER_MISSING" in deps.NOT_RUN_CODES


@needs_toml
@pytest.mark.parametrize("text", [
    "[project", "project = 1", "tool = 1", "[project]\ndependencies = 'a'", "[project]\ndependencies = [1]",
    "[project]\ndependencies = ['==1']", "[dependency-groups]\na = 1",
    "[project.optional-dependencies]\na = {}", "[tool.poetry.dependencies]\na = 1",
    "x = " + "[" * 100_000, "x = " + "9" * 5000,
    "a" + ".a" * 500_000 + " = 1"],
    ids=["aperta", "tipo", "tool", "testo", "numero", "senza-nome", "gruppo", "extra", "poetry",
         "annidato", "intero", "chiave-lunga"])
def test_pyproject_malformed(project_root, text):
    m = _read(project_root, {"pyproject.toml": text})
    assert m.declared == [] and _codes(m) == ["INPUT_INVALID"]


@needs_toml
def test_toml_strings_with_many_dots_are_fine(project_root):
    m = _read(project_root, {"pyproject.toml": 'x = "' + "." * 5000 + '"\n'})
    assert m.problems == []


# ---------------------------------------------------------------- cargo
@needs_toml
def test_cargo_workspace(project_root):
    m = _read(project_root, {
        "Cargo.toml": """
[workspace]
members = ["api"]
[workspace.dependencies]
serde = "1"
rand_new = {package = "rand", version = "0.8"}
""",
        "api/Cargo.toml": """
[package]
name = "api"
[dependencies]
serde = {workspace = true, features = ["derive"]}
rand_new.workspace = true
loc = {path = "../loc"}
opt = {version = "2", optional = true}
[dev-dependencies]
g = {git = "https://github.com/x/g"}
[build-dependencies]
cc = "1"
[target.'cfg(windows)'.dependencies]
winapi = "0.3"
""",
        "altro/Cargo.toml": '[package]\nname = "altro"\n[dependencies]\nzz = "1"\n',
        "Cargo.lock": """
version = 3
[[package]]
name = "api"
version = "0.1.0"
[[package]]
name = "rand"
version = "0.8.5"
source = "registry+https://github.com/rust-lang/crates.io-index"
[[package]]
name = "g"
version = "0.1.0"
source = "git+https://github.com/x/g#abc"
"""})
    assert m.problems == [] and m.unlocked == ("altro/Cargo.toml",)
    api = [d for d in m.declared if d.file == "api/Cargo.toml"]
    assert [(d.name, d.key, d.spec, d.scope, d.source) for d in api] == [
        ("serde", "serde", "1", "runtime", "registry"),
        ("rand", "rand_new", "0.8", "runtime", "registry"),
        ("loc", "loc", "../loc", "runtime", "path"), ("opt", "opt", "2", "optional", "registry"),
        ("g", "g", "https://github.com/x/g", "dev", "git"), ("cc", "cc", "1", "dev", "registry"),
        ("winapi", "winapi", "0.3", "runtime", "registry")]
    assert api[-1].marker == "cfg(windows)" and api[-2].group == "build-dependencies"
    assert [(p.name, p.source) for p in m.locked] == [
        ("api", "path"), ("rand", "registry"), ("g", "git")]


# ---------------------------------------------------------------- go
def test_go(project_root):
    m = _read(project_root, {"go.mod": """module example.com/app // nota

go 1.22
require github.com/a/One v1.2.0
require (
\tgithub.com/b/two v0.1.0 // indirect
\t"github.com/c/three" v1.0.0
\tgithub.com/d/four v1.0.0
\tgithub.com/e/five v1.0.0
)
replace github.com/c/three v1.0.0 => github.com/fork/three v1.0.1
replace (
\tgithub.com/d/four => ../four
\tgithub.com/e/five v9.9.9 => ./no
)
exclude github.com/x/y v1.0.0
""", "go.sum": """github.com/a/One v1.1.0 h1:x=
github.com/a/One v1.2.0 h1:x=
github.com/a/One v1.2.0/go.mod h1:x=
github.com/b/two v0.1.0/go.mod h1:x=
github.com/fork/three v1.0.1 h1:x=
github.com/z/trans v2.0.0+incompatible h1:x=
"""})
    assert m.problems == [] and m.unlocked == ()
    assert [(d.name, d.key, d.spec, d.source, d.indirect, d.line) for d in m.declared] == [
        ("github.com/a/One", "github.com/a/One", "v1.2.0", "registry", False, 4),
        ("github.com/b/two", "github.com/b/two", "v0.1.0", "registry", True, 6),
        ("github.com/fork/three", "github.com/c/three", "v1.0.1", "registry", False, 7),
        ("github.com/d/four", "github.com/d/four", "../four", "path", False, 8),
        ("github.com/e/five", "github.com/e/five", "v1.0.0", "registry", False, 9)]
    assert m.versions() == {
        "github.com/a/One": ["v1.2.0"], "github.com/fork/three": ["v1.0.1"],
        "github.com/z/trans": ["v2.0.0+incompatible"], "github.com/d/four": [""]}


@pytest.mark.parametrize("text,where", [
    ("module x\nrequire a\n", "go.mod:2"), ("module x\nrequire (\na v1\n", "go.mod:2"),
    ("module x\nreplace a b\n", "go.mod:2"), ("", "go.mod")])
def test_go_malformed(project_root, text, where):
    m = _read(project_root, {"go.mod": text})
    assert _codes(m) == ["INPUT_INVALID"] and m.problems[0].where == where


def test_go_sum_malformed(project_root):
    m = _read(project_root, {"go.mod": "module x\n", "go.sum": "a v1 h1:x=\nrotta\n"})
    assert [(d.code, d.where) for d in m.problems] == [("INPUT_INVALID", "go.sum:2")]


# ---------------------------------------------------------------- file ostili
@pytest.mark.parametrize("name", ["package.json", "requirements.txt", "go.mod"])
def test_too_large_and_not_utf8(project_root, monkeypatch, name):
    from avt import inputs
    _write(project_root, {name: "x" * 200})
    [eco] = deps.detect(project_root)
    monkeypatch.setattr(inputs, "MAX_INPUT_BYTES", 100)
    assert _codes(deps.read(project_root, eco)) == ["INPUT_TOO_LARGE"]
    (project_root / name).write_bytes(b"\xff\xfe\x00")
    assert _codes(deps.read(project_root, eco)) == ["INPUT_UNREADABLE"]


def test_linked_manifest_is_reported(project_root, tmp_path):
    outside = tmp_path / "fuori.json"
    outside.write_text('{"dependencies": {"segreto": "1"}}', encoding="utf-8")
    try:
        os.symlink(outside, project_root / "package.json")
    except OSError:
        pytest.skip("collegamenti non permessi")
    m = _read(project_root, {})
    assert m.declared == [] and _codes(m) == ["INPUT_UNREADABLE"]


def test_linked_manifest_is_reported_without_privileges(project_root, monkeypatch):
    """Come sopra, anche dove Windows non permette di creare collegamenti."""
    from avt import inputs, walk
    _write(project_root, {"package.json": '{"dependencies": {"segreto": "1"}}'})
    real_info = walk.is_link_info
    monkeypatch.setattr(walk, "is_link_info", lambda info: info.st_size == 34 or real_info(info))
    real = inputs.is_link
    monkeypatch.setattr(inputs, "is_link", lambda p: p.name == "package.json" or real(p))
    assert (project_root / "package.json").stat().st_size == 34
    ecosystems, details = deps.scan(project_root)
    assert [e.manifests for e in ecosystems] == [("package.json",)] and details == []
    m = deps.read(project_root, ecosystems[0])
    assert m.declared == [] and _codes(m) == ["INPUT_UNREADABLE"]


def test_read_never_leaves_the_root(project_root, tmp_path):
    (tmp_path / "package.json").write_text('{"dependencies": {"a": "1"}}', encoding="utf-8")
    eco = deps.Ecosystem("npm", ".", ("../package.json",), ())
    m = deps.read(project_root, eco)
    assert m.declared == [] and _codes(m) == ["INPUT_OUTSIDE_ROOT"]


def test_problems_are_capped(project_root):
    m = _read(project_root, {"requirements.txt": "!!\n" * 5000})
    assert len(m.problems) == 1001 and m.problems[-1].code == "DETAILS_TRUNCATED"


@pytest.mark.parametrize("text", [
    "a" + " " * 2_000_000 + "b", "a" * 2_000_000 + "!", "a" + "-" * 2_000_000, "[" * 2_000_000,
    "a[" * 1_000_000, "x \\\n" * 500_000, "a;" * 1_000_000, "a @ " + "://" * 700_000,
    "a #" * 700_000, "a --" * 500_000, "#" * 2_000_000, "a==" + "=" * 2_000_000],
    ids=range(12))
def test_requirements_cost_is_linear(project_root, text):
    start = time.perf_counter()
    _read(project_root, {"requirements.txt": text})
    assert time.perf_counter() - start < 20  # quadratico: minuti


# ---------------------------------------------------------------- difetti trovati in revisione
def _one(root, files, directory=".", name="python"):
    _write(root, files)
    eco = {(e.directory, e.name): e for e in deps.detect(root)}[(directory, name)]
    return deps.read(root, eco)


@needs_toml
@pytest.mark.parametrize("text", [
    '"\\""' + ".a" * 60 + "=1", '"\\"".' + "a." * 40 + '"\\"".' + "a." * 40 + "z=1",
    "'\"'" + " . 'x'" * 60 + "=1", "a" + "\t.\t\"b\\\\\"" * 60 + " = 1",
    "x = {a" + ".a" * 60 + " = 1}", "[a" + ".a" * 60 + "]", "x = '''\n\"'''\ny" + ".a" * 60 + "=1",
    "x = \"\"\"\n'\"\"\"\"\"\ny" + ".a" * 60 + "=1", "# \"\nx" + ".a" * 60 + "=1"],
    ids=range(9))
def test_toml_key_limit_has_no_bypass(project_root, text):
    import tomllib
    tomllib.loads(text)  # TOML valido: a fermarlo e il limite
    m = _read(project_root, {"pyproject.toml": text})
    assert _codes(m) == ["INPUT_INVALID"] and "livelli" in m.problems[0].message


@needs_toml
def test_toml_key_limit_ignores_strings_and_comments(project_root):
    dotted = "a" + ".a" * 80
    m = _read(project_root, {"pyproject.toml": (
        f'x = "{dotted}"\ny = \'{dotted}\'\nz = """\n{dotted}\n"""\n# {dotted}\n'
        f"n = [{'1.5, ' * 80}]\n")})
    assert m.problems == []


@needs_toml
@pytest.mark.parametrize("text", [
    ('"\\"".' + "a." * 40) * 20_000, '"' + '\\"' * 2_000_000, "a." * 30 + '"\\' * 1_000_000,
    ("'\"" + "." * 60) * 60_000, "a" + "." * 60 + " \t" * 2_000_000], ids=range(5))
def test_toml_guard_cost_is_linear(project_root, text):
    start = time.perf_counter()
    assert _codes(_read(project_root, {"pyproject.toml": text})) == ["INPUT_INVALID"]
    assert time.perf_counter() - start < 20


@pytest.mark.parametrize("sep", ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"])
def test_requirements_lines_split_like_pip(project_root, sep):
    m = _read(project_root, {"requirements.txt": f"a==1\n# nota{sep}evil==6\nb # c{sep}evil2\n"})
    assert [d.name for d in m.declared] == ["a", "evil", "b", "evil2"]


def test_requirement_included_by_a_constraint_is_declared(project_root):
    m = _read(project_root, {"requirements.txt": "-c c.txt\n", "c.txt": "-r in.txt\nsolo==2\n",
                             "in.txt": "vera==1\n"})
    assert [d.name for d in m.declared] == ["vera"]
    assert m.versions() == {"vera": ["1"], "solo": ["2"]}


@needs_toml
def test_cargo_workspace_without_lock(project_root):
    member = "[package]\nname='api'\n[dependencies]\nr.workspace=true\nmanca.workspace=true\n"
    m = _one(project_root, {
        "Cargo.toml": "[workspace]\n[workspace.dependencies]\nr={package='rand',version='0.8'}\n",
        "crates/Cargo.toml": "[package]\nname='mezzo'\n", "crates/api/Cargo.toml": member,
        "crates/api/src.rs": ""}, "crates/api", "cargo")
    assert [(d.name, d.key, d.spec) for d in m.declared] == [
        ("rand", "r", "0.8"), ("manca", "manca", "")]
    assert [(d.code, d.where) for d in m.problems] == [("INPUT_INVALID", "crates/api/Cargo.toml")]
    assert "manca" in m.problems[0].message


@needs_toml
def test_cargo_unresolved_workspace_key_with_lock(project_root):
    m = _read(project_root, {
        "Cargo.toml": "[workspace]\n", "Cargo.lock": "",
        "api/Cargo.toml": "[dependencies]\nserde.workspace=true\n"})
    assert _codes(m) == ["INPUT_INVALID"] and "serde" in m.problems[0].message


@needs_toml
def test_cargo_workspaces_are_not_mixed(project_root):
    member = "[dependencies]\nx.workspace=true\n"
    m = _read(project_root, {
        "Cargo.toml": "[workspace]\ndependencies={x='1'}\n", "Cargo.lock": "", "a/Cargo.toml": member,
        "b/Cargo.toml": "[workspace]\ndependencies={x='2'}\n", "b/c/Cargo.toml": member})
    assert [(d.file, d.spec) for d in m.declared] == [("a/Cargo.toml", "1"), ("b/c/Cargo.toml", "2")]


@needs_toml
def test_cargo_underscore_sections(project_root):
    m = _read(project_root, {"Cargo.toml": "[dev_dependencies]\na='1'\n[build_dependencies]\nb='1'\n"})
    assert [(d.name, d.scope, d.group) for d in m.declared] == [
        ("a", "dev", "dev-dependencies"), ("b", "dev", "build-dependencies")]


def test_requirements_layouts(project_root):
    m = _read(project_root, {
        "requirements/base.txt": "django==1\n", "requirements/prod.txt": "-r base.txt\n",
        "requirements/dev.txt": "ruff\n", "requirements/constraints.txt": "vinc==1\n",
        "test-requirements.txt": "pytest\n", "note.txt": "ciao mondo\n", "docs/x.txt": "?"})
    assert [(d.name, d.scope, d.file) for d in m.declared] == [
        ("django", "runtime", "requirements/base.txt"), ("ruff", "dev", "requirements/dev.txt"),
        ("pytest", "dev", "test-requirements.txt")]
    assert m.problems == [] and m.versions() == {"django": ["1"], "vinc": ["1"]}


FULL = "[project]\nname='a'\ndependencies=['x']\n"


@needs_toml
@pytest.mark.parametrize("files,where", [
    ({"Pipfile": "[packages]\n"}, ["Pipfile"]),
    ({"Pipfile.lock": "{}"}, ["Pipfile.lock"]),
    ({"pdm.lock": "", "pyproject.toml": FULL}, ["pdm.lock"]),
    ({"environment.yml": "name: a\ndependencies:\n  - numpy\n"}, ["environment.yml"]),
    ({"environment.yaml": "name: a\ndependencies: [numpy]\n"}, ["environment.yaml"]),
    ({"environment.yml": "staging: https://x\n"}, []),
    ({"setup.py": "setup(install_requires=['x'])"}, ["setup.py"]),
    ({"setup.py": "setup(**META)"}, ["setup.py"]),
    ({"setup.py": "from setuptools import setup\nsetup()\n"}, []),
    ({"setup.cfg": "[options]\ninstall_requires =\n  x\n"}, ["setup.cfg"]),
    ({"setup.cfg": "[options.extras_require]\na = x\n"}, ["setup.cfg"]),
    ({"setup.cfg": "[flake8]\nmax-line-length = 100\n"}, []),
    # un pyproject con [project] completo: setuptools ignora le dipendenze degli altri due
    ({"setup.py": "setup(install_requires=['x'])", "setup.cfg": "[options]\ninstall_requires=x\n",
      "pyproject.toml": FULL}, []),
    ({"setup.py": "setup(install_requires=['x'])", "pyproject.toml": "[tool.ruff]\n"}, ["setup.py"]),
    ({"setup.py": "setup(install_requires=['x'])", "pyproject.toml":
      "[tool.poetry]\nname='a'\n[tool.poetry.dependencies]\nx='1'\n"}, []),
    ({"pyproject.toml": "[project]\nname='a'\ndynamic=['version']\n"}, []),
    ({"pyproject.toml": "[project]\nname='a'\ndynamic=['dependencies']\n"}, ["pyproject.toml"]),
    ({"pyproject.toml": "[project]\nname='a'\ndynamic=['optional-dependencies']\n"},
     ["pyproject.toml"]),
    ({"pyproject.toml": "[project]\nname='a'\ndynamic=['dependencies']\n"
                        "[tool.poetry.dependencies]\nx='1'\n"}, []),
    ({"pyproject.toml": FULL + "[tool.pdm.dev-dependencies]\nt=['pytest']\n"}, ["pyproject.toml"]),
    ({"pyproject.toml": FULL + "[tool.pdm.build]\nincludes=[]\n"}, []),
    ({"pyproject.toml": FULL + "[tool.hatch.envs.t]\ndependencies=['pytest']\n"},
     ["pyproject.toml"]),
    ({"pyproject.toml": FULL + "[tool.hatch.envs.t.scripts]\nrun='x'\n"}, []),
], ids=range(23))
def test_python_formats_not_read_are_declared(project_root, files, where):
    m = _one(project_root, {**files, "requirements.txt": "letta==1\n"})
    assert [(d.code, d.severity, d.where) for d in m.problems] == [
        ("ECOSYSTEM_UNSUPPORTED", "warning", w) for w in where]
    assert "letta" in [d.name for d in m.declared]


@pytest.mark.parametrize("spec,shown", [
    ("https://h.example/x.whl?private_token=SEGRETO", "https://h.example/x.whl?***"),
    ("https://h.example/x.whl?t=SEGRETO#sha256=aa", "https://h.example/x.whl?***#sha256=aa"),
    ("https://u:SEGRETO@h.example/x", "https://***@h.example/x"),
    ("https:/u:SEGRETO@h.example/x", "https:/***@h.example/x"),
    ("https:///u:SEGRETO@h.example/x", "https:///***@h.example/x"),
    ("https:\\\\u:SEGRETO@h.example/x", "https:\\\\***@h.example/x"),
    ("https://u:p/SEGRETO@h.example/x", "https://***@h.example/x"),
    ("git+https://u:p#SEGRETO@h.example/x", "git+https://***@h.example/x"),
    ("https://u:p?SEGRETO@h.example/x", "https://***@h.example/x"),
    ("https://SEGRETO/x@h.example/x", "https://***@h.example/x"),
    ("https://u:SEGRETO", "https://***"),
    ("git+https://github.com/x/y.git@main#egg=y", "git+https://github.com/x/y.git@main#egg=y"),
    ("git+https://localhost:8443/y.git@main", "git+https://localhost:8443/y.git@main"),
    ("https://gitea/x.git", "https://gitea/x.git"), ("^1.0", "^1.0"), ("npm:@s/b@1", "npm:@s/b@1"),
])
def test_secrets_are_hidden(spec, shown):
    assert deps._safe(spec) == shown


def test_secrets_in_paths_and_messages(project_root):
    m = _read(project_root, {"requirements.txt": (
        "-r https:/u:SEGRETO@h/x.txt\n-r http:\\\\u:SEGRETO@h\\x.txt\n-r manca.txt?token=SEGRETO\n"
        "-c ../x.txt?token=SEGRETO\n-r " + "a" * 190 + "?t=SEGRETO\n")})
    assert _codes(m).count("FILE_SKIPPED") == 2 and len(m.problems) == 5
    assert "SEGR" not in repr(m)


@needs_toml
def test_poetry_enrichment_gives_the_source(project_root):
    m = _read(project_root, {"pyproject.toml": """
[project]
name = "app"
dependencies = ["lib"]
[project.optional-dependencies]
pdf = ["x>=1"]
[dependency-groups]
test = ["y"]
[tool.poetry.dependencies]
lib = {path = "../lib"}
x = {git = "https://h/x.git"}
[tool.poetry.group.test.dependencies]
y = {url = "https://h/y.whl"}
z = "1"
"""})
    assert [(d.name, d.scope, d.source) for d in m.declared] == [
        ("lib", "runtime", "path"), ("x", "optional", "git"), ("y", "dev", "url"),
        ("z", "dev", "registry")]


@needs_toml
def test_uv_sources_list(project_root):
    m = _read(project_root, {"pyproject.toml": """
[project]
dependencies = ["t", "u"]
[tool.uv.sources]
t = [{git = "https://h/t", marker = "x"}, {path = "x", marker = "y"}]
u = [{index = "privato"}]
"""})
    assert [(d.name, d.source) for d in m.declared] == [("t", "git"), ("u", "registry")]


@needs_toml
def test_extra_of_the_project_itself_is_skipped(project_root):
    m = _read(project_root, {"pyproject.toml": """
[project]
name = "My_App"
[project.optional-dependencies]
pdf = ["x"]
all = ["my-app[pdf]"]
[dependency-groups]
dev = ["my.app[all]", "ruff"]
"""})
    assert [d.name for d in m.declared] == ["x", "ruff"] and m.problems == []


def test_npm_v1_workspace_is_covered(project_root):
    m = _read(project_root, {
        "app/package.json": {"dependencies": {"a": "1"}},
        "app/packages/web/package.json": {"dependencies": {"b": "1"}},
        "app/altro/package.json": {"dependencies": {"c": "1"}},
        "app/package-lock.json": {"lockfileVersion": 1, "dependencies": {
            "a": {"version": "1.0.0"}, "web": {"version": "file:packages/web"}}}})
    assert m.unlocked == ("app/altro/package.json",)


def test_npm_shrinkwrap_wins(project_root):
    def lock(version):
        return {"lockfileVersion": 3, "packages": {"node_modules/a": {"version": version}}}
    m = _read(project_root, {"package.json": {"dependencies": {"a": "1"}},
                             "npm-shrinkwrap.json": lock("1.0.0"), "package-lock.json": lock("9.0.0")})
    assert m.versions() == {"a": ["1.0.0"]} and m.unlocked == ()


@pytest.mark.parametrize("name", ["bun.lock", "bun.lockb"])
def test_bun_is_not_supported(project_root, name):
    m = _read(project_root, {"package.json": {"dependencies": {"a": "1"}}, name: ""}, "bun")
    assert _codes(m) == ["ECOSYSTEM_UNSUPPORTED"]


def test_npm_more_git_forms(project_root):
    m = _read(project_root, {"package.json": {"dependencies": {
        "s": "ssh://git@h.example/x.git", "g": "gist:11081aaa281"}}})
    assert [d.source for d in m.declared] == ["git", "git"]


def test_runtime_wins_across_includes(project_root):
    m = _read(project_root, {"requirements.txt": "-r dev.txt\n-r a.txt\n", "dev.txt": "-r b.txt\nt\n",
                             "a.txt": "-r a2.txt\n", "a2.txt": "-r b.txt\n", "b.txt": "prod==1\n"})
    assert [(d.name, d.scope) for d in m.declared] == [("prod", "runtime"), ("t", "dev")]


def test_requirements_local_and_archive_forms(project_root):
    m = _read(project_root, {"requirements.txt": (
        "libs/foo\nlibs\\foo\nfoo.tar.gz\nbar_x-1.0.tar.gz\n"
        "https://h.example/baz-1.0-py3-none-any.whl#sha256=aa\nqux-2.0-py3-none-any.whl\n")})
    assert [(d.name, d.source, d.line) for d in m.declared] == [
        ("bar-x", "path", 4), ("baz", "url", 5), ("qux", "path", 6)]
    assert [(d.code, d.severity, d.where) for d in m.problems] == [
        ("DEPENDENCY_UNNAMED", "info", f"requirements.txt:{n}") for n in (1, 2, 3)]
