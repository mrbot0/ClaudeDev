"""`module-order.py`: ordine di porting dal grafo degli import."""
import os
import time

import pytest

from avt import portorder, repoindex
from avt.errors import AvtError

SCRIPT = "skills/porting-plan/scripts/module-order.py"


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def _order(root, files, path="old"):
    _write(root, files)
    repoindex.build(root, None, False)
    return portorder.order(root, path)


def _levels(extra):
    return [[group["modules"] for group in level] for level in extra["levels"]]


def _codes(details):
    return [d.code for d in details]


def test_dependencies_come_first(project_root):
    status, extra, details = _order(project_root, {
        "old/app.py": "import orders\nimport util\n", "old/orders.py": "from util import x\n",
        "old/util.py": "import json\nx = 1\n", "old/alone.py": ""})
    assert (status, details) == ("pass", [])
    assert _levels(extra) == [[["old/alone.py"], ["old/util.py"]], [["old/orders.py"]], [["old/app.py"]]]


def test_cycle_of_three_is_one_group(project_root):
    status, extra, details = _order(project_root, {
        "old/a.py": "import b\n", "old/b.py": "import c\n", "old/c.py": "import a\nimport base\n",
        "old/base.py": "", "old/main.py": "import b\n"})
    assert status == "pass"
    assert _levels(extra) == [[["old/base.py"]], [["old/a.py", "old/b.py", "old/c.py"]], [["old/main.py"]]]
    assert [g["cycle"] for level in extra["levels"] for g in level] == [False, True, False]
    assert _codes(details) == ["IMPORT_CYCLE"] and details[0].severity == "warning"


def test_unresolved_import_is_counted_and_never_pass(project_root):
    status, extra, details = _order(project_root, {
        "old/a.js": "import x from './missing'\nimport y from './gone'\nimport './style.css'\n",
        "old/style.css": ""})
    assert status == "not_run" and extra["unresolved"] == 2
    assert _codes(details) == ["IMPORTS_NOT_CHECKED"] and "2 import" in details[0].message
    assert _levels(extra) == [[["old/a.js"]]]


@pytest.mark.parametrize("name", ["old/m.go", "old/PAGHE.CBL", "old/Modulo.bas", "old/App.vue"])
def test_other_language_is_listed_and_not_run(project_root, name):
    status, extra, details = _order(project_root, {"old/a.py": "", name: "x\n"})
    assert status == "not_run" and extra["unread"] == [name]
    assert _codes(details) == ["PARSER_MISSING"]
    assert _levels(extra) == [[["old/a.py"]]]


def test_script_without_suffix_is_code_but_a_readme_is_not(project_root):
    files = {"old/a.py": "", "old/README.md": "x", "old/LICENSE": "x", "old/.gitignore": "x", "old/py.typed": "",
             "old/logo.bin": "a\0b", "old/dati.csv": "x"}
    assert _order(project_root, files)[0] == "pass"
    status, extra, _ = _order(project_root, {"old/run": "#!/bin/sh\n"})
    assert status == "not_run" and extra["unread"] == ["old/run"]


def test_only_other_languages(project_root):
    status, extra, details = _order(project_root, {"old/m.cbl": "x"})
    assert status == "not_run" and extra["levels"] == []
    assert set(_codes(details)) == {"NO_FILES", "PARSER_MISSING"}


def test_syntax_error_is_not_run(project_root):
    status, extra, details = _order(project_root, {"old/a.py": "print 'x'\n", "old/b.py": ""})
    assert status == "not_run" and extra["unread"] == ["old/a.py"]
    assert _codes(details) == ["FILE_SKIPPED"]


def test_dependency_through_another_folder_keeps_the_order(project_root):
    status, extra, details = _order(project_root, {
        "old/a.js": "import '../lib/x.js'\n", "lib/x.js": "import '../old/b.js'\n", "old/b.js": "",
        "other/z.py": "import nothing\n"})
    assert status == "pass" and _levels(extra) == [[["old/b.js"]], [["old/a.js"]]]
    assert _codes(details) == ["DEPENDENCY_OUTSIDE"] and "lib/x.js" in details[0].message


def test_cycle_that_closes_outside_is_declared(project_root):
    _, extra, _ = _order(project_root, {
        "old/a.js": "import '../lib/x.js'\n", "lib/x.js": "import '../old/a.js'\n"})
    assert extra["levels"] == [[{"modules": ["old/a.js"], "cycle": True, "outside": ["lib/x.js"]}]]


def test_excluded_folder_is_declared(project_root):
    status, _, details = _order(project_root, {"old/a.py": "", "old/build/b.py": ""})
    assert status == "not_run" and _codes(details) == ["FILE_SKIPPED"]
    assert details[0].where == "old/build"


def test_stale_or_missing_index(project_root):
    _write(project_root, {"old/a.py": ""})
    for _ in range(2):
        with pytest.raises(AvtError) as err:
            portorder.order(project_root, "old")
        assert (err.value.code, err.value.status) == ("INDEX_STALE", "not_run")
        repoindex.build(project_root, None, False)
        _write(project_root, {"old/a.py": "x = 1\n"})


@pytest.mark.parametrize("path,code", [("../fuori", "INPUT_OUTSIDE_ROOT"), ("niente", "INPUT_NOT_FOUND"),
                                       ("old/a.py", "INPUT_NOT_FOUND")])
def test_bad_path(project_root, path, code):
    with pytest.raises(AvtError) as err:
        _order(project_root, {"old/a.py": ""}, path)
    assert err.value.code == code


def test_link_inside_the_folder_is_not_run(project_root):
    _write(project_root, {"old/a.py": "", "lib/b.py": ""})
    try:
        os.symlink(project_root / "lib", project_root / "old/lib", target_is_directory=True)
    except OSError:
        pytest.skip("collegamenti non permessi")
    status, _, details = _order(project_root, {})
    assert status == "not_run" and "SYMLINK_SKIPPED" in _codes(details)


def test_root_itself(project_root):
    assert _levels(_order(project_root, {"a.py": ""}, ".")[1]) == [[["a.py"]]]


def test_long_chain_is_linear():
    graph = {f"f{i:05}": [f"f{i + 1:05}"] for i in range(20_000)}
    start = time.perf_counter()
    levels = portorder.levels(graph, {*graph, "f20000"})
    assert time.perf_counter() - start < 5
    assert len(levels) == 20_001 and levels[0][0]["modules"] == ["f20000"]


def test_script(project_root, run_script):
    _order(project_root, {"old/a.py": "import b\n", "old/b.py": ""})
    code, out = run_script(SCRIPT, "--path", "old")
    assert code == 0 and out["files"] == 2 and "2 livelli" in out["summary"]


def test_unreadable_dependency_outside_is_not_run(project_root):
    status, _, details = _order(project_root, {"old/a.py": "import x\n", "x.py": "print 'x'\n"})
    assert status == "not_run" and "FILE_SKIPPED" in _codes(details)


# --- casi della revisione ------------------------------------------------------------------

@pytest.mark.parametrize("statement", ["import queue\n", "from queue import Order\n", "import queue as q\n"])
def test_local_module_with_a_standard_name(project_root, statement):
    status, extra, details = _order(project_root, {
        "old/aaa.py": statement, "old/sub/bbb.py": statement, "old/queue.py": "class Order: pass\n",
        "other/x.py": "import queue\n"})
    assert status == "pass"
    assert _levels(extra) == [[["old/queue.py"]], [["old/aaa.py"], ["old/sub/bbb.py"]]]
    assert [d.severity for d in details] == ["info"] and "queue" in details[0].message


def test_standard_name_defined_at_the_root_too(project_root):
    _, extra, _ = _order(project_root, {
        "queue.py": "", "old/a.py": "import queue\nimport calendar\n", "old/queue.py": "",
        "old/calendar/__init__.py": "import calendar\n"})
    assert _levels(extra) == [[["old/calendar/__init__.py"], ["old/queue.py"]], [["old/a.py"]]]


@pytest.mark.parametrize("name", ["z.coffee", "z.kts", "z.ml", "z.pyi", "z.sconosciuto"])
def test_any_other_text_is_declared(project_root, name):
    status, extra, details = _order(project_root, {"old/a.js": "1\n", f"old/{name}": "x\n"})
    assert status == "not_run" and extra["unread"] == [f"old/{name}"] and _codes(details) == ["PARSER_MISSING"]


@pytest.mark.parametrize("path,name", [("build/gen.py", "build.gen"), ("old/fast.pyx", "fast"), ("old/dist/x.py", "dist.x")])
def test_import_of_a_module_that_the_index_does_not_have(project_root, path, name):
    status, extra, details = _order(project_root, {"old/a.py": f"from {name} import x\nimport requests\n", path: "x = 1\n"})
    assert status == "not_run" and extra["unresolved"] == 1 and "IMPORTS_NOT_CHECKED" in _codes(details)


@pytest.mark.parametrize("name", ["Makefile", "Dockerfile.dev", "Jenkinsfile", "z.html", "requirements.in", "z.j2", "z.ejs",
                                  "z.hbs"])
def test_build_files_and_templates_are_listed_without_stopping(project_root, name):
    status, extra, details = _order(project_root, {"old/a.js": "1\n", f"old/{name}": "x\n"})
    assert status == "pass" and extra["unread"] == [f"old/{name}"]
    assert _codes(details) == ["FILE_SKIPPED"] and name in details[0].message
