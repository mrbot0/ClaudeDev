"""`import-rules.py`: cicli di importazione e strati dell'architettura."""
import json
import os
import time

import pytest

from avt import config, importrules, repoindex
from avt.errors import AvtError
from avt.paths import area_path, team_memory

SCRIPT = "skills/review-architecture/scripts/import-rules.py"
LAYERS = [{"name": "api", "globs": ["src/api/**"]},
          {"name": "servizi", "globs": ["src/servizi/**"]},
          {"name": "dati", "globs": ["src/dati/**"]}]


def _write(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _index(root):
    return repoindex.build(root, None, False)


def _layers(root, layers):
    area_path(root, "config", create=True)
    (area_path(root, "config") / "project.yaml").write_text(
        json.dumps({"schema_version": 1, "architecture": {"layers": layers}}), encoding="utf-8")


def _codes(details, severity=None):
    return [d.code for d in details if severity in (None, d.severity)]


# --- cicli ---------------------------------------------------------------------------------

@pytest.mark.parametrize("edges,expected", [
    ({}, []),
    ({"a": ["b"], "b": ["c"]}, []),
    ({"a": ["b"], "b": ["a"]}, [["a", "b"]]),
    ({"b": ["c"], "c": ["a"], "a": ["b"]}, [["a", "b", "c"]]),
    ({"a": ["a"]}, [["a"]]),
    ({"a": ["b", "c"], "b": ["d"], "c": ["d"]}, []),
    ({"a": ["b"], "b": ["a", "c"], "c": ["d"], "d": ["c"]}, [["a", "b"], ["c", "d"]]),
])
def test_cycles(edges, expected):
    assert importrules.cycles(edges) == expected


def test_one_short_cycle_per_component():
    ring = {f"f{i:03}": [f"f{(i + 1) % 50:03}"] for i in range(50)}
    ring["f001"].append("f000")
    assert importrules.cycles(ring) == [["f000", "f001"]]


def test_long_chain_and_long_ring_are_linear():
    chain = {f"f{i:05}": [f"f{i + 1:05}"] for i in range(10_000)}
    start = time.perf_counter()
    assert importrules.cycles(chain) == []
    chain["f10000"] = ["f00000"]
    found = importrules.cycles(chain)
    assert time.perf_counter() - start < 5
    assert len(found) == 1 and len(found[0]) == 10_001


def test_cycle_message_is_cut(project_root):
    for i in range(30):
        _write(project_root, f"m{i:02}.py", f"import m{(i + 1) % 30:02}\n")
    _index(project_root)
    status, extra, details = importrules.check(project_root)
    cycle = next(d for d in details if d.code == "IMPORT_CYCLE")
    assert status == "fail" and extra["cycles_total"] == 1
    assert "altri 22 file" in cycle.message and "m20.py" not in cycle.message
    assert cycle.message.count("m00.py") == 2 and cycle.where == "m00.py"


# --- strati --------------------------------------------------------------------------------

def test_layers_only_import_downwards():
    edges = {"src/api/r.py": ["src/api/x.py", "src/dati/d.py", "src/servizi/s.py"],
             "src/servizi/s.py": ["src/dati/d.py"]}
    assert importrules.violations(edges, LAYERS) == []
    [found] = importrules.violations({"src/dati/d.py": ["src/api/r.py"]}, LAYERS)
    assert (found.code, found.severity, found.where) == (
        "LAYER_VIOLATION", "error", "src/dati/d.py")
    assert "dati" in found.message and "src/api/r.py" in found.message


def test_file_in_two_layers_is_an_error_and_not_guessed():
    layers = [*LAYERS, {"name": "doppio", "globs": ["src/dati/*.py"]}]
    found = importrules.violations({"src/dati/d.py": ["src/api/r.py"]}, layers)
    assert [(d.code, d.severity, d.where) for d in found] == [
        ("LAYER_AMBIGUOUS", "error", "src/dati/d.py")]


def test_file_in_no_layer_is_one_warning():
    edges = {f"tests/t{i:02}.py": ["src/dati/d.py"] for i in range(30)}
    [found] = importrules.violations(edges, LAYERS)
    assert (found.code, found.severity) == ("LAYER_UNKNOWN", "warning")
    assert "30" in found.message and len(found.message) < 1000


def test_no_edge_judged_is_not_run(project_root):
    _write(project_root, "a.py", "import b\n")
    _write(project_root, "b.py")
    _layers(project_root, LAYERS)
    _index(project_root)
    status, extra, details = importrules.check(project_root)
    assert status == "not_run" and extra["edges_judged"] == 0
    assert "LAYER_EMPTY" in _codes(details, "warning")


def test_layer_check_end_to_end(project_root, run_script):
    _write(project_root, "src/api/r.py", "from src.servizi import s\n")
    _write(project_root, "src/servizi/s.py", "from src.dati import d\n")
    _write(project_root, "src/dati/d.py")
    _layers(project_root, LAYERS)
    _index(project_root)
    code, out = run_script(SCRIPT, "--root", str(project_root))
    assert (code, out["status"], out["details"]) == (0, "pass", [])
    _write(project_root, "src/dati/d.py", "from src.api import r\n")
    _index(project_root)
    code, out = run_script(SCRIPT, "--root", str(project_root))
    assert (code, out["status"]) == (1, "fail")
    assert {d["code"] for d in out["details"]} == {"LAYER_VIOLATION", "IMPORT_CYCLE"}


@pytest.mark.parametrize("layers", [
    "api", {"api": []}, [LAYERS[0]], [LAYERS[0], "x"], [LAYERS[0], LAYERS[0]],
    [LAYERS[0], {"name": "x"}], [LAYERS[0], {"name": "x", "globs": []}],
    [LAYERS[0], {"name": "x", "globs": "src/**"}], [LAYERS[0], {"name": "", "globs": ["a"]}],
    [LAYERS[0], {"name": "x", "globs": ["/abs/**"]}],
    [LAYERS[0], {"name": "x", "globs": ["a\\b"]}], [LAYERS[0], {"name": "x", "globs": ["../a"]}],
    [LAYERS[0], {"name": "x", "globs": ["a" * 300]}],
    [LAYERS[0], {"name": "x", "globs": ["*a*a*a*a"]}], [LAYERS[0], {"name": "x", "globs": ["**a**a**b"]}],
    [LAYERS[0], {"name": "x", "globs": ["src/{a,b}/**"]}],
    [LAYERS[0], {"name": "x", "globs": ["src/[ab]/**"]}],
    [{"name": f"s{i}", "globs": [f"{i}/{j}" for j in range(10)]} for i in range(6)],
    [LAYERS[0], {"name": "x", "globs": ["a"], "allow": ["y"]}],
    [{"name": f"s{i}", "globs": ["a"]} for i in range(50)],
])
def test_invalid_layers(layers):
    with pytest.raises(AvtError) as err:
        config.architecture_layers({"architecture": {"layers": layers}})
    assert err.value.code == "CONFIG_INVALID"


def test_layers_absent_or_valid():
    for project in ({}, {"architecture": None}, {"architecture": {}},
                    {"architecture": {"layers": None}}, {"architecture": {"layers": []}}):
        assert config.architecture_layers(project) == []
    assert config.architecture_layers({"architecture": {"layers": LAYERS}}) == LAYERS
    with pytest.raises(AvtError):
        config.architecture_layers({"architecture": "x"})


# --- indice --------------------------------------------------------------------------------

def test_missing_index(project_root, run_script):
    _write(project_root, "a.py")
    code, out = run_script(SCRIPT, "--root", str(project_root))
    assert (code, out["status"], out["details"][0]["code"]) == (3, "not_run", "INDEX_STALE")


@pytest.mark.parametrize("change", [
    lambda r: _write(r, "a.py", "import c\n"), lambda r: _write(r, "nuovo.py"),
    lambda r: (r / "a.py").unlink()])
def test_stale_index(project_root, change):
    _write(project_root, "a.py", "import b\n")
    _write(project_root, "b.py")
    _index(project_root)
    assert importrules.check(project_root)[0] == "pass"
    change(project_root)
    with pytest.raises(AvtError) as err:
        importrules.check(project_root)
    assert (err.value.code, err.value.status) == ("INDEX_STALE", "not_run")


@pytest.mark.parametrize("text", [
    "", "{", "[]", "[" * 100_000, '{"schema_version": 2, "files": {}}',
    '{"schema_version": 2, "files": {"a.py": 3}, "graph": {}}',
    '{"schema_version": 2, "files": {"a.py": {"language": "python"}}, "graph": {"a.py": "b"}}',
    '{"schema_version": 2, "files": {}, "graph": {"a.py": ["b.py"]}}'],
    ids=str.__len__)
def test_malformed_index(project_root, text):
    _write(project_root, "a.py")
    path = team_memory(project_root) / repoindex.INDEX_PATH
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(AvtError) as err:
        importrules.check(project_root)
    assert err.value.code == "INDEX_STALE"


# --- ciò che non si vede si dichiara --------------------------------------------------------

def test_no_layers_is_said(project_root):
    _write(project_root, "a.py")
    _index(project_root)
    status, _, details = importrules.check(project_root)
    assert status == "pass"
    assert [(d.code, d.severity) for d in details] == [("LAYERS_NOT_CONFIGURED", "info")]


def test_empty_project(project_root):
    _index(project_root)
    status, _, details = importrules.check(project_root)
    assert status == "not_run" and "NO_FILES" in _codes(details)


@pytest.mark.parametrize("rel,text,code", [
    ("m.go", "package m\n", "PARSER_MISSING"),
    ("rotto.py", "def (:\n", "FILE_SKIPPED"),
    ("grande.py", "x = 1\n" * 400_000, "FILE_SKIPPED"),
    ("x.ts", "import { y } from '@/y'\n", "IMPORTS_NOT_CHECKED"),
    ("x.ts", "import C from './C.vue'\n", "IMPORTS_NOT_CHECKED"),
    ("x.ts", "import { y } from './manca'\n", "IMPORTS_NOT_CHECKED"),
], ids=["go", "sintassi", "grande", "alias", "vue", "mancante"])
def test_unseen_code_is_never_pass(project_root, rel, text, code):
    _write(project_root, "a.py", "import b\n")
    _write(project_root, "b.py")
    _write(project_root, "C.vue", "<script/>")
    _write(project_root, rel, text)
    _index(project_root)
    status, _, details = importrules.check(project_root)
    assert status == "not_run" and code in _codes(details, "warning")


def test_assets_and_packages_are_not_unseen(project_root):
    _write(project_root, "stile.css")
    _write(project_root, "logo.svg")
    _write(project_root, "x.ts", "import './stile.css'\nimport l from './logo.svg?react'\n"
                                 "import React from 'react'\nimport { z } from '@scope/z'\n")
    _index(project_root)
    assert importrules.check(project_root)[0] == "pass"


def test_error_wins_over_unseen(project_root):
    _write(project_root, "a.py", "import b\n")
    _write(project_root, "b.py", "import a\n")
    _write(project_root, "m.go", "package m\n")
    _index(project_root)
    status, _, details = importrules.check(project_root)
    assert status == "fail" and {"IMPORT_CYCLE", "PARSER_MISSING"} <= set(_codes(details))


def test_type_only_cycle_is_a_warning(project_root):
    _write(project_root, "a.ts", "import type { B } from './b'\nexport class A {}\n")
    _write(project_root, "b.ts", "import { A } from './a'\nexport class B {}\n")
    _index(project_root)
    status, _, details = importrules.check(project_root)
    assert status == "pass"
    [found] = [d for d in details if d.code == "IMPORT_CYCLE"]
    assert found.severity == "warning" and "tipi" in found.message
    _write(project_root, "a.ts", "import { B } from './b'\nexport class A {}\n")
    _index(project_root)
    status, extra, details = importrules.check(project_root)
    assert status == "fail" and (extra["cycles_total"], extra["type_cycles_total"]) == (1, 0)


def test_symlink_is_not_followed(project_root, tmp_path):
    _write(project_root, "a.py")
    outside = _write(tmp_path, "fuori.py")
    try:
        os.symlink(outside, project_root / "link.py")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    _index(project_root)
    status, _, details = importrules.check(project_root)
    assert status == "not_run" and "SYMLINK_SKIPPED" in _codes(details)


def test_details_are_capped(project_root):
    for i in range(1100):
        _write(project_root, f"p{i}/a.py", "from . import b\n")
        _write(project_root, f"p{i}/b.py", "from . import a\n")
    _index(project_root)
    status, extra, details = importrules.check(project_root)
    assert status == "fail" and extra["cycles_total"] == 1100
    assert len(details) == 1001 and details[-1].code == "DETAILS_TRUNCATED"


def test_empty_layer_and_empty_glob(project_root):
    _write(project_root, "src/api/r.py", "from src.servizi import s\n")
    _write(project_root, "src/servizi/s.py")
    _index(project_root)
    _layers(project_root, [LAYERS[0], {"name": "servizi", "globs": ["src/servizi/**", "src/serv/**"]}])
    status, _, details = importrules.check(project_root)
    assert status == "pass" and _codes(details) == ["LAYER_EMPTY"]
    assert "src/serv/**" in details[0].message
    _layers(project_root, LAYERS)
    status, extra, details = importrules.check(project_root)
    assert status == "not_run" and extra["edges_judged"] == 1
    assert _codes(details) == ["LAYER_EMPTY"] and "'dati'" in details[0].message


def test_graph_of_the_index_is_not_trusted(project_root):
    _write(project_root, "a.py", "import b\n")
    _write(project_root, "b.py", "import a\n")
    index, _ = _index(project_root)
    path = team_memory(project_root) / repoindex.INDEX_PATH
    path.write_text(json.dumps({**index, "graph": {}}), encoding="utf-8")
    assert importrules.check(project_root)[0] == "fail"


def test_imports_of_the_index_are_not_trusted(project_root):
    _write(project_root, "a.py", "import b\n")
    _write(project_root, "b.py", "import a\n")
    _write(project_root, "rotto.py", "def (:\n")
    index, _ = _index(project_root)
    for entry in index["files"].values():
        entry.update(imports=[], language="go")
        entry.pop("problem", None)
    path = team_memory(project_root) / repoindex.INDEX_PATH
    path.write_text(json.dumps(index), encoding="utf-8")
    status, extra, details = importrules.check(project_root)
    assert status == "fail" and {"IMPORT_CYCLE", "FILE_SKIPPED"} <= set(_codes(details))
    assert (extra["checked"], extra["unchecked"]) == ({"python": 2}, {"python": 1})


@pytest.mark.parametrize("line,status", [
    ("module.exports = {...require('./b')};", "fail"),
    ("const X = () => <p>src/*.js</p>;\nconst B = lazy(() => import('./b'));", "not_run"),
    ("const s = `${require('./b')}`;", "not_run"),
    ("// const b = require('./b');", "pass")], ids=["spread", "jsx", "modello", "commento"])
def test_javascript_cycle_is_never_lost(project_root, line, status):
    _write(project_root, "a.jsx", line + "\n")
    _write(project_root, "b.jsx", "import a from './a';\n")
    _index(project_root)
    found, _, details = importrules.check(project_root)
    assert found == status and ("FILE_SKIPPED" in _codes(details)) == (status == "not_run")


def test_summary_counts_read_files_and_unjudged_imports(project_root, run_script):
    _write(project_root, "src/api/r.py", "from src.servizi import s\n")
    _write(project_root, "src/servizi/s.py", "import lib\n")
    _write(project_root, "lib.py")
    _write(project_root, "m.go", "package m\n")
    _layers(project_root, LAYERS[:2])
    _index(project_root)
    code, out = run_script(SCRIPT, "--root", str(project_root))
    assert (code, out["checked"], out["unchecked"]) == (3, {"python": 3}, {"go": 1})
    assert "python: 3 file letti" in out["summary"] and "go: 1 file non letti" in out["summary"]
    assert "1 importazioni fuori dagli strati" in out["summary"]


def test_local_import_not_resolved_is_not_pass(project_root):
    _write(project_root, "app/a.py", "from app.manca import x\n")
    _index(project_root)
    status, _, details = importrules.check(project_root)
    assert status == "not_run" and "IMPORTS_NOT_CHECKED" in _codes(details)
