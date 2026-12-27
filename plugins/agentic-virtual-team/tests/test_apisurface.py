"""`api-surface-diff.py`: firme Python e contratti OpenAPI, prima e dopo il porting."""
import json
import sys
import time

import pytest

from avt import apisurface
from avt.errors import AvtError

SCRIPT = "skills/code-porting/scripts/api-surface-diff.py"


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8", newline="\n")


def _py(root, old, new):
    _write(root, {"old/m.py": old, "new/m.py": new})
    return apisurface.check(root, "old", "new")


def _codes(details, *severities):
    return [d.code for d in details if d.severity in (severities or ("error", "warning"))]


# --- Python --------------------------------------------------------------------------------

@pytest.mark.parametrize("old,new,words", [
    ("a, b", "a", "b tolto"), ("a, b=1", "a, b", "b reso obbligatorio"),
    ("a, b", "b, a", "cambiato di posto"), ("a", "a, b", "b nuovo e obbligatorio"),
    ("a", "x", "a ora si chiama x"), ("a, b=1", "a, b=2", "b: valore predefinito cambiato"),
    ("a, b=1", "a, *, b=1", "b ora solo per nome"), ("a", "a, /", "a ora solo per posizione"),
    ("*, k", "", "k tolto"), ("a, *args", "a", "*args tolto"), ("**kw", "", "**kw tolto"),
    ("a, *args", "a, b=1, *args", "prima di *args"), ("a, b=1", "a, *args", "b tolto"),
    ("a=1", "a=True", "valore predefinito"), ("a, b, c", "a, c", "b tolto"),
])
def test_changed_signature(project_root, old, new, words):
    status, _, details = _py(project_root, f"def f({old}): pass\n", f"def f({new}): pass\n")
    assert status == "fail" and _codes(details, "error") == ["API_SIGNATURE_CHANGED"]
    assert words in details[0].message and details[0].where == "old/m.py:1"


@pytest.mark.parametrize("old,new", [
    ("a, b=1", "a, b=1"), ("a, /", "b, /"), ("a, /", "a"), ("*, a, b", "*, b, a"),
    ("a=1000", "a=1_000"), ("*args", "*rest")])
def test_same_signature(project_root, old, new):
    status, _, details = _py(project_root, f"def f({old}): pass\n", f"def f({new}): pass\n")
    assert (status, _codes(details)) == ("pass", [])


def test_optional_parameter_and_annotation_are_warnings(project_root):
    status, _, details = _py(project_root, "def f(a: int): pass\n", "def f(a: str, b=1): pass\n")
    assert status == "pass" and _codes(details) == ["API_SIGNATURE_CHANGED"]
    assert details[0].severity == "warning"


def test_default_value_is_never_shown(project_root):
    _, _, details = _py(project_root, "def f(k='hunter2-old'): pass\n", "def f(k='hunter2-new'): pass\n")
    assert "hunter2" not in details[0].message


def test_removed_and_added(project_root):
    status, _, details = _py(project_root, "def f(): pass\ndef g(): pass\ndef _p(): pass\nlog = 1\n",
                             "def f(): pass\ndef h(): pass\n")
    assert status == "fail"
    assert sorted((d.code, d.severity) for d in details) == [
        ("API_ADDED", "warning"), ("API_REMOVED", "error"), ("API_REMOVED", "warning")]


def test_removed_module(project_root):
    _write(project_root, {"old/a.py": "def f(): pass\n", "old/_b.py": "def f(): pass\n", "old/c.py": "",
                          "new/z.py": ""})
    status, _, details = apisurface.check(project_root, "old", "new")
    assert status == "fail" and _codes(details, "error") == ["API_REMOVED"]
    assert details[0].where == "old/a.py"


def test_package_and_module_are_the_same_import(project_root):
    _write(project_root, {"old/a.py": "def f(): pass\n", "new/a/__init__.py": "from .impl import f\n",
                          "new/a/impl.py": "def f(): pass\n"})
    status, extra, _ = apisurface.check(project_root, "old", "new")
    assert status == "pass" and extra["compared"] == 1


def test_reexport_lost_from_the_package(project_root):
    _write(project_root, {"old/__init__.py": "from .a import f\n", "old/a.py": "def f(): pass\n",
                          "new/__init__.py": "", "new/a.py": "def f(): pass\n"})
    status, _, details = apisurface.check(project_root, "old", "new")
    assert status == "fail" and details[0].where == "old/__init__.py:1"


def test_all_decides_what_is_public(project_root):
    old = "__all__ = ['f', 'LOG']\ndef f(): pass\ndef g(): pass\nLOG = 1\n"
    status, _, details = _py(project_root, old, "def f(): pass\n")
    assert _codes(details, "error") == ["API_REMOVED"] and "LOG" in details[0].message


@pytest.mark.parametrize("old,new,code", [
    ("def run(self, a): pass", "def run(self): pass", "API_SIGNATURE_CHANGED"),
    ("def run(self): pass", "", "API_REMOVED"),
    ("def run(self): pass", "@property\n    def run(self): pass", "API_SIGNATURE_CHANGED"),
    ("def run(self): pass", "async def run(self): pass", "API_SIGNATURE_CHANGED"),
    ("def __init__(self, a): pass", "", "API_SIGNATURE_CHANGED"),
    ("", "def __init__(self, a): pass", "API_SIGNATURE_CHANGED"),
    ("def __call__(self): pass", "", "API_REMOVED"),
])
def test_class_members(project_root, old, new, code):
    status, _, details = _py(project_root, f"class C:\n    x = 1\n    {old}\n",
                             f"class C:\n    x = 1\n    {new}\n")
    assert status == "fail" and _codes(details, "error") == [code]


def test_static_method_keeps_its_first_parameter(project_root):
    old = "class C:\n    @staticmethod\n    def f(a): pass\n"
    assert _py(project_root, old, old.replace("(a)", "()"))[0] == "fail"


def test_member_that_may_be_inherited_is_not_run(project_root):
    old, moved = "class C:\n    def run(self): pass\n", "class _B:\n    def run(self): pass\nclass C(_B): pass\n"
    assert _py(project_root, old, moved)[0] == "pass"
    status, _, details = _py(project_root, old, "from ext import B\nclass C(B): pass\n")
    assert status == "not_run" and "SIGNATURE_NOT_CHECKED" in _codes(details)


def test_lost_base(project_root):
    status, _, details = _py(project_root, "class E(ValueError): pass\n", "class E(Exception): pass\n")
    assert status == "fail" and "ValueError" in details[0].message


def test_dataclass_fields_are_the_constructor(project_root):
    old = "@dataclass\nclass P:\n    a: int\n    b: int = 0\n"
    assert _py(project_root, old, old)[0] == "pass"
    status, _, details = _py(project_root, old, "@dataclass\nclass P:\n    b: int\n    a: int\n")
    assert status == "fail" and "P.__init__" in details[0].message


@pytest.mark.parametrize("new", [
    "from x import *\n", "def __getattr__(n): pass\n",
    "if a:\n    def f(x): pass\nelse:\n    def f(): pass\n", "def f(x): pass\nf = wrap(f)\n"])
def test_what_is_not_certain_is_not_run(project_root, new):
    status, _, details = _py(project_root, "def f(x): pass\n", new)
    assert status == "not_run" and "SIGNATURE_NOT_CHECKED" in _codes(details)


def test_conditional_definitions_are_read(project_root):
    new = "try:\n    import x\nexcept ImportError:\n    def f(x): pass\nif __name__ == '__main__':\n    z = 1\n"
    status, extra, _ = _py(project_root, "def f(x): pass\n", new)
    assert status == "pass" and extra["compared"] == 1


def test_overloads_are_skipped(project_root):
    new = "@overload\ndef f(a: int): ...\n@overload\ndef f(a: str, b: int): ...\ndef f(a): pass\n"
    assert _py(project_root, "def f(a): pass\n", new)[0] == "pass"


def test_syntax_error_and_other_language(project_root):
    status, _, details = _py(project_root, "print 'x'\n", "def f(): pass\n")
    assert status == "not_run" and "FILE_SKIPPED" in _codes(details)
    _write(project_root, {"go/m.go": "x"})
    status, extra, details = apisurface.check(project_root, "old", "go")
    assert status == "not_run" and _codes(details, "error") == []
    assert "port-map.py" in extra["hint"]


def test_unread_file_in_the_new_never_accuses(project_root):
    _write(project_root, {"new/fast.pyx": "x"})
    status, _, details = _py(project_root, "def f(): pass\n", "")
    assert status == "not_run" and _codes(details, "error") == []


def test_huge_and_deep_files(project_root):
    start = time.perf_counter()
    text = "".join(f"def f{i}(a, b=1): pass\n" for i in range(20_000))
    status, extra, _ = _py(project_root, text, text)
    assert status == "pass" and extra["compared"] == 20_000
    assert time.perf_counter() - start < 20
    status, _, details = _py(project_root, "def f(a=" + "-" * 50_000 + "1): pass\n", "def f(a): pass\n")
    assert status == "not_run" and "FILE_SKIPPED" in _codes(details)
    status, _, _ = _py(project_root, "# " + "x" * (3 * 1024 * 1024), "")
    assert status == "not_run"


# --- OpenAPI -------------------------------------------------------------------------------

def _doc(params=(), body=None, response=None, path="/orders", method="get"):
    op = {"responses": {"200": {"description": "ok", "content": {"application/json": {
        "schema": response or {"type": "object", "properties": {"id": {"type": "string"}}}}}}},
        "parameters": list(params)}
    if body:
        op["requestBody"] = {"content": {"application/json": {"schema": body}}}
    return {"openapi": "3.0.0", "info": {"title": "x", "version": "1"}, "paths": {path: {method: op}}}


def _api(root, old, new):
    _write(root, {"old.json": old, "new.json": new})
    return apisurface.check(root, "old.json", "new.json")


PAGE = {"name": "page", "in": "query", "schema": {"type": "integer"}}


def test_equal_contracts(project_root):
    status, _, details = _api(project_root, _doc([PAGE]), _doc([PAGE]))
    assert (status, details) == ("pass", [])


@pytest.mark.parametrize("new", [_doc(path="/other"), _doc(method="post")])
def test_removed_operation(project_root, new):
    status, _, details = _api(project_root, _doc(), new)
    assert status == "fail" and _codes(details) == ["API_REMOVED", "API_ADDED"]
    assert details[0].where == "GET /orders"


@pytest.mark.parametrize("old,new,words", [
    (_doc([PAGE]), _doc(), "page"),
    (_doc([PAGE]), _doc([{**PAGE, "required": True}]), "obbligatorio"),
    (_doc([PAGE]), _doc([{**PAGE, "in": "header"}]), "page"),
    (_doc(response={"type": "object", "properties": {"id": {"type": "string"}, "n": {}}}), _doc(), "n"),
    (_doc(body={"type": "object", "properties": {"a": {}, "note": {}}}),
     _doc(body={"type": "object", "properties": {"a": {}}}), "note"),
])
def test_changed_operation(project_root, old, new, words):
    status, _, details = _api(project_root, old, new)
    assert status == "fail" and set(_codes(details, "error")) == {"API_SIGNATURE_CHANGED"}
    assert any(words in d.message for d in details)


def test_shared_request_schema_is_reported_once(project_root):
    def doc(props):
        doc = _doc(body={"$ref": "#/components/schemas/O"}, method="post")
        doc["paths"]["/b"] = doc["paths"]["/orders"]
        return {**doc, "components": {"schemas": {"O": {"type": "object", "properties": props}}}}
    _, _, details = _api(project_root, doc({"a": {}, "b": {}}), doc({"a": {}}))
    assert _codes(details) == ["API_SIGNATURE_CHANGED"]


def test_additions_are_warnings(project_root):
    status, _, details = _api(project_root, _doc(), _doc(
        [PAGE], response={"type": "object", "properties": {"id": {"type": "string"}, "z": {}}}))
    assert status == "pass" and _codes(details) == ["API_ADDED", "API_ADDED"]


@pytest.mark.parametrize("ref", ["other.yaml#/X", "#/components/schemas/Absent"])
def test_unresolved_reference_is_not_run(project_root, ref):
    doc = _doc(response={"$ref": ref})
    status, _, details = _api(project_root, doc, doc)
    assert status == "not_run" and _codes(details) == ["EXTERNAL_REF_PRESENT"] * 2


def test_empty_contract_is_not_run(project_root):
    empty = {"openapi": "3.0.0", "info": {}, "paths": {}}
    assert _api(project_root, empty, _doc())[0] == "not_run"


def test_folder_against_contract(project_root):
    _write(project_root, {"old/m.py": "", "new.json": _doc()})
    with pytest.raises(AvtError) as err:
        apisurface.check(project_root, "old", "new.json")
    assert err.value.code == "ARGS_INVALID"


def test_outside_root(project_root):
    with pytest.raises(AvtError) as err:
        apisurface.check(project_root, "../a", "../b")
    assert err.value.code == "INPUT_OUTSIDE_ROOT"


def test_script(project_root, run_script):
    _py(project_root, "def f(a): pass\n", "def f(): pass\n")
    code, out = run_script(SCRIPT, "--old", "old", "--new", "new")
    assert code == 1 and out["engine"] == "python"


# --- casi della revisione ------------------------------------------------------------------

def _folders(root, old, new):
    _write(root, {**{f"old/{k}": v for k, v in old.items()}, **{f"new/{k}": v for k, v in new.items()}})
    return apisurface.check(root, "old", "new")


CORE = {"__init__.py": "from ._core import run\n__all__ = ['run']\n", "_core.py": "def run(a, b): pass\n"}


@pytest.mark.parametrize("init", [
    CORE["__init__.py"], "from ._core import run\n", "from old._core import run\n", "from . import _core\nrun = _core.run\n",
    "from ._mid import start as run\n"])
def test_reexported_definition_is_followed(project_root, init):
    old = {**CORE, "__init__.py": init, "_mid.py": "from ._core import run as start\n"}
    new = {**old, "__init__.py": init.replace("old.", "new.")}
    status, extra, details = _folders(project_root, old, new)
    assert (status, extra["compared"], _codes(details)) == ("pass", 1, [])
    status, _, details = _folders(project_root, old, {**new, "_core.py": "def run(a): pass\n"})
    assert status == "fail" and "b tolto" in details[0].message and details[0].where == "old/_core.py:1"


@pytest.mark.parametrize("init", ["from ._gone import run\n", "from ..up import run\n", "from ._gone import *\n",
                                  "from ._a import run\n"])
def test_reexport_that_is_not_found_is_not_run(project_root, init):
    files = {**CORE, "__init__.py": init, "_a.py": "from ._b import run\n", "_b.py": "from ._a import run\n",
             "x.py": "def f(): pass\n"}
    status, _, details = _folders(project_root, files, files)
    assert status == "not_run" and "SIGNATURE_NOT_CHECKED" in _codes(details)


def test_standard_library_in_a_package_is_not_a_doubt(project_root):
    files = {"__init__.py": "from __future__ import annotations\nimport os\nfrom typing import Any\ndef f(): pass\n"}
    assert _folders(project_root, files, files)[0] == "pass"


def test_moved_and_private_definitions(project_root):
    new = {"__init__.py": "from ._core import run\n", "_core.py": "def run(a): pass\n"}
    assert _folders(project_root, {"__init__.py": "def run(a, b): pass\n"}, new)[0] == "fail"
    old = {"__init__.py": "from ._c import A\n", "_c.py": "class A:\n    def go(self): pass\n"}
    status, _, details = _folders(project_root, old, {**old, "_c.py": "class A: pass\n"})
    assert status == "fail" and "A.go" in details[0].message


def test_all_may_name_a_submodule(project_root):
    old = {"__init__.py": "__all__ = ['sub']\n", "sub.py": "def f(): pass\n"}
    assert _folders(project_root, old, old)[0] == "pass"
    assert _folders(project_root, old, {**old, "__init__.py": ""})[0] == "pass"
    ghost = {**old, "__init__.py": "__all__ = ['ghost']\n"}
    status, _, details = _folders(project_root, ghost, old)
    assert status == "not_run" and _codes(details) == ["SIGNATURE_NOT_CHECKED"]


def test_submodule_named_by_all_and_removed(project_root):
    old = {"__init__.py": "__all__ = ['sub']\n", "sub.py": "def f(): pass\n", "b.py": "def g(): pass\n"}
    assert _folders(project_root, old, {"b.py": old["b.py"]})[0] == "fail"


DATA = "from dataclasses import dataclass, field, KW_ONLY\n"
PROPERTY = "class A:\n    @property\n    def x(self): return 1\n"
ABSTRACT = "class A(ABC):\n    def x(self): pass\n"


@pytest.mark.parametrize("old,new,words", [
    (PROPERTY + "    @x.setter\n    def x(self, v): pass\n", PROPERTY, "assegnare"),
    (ABSTRACT, ABSTRACT.replace("def x", "@abstractmethod\n    def x"), "astratt"),
    (ABSTRACT, ABSTRACT + "    @abstractmethod\n    def y(self): pass\n", "astratt"),
    (DATA + "@dataclass\nclass A:\n    a: int\n    b: int\n",
     DATA + "@dataclass(kw_only=True)\nclass A:\n    a: int\n    b: int\n", "solo per nome"),
    (DATA + "@dataclass\nclass A:\n    a: int\n    b: int\n",
     DATA + "@dataclass\nclass A:\n    a: int\n    _: KW_ONLY\n    b: int\n", "b ora solo per nome"),
    (DATA + "@dataclass\nclass _B:\n    a: int\n@dataclass\nclass A(_B):\n    b: int\n",
     DATA + "@dataclass\nclass _B:\n    pass\n@dataclass\nclass A(_B):\n    b: int\n", "a tolto"),
    ("class _B:\n    def go(self): pass\nclass A(_B): pass\n", "class _B: pass\nclass A(_B): pass\n", "A.go"),
    ("f = lambda a, b: 1\n", "f = lambda a: 1\n", "b tolto"),
    ("def g(): pass\ndef f(): pass\n", "def g(): pass\ndef f(): pass\ndel f\n", "f non esiste"),
    ("def _f(a, b): pass\nf = _f\n", "def _f(a): pass\nf = _f\n", "b tolto"),
    ("class A:\n    def __new__(cls): pass\n", "class A:\n    def __new__(cls, a): pass\n", "a nuovo"),
    ("class A: pass\n", "class A:\n    def __new__(cls, a): pass\n", "a nuovo"),
])
def test_what_breaks_the_caller(project_root, old, new, words):
    assert _py(project_root, old, old)[0] == "pass"
    status, _, details = _py(project_root, old, new)
    assert status == "fail" and any(words in d.message for d in details if d.severity == "error")


@pytest.mark.parametrize("old,new", [
    ("@contextmanager\ndef f(a): yield a\n", "def f(a): yield a\n"),
    ("def f(a): pass\n", "@inject\ndef f(a): pass\n"),
    ("@retry(2)\ndef f(a): pass\n", "@retry(3)\ndef f(a): pass\n"),
    ("@dataclass\nclass A:\n    a: int\n", "@dataclass(frozen=True)\nclass A:\n    a: int\n"),
    ("class A(Base):\n    def x(self): pass\n",
     "class A(Base):\n    def __init__(self, r): pass\n    def x(self): pass\n"),
    ("class A(BaseModel):\n    a: int\n", "class A(BaseModel):\n    a: int\n    b: int\n"),
    ("class A(namedtuple('A', 'a b')): pass\n", "class A(namedtuple('A', 'a')): pass\n"),
    ("def f(): pass\ng = partial(f, 1)\n", "def f(): pass\ng = partial(f, 2)\n"),
    ("def f(): pass\n", "def f(): pass\nglobals()['g'] = f\nif a:\n    del f\n"),
])
def test_what_cannot_be_judged_is_declared(project_root, old, new):
    assert _py(project_root, old, old)[0] == "pass"
    status, _, details = _py(project_root, old, new)
    assert status == "not_run" and "SIGNATURE_NOT_CHECKED" in _codes(details)


@pytest.mark.parametrize("old,new", [
    ("def f() -> int: pass\n", "def f() -> str: pass\n"), ("def f(): pass\nMAX = 1\n", "def f(): pass\nMAX = 2\n")])
def test_return_type_and_constant_are_warnings(project_root, old, new):
    status, _, details = _py(project_root, old, new)
    assert status == "pass" and _codes(details, "warning") == ["API_SIGNATURE_CHANGED"]


def test_optional_import_is_not_public(project_root):
    old = "try:\n    import x\nexcept ImportError:\n    x = None\ndef f(): pass\n"
    assert _py(project_root, old, "import x\ndef f(): pass\n")[0] == "pass"


def test_instance_attributes_are_noted(project_root):
    text = "class A:\n    def __init__(self): self.total = 1\n"
    status, _, details = _py(project_root, text, "class A:\n    def __init__(self): pass\n")
    assert status == "pass" and any(d.severity == "info" and "istanza" in d.message for d in details)


@pytest.mark.parametrize("text", ["", "_x = 1\n", "LIMIT = 1\n"])
def test_nothing_compared_is_never_pass(project_root, text):
    status, extra, details = _py(project_root, text, text)
    assert status == "not_run" and extra["compared"] == 0 and "NO_SYMBOLS" in _codes(details)


@pytest.mark.parametrize("more", ["__all__.append('g')\n", "__all__.extend(['g'])\n", "__all__ += ['g']\n"])
def test_all_may_grow(project_root, more):
    old = "__all__ = ['f']\ndef f(): pass\ndef g(): pass\n" + more
    status, _, details = _py(project_root, old, "__all__ = ['f']\ndef f(): pass\n")
    assert status == "fail" and "g non esiste" in details[0].message


def test_long_files_stay_linear(project_root):
    n = 20_000
    chain = "class C0: pass\n" + "".join(f"class C{i}(C{i - 1}): pass\n" for i in range(1, 5_000))
    alias = "def a0(): pass\n" + "".join(f"a{i} = a{i - 1}\n" for i in range(1, n))
    grow = "def f(): pass\n__all__ = ['f']\n" + "__all__ += ['f']\n" + "".join(f"__all__ += ['a{i}']\n" for i in range(n))
    start = time.perf_counter()
    for text in (chain, alias, grow):
        _py(project_root, text, text)
    assert time.perf_counter() - start < 30


def _shop():
    order = {"type": "object", "required": ["id"], "properties": {
        "id": {"type": "integer"}, "state": {"type": "string", "enum": ["x", "y"]},
        "rows": {"type": "array", "items": {"type": "object", "properties": {"k": {"type": "string"}}}}}}
    given = {"type": "object", "required": ["a"], "properties": {
        "a": {"type": "string"}, "b": {"type": "string", "enum": ["x", "y"]}}}
    op = {"operationId": "mk", "parameters": [
        {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
        {"name": "q", "in": "query", "schema": {"type": "integer", "maximum": 100, "default": 10}},
        {"name": "tags", "in": "query", "schema": {"type": "array", "items": {"type": "string"}}}],
        "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/In"}}}},
        "responses": {
            "200": {"description": "k", "headers": {"X-T": {"schema": {"type": "string"}}},
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Out"}}}},
            "404": {"description": "n"}}}
    return {"openapi": "3.0.3", "info": {"title": "a", "version": "1"}, "servers": [{"url": "https://x/v1"}],
            "paths": {"/o/{id}": {"post": op}}, "components": {"schemas": {"In": given, "Out": order}}}


def _change(code):
    doc = _shop()
    op, schemas = doc["paths"]["/o/{id}"]["post"], doc["components"]["schemas"]
    exec(code, {"n": doc, "o": op, "i": schemas["In"], "r": schemas["Out"], "s": schemas,
                "a": schemas["In"]["properties"]["a"], "q": op["parameters"][1], "t": op["parameters"][2]})
    return doc


@pytest.mark.parametrize("code,expected", [
    ("pass", "pass"), ("n['servers'][0]['url'] = 'https://x/v2'", "fail"), ("del n['servers']", "fail"),
    ("n['servers'].append({'url': 'https://y'})", "pass"), ("o['servers'] = [{'url': '/z'}]", "fail"),
    ("r['required'] = []", "fail"), ("r['properties']['id']['nullable'] = True", "fail"),
    ("a['nullable'] = True", "pass"), ("a['description'] = 'x'; a['x-y'] = 1; a['example'] = 'e'", "pass"),
    ("q['schema']['maximum'] = 5", "not_run"), ("q['schema']['default'] = 50", "not_run"),
    ("a['maxLength'] = 3", "not_run"), ("a['pattern'] = '^z$'", "not_run"), ("t['schema']['minItems'] = 3", "not_run"),
    ("t['explode'] = False", "not_run"), ("t['explode'] = True; t['style'] = 'form'", "pass"),
    ("i['additionalProperties'] = False", "not_run"), ("i['additionalProperties'] = True", "pass"),
    ("r['properties']['state']['enum'] = ['x', 'y', 'z']", "not_run"),
    ("r['properties']['state']['enum'] = ['x']", "pass"), ("del r['properties']['state']['enum']", "not_run"),
    ("a['enum'] = ['x']", "not_run"), ("i['properties']['b']['enum'] = ['y', 'x', 'z']", "pass"),
    ("r['properties']['id']['format'] = 'int64'", "not_run"), ("r['properties']['id'].clear()", "not_run"),
    ("del r['properties']['rows']['items']", "not_run"), ("r['properties']['rows']['items'] = True", "not_run"),
    ("o['responses']['404']['content'] = {'text/plain': {}}", "pass"), ("del o['responses']['404']", "not_run"),
    ("o['responses']['404']['description'] = 'altro'", "pass"), ("o['responses']['200']['headers'] = {}", "not_run"),
    ("n['security'] = [{'k': []}]", "not_run"), ("o['callbacks'] = {'c': {}}", "not_run"),
    ("s['In'] = {'allOf': [dict(i)]}", "pass"), ("s['In'] = {'allOf': [dict(i), {'maxProperties': 1}]}", "not_run"),
    ("o['requestBody']['content']['application/json']['schema'] = i", "pass"),
    ("o['requestBody']['content']['application/json']['schema'] = {'$ref': '#/components/schemas/In', 'minProperties': 1}",
     "not_run"),
    ("s['Out'] = {'oneOf': [dict(r)]}", "fail"),
    ("n['paths'] = {'/o/{oid}': n['paths']['/o/{id}']}; o['parameters'][0]['name'] = 'oid'", "pass"),
])
def test_contract_changes(project_root, code, expected):
    status, extra, details = _api(project_root, _shop(), _change(code))
    assert status == expected, details
    assert ("SIGNATURE_NOT_CHECKED" in _codes(details)) == (expected == "not_run") or expected == "fail"
    assert (extra["not_checked"] > 0) or expected != "not_run"


def test_change_behind_a_reference_that_is_not_judged(project_root):
    def doc(kind):
        one = _doc(response={"oneOf": [{"$ref": "#/components/schemas/A"}]})
        return {**one, "components": {"schemas": {"A": {"type": "object", "properties": {"description": {"type": kind}}}}}}
    assert _api(project_root, doc("string"), doc("string"))[0] == "pass"
    assert _api(project_root, doc("string"), doc("integer"))[0] == "not_run"


def test_recursive_schemas_end(project_root):
    node = {"type": "object", "properties": {"next": {"$ref": "#/components/schemas/N"}},
            "not": {"$ref": "#/components/schemas/N"}}
    doc = {**_doc(response={"$ref": "#/components/schemas/N"}), "components": {"schemas": {"N": node}}}
    assert _api(project_root, doc, doc)[0] == "pass"


@pytest.mark.parametrize("size,expected", [(9, "pass"), (8, "not_run")])
def test_shared_schemas_are_visited_once(project_root, size, expected):
    def doc(limit):
        schemas = {f"S{i}": {"type": "object", "properties": {
            **{f"p{j}": {"type": "string", "maxLength": 9} for j in range(10)},
            "next": {"$ref": f"#/components/schemas/S{(i + 1) % 300}"}}} for i in range(300)}
        schemas["S7"]["properties"]["p1"]["maxLength"] = limit
        answer = {"description": "x", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/S0"}}}}
        paths = {f"/r{i}": {"get": {"responses": {"200": answer, "404": answer}}} for i in range(400)}
        return {"openapi": "3.0.0", "info": {}, "paths": paths, "components": {"schemas": schemas}}
    status, extra, _ = _api(project_root, doc(9), doc(size))
    assert (status, extra["compared"]) == (expected, 400)


# --- casi della seconda verifica -----------------------------------------------------------

SELF = {
    "__init__.py": "import importlib.metadata\nfrom requests import Session\nfrom .a import *\nfrom ._b import *\n"
                   "from ._c import Widget\nfrom . import a\n__version__ = importlib.metadata.version('x')\n",
    "a.py": "__all__ = ['f', 'ghost']\ndef f(): pass\n", "_b.py": "from ._d import *\ndef g(): pass\n",
    "_c.py": "from tkinter import *\n", "_d.py": "def h(): pass\n",
    "lazy.py": "def __getattr__(n): return 1\ndef f(): pass\nglobals()['z'] = f\n",
    "joined.py": "from . import a\nfrom .a import f\n__all__ = a.__all__ + ['k']\ndef k(): pass\n",
    "m.py": "import sys, models\ntry:\n    import ujson as json\nexcept ImportError:\n    import json\n"
            "if sys.version_info > (3, 8):\n    def f(a): return 1\nelse:\n    def f(a, b=1): return 2\n"
            "class A(Base): pass\nclass M(models.Model):\n    x = models.IntegerField()\n"
            "@app.get('/x')\ndef h(q=Query(1)): pass\nT = TypeVar('T')\nrun = models.run\nf2 = partial(h, 1)\n"
            "sys.modules[__name__] = A()\n",
}


def test_a_folder_equals_its_copy(project_root):
    status, extra, details = _folders(project_root, SELF, SELF)
    assert (status, _codes(details)) == ("pass", []) and extra["not_checked"] == 0


@pytest.mark.parametrize("name,old,new", [
    ("__init__.py", "requests", "httpx"), ("_c.py", "tkinter", "turtle"), ("lazy.py", "return 1", "return 2"),
    ("m.py", "b=1", "b=2"), ("m.py", "(3, 8)", "(3, 9)"), ("lazy.py", "['z']", "['y']")])
def test_the_same_forms_when_they_change(project_root, name, old, new):
    assert old in SELF[name]
    status, _, details = _folders(project_root, SELF, {**SELF, name: SELF[name].replace(old, new)})
    assert status == "not_run" and "SIGNATURE_NOT_CHECKED" in _codes(details)


def test_star_import_is_followed(project_root):
    status, _, details = _folders(project_root, SELF, {**SELF, "_d.py": "def h(x): pass\n"})
    assert status == "fail" and any("x nuovo" in d.message for d in details)
    loop = {"__init__.py": "from .p import *\ndef f(): pass\n", "p.py": "from .q import *\n", "q.py": "from .p import *\n"}
    assert _folders(project_root, loop, loop)[0] == "pass"


DECO = "def deco(f):\n    \"\"\"doc\"\"\"\n    def w(a, b): return f(a)\n    return w\n"
USE = "from ._d import deco\n@deco\ndef run(a): pass\n"


@pytest.mark.parametrize("old,new", [
    ({"_d.py": DECO, "m.py": USE}, {"_d.py": DECO.replace("w(a, b)", "w(a)"), "m.py": USE}),
    ({"_e.py": "N = 1\n", "_d.py": "from ._e import N\ndef deco(f): return wrap(f, N)\n", "m.py": USE},
     {"_e.py": "N = 2\n", "_d.py": "from ._e import N\ndef deco(f): return wrap(f, N)\n", "m.py": USE}),
    ({"m.py": "_D = 10\ndef f(a=_D): pass\n"}, {"m.py": "_D = 99\ndef f(a=_D): pass\n"}),
    ({"m.py": "def _mk(): return lambda a, b: 1\nrun = _mk()\ndef k(): pass\n"},
     {"m.py": "def _mk(): return lambda a: 1\nrun = _mk()\ndef k(): pass\n"}),
    ({"m.py": "def _k(x): return x\n@dataclass\nclass A:\n    a: int = _k(1)\n"},
     {"m.py": "def _k(x): return 2\n@dataclass\nclass A:\n    a: int = _k(1)\n"}),
    ({"m.py": "import sys\ndef f(): pass\nclass _L: pass\nsys.modules[__name__] = _L()\n"}, {"m.py": "def f(): pass\n"}),
])
def test_equal_text_with_another_definition_behind(project_root, old, new):
    assert _folders(project_root, old, old)[0] == "pass"
    status, _, details = _folders(project_root, old, new)
    assert status == "not_run" and "SIGNATURE_NOT_CHECKED" in _codes(details)


def test_body_and_docstring_are_not_the_interface(project_root):
    old = {"_d.py": DECO, "m.py": USE}
    new = {"_d.py": DECO.replace("doc", "altro"), "m.py": USE.replace("pass", "return 3")}
    assert _folders(project_root, old, new)[0] == "pass"


def test_definitions_that_cite_each_other(project_root):
    text = "def _a(f): return _b(f)\ndef _b(f): return _a(f)\n@_a\ndef run(): pass\n"
    assert _py(project_root, text, text)[0] == "pass"
    assert _py(project_root, text, text.replace("return _a(f)", "return _a(f, 1)"))[0] == "not_run"


def test_assigned_special_method(project_root):
    old = "class A:\n    def _g(self, a, b): pass\n    __call__ = _g\n    __slots__ = ()\n"
    status, _, details = _py(project_root, old, "class A:\n    def _g(self, a, b): pass\n")
    assert status == "fail" and _codes(details, "error") == ["API_REMOVED"]
    assert _py(project_root, old, old.replace("a, b", "a"))[0] == "fail"


def test_name_that_leaves_all(project_root):
    old = "__all__ = ['f', 'g']\ndef f(): pass\ndef g(): pass\n"
    status, _, details = _py(project_root, old, old.replace("'f', 'g'", "'f'"))
    assert status == "pass" and _codes(details) == ["API_REMOVED"] and "__all__" in details[0].message


@pytest.mark.skipif(sys.version_info < (3, 12), reason="`type X = ...` c'e da Python 3.12")
def test_type_alias_is_a_variable(project_root):
    status, _, details = _py(project_root, "type X = int\ndef f(): pass\n", "def f(): pass\n")
    assert status == "pass" and _codes(details) == ["API_REMOVED"]
    assert _py(project_root, "type X = int\ndef f(): pass\n", "type X = str\ndef f(): pass\n")[0] == "not_run"


def test_too_many_imports_in_a_row(project_root):
    n = apisurface.MAX_HOPS + 10
    chain = {"__init__.py": "from .m0 import f\n", f"m{n}.py": "def f(a): pass\n",
             **{f"m{i}.py": f"from .m{i + 1} import f\n" for i in range(n)}}
    status, _, details = _folders(project_root, chain, chain)
    assert status == "not_run" and f"{apisurface.MAX_HOPS}" in next(
        d.message for d in details if d.code == "SIGNATURE_NOT_CHECKED")


@pytest.mark.parametrize("name", ["x-api-key", "title", "tags", "description"])
def test_names_are_never_descriptions(project_root, name):
    old = _shop()
    old["components"]["securitySchemes"] = {"oauth": {"type": "http", "scheme": "bearer"},
                                            name: {"type": "apiKey", "in": "header", "name": "K"}}
    old["security"] = [{"oauth": []}]
    old["webhooks"] = {name: {"post": {"responses": {"200": {"description": "x"}}}}}
    old["components"]["schemas"]["In"]["patternProperties"] = {name: {"type": "string"}}
    assert _api(project_root, old, old)[0] == "pass"
    for change in ("n['security'][0][name] = []", "n['components']['securitySchemes'][name]['name'] = 'Z'",
                   "del n['webhooks'][name]", "n['components']['schemas']['In']['patternProperties'][name] = {}"):
        new = json.loads(json.dumps(old))
        exec(change, {"n": new, "name": name})
        assert _api(project_root, old, new)[0] == "not_run", change


def _error(props, **more):
    return {"404": {"description": "n", "content": {"application/json": {"schema": {
        "type": "object", "properties": props}}}, **more}}


@pytest.mark.parametrize("old,new,expected,code", [
    (_error({"m": {"type": "string"}}), _error({"m": {"type": "string"}, "d": {}}), "pass", "API_ADDED"),
    (_error({"m": {"type": "string"}}), _error({"m": {"type": "integer"}}), "fail", "API_SIGNATURE_CHANGED"),
    (_error({"m": {}, "d": {}}), _error({"m": {}}), "fail", "API_SIGNATURE_CHANGED"),
    (_error({}), {"404": {"description": "n"}}, "fail", "API_SIGNATURE_CHANGED"),
    ({}, _error({}), "pass", "API_ADDED"), (_error({}), {}, "not_run", "SIGNATURE_NOT_CHECKED"),
    (_error({}), _error({}, headers={"X-N": {"schema": {}}}), "pass", "API_ADDED"),
    (_error({}, headers={"X-N": {"schema": {}}}), _error({}), "not_run", "SIGNATURE_NOT_CHECKED"),
    (_error({}, headers={"X-N": {"schema": {}}}), _error({}, headers={"x-n": {"schema": {"type": "string"}}}),
     "not_run", "SIGNATURE_NOT_CHECKED"),
])
def test_error_responses_and_headers(project_root, old, new, expected, code):
    docs = [_doc(), _doc()]
    for doc, more in zip(docs, (old, new)):
        doc["paths"]["/orders"]["get"]["responses"].update(more)
    status, _, details = _api(project_root, *docs)
    assert status == expected and _codes(details) == [code]
