"""`authz-matrix.py`: matrice ruoli × risorse dei requisiti confrontata con i test."""
import os
import time

import pytest

from avt import authz
from avt.errors import AvtError
from reqfactory import EXAMPLE_REQ, make_requirements, write_requirements

SCRIPT = "skills/security-engineering/scripts/authz-matrix.py"
REQS = ".team-memory/progetto/requisiti/requisiti.md"
MATRIX = """### Matrice ruoli × risorse

| Risorsa | Amministratore | Cliente |
|---|---|---|
| ordini: esporta | consentito | negato |
| ordini: leggi | sì | solo propri |
"""
COMPLETE = """
# authz: amministratore | ordini: esporta | consentito
def test_admin_exports():
    pass

def test_customer_denied():
    # authz: Cliente | Ordini:  esporta | negato
    pass

def test_read():
    \"\"\"authz: amministratore | ordini: leggi | consentito\"\"\"

def test_own():
    # authz: cliente | ordini: leggi | consentito
    # authz: cliente | ordini: leggi | negato
    pass
"""


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _project(root, matrix=MATRIX, tests=COMPLETE, name="tests/test_authz.py"):
    write_requirements(root, make_requirements(bodies={"Utenti e attori": matrix}))
    _write(root, name, tests)


def _codes(details, severity=None):
    return [d.code for d in details if severity in (None, d.severity)]


def test_complete_matrix_passes(project_root):
    _project(project_root)
    status, extra, details = authz.check(project_root, REQS, "tests")
    assert (status, details) == ("pass", [])
    assert extra["pairs"] == 4 and extra["covered"] == 4


def test_each_missing_side_is_reported(project_root):
    _project(project_root, tests=COMPLETE.replace(
        "    # authz: cliente | ordini: leggi | negato\n", "").replace(
        "# authz: amministratore | ordini: esporta | consentito\n", ""))
    status, extra, details = authz.check(project_root, REQS, "tests")
    assert status == "fail" and _codes(details) == ["ROLE_RESOURCE_UNTESTED"] * 2
    assert "consentito" in details[0].message and "negato" in details[1].message
    assert extra["covered"] == 2


@pytest.mark.parametrize("cell", ["", "—", "?", "forse"])
def test_undeclared_permission_is_denied_and_reported(project_root, cell):
    matrix = MATRIX.replace("| consentito | negato |", f"| consentito | {cell} |")
    _project(project_root, matrix)
    status, extra, details = authz.check(project_root, REQS, "tests")
    assert _codes(details) == ["AUTHZ_UNDECLARED"]
    assert extra["matrix"][1]["expected"] == "negato"
    assert status == ("fail" if cell in ("?", "forse") else "pass")
    # un test che lo considera permesso contraddice la matrice
    _write(project_root, "tests/test_b.py",
           "def test_x():\n    # authz: cliente | ordini: esporta | consentito\n    pass\n")
    status, _, details = authz.check(project_root, REQS, "tests")
    assert status == "fail" and "AUTHZ_CONFLICT" in _codes(details, "error")


def test_short_row_is_denied(project_root):
    _project(project_root, MATRIX.replace("| consentito | negato |", "| consentito |"))
    _, extra, details = authz.check(project_root, REQS, "tests")
    assert _codes(details) == ["AUTHZ_UNDECLARED"]
    assert extra["matrix"][1]["expected"] == "negato"


def test_test_for_an_undeclared_pair(project_root):
    _project(project_root, tests=COMPLETE + """
def test_other():
    # authz: ospite | ordini: leggi | consentito
    # authz: ospite | fatture | negato
    pass
""")
    status, _, details = authz.check(project_root, REQS, "tests")
    assert status == "fail"
    assert _codes(details, "error") == ["AUTHZ_CONFLICT"]
    assert _codes(details, "warning") == ["AUTHZ_UNDECLARED"]


def test_actor_without_a_column(project_root):
    req = EXAMPLE_REQ.replace("amministratore\n", "amministratore, magazziniere\n", 1)
    write_requirements(project_root, make_requirements(
        reqs=(req,), bodies={"Utenti e attori": MATRIX}))
    _write(project_root, "tests/test_authz.py", COMPLETE)
    status, _, details = authz.check(project_root, REQS, "tests")
    assert status == "pass" and _codes(details) == ["AUTHZ_UNDECLARED"]
    assert "magazziniere" in details[0].message


def test_marker_must_belong_to_a_running_test(project_root):
    _project(project_root, tests="""
# authz: amministratore | ordini: esporta | consentito

X = "authz: cliente | ordini: esporta | negato"

@pytest.mark.skip(reason="rotto")
def test_a():
    # authz: amministratore | ordini: leggi | consentito
    pass
""")
    status, extra, details = authz.check(project_root, REQS, "tests")
    assert status == "fail" and _codes(details, "error") == ["ROLE_RESOURCE_UNTESTED"] * 5
    assert _codes(details, "warning") == ["AUTHZ_MARKER_INVALID"] * 2  # commento staccato e testo
    assert extra["skipped_tests"] == 1


def test_javascript_markers(project_root):
    text = "\n".join(
        f"it('authz: {role} | {res} | {out}', () => {{}});" for role, res, out in [
            ("amministratore", "ordini: esporta", "consentito"),
            ("cliente", "ordini: esporta", "negato"),
            ("amministratore", "ordini: leggi", "allow"), ("cliente", "ordini: leggi", "allow"),
            ("cliente", "ordini: leggi", "deny")])
    _project(project_root, tests=text, name="tests/a.test.ts")
    assert authz.check(project_root, REQS, "tests")[0] == "pass"
    _write(project_root, "tests/a.test.ts", text.replace("it(", "it.skip("))
    assert authz.check(project_root, REQS, "tests")[0] == "fail"


def test_requirement_ids_are_not_markers(project_root):
    _project(project_root, tests="def test_REQ_0001():\n    pass  # REQ-0002\n")
    _, extra, _ = authz.check(project_root, REQS, "tests")
    assert extra["covered"] == 0


def test_unreadable_marker(project_root):
    _project(project_root, tests=COMPLETE + "\ndef test_z():\n    # authz: cliente | x | boh\n    pass\n")
    status, _, details = authz.check(project_root, REQS, "tests")
    assert status == "pass" and _codes(details) == ["AUTHZ_MARKER_INVALID"]


@pytest.mark.parametrize("matrix", ["Nessuna tabella.", "```\n" + MATRIX + "```\n"])
def test_no_matrix_is_not_run(project_root, matrix):
    _project(project_root, matrix)
    status, _, details = authz.check(project_root, REQS, "tests")
    assert (status, _codes(details)) == ("not_run", ["AUTHZ_MATRIX_MISSING"])


@pytest.mark.parametrize("matrix", [
    "### Matrice ruoli × risorse\n\ntesto\n",
    "### Matrice ruoli × risorse\n\n| Risorsa | A |\n|---|---|\n",
    "### Matrice ruoli × risorse\n\n| Risorsa |\n|---|\n| x |\n",
    "### Matrice ruoli × risorse\n\n| Risorsa | A | a |\n|---|---|---|\n| x | no | no |\n",
    "### Matrice ruoli × risorse\n\n| Risorsa | A |\n|---|---|\n| x | no |\n| X | sì |\n",
    "### Matrice ruoli × risorse\n\n| Risorsa | A |\n|---|---|\n| | no |\n",
])
def test_broken_matrix_fails(project_root, matrix):
    _project(project_root, matrix)
    status, _, details = authz.check(project_root, REQS, "tests")
    assert status == "fail" and "AUTHZ_MATRIX_INVALID" in _codes(details, "error")


def test_huge_matrix(project_root):
    roles = "|".join(f"r{i}" for i in range(300))
    rows = "\n".join(f"| s{i} | no |" for i in range(300))
    _project(project_root, f"### Matrice ruoli\n\n| Risorsa |{roles}|\n|{'---|' * 301}\n{rows}\n")
    with pytest.raises(AvtError) as exc:
        authz.check(project_root, REQS, "tests")
    assert exc.value.code == "INPUT_TOO_LARGE"


@pytest.mark.parametrize("name,unit", [
    ("tests/test_a.py", "# authz:a|b|\n"), ("tests/test_a.py", "authz:a|b|"),
    ("tests/test_a.py", "authz:" + " " * 199 + "|"),
    ("tests/a.test.ts", "authTest('authz: a | b | negato')('x');"), ("tests/a.test.ts", "f('a')("),
    ("tests/a.test.ts", "describe.skip('a', () => { // authz: a | b | negato\n"),
    ("tests/A.java", "@Test void a() { // authz: a | b | negato\n } @A.b.c ")])
def test_hostile_test_file_is_linear(project_root, name, unit):
    """Otto volte il testo: tempo lineare circa 8 volte, quadratico 64."""
    def cost(times):
        _project(project_root, tests=("# " if name.endswith(".py") else "") + unit * times,
                 name=name)
        best = float("inf")
        for _ in range(3):
            start = time.process_time()
            authz.check(project_root, REQS, "tests")
            best = min(best, time.process_time() - start)
        return best
    small = cost(1_000)
    assert cost(8_000) < 24 * max(small, 0.02)


def test_bad_paths(project_root, tmp_path):
    _project(project_root)
    for tests, code in (("assente", "PATH_NOT_FOUND"), ("../fuori", "INPUT_OUTSIDE_ROOT")):
        with pytest.raises(AvtError) as exc:
            authz.check(project_root, REQS, tests)
        assert exc.value.code == code
    with pytest.raises(AvtError) as exc:
        authz.check(project_root, "no.md", "tests")
    assert exc.value.code == "REQUIREMENTS_NOT_FOUND"


def test_linked_test_is_not_read(project_root, tmp_path):
    _project(project_root, tests="x = 1\n")
    _write(tmp_path, "fuori/test_a.py", COMPLETE)
    try:
        os.symlink(tmp_path / "fuori/test_a.py", project_root / "tests/test_link.py")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    _, extra, details = authz.check(project_root, REQS, "tests")
    assert extra["covered"] == 0 and "FILE_SKIPPED" in _codes(details)


def test_script(project_root, run_script):
    _project(project_root)
    args = ("--requirements", REQS, "--tests", "tests")
    code, out = run_script(SCRIPT, *args)
    assert (code, out["status"]) == (0, "pass")
    _write(project_root, "tests/test_authz.py", "")
    code, out = run_script(SCRIPT, *args)
    assert (code, out["status"]) == (1, "fail")
    code, out = run_script(SCRIPT)
    assert (code, out["details"][0]["code"]) == (2, "ARGS_INVALID")


# ---------------------------------------------------------------- test che non provano niente

ONE = """### Matrice ruoli × risorse

| Risorsa | Admin |
|---|---|
| ordini | consentito |
"""
MARK = "authz: admin | ordini | consentito"
PY = f"def test_a():\n    # {MARK}\n    assert 1\n"
JS = f"it('a', () => {{\n  // {MARK}\n}});\n"
JAVA = f"void a() {{\n    // {MARK}\n  }}\n"


def _covered(root, text, name):
    _project(root, ONE, text, name)
    status, extra, _ = authz.check(root, REQS, "tests")
    assert (status == "pass") == (extra["covered"] == 1)
    return extra["covered"] == 1


def _indent(text):
    return "".join(f"    {line}\n" for line in text.splitlines())


@pytest.mark.parametrize("text", [
    "pytestmark = pytest.mark.skip(reason='x')\n" + PY,
    "pytestmark = [pytest.mark.slow, pytest.mark.skipif(True, reason='x')]\n" + PY,
    "@pytest.mark.skip(\n    reason='x',\n)\n" + PY,
    "@pytest.mark.skip\n@pytest.mark.parametrize('a', [\n    1,\n])\n" + PY,
    "@pytest.mark.skipif(True, reason='x')\n" + PY, "@unittest.skipIf(True, 'x')\n" + PY,
    "@unittest.skipUnless(DB, 'x')\n" + PY, "@pytest.mark.xfail\n" + PY,
    "needs_db = pytest.mark.skipif(not DB, reason='x')\n@needs_db\n" + PY,
    "@pytest.mark.skip\nclass TestX:\n" + _indent(PY),
    "class TestX:\n    pytestmark = pytest.mark.skip\n" + _indent(PY),
    "class TestX:\n    __test__ = False\n" + _indent(PY),
    "class Helper:\n" + _indent(PY),
    "class TestX(TestCase):\n    def setUp(self):\n        self.skipTest('x')\n" + _indent(PY),
    "import pytest\npytest.skip('x', allow_module_level=True)\n" + PY,
    "import pytest as pt\n" + PY + "    pt.skip('x')\n",
    "from pytest import skip\n" + PY + "    skip('x')\n",
    "@pytest.fixture(autouse=True)\ndef db():\n    pytest.skip('x')\n" + PY,
    PY + "\ndef test_a():\n    pass\n",
    "def helper():\n    # " + MARK + "\n    pass\n"])
def test_python_tests_that_do_not_run(project_root, text):
    assert not _covered(project_root, text, "tests/test_a.py")


@pytest.mark.parametrize("text", [
    PY, "class TestX:\n" + _indent(PY), "class Ordini(TestCase):\n" + _indent(PY),
    PY + "    q.skip(3)\n", "@pytest.mark.skip\ndef test_b():\n    pass\n\n" + PY,
    "class TestY:\n    pytestmark = pytest.mark.skip\n\n" + PY])
def test_python_tests_that_run(project_root, text):
    assert _covered(project_root, text, "tests/test_a.py")


@pytest.mark.parametrize("text", [
    "describe.skip('g', () => {\n" + JS + "});", "xdescribe('g', () => {\n" + JS + "});",
    "describe('g', () => { describe.skip('h', () => {\n" + JS + "}); });",
    "describe.skipIf(ci)('g', () => {\n" + JS + "});", "maybe('g', () => {\n" + JS + "});",
    "describe\n  .skip('g', () => {\n" + JS + "});",
    "describe.skip(Ordini, () => {\n" + JS + "});",
    "describe('g', { skip: true }, () => {\n" + JS + "});",
    JS.replace("it(", "it.skip("), JS.replace("it(", "it.failing("), JS.replace("it(", "xit("),
    JS.replace("it(", "it.skipIf(true)("), JS.replace("it(", "it\n .skip("),
    JS.replace("it(", "it.todo("), JS.replace("// ", "test.skip(); // "),
    JS.replace("// ", "this.skip(); // "),
    "describe('g', () => { beforeEach(() => { test.skip(ci, 'x'); });\n" + JS + "});",
    f"// {MARK}\n" + "it.skip('a', () => {}); it('b', () => {});",
    f"function helper() {{\n  // {MARK}\n}}"])
def test_javascript_tests_that_do_not_run(project_root, text):
    assert not _covered(project_root, text, "tests/a.test.ts")


@pytest.mark.parametrize("text", [
    JS, "describe('g', () => {\n" + JS + "});", JS.replace("// ", "q.skip(3); // "),
    "// vedi .skip di prima\n" + JS, f"it('usa users.skip {MARK}', () => {{}});",
    "describe.each([1, 2])('g %d', () => {\n" + JS + "});",
    "[1, 2].forEach((n) => {\n" + JS + "});", "it.skip('b', () => {});\n" + JS,
    JS.replace("// ", "await db.find({ skip: 3 }); // ")])
def test_javascript_tests_that_run(project_root, text):
    assert _covered(project_root, text, "tests/a.test.ts")


@pytest.mark.parametrize("name,text", [
    ("A.java", "@Disabled\nclass A {\n  @Test\n  " + JAVA + "}"),
    ("A.java", "class A {\n  @Disabled(\"x\")\n  @Test\n  " + JAVA + "}"),
    ("A.java", "class A {\n  @Test(enabled = false)\n  " + JAVA + "}"),
    ("A.java", "class A {\n  " + JAVA + "}"),
    ("A.java", "class A {\n  @Test\n  " + JAVA.replace("//", "assumeTrue(db); //") + "}"),
    ("A.java", "class A {\n  @BeforeEach void s() { Assumptions.assumeTrue(db); }\n  @Test\n  "
     + JAVA + "}"),
    ("a_test.go", f"func helper() {{\n  // {MARK}\n}}"),
    ("a_test.go", f"func TestA(t *testing.T) {{\n  t.Skip()\n  // {MARK}\n}}"),
    ("a.go", f"func TestA(t *testing.T) {{\n  // {MARK}\n}}"),
    ("a.rs", f"#[test]\n#[ignore]\nfn a() {{\n  // {MARK}\n}}"),
    ("a.rs", f"fn a() {{\n  // {MARK}\n}}"),
    ("A.cs", f"class A {{\n  [Fact(Skip = \"x\")]\n  public void B() {{\n  // {MARK}\n}} }}"),
    ("A.php", f"<?php class A {{ function testA() {{ $this->markTestSkipped();\n// {MARK}\n}} }}"),
    ("A.swift", f"class A {{ func testA() throws {{ throw XCTSkip()\n// {MARK}\n}} }}")])
def test_other_languages_that_do_not_run(project_root, name, text):
    assert not _covered(project_root, text, f"tests/{name}")


@pytest.mark.parametrize("name,text", [
    ("A.java", "class A {\n  void helper() {}\n  @Test\n  " + JAVA + "}"),
    ("A.java", "class A {\n  @ParameterizedTest\n  @ValueSource(ints = {1, 2})\n  " + JAVA + "}"),
    ("A.kt", f"class A {{\n  @Test\n  fun `{MARK}`() {{}}\n}}"),
    ("a_test.go", f"func TestA(t *testing.T) {{\n  // {MARK}\n}}"),
    ("a.rs", f"mod tests {{\n  #[tokio::test]\n  async fn a() {{\n  // {MARK}\n}} }}"),
    ("A.cs", f"class A {{\n  [Fact]\n  public void B() {{ x.Skip(3);\n  // {MARK}\n}} }}"),
    ("A.php", f"<?php class A {{ function testA() {{\n// {MARK}\n}} }}"),
    ("A.swift", f"class A {{ func testA() {{\n// {MARK}\n}} }}")])
def test_other_languages_that_run(project_root, name, text):
    assert _covered(project_root, text, f"tests/{name}")


@pytest.mark.parametrize("more", [
    "\n#### Fatture\n\n| Risorsa | Admin |\n|---|---|\n| fatture | negato |\n",
    "\ntesto\n\n| Risorsa | Admin |\n|---|---|\n| fatture | negato |\n",
    "\nRisorsa | Admin\n--- | ---\nfatture | negato\n", "fatture | negato |\n",
    "\n````\n```\n````\n\n| Risorsa | Admin |\n|---|---|\n| fatture | negato |\n"])
def test_every_table_of_the_section_is_read(project_root, more):
    _project(project_root, ONE + more, PY, "tests/test_a.py")
    status, extra, details = authz.check(project_root, REQS, "tests")
    assert (status, extra["pairs"], _codes(details, "error")) == ("fail", 2, ["ROLE_RESOURCE_UNTESTED"])


@pytest.mark.parametrize("more", ["\n| fatture | negato |\n", "\n| Ruolo | fatture |\n|---|---|\n| admin | no |\n"])
def test_loose_rows_and_transposed_tables(project_root, more):
    _project(project_root, ONE + more, PY, "tests/test_a.py")
    status, _, details = authz.check(project_root, REQS, "tests")
    assert status == "fail" and _codes(details, "error") == ["AUTHZ_MATRIX_INVALID"]


# ---------------------------------------------------------------- solo forme riconosciute per intero

SKIP_DB = "@pytest.fixture\ndef db():\n    pytest.skip('x')\n"


@pytest.mark.parametrize("text", [
    SKIP_DB + "@pytest.mark.usefixtures('db')\n" + PY,
    SKIP_DB + "@pytest.mark.usefixtures('db')\nclass TestX:\n" + _indent(PY),
    SKIP_DB + "@pytest.fixture\ndef c(db):\n    return 1\n" + PY.replace("test_a()", "test_a(c)"),
    "@pytest.fixture(name='db')\ndef _db():\n    pytest.skip('x')\n" + PY.replace("()", "(db)"),
    "def need():\n    pytest.skip('x')\n" + PY + "    need()\n",
    "def need():\n    pytest.skip('x')\ndef more():\n    need()\n" + PY + "    more()\n",
    "class TestX:\n    def need(self):\n        pytest.skip('x')\n"
    + _indent(PY.replace("()", "(self)") + "    self.need()\n"),
    "def test_o():\n" + _indent(PY), "def helper():\n" + _indent(PY),
    PY + "del test_a\n", PY + "test_a = None\n", PY + "test_a.__test__ = False\n",
    PY + "from x import test_a\n", "class TestX:\n" + _indent(PY) + "del TestX\n",
    "class OrdiniMixin(object):\n" + _indent(PY), "class Ordini(Base):\n" + _indent(PY),
    "class TestX:\n    def __init__(self):\n        pass\n" + _indent(PY),
    "class Aiuto:\n    class TestX:\n" + _indent(_indent(PY)),
    "if False:\n" + _indent(PY), "if DB:\n" + _indent(PY), "for x in y:\n" + _indent(PY),
    "from pytest import mark\n@mark.skip\n" + PY, "@requires_db\n" + PY,
    "@pytest.mark.parametrize('a', [])\n" + PY.replace("()", "(a)"),
    "@pytest.mark.parametrize('a', [pytest.param(1, marks=pytest.mark.skip)])\n" + PY,
    PY + "    yield 1\n"])
def test_python_forms_that_do_not_count(project_root, text):
    assert not _covered(project_root, text, "tests/test_a.py")


@pytest.mark.parametrize("text", [
    "CASI = [1, pytest.param(2, marks=pytest.mark.skip)]\n@pytest.mark.parametrize('a', CASI)\n" + PY,
    "@pytest.mark.parametrize('a', [1, pytest.param(2, marks=pytest.mark.skip)])\n" + PY,
    "@pytest.mark.parametrize('a', RUOLI, ids=str)\n" + PY,
    "lento = pytest.mark.slow\n@lento\n@mock.patch('a.b')\n" + PY,
    "pytestmark = [pytest.mark.django_db]\n" + PY, SKIP_DB + PY,
    "class Base(TestCase):\n    pass\nclass Ordini(Base):\n" + _indent(PY),
    "class TestX:\n    class TestY:\n" + _indent(_indent(PY)),
    "try:\n    import x\nexcept ImportError:\n    x = None\n" + PY,
    "if sys.version_info >= (3, 8):\n" + _indent(PY),
    "def need():\n    pytest.skip('x')\ndef test_b():\n    need()\n" + PY])
def test_python_forms_that_count(project_root, text):
    assert _covered(project_root, text, "tests/test_a.py")


@pytest.mark.parametrize("name", ["tests/helpers.py", "tests/conftest.py"])
def test_python_file_that_is_not_collected(project_root, name):
    assert not _covered(project_root, PY, name)


def _in(head, tail="});"):
    return f"{head}\n{JS}{tail}\n"


@pytest.mark.parametrize("text", [
    f"it('{MARK}');\n", f"describe('g', () => {{\n  // {MARK}\n  it('a')\n  it('b', () => {{}});\n}});",
    JS.replace("// ", "test.fail(); // "), JS.replace("// ", "test.fail(ci, 'x'); // "),
    JS.replace("});", "}, { skip: true });"), JS.replace("});", "}, OPZIONI);"),
    JS.replace("() =>", "opzioni, () =>"), JS.replace("() =>", "{ ...opzioni }, () =>"),
    JS.replace("() =>", "{ 'skip': true }, () =>"),
    JS.replace("() =>", "withUser(() =>").replace("});", "}));"),
    _in("(ci ? describe : describe.skip)('g', () => {"), _in("describe['skip']('g', () => {"),
    _in("const d = describe.skip;\nd('g', () => {"), _in("withServer((s) => {"),
    _in("if (process.env.DB) {", "}"), "if (ci)\n" + JS, "ci && " + JS, "ci &&\n" + JS,
    _in("function prove() {", "}"), _in("RUOLI.forEach((r) => {"), _in("[].forEach((r) => {"),
    _in("for (const r of ruoli) {", "}"), _in("it('b', () => {"),
    "const it = ci ? base.it : base.it.skip;\n" + JS, "import { skip as it } from './x';\n" + JS,
    "import { appTest } from './x';\n" + JS.replace("it(", "appTest("),
    "it.each([])" + JS.removeprefix("it"), "it.only('b', () => {});\n" + JS,
    "fdescribe('g', () => {});\n" + JS,
    JS.replace("() =>", "(prova) =>").replace("// ", "prova.skip(); // "),
    "function serve(t) { t.skip(); }\n" + JS])
def test_javascript_forms_that_do_not_count(project_root, text):
    assert not _covered(project_root, text, "tests/a.test.ts")


@pytest.mark.parametrize("text", [
    JS.replace("() =>", "{ timeout: 10, skip: false }, async () =>"),
    JS.replace("});", "}, 60 * 1000);"), JS.replace("});", "}, TIMEOUT_MS);"),
    JS.replace("() =>", "function ()"), JS.replace("() =>", "async ({ page }, info): Promise<void> =>"),
    "it.each([{ skip: 1, take: 2 }])" + JS.removeprefix("it").replace("()", "({ skip })"),
    "it.each(casi)" + JS.removeprefix("it"), "import x from 'y'\nseed()\n" + JS,
    _in("describe(Ordini.name, function () {"), _in("test.describe('g', () => {\n  test.use({ a: 1 });"),
    _in("for (const r of ['admin', 'x']) {", "}"), f"describe('g', () => it('{MARK}', () => {{}}));",
    "const test = base.extend({ a: 1 });\n" + JS.replace("it(", "test("),
    "const it2 = test.extend({ a: 1 });\n" + JS.replace("it(", "it2("),
    "const test = require('node:test');\nawait " + JS.replace("it(", "test("),
    _in("describe.only('g', () => {") + "it('b', () => {});", "it.only('b', () => {});\nit.only"
    + JS.removeprefix("it"), JS.replace("// ", "const o = { skip: true }; pagina.skip(); // ")])
def test_javascript_forms_that_count(project_root, text):
    assert _covered(project_root, text, "tests/a.test.ts")


@pytest.mark.parametrize("name,runs", [
    ("tests/aiuto.ts", False), ("tests/a.spec.ts", True), ("tests/__tests__/a.ts", True), ("tests/a.cy.js", True), ("tests/test-a.js", True)])
def test_javascript_file_names(project_root, name, runs):
    assert _covered(project_root, JS, name) is runs


def test_dart_files(project_root):
    body = f"  test('a', () async {{\n    // {MARK}\n  }}, timeout: x);\n"
    group = f"void main() {{\n group('g', () {{\n{body} }});\n}}\n"
    assert _covered(project_root, group, "tests/a_test.dart")
    for text in (group.replace("timeout: x", "skip: 'rotto'"), "@Skip('x')\n" + group):
        assert not _covered(project_root, text, "tests/a_test.dart")


GO_SUITE = f"func (s *Ordini) TestA() {{\n  // {MARK}\n}}\n"
GO_RUN = "func TestOrdini(t *testing.T) { suite.Run(t, new(Ordini)) }\n"


@pytest.mark.parametrize("name,text", [
    ("A.cs", "class A {\n#if false\n  [Fact]\n  public " + JAVA + "#endif\n}"),
    ("A.cs", "class A {\n#if DB\n  int x;\n#else\n  [Fact]\n  public " + JAVA + "#endif\n}"),
    ("a.rs", f"#[cfg(feature = \"db\")]\nmod t {{\n  #[test]\n  fn a() {{\n  // {MARK}\n}} }}"),
    ("a_test.go", f"//go:build integration\n\nfunc TestA(t *testing.T) {{\n  // {MARK}\n}}"),
    ("A.java", "class A {\n  void serve() { assumeTrue(db); }\n  @Test\n  "
     + JAVA.replace("//", "serve(); //") + "}"),
    ("a_test.go", "func need(t *testing.T) { t.Skip() }\nfunc more(t *testing.T) { need(t) }\n"
     f"func TestA(t *testing.T) {{\n  more(t)\n  // {MARK}\n}}"),
    ("A.java", "class A {\n  private boolean ok() { assumeTrue(db); return true; }\n  @Test\n  "
     + JAVA + "}"),
    ("A.java", "abstract class A {\n  @Test\n  " + JAVA + "}"),
    ("a_test.go", GO_SUITE), ("a_test.go", GO_SUITE.replace("TestA()", "aiuto()") + GO_RUN),
    ("a_test.go", "func (s *Ordini) SetupTest() { s.T().Skip() }\n" + GO_SUITE + GO_RUN)])
def test_other_languages_forms_that_do_not_count(project_root, name, text):
    assert not _covered(project_root, text, f"tests/{name}")


@pytest.mark.parametrize("name,text", [
    ("a_test.go", GO_SUITE + GO_RUN), ("a_test.go", GO_SUITE + GO_RUN.replace(
        "new(Ordini)", "&Ordini{db: x}")),
    ("a_test.go", "func need(t *testing.T) { t.Skip() }\n"
     f"func TestB(t *testing.T) {{ need(t) }}\nfunc TestA(t *testing.T) {{\n  // {MARK}\n}}"),
    ("a.rs", f"#[cfg(test)]\nmod t {{\n  #[test]\n  fn a() {{\n  // {MARK}\n}} }}"),
    ("A.java", "import static org.junit.Assume.assumeTrue;\nclass A {\n  @Test\n  " + JAVA
     + "  @Test\n  void b() { assumeTrue(db); }\n}")])
def test_other_languages_forms_that_count(project_root, name, text):
    assert _covered(project_root, text, f"tests/{name}")


def test_marker_of_an_unrecognized_test_is_declared(project_root):
    text = (f"class A {{\n  [TestCase(\"a\", ExpectedResult = 1)]\n  public int B(string r)\n  {{\n"
            f"    // {MARK}\n    return 1;\n  }}\n}}")
    _project(project_root, ONE, text, "tests/A.cs")
    status, extra, details = authz.check(project_root, REQS, "tests")
    assert (status, extra["covered"], extra["skipped_tests"]) == ("fail", 0, 0)
    found = [d for d in details if d.code == "AUTHZ_MARKER_INVALID"]
    assert [(d.severity, d.where) for d in found] == [("warning", "tests/A.cs:5")]
    assert "nessun test riconosciuto" in found[0].message
