"""`trace-tests.py` e `acceptance-report.py`: requisiti, test che li citano, esiti JUnit."""
import os
import subprocess
import time

import pytest
from reqfactory import EXAMPLE_NFR, make_requirements, write_requirements

from avt import acceptance, junit, testsrc
from avt.errors import AvtError

TRACE = "skills/acceptance-traceability/scripts/trace-tests.py"
REPORT = "skills/acceptance-traceability/scripts/acceptance-report.py"
REQS = ".team-memory/progetto/requisiti/requisiti.md"


def _req(number, priority="Must", state="approvato"):
    line = f"- **Priorità:** {priority}\n" if priority else ""
    return (f"### REQ-{number:04d} — Titolo {number}\n{line}- **Criteri di accettazione:**\n"
            f"  - Dato A, quando B, allora C{number}.\n- **Stato:** {state}\n")


def _doc(root, *reqs, nfrs=()):
    write_requirements(root, make_requirements(reqs=reqs, nfrs=nfrs))


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _case(name, inner="", classname="tests.test_a", **attrs):
    more = "".join(f' {k}="{v}"' for k, v in attrs.items())
    return f'<testcase classname="{classname}" name="{name}"{more}>{inner}</testcase>'


def _results(root, *cases, name="esiti.xml"):
    _write(root, name, "<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>")


def _trace(root, results=("esiti.xml",), tests="tests"):
    return acceptance.trace(root, REQS, tests, list(results))


def _codes(details):
    return [d.code for d in details]


def _outcomes(extra):
    return {row.req.id: row.outcome for row in extra["rows"]}


# ---------------------------------------------------------------- esiti

def test_green_test_covers(project_root):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_ok():\n    assert True\n")
    _results(project_root, _case("test_REQ_0001_ok"))
    status, extra, details = _trace(project_root)
    assert (status, details) == ("pass", []) and _outcomes(extra) == {"REQ-0001": "coperto"}


@pytest.mark.parametrize("inner,code,outcome", [
    ("<skipped/>", "REQ_NOT_COVERED", "saltato"),
    ("<failure/>", "REQ_TEST_FAILING", "fallito"),
    ("<error/>", "REQ_TEST_FAILING", "fallito"),
    ("<failure/><skipped/>", "REQ_TEST_FAILING", "fallito"),
])
def test_skipped_or_failed_does_not_cover(project_root, inner, code, outcome):
    _doc(project_root, _req(1), _req(2))
    _write(project_root, "tests/test_a.py",
           "def test_REQ_0001_a(): pass\ndef test_REQ_0002_b(): pass\n")
    _results(project_root, _case("test_REQ_0001_a", inner), _case("test_REQ_0002_b"))
    status, extra, details = _trace(project_root)
    assert status == "fail" and _codes(details) == [code]
    assert _outcomes(extra) == {"REQ-0001": outcome, "REQ-0002": "coperto"}


def test_one_red_test_wins_over_a_green_one(project_root):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py",
           "def test_REQ_0001_a(): pass\ndef test_REQ_0001_b(): pass\n")
    _results(project_root, _case("test_REQ_0001_a"), _case("test_REQ_0001_b", "<failure/>"))
    status, _, details = _trace(project_root)
    assert status == "fail" and _codes(details) == ["REQ_TEST_FAILING"]


@pytest.mark.parametrize("attr", ["notrun", "disabled", "inconclusive"])
def test_status_attribute_is_not_green(project_root, attr):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\ndef test_b(): pass\n")
    _results(project_root, _case("test_REQ_0001_a", status=attr), _case("test_b"))
    assert _outcomes(_trace(project_root)[1]) == {"REQ-0001": "saltato"}


def test_priorities(project_root):
    _doc(project_root, _req(1), _req(2, "Should"), _req(3, "Won't"), _req(4, "Must", "rimosso"),
         _req(5, None), nfrs=(EXAMPLE_NFR,))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _results(project_root, _case("test_REQ_0001_a"))
    status, extra, details = _trace(project_root)
    assert status == "fail"
    assert [(d.severity, d.message[:8]) for d in details] == [
        ("warning", "REQ-0002"), ("error", "REQ-0005"), ("warning", "NFR-0004")]
    assert "REQ-0004" not in _outcomes(extra)


def test_optional_requirements_only_warn(project_root):
    _doc(project_root, _req(1), _req(2, "Could"))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _results(project_root, _case("test_REQ_0001_a"))
    status, _, details = _trace(project_root)
    assert status == "pass" and _codes(details) == ["REQ_NOT_COVERED"]


def test_orphans(project_root):
    _doc(project_root, _req(1), _req(2, state="rimosso"))
    _write(project_root, "tests/test_a.py",
           "def test_REQ_0001_a(): pass\n# REQ-0002\ndef test_b(): pass\n"
           "def test_REQ_0099_c(): pass\n")
    _results(project_root, _case("test_REQ_0001_a"))
    status, extra, details = _trace(project_root)
    assert status == "pass" and _codes(details) == ["ORPHAN_TEST"] * 2
    assert {d.severity for d in details} == {"warning"}
    assert [d.where for d in details] == ["tests/test_a.py:3", "tests/test_a.py:4"]


# ---------------------------------------------------------------- citazioni nei commenti

def test_comments_link_to_their_test_only(project_root):
    _doc(project_root, *[_req(n) for n in range(1, 8)])
    _write(project_root, "tests/test_a.py", '''"""REQ-0006 in testa al file: non dice quale test."""
import pytest

# REQ-0001
@pytest.mark.parametrize("n", [
    1,
])
def test_a(n):
    x = "REQ-0007 in una stringa"
    # REQ-0002

class TestB:
    """REQ-0003"""
    def test_a(self):
        pass

    @pytest.mark.requirement("REQ-0004")
    def test_c(self):
        pass

# REQ-0005 ancora senza test
X = 1
''')
    _results(project_root, _case("test_a[1]"), _case("test_a", classname="tests.test_a.TestB"),
             _case("test_c", classname="tests.test_a.TestB"))
    outcomes = _outcomes(_trace(project_root)[1])
    assert outcomes == {**{f"REQ-000{n}": "coperto" for n in (1, 2, 3, 4)},
                        **{f"REQ-000{n}": "non citato" for n in (5, 6, 7)}}


def test_same_name_in_other_class_or_file_is_not_evidence(project_root):
    _doc(project_root, _req(1), _req(2))
    _write(project_root, "tests/test_a.py",
           "class TestA:\n    # REQ-0001\n    def test_ok(self): pass\n"
           "class TestB:\n    def test_ok(self): pass\n")
    _write(project_root, "tests/test_b.py", "# REQ-0002\ndef test_ok(): pass\n")
    _results(project_root, _case("test_ok", "<skipped/>", classname="tests.test_a.TestA"),
             _case("test_ok", classname="tests.test_a.TestB"))
    assert _outcomes(_trace(project_root)[1]) == {"REQ-0001": "saltato", "REQ-0002": "senza esito"}


def test_same_title_in_two_groups(project_root):
    _doc(project_root, _req(1))
    _write(project_root, "tests/a.test.js",
           "describe('a', () => {\n // REQ-0001\n it('ok', () => {}); });\n"
           "describe('b', () => { it('ok', () => {}); });\n")
    _results(project_root, _case("a &gt; ok", "<skipped/>", classname="tests/a.test"),
             _case("b &gt; ok", classname="tests/a.test"))
    assert _outcomes(_trace(project_root)[1]) == {"REQ-0001": "saltato"}
    _results(project_root, _case("ok", classname="tests/a.test.js"))
    assert _outcomes(_trace(project_root)[1]) == {"REQ-0001": "senza esito"}


def test_same_name_without_classname_is_ambiguous(project_root):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "# REQ-0001\ndef test_ok(): pass\n"
           "class TestB:\n    def test_ok(self): pass\n")
    _results(project_root, _case("test_ok", classname="", file="tests/test_a.py"))
    assert _outcomes(_trace(project_root)[1]) == {"REQ-0001": "senza esito"}


def test_javascript(project_root):
    _doc(project_root, *[_req(n) for n in range(1, 6)])
    _write(project_root, "tests/ordini.test.ts", """
describe('ordini', () => {
  // REQ-0002
  it('esporta', () => {
    const s = 'REQ-0004'; // REQ-0003
  });
  test('REQ-0001 vuoto', async () => {});
  // REQ-0005: da scrivere
});
""")
    _results(project_root, _case("ordini &gt; esporta", classname="tests/ordini.test.ts"),
             _case("ordini &gt; REQ-0001 vuoto", classname="tests/ordini.test.ts"))
    assert _outcomes(_trace(project_root)[1]) == {
        "REQ-0001": "coperto", "REQ-0002": "coperto", "REQ-0003": "coperto",
        "REQ-0004": "non citato", "REQ-0005": "non citato"}


def test_java_and_go(project_root):
    _doc(project_root, _req(1), _req(2), _req(3))
    _write(project_root, "tests/com/x/OrdiniTest.java", """class OrdiniTest {
  @Test
  @Tag("REQ-0001")
  void esporta() { }

  /* REQ-0002 */
  @Test void vuoto() { }
}
""")
    _write(project_root, "tests/ordini/export_test.go",
           "package ordini\n\n// REQ-0003\nfunc TestExport(t *testing.T) {\n}\n")
    _results(project_root, _case("esporta()", classname="com.x.OrdiniTest"),
             _case("vuoto", "<skipped/>", classname="com.x.OrdiniTest"),
             _case("TestExport", classname="example.com/app/tests/ordini"))
    assert _outcomes(_trace(project_root)[1]) == {
        "REQ-0001": "coperto", "REQ-0002": "saltato", "REQ-0003": "coperto"}


# ---------------------------------------------------------------- dati mancanti

def test_without_results_never_passes(project_root):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    status, extra, details = _trace(project_root, results=())
    assert status == "not_run" and _codes(details) == ["RESULTS_MISSING"]
    assert _outcomes(extra) == {"REQ-0001": "senza esito"}
    _doc(project_root, _req(1), _req(2))
    status, _, details = _trace(project_root, results=())
    assert status == "fail" and "REQ_NOT_COVERED" in _codes(details)


def test_nothing_to_trace_is_not_run(project_root):
    (project_root / "tests").mkdir()
    _doc(project_root)
    _results(project_root, _case("test_a"))
    status, _, details = _trace(project_root)
    assert status == "not_run" and "NO_REQUIREMENTS" in _codes(details)
    _doc(project_root, _req(1, "Should"))
    status, _, details = _trace(project_root)
    assert status == "not_run" and "NO_TEST_FILES" in _codes(details)
    _write(project_root, "tests/test_a.py", "def test_a(): pass\n")
    _results(project_root, _case("test_a", "<skipped/>"))
    status, _, details = _trace(project_root)
    assert status == "not_run" and "NO_TESTS_RUN" in _codes(details)


@pytest.mark.parametrize("source", [
    "def test_altro(): pass\n",
    "# REQ-0001 da rifare\n\ndef test_altro(): pass\n",
    "def test_altro():\n    x = 'REQ-0001'\n",
    "def esporta():\n    # REQ-0001\n    pass\ndef test_altro(): pass\n",
], ids=["assente", "commento", "stringa", "prodotto"])
def test_results_of_a_deleted_test_do_not_count(project_root, source):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", source)
    _results(project_root, _case("test_REQ_0001_a"), _case("test_altro"))
    status, extra, details = _trace(project_root)
    assert status == "fail" and _outcomes(extra) == {"REQ-0001": "non citato"}
    assert sorted(_codes(details)) == ["REQ_NOT_COVERED", "RESULT_STALE"]


def test_broken_requirement_heading_is_reported(project_root):
    _doc(project_root, _req(1), "### REQ-12 — Corto\n- **Priorità:** Must\n")
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _results(project_root, _case("test_REQ_0001_a"))
    status, _, details = _trace(project_root)
    assert status == "fail" and _codes(details) == ["ID_FORMAT"]


# ---------------------------------------------------------------- file ostili

@pytest.mark.parametrize("text,code", [
    ("", "RESULTS_INVALID"),
    ("<testsuite>", "RESULTS_INVALID"),
    ("non xml", "RESULTS_INVALID"),
    ("<html/>", "RESULTS_INVALID"),
    ('<!DOCTYPE testsuite><testsuite/>', "RESULTS_INVALID"),
    ('<!DOCTYPE l [<!ENTITY a "x"><!ENTITY b "&a;&a;">]><testsuite>&b;</testsuite>',
     "RESULTS_INVALID"),
    ('<!DOCTYPE l SYSTEM "file:///etc/passwd"><testsuite/>', "RESULTS_INVALID"),
    ("<testsuite>" * 100_000, "RESULTS_INVALID"),
    ("<testsuite>" + " " * (5 * 1024 * 1024) + "</testsuite>", "INPUT_TOO_LARGE"),
], ids=["vuoto", "troncato", "testo", "html", "dtd", "entita", "esterna", "annidato", "enorme"])
def test_hostile_xml(project_root, text, code):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _write(project_root, "esiti.xml", text)
    with pytest.raises(AvtError) as exc:
        _trace(project_root)
    assert (exc.value.code, exc.value.status) == (code, "fail")


def test_utf16_does_not_hide_a_doctype(project_root):
    _doc(project_root, _req(1))
    (project_root / "tests").mkdir()
    (project_root / "esiti.xml").write_bytes("<!DOCTYPE a><testsuite/>".encode("utf-16"))
    with pytest.raises(AvtError) as exc:
        _trace(project_root)
    assert exc.value.code == "INPUT_UNREADABLE"


def test_doctype_inside_text_is_harmless():
    report = junit.parse('<testsuite><testcase name="a"><failure><![CDATA[<!DOCTYPE html>]]>'
                         '</failure></testcase></testsuite>', "x")
    assert [c.outcome for c in report.cases] == ["failed"]


def test_nested_output_is_not_an_outcome():
    report = junit.parse('<testsuite><testcase name="a"><system-out><failure/></system-out>'
                         '</testcase><error message="setup"/></testsuite>', "x")
    assert [c.outcome for c in report.cases] == ["passed"] and report.errors == ["setup"]


def test_large_inputs_stay_linear(project_root):
    count = 20_000
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "# REQ-0001\ndef test_x(): pass\n"
           + "".join(f"def test_{i}(): pass\n" for i in range(count)))
    _results(project_root, *[_case(f"test_{i}") for i in range(count)], _case("test_x"))
    start = time.monotonic()
    assert _trace(project_root)[0] == "pass"
    assert time.monotonic() - start < 15


@pytest.mark.parametrize("text", [
    "test('a', () => {" * 40_000, "/*" * 300_000, '\\"""' * 200_000, "`\\" * 200_000,
    "// REQ-0001\n" * 20_000 + "test('a');" * 20_000, "@a\n" * 100_000, "(" * 500_000,
    "@T void a() { }\n" * 30_000, "void f(" * 100_000, "class a {" * 50_000,
    "// REQ-0001\n" * 60_000, "describe('REQ-0001', () => {" * 20_000, "}" * 500_000,
    "void a() " * 60_000, "test.a" * 100_000, "@Tag(" * 100_000, "fun a() = b\n" * 50_000],
    ids=["annidati", "commento", "virgolette", "backtick", "stessa-riga", "annotazioni",
         "parentesi", "una-riga", "senza-corpo", "classi", "commenti", "gruppi", "chiuse",
         "stessa-riga-c", "punti", "tag", "espressioni"])
def test_hostile_sources_stay_linear(text):
    start = time.monotonic()
    for suffix in (".js", ".java", ".py"):
        testsrc.read(text, "a" + suffix)
    assert time.monotonic() - start < 15


def test_unreadable_python_is_declared(project_root):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(:\n")
    _results(project_root, _case("test_b"))
    status, _, details = _trace(project_root)
    assert status == "fail" and "FILE_SKIPPED" in _codes(details)


@pytest.mark.parametrize("tests,results,code", [
    ("manca", "esiti.xml", "PATH_NOT_FOUND"), ("tests", "manca.xml", "INPUT_NOT_FOUND"),
    ("../fuori", "esiti.xml", "INPUT_OUTSIDE_ROOT"), ("tests", "../e.xml", "INPUT_OUTSIDE_ROOT")])
def test_paths(project_root, tests, results, code):
    _doc(project_root, _req(1))
    (project_root / "tests").mkdir()
    _results(project_root, _case("a"))
    with pytest.raises(AvtError) as exc:
        _trace(project_root, results=(results,), tests=tests)
    assert exc.value.code == code


def _link_dir(link, target):
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                              capture_output=True) if os.name == "nt" else None
        if done is None or done.returncode != 0:
            pytest.skip("collegamenti non disponibili")


def test_links_are_not_followed(project_root, tmp_path):
    outside = tmp_path / "fuori"
    _write(outside, "test_b.py", "def test_REQ_0001_a(): pass\n")
    _results(outside, _case("test_REQ_0001_a"))
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_altro(): pass\n")
    _link_dir(project_root / "tests/link", outside)
    with pytest.raises(AvtError) as exc:
        _trace(project_root, results=("tests/link/esiti.xml",))
    assert exc.value.code == "INPUT_UNREADABLE"
    _results(project_root, _case("test_REQ_0001_a"))
    status, _, details = _trace(project_root)
    assert status == "fail" and "FILE_SKIPPED" in _codes(details)


# ---------------------------------------------------------------- matrice e rapporto

def _matrix(root, text):
    _write(root, "matrice.md", text)
    return acceptance.report(root, "matrice.md", REQS, "tests", ["esiti.xml"])


HEAD = "| Requisito | Priorità | Codice | Test | Esito |\n|---|---|---|---|---|\n"


def _row(number, outcome="coperto", priority="Must"):
    name = f"REQ_{number:04d}"
    return (f"| REQ-{number:04d} a | {priority} | a.py | tests/test_a.py::test_{name}_a | {outcome} |"
            "\n")


def _green(root, *numbers, red=()):
    """Un test per requisito, verde o (`red`) rosso."""
    _write(root, "tests/test_a.py", "".join(f"def test_REQ_{n:04d}_a(): pass\n" for n in numbers))
    _results(root, *[_case(f"test_REQ_{n:04d}_a", "<failure/>" if n in red else "")
                     for n in numbers])


def test_trace_matrix_feeds_the_report(project_root):
    _doc(project_root, _req(1).replace("Titolo 1", "Titolo | <b>"), _req(2, "Should"))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _results(project_root, _case("test_REQ_0001_a[x|y`]"))
    matrix = _trace(project_root)[1]["matrix_md"]
    status, extra, details = _matrix(project_root, matrix)
    assert status == "pass" and extra["covered"] == 1
    assert _codes(details) == ["CODE_NOT_INDICATED", "REQ_NOT_COVERED"]
    assert [g["id"] for g in extra["gaps"]] == ["REQ-0002"]
    assert extra["gaps"][0]["criteria"] == ["Dato A, quando B, allora C2."]


@pytest.mark.parametrize("outcome,red,code", [
    ("fallito", (2,), "REQ_TEST_FAILING"), ("dubbio", (), "REQ_NOT_COVERED"),
    ("verde", (), "MATRIX_INVALID"), ("", (), "MATRIX_INVALID")])
def test_report_never_passes_with_an_open_must(project_root, outcome, red, code):
    _doc(project_root, _req(1), _req(2))
    _green(project_root, 1, 2, red=red)
    status, _, details = _matrix(project_root, HEAD + _row(1) + _row(2, outcome))
    assert status == "fail" and _codes(details) == [code]


@pytest.mark.parametrize("rows,code", [
    (_row(1), "REQ_NOT_COVERED"),  # manca REQ-0002
    (_row(1) + _row(2, "dubbio", "Could"), "REQ_NOT_COVERED"),  # vale la priorita del documento
    ("| REQ-0001 | Must | a.py | — | coperto |\n" + _row(2), "MATRIX_INVALID"),
    (_row(1) * 2 + _row(2), "MATRIX_INVALID"),
    ("| REQ-0001 | Must | coperto |\n" + _row(2), "MATRIX_INVALID"),
], ids=["manca", "declassato", "senza-test", "doppio", "celle"])
def test_report_incomplete_matrix(project_root, rows, code):
    _doc(project_root, _req(1), _req(2))
    _green(project_root, 1, 2)
    status, _, details = _matrix(project_root, HEAD + rows)
    assert status == "fail" and code in _codes(details)


@pytest.mark.parametrize("text", ["", "# Matrice\n", "\x00\x01", "| a | b |\n|---|---|\n"])
def test_report_without_table(project_root, text):
    _doc(project_root, _req(1))
    _green(project_root, 1)
    with pytest.raises(AvtError) as exc:
        _matrix(project_root, text)
    assert (exc.value.code, exc.value.status) == ("MATRIX_INVALID", "fail")


def test_report_missing_data(project_root):
    _doc(project_root)
    _green(project_root)
    assert _matrix(project_root, HEAD)[0] == "not_run"
    for arg, code in (("manca.md", "INPUT_NOT_FOUND"), ("../m.md", "INPUT_OUTSIDE_ROOT")):
        with pytest.raises(AvtError) as exc:
            acceptance.report(project_root, arg, REQS)
        assert exc.value.code == code
    _write(project_root, "matrice.md", "x" * (5 * 1024 * 1024 + 1))
    with pytest.raises(AvtError) as exc:
        acceptance.report(project_root, "matrice.md", REQS)
    assert exc.value.code == "INPUT_TOO_LARGE"


def test_cli(project_root, run_script):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _results(project_root, _case("test_REQ_0001_a"))
    code, out = run_script(TRACE, "--requirements", REQS, "--tests", "tests", "--results",
                           "esiti.xml")
    assert code == 0 and out["covered"] == 1 and "rows" not in out
    _write(project_root, "matrice.md", out["matrix_md"])
    code, out = run_script(REPORT, "--matrix", "matrice.md")
    assert code == 3 and out["details"][-1]["code"] == "RESULTS_MISSING"
    code, out = run_script(REPORT, "--matrix", "matrice.md", "--tests", "tests", "--results",
                           "esiti.xml")
    assert code == 0 and out["gaps"] == []
    (project_root / REQS).unlink()
    code, out = run_script(REPORT, "--matrix", "matrice.md")
    assert code == 1 and out["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"
    for script in (TRACE, REPORT):
        code, out = run_script(script)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
        args = ["--matrix", "m"] if script == REPORT else ["--requirements", "r", "--tests", "t"]
        code, out = run_script(script, *args, env={"AVT_PROJECT_ROOT": None})
        assert code == 2 and out["details"][0]["code"] == "ROOT_MISSING"


# ---------------------------------------------------------------- revisione: false coperture

def _one(root, rel, source, *cases, tests="tests"):
    """Esito di REQ-0001 con un solo file di test."""
    _doc(root, _req(1))
    (root / "tests").mkdir(exist_ok=True)
    _write(root, rel, source)
    _results(root, *cases)
    return _outcomes(_trace(root, tests=tests)[1])["REQ-0001"]


JAVA_LINE = 'class T {\n  @Tag("REQ-0001") @Test void a() { }\n  @Test void b() { }\n}\n'
CS_LINE = ('class T {\n  [Fact(Skip="x"), Trait("req","REQ-0001")] public void A() => X();\n'
           '  [Fact] public void B() => Y();\n}\n')
KT_LINE = 'class T {\n  @Tag("REQ-0001") @Test fun a() = f()\n  @Test fun b() = g()\n}\n'


@pytest.mark.parametrize("rel,source,own,other", [
    ("tests/T.java", JAVA_LINE, "a", "b"), ("tests/T.cs", CS_LINE, "A", "B"),
    ("tests/T.kt", KT_LINE, "a", "b")], ids=["java", "csharp", "kotlin"])
def test_one_line_declaration_keeps_its_ids(project_root, rel, source, own, other):
    skipped = _case(own, "<skipped/>", classname="T")
    assert _one(project_root, rel, source, skipped, _case(other, classname="T")) == "saltato"
    assert _one(project_root, rel, source, _case(other, classname="T")) == "senza esito"
    assert _one(project_root, rel, source, _case(own, classname="T")) == "coperto"


@pytest.mark.parametrize("rel,source,classname", [
    ("tests/test_a.py", "# def test_REQ_0001_a():\n#     assert f()\ndef test_b(): pass\n",
     "tests.test_a"),
    ("tests/test_a.py", "# REQ-0001\n# def test_a():\n#     assert f()\ndef test_b(): pass\n",
     "tests.test_a"),
    ("tests/a.test.js", "// it('REQ-0001 a', () => {});\nit('test_b', () => {});\n",
     "tests/a.test.js"),
    ("tests/a.test.js", "/* REQ-0001\nit('a', () => {}); */\nit('test_b', () => {});\n",
     "tests/a.test.js"),
    ("tests/T.java", "class T {\n // REQ-0001\n // @Test void a() { }\n @Test\n void test_b() { }\n}",
     "T"),
    ("tests/a.test.js", "it('a', () => {}); // REQ-0001\nit('test_b', () => {});\n",
     "tests/a.test.js"),
], ids=["py-nome", "py-sopra", "js", "js-blocco", "java", "js-in-coda"])
def test_commented_out_test_does_not_cover_the_next(project_root, rel, source, classname):
    assert _one(project_root, rel, source, _case("test_b", classname=classname)) == "non citato"


@pytest.mark.parametrize("rel,source,case", [
    ("tests/test_a.py", "@pytest.mark.parametrize('i', ['REQ-0001'])\ndef test_v(i): pass\n",
     _case("test_v[REQ-0001]")),
    ("tests/T.java", 'class T {\n @ParameterizedTest\n @ValueSource(strings = {"REQ-0001"})\n'
     ' void v(String s) { }\n}\n', _case("v(String)[1]", classname="T")),
    ("tests/test_a.py", "class T:\n    @parameterized.expand([('REQ-0001',)])\n"
     "    def test_v(self, i): pass\n", _case("test_v", classname="tests.test_a.T")),
    ("tests/test_a.py", "@patch.dict(os.environ, {'X': 'REQ-0001'})\ndef test_v(): pass\n",
     _case("test_v")),
], ids=["parametrize", "valuesource", "expand", "patch"])
def test_ids_used_as_data_do_not_count(project_root, rel, source, case):
    assert _one(project_root, rel, source, case) == "non citato"


@pytest.mark.parametrize("rel,source,case", [
    ("tests/a.spec.ts", "test.fail('REQ-0001 a', async () => {});",
     _case("REQ-0001 a", classname="a.spec.ts")),
    ("tests/a.spec.ts", "test('REQ-0001 a', async () => { test.fail(); });",
     _case("REQ-0001 a", classname="a.spec.ts")),
    ("tests/a.spec.ts", "test.describe('g', () => { test('REQ-0001 a', f); test.fail(); });",
     _case("g › REQ-0001 a", classname="a.spec.ts")),
    ("tests/a.test.ts", "it.fails('REQ-0001 a', () => {});",
     _case("REQ-0001 a", classname="tests/a.test.ts")),
    ("tests/a.test.ts", "it.failing('REQ-0001 a', () => {});",
     _case("REQ-0001 a", classname="tests/a.test.ts")),
    ("tests/test_a.py", "@pytest.mark.xfail\ndef test_REQ_0001(): pass\n", _case("test_REQ_0001")),
    ("tests/test_a.py", "pytestmark = [pytest.mark.xfail(reason='x')]\n"
     "def test_REQ_0001(): pass\n", _case("test_REQ_0001")),
    ("tests/test_a.py", "class T:\n    @unittest.expectedFailure\n"
     "    def test_REQ_0001(self): pass\n", _case("test_REQ_0001", classname="tests.test_a.T")),
], ids=["pw-titolo", "pw-corpo", "pw-gruppo", "vitest", "jest", "xfail", "pytestmark", "unittest"])
def test_expected_failures_are_not_evidence(project_root, rel, source, case):
    assert _one(project_root, rel, source, case) == "saltato"


CS = 'class T {\n  [Fact]\n  [Trait("req", "REQ-0001")]\n  public void Vuoto() { }\n}\n'


@pytest.mark.parametrize("rel,source,case", [
    ("tests/test_a.py", "class TestNew:\n    # REQ-0001\n    def test_ok(self): pass\n",
     _case("test_ok", classname="tests.test_a.TestOld")),
    ("tests/a.test.js", "describe('nuovo', () => {\n // REQ-0001\n it('ok', () => {});\n});\n",
     _case("vecchio &gt; ok", classname="tests/a.test.js")),
    ("tests/nuovi/T.java", "class T {\n // REQ-0001\n @Test void ok() { }\n}\n",
     _case("ok", classname="com.vecchi.T")),
    ("frontend/tests/a.test.js", "// REQ-0001\nit('ok', () => {});\n",
     _case("ok", classname="", file="/app/tests/a.test.js")),
    ("tests/Unit/T.cs", CS, _case("Vuoto", classname="App.Unit.T")),
], ids=["classe", "gruppo", "cartella", "container", "cs-senza-namespace"])
def test_result_of_a_moved_test_does_not_count(project_root, rel, source, case):
    assert _one(project_root, rel, source, case, tests=".") == "senza esito"


@pytest.mark.parametrize("rel,source,case", [
    ("tests/Orders.Tests/T.cs", "namespace MyCo.Orders.Tests;\n" + CS, _case("Vuoto", classname="MyCo.Orders.Tests.T")),
    ("tests/Unit/T.cs", "namespace App.Tests.Unit;\n" + CS, _case("Vuoto", classname="App.Tests.Unit.T")),
    ("tests/T.kt", "package com.x\nclass T {\n  // REQ-0001\n  @Test\n  fun vuoto() { }\n}\n",
     _case("vuoto", classname="com.x.T")),
    ("tests/ordini/T.kt", "package com.x.ordini\nclass T {\n  // REQ-0001\n  @Test\n  fun vuoto() { }\n}\n",
     _case("vuoto", classname="com.x.ordini.T")),
    ("tests/T.kt", "class T {\n  // REQ-0001\n  @Test\n  fun `esporta tutto`() = runTest { }\n}\n",
     _case("esporta tutto()", classname="T")),
    ("tests/com/x/T.java", "class T {\n @Nested class V {\n  // REQ-0001\n  @Test\n"
     "  void vuoto() { }\n }\n}\n", _case("vuoto", classname="com.x.T$V")),
    ("tests/a.test.js", "describe('ordini', () => {\n // REQ-0001\n it('esporta', () => {});\n});\n",
     _case("ordini esporta", classname="ordini esporta")),
    ("tests/a.test.js", "describe(Ordini.name, () => {\n // REQ-0001\n it('esporta', () => {});\n});",
     _case("Ordini &gt; esporta", classname="tests/a.test.js")),
    ("tests/a.test.js", "// REQ-0001\nit('esporta', () => {});\n",
     _case("esporta", classname="", file="/app/tests/a.test.js")),
    ("e_test.go", "package app\n// REQ-0001\nfunc TestE(t *testing.T) {\n}\n",
     _case("TestE", classname="example.com/app")),
    ("tests/T.java", "class T {\n  @Test\n  void testREQ_0001_vuoto() { }\n}\n",
     _case("testREQ_0001_vuoto", classname="T")),
    ("tests/T.java", 'class T {\n  @Tag("REQ-0001")\n  @CsvSource({\n   "a"\n  })\n'
     "  void v(String s) { }\n}\n", _case("v(String)[1]", classname="T")),
    ("tests/a.spec.ts", "test.describe('REQ-0001 ordini', () => {\n test('a', () => {});\n});\n",
     _case("REQ-0001 ordini › a", classname="a.spec.ts")),
    ("tests/a.test.js", "it('REQ-0001 l\\'utente', () => {});\n",
     _case("REQ-0001 l'utente", classname="tests/a.test.js")),
], ids=["cs-namespace", "cs-maiuscole", "kt-package", "kt-prefisso", "kt-backtick", "nested",
        "jest", "gruppo-dinamico", "container", "go-radice", "camel", "annotazione-lunga",
        "gruppo", "apice"])
def test_known_runners_are_linked(project_root, rel, source, case):
    assert _one(project_root, rel, source, case, tests=".") == "coperto"


def test_link_must_be_unique(project_root):
    _write(project_root, "a/tests/a.test.js", "it('esporta', () => {});\n")
    assert _one(project_root, "b/tests/a.test.js", "// REQ-0001\nit('esporta', () => {});\n",
                _case("esporta", classname="", file="/app/tests/a.test.js"),
                tests=".") == "senza esito"


def test_go_result_of_a_deleted_package_is_not_the_root(project_root):
    assert _one(project_root, "e_test.go", "package app\n// REQ-0001\nfunc TestE(t *testing.T) {\n}\n",
                _case("TestE", classname="example.com/app/vecchio"),
                _case("TestF", classname="example.com/app"), tests=".") == "senza esito"


# ---------------------------------------------------------------- revisione: risultati

@pytest.mark.parametrize("xml", [
    '<testsuite tests="2" failures="1">{}</testsuite>', '<testsuite tests="2">{}</testsuite>',
    '<testsuites errors="1"><testsuite>{}</testsuite></testsuites>',
    '<testsuites><error message="x"/><testsuite>{}</testsuite></testsuites>'],
    ids=["falliti", "test", "errori", "fuori"])
def test_incomplete_results_are_an_error(project_root, xml):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _write(project_root, "esiti.xml", xml.format(_case("test_REQ_0001_a")))
    status, _, details = _trace(project_root)
    assert status == "fail" and _codes(details) == ["RUN_ERROR"]


def test_consistent_counts_are_fine():
    text = ('<testsuites tests="3" failures="1" errors="1"><testsuite tests="3" failures="1" '
            'errors="1">' + _case("a", "<failure/>") + _case("b", "<error/>")
            + "</testsuite></testsuites>")  # pytest conta due volte un test riuscito con la
    assert junit.parse(text, "x").errors_total == 0  # chiusura in errore


def test_status_fail_is_red():
    assert junit.parse("<testsuite>" + _case("a", status="fail") + "</testsuite>",
                       "x").cases[0].outcome == "failed"


def test_nothing_covered_has_one_rule(project_root):
    _doc(project_root, _req(1, "Could"))
    _write(project_root, "tests/test_a.py", "def test_b(): pass\n")
    _results(project_root, _case("test_b"))
    status, extra, details = _trace(project_root)
    assert status == "not_run" and _codes(details) == ["REQ_NOT_COVERED", "NO_TESTS_RUN"]
    status, _, details = _matrix(project_root, extra["matrix_md"])
    assert status == "not_run" and _codes(details) == ["REQ_NOT_COVERED", "NO_TESTS_RUN"]


# ---------------------------------------------------------------- revisione: matrice

def test_report_without_traces_never_passes(project_root):
    _doc(project_root, _req(1))
    _green(project_root, 1)
    _write(project_root, "matrice.md", HEAD + _row(1))
    status, _, details = acceptance.report(project_root, "matrice.md", REQS)
    assert status == "not_run" and _codes(details) == ["RESULTS_MISSING"]
    for tests, results in (("tests", None), (None, ["esiti.xml"])):
        with pytest.raises(AvtError) as exc:
            acceptance.report(project_root, "matrice.md", REQS, tests, results)
        assert exc.value.code == "ARGS_INVALID"


@pytest.mark.parametrize("cell", ["nessuno", "tests/inesistente.py::x"])
def test_report_checks_the_test_column(project_root, cell):
    _doc(project_root, _req(1))
    _green(project_root, 1)
    status, _, details = _matrix(project_root,
                                 HEAD + f"| REQ-0001 | Must | a | {cell} | coperto |\n")
    assert status == "fail" and _codes(details) == ["MATRIX_INVALID"]


@pytest.mark.parametrize("written", ["coperto", "dubbio", "saltato"])
def test_report_sees_a_changed_outcome(project_root, written):
    _doc(project_root, _req(1), _req(2))
    _green(project_root, 1, 2, red=(2,))
    status, _, details = _matrix(project_root, HEAD + _row(1) + _row(2, written))
    assert status == "fail" and "MATRIX_INVALID" in _codes(details)
    assert "fallito" in details[0].message


def test_report_includes_the_errors_of_the_results(project_root):
    _doc(project_root, _req(1))
    _green(project_root, 1)
    _write(project_root, "esiti.xml", '<testsuite tests="9">' + _case("test_REQ_0001_a")
           + "</testsuite>")
    status, _, details = _matrix(project_root, HEAD + _row(1))
    assert status == "fail" and _codes(details) == ["RUN_ERROR"]


@pytest.mark.parametrize("wrap", ["<!--\n{}-->\n", "```\n{}```\n", "~~~md\n{}~~~\n", "<!-- {}",
                                  "````\n```\n{}````\n"])
def test_hidden_matrix_is_not_a_matrix(project_root, wrap):
    _doc(project_root, _req(1))
    _green(project_root, 1)
    with pytest.raises(AvtError) as exc:
        _matrix(project_root, wrap.format(HEAD + _row(1)))
    assert exc.value.code == "MATRIX_INVALID"


# ---------------------------------------------------------------- regola semplice: ID nel nome

JS = "tests/a.test.ts"
GO_REL = "tests/ordini/e_test.go"


@pytest.mark.parametrize("rel,source,case", [
    (JS, "it.each([1])('REQ-0001 esporta %s', (n) => {});\n", _case("REQ-0001 esporta 1", classname=JS)),
    (JS, "it.each`\n a | b\n ${1} | ${2}\n`('REQ-0001 $a', () => {});\n",
     _case("REQ-0001 1", classname=JS)),
    (JS, "describe('REQ-0001 g', () => {\n test.each([1])('caso %s', f);\n});\n",
     _case("REQ-0001 g &gt; caso 1", classname=JS)),
    (JS, "describe.each([1])('REQ-0001 v%s', () => {\n it('ok', f);\n});\n",
     _case("REQ-0001 v1 &gt; ok", classname=JS)),
    (JS, "describe.each([1])('v%s', () => {\n it('REQ-0001 ok', f);\n});\n",
     _case("v1 &gt; REQ-0001 ok", classname=JS)),
    (JS, "it(`REQ-0001 caso ${n}`, f);\n", _case("REQ-0001 caso 1", classname=JS)),
    (JS, "it.skipIf(ci)('REQ-0001 ok', f);\n", _case("REQ-0001 ok", classname=JS)),
    (JS, "it('REQ-0001 ok ' +\n  'lungo', f);\n", _case("REQ-0001 ok lungo", classname=JS)),
    ("tests/a.test.js", "it('REQ-0001 ok', f);\n", _case(" REQ-0001 ok", classname=" REQ-0001 ok")),
    ("tests/a.spec.ts", "const authTest = base.extend({});\nauthTest('REQ-0001 ok', f);\n",
     _case("REQ-0001 ok", classname="a.spec.ts")),
    ("tests/a.spec.ts", "const conLogin = base.extend<X>({});\nconLogin('REQ-0001 ok', f);\n",
     _case("REQ-0001 ok", classname="a.spec.ts")),
    ("tests/test_a.py", "class Base:\n    def test_REQ_0001(self): pass\nclass TestA(Base): pass\n",
     _case("test_REQ_0001", classname="tests.test_a.TestA")),
    ("tests/T.java", 'class T {\n @Test\n @DisplayName("REQ-0001 esporta")\n void vuoto() { }\n}\n',
     _case("REQ-0001 esporta", classname="T")),
    ("tests/T.java", 'class T {\n @Test\n @DisplayName("REQ-0001 esporta")\n void vuoto() { }\n}\n',
     _case("vuoto()", classname="T")),
    ("tests/E.cs", "namespace App;\nclass E {\n [Theory]\n public async Task REQ_0001_Vuoto(int n) { }"
     "\n}\n", _case("REQ_0001_Vuoto(n: 1)", classname="App.E")),
    ("tests/E.cs", 'namespace App;\nclass E {\n [Fact(DisplayName = "REQ-0001 vuoto")]\n'
     " public void Vuoto() { }\n}\n", _case("Vuoto", classname="App.E")),
    (GO_REL, 'package ordini\nfunc TestE(t *testing.T) {\n\tt.Run("REQ-0001 vuoto", f)\n}\n',
     _case("TestE/REQ-0001_vuoto", classname="ex.com/ordini")),
    (GO_REL, 'package ordini\nfunc TestE(t *testing.T) {\n\tcs := []c{{name: "REQ-0001 vuoto"}}\n}\n',
     _case("TestE/REQ-0001_vuoto", classname="ex.com/ordini")),
    ("tests/foo.rs", "mod tests {\n #[test]\n fn test_REQ_0001() { }\n}\n",
     _case("foo::tests::test_REQ_0001", classname="app")),
    (JS, "describe('d', () => {\n it('a', () => { x(/can't/); y(/^{/); z(/\\(/); });\n"
     " it('REQ-0001 b', f);\n});\n", _case("d &gt; REQ-0001 b", classname=JS)),
], ids=["each", "each-tabella", "describe-each", "describe-each-titolo", "describe-each-it",
        "template", "skipIf", "concatenato", "jest-junit", "fixture", "fixture-nome", "ereditato",
        "displayname", "displayname-metodo", "xunit-theory", "xunit-fact", "go-run", "go-tabella",
        "nextest", "regex-js"])
def test_id_in_the_result_name_covers(project_root, rel, source, case):
    assert _one(project_root, rel, source, case) == "coperto"


SKIP = "<skipped/>"


@pytest.mark.parametrize("rel,source,cases,outcome", [
    ("tests/test_a.py", "@pytest.mark.parametrize('n', [pytest.param(1, marks=pytest.mark.xfail)])\n"
     "def test_REQ_0001(n): pass\n", [_case("test_REQ_0001[1]")], "saltato"),
    ("tests/test_a.py", "noto = pytest.mark.xfail(reason='x')\n@noto\ndef test_REQ_0001(): pass\n",
     [_case("test_REQ_0001")], "saltato"),
    ("tests/test_a.py", "@pytest.mark.xfail(sys.platform == 'win32', reason='x')\n"
     "def test_REQ_0001(): pass\n", [_case("test_REQ_0001")], "saltato"),
    (JS, "// it.each([1])('REQ-0001 a %s', () => {});\nit('altro', f);\n",
     [_case("altro", classname=JS)], "non citato"),
    (GO_REL, 'package ordini\nfunc TestE(t *testing.T) {\n\t// t.Run("REQ-0001 vuoto", f)\n}\n',
     [_case("TestE", classname="x/ordini")], "non citato"),
    (JS, "it('a', () => { x(/can't/); });\nit('b', () => {\n // REQ-0001\n});\n",
     [_case("a", classname=JS), _case("b", SKIP, classname=JS)], "saltato"),
    (JS, "it('a', () => {\n x(/^{/);\n});\nit('b', () => {\n // REQ-0001\n});\n",
     [_case("a", classname=JS), _case("b", SKIP, classname=JS)], "saltato"),
    ("tests/T.java", 'class T {\n @Test void a() {\n  var s = """\n   { "x": 1\n   """;\n }\n'
     " @Test void b() {\n  // REQ-0001\n }\n}\n",
     [_case("a", classname="T"), _case("b", SKIP, classname="T")], "saltato"),
    (JS, "it('REQ-0001 a', f);\nit.each([1])('esporta [%s] REQ-0001', f);\n",
     [_case("REQ-0001 a", classname=JS),
      _case("esporta [1] REQ-0001", "<failure/>", classname=JS)], "fallito"),
    ("tests/test_a.py", "# REQ-0001\ndef test_a(): pass\nclass Base:\n    # REQ-0001\n"
     "    def test_b(self): pass\nclass TestC(Base): pass\n",
     [_case("test_a"), _case("test_b", "<failure/>", classname="tests.test_a.TestC")], "fallito"),
    ("tests/test_a.py", "# REQ-0001\ndef test_a(): pass\ndef test_b(i): pass\n",
     [_case("test_a"), _case("test_b[REQ-0001]", "<failure/>")], "fallito"),
], ids=["xfail-param", "xfail-alias", "xfail-condizionale", "each-commentato", "run-commentato",
        "regex-apostrofo", "regex-graffa", "text-block", "rosso-each", "rosso-ereditato",
        "rosso-parametro"])
def test_what_does_not_cover(project_root, rel, source, cases, outcome):
    assert _one(project_root, rel, source, *cases) == outcome


def test_xfail_alias_from_another_file(project_root):
    _write(project_root, "tests/comuni.py", "noto = pytest.mark.xfail(reason='x')\n")
    assert _one(project_root, "tests/test_a.py", "from comuni import noto\n@noto\n"
                "def test_REQ_0001(): pass\n", _case("test_REQ_0001")) == "saltato"


def test_result_of_another_component(project_root):
    _write(project_root, "services/worker/tests/test_h.py", "def test_REQ_0001(): pass\n")
    assert _one(project_root, "services/api/tests/test_h.py", "def test_REQ_0001(): pass\n",
                _case("test_REQ_0001", classname="services.worker.tests.test_h"),
                tests="services/api/tests") == "senza esito"


def test_real_vitest_report(project_root):
    _doc(project_root, *[_req(n) for n in range(1, 8)])
    _write(project_root, "tests/a.test.js", r"""describe('ordini', () => {
  it('errore', () => { expect(() => { throw new Error("can't") }).toThrow(/can't/); });
  it('REQ-0001 semplice', () => {});
  it('REQ-0002 parentesi', () => { expect('(').toMatch(/\(/); });
});
it.each([1, 2])('REQ-0003 caso %s', () => {});
describe.each([1])('gruppo %s', () => { it('REQ-0004 ok', () => {}); });
describe('REQ-0005 gruppo', () => { it.each([1])('x %s', () => {}); });
it.fails('REQ-0006 rotto', () => { expect(1).toBe(2); });
it('REQ-0007 fuori', () => {});
""")
    names = ["ordini &gt; errore", "ordini &gt; REQ-0001 semplice", "ordini &gt; REQ-0002 parentesi",
             "REQ-0003 caso 1", "REQ-0003 caso 2", "gruppo 1 &gt; REQ-0004 ok",
             "REQ-0005 gruppo &gt; x 1", "REQ-0006 rotto", "REQ-0007 fuori"]
    _write(project_root, "esiti.xml", '<?xml version="1.0" encoding="UTF-8" ?>\n'
           '<testsuites name="vitest tests" tests="9" failures="0" errors="0" time="0.965">\n'
           '<testsuite name="tests/a.test.js" tests="9" failures="0" errors="0" skipped="0">\n'
           + "".join(_case(n, classname="tests/a.test.js", time="0.0001") for n in names)
           + "</testsuite></testsuites>")
    assert _outcomes(_trace(project_root)[1]) == {
        **{f"REQ-000{n}": "coperto" for n in (1, 2, 3, 4, 5, 7)}, "REQ-0006": "saltato"}


def test_real_pytest_report(project_root):
    _doc(project_root, *[_req(n) for n in range(1, 5)])
    _write(project_root, "tests/test_a.py", """import pytest, unittest
@pytest.mark.parametrize("n",[1,pytest.param(2,marks=pytest.mark.xfail)])
def test_REQ_0001_p(n): pass
@pytest.fixture
def f(): yield; assert 0
def test_REQ_0002_td(f): assert 0
class Base:
    def test_REQ_0003(self): pass
class TestA(Base): pass
class U(unittest.TestCase):
    def test_REQ_0004(self):
        for i in range(2):
            with self.subTest(i=i): pass
    @unittest.expectedFailure
    def test_x(self): assert 0
""")
    _write(project_root, "esiti.xml", '<?xml version="1.0" encoding="utf-8"?><testsuites>'
           '<testsuite name="pytest" errors="1" failures="1" skipped="1" tests="6" time="0.237">'
           + _case("test_REQ_0001_p[1]") + _case("test_REQ_0001_p[2]")
           + _case("test_REQ_0002_td", '<failure message="assert 0">x</failure>')
           + _case("test_REQ_0002_td", '<error message="failed on teardown">x</error>')
           + _case("test_REQ_0003", classname="tests.test_a.TestA")
           + _case("test_REQ_0004", classname="tests.test_a.U")
           + _case("test_x", '<skipped type="pytest.xfail" message="" />',
                   classname="tests.test_a.U") + "</testsuite></testsuites>")
    assert _outcomes(_trace(project_root)[1]) == {
        "REQ-0001": "saltato", "REQ-0002": "fallito", "REQ-0003": "coperto", "REQ-0004": "coperto"}


# ---------------------------------------------------------------- risultati freschi

NOW = 1_790_000_000 * 10 ** 9 + 5 * 10 ** 8


@pytest.mark.parametrize("source,result,fresh", [
    (NOW, NOW, True), (NOW, NOW + 1000, True), (NOW, NOW - 1000, False),
    # orologio al secondo: la modifica puo essere arrivata fino a due secondi dopo
    (NOW - NOW % 10 ** 9, NOW, False), (NOW - NOW % 10 ** 9, NOW + 2 * 10 ** 9, True),
])
def test_results_older_than_the_tests_do_not_count(project_root, source, result, fresh):
    _doc(project_root, _req(1))
    test = _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _results(project_root, _case("test_REQ_0001_a"))
    os.utime(test, ns=(source, source))
    os.utime(project_root / "esiti.xml", ns=(result, result))
    status, extra, details = _trace(project_root)
    if fresh:
        assert status == "pass" and _outcomes(extra) == {"REQ-0001": "coperto"}
        return
    assert status == "not_run" and extra["covered"] == 0
    assert "rilancia i test" in next(d for d in details if d.code == "RESULT_STALE").message
    status, _, details = _matrix(project_root, HEAD + _row(1))
    assert status == "not_run" and "RESULT_STALE" in _codes(details)


def test_one_old_file_is_enough(project_root):
    _doc(project_root, _req(1))
    test = _write(project_root, "tests/test_a.py", "def test_REQ_0001_a(): pass\n")
    _results(project_root, _case("test_REQ_0001_a"))
    _results(project_root, _case("test_b", "<failure/>"), _case("test_REQ_0001_a", "<failure/>"),
             name="vecchi.xml")
    old = test.stat().st_mtime_ns - 10 ** 10
    os.utime(project_root / "vecchi.xml", ns=(old, old))
    status, extra, _ = _trace(project_root, results=("esiti.xml", "vecchi.xml"))
    assert status == "fail" and _outcomes(extra) == {"REQ-0001": "fallito"}  # un rosso resta


def test_many_tests_with_the_same_name(project_root):
    _doc(project_root, _req(1))
    for i in range(120):
        _write(project_root, f"tests/d{i}/a.test.js", "// REQ-0001\nit('x', () => {});\n")
    _results(project_root, _case("x", classname="tests/d7/a.test.js"))
    assert _outcomes(_trace(project_root)[1]) == {"REQ-0001": "coperto"}
    _results(project_root, _case("x", classname="a.test.js"))
    assert _outcomes(_trace(project_root)[1]) == {"REQ-0001": "senza esito"}


# ---------------------------------------------------------------- ultime correzioni

@pytest.mark.parametrize("body,name", [
    ('\tcs := []struct{ n string; v int }{{"REQ-0001 vuoto", 1}}\n\tt.Run(cs[0].n, f)\n',
     "TestE/REQ-0001_vuoto"),
    ('\tfor n := range map[string]int{"REQ-0001 vuoto": 1} { t.Run(n, f) }\n', "TestE/REQ-0001_vuoto"),
    ('\tcs := []tc{{desc: "REQ-0001 vuoto"}}\n\tt.Run(cs[0].desc, f)\n', "TestE/REQ-0001_vuoto"),
    ('\tt.Run(fmt.Sprintf("REQ-0001 caso %02d", i), f)\n', "TestE/REQ-0001_caso_01"),
], ids=["posizionale", "mappa", "campo", "sprintf"])
def test_go_subtest_titles(project_root, body, name):
    source = "package ordini\nfunc TestE(t *testing.T) {\n" + body + "}\n"
    assert _one(project_root, GO_REL, source, _case(name, classname="x/ordini")) == "coperto"


def test_go_strings_without_subtests_are_data(project_root):
    source = 'package ordini\nfunc TestE(t *testing.T) {\n\tvalida("REQ-0001 vuoto")\n}\n'
    assert _one(project_root, GO_REL, source, _case("TestE/REQ-0001_vuoto", classname="x/ordini")
                ) == "non citato"


GO_SKIP = "package ordini\nfunc TestREQ_0001(t *testing.T) { t.Skip() }\n"


@pytest.mark.parametrize("module,classname,outcome", [
    ("ex.com/api", "ex.com/worker/ordini", "saltato"), ("ex.com/api", "ex.com/api/ordini", "coperto"),
    ("ex.com/api", "ordini", "coperto"), ("", "m/worker/altro", "saltato"),
    ("", "m/api/ordini", "coperto"),
])
def test_go_result_of_another_component(project_root, module, classname, outcome):
    if module:
        _write(project_root, "services/api/go.mod", f"module {module}\n\ngo 1.22\n")
    assert _one(project_root, "services/api/ordini/e_test.go", GO_SKIP,
                _case("TestREQ_0001", SKIP, classname="ex.com/api/ordini"),
                _case("TestREQ_0001", classname=classname), tests="services/api") == outcome


@pytest.mark.parametrize("classname,inner,outcome", [
    ("w.OTest", "", "saltato"), ("a.OTest", "", "coperto"), ("a.Derivata", "", "coperto"),
    ("OTest", "", "coperto"), ("w.OTest", "<failure/>", "fallito"),
])
def test_java_result_of_another_component(project_root, classname, inner, outcome):
    source = "package a;\nclass OTest {\n @Test void REQ_0001_ok() { }\n}\n"
    assert _one(project_root, "api/src/OTest.java", source,
                _case("REQ_0001_ok", SKIP, classname="a.OTest"),
                _case("REQ_0001_ok", inner, classname=classname), tests="api/src") == outcome


def test_result_of_another_component_is_reported(project_root):
    _doc(project_root, _req(1))
    _write(project_root, "tests/OTest.java", "package a;\nclass OTest {\n @Test void REQ_0001() { }\n}\n")
    _results(project_root, _case("REQ_0001", classname="w.OTest"))
    assert "RESULT_STALE" in _codes(_trace(project_root)[2])


@pytest.mark.parametrize("source,outcome", [
    ("CASI = [1, 2]\n", "coperto"),
    ("from dati import CASI\n", "coperto"),
    ("from comuni import CASI\nCASI = [1, 2]\n", "coperto"),
    ("from comuni import CASI\n", "saltato"),
    ("from tests.comuni import CASI as C\nCASI = C\n", "saltato"),
    ("from comuni import *\n", "saltato"),
    ("from rilancia import CASI\n", "saltato"),
])
def test_alias_counts_only_when_imported(project_root, source, outcome):
    _write(project_root, "tests/comuni.py", "CASI = [1, pytest.param(2, marks=pytest.mark.xfail)]\n")
    _write(project_root, "tests/dati.py", "CASI = [1, 2]\n")
    _write(project_root, "tests/rilancia.py", "from .comuni import CASI\n")
    assert _one(project_root, "tests/test_a.py", source + "@pytest.mark.parametrize('n', CASI)\n"
                "def test_REQ_0001(n): pass\n", _case("test_REQ_0001[1]")) == outcome


@pytest.mark.parametrize("use", ["import comuni\n@comuni.noto\n", "from . import comuni\n@comuni.noto\n",
                                 "from comuni import noto as n\n@n\n"])
def test_alias_used_through_an_import(project_root, use):
    _write(project_root, "tests/comuni.py", "noto = pytest.mark.xfail(reason='x')\n")
    assert _one(project_root, "tests/test_a.py", use + "def test_REQ_0001(): pass\n",
                _case("test_REQ_0001")) == "saltato"


@pytest.mark.parametrize("source,name,outcome", [
    ("it.skip(`REQ-0001 ${n}`, f);\nit.each(IDS)('accetta %s', f);\n", "accetta REQ-0001", "saltato"),
    ("describe('REQ-0001', () => {\n it.skip('a', f);\n});\nit.each(['REQ-0001'])('valida %s', f);\n",
     "valida REQ-0001", "saltato"),
    ("it(`REQ-0001 ${n}`, f);\n", "g &gt; REQ-0001 1", "coperto"),
    ("describe('REQ-0001', () => {\n it('a', f);\n});\n", "g &gt; REQ-0001 &gt; a", "coperto"),
    ("it(`esporta ${n} REQ-0001`, f);\n", "esporta 1 REQ-0001", "coperto"),
])
def test_title_with_only_the_id_must_come_first(project_root, source, name, outcome):
    assert _one(project_root, JS, source, _case("REQ-0001 1", SKIP, classname=JS),
                _case(name, classname=JS)) == outcome


def test_file_named_like_the_first_folder(project_root):
    for name in ("app.js", "app.py"):
        _write(project_root, name, "x = 1\n")
    assert _one(project_root, "tests/a.test.js", "it('REQ-0001 ok', f);\n",
                _case("REQ-0001 ok", classname="test", file="/app/tests/a.test.js")) == "coperto"
    assert _one(project_root, "tests/unit/O.cs", "namespace app.tests;\nclass O {\n [Fact] public void "
                "REQ_0001_ok() { }\n}\n", _case("REQ_0001_ok", classname="app.tests.O")) == "coperto"


@pytest.mark.parametrize("path", ["services/worker/tests/a.test.js",
                                  "/repo/services/worker/tests/a.test.js"])
def test_js_result_of_another_component(project_root, path):
    _write(project_root, "services/worker/tests/a.test.js", "it('REQ-0001 ok', f);\n")
    assert _one(project_root, "services/api/tests/a.test.js", "it('REQ-0001 ok', f);\n",
                _case("REQ-0001 ok", classname=path), tests="services/api/tests") == "senza esito"


def test_file_lookups_are_shared(project_root, monkeypatch):
    _doc(project_root, _req(1))
    _write(project_root, "tests/test_a.py", "def test_REQ_0001(): pass\n")
    _results(project_root, *(_case("test_REQ_0001", classname=".".join(["a"] * 15) + f".b{i}")
                             for i in range(300)))
    calls = []
    real = type(project_root).is_file
    monkeypatch.setattr(type(project_root), "is_file", lambda self: calls.append(1) or real(self))
    _trace(project_root)
    assert len(calls) < 600
