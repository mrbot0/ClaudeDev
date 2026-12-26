import json

from avt import research
from avt.paths import area_path

SCRIPT = "skills/web-research-policy/scripts/research-log.py"
QUESTION = "Quale sistema di pagamento usa il progetto e come conferma i webhook?"


def _src(root, name="SRC-0001.md", status="active"):
    d = area_path(root, "fonti", create=True)
    (d / name).write_text(
        f"---\nid: {name[:-3]}\nstatus: {status}\n---\n# Pagamenti\n\n"
        "Il sistema di pagamento usa Stripe con conferma via webhook.\n\nAltro testo.\n",
        encoding="utf-8")


def _open(run_script, q="Domanda precisa?", reason="serve a una decisione", ref="DEC-0001"):
    return run_script(SCRIPT, "open", "--question", q, "--reason", reason, "--decision-ref", ref)


def _research_files(root):
    d = area_path(root, "ricerche")
    return list(d.glob("*.json")) if d.exists() else []


def test_open_and_close(project_root, run_script):
    code, out = _open(run_script)
    assert code == 0 and out["id"] == "RS-0001"
    path = area_path(project_root, "ricerche") / "RS-0001.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["status"] == "open" and data["decision_ref"] == "DEC-0001"
    assert data["question"] == "Domanda precisa?" and data["closed"] is None
    answer = project_root / "risposta.md"
    answer.write_text("La risposta è così.", encoding="utf-8")
    args = ["close", "--id", "RS-0001", "--sources", "https://a.example/x, http://b.example/y",
            "--answer-file", "risposta.md"]
    code, out = run_script(SCRIPT, *args)
    assert code == 0 and out["sources"] == ["https://a.example/x", "http://b.example/y"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["status"] == "closed" and data["answer"] == "La risposta è così."
    assert data["closed"] and len(data["sources"]) == 2
    code, out = run_script(SCRIPT, *args)
    assert code == 1 and out["details"][0]["code"] == "ALREADY_CLOSED"


def test_reason_missing(project_root, run_script):
    code, out = _open(run_script, reason="  ")
    assert code == 1 and out["details"][0]["code"] == "REASON_MISSING"
    assert _research_files(project_root) == []
    code, out = _open(run_script)
    assert out["id"] == "RS-0001"  # il contatore non è stato consumato


def test_decision_ref_must_be_an_id(project_root, run_script):
    code, out = _open(run_script, ref="quella cosa")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert _research_files(project_root) == []


def test_already_in_sources(project_root, run_script):
    _src(project_root)
    code, out = _open(run_script, q=QUESTION)
    assert code == 1
    detail = out["details"][0]
    assert detail["code"] == "ALREADY_IN_SOURCES" and "SRC-0001.md" in detail["where"]
    assert detail["where"].endswith(":7")
    assert _research_files(project_root) == []


def test_superseded_source_is_ignored(project_root, run_script):
    _src(project_root, status="superseded")
    code, out = _open(run_script, q=QUESTION)
    assert code == 0 and out["id"] == "RS-0001"


def test_pack_is_searched(project_root, run_script):
    d = area_path(project_root, "pacchetti", create=True)
    (d / "CTX-0001.md").write_text(
        "---\nid: CTX-0001\nstatus: active\n---\nIl sistema di pagamento usa Stripe con "
        "conferma via webhook.\n", encoding="utf-8")
    code, out = _open(run_script, q=QUESTION)
    assert code == 1 and "CTX-0001.md" in out["details"][0]["where"]


def test_close_errors(project_root, run_script):
    _open(run_script)
    (project_root / "a.md").write_text("x", encoding="utf-8")
    base = ["close", "--id", "RS-0001", "--answer-file", "a.md"]
    code, out = run_script(SCRIPT, *base, "--sources", "")
    assert code == 1 and out["details"][0]["code"] == "NO_SOURCES"
    code, out = run_script(SCRIPT, *base, "--sources", "ftp://x")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "close", "--id", "RS-0099", "--answer-file", "a.md",
                           "--sources", "https://x")
    assert code == 1 and out["details"][0]["code"] == "RESEARCH_NOT_FOUND"


def test_keywords():
    words = research.keywords(QUESTION)
    assert set(words) == {"sistema", "pagamento", "conferma", "webhook"}
    assert "progetto" not in words and "quale" not in words
    many = research.keywords("aaaa bbbbb cccccc ddddddd eeeeeeee fffffffff gggggggggg")
    assert len(many) == 6 and "aaaa" not in many


def test_area_and_prefix_registered():
    from avt.ids import PROJECT_PREFIXES
    from avt.paths import AREAS
    assert "RS" in PROJECT_PREFIXES and AREAS["ricerche"] == "contesto/ricerche"


def test_close_rejects_id_that_is_not_rs(project_root, run_script, tmp_path):
    import os
    d = area_path(project_root, "ricerche", create=True)
    victim = tmp_path / "victim.json"
    original = json.dumps({"status": "open"})
    victim.write_text(original, encoding="utf-8")
    (project_root / "a.md").write_text("risposta", encoding="utf-8")
    traversal = os.path.relpath(tmp_path / "victim", d)
    for bad in (traversal, "../../../../victim", "RS-1", "DEC-0001", "RS-0001/../RS-0002"):
        code, out = run_script(SCRIPT, "close", "--id", bad, "--sources", "https://x",
                               "--answer-file", "a.md")
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID", (bad, out)
    assert victim.read_text(encoding="utf-8") == original
    assert _research_files(project_root) == []
