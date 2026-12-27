"""`explain-read.py`: scansioni complete, stime sbagliate e cicli annidati in un piano PostgreSQL."""
import json
import time

import pytest

from avt import explainplan
from avt.errors import AvtError

SCRIPT = "skills/review-database/scripts/explain-read.py"


def _node(kind="Index Scan", plan=1, actual=None, loops=1, plans=(), **more):
    node = {"Node Type": kind, "Parallel Aware": False, "Startup Cost": 0.0, "Total Cost": 10.0,
            "Plan Rows": plan, "Plan Width": 8}
    if actual is not None:
        node |= {"Actual Startup Time": 0.01, "Actual Total Time": 1.5, "Actual Rows": actual,
                 "Actual Loops": loops}
    node |= more
    if plans:
        node["Plans"] = list(plans)
    return node


def _join(outer, inner, plan=1, actual=None, loops=1, extra=()):
    return _node("Nested Loop", plan, actual, loops,
                 [outer | {"Parent Relationship": "Outer"},
                  inner | {"Parent Relationship": "Inner"}, *extra])


def _plan(node):
    return [{"Plan": node, "Planning Time": 0.2, "Triggers": []}]


def _codes(node, rows=10_000, severity=None):
    return [d.code for d in explainplan.read(_plan(node), rows)
            if severity in (None, d.severity)]


def _seq(plan=1, actual=None, loops=1, removed=None, **more):
    if removed is not None:
        more |= {"Filter": "(email = 'mario.rossi@azienda.it'::text)",
                 "Rows Removed by Filter": removed}
    return _node("Seq Scan", plan, actual, loops, **{"Relation Name": "ordini", "Alias": "o"} | more)


# Uscita di EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) nella forma di PostgreSQL 16
REAL = """[
  {
    "Plan": {
      "Node Type": "Gather", "Parallel Aware": false, "Async Capable": false,
      "Startup Cost": 1000.00, "Total Cost": 11614.43, "Plan Rows": 1, "Plan Width": 244,
      "Actual Startup Time": 0.412, "Actual Total Time": 38.120, "Actual Rows": 1, "Actual Loops": 1,
      "Workers Planned": 2, "Workers Launched": 2, "Single Copy": false,
      "Shared Hit Blocks": 6400, "Shared Read Blocks": 0,
      "Plans": [
        {
          "Node Type": "Seq Scan", "Parent Relationship": "Outer", "Parallel Aware": true,
          "Async Capable": false, "Relation Name": "clienti", "Alias": "clienti",
          "Startup Cost": 0.00, "Total Cost": 10614.33, "Plan Rows": 1, "Plan Width": 244,
          "Actual Startup Time": 22.1, "Actual Total Time": 34.0, "Actual Rows": 0, "Actual Loops": 3,
          "Filter": "(email = 'mario.rossi@azienda.it'::text)",
          "Rows Removed by Filter": 333333, "Shared Hit Blocks": 6400,
          "Workers": []
        }
      ]
    },
    "Planning": {"Shared Hit Blocks": 0},
    "Planning Time": 0.081, "Triggers": [], "Execution Time": 38.150
  }
]"""


def test_real_plan_parallel_seq_scan(project_root, run_script):
    (project_root / "piano.json").write_text(REAL, encoding="utf-8")
    code, out = run_script(SCRIPT, "--file", "piano.json")
    assert (code, out["status"], out["analyzed"], out["nodes"]) == (1, "fail", True, 2)
    assert [d["code"] for d in out["details"]] == ["SEQ_SCAN_LARGE"]
    detail = out["details"][0]
    assert "999999" in detail["message"] and detail["where"] == "nodo 2: Seq Scan clienti"
    assert "mario" not in json.dumps(out)  # il testo della query resta nel file
    code, out = run_script(SCRIPT, "--file", "piano.json", "--rows", "999999")
    assert (code, out["status"], out["details"]) == (0, "pass", [])
    assert out["seq_scan_rows"] == 999999


def test_seq_scan_threshold_and_loops():
    assert _codes(_seq(10_000, 10_000)) == []
    assert _codes(_seq(10_001, 10_001)) == ["SEQ_SCAN_LARGE"]
    assert _codes(_seq(5, 5, removed=9_996)) == ["SEQ_SCAN_LARGE"]
    assert _codes(_seq(11, 11, loops=1000)) == ["SEQ_SCAN_LARGE"]
    assert _codes(_seq(50_000, 0, loops=0)) == []  # mai eseguito


def test_partitions_are_summed_on_the_parent():
    parts = [_seq(9_000, 9_000, **{"Relation Name": f"ev_{i}"}) for i in range(100)]
    for kind in ("Append", "Merge Append"):
        details = explainplan.read(_plan(_node(kind, 900_000, 900_000, plans=parts)), 10_000)
        assert [(d.code, d.severity, d.where) for d in details] == [
            ("SEQ_SCAN_LARGE", "error", f"nodo 1: {kind}")]
        assert "900000 righe" in details[0].message and "100 Seq Scan" in details[0].message
    nested = _node("Append", 12, 12, plans=[_node("Append", 6, 6, plans=[_seq(6_000, 6_000)]),
                                            _seq(6_000, 6_000)])
    assert _codes(nested) == ["SEQ_SCAN_LARGE"]
    assert _codes(_node("Append", 9, 9, plans=[_seq(4_000, 4_000), _seq(50_000, 0, 0)])) == []


def _estimate(plan, actual, loops=1, kind="Index Scan"):
    return [d.severity for d in explainplan.read(_plan(_node(kind, plan, actual, loops)), 10_000)
            if d.code == "ROWS_MISESTIMATED"]


def test_estimates():
    assert _estimate(101, 1001) == []
    assert _estimate(100, 1001) == ["error"]
    assert _estimate(1, 11, loops=100) == ["error"]
    # pochi numeri, o meno righe del previsto (può essere un LIMIT): solo un avviso
    assert _estimate(100, 1000) == ["warning"]
    assert _estimate(1, 12) == ["warning"]
    assert _estimate(100_000, 10) == ["warning"]
    assert _estimate(9, 0) == _estimate(0, 0) == []
    assert _estimate(1, 0.33, loops=3) == []  # PostgreSQL 18: medie con decimali
    assert _estimate(500, 0, kind="BitmapAnd") == []  # riporta sempre 0 righe


def test_merge_join_rereads_the_inner_side():
    scan = _node("Index Scan", 1000, 100_000)

    def join(side):
        other = "Inner" if side == "Outer" else "Outer"
        return _node("Merge Join", 100_000, 100_000, plans=[
            _node(plan=1000, actual=1000) | {"Parent Relationship": other},
            _node("Sort", 1000, 1000, plans=[scan]) | {"Parent Relationship": side}])
    assert _codes(join("Inner"), severity="error") == []
    assert _codes(join("Inner"), severity="warning") == ["ROWS_MISESTIMATED"]
    assert _codes(join("Outer"), severity="error") == ["ROWS_MISESTIMATED"]


def test_nested_loop():
    few, many = _node(plan=100, actual=100), _node(plan=10_001, actual=10_001)
    assert _codes(_join(few, _node(plan=1, actual=1, loops=100), 100, 100)) == []
    assert _codes(_join(many, _node(plan=1, actual=1, loops=10_001), 10_001, 10_001)) == [
        "NESTED_LOOP_LARGE"]
    # anche le ricerche a vuoto costano
    assert "NESTED_LOOP_LARGE" in _codes(_join(many, _node(plan=1, actual=0, loops=10_001), 1, 1))
    # una sola passata non è un ciclo che si ripete
    assert _codes(_join(_node(actual=1), _node(plan=20_000, actual=20_000), 20_000, 20_000)) == []
    # il lato interno si riconosce dalla relazione, non dalla posizione
    join = _join(few, _node(plan=1, actual=1, loops=100), 100, 100, extra=[
        _node("Result", 1, 1, 100, **{"Parent Relationship": "SubPlan"})])
    assert _codes(join) == []
    join["Plans"].reverse()
    assert _codes(join) == []


def test_nested_loop_looks_at_the_whole_inner_side():
    outer = _node(plan=100, actual=100)
    lines = _node(plan=5000, actual=5000, loops=100, **{"Relation Name": "righe"})
    join = _join(outer, _node("Aggregate", 1, 1, 100, [lines]), 100, 100)
    details = explainplan.read(_plan(join), 10_000)
    assert [(d.code, d.where) for d in details] == [("NESTED_LOOP_LARGE", "nodo 1: Nested Loop")]
    assert "nodo 4: Index Scan righe" in details[0].message and "500000" in details[0].message
    # Memoize risponde dalla memoria: contano le letture vere del figlio
    many = _node(plan=50_000, actual=50_000)
    for loops, codes in ((20, []), (20_000, ["NESTED_LOOP_LARGE"])):
        memo = _node("Memoize", 1, 1, 50_000, [_node(plan=1, actual=1, loops=loops)])
        assert _codes(_join(many, memo, 50_000, 50_000)) == codes
    # letto una volta sola e poi tenuto in memoria: non si ripete
    kept = _node("Materialize", 50, 50, 100, [_node(plan=50_000, actual=50_000)])
    assert _codes(_join(outer, kept, 5000, 5000)) == []
    # si ripete per il ciclo più esterno, non per quello più vicino
    near = _join(_node(plan=1, actual=1, loops=1000), _node(plan=100, actual=100, loops=1000),
                 1, 1, 1000)
    details = explainplan.read(_plan(_join(_node(plan=1000, actual=1000), near, 1000, 1000)), 10_000)
    assert [(d.code, d.where) for d in details] == [("NESTED_LOOP_LARGE", "nodo 1: Nested Loop")]


def test_correlated_subplan_is_a_loop():
    def plan(loops):
        return _node(plan=1_000_000, actual=1_000_000, plans=[
            _node(plan=1, actual=1, loops=loops) | {"Parent Relationship": "SubPlan"}])
    assert _codes(plan(1_000_000)) == ["NESTED_LOOP_LARGE"]
    assert _codes(plan(1)) == []  # non correlata: una passata


def test_deep_nested_loops_are_linear():
    node = _node(plan=1, actual=1)
    start = time.perf_counter()
    for _ in range(50_000):
        node = _join(_node(plan=1, actual=1), node, 1, 1)
    assert _codes(node) == []
    assert time.perf_counter() - start < 10


@pytest.mark.parametrize("kind", ["Foreign Scan", "Custom Scan"])
def test_remote_work_is_never_a_pass(project_root, run_script, kind):
    remote = _node(kind, 5, 5, **{"Remote SQL": "SELECT 'mario'"})
    (project_root / "p.json").write_text(json.dumps(_plan(remote)), encoding="utf-8")
    code, out = run_script(SCRIPT, "--file", "p.json")
    assert (code, [d["code"] for d in out["details"]]) == (3, ["REMOTE_NOT_VISIBLE"])
    assert "mario" not in json.dumps(out)
    assert _codes(_node(kind, 5, 0, 0)) == []  # mai eseguito


def test_summary_counts_warnings(project_root, run_script):
    (project_root / "p.json").write_text(json.dumps(_plan(_node(plan=1, actual=12))),
                                         encoding="utf-8")
    code, out = run_script(SCRIPT, "--file", "p.json")
    assert code == 0 and out["summary"].startswith("Nessun errore tra i controlli, 1 da leggere")


def test_auto_explain_object(project_root, run_script):
    data = {"Query Text": "select 'mario'", "Plan": _seq(20_000, 20_000)}
    (project_root / "p.json").write_text(json.dumps(data), encoding="utf-8")
    code, out = run_script(SCRIPT, "--file", "p.json")
    assert (code, out["details"][0]["code"]) == (1, "SEQ_SCAN_LARGE")
    assert "mario" not in json.dumps(out)


def test_subplans_are_visited():
    scan = _seq(20, 20, loops=1000)
    for kind, more in (("InitPlan", []), ("SubPlan", ["NESTED_LOOP_LARGE"])):
        top = _node(plan=1000, actual=1000, plans=[scan | {"Parent Relationship": kind}])
        assert _codes(top) == [*more, "SEQ_SCAN_LARGE"]


def test_without_analyze_is_never_a_pass(project_root, run_script):
    (project_root / "p.json").write_text(json.dumps(_plan(_seq(5, Filter="x"))), encoding="utf-8")
    code, out = run_script(SCRIPT, "--file", "p.json")
    assert (code, out["status"], out["analyzed"]) == (3, "not_run", False)
    assert [d["code"] for d in out["details"]] == ["PLAN_NOT_ANALYZED"]
    assert "ROWS_MISESTIMATED" in out["details"][0]["message"]
    assert _codes(_seq(20_000), severity="error") == ["SEQ_SCAN_LARGE"]
    assert _codes(_join(_node(plan=300), _node(plan=50)), severity="error") == ["NESTED_LOOP_LARGE"]
    assert _codes(_join(_node(plan=1), _node(plan=50_000)), severity="error") == []
    inner = _join(_node(plan=100), _node(plan=90))
    assert _codes(_join(_node(plan=2), inner), severity="error") == ["NESTED_LOOP_LARGE"]
    assert "per difetto" in out["details"][0]["message"]


def test_deep_plan(project_root, run_script):
    node = _seq(20_000, 20_000)
    for _ in range(250):
        node = _node("Materialize", 20_000, 20_000, plans=[node])
    (project_root / "p.json").write_text(json.dumps(_plan(node)), encoding="utf-8")
    code, out = run_script(SCRIPT, "--file", "p.json")
    assert (code, out["nodes"], out["details"][0]["code"]) == (1, 251, "SEQ_SCAN_LARGE")
    for _ in range(50_000):  # la visita non è ricorsiva
        node = _node("Materialize", 20_000, 20_000, plans=[node])
    assert _codes(node) == ["SEQ_SCAN_LARGE"]


def test_wide_plan_is_linear_and_capped():
    start = time.perf_counter()
    node = _node("Result", 1, 1, plans=[_seq(20_000, 20_000)] * 100_000)
    details = explainplan.read(_plan(node), 10_000)
    assert len(details) == 1001 and details[-1].code == "DETAILS_TRUNCATED"
    assert time.perf_counter() - start < 10


def _without(key):
    node = _seq(5, 5)
    del node[key]
    return _plan(node)


@pytest.mark.parametrize("data", [
    None, 3, "x", [], {}, [[]], [{}], [{"Plan": []}], [{"Plan": {}}], {"Plan": None},
    {"query_block": {"select_id": 1}},  # MySQL
    _plan(_seq(5, 5)) + [{"Utility Statement": "x"}],
    _without("Plan Rows"), _without("Actual Rows"), _without("Actual Loops"),
    _plan(_seq("5", 5)), _plan(_seq(True, 5)), _plan(_seq(-1, 5)), _plan(_seq(5, float("nan"))),
    _plan(_seq(5, float("inf"))), _plan(_seq(5, 10 ** 400)), _plan(_seq(5, 5, removed="7")),
    _plan(_node("(email = 'mario@azienda.it')", 5, 5)), _plan(_node(None, 5, 5)),
    _plan(_seq(5, 5) | {"Relation Name": ["a"]}), _plan(_seq(5, 5) | {"Plans": {}}),
    _plan(_node(plan=5, actual=5, plans=[7])), _plan(_node(plan=5, actual=5, plans=[_seq(5)])),
    _plan(_node(plan=5, plans=[_seq(5, 5)])), _plan(_node("Nested Loop", 5, 5)),
    _plan(_node("Nested Loop", 5, 5, plans=[_seq(5, 5), _seq(5, 5)])),
])
def test_other_formats_are_not_read(data):
    with pytest.raises(AvtError) as exc:
        explainplan.read(data, 10_000)
    assert (exc.value.code, exc.value.status) == ("FORMAT_UNSUPPORTED", "not_run")
    assert "mario" not in exc.value.message


@pytest.mark.parametrize("text", [
    "", "Seq Scan on clienti  (cost=0.00..1.01 rows=1 width=4)\n  Filter: (nome = 'mario')",
    '[{"Plan": ', '[{"Plan": {"Node Type": "Result", "Plan Rows": NaN}}]', "[" * 200_000,
    "<ShowPlanXML/>"], ids=["vuoto", "testo", "tronco", "nan", "profondo", "xml"])
def test_unreadable_text(project_root, run_script, text):
    (project_root / "p.json").write_text(text, encoding="utf-8")
    code, out = run_script(SCRIPT, "--file", "p.json")
    assert (code, out["details"][0]["code"]) == (3, "FORMAT_UNSUPPORTED")
    assert "mario" not in json.dumps(out)


def test_input_file_rules(project_root, run_script, tmp_path):
    def code(*args):
        return run_script(SCRIPT, *args)[1]["details"][0]["code"]

    (tmp_path / "fuori.json").write_text(REAL, encoding="utf-8")
    (project_root / "grande.json").write_bytes(b" " * (5 * 1024 * 1024 + 1))
    (project_root / "utf16.json").write_bytes(REAL.encode("utf-16"))
    assert code("--file", "manca.json") == "INPUT_NOT_FOUND"
    assert code("--file", "../fuori.json") == "INPUT_OUTSIDE_ROOT"
    assert code("--file", "grande.json") == "INPUT_TOO_LARGE"
    assert code("--file", "utf16.json") == "INPUT_UNREADABLE"
    for rows in ("0", "-1", "x"):
        assert code("--file", "grande.json", "--rows", rows) == "ARGS_INVALID"
    try:
        (project_root / "link.json").symlink_to(tmp_path / "fuori.json")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    assert code("--file", "link.json") == "INPUT_UNREADABLE"
