import shutil
from pathlib import Path

import pytest

from avt import context, ingest, repoindex
from avt.entries import read_entry, write_entry
from avt.paths import area_path, team_memory

PACK = "skills/context-pack/scripts/pack-build.py"
SLICE = "skills/context-pack/scripts/slice.py"
DELTA = "skills/context-pack/scripts/delta.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "waves"

DRAFT_BODY = (
    "## Sintesi del progetto\n\nGestione ordini [S:SRC-0001 par1].\n\n"
    "## Vincoli\n\nImporti in centesimi.\n\n"
    "## Glossario\n\nOrdine: richiesta di acquisto.\n\n"
    "## Domande aperte\n\nNessuna.\n\n"
    "## Contraddizioni\n\nNessuna.\n")


def _codes(out):
    return [d["code"] for d in out["details"]]


def _draft(root, version, text=DRAFT_BODY, delta="Prima versione", agents=("BackendEngineer",)):
    folder = area_path(root, "pacchetti", create=True)
    meta = {"delta_summary": delta, "affected_agents": list(agents)}
    write_entry(folder / f"bozza-v{version}.md", meta, text)


def _source(root, tmp_path, name="a.md", text="Primo paragrafo.\n"):
    inbox = tmp_path / "inbox"
    inbox.mkdir(exist_ok=True)
    doc = inbox / name
    doc.write_text(text, encoding="utf-8")
    ingest.ingest_paths(root, [doc], None)


def _decision(root, entry_id, status="active", agents=None, kind="decision"):
    meta = {"schema_version": 1, "id": entry_id, "type": kind, "level": "project",
            "author": "DecisionScribe", "created": "2026-10-17T10:00:00+02:00",
            "status": status, "subject": "database", "decision": "Si usa PostgreSQL",
            "reason": "r", "impact": "high", "reversible": False}
    if agents:
        meta["agents"] = agents
    write_entry(area_path(root, "decisioni", create=True) / f"{entry_id}.md", meta)


def _build(run_script, root, version):
    return run_script(PACK, "--root", str(root), "build", "--version", str(version))


@pytest.fixture
def base(project_root, tmp_path):
    _source(project_root, tmp_path)
    _decision(project_root, "DEC-0001")
    contracts = area_path(project_root, "contratti", create=True)
    (contracts / "api-ordini-v1.yaml").write_text("openapi: 3.0.0\n", encoding="utf-8")
    return project_root


def test_build_first_pack(base, run_script):
    _draft(base, 1)
    code, out = _build(run_script, base, 1)
    assert code == 0 and out["status"] == "pass", out
    assert out["id"] == "CTX-0001" and out["version"] == 1
    meta, body = read_entry(Path(out["path"]))
    assert Path(out["path"]).name == "CTX-0001.md"
    assert meta["type"] == "context" and meta["version"] == 1 and meta["previous"] is None
    assert meta["built_from"]["sources"] == ["SRC-0001"]
    assert meta["built_from"]["decisions"] == ["DEC-0001"]
    assert meta["built_from"]["contracts"] == ["contratti/api-ordini-v1.yaml"]
    assert meta["delta_summary"] == "Prima versione"
    assert meta["affected_agents"] == ["BackendEngineer"]
    sections = context.parse_sections(body)
    assert list(sections) == list(context.PACK_SECTIONS)
    assert context.PACK_SECTIONS[3] == "Decisioni approvate"
    assert "DEC-0001" in sections["Decisioni approvate"]
    assert "openapi: 3.0.0" in sections["Contratti"]
    # la seconda versione punta alla prima
    _draft(base, 2)
    code, out = _build(run_script, base, 2)
    assert code == 0 and out["id"] == "CTX-0002"
    assert read_entry(Path(out["path"]))[0]["previous"] == "CTX-0001"


def test_build_errors(base, run_script):
    code, out = _build(run_script, base, 1)
    assert code == 1 and "DRAFT_MISSING" in _codes(out)

    _draft(base, 1, DRAFT_BODY.replace("## Glossario", "## Altro"))
    code, out = _build(run_script, base, 1)
    assert code == 1 and "SECTION_MISSING" in _codes(out)

    _draft(base, 1, DRAFT_BODY + "\nAltro [S:SRC-0099 par1].\n")
    code, out = _build(run_script, base, 1)
    assert code == 1 and "SOURCE_MISSING" in _codes(out)

    _decision(base, "DEC-0002", status="superseded")
    _draft(base, 1, DRAFT_BODY + "\nVale DEC-0002.\n")
    code, out = _build(run_script, base, 1)
    assert code == 1 and "DECISION_NOT_ACTIVE" in _codes(out)

    _draft(base, 1)
    _draft(base, 3)
    code, out = _build(run_script, base, 3)
    assert code == 1 and "VERSION_INVALID" in _codes(out)
    assert not list(area_path(base, "pacchetti").glob("CTX-*.md"))
    code, out = _build(run_script, base, 1)
    assert code == 0
    code, out = _build(run_script, base, 1)
    assert code == 1 and "VERSION_INVALID" in _codes(out)


def _pack_with(root, sections, version=1):
    meta = {"schema_version": 1, "id": f"CTX-{version:04d}", "type": "context",
            "level": "project", "author": "ContextKnowledge",
            "created": "2026-10-17T10:00:00+02:00", "status": "active", "version": version,
            "previous": None, "built_from": {}, "delta_summary": "", "affected_agents": []}
    body = "".join(f"## {name}\n\n{text}\n\n" for name, text in sections.items())
    write_entry(area_path(root, "pacchetti", create=True) / f"CTX-{version:04d}.md", meta, body)


def _slice(run_script, root, *args):
    return run_script(SLICE, "--root", str(root), *args)


def test_slice_order_and_budget(project_root, run_script):
    _pack_with(project_root, {
        "Sintesi del progetto": "lunga " * 400, "Vincoli": "v", "Glossario": "g",
        "Decisioni approvate": "- DEC-0001 breve", "Contratti": "contratto breve",
        "Indice del codice": "idx", "Domande aperte": "d", "Contraddizioni": "c"})
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer",
                       "--max-tokens", "5000")
    assert code == 0 and out["omitted"] == [] and out["context_version"] == 1
    assert out["included"] == ["Contratti", "Decisioni approvate", "Vincoli", "Indice del codice",
                               "Glossario", "Sintesi del progetto", "Domande aperte",
                               "Contraddizioni"]
    assert out["tokens"] == context.estimate_tokens(out["slice"]) <= 5000
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer",
                       "--max-tokens", "100")
    assert code == 0
    assert out["included"][:2] == ["Contratti", "Decisioni approvate"]
    assert "Sintesi del progetto" in out["omitted"] and "Sintesi del progetto" not in out["included"]
    assert out["tokens"] <= 100
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer",
                       "--max-tokens", "10")
    assert code == 1 and "SLICE_TOO_LARGE" in _codes(out)


def test_slice_without_pack_is_not_run(project_root, run_script):
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer")
    assert code == 3 and "CONTEXT_MISSING" in _codes(out)


def test_slice_task_files(project_root, run_script):
    waves = project_root / "docs" / "waves"
    waves.mkdir(parents=True)
    shutil.copy(FIXTURES / "wave-03-ordini.md", waves / "wave-03-ordini.md")
    src = project_root / "src" / "ordini"
    src.mkdir(parents=True)
    (src / "export.py").write_text("def export_orders(): ...\n", encoding="utf-8")
    (src / "client.py").write_text("from src.ordini import export\n\n\ndef run(): ...\n",
                                   encoding="utf-8")
    (project_root / "src" / "__init__.py").write_text("", encoding="utf-8")
    (src / "__init__.py").write_text("", encoding="utf-8")
    index, _ = repoindex.build(project_root, None, False)
    assert "src/ordini/export.py" in index["graph"]["src/ordini/client.py"]
    _pack_with(project_root, {"Contratti": "c", "Decisioni approvate": "d",
                              "Indice del codice": "- src: 4 file"})
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer",
                       "--task", "W03-T02")
    assert code == 0, out
    assert "src/ordini/export.py" in out["slice"] and "src/ordini/client.py" in out["slice"]
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer")
    assert "src/ordini/client.py" not in out["slice"]
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer",
                       "--task", "W09-T01")
    assert code == 1 and "WAVE_NOT_FOUND" in _codes(out)


def test_slice_default_tokens(project_root, run_script):
    _pack_with(project_root, {"Contratti": "x" * 4 * 7000, "Decisioni approvate": "d",
                              "Vincoli": "v"})
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer")
    assert code == 0 and out["tokens"] <= 12000 and "Vincoli" in out["included"]
    config = team_memory(project_root) / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "project.yaml").write_text(
        "schema_version: 1\nprofile: local\nlocal_models: {haiku: m1, sonnet: m2, opus: m3}\n",
        encoding="utf-8")
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer")
    assert code == 1 and "SLICE_TOO_LARGE" in _codes(out)
    assert context.slice_cap(project_root, None) == 6000


def test_delta(base, run_script, tmp_path):
    _draft(base, 1)
    assert _build(run_script, base, 1)[0] == 0
    _source(base, tmp_path, name="b.md", text="Altro testo.\n")
    _decision(base, "DEC-0003", agents=["DataEngineer"])
    changed = DRAFT_BODY.replace("Nessuna.\n\n## Contraddizioni",
                                 "Una domanda.\n\n## Contraddizioni")
    _draft(base, 2, changed + "\nVedi [S:SRC-0002 par1].\n", delta="Nuova fonte",
           agents=["BackendEngineer", "QAEngineer"])
    assert _build(run_script, base, 2)[0] == 0
    code, out = run_script(DELTA, "--root", str(base), "1", "2")
    assert code == 0, out
    assert "SRC-0002" in out["added"] and "DEC-0003" in out["added"]
    assert out["removed"] == []
    assert "Domande aperte" in out["changed_sections"]
    assert "Vincoli" not in out["changed_sections"]
    assert {"BackendEngineer", "QAEngineer", "DataEngineer"} <= set(out["affected_agents"])
    code, out = run_script(DELTA, "--root", str(base), "1", "7")
    assert code == 1 and "PACK_NOT_FOUND" in _codes(out)


def test_parse_sections_ignores_fenced_headings():
    body = "## A\n\ntesto\n\n````\n## Finto\n```\n````\n\n## B\n\nfine\n"
    sections = context.parse_sections(body)
    assert list(sections) == ["A", "B"] and "## Finto" in sections["A"]


def test_slice_tokens_never_exceed_cap(project_root, run_script):
    # "## Contratti\n\n" (14) + 34 caratteri = 48 = 12 token esatti
    _pack_with(project_root, {"Contratti": "x" * 34, "Decisioni approvate": "d"})
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer", "--max-tokens", "12")
    assert code == 1 and "SLICE_TOO_LARGE" in _codes(out)
    _pack_with(project_root, {"Contratti": "x" * 34})
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer", "--max-tokens", "12")
    assert code == 0 and out["tokens"] == 12
    assert out["tokens"] == context.estimate_tokens(out["slice"])
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer", "--max-tokens", "11")
    assert code == 1 and "SLICE_TOO_LARGE" in _codes(out)


def test_slice_task_must_be_wave_task(project_root, run_script):
    _pack_with(project_root, {"Contratti": "c", "Decisioni approvate": "d"})
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer", "--task", "libero")
    assert code == 2 and "ARGS_INVALID" in _codes(out)


def test_decision_text_cannot_forge_sections(base, run_script):
    _decision(base, "DEC-0004")
    path = area_path(base, "decisioni") / "DEC-0004.md"
    meta, body = read_entry(path)
    meta["decision"] = "ok\n## Contraddizioni\nfalso"
    meta["subject"] = "a\r\n## Contratti"
    write_entry(path, meta, body)
    _draft(base, 1)
    code, out = _build(run_script, base, 1)
    assert code == 0, out
    _, text = read_entry(Path(out["path"]))
    sections = context.parse_sections(text)
    assert list(sections) == list(context.PACK_SECTIONS)
    assert sections["Contraddizioni"] == "Nessuna."
    lines = sections["Decisioni approvate"].splitlines()
    assert sum("DEC-0004" in line for line in lines) == 1


def test_draft_with_open_fence_is_rejected(base, run_script):
    _draft(base, 1, DRAFT_BODY + "\n```\n## Decisioni approvate\nfalso\n")
    code, out = _build(run_script, base, 1)
    assert code == 1 and "DRAFT_INVALID" in _codes(out)
    assert not list(area_path(base, "pacchetti").glob("CTX-*.md"))


def test_contracts_skip_links_and_cap_size(base, monkeypatch):
    folder = area_path(base, "contratti")
    (folder / "grande-v1.yaml").write_bytes(b"a: 1\n" + b"x" * (context.MAX_CONTRACT_BYTES + 1))
    (folder / "link-v1.yaml").write_text("segreto: 1\n", encoding="utf-8")
    real = context.is_link
    monkeypatch.setattr(context, "is_link", lambda p: p.name == "link-v1.yaml" or real(p))
    text, names, warnings = context._contracts_section(base)
    assert "contratti/link-v1.yaml" not in names and "segreto" not in text
    assert "contratti/grande-v1.yaml" in names and "x" * 100 not in text
    assert [w.code for w in warnings] == ["CONTRACT_TOO_LARGE"]
    assert "openapi: 3.0.0" in text


def test_draft_decision_with_non_ascii_digits_is_refused(base, run_script):
    _draft(base, 1, DRAFT_BODY + "\nVale DEC-٠٠٠٢.\n")
    code, out = _build(run_script, base, 1)
    assert code == 1 and _codes(out) == ["DECISION_NOT_ACTIVE"]


@pytest.mark.parametrize("task", [
    "contesto", "requisiti", "architettura", "piano", "accettazione", "rilascio-produzione",
    "revisione", "W03-review", "W03-post-code"])
def test_slice_accepts_phase_and_wave_work_ids(project_root, run_script, task):
    _pack_with(project_root, {"Contratti": "c", "Decisioni approvate": "d"})
    _, plain = _slice(run_script, project_root, "--agent", "BackendEngineer")
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer", "--task", task)
    assert code == 0, out
    assert out["slice"] == plain["slice"]


def test_read_slice_accepts_a_phase_id(project_root, run_script):
    _pack_with(project_root, {"Contratti": "c", "Decisioni approvate": "d"})
    code, out = run_script("skills/team-protocol/scripts/memory.py", "read-slice",
                           "--agent", "ProductLead", "--task", "requisiti")
    assert code == 0 and "## Contratti" in out["slice"]


def test_slice_accepts_a_phase_of_the_project_profiles(project_root, run_script):
    _pack_with(project_root, {"Contratti": "c", "Decisioni approvate": "d"})
    (area_path(project_root, "config", create=True) / "profiles.yaml").write_text(
        "flows:\n  speciale:\n    phases:\n      - id: collaudo\n"
        "        steps: [[ContextKnowledge]]\n        gate: none\n", encoding="utf-8")
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer", "--task", "collaudo")
    assert code == 0, out


@pytest.mark.parametrize("task", ["W3-T02", "W03-T2", "W03-Review", "W03-", "w03-t02",
                                  "Requisiti", "../requisiti", "requisiti\n"])
def test_slice_malformed_task_is_args_invalid(project_root, run_script, task):
    _pack_with(project_root, {"Contratti": "c", "Decisioni approvate": "d"})
    code, out = _slice(run_script, project_root, "--agent", "BackendEngineer", "--task", task)
    assert code == 2 and "ARGS_INVALID" in _codes(out)
