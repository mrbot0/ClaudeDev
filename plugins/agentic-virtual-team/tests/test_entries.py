import time
import tracemalloc
from datetime import datetime

import pytest

from avt.entries import find_entry, read_entry, validate_entry, write_entry
from avt.errors import AvtError
from avt.paths import area_path

DEC = {"schema_version": 1, "id": "DEC-0001", "type": "decision", "level": "project",
       "author": "ArchitectureModeling", "created": "2026-10-17T19:42:05+02:00", "status": "active",
       "subject": "database-principale", "decision": "PostgreSQL", "reason": "REQ-0014",
       "impact": "high", "reversible": False}

FND = {"schema_version": 1, "id": "FND-0001", "type": "finding", "level": "project",
       "author": "Reviewer", "created": "2026-10-17T19:42:05+02:00", "status": "open",
       "reviewer": "code-reviewer", "severity": "important", "file": "src/a.py", "line": 3,
       "evidence": "riga 3 divide per zero"}


def codes(details):
    return [d.code for d in details]


def test_roundtrip_unicode(tmp_path):
    p = tmp_path / "DEC-0001.md"
    write_entry(p, {**DEC, "reason": "perché le transazioni contano 🚀"}, "Note à é")
    meta, body = read_entry(p)
    assert meta["reason"] == "perché le transazioni contano 🚀" and body.strip() == "Note à é"


def test_roundtrip_datetime_as_iso(tmp_path):
    p = tmp_path / "DEC-0001.md"
    write_entry(p, {**DEC, "created": datetime.fromisoformat("2026-10-17T19:42:05+02:00")})
    assert "2026-10-17T19:42:05+02:00" in p.read_text(encoding="utf-8")
    meta, _ = read_entry(p)
    assert validate_entry(meta) == []


def test_read_without_frontmatter(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("niente frontmatter\n", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        read_entry(p)
    assert exc.value.code == "SCHEMA_INVALID"


def test_valid_decision():
    assert validate_entry(DEC) == []


def test_valid_finding():
    assert validate_entry(FND) == []


def test_naive_date_rejected():
    d = validate_entry({**DEC, "created": "2026-10-17T19:42:05"})
    assert len(d) == 1 and d[0].code == "SCHEMA_INVALID" and d[0].where == "created"
    d = validate_entry({**DEC, "created": datetime(2026, 10, 17, 19, 42)})
    assert len(d) == 1 and d[0].where == "created"


def test_finding_without_evidence():
    d = validate_entry({**FND, "evidence": ""})
    assert "EVIDENCE_MISSING" in codes(d)


def test_bad_impact():
    d = validate_entry({**DEC, "impact": "altissimo"})
    assert codes(d) == ["SCHEMA_INVALID"] and d[0].where == "impact"


def test_missing_and_bad_common_fields():
    d = validate_entry({"type": "nope", "level": "x"})
    wheres = {x.where for x in d}
    assert {"schema_version", "id", "type", "level", "author", "created", "status"} <= wheres


def test_lesson_confidence_range():
    base = {**DEC, "id": "LES-0001", "type": "lesson", "signal": "incident", "context": "c",
            "what_went_wrong": "w", "root_cause": "r", "rule": "r", "evidence": "e",
            "confidence": 0.5}
    assert validate_entry(base) == []
    assert validate_entry({**base, "confidence": 1.5})[0].where == "confidence"
    assert "EVIDENCE_MISSING" in codes(validate_entry({**base, "evidence": ""}))


def test_risk_and_board():
    risk = {**DEC, "id": "RSK-0001", "type": "risk", "category": "cost",
            "probability": 3, "impact": 5}
    assert validate_entry(risk) == []
    assert validate_entry({**risk, "probability": 6})[0].where == "probability"
    brd = {**DEC, "id": "BRD-0001", "type": "board", "kind": "claim", "text": "t"}
    assert validate_entry(brd) == []
    assert validate_entry({**brd, "kind": "boh"})[0].where == "kind"


def test_finding_line_must_be_int():
    assert validate_entry({**FND, "line": 0})[0].where == "line"
    assert validate_entry({**FND, "line": True})[0].where == "line"


def test_supersedes_unknown(project_root):
    d = validate_entry({**DEC, "supersedes": ["DEC-0999"]}, project_root)
    assert codes(d) == ["ID_NOT_FOUND"]


def test_supersedes_known(project_root):
    write_entry(area_path(project_root, "decisioni", create=True) / "DEC-0001.md", DEC)
    assert validate_entry({**DEC, "id": "DEC-0002", "supersedes": ["DEC-0001"]}, project_root) == []


def test_find_entry(project_root):
    p = area_path(project_root, "decisioni", create=True) / "DEC-0001.md"
    write_entry(p, DEC)
    assert find_entry(project_root, "DEC-0001") == p
    assert find_entry(project_root, "DEC-0042") is None


def test_find_entry_general(project_root):
    p = area_path(project_root, "lezioni", general=True, create=True) / "GLES-0001.md"
    write_entry(p, {**DEC, "id": "GLES-0001"})
    assert find_entry(project_root, "GLES-0001") == p


def test_unhashable_values_do_not_raise():
    d = validate_entry({**DEC, "type": ["decision"]})
    assert any(x.where == "type" and x.code == "SCHEMA_INVALID" for x in d)
    d = validate_entry({**DEC, "impact": ["high"]})
    assert [x.where for x in d] == ["impact"]
    d = validate_entry({**FND, "status": {"a": 1}})
    assert any(x.where == "status" and x.code == "SCHEMA_INVALID" for x in d)


HOSTILE = [b"---\nk: " + b"[" * 5000 + b"\n---\n",   # annidamento oltre la ricorsione
           b"---\nk: \xff\xfe caff\xe8\n---\n"]       # non UTF-8


@pytest.mark.parametrize("data", HOSTILE)
def test_read_entry_hostile_is_schema_invalid(tmp_path, data):
    """M3: mai RecursionError o UnicodeDecodeError fuori da read_entry."""
    p = tmp_path / "x.md"
    p.write_bytes(data)
    with pytest.raises(AvtError) as exc:
        read_entry(p)
    assert exc.value.code == "SCHEMA_INVALID"


def test_finding_without_line_only_for_design_categories():
    assert validate_entry({**FND, "line": None, "category": "api-design"}) == []
    for change in ({"category": "injection"}, {"category": None}, {}):
        details = validate_entry({**FND, "line": None, **change})
        assert [(d.code, d.where) for d in details] == [("SCHEMA_INVALID", "line")]
    assert validate_entry({**FND, "line": 0, "category": "api-design"})[0].where == "line"


@pytest.mark.parametrize("base, field", [
    (DEC, "impact"), (DEC, "id"), (DEC, "type"), (DEC, "supersedes"), (FND, "severity"),
    (FND, "status")])
def test_messages_do_not_expand_aliases(tmp_path, base, field):
    value = ["x"] * 10
    for _ in range(6):
        value = [value] * 10
    start = time.perf_counter()
    tracemalloc.start()
    details = validate_entry({**base, field: value}, tmp_path)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert details and all(len(d.message) < 400 for d in details)
    assert peak < 20_000_000 and time.perf_counter() - start < 10


def test_long_value_is_clipped():
    assert len(validate_entry({**DEC, "impact": "x" * 100_000})[0].message) < 400


def test_merge_keys_are_bounded(tmp_path):
    lines = ["a0: &a0 {x: 1}"] + [f"a{i}: &a{i} {{<<: [" + ", ".join([f"*a{i - 1}"] * 10) + "]}"
                                  for i in range(1, 7)]
    path = tmp_path / "x.md"
    path.write_text("---\n" + "\n".join(lines) + "\n---\n", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        read_entry(path)
    assert exc.value.code == "SCHEMA_INVALID"


@pytest.mark.parametrize("value", ["2026-02-30", "!!int ''", "!!timestamp x"])
def test_an_impossible_value_is_an_unreadable_entry(tmp_path, value):
    path = tmp_path / "APR-0001.md"
    path.write_text(f"---\ncreated: {value}\n---\n", encoding="utf-8")
    with pytest.raises(AvtError, match="APR-0001.md") as e:
        read_entry(path)
    assert e.value.code == "SCHEMA_INVALID"
