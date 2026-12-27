"""`risk.py`: punteggio, rischi sopra la soglia, revisioni scadute."""
import time

import pytest

from avt import entries, paths, risks

SCRIPT = "skills/risk-register/scripts/risk.py"


@pytest.fixture
def add(project_root):
    def _add(number, probability=3, impact=4, drop=(), **fields):
        meta = {"schema_version": 1, "id": f"RSK-{number:04d}", "type": "risk", "level": "project",
                "author": "RiskRegister", "created": "2026-10-01T10:00:00+02:00", "status": "active",
                "category": "vendor", "description": "Nessun ambiente di prova stabile",
                "probability": probability, "impact": impact, "mitigation": "Simulatore locale",
                "plan_b": "Fornitore alternativo", "owner": "IntegrationEngineer",
                "review_by": "2026-10-24", **fields}
        path = paths.area_path(project_root, "rischi", create=True) / f"{meta['id']}.md"
        entries.write_entry(path, {k: v for k, v in meta.items() if k not in drop}, "Note\n")
        return path
    return _add


def _codes(data):
    return [d["code"] for d in data["details"]]


def test_score(add, run_script):
    path = add(1)
    before = path.read_bytes()
    code, data = run_script(SCRIPT, "score", "--id", "RSK-0001")
    assert code == 0 and data["score"] == 12 and data["above_threshold"] is True
    assert path.read_bytes() == before


def test_score_save(add, run_script):
    path = add(1, 2, 5, score=25)
    code, data = run_script(SCRIPT, "score", "--id", "RSK-0001")
    assert code == 0 and _codes(data) == ["SCORE_MISMATCH"]
    code, data = run_script(SCRIPT, "score", "--id", "RSK-0001", "--save")
    meta, body = entries.read_entry(path)
    assert code == 0 and meta["score"] == 10 and body == "Note\n"
    assert _codes(run_script(SCRIPT, "score", "--id", "RSK-0001")[1]) == []


@pytest.mark.parametrize("entry_id, status, code", [
    ("RSK-0009", 1, "ID_NOT_FOUND"), ("../x", 2, "ARGS_INVALID"), ("DEC-0001", 2, "ARGS_INVALID")])
def test_score_bad_id(add, run_script, entry_id, status, code):
    add(1)
    got, data = run_script(SCRIPT, "score", "--id", entry_id)
    assert (got, _codes(data)) == (status, [code])


@pytest.mark.parametrize("value", [0, 6, -1, 2.5, "3", True, None, 10 ** 30])
def test_out_of_scale(add, run_script, value):
    path = add(1, probability=value)
    before = path.read_bytes()
    code, data = run_script(SCRIPT, "score", "--id", "RSK-0001", "--save")
    assert code == 1 and _codes(data) == ["SCHEMA_INVALID"] and data["score"] is None
    assert path.read_bytes() == before


@pytest.mark.parametrize("command", [["top"], ["stale"], ["score", "--id", "RSK-0001"]])
@pytest.mark.parametrize("field", ["owner", "plan_b", "review_by", "mitigation", "description"])
def test_incomplete(add, run_script, command, field):
    add(1, drop=[field])
    code, data = run_script(SCRIPT, *command)
    assert code == 1 and _codes(data)[0] == "RISK_INCOMPLETE" and field in data["details"][0]["message"]


@pytest.mark.parametrize("value", ["   ", "", [], "boh"])
def test_bad_review_date(add, run_script, value):
    add(1, review_by=value)
    code, data = run_script(SCRIPT, "stale")
    assert code == 1 and _codes(data) == ["RISK_INCOMPLETE"]


def test_top(add, run_script, local_parameter):
    add(1, 1, 1)
    add(2, 5, 5)
    add(3, 3, 4)
    add(4, 5, 5, status="obsolete")
    code, data = run_script(SCRIPT, "top")
    assert code == 0 and [r["id"] for r in data["risks"]] == ["RSK-0002", "RSK-0003"]
    assert _codes(data) == ["ABOVE_THRESHOLD"] * 2 and data["total"] == 3
    assert [r["id"] for r in run_script(SCRIPT, "top", "--min-score", "13")[1]["risks"]] == ["RSK-0002"]
    assert run_script(SCRIPT, "top", "--min-score", "26")[0] == 2
    local_parameter("risk.escalation_score", 20)
    assert run_script(SCRIPT, "top")[1]["min_score"] == 20


def test_top_does_not_hide_invalid(add, run_script):
    add(1, 9, 9)
    add(2, 5, 5)
    code, data = run_script(SCRIPT, "top")
    assert code == 1 and "SCHEMA_INVALID" in _codes(data) and len(data["risks"]) == 1


def test_stale(add, run_script):
    add(1, review_by="2026-10-17")  # oggi: ancora in tempo
    assert run_script(SCRIPT, "stale")[0] == 0
    add(2, review_by="2026-10-16")
    code, data = run_script(SCRIPT, "stale")
    assert code == 1 and _codes(data) == ["REVIEW_OVERDUE"]
    assert data["details"][0]["where"].endswith("RSK-0002.md")


@pytest.mark.parametrize("command", ["top", "stale"])
def test_empty_register(run_script, project_root, command):
    code, data = run_script(SCRIPT, command)
    assert code == 3 and _codes(data) == ["NO_FILES"]


def test_id_differs_from_file(add, run_script):
    add(1).rename(add(2).with_name("RSK-0003.md"))
    code, data = run_script(SCRIPT, "top")
    assert code == 1 and "SCHEMA_INVALID" in _codes(data)


def test_many_risks_linear(add, project_root):
    for number in range(1, 401):
        add(number)
    start = time.perf_counter()
    status, details, _ = risks.top(project_root)
    assert status == "pass" and len(details) == 400 and time.perf_counter() - start < 10


@pytest.mark.parametrize("value", ["-", "?", "TBD", "n/a", "da definire", "nessuno", "..."])
@pytest.mark.parametrize("field", ["plan_b", "owner"])
def test_placeholders_are_empty(add, run_script, field, value):
    add(1, **{field: value})
    code, data = run_script(SCRIPT, "top")
    assert code == 1 and "RISK_INCOMPLETE" in _codes(data)


def test_subfolder_is_declared(add, run_script):
    path = add(1)
    (path.parent / "x").mkdir()
    add(2).rename(path.parent / "x" / "RSK-0002.md")
    code, data = run_script(SCRIPT, "stale")
    assert code == 0 and _codes(data) == ["FILE_SKIPPED"]
