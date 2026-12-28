import shutil
import time
from pathlib import Path

import pytest

from avt import diffs, routing
from avt.errors import AvtError

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = PLUGIN_ROOT / "skills" / "orchestrate-flow" / "templates" / "routing.yaml"
SCRIPT = "skills/reviewer-routing/scripts/route-reviewers.py"


def _install(root, text=None):
    dest = root / ".team-memory" / "config"
    dest.mkdir(parents=True, exist_ok=True)
    if text is None:
        shutil.copy(TEMPLATE, dest / "routing.yaml")
    else:
        (dest / "routing.yaml").write_text(text, encoding="utf-8")


def _added(path, *lines, new=True):
    head = f"diff --git a/{path} b/{path}\n" + ("new file mode 100644\n--- /dev/null\n" if new
                                                  else f"--- a/{path}\n")
    body = "".join(f"+{line}\n" for line in lines)
    return f"{head}+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{body}"


def _modified(path, added=(), removed=()):
    body = "".join(f"-{line}\n" for line in removed) + "".join(f"+{line}\n" for line in added)
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -1,{len(removed) or 1} +1,{len(added) or 1} @@\n{body}")


def _route(root, text, **kw):
    rules = routing.load_rules(root)
    return routing.route(rules, diffs.parse(text), kw.get("tags", set()),
                         kw.get("req_categories", set()), kw.get("browser_tests", False))


def _agents(result):
    return [r["agent"] for r in result["reviewers"]]


def test_parse_package():
    text = (
        "# Pacchetto di revisione W01-T01\n\n- base: aaa\n- head: bbb\n\n## Commit\n```\nx\n```\n\n"
        "## Statistiche\n```\n a | 1 +\n```\n\n## Diff\n```diff\n"
        "diff --git a/src/a.py b/src/a.py\nnew file mode 100644\n--- /dev/null\n+++ b/src/a.py\n"
        "@@ -0,0 +1,2 @@\n+one\n+two\n\\ No newline at end of file\n"
        "diff --git a/old.py b/new.py\nsimilarity index 90%\nrename from old.py\nrename to new.py\n"
        "--- a/old.py\n+++ b/new.py\n@@ -1 +1 @@\n-x\n+y\n"
        "diff --git a/logo.png b/logo.png\nindex 1..2 100644\nBinary files a/logo.png and b/logo.png differ\n"
        "```\n\n## Altro\n+ riga fuori dal diff\n")
    changes = diffs.parse(text)
    assert [(c.path, c.status, c.binary) for c in changes] == [
        ("src/a.py", "added", False), ("new.py", "renamed", False), ("logo.png", "modified", True)]
    assert changes[0].added == ["one", "two"]
    assert changes[1].added == ["y"] and changes[1].removed == ["x"]


def test_parse_plain_unified_and_dashes_in_hunk():
    text = ("--- a/x.sql\n+++ b/x.sql\n@@ -1,2 +1,1 @@\n-- comment\n-select 1\n+select 2\n"
            "--- a/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-bye\n")
    changes = diffs.parse(text)
    assert [(c.path, c.status) for c in changes] == [("x.sql", "modified"), ("gone.py", "deleted")]
    assert changes[0].removed == ["- comment", "select 1"] and changes[0].added == ["select 2"]


def test_python_code(project_root):
    _install(project_root)
    result = _route(project_root, _added("src/a.py", "while pending:"))
    assert [(r["agent"], r["priority"]) for r in result["reviewers"]] == [
        ("TestingRegression", 2), ("SecuritySAST", 2), ("InductionAlgorithmic", 2),
        ("BestPracticeIdiomatic", 3)]
    assert result["before"] == []
    assert result["reviewers"][2]["rules"] == [1]


def test_removed_line_does_not_match_content(project_root):
    _install(project_root)
    result = _route(project_root, _modified("src/a.py", removed=["while pending:"]))
    assert "InductionAlgorithmic" not in _agents(result)


def test_manifest(project_root):
    _install(project_root)
    result = _route(project_root, _modified("package.json", added=['"a": 1']))
    assert result["before"] == ["DependencyManager"]
    assert {"KnowledgeSecurity", "IntegrationDependencies"} <= set(_agents(result))


def test_frontend_optional(project_root):
    _install(project_root)
    text = _modified("src/App.tsx", added=["const a = 1;"])
    result = _route(project_root, text)
    assert {"AccessibilityUX", "Localization"} <= set(_agents(result))
    assert result["optional"] == ["PlaywrightTest"]
    result = _route(project_root, text, browser_tests=True)
    assert "PlaywrightTest" in _agents(result) and result["optional"] == []


def test_flags(project_root):
    _install(project_root)
    assert "ArchitectureDesignPattern" in _agents(
        _route(project_root, _added("src/billing/__init__.py", "")))
    line = "def export_orders(start, end):"
    assert "DocAPIContract" in _agents(
        _route(project_root, _modified("src/ordini/export.py", removed=[line])))
    assert "DocAPIContract" not in _agents(
        _route(project_root, _modified("tests/test_x.py", removed=[line])))
    assert "DocAPIContract" in _agents(
        _route(project_root, _modified(".team-memory/progetto/contratti/a-v1.yaml", added=["x"])))
    assert "LegacyModernization" in _agents(
        _route(project_root, _modified("src/a.py", added=["# Deprecated call"])))
    plain = _modified("README.md", added=["hello"])
    assert "ComplianceRegulatory" in _agents(_route(project_root, plain, tags={"pii"}))
    assert "ComplianceRegulatory" not in _agents(_route(project_root, plain))
    assert "PerformanceProfiling" in _agents(
        _route(project_root, plain, req_categories={"prestazioni"}))


@pytest.mark.parametrize("body", [
    "rules:\n  - match: {colour: red}\n    reviewers: [SecuritySAST]\n",
    "rules:\n  - match: {any_code: true}\n    reviewers: [Ghost]\n",
    "rules:\n  - match: {any_code: true}\n    before: [Ghost]\n",
    "rules: nope\n",
    "rules:\n  - match: {globs: x}\n    reviewers: [SecuritySAST]\n",
])
def test_routing_invalid(project_root, body):
    _install(project_root, body)
    with pytest.raises(AvtError) as exc:
        routing.load_rules(project_root)
    assert exc.value.code == "ROUTING_INVALID" and exc.value.status == "error"


def test_routing_missing(project_root):
    with pytest.raises(AvtError) as exc:
        routing.load_rules(project_root)
    assert exc.value.code == "CONFIG_MISSING" and exc.value.status == "not_run"


def test_big_diff(project_root):
    _install(project_root)
    lines = [f"value_{i} = {i}  # padding to grow the diff" for i in range(100000)]
    text = _added("src/big.py", *lines)
    assert len(text) > 4_500_000
    result = _route(project_root, text)
    assert "TestingRegression" in _agents(result)


def test_cli(project_root, run_script):
    _install(project_root)
    package = project_root / "pacchetto.md"
    package.write_text("## Diff\n```diff\n" + _added("src/a.py", "x = 1") + "```\n", encoding="utf-8")
    code, out = run_script(SCRIPT, "route", "--diff", str(package), "--tags", "pii, payments")
    assert code == 0 and out["status"] == "pass"
    assert out["reviewers"] and set(out) >= {"reviewers", "before", "optional"}
    assert "ComplianceRegulatory" in [r["agent"] for r in out["reviewers"]]
    code, out = run_script(SCRIPT, "route", "--diff", str(project_root / "manca.md"))
    assert code == 1 and out["details"][0]["code"] == "DIFF_NOT_FOUND"



def _git_quoted(text):
    """Writes git's C-style quoting with `@` standing for the backslash."""
    return text.replace("@", chr(92))


def test_quoted_non_ascii_path(project_root):
    _install(project_root)
    text = _git_quoted(
        'diff --git "a/src/citt@303@240.py" "b/src/citt@303@240.py"\n'
        'new file mode 100644\n--- /dev/null\n+++ "b/src/citt@303@240.py"\n'
        "@@ -0,0 +1 @@\n+x = 1\n"
        'diff --git "a/old@303@240.py" "b/new@303@240.py"\nrename from "old@303@240.py"\n'
        'rename to "new@303@240.py"\n')
    changes = diffs.parse(text)
    assert [(c.path, c.status) for c in changes] == [("src/città.py", "added"),
                                                     ("newà.py", "renamed")]
    assert not any(c.unparsed for c in changes)
    assert {"TestingRegression", "SecuritySAST"} <= set(_agents(_route(project_root, text)))


def test_quoted_header_only_and_deleted():
    text = _git_quoted('diff --git "a/src/citt@303@240.py" "b/src/citt@303@240.py"\n'
                       "index 1..2 100644\n")
    assert diffs.parse(text)[0].path == "src/città.py"
    gone = _git_quoted('diff --git "a/s@303@240.py" "b/s@303@240.py"\ndeleted file mode 100644\n'
                       '--- "a/s@303@240.py"\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n')
    change = diffs.parse(gone)[0]
    assert (change.path, change.status) == ("sà.py", "deleted")


def test_unparseable_header_fails_closed(project_root):
    _install(project_root)
    text = _git_quoted('diff --git "a/bad@999.py" "b/bad@999.py"\nnew file mode 100644\n')
    changes = diffs.parse(text)
    assert changes[0].unparsed
    assert "SecuritySAST" in _agents(_route(project_root, text))


@pytest.mark.parametrize("body", [
    "# Pacchetto\n\n## Diff\n\nnessun blocco\n",
    "# Pacchetto\n\n## Diff\n```diff\n```\n",
    "",
])
def test_cli_diff_invalid(project_root, run_script, body):
    _install(project_root)
    package = project_root / "pacchetto.md"
    package.write_text(body, encoding="utf-8")
    code, out = run_script(SCRIPT, "route", "--diff", str(package))
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "DIFF_INVALID"


def test_unparseable_header_matches_every_glob_rule(project_root):
    _install(project_root)
    text = _git_quoted('diff --git "a/bad@999.py" "b/bad@999.py"\nnew file mode 100644\n'
                       '--- /dev/null\n+++ "b/bad@999.py"\n@@ -0,0 +1 @@\n+x = 1\n')
    result = _route(project_root, text)
    assert {"CICDRelease", "DatabaseOptimizer", "AccessibilityUX", "KnowledgeSecurity",
            "ArchitectureDesignPattern", "DocAPIContract"} <= set(_agents(result))
    assert result["before"] == ["DependencyManager"]


@pytest.mark.parametrize("path", ["src/main.go", "src/App.java", "lib/x.rs", "deploy.sh",
                                  "app/x.php", "src/Comp.vue", "Makefile"])
def test_any_code_covers_every_language(project_root, path):
    _install(project_root)
    agents = _agents(_route(project_root, _modified(path, added=["valore = 1"])))
    assert "SecuritySAST" in agents and "TestingRegression" in agents


@pytest.mark.parametrize("path", ["docs/guida.md", "README.MARKDOWN", "note.txt", "img/a.SVG",
                                  "dati.csv"])
def test_any_code_skips_non_code_files(project_root, path):
    _install(project_root)
    agents = _agents(_route(project_root, _modified(path, added=["valore = 1"])))
    assert not {"BestPracticeIdiomatic", "TestingRegression", "SecuritySAST"} & set(agents)


def test_parse_is_strict_by_default():
    with pytest.raises(AvtError) as exc:
        diffs.parse("nessun diff qui\n")
    assert exc.value.code == "DIFF_INVALID"
    with pytest.raises(AvtError):
        diffs.parse("# Pacchetto\n\n## Diff\n```diff\n```\n")
    assert diffs.parse("nessun diff qui\n", strict=False) == []


def _hit(root, agent, text, **kw):
    return agent in _agents(_route(root, text, **kw))


@pytest.mark.parametrize("path, lines", [
    ("a.py", ["for a in xs:", "    for b in ys:", "        use(a, b)"]),
    ("a.py", ["    while lo < hi:"]),
    ("a.py", ["for u in users:", "    if u.id not in res:", "        res.append(u.id)"]),
    ("a.py", ["same = [x for x in xs if x in ys]"]),
    ("a.py", ["pairs = [(a, b) for a in xs for b in ys]"]),
    ("a.py", ["for x in xs:", "", "    # nota", "    first = queue.pop(0)"]),
    ("a.py", ["def depth(node):", "    return 1 + depth(node.next)"]),
    ("a.py", ["def f(n): return n and f(n - 1)"]),
    ("a.py", ["def visit(", "    node,", ") -> None:", "    visit(node.left)"]),
    ("a.py", ["import heapq"]),
    ("a.ts", ["const both = a.filter(x => b.includes(x));"]),
    ("a.ts", ["rows.forEach(r => {", "  r.cells.map(c => c.v);", "});"]),
    ("a.ts", ["rows.map(r => {", "  .5 < r ? cells.map(f) : 0;", "});"]),
    ("a.go", ["outer:", "for i := range xs {", "\tfor j := range ys {"]),
    ("a.go", ["func (t *Tree) Walk(n *Node) {", "\tt.Walk(n.Left)", "}"]),
    ("A.java", ["  int depth(Node n) {", "    return 1 + depth(n.next);", "  }"]),
    ("A.cs", ["  int Depth(Node n)", "  {", "    return 1 + Depth(n.Next);", "  }"]),
    ("a.rs", ["    loop {"]),
    ("min.js", ["x" * 5000]),  # riga troppo lunga da leggere: nel dubbio scatta
])
def test_algorithmic_change_positive(project_root, path, lines):
    _install(project_root)
    assert _hit(project_root, "InductionAlgorithmic", _added(f"src/{path}", *lines))


@pytest.mark.parametrize("path, lines", [
    ("src/a.py", ["for x in xs:", "    total += x.value"]),
    ("src/a.py", ["for x in xs:", "    use(x)", "for y in ys:", "    use(y)"]),
    ("src/a.py", ["for x in xs:", "    use(x)", "if a in b:", "    pass"]),
    ("src/a.py", ["names = [x.name for x in xs]"]),
    ("src/a.py", ["# while waiting, for a in xs for b in ys", "x = 1"]),
    ("src/a.py", ["def a():", "    return 1", "def b():", "    return a()"]),
    ("src/a.py", ["def __init__(self):", "    super().__init__()"]),
    ("src/a.ts", ["const n = xs.filter(ok)", "  .map(f)", "  .some(g);"]),
    ("src/a.ts", ["if (a) {", "  if (b) {", "    go();", "  }", "}"]),
    ("README.md", ["while x:", "import heapq"]),
    ("dati.json", ['"while true": 1', "x" * 5000]),
    ("tests/test_a.py", ["while x:"]),
])
def test_algorithmic_change_negative(project_root, path, lines):
    _install(project_root)
    assert not _hit(project_root, "InductionAlgorithmic", _added(path, *lines))


def test_algorithmic_change_deleted_unparsed_and_tag(project_root):
    _install(project_root)
    gone = "--- a/src/a.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-while x:\n"
    assert not _hit(project_root, "InductionAlgorithmic", gone)
    plain = _added("src/a.py", "x = 1")
    assert not _hit(project_root, "InductionAlgorithmic", plain)
    assert _hit(project_root, "InductionAlgorithmic", plain, tags={"algorithm"})
    bad = _git_quoted('diff --git "a/bad@999.py" "b/bad@999.py"\nnew file mode 100644\n')
    assert _hit(project_root, "InductionAlgorithmic", bad)


@pytest.mark.parametrize("line", [
    "x" * 1900, "def " * 470, "func (" * 310, "a(" * 900, " " * 1900 + "x", "for" * 600,
    "x = 1  # breve",
], ids=["parola", "def", "func", "chiamate", "spazi", "for", "brevi"])
def test_algorithmic_change_cost_is_linear(line):
    """Circa 8 MB per caso, nessuno dei quali fa uscire prima: pochi secondi anche a macchina carica."""
    change = diffs.FileChange("src/a.py", "added", added=[line] * (8_000_000 // len(line)))
    start = time.perf_counter()
    routing.algorithmic_change([change])
    assert time.perf_counter() - start < 20


def test_algorithmic_change_deep_nesting_is_linear():
    lines = [" " * (i % 1900) + f"def f{i}(x):" for i in range(8000)]
    start = time.perf_counter()
    assert not routing.algorithmic_change([diffs.FileChange("src/a.py", "added", added=lines)])
    assert time.perf_counter() - start < 10


@pytest.mark.parametrize("line", [
    "t = datetime.utcnow()", "import pkg_resources", "from distutils.core import setup",
    "const b = new Buffer(10);", "  componentWillMount() {", "ReactDOM.render(<App />, el);",
    "Integer n = new Integer(3);", "b, err := ioutil.ReadAll(r)", "@Deprecated",
])
def test_legacy_positive(project_root, line):
    _install(project_root)
    assert _hit(project_root, "LegacyModernization", _added("src/a.x", line))


def test_legacy_negative_and_tag(project_root):
    _install(project_root)
    for path, line in (("src/a.py", "import importlib"), ("src/a.py", "datetime.now(timezone.utc)"),
                       ("src/a.js", "Buffer.from(x)"), ("README.md", "Deprecated since 2.0"),
                       ("CHANGELOG.MD", "deprecations")):
        assert not _hit(project_root, "LegacyModernization", _added(path, line)), line
    assert _hit(project_root, "LegacyModernization", _added("src/a.py", "x = 1"),
                tags={"deprecated_use"})
    bad = _git_quoted('diff --git "a/bad@999.md" "b/bad@999.md"\nnew file mode 100644\n'
                      '--- /dev/null\n+++ "b/bad@999.md"\n') + "@@ -0,0 +1 @@\n+deprecated\n"
    assert _hit(project_root, "LegacyModernization", bad)


@pytest.mark.parametrize("line", [
    'extern "C" int f(int);', 'pub extern "system" fn f() {}', "use pyo3::prelude::*;",
    "#[pyfunction]", "#[pymodule]", "#[no_mangle]", "#include <pybind11/pybind11.h>",
    "napi_value v;", "Napi::Object init();", "#include <node_api.h>",
    'System.loadLibrary("x");', '[DllImport("k")]', '[LibraryImport("k")]',
    "await WebAssembly.instantiate(b);", "JNIEXPORT void f();", "import ctypes",
])
def test_interop_positive(project_root, line):
    _install(project_root)
    assert _hit(project_root, "LanguageInteroperability", _added("src/a.x", line))


def test_interop_negative(project_root):
    _install(project_root)
    text = _added("src/a.x", "extern int counter;", "import java.util.List;", "from x import y")
    assert not _hit(project_root, "LanguageInteroperability", text)


@pytest.mark.parametrize("folder", ["", "app/src/"])
@pytest.mark.parametrize("path", ["locales/it.json", "locale/it/a.mo", "i18n/it.yaml",
                                  "lang/it/a.php", "translations/it.json", "app_it.arb", "it.po"])
def test_localization_language_files(project_root, folder, path):
    _install(project_root)
    agents = _agents(_route(project_root, _modified(folder + path, added=['"a": "b"'])))
    assert "Localization" in agents and "AccessibilityUX" not in agents


@pytest.mark.parametrize("path", ["src/language.py", "locales.py", "src/lang.json", "a/report.poc"])
def test_localization_negative(project_root, path):
    _install(project_root)
    assert not _hit(project_root, "Localization", _modified(path, added=["x"]))


def test_cli_new_tags(project_root, run_script):
    _install(project_root)
    package = project_root / "p.diff"
    package.write_text(_added("src/a.py", "x = 1"), encoding="utf-8")
    code, out = run_script(SCRIPT, "route", "--diff", str(package),
                           "--tags", "algorithm,deprecated_use")
    assert code == 0
    assert {"InductionAlgorithmic", "LegacyModernization"} <= {r["agent"] for r in out["reviewers"]}


@pytest.mark.parametrize("path, line, agent", [
    ("srv/pool.go", "go func() { ch <- 1 }()", "ResourceConcurrency"),
    ("srv/pool.go", "var mu sync.Mutex", "ResourceConcurrency"),
    ("web/views.py", "Order.objects.filter(open=True)", "DatabaseOptimizer"),
    ("alembic/versions/01_a.py", "op.add_column('o', c)", "DatabaseOptimizer"),
    ("Dockerfile.prod", "FROM alpine:3", "CICDRelease"),
    ("Containerfile", "FROM alpine:3", "CICDRelease"),
    ("src/App.svelte", "<h1>Ciao</h1>", "AccessibilityUX"),
    ("messages/it.json", '{"a": "b"}', "Localization"),
    ("app/prompts/riassunto.md", "Riassumi il documento che segue.", "SecuritySAST"),
    ("app/prompts/riassunto.md", "Riassumi il documento che segue.", "TestingRegression"),
    ("infra/ansible/site.yml", "- hosts: web", "CICDRelease"),
    ("roles/nginx/tasks/main.yml", "- ansible.builtin.service:", "CICDRelease")])
def test_real_files_reach_their_reviewer(project_root, path, line, agent):
    _install(project_root)
    assert agent in _agents(_route(project_root, _modified(path, added=[line])))


def test_documentation_that_names_an_api_calls_nobody(project_root):
    _install(project_root)
    lines = ["json.dumps(x)", "async def f():", "import distutils"]
    called = set(_agents(_route(project_root, _modified("README.md", added=lines))))
    assert not called & {"ResourceConcurrency", "DataEncodingFormat", "LegacyModernization"}
