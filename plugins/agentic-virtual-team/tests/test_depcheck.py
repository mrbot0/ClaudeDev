"""`deps-check.py` e `lock-verify.py`: manifest, lockfile e importazioni; nessun gestore vero parte."""
import builtins
import json
import os
import stat
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fakes import FakeRunner

from avt import depcheck, deps, lockverify, pkgtools, tools
from avt.errors import AvtError
from avt.result import Status

CHECK = "skills/dependency-management/scripts/deps-check.py"
VERIFY = "skills/dependency-management/scripts/lock-verify.py"
needs_toml = pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib da Python 3.11")


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")


def _npm(root, deps_=None, locked=None, code=None, dev=None, **extra):
    """Progetto npm: dichiarazioni, versioni nel lockfile (predefinite: le stesse a 1.0.0), codice."""
    deps_ = {"alfa": "^1.0.0"} if deps_ is None else deps_
    names = {**deps_, **(dev or {})}
    locked = {n: "1.0.0" for n in names} if locked is None else locked
    _write(root, {
        "package.json": {"name": "app", "dependencies": deps_, "devDependencies": dev or {}},
        "package-lock.json": {"lockfileVersion": 3, "packages": {
            "": {"name": "app"}, **{f"node_modules/{n}": {
                "version": v, "integrity": "sha512-AAAA",
                "resolved": f"https://registry.npmjs.org/{n}/-/{n}-{v}.tgz"}
                for n, v in locked.items()}}},
        "src/a.js": code if code is not None else "\n".join(f"import '{n}';" for n in names),
        **extra})


def _codes(details, severity=None):
    return [d.code for d in details if severity in (None, d.severity)]


def _uv(root, project="", lock="", code="import requests\n"):
    _write(root, {"pyproject.toml": '[project]\nname = "app"\nversion = "1"\n' + (
        project or 'dependencies = ["requests>=2"]\n'),
        "uv.lock": 'version = 1\n[[package]]\nname = "app"\nversion = "1"\n'
                   'source = { virtual = "." }\n' + (lock or
                   '[[package]]\nname = "requests"\nversion = "2.32.0"\n'
                   'source = { registry = "https://pypi.org/simple" }\n'),
        "src/app/main.py": code})


# ---------------------------------------------------------------- deps-check

def test_aligned_project_passes(project_root):
    _npm(project_root)
    assert depcheck.check(project_root)[:2] == (Status.PASS, [])


def test_nothing_is_written(project_root):
    _npm(project_root)
    before = sorted(p.as_posix() for p in project_root.rglob("*"))
    depcheck.check(project_root)
    assert sorted(p.as_posix() for p in project_root.rglob("*")) == before


def test_no_manifest_is_not_run(project_root):
    status, details, _ = depcheck.check(project_root)
    assert status == Status.NOT_RUN and _codes(details) == ["NO_PACKAGE_SOURCES"]
    _write(project_root, {"a.py": "import requests\n"})
    assert depcheck.check(project_root)[0] == Status.NOT_RUN


@pytest.mark.parametrize("locked,text", [({}, "manca"), ({"alfa": "2.0.0"}, "2.0.0")])
def test_lock_out_of_sync(project_root, locked, text):
    _npm(project_root, locked=locked)
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL and _codes(details) == ["LOCK_OUT_OF_SYNC"]
    assert text in details[0].message


def test_no_lockfile_and_no_manifest(project_root):
    _npm(project_root)
    (project_root / "package-lock.json").unlink()
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL and _codes(details) == ["LOCK_OUT_OF_SYNC"]
    _npm(project_root)
    (project_root / "package.json").unlink()
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL and "LOCK_OUT_OF_SYNC" in _codes(details, "error")


def test_nested_version_that_fits_is_enough(project_root):
    _npm(project_root, locked={"alfa": "1.2.0", "beta/node_modules/alfa": "3.0.0"})
    assert depcheck.check(project_root)[0] == Status.PASS


def test_unreadable_spec_is_counted_not_hidden(project_root):
    _npm(project_root, {"alfa": "latest"})
    status, details, extra = depcheck.check(project_root)
    assert status == Status.PASS and extra["specs_not_compared"] == 1


def test_missing_dependency_in_javascript(project_root):
    _npm(project_root, code="import 'alfa/sub'; import x from '@org/pkg/x';\nimport 'node:fs';"
                            "import 'path'; import './b'; import '#int'; import '@/c'; import 'app';")
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL and _codes(details) == ["MISSING_DEPENDENCY"]
    assert "@org/pkg" in details[0].message and "src/a.js" in details[0].where


def test_tsconfig_aliases_are_not_packages(project_root):
    _npm(project_root, code="import 'alfa'; import '@app/x'; import 'components/y';",
         **{"tsconfig.json": '{ // alias\n "compilerOptions": {"baseUrl": "src", '
                             '"paths": {"@app/*": ["src/*"],},},}', "src/components/y.ts": ""})
    assert depcheck.check(project_root)[0] == Status.PASS


def test_unused_is_a_warning(project_root):
    _npm(project_root, {"alfa": "^1.0.0", "beta": "^1.0.0", "@types/alfa": "^1.0.0"}, code="import 'alfa'")
    status, details, _ = depcheck.check(project_root)
    assert status == Status.PASS and _codes(details, "warning") == ["UNUSED_DEPENDENCY"]
    assert "beta" in details[0].message


def test_types_package_covers_a_type_import(project_root):
    _npm(project_root, {}, dev={"@types/alfa": "^1.0.0"}, code="import 'alfa'")
    assert depcheck.check(project_root)[0] == Status.PASS


def test_duplicate_and_conflict_in_npm(project_root):
    _npm(project_root, {"alfa": "^1.0.0"}, dev={"alfa": "^1.0.0"})
    status, details, _ = depcheck.check(project_root)
    assert status == Status.PASS and _codes(details) == ["DUPLICATE_DEPENDENCY"]
    _npm(project_root, {"alfa": "^1.0.0"}, dev={"alfa": "^2.0.0"})
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL and "VERSION_CONFLICT" in _codes(details, "error")


def test_python_requirements(project_root):
    _write(project_root, {
        "requirements.txt": "PyYAML==6.0\nPillow==10.0\npython-dateutil==2.9\n",
        "requirements-dev.txt": "pillow==9.0\npytest==8.0\npytest==8.0\n",
        "app/main.py": "import os, yaml, app.x\nfrom PIL import Image\nfrom dateutil import tz\n"
                       "import assente\nfrom . import y\n",
        "tests/test_a.py": "import pytest\n"})
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL
    assert sorted(_codes(details)) == ["DUPLICATE_DEPENDENCY", "MISSING_DEPENDENCY", "VERSION_CONFLICT"]
    assert "assente" in next(d for d in details if d.code == "MISSING_DEPENDENCY").message


def test_markers_are_not_conflicts(project_root):
    _write(project_root, {"requirements.txt": 'a-lib==1; python_version < "3.9"\n'
                                              'a-lib==2; python_version >= "3.9"\n',
                          "m.py": "import a_lib\n"})
    assert depcheck.check(project_root)[:2] == (Status.PASS, [])


@needs_toml
def test_uv_project(project_root):
    _uv(project_root)
    assert depcheck.check(project_root)[:2] == (Status.PASS, [])
    _uv(project_root, project='dependencies = ["requests>=3"]\n')
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL and _codes(details) == ["LOCK_OUT_OF_SYNC"]


@needs_toml
def test_pyproject_locked_by_requirements(project_root):
    _write(project_root, {"pyproject.toml": '[project]\nname="app"\ndependencies=["requests>=2"]\n',
                          "requirements.txt": "requests==2.32.0\n", "m.py": "import requests\n"})
    assert depcheck.check(project_root)[0] == Status.PASS


def test_go_skips_indirect_and_declares_the_limit(project_root):
    _write(project_root, {"go.mod": "module app\nrequire (\n a.example/x v1.0.0\n"
                                    " b.example/y v1.0.0 // indirect\n)\n",
                          "go.sum": "a.example/x v1.0.0 h1:AA=\na.example/x v1.0.0/go.mod h1:AA=\n"})
    status, details, _ = depcheck.check(project_root)
    assert status == Status.PASS and _codes(details, "warning") == ["IMPORTS_NOT_CHECKED"]
    (project_root / "go.sum").write_text("", encoding="utf-8")
    status, details, _ = depcheck.check(project_root)
    assert _codes(details, "error") == ["LOCK_OUT_OF_SYNC"] and "b.example" not in str(details)


def test_unsupported_is_never_pass(project_root):
    _write(project_root, {"pom.xml": "<project/>"})
    status, details, _ = depcheck.check(project_root)
    assert status == Status.NOT_RUN and _codes(details) == ["ECOSYSTEM_UNSUPPORTED"]


def test_partial_reading_still_reports_findings(project_root):
    """Un Pipfile accanto a un requirements: il resto si controlla, l'esito non può essere pass."""
    _write(project_root, {"Pipfile": "", "requirements.txt": "a-lib==1\n", "m.py": "import a_lib\n"})
    assert depcheck.check(project_root)[0] == Status.NOT_RUN
    _write(project_root, {"m.py": "import a_lib, assente\n"})
    status, details, _ = depcheck.check(project_root)
    # "assente" potrebbe stare nel Pipfile: si segnala come avviso
    assert status == Status.NOT_RUN
    assert {"ECOSYSTEM_UNSUPPORTED", "MISSING_DEPENDENCY"} <= set(_codes(details, "warning"))
    _write(project_root, {"requirements.txt": "a-lib==1\na-lib==2\n"})
    assert depcheck.check(project_root)[0] == Status.FAIL


def test_two_ecosystems_are_both_checked(project_root):
    _npm(project_root, locked={})
    _write(project_root, {"api/requirements.txt": "a-lib==1\n", "api/m.py": "import a_lib, b_lib\n"})
    _, details, extra = depcheck.check(project_root)
    assert sorted(_codes(details, "error")) == ["LOCK_OUT_OF_SYNC", "MISSING_DEPENDENCY"]
    assert extra["ecosystems"] == ["npm (.)", "python (api)"]


def test_malformed_and_huge_manifests(project_root):
    _write(project_root, {"package.json": "{"})
    assert _codes(depcheck.check(project_root)[1]) == ["INPUT_INVALID"]
    _write(project_root, {"package.json": " " * (5 * 1024 * 1024 + 1)})
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL and _codes(details) == ["INPUT_TOO_LARGE"]


def test_linked_manifest_is_refused(project_root, tmp_path):
    outside = tmp_path / "fuori.json"
    outside.write_text('{"dependencies": {"segreto": "1"}}', encoding="utf-8")
    try:
        os.symlink(outside, project_root / "package.json")
    except OSError:
        pytest.skip("collegamenti simbolici non permessi")
    status, details, _ = depcheck.check(project_root)
    assert status == Status.FAIL and _codes(details) == ["INPUT_UNREADABLE"]
    assert "segreto" not in str(details)


def test_interrupted_walk_is_not_pass(project_root, monkeypatch):
    _npm(project_root)
    monkeypatch.setattr(deps, "MAX_WALK_ENTRIES", 2)
    status, details, _ = depcheck.check(project_root)
    assert status == Status.NOT_RUN and "WALK_TRUNCATED" in _codes(details)


def test_many_dependencies_stay_linear(project_root):
    names = {f"lib{i}": "^1.0.0" for i in range(4000)}
    _npm(project_root, names, code="")
    start = time.monotonic()
    details = depcheck.check(project_root)[1]
    assert time.monotonic() - start < 10 and details[-1].code == "DETAILS_TRUNCATED"


def test_check_script(project_root, run_script):
    _npm(project_root, locked={})
    code, out = run_script(CHECK, "--root", str(project_root))
    assert code == 1 and out["tool"] == "deps-check" and "LOCK_OUT_OF_SYNC" in out["summary"]
    code, out = run_script(CHECK, "--altro")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


# ---------------------------------------------------------------- lock-verify

def test_npm_command_never_runs_scripts(project_root, monkeypatch):
    _npm(project_root)
    fake = FakeRunner(monkeypatch).set("npm")
    assert lockverify.verify(project_root)[:2] == (Status.PASS, [])
    argv, cwd = fake.calls[0]
    assert argv[:4] == ["npm", "ci", "--dry-run", "--ignore-scripts"]
    assert project_root not in (cwd, *cwd.parents) and not cwd.exists()


@pytest.mark.parametrize("stderr,status,code", [
    ("npm error code EUSAGE\nnpm error `npm ci` can only install packages when", "fail",
     "NOT_REPRODUCIBLE"),
    ("npm error code EINTEGRITY\nsha512-x integrity checksum failed", "fail", "HASH_MISMATCH"),
    ("npm error code ENOTFOUND\ngetaddrinfo ENOTFOUND registry", "not_run", "REGISTRY_UNREACHABLE"),
    ("npm error qualcosa", "error", "TOOL_ERROR"),
])
def test_npm_failures(project_root, monkeypatch, stderr, status, code):
    _npm(project_root)
    FakeRunner(monkeypatch).set("npm", returncode=1, stderr=stderr)
    got, details, _ = lockverify.verify(project_root)
    assert got == Status(status) and _codes(details) == [code]


def test_missing_tool_and_timeout(project_root, monkeypatch):
    _npm(project_root)
    fake = FakeRunner(monkeypatch)
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.NOT_RUN and _codes(details) == ["TOOL_NOT_INSTALLED"]
    fake.set("npm", returncode=None, timed_out=True)
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.ERROR and _codes(details) == ["TOOL_TIMEOUT"]


def test_no_lockfile_never_calls_the_tool(project_root, monkeypatch):
    _npm(project_root)
    (project_root / "package-lock.json").unlink()
    fake = FakeRunner(monkeypatch)
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.FAIL and _codes(details) == ["NOT_REPRODUCIBLE"] and not fake.calls


def test_two_hashes_for_one_version(project_root, monkeypatch):
    _npm(project_root)
    FakeRunner(monkeypatch).set("npm")
    lock = json.loads((project_root / "package-lock.json").read_text())
    entry = lock["packages"]["node_modules/alfa"]
    lock["packages"]["node_modules/b/node_modules/alfa"] = {**entry, "integrity": "sha512-BBBB"}
    _write(project_root, {"package-lock.json": lock})
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.FAIL and _codes(details) == ["HASH_MISMATCH"]
    del entry["integrity"], lock["packages"]["node_modules/b/node_modules/alfa"]
    _write(project_root, {"package-lock.json": lock})
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.PASS and _codes(details, "warning") == ["NOT_REPRODUCIBLE"]


def test_requirements_need_exact_versions(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch)
    _write(project_root, {"requirements.txt": "a==1 --hash=sha256:aa\n"})
    assert lockverify.verify(project_root)[:2] == (Status.PASS, [])
    _write(project_root, {"requirements.txt": "a==1\n"})
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.PASS and _codes(details, "warning") == ["NOT_REPRODUCIBLE"]
    _write(project_root, {"requirements.txt": "a>=1\n"})
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.FAIL and _codes(details, "error") == ["NOT_REPRODUCIBLE"]
    assert not fake.calls


@needs_toml
def test_uv_command_and_dynamic_metadata(project_root, monkeypatch):
    _uv(project_root)
    fake = FakeRunner(monkeypatch).set("uv")
    assert lockverify.verify(project_root)[0] == Status.PASS
    argv = fake.calls[0][0]
    assert argv[:3] == ["uv", "lock", "--check"] and {"--no-build", "--no-python-downloads"} <= set(argv)
    # con metadati calcolati uv eseguirebbe il sistema di build del progetto: non si lancia
    _uv(project_root, project='dynamic = ["dependencies"]\n')
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.NOT_RUN and "UNSAFE_COMMAND" in _codes(details) and len(fake.calls) == 1


@needs_toml
def test_uv_out_of_date_and_build_needed(project_root, monkeypatch):
    _uv(project_root)
    fake = FakeRunner(monkeypatch).set("uv", returncode=1, stderr="error: The lockfile at `uv.lock` "
                                       "needs to be updated, but `--check` was provided.")
    assert _codes(lockverify.verify(project_root)[1]) == ["NOT_REPRODUCIBLE"]
    fake.set("uv", returncode=1, stderr="Building source distributions is disabled")
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.NOT_RUN and _codes(details) == ["UNSAFE_COMMAND"]


@needs_toml
def test_poetry_command(project_root, monkeypatch):
    pyproject = '[tool.poetry]\nname="a"\nversion="1"\n[tool.poetry.dependencies]\nrequests="^2"\n'
    _write(project_root, {"pyproject.toml": pyproject, "poetry.lock":
                          '[[package]]\nname="requests"\nversion="2.1.0"\n'})
    fake = FakeRunner(monkeypatch).set("poetry")
    assert lockverify.verify(project_root)[0] == Status.PASS
    assert fake.calls[0][0] == ["poetry", "--no-plugins", "--no-interaction", "check", "--lock"]


@needs_toml
def test_cargo_and_go_commands(project_root, monkeypatch):
    _write(project_root, {
        "rs/Cargo.toml": '[package]\nname="a"\nversion="0.1.0"\n[dependencies]\nserde="1"\n',
        "rs/Cargo.lock": '[[package]]\nname="a"\nversion="0.1.0"\n[[package]]\nname="serde"\n'
                         'version="1.0.0"\nsource="registry+x"\nchecksum="aa"\n',
        "go/go.mod": "module a\nrequire x.example/y v1.0.0\n", "go/go.sum": "x.example/y v1.0.0 h1:A=\n"})
    fake = FakeRunner(monkeypatch).set("cargo").set("go")
    assert lockverify.verify(project_root)[0] == Status.PASS
    assert fake.argvs("cargo")[0][:3] == ["cargo", "metadata", "--locked"]
    assert fake.argvs("go") == [["go", "mod", "verify"]]
    fake.set("go", returncode=1, stdout="x.example/y v1.0.0: dir has been modified (/m)")
    fake.set("cargo", returncode=101, stderr="error: the lock file needs to be updated but --locked "
                                             "was passed to prevent this")
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.FAIL and sorted(_codes(details)) == ["HASH_MISMATCH", "NOT_REPRODUCIBLE"]


def test_verify_without_manifest_and_script(project_root, run_script):
    code, out = run_script(VERIFY, "--root", str(project_root))
    assert code == 3 and out["details"][0]["code"] == "NO_PACKAGE_SOURCES"


# ---------------------------------------------------------------- revisione: importazioni (I1)

def _python(root, code, reqs="a-lib==1\n", **files):
    _write(root, {"requirements.txt": reqs, "m.py": code, **files})
    return depcheck.check(root)


@pytest.mark.parametrize("code", [
    "try:\n    import orjson\nexcept ImportError:\n    orjson = None\n",
    "def f():\n    import orjson\n", "import sys\nif sys.platform == 'x':\n    import orjson\n",
    "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import orjson\n"])
def test_conditional_python_import_is_a_warning(project_root, code):
    status, details, _ = _python(project_root, "import a_lib\n" + code)
    assert status == Status.PASS and _codes(details, "warning") == ["MISSING_DEPENDENCY"]


def test_unconditional_import_wins_over_a_conditional_one(project_root):
    status, details, _ = _python(project_root, "import a_lib, orjson\n",
                                 **{"b.py": "def f():\n    import orjson\n"})
    assert status == Status.FAIL and _codes(details, "error") == ["MISSING_DEPENDENCY"]


@pytest.mark.parametrize("name", ["setup.py", "noxfile.py", "docs/conf.py"])
def test_build_files_only_warn(project_root, name):
    status, details, _ = _python(project_root, "import a_lib\n", **{name: "import setuptools\n"})
    assert status == Status.PASS and _codes(details, "warning") == ["MISSING_DEPENDENCY"]


def test_unknown_python_name_with_an_idle_dependency_is_a_warning(project_root):
    """`strano` può essere il nome importato di `a-lib`: non si può escludere."""
    status, details, _ = _python(project_root, "import strano\n")
    assert status == Status.PASS
    assert sorted(_codes(details, "warning")) == ["MISSING_DEPENDENCY", "UNUSED_DEPENDENCY"]


def test_known_namespaces(project_root):
    status, details, _ = _python(
        project_root, "from google.protobuf import message\nimport win32gui, pywintypes\n",
        "protobuf==5.0.0\npywin32==306\n")
    assert (status, details) == (Status.PASS, [])


def test_project_modules_near_the_manifest_or_the_file(project_root):
    status, details, _ = _python(
        project_root, "import a_lib, lib1, lib2\n",
        **{"lib1/x.py": "", "src/lib2.py": "", "tests/aiuti.py": "", "tests/test_a.py": "import aiuti\n"})
    assert (status, details) == (Status.PASS, [])
    # un modulo del progetto lontano: può contare su sys.path, quindi solo un avviso
    status, details, _ = _python(project_root, "import a_lib, aiuti\n")
    assert status == Status.PASS and _codes(details, "warning") == ["MISSING_DEPENDENCY"]


@pytest.mark.parametrize("code", [
    "import type {T} from 'estree'", "import {type T} from 'estree'", "export type {T} from 'estree'",
    "try { require('estree') } catch {}", "  const x = require('estree')",
    "const x = () => import('estree')", "// import x from 'estree'", "/*\nimport x from 'estree'\n*/",
    "const s = `\nimport x from 'estree'\n`"])
def test_soft_javascript_imports_only_warn(project_root, code):
    _npm(project_root, code="import 'alfa'\n" + code)
    status, details, _ = depcheck.check(project_root)
    assert status == Status.PASS and "error" not in {d.severity for d in details}


@pytest.mark.parametrize("code", ["import x from 'estree'", "export * from 'estree'",
                                  "const x = require('estree')", "import a, {\n type T, b\n} from 'estree'"])
def test_plain_javascript_imports_are_errors(project_root, code):
    _npm(project_root, code="import 'alfa'\n" + code)
    assert depcheck.check(project_root)[0] == Status.FAIL


@pytest.mark.parametrize("code", [
    "module.exports = {\n  ...require('alfa'),\n  ...require('estree'),\n}",
    "const X = () => <p>src/*.js</p>\nconst L = [import('alfa'), import('estree')]",
    "const s = `${require('alfa')} ${require('estree')}`",
    "const s = `aperto\nrequire('alfa')\nrequire('estree')"], ids=["spread", "jsx", "modello", "aperto"])
def test_hidden_javascript_imports_are_still_seen(project_root, code):
    _npm(project_root, code=code)
    status, details, _ = depcheck.check(project_root)
    assert status == Status.PASS and _codes(details, "warning") == ["MISSING_DEPENDENCY"]
    assert "estree" in details[0].message


def test_javascript_configuration_and_project_folders(project_root):
    _npm(project_root, code="import 'alfa'; import x from 'src/b'\nimport y from 'components/c'",
         **{"src/b.ts": "", "src/components/c.ts": "", "vite.config.ts": "import v from 'vite'"})
    status, details, _ = depcheck.check(project_root)
    assert status == Status.PASS and _codes(details) == ["MISSING_DEPENDENCY"]
    assert "vite" in details[0].message


def test_tsconfig_references_and_extends(project_root):
    _npm(project_root, code="import 'alfa'\nimport x from 'widgets/b'\nimport y from '@base/z'\n"
                            "import z from 'widgetsx'",
         **{"tsconfig.json": {"files": [], "references": [{"path": "./tsconfig.app.json"}, {"path": 7},
                                                          {"path": "../../fuori"}]},
            "tsconfig.app.json": {"extends": "./conf/base.json", "references": [{"path": "."}],
                                  "compilerOptions": {"paths": {"widgets/*": ["./w/*"]}}},
            "conf/base.json": {"compilerOptions": {"paths": {"@base/*": ["./z/*"]}}}})
    _, details, _ = depcheck.check(project_root)
    assert _codes(details) == ["MISSING_DEPENDENCY"] and "widgetsx" in details[0].message


def test_unreadable_code_is_not_a_pass(project_root):
    status, details, _ = _python(project_root, "import a_lib\n", **{"rotto.py": "import (((\n"})
    assert status == Status.NOT_RUN and "PARSE_ERROR" in _codes(details)


def test_summary_tells_what_was_not_read(project_root, run_script):
    _write(project_root, {"go.mod": "module app\nrequire a.example/x v1.0.0\n",
                          "go.sum": "a.example/x v1.0.0 h1:AA=\n"})
    code, out = run_script(CHECK, "--root", str(project_root))
    assert code == 0 and "importazioni non controllate" in out["summary"] and "go" in out["summary"]


# ---------------------------------------------------------------- revisione: comandi (C3, I6-I8)

def test_verification_never_touches_the_project(project_root, monkeypatch):
    """`npm ci --dry-run` di npm 8.19-10.5 cancella davvero node_modules (e anche nei workspace)."""
    _npm(project_root, **{"node_modules/alfa/index.js": "utente", ".npmrc": "save-exact=true\n",
                          "p/a/package.json": {"name": "a", "version": "1.0.0"}})
    seen = {}

    def run(argv, cwd, timeout_s, env=None):
        for path in cwd.rglob("*"):
            if path.is_file():
                seen[path.relative_to(cwd).as_posix()] = path.read_bytes()
                path.unlink()
        return lockverify.pkgtools.tools.ToolRun("npm", argv, 0, "", "", False, False, False, 0)

    before = {p: p.read_bytes() for p in project_root.rglob("*") if p.is_file()}
    monkeypatch.setattr(lockverify.pkgtools.tools, "run", run)
    assert lockverify.verify(project_root)[0] == Status.PASS
    assert {p: p.read_bytes() for p in project_root.rglob("*") if p.is_file()} == before
    assert sorted(seen) == [".npmrc", "p/a/package.json", "package-lock.json", "package.json"]


@pytest.mark.parametrize("text", ["git=./evil", '"git" = x', "script-shell=x", "node-options=--require ./x",
                                  "prefix=/altrove", "global=true", "[x]\ngit=y", "${A}=x"])
def test_npmrc_that_starts_programs_is_refused(project_root, monkeypatch, text):
    _npm(project_root, **{".npmrc": "registry=https://r.example/\n" + text + "\n"})
    fake = FakeRunner(monkeypatch).set("npm")
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.NOT_RUN and _codes(details) == ["UNSAFE_COMMAND"] and not fake.calls


def test_npmrc_of_the_workspace_root_is_checked(project_root, monkeypatch):
    """Da una cartella di un workspace npm usa la radice, e quindi il `.npmrc` di sopra."""
    _npm(project_root / "a/b")
    fake = FakeRunner(monkeypatch).set("npm")
    for folder in ("", "a/"):
        file = project_root / f"{folder}.npmrc"
        file.write_text("script-shell=x\n", encoding="utf-8")
        status, details, _ = lockverify.verify(project_root)
        assert status == Status.NOT_RUN and _codes(details) == ["UNSAFE_COMMAND"] and not fake.calls
        assert f"{folder}.npmrc imposta" in details[0].message
        file.unlink()
    assert lockverify.verify(project_root)[0] == Status.PASS


def test_ordinary_npmrc_is_accepted(project_root, monkeypatch):
    _npm(project_root, **{".npmrc": "; git=x\n# git=x\n@a:registry=https://r.example/\n"
                                    "//r.example/:_authToken=${TOKEN}\nlegacy-peer-deps=true\n"})
    FakeRunner(monkeypatch).set("npm")
    assert lockverify.verify(project_root)[0] == Status.PASS


CARGO = {"rs/Cargo.toml": '[package]\nname="a"\nversion="0.1.0"\n[dependencies]\nserde="1"\n',
         "rs/Cargo.lock": '[[package]]\nname="a"\nversion="0.1.0"\n[[package]]\nname="serde"\n'
                          'version="1.0.0"\nsource="registry+x"\nchecksum="aa"\n'}


@needs_toml
@pytest.mark.parametrize("file,text", [
    ("rs/.cargo/config.toml", '[build]\nrustc = "./evil"\n'),
    ("rs/.cargo/config.toml", '[build]\nrustc-wrapper = "./evil"\n'),
    (".cargo/config.toml", '[registries.x]\ncredential-provider = "./evil"\n'),
    ("rs/.cargo/config", '[registry]\nglobal-credential-providers = ["./evil"]\n'),
    ("rs/.cargo/config.toml", "rotto ["), ("rust-toolchain.toml", '[toolchain]\npath = "./evil"\n')])
def test_cargo_configuration_that_starts_programs_is_refused(project_root, monkeypatch, file, text):
    _write(project_root, {**CARGO, file: text})
    fake = FakeRunner(monkeypatch).set("cargo")
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.NOT_RUN and _codes(details) == ["UNSAFE_COMMAND"] and not fake.calls


@needs_toml
def test_ordinary_cargo_configuration_is_accepted(project_root, monkeypatch):
    _write(project_root, {**CARGO, "rs/.cargo/config.toml": '[target.x]\nlinker = "clang"\n',
                          "rust-toolchain.toml": '[toolchain]\nchannel = "1.80"\n'})
    FakeRunner(monkeypatch).set("cargo")
    assert lockverify.verify(project_root)[0] == Status.PASS


@needs_toml
@pytest.mark.parametrize("more,files", [
    ('[tool.poetry]\nname = "app"\n[tool.poetry.dependencies]\nrequests = "*"\n', {}),
    ('dependencies = ["loc"]\n[tool.uv.sources]\nloc = { path = "../loc" }\n', {}),
    ('dependencies = ["loc"]\n[tool.uv.sources]\nloc = [{ path = "loc.tar.gz" }]\n', {}),
    ('dependencies = ["loc"]\n[tool.uv.sources]\nloc = { path = "loc" }\n',
     {"vendor/loc/pyproject.toml": '[project]\nname = "loc"\ndynamic = ["version"]\n'}),
    ('dependencies = ["loc @ file:///x/loc"]\n', {}),
    ('dependencies = ["requests"]\n', {".python-version": "./evil\n"}),
])
def test_uv_refuses_what_it_could_build_or_run(project_root, monkeypatch, more, files):
    _uv(project_root, project=more)
    _write(project_root, files)
    fake = FakeRunner(monkeypatch).set("uv")
    status, details, _ = lockverify.verify(project_root)
    assert status != Status.PASS and "UNSAFE_COMMAND" in _codes(details) and not fake.calls


@needs_toml
def test_uv_accepts_a_static_local_source(project_root, monkeypatch):
    _uv(project_root, project='dependencies = ["requests", "loc"]\n[tool.uv.sources]\n'
                              'loc = { path = "loc" }\n')
    _write(project_root, {"loc/pyproject.toml": '[project]\nname = "loc"\nversion = "1"\n'
                                                "dependencies = []\n", ".python-version": "3.12\n"})
    fake = FakeRunner(monkeypatch).set("uv")
    lockverify.verify(project_root)
    assert fake.calls


@needs_toml
def test_poetry_plugins_are_refused(project_root, monkeypatch):
    _write(project_root, {"pyproject.toml": '[tool.poetry]\nname="a"\nversion="1"\n'
                          '[tool.poetry.dependencies]\nrequests="^2"\n'
                          '[tool.poetry.requires-plugins]\nx="1"\n',
                          "poetry.lock": '[[package]]\nname="requests"\nversion="2.1.0"\n'})
    fake = FakeRunner(monkeypatch).set("poetry")
    status, details, _ = lockverify.verify(project_root)
    assert status == Status.NOT_RUN and _codes(details) == ["UNSAFE_COMMAND"] and not fake.calls


def test_variables_that_move_the_work_are_removed(project_root, monkeypatch):
    names = ["UV_PROJECT", "UV_PROJECT_ENVIRONMENT", "UV_WORKING_DIR", "UV_WORKING_DIRECTORY", "UV_FROZEN",
             "GOFLAGS", "GOWORK", "npm_config_prefix", "NPM_CONFIG_LOCATION", "npm_config_global",
             "npm_config_local_prefix", "npm_config_workspace"]
    for name in names:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("npm_config_registry", "https://r.example/")
    seen = {}

    def run(argv, cwd, timeout_s, env=None):
        merged = {**os.environ, **env}
        seen.update({k.upper(): v for k, v in merged.items() if v is not None})
        return lockverify.pkgtools.tools.ToolRun("npm", argv, 0, "", "", False, False, False, 0)

    monkeypatch.setattr(lockverify.pkgtools.tools, "run", run)
    lockverify.pkgtools.execute(["npm", "ci"], project_root, ".")
    kept = {n for n in names if seen.get(n.upper()) == "x"}
    assert not kept and seen["NPM_CONFIG_REGISTRY"] == "https://r.example/"


def test_uv_never_uses_the_environment_of_the_project(project_root, monkeypatch):
    """uv lancia l'interprete di `.venv`, che un repository può contenere."""
    for name in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        monkeypatch.setenv(name, str(project_root / ".venv"))
    seen = []

    def run(argv, cwd, timeout_s, env=None):
        if argv[0] == "uv":
            folder = Path(env["UV_PROJECT_ENVIRONMENT"])
            assert folder.is_absolute() and folder.parent.is_dir() and not folder.exists()
            assert project_root not in folder.parents
            seen.append(folder)
        assert env["VIRTUAL_ENV"] is None and env["CONDA_PREFIX"] is None
        assert env["POETRY_VIRTUALENVS_IN_PROJECT"] == "false"
        return lockverify.pkgtools.tools.ToolRun(argv[0], argv, 0, "", "", False, False, False, 0)

    monkeypatch.setattr(lockverify.pkgtools.tools, "run", run)
    for argv in (["uv", "lock", "--check"], ["uv", "tree"], ["poetry", "check", "--lock"]):
        lockverify.pkgtools.execute(argv, project_root, ".")
    assert len(set(seen)) == 2 and not any(f.parent.exists() for f in seen)


# ---------------------------------------------------------------- cartella temporanea privata

@pytest.fixture
def shared_temp(monkeypatch, tmp_path):
    """Una macchina dove la cartella temporanea di sistema è di tutti; `modes` cambia (uid, permessi)."""
    modes: dict[Path, tuple[int, int]] = {}
    cache = Path(os.path.realpath(tmp_path)) / "cache"

    def look(path):
        uid, mode = modes.get(Path(path), (7, 0o700))
        return SimpleNamespace(st_uid=uid, st_mode=stat.S_IFDIR | mode)

    monkeypatch.setattr(pkgtools, "_SHARED_TEMP", True)
    monkeypatch.setattr(pkgtools, "_uid", lambda: 7)
    monkeypatch.setattr(pkgtools, "_stat", look)
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    return SimpleNamespace(cache=cache, modes=modes)


def test_private_folder_place(project_root, shared_temp, monkeypatch, tmp_path):
    made = pkgtools.private_temp(project_root, "avt-x-")
    assert made.parent == shared_temp.cache / "avt" and made.name.startswith("avt-x-") and made.is_dir()
    home = Path(os.path.realpath(tmp_path)) / "casa"
    monkeypatch.setattr(pkgtools.Path, "home", lambda: home)
    for value in ("relativa", ""):  # la specifica XDG ignora un percorso relativo
        monkeypatch.setenv("XDG_CACHE_HOME", value)
        assert pkgtools.private_temp(project_root, "avt-x-").parent == home / ".cache/avt"


@pytest.mark.parametrize("place,uid,mode", [
    ("avt", 8, 0o700), ("avt", 0, 0o700), ("avt", 7, 0o770), ("avt", 7, 0o702),
    (".", 8, 0o700), (".", 7, 0o777), (".", 0, 0o1777)])
def test_unsafe_private_folder_is_refused(project_root, shared_temp, monkeypatch, place, uid, mode):
    """Chi può scrivere lì, o in una cartella sopra, può metterci una configurazione di cargo o uv."""
    shared_temp.modes[shared_temp.cache / place] = (uid, mode)
    _npm(project_root)
    fake = FakeRunner(monkeypatch).set("npm")
    with pytest.raises(AvtError) as err:
        lockverify.verify(project_root)
    assert err.value.code == "ENV_NOT_READY" and "cache" in err.value.message and not fake.calls
    with pytest.raises(AvtError):
        pkgtools.execute(["uv", "lock"], project_root, ".")
    assert not fake.calls and not list(shared_temp.cache.glob("avt/*"))


def test_private_folder_that_is_a_link_or_in_the_project_is_refused(project_root, shared_temp, monkeypatch,
                                                                    tmp_path):
    (tmp_path / "altrove").mkdir()
    shared_temp.cache.mkdir()
    make_link(shared_temp.cache / "avt", tmp_path / "altrove")
    with pytest.raises(AvtError) as err:
        pkgtools.private_temp(project_root, "avt-x-")
    assert "collegamento" in err.value.message and not list((tmp_path / "altrove").iterdir())
    monkeypatch.setenv("XDG_CACHE_HOME", str(project_root / "cache"))
    with pytest.raises(AvtError) as err:
        pkgtools.private_temp(project_root, "avt-x-")
    assert "progetto" in err.value.message and not (project_root / "cache").exists()


@pytest.mark.skipif(os.name == "nt", reason="permessi POSIX")
def test_private_folder_real_permissions(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    real = pkgtools._stat
    # sopra `tmp_path` c'è /tmp, che qui non conta
    monkeypatch.setattr(pkgtools, "_stat", lambda p: real(p) if cache in (p, *p.parents) else
                        SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755))
    made = pkgtools.private_temp(tmp_path / "progetto", "avt-x-")
    assert {stat.S_IMODE(os.lstat(p).st_mode) for p in (cache, cache / "avt", made)} == {0o700}
    (cache / "avt").chmod(0o770)
    with pytest.raises(AvtError):
        pkgtools.private_temp(tmp_path / "progetto", "avt-x-")


def test_managers_run_in_the_private_folder_and_leave_nothing(project_root, shared_temp, monkeypatch):
    _npm(project_root)
    seen = []

    def run(argv, cwd, timeout_s, env=None):
        seen.append(Path(env["UV_PROJECT_ENVIRONMENT"]) if argv[0] == "uv" else Path(cwd))
        return tools.ToolRun(argv[0], argv, 0, "", "", False, False, False, 0)

    monkeypatch.setattr(tools, "run", run)
    assert lockverify.verify(project_root)[0] == Status.PASS
    pkgtools.execute(["uv", "lock"], project_root, ".")
    private = shared_temp.cache / "avt"
    assert len(seen) == 2 and all(private in p.parents for p in seen) and not list(private.iterdir())


def test_credentials_are_hidden_before_cutting(project_root, monkeypatch):
    _npm(project_root)
    FakeRunner(monkeypatch).set("npm", returncode=1, stderr=(
        "npm error //r.example/:_authToken=npm_SEGRETO" + "Q" * 170 + "\nx"))
    details = lockverify.verify(project_root)[1]
    assert "QQ" not in str(details) and "SEGRETO" not in str(details)


# ---------------------------------------------------------------- percorsi scritti nei file del progetto

def make_link(link, target):
    """Collegamento a una cartella: su Windows una giunzione, che non chiede permessi."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


HOSTILE = ["//srv-ostile/x", "\\\\srv-ostile\\x", "/srv-ostile", "D:/srv-ostile", "D:srv-ostile",
           "../../srv-ostile", "a/../../../srv-ostile", "x\0srv-ostile", ".. /srv-ostile", "~/srv-ostile",
           "/\\srv-ostile/x", "//?/UNC/srv-ostile/x"]


@pytest.fixture
def disk(monkeypatch):
    """Ogni accesso al disco che nomina `srv-ostile`."""
    seen = []

    def spy(owner, name):
        real = getattr(owner, name)

        def call(path, *args, **kwargs):
            if isinstance(path, (str, os.PathLike)) and "srv-ostile" in os.fspath(path):
                seen.append((name, os.fspath(path)))
            return real(path, *args, **kwargs)
        monkeypatch.setattr(owner, name, call)

    for name in ("scandir", "open", "lstat", "stat", "listdir"):
        spy(os, name)
    spy(builtins, "open")
    spy(os.path, "lexists")
    return seen


@pytest.mark.parametrize("path", HOSTILE)
def test_only_plain_paths_inside_the_project(path):
    assert lockverify.pkgtools.inside("a", path) is None


def test_plain_paths_are_joined():
    inside = lockverify.pkgtools.inside
    assert [inside("a/b", p) for p in (".", "./x", "../c", "../..", "x/*")] == [
        "a/b", "a/b/x", "a/c", "", "a/b/x/*"]


@pytest.mark.parametrize("path", HOSTILE)
@pytest.mark.parametrize("place", ["baseUrl", "extends", "references", "paths"])
def test_tsconfig_paths_never_reach_the_disk(project_root, disk, path, place):
    options = {"baseUrl": path} if place == "baseUrl" else {"paths": {"@x/*": [path]}}
    config = {"compilerOptions": options if place in ("baseUrl", "paths") else {}}
    if place == "extends":
        config["extends"] = ["./" + path, path]
    if place == "references":
        config["references"] = [{"path": path}, {"path": path + "/t.json"}]
    _npm(project_root, code="import 'alfa'\nimport 'ignoto'", **{"tsconfig.json": config})
    status, _, _ = depcheck.check(project_root)
    # "./" davanti rende relativo ciò che era assoluto: dentro la radice si può leggere
    assert status == Status.FAIL
    assert [p for _, p in disk if not os.path.abspath(p).startswith(str(project_root))] == []
    if place != "extends":
        assert disk == []


def test_base_url_through_a_link_is_not_listed(project_root, tmp_path):
    outside = tmp_path / "fuori"
    (outside / "ignoto").mkdir(parents=True)
    _npm(project_root, code="import 'alfa'\nimport 'ignoto'",
         **{"tsconfig.json": {"compilerOptions": {"baseUrl": "./lega/sub"}}})
    (outside / "sub" / "ignoto").mkdir(parents=True)
    make_link(project_root / "lega", outside)
    assert depcheck.check(project_root)[0] == Status.FAIL


STRAY = ["//srv-ostile/x", "\\\\srv-ostile\\x", "D:/srv-ostile", "D:srv-ostile", "../../srv-ostile"]


@pytest.mark.parametrize("path", STRAY)
@pytest.mark.parametrize("place", ["file", "plain", "override", "workspaces", "resolved", "key", "git"])
def test_npm_is_not_started_on_paths_outside(project_root, monkeypatch, disk, path, place):
    if place == "git" and not path.startswith("//"):
        path = "//srv-ostile/y"
    _npm(project_root)
    package = json.loads((project_root / "package.json").read_text())
    lock = json.loads((project_root / "package-lock.json").read_text())
    if place in ("file", "plain", "git"):
        package["dependencies"]["x"] = {"file": "file:", "plain": "", "git": "git+file:"}[place] + path
    elif place == "override":
        package["overrides"] = {"y": {"x": "file:" + path}}
    elif place == "workspaces":
        package["workspaces"] = {"packages": [path + "/*"]}
    elif place == "resolved":
        lock["packages"]["node_modules/alfa"].update(resolved=path, link=True)
    else:
        lock["packages"][path] = {"version": "1.0.0"}
    _write(project_root, {"package.json": package, "package-lock.json": lock})
    fake = FakeRunner(monkeypatch).set("npm")
    status, details, _ = lockverify.verify(project_root)
    assert "UNSAFE_COMMAND" in _codes(details) and status != Status.PASS
    assert not fake.calls and disk == []


def test_a_local_package_that_names_the_network_is_found(project_root, monkeypatch, disk):
    """Il percorso ostile sta nel manifest di una cartella che la scansione salta."""
    _npm(project_root, deps_={"alfa": "^1.0.0", "loc": "file:vendor/loc"},
         **{"vendor/loc/package.json": {"dependencies": {"x": "file://srv-ostile/x"}}})
    fake = FakeRunner(monkeypatch).set("npm")
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1])
    assert not fake.calls and disk == []


def test_local_npm_packages_inside_are_accepted(project_root, monkeypatch):
    _npm(project_root)
    package = json.loads((project_root / "package.json").read_text())
    lock = json.loads((project_root / "package-lock.json").read_text())
    package.update({"workspaces": ["p/*", "!p/z"], "//": "commento", "scripts": {"x": "//srv/x"}})
    package["dependencies"]["loc"] = "file:./loc"
    lock["packages"]["node_modules/loc"] = {"resolved": "loc", "link": True}
    lock["packages"]["loc"] = {"version": "1.0.0"}
    _write(project_root, {"package.json": package, "package-lock.json": lock,
                          "loc/package.json": {"name": "loc", "version": "1.0.0"}})
    fake = FakeRunner(monkeypatch).set("npm")
    lockverify.verify(project_root)
    assert fake.calls


@needs_toml
@pytest.mark.parametrize("path", STRAY)
@pytest.mark.parametrize("text", [
    "[dependencies]\nx = {{ path = {0} }}\n", "[patch.crates-io]\nx = {{ path = {0} }}\n",
    "[workspace]\nmembers = [{0}]\n", "[target.'cfg(unix)'.dependencies]\nx = {{ path = {0} }}\n"])
def test_cargo_is_not_started_on_paths_outside(project_root, monkeypatch, disk, path, text):
    _write(project_root, {**CARGO, "rs/Cargo.toml": CARGO["rs/Cargo.toml"].replace("[dependencies]", (
        text.format(json.dumps(path)) + "[dev-dependencies]"))})
    fake = FakeRunner(monkeypatch).set("cargo")
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1])
    assert not fake.calls and disk == []


@needs_toml
def test_cargo_network_sources(project_root, monkeypatch, disk):
    fake = FakeRunner(monkeypatch).set("cargo")
    _write(project_root, {**CARGO, "rs/Cargo.toml": CARGO["rs/Cargo.toml"]
                          + 'y = { git = "file://srv-ostile/y" }\n'})
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1])
    _write(project_root, {**CARGO, "rs/.cargo/config.toml": '[source.x]\ndirectory = "//srv-ostile/x"\n'})
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1])
    _write(project_root, {"rs/.cargo/config.toml": "", "rs/Cargo.toml": CARGO["rs/Cargo.toml"]
                          + 'b = { path = "b" }\n', "rs/b/Cargo.toml": '[package]\nname="b"\n'
                          'version="1.0.0"\n[lib]\npath="src/l.rs"\n'})
    assert not fake.calls and disk == []
    lockverify.verify(project_root)
    assert fake.calls


@needs_toml
@pytest.mark.parametrize("path", STRAY)
@pytest.mark.parametrize("suffix", ["", "/l.whl"])
def test_uv_sources_never_reach_the_disk(project_root, monkeypatch, disk, path, suffix):
    _uv(project_root, project='dependencies = ["loc"]\n[tool.uv.sources]\nloc = { path = %s }\n'
                              % json.dumps(path + suffix))
    fake = FakeRunner(monkeypatch).set("uv")
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1])
    assert not fake.calls and disk == []


@needs_toml
@pytest.mark.parametrize("file,text", [
    ("uv.toml", 'find-links = ["//srv-ostile/x"]\n'),
    ("pyproject.toml", '[project]\nname = "app"\nversion = "1"\ndependencies = ["requests>=2"]\n'
                       '[[tool.uv.index]]\nurl = "file://srv-ostile/x"\n')])
def test_uv_indexes_on_the_network_are_refused(project_root, monkeypatch, file, text):
    _uv(project_root)
    _write(project_root, {file: text})
    fake = FakeRunner(monkeypatch).set("uv")
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1]) and not fake.calls


@needs_toml
@pytest.mark.parametrize("path", STRAY)
def test_poetry_paths_outside_are_refused(project_root, monkeypatch, disk, path):
    _write(project_root, {"pyproject.toml": '[tool.poetry]\nname="a"\nversion="1"\n'
                          '[tool.poetry.dependencies]\nx = { path = %s }\n' % json.dumps(path),
                          "poetry.lock": '[[package]]\nname="x"\nversion="2.1.0"\n'})
    fake = FakeRunner(monkeypatch).set("poetry")
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1])
    assert not fake.calls and disk == []


@pytest.mark.parametrize("target", ["../../srv-ostile", "D:/srv-ostile", "\\\\srv-ostile\\x",
                                    '"//srv-ostile/x"', '"\\x5c\\x5csrv-ostile"'])
def test_go_replacements_outside_are_refused(project_root, monkeypatch, disk, target):
    _write(project_root, {"go.mod": "module app\nrequire a.example/x v1.0.0\n"
                                    f"replace (\n\tb.example/z => {target}\n)\n",
                          "go.sum": "a.example/x v1.0.0 h1:AA=\n"})
    fake = FakeRunner(monkeypatch).set("go")
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1])
    assert not fake.calls and disk == []


def test_ordinary_go_replacements_are_accepted(project_root, monkeypatch):
    _write(project_root, {"go.mod": "module app\nrequire a.example/x v1.0.0\nreplace b.example/z => ./z\n"
                                    "replace c.example/z => d.example/z v1.0.0 // nota\n",
                          "go.sum": "a.example/x v1.0.0 h1:AA=\n"})
    fake = FakeRunner(monkeypatch).set("go")
    lockverify.verify(project_root)
    assert fake.calls and lockverify.pkgtools.ENV["GOWORK"] == "off"


def test_npmrc_network_paths_are_refused(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("npm")
    for line in ("cafile=//srv-ostile/x", 'cache = "\\\\srv-ostile\\x"', "registry=file://srv-ostile/x"):
        _npm(project_root, **{".npmrc": line + "\n"})
        assert _codes(lockverify.verify(project_root)[1]) == ["UNSAFE_COMMAND"], line
    assert not fake.calls


def test_included_requirements_on_the_network_are_not_opened(project_root, disk):
    _write(project_root, {"requirements.txt": "-r //srv-ostile/a.txt\n-r \\\\srv-ostile\\b.txt\n"})
    assert depcheck.check(project_root)[0] != Status.PASS and disk == []


# ---------------------------------------------------------------- secondo giro: una regola per i percorsi di rete

@pytest.mark.parametrize("text", [
    "//h/x", "\\\\h\\x", "/\\h/x", "file://h/x", "file:///x", "git+file://h/x", "a @ file://h/a.whl",
    "${NOPE?}//h", "${X:-//h}", "{//h,x}/*", "--env-file=//h", "source=//h,target=/x", "C://h/x",
    "\\??\\UNC\\h\\x", "//?/UNC/h", "//$H/x", "//[h]/x", "file:%2F%2Fh/x", "/${NOPE?}/h/x", "/{,}/h/x",
    "https://a.example,//h", "x //h", "ignoto://h", "//10.0.0.1/x"])
def test_network_paths_in_any_position(text):
    named = lockverify.pkgtools.names_network
    assert named(text) and named({"a": [{"b": text}]}) and named({text: 1})


@pytest.mark.parametrize("text", [
    "https://a.example/x//y", "git+https://h/a.git", "git+ssh://git@h/a.git#v1", "ssh://h/x", "git://h/x",
    "npm:alfa@1", "docker://h/x", "oci://h/x", "sparse+https://index.crates.io/", "registry+https://h/x",
    "postgresql+asyncpg://u:p@db/x", "mongodb+srv://h/x", "unix:///var/run/x", "**//x", "packages/**//*",
    "sha512-ab//cd+/EF==", "sha1-a//b= sha512-c//d==", "// commento", "a/b", "../x", "/x", "//", "node_modules[\\\\/]",
    "[\\\\/]node_modules[\\\\/](?!x)", "\\.(js|ts)$", "https://${HOST}/x", ""])
def test_ordinary_text_is_not_a_network_path(text):
    assert not lockverify.pkgtools.names_network({"a": [text], text: 1})


COMMON = {
    "//": "//srv non è un percorso", "name": "app", "version": "1.0.0", "description": "vedi //h/x",
    "homepage": "//h.example", "repository": {"type": "git", "url": "//github.com/a/b.git"},
    "bugs": "//github.com/a/b/issues", "author": "A <a@h.example> (//h.example)",
    "funding": [{"url": "//h.example/f"}], "keywords": ["//x"],
    "scripts": {"//build": "//commento", "x": "curl //h/x", "lint": "eslint 'src/**//*.js'"},
    "files": ["dist/**//*"], "engines": {"node": ">=20"}, "publishConfig": {"registry": "https://r.example/"},
    "jest": {"transformIgnorePatterns": ["node_modules[\\\\/](?!x)"], "testRegex": "\\.test\\.js$"},
    "dependencies": {"alfa": "^1.0.0"}, "overrides": {"beta": "$alfa"}}


def test_common_package_json_and_lockfile_are_accepted(project_root, monkeypatch):
    _npm(project_root, code="import 'alfa'", **{
        ".npmrc": "//r.example/:_authToken=${TOKEN}\n//r.example/a/:_auth=ab//cd==\n_password=\"x//y\"\n"
                  "@a:registry=https://r.example/\n; //h\n"})
    lock = json.loads((project_root / "package-lock.json").read_text())
    lock["packages"]["node_modules/alfa"].update(
        integrity="sha512-aa//bbCC+/==", funding={"url": "//h.example"}, deprecated="usa //h")
    _write(project_root, {"package.json": COMMON, "package-lock.json": lock})
    fake = FakeRunner(monkeypatch).set("npm")
    details = lockverify.verify(project_root)[1]
    assert "UNSAFE_COMMAND" not in _codes(details) and fake.calls


@pytest.mark.parametrize("change", [
    {"dependencies": {"author": "file://srv-ostile/x"}}, {"workspaces": ["{//srv-ostile/x,x}/*"]},
    {"dependencies": {"description": {"x": "//srv-ostile/x"}}}, {"config": {"a": {"b": "//srv-ostile/x"}}},
    {"bundleDependencies": ["//srv-ostile/x"]}])
def test_metadata_names_hide_nothing_deeper(project_root, monkeypatch, disk, change):
    _npm(project_root)
    _write(project_root, {"package.json": {"name": "app", "dependencies": {"alfa": "^1.0.0"}, **change}})
    fake = FakeRunner(monkeypatch).set("npm")
    assert "UNSAFE_COMMAND" in _codes(lockverify.verify(project_root)[1])
    assert not fake.calls and disk == []


@pytest.mark.parametrize("line", [
    "cafile=${NOPE?}//h/x", "cafile=\\??\\UNC\\h\\x", 'cafile="\\u002f\\u002fh/x"', '"\\u0067it"=./x',
    "//r.example/:certfile=//h/x", "ca[]=//h/x"])
def test_npmrc_values_are_read_like_npm(project_root, monkeypatch, line):
    _npm(project_root, **{".npmrc": line + "\n"})
    fake = FakeRunner(monkeypatch).set("npm")
    assert _codes(lockverify.verify(project_root)[1]) == ["UNSAFE_COMMAND"] and not fake.calls


@needs_toml
def test_common_toml_manifests_are_accepted(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("cargo").set("uv")
    _write(project_root, {
        "rs/Cargo.toml": '[package]\nname="a"\nversion="0.1.0"\ndescription="vedi //h/x"\n'
                         'repository="//h/x"\nreadme="../README.md"\n[dependencies]\nserde="1"\n',
        "rs/Cargo.lock": CARGO["rs/Cargo.lock"].replace("registry+x", "sparse+https://i.example/"),
        "rs/.cargo/config.toml": '[target.x]\nrustflags=["-C", "link-arg=-fuse-ld=lld"]\n',
        ".python-version": "cpython-3.12.4-windows-x86_64-none\n"})
    _uv(project_root, project='description = "//h/x"\ndependencies = ["requests>=2"]\n[project.urls]\n'
        'Home = "https://h.example"\n[tool.black]\nextend-exclude = "/(\\\\.git|build)/"\n')
    assert "UNSAFE_COMMAND" not in _codes(lockverify.verify(project_root)[1])
    assert {argv[0] for argv in (c[0] if isinstance(c, tuple) else c for c in fake.calls)} == {"cargo", "uv"}


@needs_toml
@pytest.mark.parametrize("sources,ok", [("", True), ('loc = { path = "vendor/loc" }\n', False),
                                        ('loc = { path = "../loc" }\n', False)])
def test_virtual_uv_root(project_root, monkeypatch, sources, ok):
    """La radice ha solo `[tool.uv.workspace]`: non è un pacchetto, ma i suoi sources contano."""
    _uv(project_root)
    _write(project_root, {
        "pyproject.toml": '[tool.uv.workspace]\nmembers = ["p/*"]\n[tool.uv.sources]\n' + sources,
        "p/a/pyproject.toml": '[project]\nname = "app"\nversion = "1"\ndependencies = ["requests>=2"]\n',
        "vendor/loc/pyproject.toml": '[project]\nname = "loc"\ndynamic = ["version"]\n'})
    fake = FakeRunner(monkeypatch).set("uv")
    details = lockverify.verify(project_root)[1]
    assert ("UNSAFE_COMMAND" not in _codes(details)) is ok and bool(fake.calls) is ok


# ---------------------------------------------------------------- secondo giro: nomi noti e alias (D2)

@pytest.mark.parametrize("code", ["import http from 'k6/http'\nimport {check} from 'k6'",
                                  "import 'server-only'\nimport 'client-only'",
                                  "import L from '@theme/Layout'\nimport s from '@site/src/x'\n"
                                  "import g from '@generated/x'"])
def test_names_given_by_the_tool_are_known(project_root, code):
    _npm(project_root, code="import 'alfa'\n" + code)
    assert depcheck.check(project_root)[:2] == (Status.PASS, [])


def test_docusaurus_scope_needs_docusaurus(project_root):
    code = "import 'alfa'\nimport L from '@docusaurus/router'"
    _npm(project_root, code=code)
    assert depcheck.check(project_root)[0] == Status.FAIL
    _npm(project_root, deps_={"alfa": "^1.0.0", "@docusaurus/core": "^1.0.0"}, code=code)
    status, details, _ = depcheck.check(project_root)
    assert status == Status.PASS and "MISSING_DEPENDENCY" not in _codes(details)


@pytest.mark.parametrize("name,text", [
    ("vite.config.ts", "export default {resolve: {alias: {comp: '/src/c'}}}"),
    ("config/webpack.common.js", "module.exports = {resolve: {alias: {comp: 1}}}"),
    ("jest.config.js", "module.exports = {moduleNameMapper: {'^comp$': 'x'}}"),
    ("package.json", {"name": "app", "dependencies": {"alfa": "^1.0.0"},
                      "jest": {"moduleNameMapper": {"^comp$": "<rootDir>/c.js"}}})])
def test_undeclared_names_only_warn_with_aliases(project_root, name, text):
    _npm(project_root, code="import 'alfa'\nimport 'comp/x'", **{name: text})
    status, details, _ = depcheck.check(project_root)
    assert status == Status.PASS and _codes(details, "warning") == ["MISSING_DEPENDENCY"]


def test_an_alias_elsewhere_changes_nothing(project_root):
    _npm(project_root, code="import 'alfa'\nimport 'comp/x'", **{
        "vite.config.ts": "export default {plugins: []}",
        "altro/package.json": {"name": "altro"}, "altro/vite.config.ts": "export default {alias: {}}"})
    assert depcheck.check(project_root)[0] == Status.FAIL
