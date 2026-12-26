import yaml

from avt import lessons

SCRIPT = "skills/lessons-learned/scripts/lesson.py"
MEMORY = "skills/team-protocol/scripts/memory.py"


def _lesson(**over):
    d = {
        "author": "LessonsLearned",
        "status": "active",
        "level": "project",
        "signal": "test_failure",
        "context": "Calcolo del totale ordine nel modulo pagamenti",
        "what_went_wrong": "Somme di importi in float producevano differenze di un centesimo",
        "root_cause": "Importi rappresentati come float",
        "rule": "Gli importi di denaro si rappresentano in decimale o in centesimi interi",
        "agents": ["BackendEngineer", "DataEncodingFormat"],
        "tags": ["python", "pagamenti"],
        "evidence": ["test:test_order_total_rounding", "FND-0310"],
        "confidence": 0.9,
        "projects_seen": ["progetto-alfa"],
        "mechanical": True,
        "practice_id": None,
    }
    d.update(over)
    return d


def _file(tmp_path, data, name="l.yaml"):
    f = tmp_path / name
    f.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return f


def _add(run_script, tmp_path, **over):
    return run_script(SCRIPT, "add", "--file", str(_file(tmp_path, _lesson(**over))))


def test_add_project_lesson(project_root, run_script, tmp_path):
    code, out = _add(run_script, tmp_path)
    assert code == 0 and out["id"] == "LES-0001"
    target = project_root / ".team-memory/lezioni/LES-0001.md"
    meta = yaml.safe_load(target.read_text(encoding="utf-8").split("---\n")[1])
    assert meta["status"] == "active" and meta["type"] == "lesson"
    assert meta["schema_version"] == 1 and meta["level"] == "project"
    assert meta["id"] == "LES-0001" and meta["created"]


def test_add_general_is_proposed(project_root, run_script, tmp_path):
    code, out = _add(run_script, tmp_path, level="general", status="active")
    assert code == 0 and out["id"] == "GLES-0001"
    target = tmp_path / "general-memory/lezioni/GLES-0001.md"
    assert target.exists()
    assert "status: proposed" in target.read_text(encoding="utf-8")
    assert not (project_root / ".team-memory/lezioni").exists()


def test_add_errors(project_root, run_script, tmp_path):
    code, out = _add(run_script, tmp_path, evidence=[])
    assert code == 1 and out["status"] == "fail"
    assert any(d["code"] == "EVIDENCE_MISSING" for d in out["details"])
    code, out = _add(run_script, tmp_path, confidence=0.5)
    assert code == 1 and any(d["code"] == "CONFIDENCE_TOO_LOW" for d in out["details"])
    code, out = _add(run_script, tmp_path, signal="sbagliato")
    assert code == 1 and any(d["code"] == "SCHEMA_INVALID" for d in out["details"])
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [unclosed\n", encoding="utf-8")
    code, out = run_script(SCRIPT, "add", "--file", str(bad))
    assert code in (1, 2) and out["details"][0]["code"] == "SCHEMA_INVALID"
    # nulla scritto, nessun ID consumato
    code, out = _add(run_script, tmp_path)
    assert code == 0 and out["id"] == "LES-0001"


def test_add_from_stdin(project_root, run_script, tmp_path, monkeypatch):
    import subprocess
    import sys
    from conftest import PLUGIN_ROOT
    proc = subprocess.run(
        [sys.executable, str(PLUGIN_ROOT / SCRIPT), "add", "--file", "-"],
        input=yaml.safe_dump(_lesson(), allow_unicode=True), capture_output=True,
        text=True, encoding="utf-8")
    assert proc.returncode == 0 and '"LES-0001"' in proc.stdout


def test_dedupe(project_root, run_script, tmp_path):
    _add(run_script, tmp_path)
    _add(run_script, tmp_path,
         rule="Gli importi di denaro si rappresentano in decimale o in centesimi interi!")
    _add(run_script, tmp_path, rule="Le migrazioni del database vanno eseguite in transazione",
         root_cause="Migrazioni parziali lasciavano lo schema incoerente")
    code, out = run_script(SCRIPT, "dedupe")
    assert code == 0
    assert len(out["pairs"]) == 1
    pair = out["pairs"][0]
    assert {pair["a"], pair["b"]} == {"LES-0001", "LES-0002"}
    assert pair["similarity"] >= 0.8
    code, out = run_script(SCRIPT, "dedupe", "--threshold", "1.0")
    assert len(out["pairs"]) == 1  # identiche tranne la punteggiatura


def test_promote(project_root, run_script, tmp_path):
    _add(run_script, tmp_path, projects_seen=["a", "b"])
    _add(run_script, tmp_path, projects_seen=["a"])
    code, out = run_script(SCRIPT, "promote-candidates")
    assert code == 0
    assert [c["id"] for c in out["candidates"]] == ["LES-0001"]


def test_query_same_as_memory(project_root, run_script, tmp_path):
    _add(run_script, tmp_path)
    _add(run_script, tmp_path, confidence=0.7, agents=["FrontendEngineer"], tags=["python"])
    _add(run_script, tmp_path, agents=["QAEngineer"], tags=["go"])
    args = ("--agent", "BackendEngineer", "--tech", "python")
    code, a = run_script(SCRIPT, "query", *args)
    code2, b = run_script(MEMORY, "lessons", *args)
    assert code == 0 and code2 == 0
    assert len(a["items"]) == 2 and a["items"] == b["items"]
    assert [i["id"] for i in a["items"]] == ["LES-0001", "LES-0002"]


def test_jaccard_public():
    assert lessons.jaccard({"a"}, {"a", "b"}) == 0.5
    assert lessons.jaccard(set(), set()) == 0.0
    assert lessons.jaccard({"a", "b"}, {"a", "b"}) == 1.0
