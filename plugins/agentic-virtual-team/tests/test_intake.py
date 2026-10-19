import json

import pytest

from avt import intake
from avt.errors import AvtError
from avt.paths import area_path

SCRIPT = "skills/context-intake/scripts/intake.py"


def _dir(root):
    return area_path(root, "intake")


def test_checklist_ids():
    items = intake.checklist("web")
    assert items[0]["id"] == "comune-1" and items[0]["section"] == "Voci comuni"
    assert any(i["id"] == "web-1" for i in items)
    assert all(set(i) == {"id", "section", "text"} for i in items)
    counts = {t: sum(1 for i in intake.checklist(t) if i["section"] == "Voci comuni")
              for t in intake.TYPES}
    assert len(set(counts.values())) == 1 and counts["web"] > 0
    for t in intake.TYPES:
        assert any(i["id"].startswith(f"{t}-") for i in intake.checklist(t))


def test_checklist_unknown_type():
    with pytest.raises(AvtError) as exc:
        intake.checklist("cloud")
    assert exc.value.code == "TYPE_UNKNOWN" and exc.value.status == "fail"


def test_missing_flow(project_root):
    intake.set_type(project_root, "web")
    total = len(intake.checklist("web"))
    assert len(intake.missing(project_root)) == total
    intake.record(project_root, "Quali documenti?", "vedi SRC-0007", item="comune-1")
    left = intake.missing(project_root)
    assert len(left) == total - 1 and all(i["id"] != "comune-1" for i in left)


def test_missing_without_type(project_root, run_script):
    code, out = run_script(SCRIPT, "missing")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "TYPE_NOT_SET"


def test_asked_topic(project_root):
    intake.record(project_root, "Come si paga?", "carta", topic="Pagamenti", agent="ContextKnowledge")
    intake.record(project_root, "Dati personali?", "no", topic="privacy")
    assert len(intake.asked(project_root)) == 2
    rows = intake.asked(project_root, "pagamenti")
    assert len(rows) == 1 and rows[0]["agent"] == "ContextKnowledge"
    assert set(rows[0]) == {"at", "agent", "topic", "item", "question", "answer"}
    assert rows[0]["at"].startswith("2026-10-17T10:00:00")


def test_cli_errors(project_root, run_script):
    code, out = run_script(SCRIPT, "checklist", "cloud")
    assert code == 1 and out["details"][0]["code"] == "TYPE_UNKNOWN"
    code, out = run_script(SCRIPT, "checklist", "web")
    assert code == 0 and len(out["items"]) > 7
    assert not (_dir(project_root) / "progetto.json").exists()
    code, out = run_script(SCRIPT, "record", "--question", "Q", "--answer", "A", "--item", "comune-1")
    assert code == 3 and out["details"][0]["code"] == "TYPE_NOT_SET"
    code, out = run_script(SCRIPT, "checklist", "web", "--set")
    assert code == 0
    data = json.loads((_dir(project_root) / "progetto.json").read_text(encoding="utf-8"))
    assert data == {"type": "web"}
    code, out = run_script(SCRIPT, "record", "--question", "Q", "--answer", "A", "--item", "web-999")
    assert code == 1 and out["details"][0]["code"] == "ITEM_UNKNOWN"
    code, out = run_script(SCRIPT, "record", "--question", "Q", "--answer", "A", "--agent", "Nessuno")
    assert code != 0 and out["details"][0]["code"] == "UNKNOWN_AGENT"
    assert not (_dir(project_root) / "registro.jsonl").exists()
    code, out = run_script(SCRIPT, "record", "--question", "Q", "--answer", "A", "--item", "web-1")
    assert code == 0 and out["recorded"]["item"] == "web-1"
    code, out = run_script(SCRIPT, "asked")
    assert code == 0 and len(out["items"]) == 1


def test_corrupt_state(project_root, run_script):
    d = area_path(project_root, "intake", create=True)
    (d / "progetto.json").write_text("{non json", encoding="utf-8")
    code, out = run_script(SCRIPT, "missing")
    assert code == 2 and out["details"][0]["code"] == "STATE_CORRUPT"


def test_record_concurrent_safe(project_root):
    for n in range(20):
        intake.record(project_root, f"Domanda {n}?", f"risposta {n}")
    lines = (_dir(project_root) / "registro.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 20 and all(json.loads(line)["question"] for line in lines)
