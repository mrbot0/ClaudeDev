import json
import os
import time
from pathlib import Path

import pytest

from avt import repoindex, sources
from avt.errors import AvtError
from avt.paths import team_memory

SCRIPT = "skills/context-pack/scripts/repo-index.py"


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _codes(details):
    return [d.code for d in details]


@pytest.fixture
def py_project(project_root):
    _write(project_root, "pkg/a.py", "from pkg import b\n\n\ndef f(): ...\n\n\nclass K: ...\n")
    _write(project_root, "pkg/b.py", "VALUE = 1\n")
    return project_root


def test_python_symbols_and_graph(py_project):
    index, details = repoindex.build(py_project, None, False)
    assert index["files"]["pkg/a.py"]["symbols"] == ["f", "K"]
    assert index["files"]["pkg/a.py"]["language"] == "python"
    assert index["files"]["pkg/a.py"]["sha256"] == sources.sha256_file(py_project / "pkg/a.py")
    assert index["graph"]["pkg/a.py"] == ["pkg/b.py"]
    assert index["schema_version"] == 2 and index["built"].startswith("2026-10-17T10:00:00")
    assert details == []
    assert repoindex.load(py_project) == index
    path = team_memory(py_project) / repoindex.INDEX_PATH
    assert json.loads(path.read_text(encoding="utf-8")) == index


def test_python_relative_and_package_imports(project_root):
    _write(project_root, "src/app/__init__.py", "")
    _write(project_root, "src/app/core.py", "from . import util\nfrom .util import helper\n"
                                            "import app.models\n")
    _write(project_root, "src/app/util.py", "def helper(): ...\n")
    _write(project_root, "src/app/models.py", "import os\n")
    index, _ = repoindex.build(project_root, None, False)
    assert index["graph"]["src/app/core.py"] == ["src/app/models.py", "src/app/util.py"]


def test_typescript_regex(project_root):
    _write(project_root, "src/x.ts",
           "import { y } from './y'\nconst z = require('./z.js')\nexport function load() {}\n"
           "export const K = 1;\nexport class Box {}\nimport fs from 'fs'\n")
    _write(project_root, "src/y.ts", "export const y = 1\n")
    _write(project_root, "src/z.js", "module.exports = 1\n")
    index, details = repoindex.build(project_root, None, False)
    entry = index["files"]["src/x.ts"]
    assert entry["language"] == "typescript"
    assert entry["symbols"] == ["load", "K", "Box"]
    assert "./y" in entry["imports"] and "fs" in entry["imports"]
    assert index["graph"]["src/x.ts"] == ["src/y.ts", "src/z.js"]
    assert details == []


def test_typescript_index_and_multiline_import(project_root):
    _write(project_root, "app/main.tsx", "import {\n  a,\n  b,\n} from '../lib'\n")
    _write(project_root, "lib/index.ts", "export const a = 1\n")
    index, _ = repoindex.build(project_root, None, False)
    assert index["graph"]["app/main.tsx"] == ["lib/index.ts"]


def test_other_language_parser_missing(project_root):
    _write(project_root, "main.go", "package main\n\nfunc main() {}\n")
    _write(project_root, "util.go", "package main\n")
    index, details = repoindex.build(project_root, None, False)
    assert index["files"]["main.go"]["symbols"] == []
    assert index["files"]["main.go"]["language"] == "go"
    assert _codes(details) == ["PARSER_MISSING"]
    assert "go" in details[0].message and details[0].severity == "warning"


def test_syntax_error(project_root):
    _write(project_root, "bad.py", "def (:\n    pass\n")
    _write(project_root, "ok.py", "def good(): ...\n")
    index, details = repoindex.build(project_root, None, False)
    assert index["files"]["bad.py"]["symbols"] == []
    assert index["files"]["ok.py"]["symbols"] == ["good"]
    assert _codes(details) == ["PARSE_ERROR"] and details[0].where == "bad.py"
    assert repoindex.load(project_root) is not None


def test_null_bytes_and_non_utf8(project_root):
    (project_root / "nul.py").write_bytes(b"x = 1\x00\n")
    (project_root / "latin.py").write_bytes("def caf\xe9(): ...\n".encode("latin-1"))
    index, _ = repoindex.build(project_root, None, False)
    assert set(index["files"]) == {"nul.py", "latin.py"}


def test_excluded_and_incremental(project_root):
    _write(project_root, "node_modules/lib/x.js", "export function hidden() {}\n")
    _write(project_root, ".team-memory/y.py", "def hidden(): ...\n")
    _write(project_root, "pkg/__pycache__/z.py", "def hidden(): ...\n")
    _write(project_root, "a.py", "def a(): ...\n")
    _write(project_root, "b.py", "def b(): ...\n")
    _write(project_root, "c.py", "def c(): ...\n")
    index, _ = repoindex.build(project_root, None, False)
    assert sorted(index["files"]) == ["a.py", "b.py", "c.py"]
    old = index["files"]
    _write(project_root, "b.py", "def b(): ...\n\n\ndef b2(): ...\n")
    (project_root / "c.py").unlink()
    index2, _ = repoindex.build(project_root, None, True)
    assert sorted(index2["files"]) == ["a.py", "b.py"]
    assert index2["files"]["a.py"] == old["a.py"]
    assert index2["files"]["b.py"]["sha256"] != old["b.py"]["sha256"]
    assert index2["files"]["b.py"]["symbols"] == ["b", "b2"]


def test_incremental_reuses_unchanged_entries(project_root, monkeypatch):
    _write(project_root, "a.py", "def a(): ...\n")
    _write(project_root, "b.py", "def b(): ...\n")
    repoindex.build(project_root, None, False)
    _write(project_root, "b.py", "def b2(): ...\n")
    parsed = []
    original = repoindex.analyse

    def spy(path, label, language):
        parsed.append(label)
        return original(path, label, language)

    monkeypatch.setattr(repoindex, "analyse", spy)
    repoindex.build(project_root, None, True)
    assert parsed == ["b.py"]


def test_paths_restrict_and_incremental_keeps_the_rest(project_root):
    _write(project_root, "one/a.py", "def a(): ...\n")
    _write(project_root, "two/b.py", "def b(): ...\n")
    index, _ = repoindex.build(project_root, ["one"], False)
    assert sorted(index["files"]) == ["one/a.py"]
    index, _ = repoindex.build(project_root, ["two"], True)
    assert sorted(index["files"]) == ["one/a.py", "two/b.py"]
    (project_root / "two/b.py").unlink()
    index, _ = repoindex.build(project_root, ["two"], True)
    assert sorted(index["files"]) == ["one/a.py"]


def test_neighbours(py_project):
    index, _ = repoindex.build(py_project, None, False)
    assert repoindex.neighbours(index, ["pkg/b.py"]) == ["pkg/a.py", "pkg/b.py"]
    assert repoindex.neighbours(index, ["pkg/a.py"]) == ["pkg/a.py", "pkg/b.py"]
    assert repoindex.neighbours(index, ["nuovo.py"]) == ["nuovo.py"]


def test_load_missing_or_unreadable(project_root):
    assert repoindex.load(project_root) is None
    path = team_memory(project_root) / repoindex.INDEX_PATH
    path.parent.mkdir(parents=True)
    path.write_text("{non json", encoding="utf-8")
    assert repoindex.load(project_root) is None


def test_large_file_only_listed(project_root, monkeypatch):
    monkeypatch.setattr(repoindex, "MAX_ANALYSED_BYTES", 100)
    _write(project_root, "big.py", "def big(): ...\n" + "# riga\n" * 50)
    index, details = repoindex.build(project_root, None, False)
    assert index["files"]["big.py"]["symbols"] == []
    assert _codes(details) == ["FILE_TOO_LARGE"] and details[0].where == "big.py"
    assert len(index["files"]["big.py"]["sha256"]) == 64


def test_links_not_followed(project_root, tmp_path):
    outside = tmp_path / "fuori"
    outside.mkdir()
    (outside / "ext.py").write_text("def ext(): ...\n", encoding="utf-8")
    _write(project_root, "a.py", "def a(): ...\n")
    try:
        os.symlink(outside, project_root / "ln", target_is_directory=True)
        os.symlink(outside / "ext.py", project_root / "lnf.py")
    except (OSError, NotImplementedError):
        pytest.skip("collegamenti simbolici non disponibili")
    index, details = repoindex.build(project_root, None, False)
    assert sorted(index["files"]) == ["a.py"]
    assert "SYMLINK_SKIPPED" in _codes(details)


def test_link_directory_skipped_deterministically(project_root, monkeypatch):
    _write(project_root, "a.py", "def a(): ...\n")
    _write(project_root, "linked/b.py", "def b(): ...\n")
    original = repoindex.is_link
    monkeypatch.setattr(repoindex, "is_link", lambda p: p.name == "linked" or original(p))
    index, details = repoindex.build(project_root, None, False)
    assert sorted(index["files"]) == ["a.py"]
    skipped = [d for d in details if d.code == "SYMLINK_SKIPPED"]
    assert [d.where for d in skipped] == ["linked"]


def test_unreadable_file_is_skipped(project_root, monkeypatch):
    _write(project_root, "a.py", "def a(): ...\n")
    _write(project_root, "locked.py", "def locked(): ...\n")
    original = sources.sha256_file

    def flaky(path):
        if Path(path).name == "locked.py":
            raise PermissionError(13, "Permission denied")
        return original(path)

    monkeypatch.setattr(sources, "sha256_file", flaky)
    index, details = repoindex.build(project_root, None, False)
    assert sorted(index["files"]) == ["a.py"]
    assert [(d.code, d.where) for d in details] == [("FILE_UNREADABLE", "locked.py")]
    assert repoindex.load(project_root) is not None


def test_path_outside_root(project_root):
    with pytest.raises(AvtError) as err:
        repoindex.build(project_root, [".."], False)
    assert err.value.code == "PATH_OUTSIDE_ROOT" and err.value.status == "fail"
    with pytest.raises(AvtError) as err:
        repoindex.build(project_root, ["manca"], False)
    assert err.value.code == "PATH_NOT_FOUND"


def test_commit_is_null_without_git(project_root, monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(repoindex.subprocess, "run", no_git)
    index, _ = repoindex.build(project_root, None, False)
    assert index["commit"] is None


def test_commit_from_git(project_root):
    import shutil
    import subprocess
    if shutil.which("git") is None:
        pytest.skip("git assente")
    git = ["git", "-C", str(project_root)]
    subprocess.run([*git, "init", "-q"], check=True)
    _write(project_root, "a.py", "x = 1\n")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                   check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()
    index, _ = repoindex.build(project_root, None, False)
    assert index["commit"] == head


def test_stress_many_files_big_file_and_long_lines(project_root):
    for i in range(2000):
        _write(project_root, f"m{i % 50}/f{i}.py", f"def f{i}(): ...\n")
    _write(project_root, "big.py", "# x\n" * 1_300_000)  # oltre 5 MB
    _write(project_root, "long.ts", "import " * 200_000 + "\n" + "export " + " " * 500_000 + "\n")
    _write(project_root, "deep.py", "x = " + "(" * 5000 + "1" + ")" * 5000 + "\n")
    _write(project_root, "bad.py", "def (:\n")
    start = time.perf_counter()
    index, details = repoindex.build(project_root, None, False)
    assert time.perf_counter() - start < 60
    assert len(index["files"]) == 2004
    assert "FILE_TOO_LARGE" in _codes(details) and "PARSE_ERROR" in _codes(details)
    assert index["files"]["big.py"]["symbols"] == []


def test_cli_build(project_root, run_script):
    _write(project_root, "a.py", "def a(): ...\n")
    _write(project_root, "main.go", "package main\n")
    code, out = run_script(SCRIPT, "--root", str(project_root), "build")
    assert code == 0 and out["status"] == "pass"
    assert out["files"] == 2 and out["symbols"] == 1
    assert out["languages"] == {"go": 1, "python": 1}
    assert out["details"][0]["code"] == "PARSER_MISSING"
    assert (team_memory(project_root) / "contesto" / "indice-codice.json").is_file()
    code, out = run_script(SCRIPT, "--root", str(project_root), "build", "--paths", "a.py",
                           "--incremental")
    assert code == 0 and out["files"] == 2


def test_cli_outside_root(project_root, run_script):
    code, out = run_script(SCRIPT, "--root", str(project_root), "build", "--paths", "..")
    assert code == 1
    assert out["status"] == "fail" and out["details"][0]["code"] == "PATH_OUTSIDE_ROOT"


def _graph(root, files):
    for rel, text in files.items():
        _write(root, rel, text)
    return repoindex.build(root, None, False)[0]["graph"]


def _lost(root, files):
    for rel, text in files.items():
        _write(root, rel, text)
    index = repoindex.build(root, None, False)[0]
    details = []
    names = repoindex.js_aliases(root, index["files"], details)
    return repoindex.link(index["files"], names).lost, details


def test_absolute_imports_without_init(project_root):
    graph = _graph(project_root, {
        "backend/app/api/r.py": "from app.dati.d import q\n",
        "backend/app/dati/d.py": "from app.api.r import r\n",
        "tests/test_r.py": "from app.api import r\n"})
    assert graph == {"backend/app/api/r.py": ["backend/app/dati/d.py"],
                     "backend/app/dati/d.py": ["backend/app/api/r.py"],
                     "tests/test_r.py": ["backend/app/api/r.py"]}


def test_monorepo_uses_the_package_of_the_importer(project_root):
    files = {f"services/{s}/app/__init__.py": "" for s in "ab"}
    files |= {f"services/{s}/app/x.py": "" for s in "ab"}
    files |= {f"services/{s}/app/m.py": "from app.x import f\n" for s in "ab"}
    lost, _ = _lost(project_root, {**files, "tests/t.py": "from app.x import f\n"})
    assert lost == [("tests/t.py", "app.x.f")]  # due candidati, nessuno piu vicino
    graph = repoindex.load(project_root)["graph"]
    assert graph == {f"services/{s}/app/m.py": [f"services/{s}/app/x.py"] for s in "ab"}


def test_missing_module_is_not_taken_from_another_service(project_root):
    lost, _ = _lost(project_root, {
        "services/a/app/gone.py": "", "services/b/app/m.py": "from app.gone import f\n"})
    assert lost == [("services/b/app/m.py", "app.gone.f")]
    assert repoindex.load(project_root)["graph"] == {}


def test_third_party_named_like_an_inner_folder_is_not_local(project_root):
    lost, _ = _lost(project_root, {
        "app/__init__.py": "", "app/redis/__init__.py": "", "app/redis/c.py": "import redis\n",
        "app/m.py": "import redis\nimport os.path\nimport httpx\n"})
    assert lost == []


def test_standard_library_wins_except_at_the_root_or_for_a_submodule(project_root):
    graph = _graph(project_root, {
        "src/core/types.py": "from src.core.model import M\n", "src/core/model.py": "import types\n",
        "calendar.py": "", "a.py": "import calendar\n",
        "src/queue/tasks.py": "", "src/b.py": "from queue import tasks\n"})
    assert graph == {"src/core/types.py": ["src/core/model.py"], "a.py": ["calendar.py"],
                     "src/b.py": ["src/queue/tasks.py"]}


@pytest.mark.parametrize("text,targets", [
    ("import {\n  b, // il valore\n  c /* 'x' */,\n} from './b'\n", ["b.ts"]),
    ("// import { b } from './b'\n", []),
    ("/** esempio: import { b } from './b' */\n", []),
    ("const s = \"import b from './b'\"\n", []),
    ("const s = `import b from './b'`\n", []),
    ("const r = /['\"`/*]/\nimport './b'\n", ["b.ts"]),
    ("const u = 'http://x'; import './b'\n", ["b.ts"]),
    ("import(/* webpackChunkName: 'b' */ './b')\n", ["b.ts"]),
    ("import(`./b`)\n", ["b.ts"]),
    ("import(`./${x}`)\n", []),
    ("import {" + "nome_lungo, " * 200 + "} from './b'\n", ["b.ts"]),
    ("export * from './b'\nconst c = require('./b')\n", ["b.ts"]),
    ("import t from './types'\nimport m from './m.mjs'\nimport i from '.'\n",
     ["index.ts", "m.mts", "types.d.ts"]),
], ids=range(13))
def test_js_imports(project_root, text, targets):
    graph = _graph(project_root, {"a.ts": text, "b.ts": "", "types.d.ts": "", "m.mts": "",
                                  "index.ts": ""})
    assert graph.get("a.ts", []) == targets


def test_unclosed_template_is_declared(project_root):
    _write(project_root, "a.ts", "const x = `aperto\nimport './b'\n")
    index, details = repoindex.build(project_root, None, False)
    assert _codes(details) == ["PARSE_ERROR"] and index["files"]["a.ts"]["problem"]


@pytest.mark.parametrize("config,spec", [
    ({"tsconfig.json": '{// nota\n"compilerOptions": {"paths": {"@app/*": ["src/*"],}}}'}, "@app/b"),
    ({"web/jsconfig.json": '{"compilerOptions": {"paths": {"shared": ["./s"]}}}'}, "shared"),
    ({"tsconfig.base.json": '{"compilerOptions": {"baseUrl": "src"}}'}, "components/b"),
    ({"packages/core/package.json": '{"name": "@org/core"}'}, "@org/core/x"),
])
def test_js_aliases_are_lost(project_root, config, spec):
    lost, details = _lost(project_root, {
        **config, "src/components/b.ts": "",
        "src/a.ts": f"import x from '{spec}'\nimport r from 'react'\nimport z from '@org/cor'\n"})
    assert lost == [("src/a.ts", spec)] and details == []


@pytest.mark.parametrize("text", ["{", "[]", '{"compilerOptions": 3}', "[" * 100_000,
                                  '{"compilerOptions": {"paths": ["x"]}}'], ids=range(5))
def test_unreadable_js_configuration_is_declared(project_root, text):
    lost, details = _lost(project_root, {"tsconfig.json": text, "a.ts": ""})
    assert lost == [] and [(d.code, d.where) for d in details] == [("FILE_SKIPPED", "tsconfig.json")]


def test_type_only_edges(project_root):
    _write(project_root, "p/a.py", "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
                                   "    from p.b import B\nelse:\n    from p.c import C\n")
    _write(project_root, "p/b.py", "")
    _write(project_root, "p/c.py", "")
    _write(project_root, "a.ts", "import type { B } from './b'\nimport { type C } from './c'\n"
                                 "export type X = 1\nimport './d'\nimport type from './e'\n")
    for name in "bcde":
        _write(project_root, f"{name}.ts", "")
    index, _ = repoindex.build(project_root, None, False)
    assert repoindex.link(index["files"]).type_only == {("p/a.py", "p/b.py"), ("a.ts", "b.ts")}


def test_generated_folders_are_excluded(project_root):
    _write(project_root, "a.ts", "")
    _write(project_root, ".next/server/x.js", "require('./manca')\n")
    assert list(repoindex.build(project_root, None, False)[0]["files"]) == ["a.ts"]


def test_old_schema_is_not_reused(project_root):
    _write(project_root, "a.py", "import os\n")
    index, _ = repoindex.build(project_root, None, False)
    index["schema_version"] = 1
    index["files"]["a.py"]["imports"] = []
    (team_memory(project_root) / repoindex.INDEX_PATH).write_text(json.dumps(index), encoding="utf-8")
    assert repoindex.build(project_root, None, True)[0]["files"]["a.py"]["imports"] == ["os"]


@pytest.mark.parametrize("text", [
    "module.exports = {\n  ...require('./b'),\n}\n", "const x = {...require('./b')}\n",
    "const x = [...require('./b')]\n"], ids=range(3))
def test_spread_require_is_an_import(text):
    assert repoindex.analyse_js(text)[1::2] == (["./b"], None)


CONFUSED = {
    "testo jsx con /*": "const X = () => <p>src/*.js</p>;\nconst L = lazy(() => import('./b'));\n",
    "testo jsx con //": "const X = () => <a>http://x</a>; import('./b');\n",
    "testo jsx con // staccato": "const X = () => <p>a // b</p>; import('./b');\n",
    "testo jsx con backtick": "const X = () => <p>usa ` qui</p>;\nconst b = require('./b');\n"
                              "const Y = () => <p>altro ` qui</p>;\n",
    "backtick, poi modelli veri": "const X = () => <p>usa ` qui</p>;\nconst s = `x: `;\nimport('./b');\n"
                                  "const t = `y`;\n",
    "testo jsx con apostrofo": "const X = () => <p>Don't</p>; const b = require('./b');\n",
    "apostrofo e altre stringhe": "const X = () => <p>Don't</p>; f('', require(\"./b\"), '');\n",
    "apostrofo e virgolette": "const X = () => <p>Don't</p>; const b = require(\"./b\");\n",
    "regex dopo )": "if (x) /`/.test(y);\nconst b = require('./b');\nconst c = /`/;\n",
    "regex dopo ), apice": "if (x) /'/.test(y); require(\"./b\"); f('');\n",
    "regex dopo }": "function f() {}\n/[/*]/.test(x);\nrequire('./b');\n",
    "dentro ${}": "const s = `a ${require('./b')} c`;\n",
    "commento webpack nascosto": "const X = <p>src/*.js</p>;\nimport(/* webpackChunkName: \"b\" */ './b');\n",
    "modello non chiuso": "const s = `aperto\nrequire('./b');\n",
    "import di tipi piu uno nascosto": "import type { B } from './b';\nconst X = <p>/*.js</p>;\n"
                                       "require('./b');\n",
}


@pytest.mark.parametrize("text", CONFUSED.values(), ids=CONFUSED)
def test_hidden_javascript_import_is_declared(text):
    imports, types, problem = repoindex.analyse_js(text)[1:]
    assert problem and "./b" in imports and "./b" not in types  # gli incerti servono a deps-check


def test_uncertain_import_is_never_an_edge(project_root):
    text = "import './c';\nf(); /* import('./b') */\nimport './d';\n"
    graph = _graph(project_root, {"a.js": text, "b.js": "", "c.js": "", "d.js": ""})
    assert graph == {"a.js": ["c.js", "d.js"]}
    assert repoindex.load(project_root)["files"]["a.js"]["problem"]
    # dopo un backtick fuori posto il testo di un modello puo sembrare codice
    text = "import './c';\nconst X = <p>un ` solo</p>;\nconst s = `\nimport './d';\n`;\nrequire('./b');\n"
    graph = _graph(project_root, {"a.js": text})
    assert graph == {"a.js": ["c.js"]}


@pytest.mark.parametrize("text", [
    "// import('./b')\n", "  // const b = require('./b')\n", "f(); // import('./b')\n",
    "/* import('./b')\n import x from './b' */\n", "/**\n * import x from './b'\n */\nf();\n",
    "const X = () => <div>{/* <B a={import('./b')} /> */}</div>;\n",
    "const s = \"import b from './b'\", t = 'require(\"./b\")';\n", "f(`require('./b')`);\n",
    "const s = `\nimport x from './b'\n`;\n", "const X = <p title=\"import b from './b'\">Don't</p>;\n",
    "foo?.require('./b');\n", "Array.from('./b');\n",
    "const X = () => <p>usa ` qui</p>;\n// import('./b')\n",
    "const s = 'letto from ' + a + ', ' + b;\n",
], ids=range(14))
def test_plain_comments_and_strings_do_not_make_a_file_uncertain(text):
    assert repoindex.analyse_js(text)[1:] == ([], [], None)


def test_same_module_name_in_many_folders_is_linear():
    python = {"language": "python"}
    files = {f"m{i}/utils.py": {**python, "imports": []} for i in range(4000)}
    files |= {f"m{i}/main.py": {**python, "imports": ["utils", "utils.a"]} for i in range(4000)}
    files |= {f"t/{i}/__init__.py": {**python, "imports": ["utils", "utils.a"]} for i in range(4000)}
    start = time.perf_counter()
    links = repoindex.link(files)
    assert time.perf_counter() - start < 2
    assert links.graph == {f"m{i}/main.py": [f"m{i}/utils.py"] for i in range(4000)}
    assert len(links.lost) == 8000  # da `t` i candidati sono tutti


@pytest.mark.parametrize("text", [
    "import('./b') " * 40_000, "f(''); " * 80_000 + "/*import('./b')", "import" + " " * 400_000,
    "`${import('./b')}`" * 30_000, "import(/*" * 60_000,
    "'' " * 300_000 + "\n`${import('./b')}`"], ids=range(6))
def test_uncertain_imports_have_linear_cost(text):
    start = time.perf_counter()
    repoindex.analyse_js(text)
    assert time.perf_counter() - start < 3
