import copy
import json

import pytest
import yaml

from avt import options
from avt.errors import AvtError

SCRIPT = "skills/architecture-design/scripts/options-score.py"

OPTIONS = {"options": [
    {"id": "A", "name": "Monolite modulare", "ratings": {
        "NFR-0004": {"value": 4, "reason": "un solo processo"},
        "NFR-0007": {"value": 3, "reason": "un solo punto di guasto"}}},
    {"id": "B", "name": "Servizi separati", "ratings": {
        "NFR-0004": {"value": 3, "reason": "una chiamata di rete in piu"},
        "NFR-0007": {"value": 5, "reason": "guasto isolato per servizio"}}},
]}
WEIGHTS = {"weights": {"NFR-0004": 0.6, "NFR-0007": 0.4}}


def _codes(details):
    return [d.code for d in details]


def _score(opts=OPTIONS, weights=WEIGHTS):
    return options.score(copy.deepcopy(opts), copy.deepcopy(weights))


def test_score_example():
    data, details = _score()
    assert details == []
    assert [s["id"] for s in data["scores"]] == ["B", "A"]
    assert data["scores"][0]["score"] == 3.8 and data["scores"][1]["score"] == 3.6
    assert data["scores"][0]["contributions"] == {"NFR-0004": 1.8, "NFR-0007": 2.0}
    assert data["scores"][0]["name"] == "Servizi separati"
    assert data["best"] == ["B"]


def test_score_tie():
    opts = copy.deepcopy(OPTIONS)
    opts["options"][1]["ratings"] = copy.deepcopy(opts["options"][0]["ratings"])
    data, details = _score(opts)
    assert details == [] and data["best"] == ["A", "B"]
    assert [s["id"] for s in data["scores"]] == ["A", "B"]


@pytest.mark.parametrize("weights,code", [
    ({"NFR-0004": 0.6, "NFR-0007": 0.5}, "WEIGHTS_NOT_NORMALIZED"),
    ({"NFR-0004": 1.1, "NFR-0007": -0.1}, "WEIGHTS_NOT_NORMALIZED"),
    ({"NFR-0004": True, "NFR-0007": 0.0}, "WEIGHTS_NOT_NORMALIZED"),
    ({"NFR-0004": "0.6", "NFR-0007": 0.4}, "WEIGHTS_NOT_NORMALIZED"),
    ({"NFR-0004": float("nan"), "NFR-0007": 0.4}, "WEIGHTS_NOT_NORMALIZED"),
])
def test_score_bad_weights(weights, code):
    data, details = _score(weights={"weights": weights})
    assert code in _codes(details) and data["scores"] == []
    assert all(d.severity == "error" for d in details)


def _opts_with(**ratings_change):
    opts = copy.deepcopy(OPTIONS)
    opts["options"][0]["ratings"]["NFR-0004"] = ratings_change
    return opts


@pytest.mark.parametrize("rating,code", [
    ({"value": 4, "reason": ""}, "RATING_WITHOUT_REASON"),
    ({"value": 4, "reason": "   "}, "RATING_WITHOUT_REASON"),
    ({"value": 4}, "RATING_WITHOUT_REASON"),
    ({"value": 6, "reason": "x"}, "RATING_INVALID"),
    ({"value": 0, "reason": "x"}, "RATING_INVALID"),
    ({"value": 3.5, "reason": "x"}, "RATING_INVALID"),
    ({"value": True, "reason": "x"}, "RATING_INVALID"),
    ({"value": "4", "reason": "x"}, "RATING_INVALID"),
    ({"value": None, "reason": "x"}, "RATING_INVALID"),
])
def test_score_bad_rating(rating, code):
    data, details = _score(_opts_with(**rating))
    assert code in _codes(details) and data["scores"] == [] and data["best"] == []
    assert any(d.where == "A:NFR-0004" for d in details)


def test_score_rating_not_a_mapping():
    opts = copy.deepcopy(OPTIONS)
    opts["options"][0]["ratings"]["NFR-0004"] = 4
    data, details = _score(opts)
    assert "RATING_INVALID" in _codes(details) and data["scores"] == []


def test_score_missing_rating():
    opts = copy.deepcopy(OPTIONS)
    del opts["options"][1]["ratings"]["NFR-0007"]
    data, details = _score(opts)
    assert _codes(details) == ["RATING_MISSING"] and details[0].where == "B:NFR-0007"
    assert data["scores"] == []


def test_score_unweighted_warning():
    opts = copy.deepcopy(OPTIONS)
    opts["options"][0]["ratings"]["NFR-0099"] = {"value": 5, "reason": "extra"}
    data, details = _score(opts)
    assert _codes(details) == ["RATING_UNWEIGHTED"] and details[0].severity == "warning"
    assert data["best"] == ["B"] and data["scores"][1]["score"] == 3.6
    assert "NFR-0099" not in data["scores"][1]["contributions"]


def test_score_structure_errors():
    for opts in ({}, {"options": []}, {"options": ["x"]},
                 {"options": [{"name": "senza id", "ratings": {}}]},
                 {"options": [{"id": "A", "ratings": []}]},
                 {"options": [{"id": "A", "ratings": {}}, {"id": "A", "ratings": {}}]}):
        with pytest.raises(AvtError) as exc:
            options.score(opts, WEIGHTS)
        assert exc.value.code == "INPUT_INVALID" and exc.value.status == "fail"
    with pytest.raises(AvtError):
        options.score(OPTIONS, {"weights": [1]})


def test_count_nodes_basic():
    assert options.count_nodes(5, 10) == 1
    assert options.count_nodes({"a": [1, 2], "b": 3}, 100) == 7
    assert options.count_nodes([], 100) == 1


def test_count_nodes_stops_past_limit():
    assert options.count_nodes(list(range(1000)), 10) > 10


def test_count_nodes_deep_without_recursion():
    deep = node = []
    for _ in range(50_000):
        child = []
        node.append(child)
        node = child
    assert options.count_nodes(deep, 1_000_000) == 50_001


def test_count_nodes_alias_cascade_detected_without_expanding():
    level = ["x"]
    for _ in range(10):
        level = [level] * 9  # 10 oggetti distinti, albero espanso di circa 9**10 nodi
    assert options.count_nodes(level, options.MAX_NODES) > options.MAX_NODES
    loaded = yaml.safe_load(
        "a: &a [x, x]\nb: &b [*a, *a, *a, *a, *a, *a, *a, *a, *a]\n"
        "c: &c [*b, *b, *b, *b, *b, *b, *b, *b, *b]\nd: [*c, *c, *c, *c, *c, *c, *c, *c, *c]\n")
    assert options.count_nodes(loaded, 1000) > 1000
    assert options.count_nodes(loaded, 10**9) == 1 + 2 * 4 + 1 + 2 + 9 * 4 + 1 + 2 + 9 * 9 * 4 + 1 + 2 + 9 * 9 * 9 * 4 \
        or options.count_nodes(loaded, 10**9) > 2000


def test_count_nodes_shared_object_visited_once():
    shared = [1, 2, 3]
    data = [shared, shared]
    assert options.count_nodes(data, 100) == 1 + 4 + 4


def test_count_nodes_circular_reference():
    loop = []
    loop.append(loop)
    assert options.count_nodes(loop, 100) == 2
    assert options.count_nodes(yaml.safe_load("a: &a [*a, 1]"), 100) < 100


def _put(root, name, content):
    path = root / name
    path.write_text(content, encoding="utf-8")
    return path


def test_cli_score(project_root, run_script):
    _put(project_root, "a.yaml", yaml.safe_dump(OPTIONS))
    _put(project_root, "p.yaml", yaml.safe_dump(WEIGHTS))
    code, out = run_script(SCRIPT, "--options", "a.yaml", "--weights", "p.yaml")
    assert code == 0 and out["status"] == "pass" and out["best"] == ["B"]
    assert out["scores"][0]["score"] == 3.8


def test_cli_fail_has_no_scores(project_root, run_script):
    bad = copy.deepcopy(OPTIONS)
    bad["options"][0]["ratings"]["NFR-0004"]["reason"] = ""
    _put(project_root, "a.yaml", yaml.safe_dump(bad))
    _put(project_root, "p.yaml", yaml.safe_dump(WEIGHTS))
    code, out = run_script(SCRIPT, "--options", "a.yaml", "--weights", "p.yaml")
    assert code == 1 and out["status"] == "fail" and out["scores"] == []
    assert out["details"][0]["code"] == "RATING_WITHOUT_REASON"


def test_cli_inputs(project_root, run_script):
    _put(project_root, "p.yaml", yaml.safe_dump(WEIGHTS))
    code, out = run_script(SCRIPT, "--options", "assente.yaml", "--weights", "p.yaml")
    assert code == 1 and out["details"][0]["code"] == "INPUT_NOT_FOUND"
    _put(project_root, "lista.yaml", "- a\n")
    code, out = run_script(SCRIPT, "--options", "lista.yaml", "--weights", "p.yaml")
    assert code == 1 and out["details"][0]["code"] == "INPUT_INVALID"
    _put(project_root, "rotto.yaml", "a: [1, 2\n")
    code, out = run_script(SCRIPT, "--options", "rotto.yaml", "--weights", "p.yaml")
    assert code == 1 and out["details"][0]["code"] == "INPUT_INVALID"
    _put(project_root, "senza-chiave.yaml", "altro: 1\n")
    code, out = run_script(SCRIPT, "--options", "senza-chiave.yaml", "--weights", "p.yaml")
    assert code == 1 and out["details"][0]["code"] == "INPUT_INVALID"
    anchors = ["l0: &l0 [x, x, x, x, x, x, x, x, x, x]"]
    for i in range(1, 8):
        anchors.append(f"l{i}: &l{i} [{', '.join([f'*l{i - 1}'] * 10)}]")
    _put(project_root, "cascata.yaml", "\n".join(anchors) + "\n")
    code, out = run_script(SCRIPT, "--options", "cascata.yaml", "--weights", "p.yaml")
    assert code == 1 and out["details"][0]["code"] == "INPUT_TOO_LARGE"


def test_cli_too_large_file(project_root, run_script, monkeypatch):
    _put(project_root, "p.yaml", yaml.safe_dump(WEIGHTS))
    big = project_root / "grande.yaml"
    with big.open("wb") as fh:
        fh.truncate(5 * 1024 * 1024 + 1)
    code, out = run_script(SCRIPT, "--options", "grande.yaml", "--weights", "p.yaml")
    assert code == 1 and out["details"][0]["code"] == "INPUT_TOO_LARGE"
    assert json.dumps(out)


# ---- revisione finale ----

def _measure(fn):
    import time
    import tracemalloc
    tracemalloc.start()
    start = time.perf_counter()
    try:
        result = fn()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return result, time.perf_counter() - start, peak


def test_aliased_document_text_is_clipped():
    crit = "c" * 100_000
    name = {"n": ["x" * 1000] * 1000}
    opts = {"options": [{"id": f"O{i}", "name": name,
                         "ratings": {crit: {"value": 3, "reason": "r"},
                                     "NFR-0004": {"value": 3, "reason": "r"}}}
                        for i in range(1000)]}
    weights = {"weights": {"NFR-0004": 1.0}}
    (data, details), elapsed, peak = _measure(lambda: options.score(opts, weights))
    out = json.dumps([d.__dict__ for d in details]) + json.dumps(data)
    assert {d.code for d in details} == {"RATING_UNWEIGHTED"} and len(details) == 1000
    assert len(out) < 1024 * 1024 and peak < 50 * 1024 * 1024 and elapsed < 5
    assert data["scores"][0]["name"] == "<dict>"

    weights = {"weights": {crit: 1.0}}
    opts = {"options": [{"id": "x" * 300_000, "name": "n", "ratings": {crit: {
        "value": 3, "reason": "r"}}}]}
    data, _details = options.score(opts, weights)
    assert len(json.dumps(data)) < 2000


def test_huge_integers_are_invalid_not_internal_errors():
    _data, details = _score(weights={"weights": {"NFR-0004": 10 ** 400, "NFR-0007": 0.4}})
    assert "WEIGHTS_NOT_NORMALIZED" in _codes(details)
    bad = copy.deepcopy(OPTIONS)
    bad["options"][0]["ratings"]["NFR-0004"]["value"] = 10 ** 400
    _data, details = _score(opts=bad)
    assert _codes(details) == ["RATING_INVALID"]


def test_cli_details_are_capped(project_root, run_script):
    opts = {"options": [{"id": f"O{i}", "name": "n", "ratings": {}} for i in range(2500)]}
    _put(project_root, "a.yaml", yaml.safe_dump(opts))
    _put(project_root, "p.yaml", yaml.safe_dump({"weights": {"a": 0.5, "b": 0.5}}))
    code, out = run_script(SCRIPT, "--options", "a.yaml", "--weights", "p.yaml")
    assert code == 1 and len(out["details"]) == 1001
    assert out["details"][-1]["code"] == "DETAILS_TRUNCATED"
    assert "su 5000" in out["details"][-1]["message"] and out["summary"].startswith("5000 ")


def test_merge_key_cascade_is_refused_quickly(project_root, run_script):
    lines = ["a0: &a0 {k: 1}"]
    for i in range(1, 7):
        lines.append(f"a{i}: &a{i}\n  <<: [{', '.join([f'*a{i - 1}'] * 10)}]")
    text = "\n".join(lines) + "\n"
    assert len(text) < 1024
    with pytest.raises(AvtError) as err:
        options.parse_yaml_map(text, "opzioni")
    assert err.value.code == "INPUT_TOO_LARGE" and err.value.status == "fail"
    _put(project_root, "a.yaml", text)
    _put(project_root, "p.yaml", yaml.safe_dump(WEIGHTS))
    code, out = run_script(SCRIPT, "--options", "a.yaml", "--weights", "p.yaml")
    assert code == 1 and out["details"][0]["code"] == "INPUT_TOO_LARGE"


@pytest.mark.parametrize("text", ['a: !!int ""', "a: !!bool x", "a: !!timestamp x"])
def test_value_that_does_not_match_its_tag_is_invalid(text):
    with pytest.raises(AvtError) as err:
        options.parse_yaml_map(text, "opzioni")
    assert err.value.code == "INPUT_INVALID"
