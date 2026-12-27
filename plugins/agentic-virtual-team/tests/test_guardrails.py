import os
import subprocess
import time

import pytest

from avt import guardrails
from avt.errors import AvtError

GUARD = "skills/overengineering-guardrails/scripts/guardrail-check.py"
INDUCTION = "skills/induction-method/scripts/induction-notes-check.py"

PARAMS = {"guardrails.max_new_abstractions": 2, "guardrails.small_n_threshold": 50,
          "guardrails.min_speedup_percent": 5}


def _diff(path, added, removed=()):
    body = "".join(f"-{line}\n" for line in removed) + "".join(f"+{line}\n" for line in added)
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -1,{len(removed)} +1,{len(added)} @@\n{body}")


def _codes(details):
    return [d.code for d in details]


def _write(root, name, text):
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path


def test_abstractions():
    three = _diff("src/a.py", ["class OrderRepositoryBase(ABC):", "    pass",
                               "class PaymentStrategy(Protocol):", "    pass"]) + \
        _diff("src/e.ts", ["export interface Exporter {", "}"])
    extra, details = guardrails.check_diff(three, None, PARAMS)
    assert _codes(details) == ["TOO_MANY_ABSTRACTIONS"]
    assert details[0].severity == "error" and extra["abstractions"] == 3
    assert "OrderRepositoryBase" in details[0].message
    two = _diff("src/a.py", ["class OrderRepositoryBase(ABC):", "class Plain(Protocol):"])
    extra, details = guardrails.check_diff(two, None, PARAMS)
    assert details == [] and extra["abstractions"] == 2


@pytest.mark.parametrize("line", [
    "abstract class Shape {", "public abstract class Shape", "class Whatever(abc.ABC):",
    "class Whatever(Protocol[T]):", "class UserFactory:", "public interface IRepo",
    "class PaymentProvider extends Base {"])
def test_abstraction_forms(line):
    extra, _ = guardrails.check_diff(_diff("src/x.py", [line]), None, PARAMS)
    assert extra["abstractions"] == 1


@pytest.mark.parametrize("line", [
    "class Order:", "class Order(BaseModel):", "x = 'class FooBase'", "# interface Foo",
    "def interface_name():"])
def test_not_abstractions(line):
    extra, _ = guardrails.check_diff(_diff("src/x.py", [line]), None, PARAMS)
    assert extra["abstractions"] == 0


def test_low_gain():
    added = ["@lru_cache(maxsize=None)", "def f(x):"] + [f"    a{i} = {i}" for i in range(38)]
    diff = _diff("src/a.py", added, [f"old{i}" for i in range(10)])
    extra, details = guardrails.check_diff(diff, 20, PARAMS)
    assert _codes(details) == ["LOW_GAIN_HIGH_COST"] and details[0].severity == "error"
    assert (extra["added_lines"], extra["removed_lines"]) == (40, 10)
    assert guardrails.check_diff(diff, None, PARAMS)[1] == []
    assert guardrails.check_diff(diff, 50, PARAMS)[1] == []  # N non sotto la soglia


def test_low_gain_needs_doubled_lines():
    diff = _diff("src/a.py", ["@cache", "def f(x):", "    return x"], ["a", "b"])
    assert guardrails.check_diff(diff, 5, PARAMS)[1] == []


def test_custom_structure():
    diff = _diff("src/ll.py", ["class LinkedList:", "    pass"])
    _, details = guardrails.check_diff(diff, None, PARAMS)
    assert _codes(details) == ["CUSTOM_STRUCTURE_STDLIB_AVAILABLE"]
    assert details[0].severity == "warning" and "collections.deque" in details[0].message
    heap = _diff("src/h.py", ["class Heap:"])
    assert "heapq" in guardrails.check_diff(heap, None, PARAMS)[1][0].message


def test_diff_package():
    package = (
        "# Pacchetto di revisione\n\n## Log\n```\nabc123 feat: x\n```\n\n"
        "## Statistiche\n```\n a.py | 1 +\n```\n\n## Diff\n```diff\n"
        "diff --git a/src/a.py b/src/a.py\nnew file mode 100644\n--- /dev/null\n+++ b/src/a.py\n"
        "@@ -0,0 +1,2 @@\n+class ABase(ABC):\n+    pass\n"
        "diff --git a/old.py b/new.py\nsimilarity index 90%\nrename from old.py\nrename to new.py\n"
        "diff --git a/logo.png b/logo.png\nindex 1..2 100644\n"
        "Binary files a/logo.png and b/logo.png differ\n```\n")
    extra, details = guardrails.check_diff(package, None, PARAMS)
    assert details == [] and extra["abstractions"] == 1 and extra["added_lines"] == 2


def test_diff_without_files_is_invalid():
    with pytest.raises(AvtError) as exc:
        guardrails.check_diff("niente da vedere\n", None, PARAMS)
    assert exc.value.code == "DIFF_INVALID"


@pytest.mark.parametrize("key,value", [
    ("guardrails.max_new_abstractions", -1), ("guardrails.max_new_abstractions", "due"),
    ("guardrails.max_new_abstractions", True), ("guardrails.small_n_threshold", None),
    ("guardrails.min_speedup_percent", -5)])
def test_bad_parameter(key, value):
    with pytest.raises(AvtError) as exc:
        guardrails.check_diff(_diff("a.py", ["x"]), None, {**PARAMS, key: value})
    assert exc.value.code == "PARAMETER_INVALID" and exc.value.status == "error"


def test_huge_single_line_is_linear():
    huge = "class X" + " " * 5_000_000 + "(" + "A" * 1000
    diff = _diff("a.py", [huge, "@cache" + "x" * 5_000_000])
    start = time.perf_counter()
    guardrails.check_diff(diff, 5, PARAMS)
    guardrails.check_induction("## Induzione\nInvariante: " + "-" * 5_000_000 + "\n"
                               + "Passo" + ":" * 5_000_000 + "\n" + "O(" * 2_000_000)
    assert time.perf_counter() - start < 30


# ---------------------------------------------------------------- induzione

GOOD = """# Report

## Induzione
- Invariante: `seen` contiene i primi k elementi
- Caso base: lista vuota
- Passo: aggiungo l'elemento k+1
- Complessità: O(n log n) tempo, O(n) spazio

## Altro
"""


def test_induction():
    assert guardrails.check_induction(GOOD) == []
    no_step = GOOD.replace("- Passo: aggiungo l'elemento k+1\n", "")
    details = guardrails.check_induction(no_step)
    assert _codes(details) == ["INVARIANT_MISSING"] and "Passo" in details[0].message
    assert "Invariante" not in details[0].message
    linear = GOOD.replace("O(n log n) tempo, O(n) spazio", "lineare")
    assert _codes(guardrails.check_induction(linear)) == ["COMPLEXITY_MISSING"]
    assert _codes(guardrails.check_induction("# Report\n\nNiente.\n")) == [
        "INVARIANT_MISSING", "COMPLEXITY_MISSING"]


def test_induction_variants():
    alt = GOOD.replace("## Induzione", "## Metodo di induzione").replace("- Passo:", "**Passo:**")
    assert guardrails.check_induction(alt) == []
    empty = GOOD.replace("lista vuota", "")
    assert "Caso base" in guardrails.check_induction(empty)[0].message
    folded = GOOD.replace("- Caso base: lista vuota", "- Caso base:\n  lista vuota")
    assert guardrails.check_induction(folded) == []
    outside = "## Altro\n- Invariante: x\n- Caso base: y\n- Passo: z\n- Complessità: O(1)\n"
    assert len(guardrails.check_induction(outside)) == 2


# ---------------------------------------------------------------- script

def test_guardrail_script(run_script, project_root):
    ok = _write(project_root, "ok.diff", _diff("a.py", ["x = 1"]))
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", ok.name)
    assert code == 0 and out["status"] == "pass" and out["abstractions"] == 0
    bad = _write(project_root, "bad.diff", _diff("a.py", [f"class A{i}Base(ABC):" for i in range(3)]))
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", str(bad))
    assert code == 1 and out["details"][0]["code"] == "TOO_MANY_ABSTRACTIONS"


def test_guardrail_script_expected_n_and_parameters(run_script, project_root):
    diff = _diff("a.py", ["@lru_cache", *[f"x{i}" for i in range(9)]])
    _write(project_root, "c.diff", diff)
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", "c.diff",
                           "--expected-n", "20")
    assert code == 1 and out["details"][0]["code"] == "LOW_GAIN_HIGH_COST"
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", "c.diff",
                           "--expected-n", "-3")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    params = project_root / ".team-memory" / "calibrazione"
    params.mkdir(parents=True)
    (params / "parametri.yaml").write_text(
        "profiles:\n  cloud:\n    guardrails.max_new_abstractions:\n      value: -2\n",
        encoding="utf-8")
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", "c.diff")
    assert code == 2 and out["details"][0]["code"] == "PARAMETER_INVALID"


def test_guardrail_script_inputs(run_script, project_root, tmp_path):
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", "manca.diff")
    assert code == 1 and out["details"][0]["code"] == "DIFF_NOT_FOUND"
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", "../x.diff")
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
    outside = _write(tmp_path, "fuori.diff", _diff("a.py", ["x"]))
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", str(outside))
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"  # S17
    big = project_root / "big.diff"
    big.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", "big.diff")
    assert code == 1 and out["details"][0]["code"] == "INPUT_TOO_LARGE"
    _write(project_root, "vuoto.diff", "niente\n")
    code, out = run_script(GUARD, "--root", str(project_root), "check", "--diff", "vuoto.diff")
    assert code == 1 and out["details"][0]["code"] == "DIFF_INVALID"


def test_induction_script(run_script, project_root):
    _write(project_root, "r.md", GOOD)
    code, out = run_script(INDUCTION, "--root", str(project_root), "r.md")
    assert code == 0 and out["status"] == "pass"
    _write(project_root, "r2.md", GOOD.replace("O(n log n) tempo, O(n) spazio", "veloce"))
    code, out = run_script(INDUCTION, "--root", str(project_root), "r2.md")
    assert code == 1 and out["details"][0]["code"] == "COMPLEXITY_MISSING"
    code, out = run_script(INDUCTION, "--root", str(project_root), "manca.md")
    assert code == 1 and out["details"][0]["code"] == "REPORT_NOT_FOUND"
    (project_root / "grande.md").write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    code, out = run_script(INDUCTION, "--root", str(project_root), "grande.md")
    assert code == 1 and out["details"][0]["code"] == "INPUT_TOO_LARGE"


# ---------------------------------------------------------------- fix round 1

@pytest.mark.parametrize("complexity", ["O(n log(n))", "O(log(n))", "O(1)", "tempo O(n^2)"])
def test_big_o_nested_parentheses(complexity):
    text = GOOD.replace("O(n log n) tempo, O(n) spazio", complexity)
    assert guardrails.check_induction(text) == []


def test_big_o_unclosed_is_bounded():
    text = "## Induzione\n- Invariante: a\n- Caso base: b\n- Passo: c\n- Complessità: " \
        + "O(" * 5000 + "\n"
    start = time.perf_counter()
    details = guardrails.check_induction(text)
    assert time.perf_counter() - start < 5
    assert _codes(details) == ["COMPLEXITY_MISSING"]


def test_many_custom_structures_are_bounded():
    diff = _diff("src/a.py", ["class Heap:"] * 5000 + [f"class X{i}Base(ABC):" for i in range(300)])
    extra, details = guardrails.check_diff(diff, None, PARAMS)
    assert extra["custom_structures"] == 5000 and extra["abstractions"] == 300
    assert len(extra["abstraction_names"]) == guardrails.MAX_NAMES
    assert len(details) <= 1002
    assert "DETAILS_TRUNCATED" in _codes(details) and "TOO_MANY_ABSTRACTIONS" in _codes(details)


def test_absolute_path_under_root_rejects_links(project_root):
    target = project_root / "real"
    target.mkdir()
    (target / "d.diff").write_text(_diff("a.py", ["x"]), encoding="utf-8")
    try:
        (project_root / "link").symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        junction = subprocess.run(["cmd", "/c", "mklink", "/J", str(project_root / "link"),
                                   str(target)], capture_output=True) if os.name == "nt" else None
        if junction is None or junction.returncode != 0:
            pytest.skip("collegamenti non creabili")
    with pytest.raises(AvtError) as exc:
        guardrails.read_input(project_root, str(project_root / "link" / "d.diff"), "Diff", "X")
    assert exc.value.code == "INPUT_UNREADABLE"
    assert guardrails.read_input(project_root, str(target / "d.diff"), "Diff", "X")


@pytest.mark.parametrize("line", ["class Foo:  # not an ABC", "class Foo(Base):  # Protocol",
                                  "class Foo {  // implements ABC"])
def test_base_keywords_in_comments_do_not_count(line):
    assert guardrails.check_diff(_diff("a.py", [line]), None, PARAMS)[0]["abstractions"] == 0


@pytest.mark.parametrize("line", ["class Foo(Base, ABC):", "class Foo(abc.ABC):  # x",
                                  "class Foo implements Protocol {"])
def test_base_keywords_in_base_list_count(line):
    assert guardrails.check_diff(_diff("a.py", [line]), None, PARAMS)[0]["abstractions"] == 1


def test_low_gain_message_does_not_claim_a_measure():
    diff = _diff("a.py", ["@cache"] + ["x"] * 9)
    message = guardrails.check_diff(diff, 5, PARAMS)[1][0].message
    assert "guadagno non dimostrato" in message and "atteso sotto" not in message


@pytest.mark.parametrize("old,new", [
    ("- Invariante:", "1. **Invariante**:"), ("- Passo:", "2) Passo:"),
    ("- Complessità:", "- Complessita:"), ("- Complessità:", "**Complessità:**")])
def test_induction_label_variants(old, new):
    assert guardrails.check_induction(GOOD.replace(old, new)) == []


def test_induction_nfd_input():
    import unicodedata
    assert guardrails.check_induction(unicodedata.normalize("NFD", GOOD)) == []


def test_induction_h3_and_fences():
    assert guardrails.check_induction(GOOD.replace("## Induzione", "### Induzione")) == []
    fenced = "```\n## Induzione\n```\n" + GOOD.replace("## Induzione", "## Note")
    assert len(guardrails.check_induction(fenced)) == 2
    inner = GOOD.replace("- Passo:", "```\n## Titolo finto\n```\n- Passo:")
    assert guardrails.check_induction(inner) == []
    sub = GOOD.replace("- Passo:", "#### Dettaglio\n- Passo:")
    assert guardrails.check_induction(sub) == []


def test_complexity_label_absent_says_so():
    text = GOOD.replace("- Complessità: O(n log n) tempo, O(n) spazio\n", "")
    message = guardrails.check_induction(text)[0].message
    assert _codes(guardrails.check_induction(text)) == ["COMPLEXITY_MISSING"]
    assert "etichetta" in message and "notazione" not in message
    no_o = guardrails.check_induction(GOOD.replace("O(n log n) tempo, O(n) spazio", "veloce"))
    assert "notazione" in no_o[0].message


def test_read_input_outside_root_refused(project_root, tmp_path, run_script):
    """S17: ogni file di input fuori dalla radice -> INPUT_OUTSIDE_ROOT `fail`, anche assoluto
    (guardrail, note di induzione, --diff degli adattatori)."""
    outside = _write(tmp_path, "fuori.md", GOOD)
    with pytest.raises(AvtError) as exc:
        guardrails.read_input(project_root, str(outside), "Report", "REPORT_NOT_FOUND")
    assert exc.value.code == "INPUT_OUTSIDE_ROOT" and exc.value.status == "fail"
    code, out = run_script(INDUCTION, "--root", str(project_root), str(outside))
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
    inside = _write(project_root, "dentro.md", GOOD)
    assert guardrails.read_input(project_root, str(inside), "Report", "X") == GOOD


def test_many_custom_structures_single_truncation():
    """M10: oltre il tetto un solo DETAILS_TRUNCATED, e LOW_GAIN_HIGH_COST resta visibile."""
    from avt.text import MAX_DETAILS
    text = _diff("src/a.py", ["class FooBase(ABC):", "class BarBase(ABC):", "class BazBase(ABC):"])
    for i in range(MAX_DETAILS + 5):
        text += _diff(f"src/s{i}.py", ["class Stack:", "    pass"])
    extra, details = guardrails.check_diff(text, 1, PARAMS)
    codes = _codes(details)
    assert codes.count("DETAILS_TRUNCATED") == 1 and len(details) <= MAX_DETAILS + 1
    truncated = details[codes.index("DETAILS_TRUNCATED")]
    assert f"su {MAX_DETAILS + 5}" in truncated.message  # il totale vero delle strutture
    assert "LOW_GAIN_HIGH_COST" in codes and "TOO_MANY_ABSTRACTIONS" in codes
    assert extra["custom_structures"] == MAX_DETAILS + 5


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="os.mkfifo assente")
def test_fifo_argument(project_root, run_script):
    os.mkfifo(project_root / "pipe")
    for args in ((GUARD, "check", "--diff", "pipe"), (INDUCTION, "pipe")):
        code, out = run_script(*args)
        assert code == 1 and out["status"] == "fail"
        assert out["details"][0]["code"] == "INPUT_UNREADABLE"


def test_guardrail_script_uses_the_active_profile(run_script, project_root, local_parameter):
    _write(project_root, "a.diff", _diff("a.py", [f"class A{i}Base(ABC):" for i in range(2)]))
    code, out = run_script(GUARD, "check", "--diff", "a.diff")
    assert code == 0, out
    local_parameter("guardrails.max_new_abstractions", 1)
    code, out = run_script(GUARD, "check", "--diff", "a.diff")
    assert code == 1 and out["details"][0]["code"] == "TOO_MANY_ABSTRACTIONS"
