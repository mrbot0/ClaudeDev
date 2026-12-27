"""`port-map.py`: nomi pubblici del sorgente senza un corrispondente nella destinazione."""
import time

import pytest

from avt import portmap, repoindex
from avt.errors import AvtError

SCRIPT = "skills/code-porting/scripts/port-map.py"


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def _map(root, files, renames=None, source="old", target="new"):
    _write(root, files)
    if renames is not None:
        _write(root, {"renames.yaml": renames})
    repoindex.build(root, None, False)
    return portmap.check(root, source, target, "renames.yaml" if renames is not None else None)


def _codes(details, *severities):
    return [d.code for d in details if d.severity in (severities or ("error", "warning"))]


def test_styles_are_equal(project_root):
    status, extra, details = _map(project_root, {
        "old/a.py": "def load_user(): pass\nclass HTTPServer: pass\ndef _inner(): pass\n",
        "new/a.ts": "export function loadUser() {}\nexport class HttpServer {}\n"})
    assert (status, _codes(details)) == ("pass", []) and extra["matched"] == 2


def test_missing_and_extra(project_root):
    status, _, details = _map(project_root, {
        "old/a.py": "def load(): pass\ndef save(): pass\n",
        "new/a.js": "export const load = () => 1\nexport function extra() {}\n"})
    assert status == "fail"
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("SYMBOL_NOT_PORTED", "error", "old/a.py"), ("EXTRA_PUBLIC_SYMBOL", "warning", "new/a.js")]
    assert "save" in details[0].message and "extra" in details[1].message


@pytest.mark.parametrize("old,new,status,codes", [
    ("def get(): pass\ndef Get(): pass\n", "export function get() {}\n", "fail", ["SYMBOL_NOT_PORTED"]),
    ("def get(): pass\n", "export function get() {}\nexport function Get() {}\n", "pass", ["EXTRA_PUBLIC_SYMBOL"]),
    ("def get(): pass\ndef Get(): pass\n", "export function get() {}\nexport function Get() {}\n", "pass", []),
    ("def get_it(): pass\ndef Get_It(): pass\n", "export function getIt() {}\n", "not_run", ["SYMBOL_AMBIGUOUS"]),
])
def test_identical_names_first_then_equivalent_ones(project_root, old, new, status, codes):
    found, _, details = _map(project_root, {"old/a.py": old, "new/a.js": new})
    assert (found, _codes(details)) == (status, codes)


def test_declared_pairs_settle_the_ambiguity(project_root):
    status, extra, details = _map(project_root, {
        "old/a.py": "def get_it(): pass\ndef Get_It(): pass\n",
        "new/a.js": "export function getIt() {}\nexport function GetIt() {}\n"}, "get_it: getIt\nGet_It: GetIt\n")
    assert (status, _codes(details)) == ("pass", []) and extra["renamed"] == 2


def test_same_name_in_two_modules_is_paired_by_module(project_root):
    files = {"old/a.py": "def run(): pass\n", "old/b_c.py": "def run(): pass\n",
             "new/a.js": "export function run() {}\n", "new/bC.js": "export function run() {}\n"}
    assert _map(project_root, files)[0] == "pass"


def test_same_name_in_two_modules_without_a_twin(project_root):
    files = {"old/a.py": "def run(): pass\n", "old/b.py": "def run(): pass\n",
             "new/x.js": "export function run() {}\n", "new/y.js": "export function run() {}\n"}
    status, _, details = _map(project_root, files)
    assert status == "not_run" and _codes(details) == ["SYMBOL_AMBIGUOUS"]
    status, extra, _ = _map(project_root, files, "a.py:run: x.js:run\nb.py:run: y.js:run\n")
    assert status == "pass" and extra["renamed"] == 2


def test_rename(project_root):
    files = {"old/a.py": "def load(): pass\n", "new/a.js": "export function fetchAll() {}\n"}
    assert _map(project_root, files)[0] == "fail"
    assert _map(project_root, files, "load: fetchAll\n")[0] == "pass"


@pytest.mark.parametrize("renames,code", [
    ("load: absent\n", "SYMBOL_NOT_PORTED"),
    ("absent: other\nload: load\n", "RENAME_INVALID"),
    ("load: load\nsave: load\n", "RENAME_INVALID"),
])
def test_wrong_rename(project_root, renames, code):
    status, _, details = _map(project_root, {
        "old/a.py": "def load(): pass\ndef save(): pass\n",
        "new/a.js": "export function load() {}\nexport function save() {}\nexport function other() {}\n"},
        renames)
    assert status == "fail" and code in _codes(details, "error")


@pytest.mark.parametrize("text,code", [
    ("- a\n", "INPUT_INVALID"), ("a: [b]\n", "INPUT_INVALID"), ("on: b\n", "INPUT_INVALID"),
    ("a: b: c\n", "INPUT_INVALID"), ("a: ''\n", "INPUT_INVALID")])
def test_malformed_renames(project_root, text, code):
    with pytest.raises(AvtError) as err:
        _map(project_root, {"old/a.py": "", "new/a.py": ""}, text)
    assert (err.value.code, err.value.status) == (code, "fail")


def test_unread_target_never_accuses(project_root):
    status, extra, details = _map(project_root, {
        "old/a.py": "def load(): pass\n", "new/a.go": "package a\nfunc Load() {}\n"})
    assert status == "not_run" and "SYMBOL_NOT_PORTED" not in _codes(details)
    assert "PARSER_MISSING" in _codes(details) and extra["unread_target"] == ["new/a.go"]
    status, _, details = _map(project_root, {"new/b.js": "export function other() {}\n"})
    assert status == "not_run"
    assert [d.severity for d in details if d.code == "SYMBOL_NOT_PORTED"] == ["warning"]


def test_module_variables(project_root):
    status, _, details = _map(project_root, {
        "old/a.py": "MAX = 3\nlogger = 1\ndef f(): pass\n",
        "new/a.js": "export const MAX = 3\nexport function f() {}\n"})
    assert status == "pass"
    assert _codes(details) == ["SYMBOL_NOT_PORTED"] and "logger" in details[0].message
    status, _, details = _map(project_root, {
        "old/a.py": "", "old/b.js": "export const LIMIT = 3\n", "new/a.js": "", "new/b.py": "LIMIT = 3\n"})
    assert _codes(details, "error") == []


@pytest.mark.parametrize("text,names", [
    ("export { a, b as c }", {"a", "c"}), ("export { a as default }", {"a"}),
    ("export default App;\n", {"App"}), ("export default function go() {}", {"go"}),
    ("export default class Foo extends Bar {}", {"Foo"}), ("export async function* gen() {}", {"gen"}),
    ("export function *gen() {}", {"gen"}), ("export const a = [1, 2], b = {c: 1, d: 2}", {"a", "b"}),
    ("export const m: Map<string, number> = x\nconst z = 1", {"m"}),
    ("export const enum Color { Red }", {"Color"}), ("export type T = string\nexport interface I {}", {"T", "I"}),
    ("export type { A, B }", {"A", "B"}), ("export * from './x'", set()), ("export * as ns from './x'", {"ns"}),
    ("export { a, default as B } from './x'", {"a", "B"}), ("module.exports = { a, b: c, }", {"a", "b"}),
    ("module.exports = {\n  a: require('./a'),\n  b(x) { return { c: 1, d } },\n  async e() {},\n}",
     {"a", "b", "e"}),
    ("exports.a = 1\nmodule.exports.b = 2", {"a", "b"}), ("module.exports = main;\n", {"main"}),
    ("module.exports = class K {}", {"K"}), ("// export function no() {}\n'export const no = 1'", set()),
    ("if (module.exports.x) {}\nx.export()", set()),
])
def test_js_names(text, names):
    js = portmap.read_js(text)
    assert (set(js.names), js.doubts) == (names, [])


@pytest.mark.parametrize("text", [
    "export default () => 1", "export default class extends Foo {}", "export const { a, b } = x",
    "export * from 'pkg'", "module.exports = require('./x')", "module.exports = { ...x }",
    "module.exports = { [k]: 1 }", "module.exports = { a: 1",
    "module.exports[name] = 1", "Object.assign(exports, x)", "export @dec class A {}",
    "const a = `\nexport const x = 1\n`",
])
def test_js_export_that_is_not_read_is_declared(text):
    assert portmap.read_js(text).doubts


def test_unread_export_is_not_run(project_root):
    status, _, details = _map(project_root, {
        "old/a.js": "module.exports = build()\n", "new/a.py": "def f(): pass\n"})
    assert status == "not_run" and "EXPORT_NOT_READ" in _codes(details)


def test_barrel_file_does_not_make_names_ambiguous(project_root):
    assert _map(project_root, {
        "old/index.js": "export { Foo } from './foo'\nimport { bar } from './bar'\nexport { bar }\n",
        "old/foo.js": "export class Foo {}\n", "old/bar.js": "export function bar() {}\n",
        "new/a.py": "class Foo: pass\ndef bar(): pass\n"})[0] == "pass"


def test_reexported_names_that_differ_only_in_case_stay_two(project_root):
    status, _, details = _map(project_root, {
        "old/i.js": "export { get, Get } from './out/x'\n", "new/i.js": "export function get() {}\n"})
    assert status == "fail" and _codes(details) == ["SYMBOL_NOT_PORTED"]


def test_no_symbols_is_not_run(project_root):
    status, _, details = _map(project_root, {"old/a.py": "", "new/a.py": "def f(): pass\n"})
    assert status == "not_run" and "NO_SYMBOLS" in _codes(details)


def test_single_files(project_root):
    assert _map(project_root, {"old/a.py": "def f(): pass\n", "old/b.py": "def g(): pass\n",
                               "new/x.js": "export function f() {}\n"},
                source="old/a.py", target="new/x.js")[0] == "pass"


@pytest.mark.parametrize("source,target", [("old", "old"), ("old", "old/sub"), (".", "old")])
def test_same_folder(project_root, source, target):
    with pytest.raises(AvtError) as err:
        _map(project_root, {"old/a.py": "", "old/sub/b.py": ""}, source=source, target=target)
    assert err.value.code == "ARGS_INVALID"


@pytest.mark.parametrize("text", [
    "export const a = (" * 20_000, "export {" * 40_000, "export function" + " " * 200_000,
    "module.exports = {" * 20_000, "export const a" + " , b" * 40_000, "export " * 60_000,
    "module" + " " * 200_000, "export type" + " " * 200_000], ids=range(8))
def test_js_names_are_linear(text):
    start = time.perf_counter()
    portmap.read_js(text)
    assert time.perf_counter() - start < 5


def test_script(project_root, run_script):
    _map(project_root, {"old/a.py": "def f(): pass\n", "new/a.js": ""})
    code, out = run_script(SCRIPT, "--source", "old", "--target", "new")
    assert code == 1 and "SYMBOL_NOT_PORTED" in [d["code"] for d in out["details"]]


# --- casi della revisione ------------------------------------------------------------------

KEEP, KEPT = "def keep(): pass\n", "export function keep() {}\n"


@pytest.mark.parametrize("files,word", [
    ({"m.py": KEEP + "def _special(): pass\n__all__ = ['keep', '_special']\n"}, "_special"),
    ({"m.py": KEEP, "__init__.py": "from requests import Session\n__all__ = ['Session']\n"}, "Session"),
    ({"m.py": KEEP, "__init__.py": "from .m import keep as start\n"}, "start"),
    ({"m.py": KEEP, "__init__.py": "from ._gone import run\n"}, "run"),
    ({"m.py": KEEP + "load = lambda x: x\n"}, "load"), ({"m.py": KEEP + "load = partial(keep, 1)\n"}, "load"),
    ({"m.py": KEEP + "def _x(): pass\nload = _x\n"}, "load"),
])
def test_python_names_that_count(project_root, files, word):
    files = {f"old/{k}": v for k, v in files.items()}
    status, _, details = _map(project_root, {**files, "new/m.ts": KEPT})
    assert status == "fail" and _codes(details) == ["SYMBOL_NOT_PORTED"] and word in details[0].message


def test_package_that_repeats_its_modules(project_root):
    status, extra, details = _map(project_root, {
        "old/__init__.py": "import os\nfrom typing import Any\nfrom . import m\nfrom .m import keep\n__all__ = ['keep', 'm']\n",
        "old/b/__init__.py": "import os\nfrom ..m import keep\n",
        "old/m.py": KEEP + "def inner(): pass\n__all__ = ['keep']\n", "new/m.ts": KEPT})
    assert (status, extra["source_symbols"], _codes(details)) == ("pass", 1, [])


@pytest.mark.parametrize("more", ["from ext import *\n", "def __getattr__(n): return 1\n", "__all__ = make()\n",
                                  "__all__ = ['keep', 'ghost']\n"])
def test_python_names_that_are_not_read(project_root, more):
    status, _, details = _map(project_root, {"old/m.py": KEEP + more, "new/m.ts": KEPT})
    assert status == "not_run" and "EXPORT_NOT_READ" in _codes(details)


def test_function_is_not_a_type_but_a_class_is(project_root):
    new = "export function keep() {}\nexport interface CreateOrder { a: string }\n"
    status, _, details = _map(project_root, {"old/m.py": KEEP + "def create_order(): pass\n", "new/m.ts": new})
    assert status == "fail" and _codes(details) == ["SYMBOL_NOT_PORTED", "EXTRA_PUBLIC_SYMBOL"]
    assert _map(project_root, {"old/m.py": KEEP + "class CreateOrder: pass\n"})[0] == "pass"
    status, _, details = _map(project_root, {
        "old/m.py": KEEP + "def create_order(): pass\n", "new/m.ts": new + "export function createOrder() {}\n"})
    assert status == "pass" and _codes(details) == ["EXTRA_PUBLIC_SYMBOL"]
    status, _, details = _map(project_root, {}, "create_order: CreateOrder\n")
    assert status == "fail"


@pytest.mark.parametrize("text", [
    "export * from '../shared/x'\n", "export * from './gen'\n", "export { default } from 'pkg'\n",
    "export { default } from './gen'\n", "export const a = 1, { b } = x\n", "module['exports'] = { load }\n"])
def test_js_names_that_are_not_read(project_root, text):
    status, _, details = _map(project_root, {
        "old/i.js": KEPT + text, "shared/x.js": "export function y() {}\n",
        "new/i.ts": KEPT + "export const a = 1\n"})
    assert status == "not_run" and "EXPORT_NOT_READ" in _codes(details)


def test_js_script_without_import_or_export(project_root):
    files = {"old/i.js": KEPT, "old/g.js": "function load() {}\n", "new/i.ts": KEPT}
    status, _, details = _map(project_root, files)
    assert status == "not_run" and _codes(details) == ["NO_SYMBOLS"] and details[0].where == "old/g.js"
    assert _map(project_root, {"old/g.js": "import './i'\n"})[0] == "pass"
    assert _map(project_root, {"old/g.js": "// niente\n"})[0] == "pass"


def test_js_alias_is_a_name_of_its_own(project_root):
    files = {"old/i.js": "export { start as run } from './a'\n", "old/a.js": "export function start() {}\n",
             "new/a.ts": "export function start() {}\nexport function run() {}\n"}
    assert _map(project_root, files)[:1] == ("pass",)
    status, _, details = _map(project_root, {"old/b.js": "export function run() {}\n"})
    assert status == "not_run" and _codes(details) == ["SYMBOL_AMBIGUOUS"]


def test_js_link_through_a_star(project_root):
    status, extra, _ = _map(project_root, {
        "old/i.js": "export { Foo } from './lib'\nexport { default as Bar } from './lib/bar'\n",
        "old/lib/index.js": "export * from './foo'\n", "old/lib/foo.js": "export class Foo {}\n",
        "old/lib/bar.js": "export default class Bar {}\n", "new/x.ts": "export class Foo {}\nexport class Bar {}\n"})
    assert (status, extra["source_symbols"]) == ("pass", 2)


@pytest.mark.parametrize("old,new,word", [
    ({"m.py": "class Config: pass\nconfig = Config()\n"}, {"m.ts": "export class Config {}\n"}, "config"),
    ({"a.py": KEEP + "TIMEOUT = 1\n", "b.py": "TIMEOUT = 2\n"}, {"a.ts": KEPT + "export const TIMEOUT = 1\n"}, "old/b.py"),
])
def test_lost_variable_is_always_a_warning(project_root, old, new, word):
    status, _, details = _map(project_root, {**{f"old/{k}": v for k, v in old.items()},
                                             **{f"new/{k}": v for k, v in new.items()}})
    assert status == "pass" and _codes(details) == ["SYMBOL_NOT_PORTED"] and word in details[0].message


TWO = {"old/a.py": "def run(): pass\n", "old/b.py": "def run(): pass\n",
       "new/c.ts": "export function run() {}\nexport function go() {}\n"}


@pytest.mark.parametrize("renames", ["old/a.py:run: run\nold/b.py:run: go\n", "a.py:run: new/c.ts:run\nb.py:run: c.ts:go\n"])
def test_rename_path_from_the_folder_or_the_root(project_root, renames):
    assert _map(project_root, TWO, renames)[0] == "pass"


@pytest.mark.parametrize("line", ["a.py:run", "old/a.py:run"])
def test_rename_with_a_single_file(project_root, line):
    status, extra, details = _map(project_root, TWO, f"{line}: go\nb.py:run: c.ts:run\nload: fetch\n", source="old/a.py",
                                  target="new/c.ts")
    assert (status, extra["renamed"]) == ("pass", 1)
    assert _codes(details) == ["RENAME_IGNORED", "RENAME_IGNORED"]


def test_rename_of_a_file_that_does_not_exist(project_root):
    status, _, details = _map(project_root, TWO, "z.py:run: go\n")
    assert status == "fail" and "RENAME_INVALID" in _codes(details, "error")


def test_ambiguity_shows_the_line_to_copy(project_root):
    files = {**TWO, "new/d.ts": "export function run() {}\n"}
    _, _, details = _map(project_root, files)
    message = next(d.message for d in details if d.code == "SYMBOL_AMBIGUOUS")
    assert "old/a.py:run: new/c.ts:run" in message
    assert _map(project_root, files, "old/a.py:run: new/c.ts:run\nold/b.py:run: new/d.ts:run\n")[0] == "pass"


@pytest.mark.parametrize("text,names", [
    ("export const m: Map<string,\n  Foo\n> = new Map(), n = 1", {"m", "n"}),
    ("export const m = new Map<string, number>(), n = 1", {"m", "n"}),
    ("export const f = <T,>(x: T) => x", {"f"}), ("export const a = b < c, d = 1", {"a", "d"}),
])
def test_generic_arguments_are_not_variables(text, names):
    js = portmap.read_js(text)
    assert (set(js.names), js.doubts) == (names, [])


def test_nothing_matched_is_never_pass(project_root):
    status, _, details = _map(project_root, {"old/a.py": "LIMIT = 1\n", "new/a.ts": KEPT})
    assert status == "not_run" and "NO_SYMBOLS" in _codes(details)


def test_imports_are_linear():
    start = time.perf_counter()
    for text in ("import " * 60_000, "import { a } from 'x'\n" * 20_000 + "export { a }", "export const a = b<c," * 20_000):
        portmap.read_js(text)
    assert time.perf_counter() - start < 8


# --- casi della seconda verifica -----------------------------------------------------------

@pytest.mark.parametrize("text", [
    "exports.keep = 1\nexports.load ??= f\n", "exports.keep = 1\nexports.api.load = f\n",
    "module.exports.keep = 1\nmodule.exports.api['x'] = f\n", KEPT + "globalThis.load = f\n",
    KEPT + "function g() { window.load = f }\n", KEPT + "global.a.b ||= f\n", KEPT + "self['x'] = f\n",
    "exports.keep = 1; this.load = f\n"])
def test_js_assignment_that_creates_names(project_root, text):
    status, _, details = _map(project_root, {"old/i.js": text, "new/i.ts": KEPT})
    assert status == "not_run" and "EXPORT_NOT_READ" in _codes(details)


@pytest.mark.parametrize("text", [
    "if (window.load === 1) {}\n", "const x = globalThis.a.b, f = (y = global.z) => self.k\n", "g(window.a <= 1, exports.keep)\n",
    "class A { m() { this.x = 1 } }\n", "function h() { const self = this; self.x = 1 }\n", "my.window.x = 1\n"])
def test_js_reading_is_not_a_doubt(text):
    assert portmap.read_js(KEPT + text).doubts == []


def test_js_file_without_names_in_the_target_is_a_note(project_root):
    files = {"old/m.py": KEEP, "new/m.ts": KEPT, "new/env.d.ts": "declare module '*.css';\n"}
    status, _, details = _map(project_root, files)
    assert status == "pass" and _codes(details) == ["NO_SYMBOLS"] and details[0].where == "new/env.d.ts"


def test_templates_do_not_stop(project_root):
    files = {"old/m.py": KEEP, "old/t.j2": "x\n", "old/Makefile": "x\n", "new/m.ts": KEPT, "new/i.html": "x\n"}
    status, _, details = _map(project_root, files)
    assert status == "pass" and _codes(details) == ["FILE_SKIPPED", "FILE_SKIPPED"]


def _variants(n):
    return ["".join(c.upper() if i >> k & 1 else c for k, c in enumerate("abcdefghijklmno")) for i in range(n)]


def test_many_equivalent_names_and_links(project_root):
    names, n = _variants(10_000), 1_000
    start = time.perf_counter()
    status, _, _ = _map(project_root, {
        "old/a.js": "".join(f"export function {x}() {{}}\n" for x in names),
        "new/b.ts": "".join(f"export function {x}_() {{}}\n" for x in names)})
    assert status == "not_run"
    _write(project_root, {f"star/k{i}.js": f"export function f{i}() {{}}\n" for i in range(n)})
    status, extra, _ = _map(project_root, {
        "star/i.js": "".join(f"export {{ f{i} }} from './j';\n" for i in range(n)),
        "star/j.js": "".join(f"export * from './k{i}';\n" for i in range(n)),
        "all/a.ts": "".join(f"export function f{i}() {{}}\n" for i in range(n))}, source="star", target="all")
    assert (status, extra["matched"]) == ("pass", n)
    assert time.perf_counter() - start < 25


def test_names_of_a_file_are_collected_once(project_root, monkeypatch):
    calls = []
    real = repoindex.resolve_js
    monkeypatch.setattr(repoindex, "resolve_js", lambda *a: calls.append(a) or real(*a))
    n = 100
    _map(project_root, {
        "old/i.js": "".join(f"export {{ f{i} }} from './j';\n" for i in range(n)),
        "old/j.js": "".join(f"export * from './k{i}';\n" for i in range(n)),
        **{f"old/k{i}.js": f"export function f{i}() {{}}\n" for i in range(n)}, "new/a.ts": "export function f1() {}\n"})
    assert len(calls) < 20 * n
