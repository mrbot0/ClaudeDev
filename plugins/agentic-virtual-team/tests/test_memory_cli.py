import json

import pytest
import yaml

SCRIPT = "skills/team-protocol/scripts/memory.py"


def _yaml(tmp_path, name, data):
    f = tmp_path / name
    f.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return f


def _decision(**over):
    d = {"author": "ArchitectureModeling", "status": "active", "subject": "db",
         "decision": "PostgreSQL", "reason": "REQ-0014", "impact": "high",
         "reversible": False}
    d.update(over)
    return d


def _entry(root, area, entry_id, **meta):
    from avt.entries import write_entry
    base = {"schema_version": 1, "id": entry_id, "level": "project",
            "created": "2026-10-17T10:00:00+02:00", "author": "BackendEngineer",
            "status": "active"}
    base.update(meta)
    write_entry(root / ".team-memory" / area / f"{entry_id}.md", base)


def test_decision_add_assigns_id(project_root, run_script, tmp_path):
    f = _yaml(tmp_path, "d.yaml", _decision())
    code, out = run_script(SCRIPT, "decision-add", "--type", "decision", "--file", str(f))
    assert code == 0 and out["id"] == "DEC-0001"
    target = project_root / ".team-memory/progetto/decisioni/DEC-0001.md"
    assert target.exists()
    text = target.read_text(encoding="utf-8")
    assert "schema_version: 1" in text and "level: project" in text
    assert "created: '2026-10-17T10:00:00+02:00'" in text or "2026-10-17T10:00:00+02:00" in text


def test_decision_add_invalid_writes_nothing(project_root, run_script, tmp_path):
    bad = _decision()
    del bad["impact"]
    f = _yaml(tmp_path, "d.yaml", bad)
    code, out = run_script(SCRIPT, "decision-add", "--type", "decision", "--file", str(f))
    assert code == 1 and out["status"] == "fail"
    assert any(d["code"] == "SCHEMA_INVALID" for d in out["details"])
    folder = project_root / ".team-memory/progetto/decisioni"
    assert not folder.exists() or list(folder.iterdir()) == []
    # un file non valido non consuma l'ID
    good = _yaml(tmp_path, "g.yaml", _decision())
    code, out = run_script(SCRIPT, "decision-add", "--type", "decision", "--file", str(good))
    assert code == 0 and out["id"] == "DEC-0001"


def test_next_id_and_unknown_prefix(project_root, run_script):
    code, out = run_script(SCRIPT, "next-id", "DEC")
    assert code == 0 and out["id"] == "DEC-0001"
    code, out = run_script(SCRIPT, "next-id", "ZZZ")
    assert code == 2 and out["details"][0]["code"] == "PREFIX_UNKNOWN"


def _lesson(**over):
    d = {"type": "lesson", "author": "BackendEngineer", "signal": "test_failure",
         "context": "ctx", "what_went_wrong": "bug", "root_cause": "causa",
         "rule": "regola", "evidence": "test rosso", "confidence": 0.8, "tags": ["caffè"]}
    d.update(over)
    return d


def test_propose_sets_proposed(project_root, run_script, tmp_path):
    f = _yaml(tmp_path, "l.yaml", _lesson(rule="usa il caffè ✓"))
    code, out = run_script(SCRIPT, "propose", "--area", "lezioni", "--file", str(f))
    assert code == 0 and out["id"] == "LES-0001"
    text = (project_root / ".team-memory/lezioni/LES-0001.md").read_text(encoding="utf-8")
    assert "status: proposed" in text and "caffè" in text


def test_propose_md_keeps_body(project_root, run_script, tmp_path):
    from avt.entries import read_entry, write_entry
    f = tmp_path / "voce.md"
    write_entry(f, _lesson(), "Corpo della lezione: è già così ✓\n")
    code, out = run_script(SCRIPT, "propose", "--area", "lezioni", "--file", str(f))
    assert code == 0 and out["id"] == "LES-0001"
    meta, body = read_entry(project_root / ".team-memory/lezioni/LES-0001.md")
    assert meta["status"] == "proposed" and meta["id"] == "LES-0001"
    assert body == "Corpo della lezione: è già così ✓\n"


def test_decision_add_md_keeps_body(project_root, run_script, tmp_path):
    from avt.entries import read_entry, write_entry
    f = tmp_path / "d.md"
    write_entry(f, dict(_decision(), type="decision"), "Dettagli\n")
    code, out = run_script(SCRIPT, "decision-add", "--type", "decision", "--file", str(f))
    assert code == 0 and out["id"] == "DEC-0001"
    _, body = read_entry(project_root / ".team-memory/progetto/decisioni/DEC-0001.md")
    assert body == "Dettagli\n"


def test_propose_errors(project_root, run_script, tmp_path):
    f = _yaml(tmp_path, "b.yaml", {"type": "board"})
    code, out = run_script(SCRIPT, "propose", "--area", "nope", "--file", str(f))
    assert code == 2 and out["details"][0]["code"] == "AREA_UNKNOWN"
    f2 = _yaml(tmp_path, "s.yaml", {"type": "source"})
    code, out = run_script(SCRIPT, "propose", "--area", "fonti", "--file", str(f2))
    assert code == 2 and out["details"][0]["code"] == "SCHEMA_INVALID"
    bad = _yaml(tmp_path, "l.yaml", {"type": "lesson", "author": "BackendEngineer"})
    code, out = run_script(SCRIPT, "propose", "--area", "lezioni", "--file", str(bad))
    assert code == 1 and out["status"] == "fail"


def test_propose_refuses_dedicated_types(project_root, run_script, tmp_path):
    for etype, area in (("finding", "rilievi"), ("approval", "approvazioni"),
                        ("board", "bacheca")):
        f = _yaml(tmp_path, f"{etype}.yaml", {"type": etype, "author": "BackendEngineer"})
        code, out = run_script(SCRIPT, "propose", "--area", area, "--file", str(f))
        assert code == 2 and out["details"][0]["code"] == "SCHEMA_INVALID"
        assert "non proponibile" in out["details"][0]["message"]
    assert not (project_root / ".team-memory/bacheca").exists()


def test_propose_wrong_area_refused(project_root, run_script, tmp_path):
    f = _yaml(tmp_path, "l.yaml", _lesson())
    code, out = run_script(SCRIPT, "propose", "--area", "decisioni", "--file", str(f))
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "AREA_UNKNOWN"
    assert not (project_root / ".team-memory/progetto/decisioni").exists()
    # l'ID non viene consumato
    ok = _yaml(tmp_path, "l2.yaml", _lesson())
    code, out = run_script(SCRIPT, "propose", "--area", "lezioni", "--file", str(ok))
    assert code == 0 and out["id"] == "LES-0001"


def test_validate(project_root, run_script, tmp_path):
    _entry(project_root, "progetto/decisioni", "DEC-0001", type="decision", **{
        k: v for k, v in _decision().items() if k not in ("author", "status")})
    path = project_root / ".team-memory/progetto/decisioni/DEC-0001.md"
    code, out = run_script(SCRIPT, "validate", str(path))
    assert code == 0
    _entry(project_root, "progetto/decisioni", "DEC-0002", type="decision", subject="x")
    code, out = run_script(SCRIPT, "validate",
                           str(project_root / ".team-memory/progetto/decisioni/DEC-0002.md"))
    assert code == 1 and out["details"]


def test_status_report_missing_report(project_root, run_script, tmp_path):
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"agent": "BackendEngineer", "task": "W03-T02", "status": "DONE",
                             "summary": "ok", "report_path": "nope.md"}), encoding="utf-8")
    code, out = run_script(SCRIPT, "status-report", "--file", str(f))
    assert code == 1 and out["details"][0]["code"] == "REPORT_MISSING"


def test_status_report_valid_and_invalid(project_root, run_script, tmp_path):
    (project_root / "r.md").write_text("x", encoding="utf-8")
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"agent": "BackendEngineer", "task": "T", "status": "DONE",
                             "summary": "ok", "report_path": "r.md"}), encoding="utf-8")
    code, out = run_script(SCRIPT, "status-report", "--file", str(f))
    assert code == 0
    f.write_text(json.dumps({"agent": "BackendEngineer", "task": "T", "status": "FINITO",
                             "summary": "ok", "report_path": "r.md"}), encoding="utf-8")
    code, out = run_script(SCRIPT, "status-report", "--file", str(f))
    assert code == 1 and out["details"][0]["code"] == "STATUS_INVALID"
    f.write_text(json.dumps({"agent": "BackendEngineer", "status": "BLOCKED"}),
                 encoding="utf-8")
    code, out = run_script(SCRIPT, "status-report", "--file", str(f))
    assert code == 1 and out["details"][0]["code"] == "STATUS_INVALID"


def test_board_read_filters_by_agent(project_root, run_script):
    for i, to in enumerate(["BackendEngineer", None, "FrontendEngineer"], start=1):
        _entry(project_root, "bacheca", f"BRD-000{i}", type="board", kind="announce",
               text=f"t{i}", to=to, created=f"2026-10-17T0{i}:00:00+02:00")
    code, out = run_script(SCRIPT, "board-read", "--agent", "BackendEngineer")
    assert code == 0
    assert [x["id"] for x in out["items"]] == ["BRD-0001", "BRD-0002"]
    code, out = run_script(SCRIPT, "board-read", "--agent", "BackendEngineer",
                           "--since", "2026-10-17T01:30:00+02:00")
    assert [x["id"] for x in out["items"]] == ["BRD-0002"]
    code, out = run_script(SCRIPT, "board-read", "--agent", "Nessuno")
    assert code == 2 and out["details"][0]["code"] == "UNKNOWN_AGENT"


def test_lessons_sorted_by_confidence(project_root, run_script, tmp_path):
    common = dict(type="lesson", agents=["BackendEngineer"], tags=["python"])
    _entry(project_root, "lezioni", "LES-0001", confidence=0.6, **common)
    _entry(project_root, "lezioni", "LES-0002", confidence=0.9, **common)
    _entry(project_root, "lezioni", "LES-0003", confidence=0.99, status="superseded", **common)
    gen = tmp_path / "general-memory" / "lezioni"
    from avt.entries import write_entry
    write_entry(gen / "GLES-0001.md", {"id": "GLES-0001", "type": "lesson", "status": "active",
                                       "confidence": 0.8, "tags": ["django"], "agents": []})
    code, out = run_script(SCRIPT, "lessons", "--agent", "BackendEngineer", "--tech", "django")
    assert code == 0
    assert [x["id"] for x in out["items"]] == ["LES-0002", "GLES-0001", "LES-0001"]


def test_read_slice_without_pack_is_not_run(project_root, run_script):
    code, out = run_script(SCRIPT, "read-slice", "--agent", "BackendEngineer")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "CONTEXT_MISSING"


def test_read_slice_picks_newest(project_root, run_script):
    _entry(project_root, "contesto/pacchetti", "CTX-0001", type="context", version=2)
    _entry(project_root, "contesto/pacchetti", "CTX-0002", type="context", version=6)
    code, out = run_script(SCRIPT, "read-slice", "--agent", "BackendEngineer")
    assert code == 0 and out["context_version"] == 6
    assert out["path"].endswith("CTX-0002.md")


def test_read_slice_returns_slice_text(project_root, run_script):
    from avt import ingest
    docs = project_root / "inbox"
    docs.mkdir()
    (docs / "a.md").write_text("Primo paragrafo.\n", encoding="utf-8")
    ingest.ingest_paths(project_root, [docs / "a.md"], None)
    packs = project_root / ".team-memory/contesto/pacchetti"
    packs.mkdir(parents=True, exist_ok=True)
    (packs / "bozza-v1.md").write_text(
        "---\ndelta_summary: Prima\naffected_agents: [BackendEngineer]\n---\n"
        "## Sintesi del progetto\n\nOrdini [S:SRC-0001 par1].\n\n## Vincoli\n\nv\n\n"
        "## Glossario\n\ng\n\n## Domande aperte\n\nn\n\n## Contraddizioni\n\nn\n",
        encoding="utf-8")
    code, out = run_script("skills/context-pack/scripts/pack-build.py", "--root",
                           str(project_root), "build", "--version", "1")
    assert code == 0, out
    code, out = run_script(SCRIPT, "read-slice", "--agent", "BackendEngineer")
    assert code == 0, out
    assert out["context_version"] == 1 and out["tokens"] > 0
    assert "Sintesi del progetto" in out["slice"] and out["path"].endswith("CTX-0001.md")


def test_reindex_lists_entries(project_root, run_script, tmp_path):
    for _ in range(2):
        f = _yaml(tmp_path, "d.yaml", _decision())
        run_script(SCRIPT, "decision-add", "--type", "decision", "--file", str(f))
    code, out = run_script(SCRIPT, "reindex", "--area", "decisioni")
    assert code == 0 and out["count"] == 2
    index = (project_root / ".team-memory/progetto/decisioni/_indice.md").read_text(
        encoding="utf-8")
    assert "DEC-0001" in index and "DEC-0002" in index
    assert "| ID | tipo | stato | data | oggetto |" in index
    code, out = run_script(SCRIPT, "reindex", "--area", "nope")
    assert code == 2 and out["details"][0]["code"] == "AREA_UNKNOWN"
    # una seconda esecuzione non include l'indice stesso
    code, out = run_script(SCRIPT, "reindex", "--area", "decisioni")
    assert out["count"] == 2


def test_read_slice_warns_on_corrupt_pack(project_root, run_script):
    packs = project_root / ".team-memory/contesto/pacchetti"
    _entry(project_root, "contesto/pacchetti", "CTX-0001", type="context", version=2)
    (packs / "CTX-0002.md").write_text("niente frontmatter", encoding="utf-8")
    code, out = run_script(SCRIPT, "read-slice", "--agent", "BackendEngineer")
    assert code == 0 and out["context_version"] == 2
    assert any(d["severity"] == "warning" and "CTX-0002.md" in d["where"]
               for d in out["details"])


def test_read_slice_all_corrupt_names_files(project_root, run_script):
    packs = project_root / ".team-memory/contesto/pacchetti"
    packs.mkdir(parents=True)
    (packs / "CTX-0001.md").write_text("rotto", encoding="utf-8")
    code, out = run_script(SCRIPT, "read-slice", "--agent", "BackendEngineer")
    assert code == 3 and "CTX-0001.md" in out["summary"]


# --- `--file -` / `validate -`: voce da stdin (UTF-8 qualunque sia la codepage) ---

def _stdin_run(project_root, *args, data):
    import os
    import subprocess
    import sys
    from conftest import PLUGIN_ROOT
    env = dict(os.environ)
    env.pop("PYTHONIOENCODING", None)
    env.pop("PYTHONUTF8", None)
    proc = subprocess.run([sys.executable, str(PLUGIN_ROOT / SCRIPT), *args], input=data,
                          capture_output=True, env=env)
    assert b"Traceback" not in proc.stderr
    return proc.returncode, json.loads(proc.stdout.decode("utf-8"))


def _dump(data):
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False).encode("utf-8")


def test_decision_add_from_stdin(project_root):
    code, out = _stdin_run(project_root, "decision-add", "--type", "decision", "--file", "-",
                           data=_dump(_decision(decision="PostgreSQL è così ✓")))
    assert code == 0 and out["id"] == "DEC-0001"
    text = (project_root / ".team-memory/progetto/decisioni/DEC-0001.md").read_text(
        encoding="utf-8")
    assert "è così ✓" in text


def test_decision_add_from_stdin_frontmatter_body(project_root):
    md = b"---\n" + _dump(_decision()) + b"---\nCorpo: \xc3\xa8 ok\n"
    code, out = _stdin_run(project_root, "decision-add", "--type", "decision", "--file", "-",
                           data=md)
    assert code == 0 and out["id"] == "DEC-0001"
    text = (project_root / ".team-memory/progetto/decisioni/DEC-0001.md").read_text(
        encoding="utf-8")
    assert "Corpo: è ok" in text


def test_propose_from_stdin(project_root):
    code, out = _stdin_run(project_root, "propose", "--area", "lezioni", "--file", "-",
                           data=_dump(_lesson(rule="usa il caffè ✓")))
    assert code == 0 and out["id"] == "LES-0001"
    assert "caffè" in (project_root / ".team-memory/lezioni/LES-0001.md").read_text(
        encoding="utf-8")


def test_validate_from_stdin(project_root):
    good = b"---\n" + _dump({
        "schema_version": 1, "id": "DEC-0009", "level": "project",
        "created": "2026-10-17T10:00:00+02:00", "author": "BackendEngineer",
        "status": "active", **{"type": "decision", "subject": "x", "decision": "y",
                               "reason": "r", "impact": "low", "reversible": True}}) + b"---\n"
    code, out = _stdin_run(project_root, "validate", "-", data=good)
    assert code == 0 and out["status"] == "pass"


def test_status_report_from_stdin(project_root):
    (project_root / "r.md").write_text("x", encoding="utf-8")
    data = json.dumps({"agent": "BackendEngineer", "task": "T", "status": "DONE",
                       "summary": "fatto è ok", "report_path": "r.md"}).encode("utf-8")
    code, out = _stdin_run(project_root, "status-report", "--file", "-", data=data)
    assert code == 0 and out["status"] == "pass"


@pytest.mark.parametrize("argv", [
    ("decision-add", "--type", "decision", "--file", "-"),
    ("propose", "--area", "lezioni", "--file", "-"),
    ("validate", "-"),
])
def test_malformed_stdin_is_schema_invalid(project_root, argv):
    code, out = _stdin_run(project_root, *argv, data=b"{{ non: [yaml\n---\n\xff\xfe")
    assert code != 0 and out["details"][0]["code"] == "SCHEMA_INVALID"


def test_malformed_stdin_status_report(project_root):
    code, out = _stdin_run(project_root, "status-report", "--file", "-", data=b"non json")
    assert code != 0 and out["details"][0]["code"] == "STATUS_INVALID"
