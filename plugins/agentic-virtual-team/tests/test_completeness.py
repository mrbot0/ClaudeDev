import json

import pytest

import docfactory
from avt import completeness, ingest, sources
from avt.entries import read_entry
from avt.paths import area_path

HASH = "skills/document-ingestion/scripts/hash.py"
COMPLETENESS = "skills/document-ingestion/scripts/completeness.py"
LONG = "contenuto abbastanza lungo per non essere vuoto"


@pytest.fixture
def inbox(tmp_path):
    folder = tmp_path / "input con spazi"
    folder.mkdir()
    return folder


def _set_frontmatter(root, src_id, **fields):
    path = area_path(root, "fonti") / f"{src_id}.md"
    meta, body = read_entry(path)
    meta.update(fields)
    import yaml
    path.write_text("---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
                    + "---\n" + body, encoding="utf-8")


def test_hash_already_read(project_root, inbox, run_script):
    doc = inbox / "a.md"
    doc.write_text("Primo paragrafo.\n", encoding="utf-8")
    other = inbox / "b.md"
    other.write_text("Altro testo.\n", encoding="utf-8")
    ingest.ingest_paths(project_root, [doc], None)
    code, out = run_script(HASH, "--root", str(project_root), str(doc), str(other))
    assert code == 0 and out["status"] == "pass"
    first, second = out["files"]
    assert first["already_read"] == "SRC-0001" and second["already_read"] is None
    assert first["sha256"] == sources.sha256_file(doc) and first["path"] == str(doc)


def test_hash_ignores_non_active_source(project_root, inbox, run_script):
    doc = inbox / "a.md"
    doc.write_text("Testo.\n", encoding="utf-8")
    ingest.ingest_paths(project_root, [doc], None)
    manifest = sources.load_manifest(project_root)
    manifest["sources"][0]["status"] = "superseded"
    sources.save_manifest(project_root, manifest)
    code, out = run_script(HASH, "--root", str(project_root), str(doc))
    assert code == 0 and out["files"][0]["already_read"] is None


def test_hash_missing_file(project_root, inbox, run_script):
    code, out = run_script(HASH, "--root", str(project_root), str(inbox / "manca.md"))
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "PATH_NOT_FOUND"


def test_complete_source(project_root, inbox, run_script):
    book = docfactory.make_xlsx(inbox / "c.xlsx", {"Costi": [["Voce", LONG]],
                                                    "Ricavi": [["Voce", LONG]]})
    ingest.ingest_paths(project_root, [book], None)
    code, out = run_script(COMPLETENESS, "--root", str(project_root), "--source", "SRC-0001")
    assert code == 0 and out["status"] == "pass"
    assert out["pages_total"] == 2 and out["pages_extracted"] == 2
    assert out["empty_ratio"] == 0.0 and out["needs_ocr_or_vision"] == []


def test_empty_sheet_incomplete(project_root, inbox, run_script):
    book = docfactory.make_xlsx(inbox / "c.xlsx", {"Pieno": [["Voce", LONG]], "Vuoto": []})
    ingest.ingest_paths(project_root, [book], None)
    code, out = run_script(COMPLETENESS, "--root", str(project_root), "--source", "SRC-0001")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "INCOMPLETE"
    assert out["needs_ocr_or_vision"] == ["Foglio Vuoto"] and out["empty_ratio"] == 0.5
    _set_frontmatter(project_root, "SRC-0001", vision_pages=["Vuoto"])
    code, out = run_script(COMPLETENESS, "--root", str(project_root), "--source", "SRC-0001")
    assert code == 0 and out["status"] == "pass" and out["needs_ocr_or_vision"] == []


def test_numeric_vision_pages_cover_page_and_slide(project_root):
    src = area_path(project_root, "fonti")
    src.mkdir(parents=True)
    body = ('<a id="p1"></a>\n## Pagina 1\n\n' + LONG + '\n<a id="p2"></a>\n## Pagina 2\n\n'
            '<a id="p3"></a>\n## Pagina 3\n\n')
    (src / "SRC-0001.md").write_text(
        "---\nid: SRC-0001\nstatus: active\npages_total: 3\npages_extracted: 3\n"
        "ocr_pages: [3]\nvision_pages: []\n---\n" + body, encoding="utf-8")
    stats, details = completeness.check(project_root, "SRC-0001")
    assert stats["needs_ocr_or_vision"] == ["Pagina 2"]
    assert [d.code for d in details] == ["INCOMPLETE"]
    _set_frontmatter(project_root, "SRC-0001", vision_pages=[2])
    stats, details = completeness.check(project_root, "SRC-0001")
    assert stats["needs_ocr_or_vision"] == [] and details == []


def test_short_extraction_incomplete(project_root, inbox, run_script):
    doc = inbox / "a.md"
    doc.write_text(LONG + "\n", encoding="utf-8")
    ingest.ingest_paths(project_root, [doc], None)
    _set_frontmatter(project_root, "SRC-0001", pages_total=3, pages_extracted=1)
    code, out = run_script(COMPLETENESS, "--root", str(project_root), "--source", "SRC-0001")
    assert code == 1 and out["details"][0]["code"] == "INCOMPLETE"


def test_unreadable_source(project_root, inbox, run_script):
    bad = inbox / "x.bin"
    bad.write_bytes(b"\x00\x01\x02")
    ingest.ingest_paths(project_root, [bad], None)
    code, out = run_script(COMPLETENESS, "--root", str(project_root), "--source", "SRC-0001")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "INCOMPLETE"
    meta, _ = sources.read_source(project_root, "SRC-0001")
    assert meta["unreadable_reason"] in out["details"][0]["message"]


def test_source_not_found(project_root, run_script):
    code, out = run_script(COMPLETENESS, "--root", str(project_root), "--source", "SRC-0099")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "SOURCE_NOT_FOUND"
    assert json.dumps(out)


@pytest.mark.parametrize("fields", [{"pages_total": "3"}, {"pages_extracted": True},
                                    {"pages_total": None}, {"pages_extracted": -1}],
                         ids=["string", "bool", "missing", "negative"])
def test_corrupt_page_counts_are_state_corrupt(project_root, run_script, fields):
    src = area_path(project_root, "fonti")
    src.mkdir(parents=True)
    meta = {"pages_total": 1, "pages_extracted": 1, **fields}
    head = "".join(f"{k}: {json.dumps(v)}\n" for k, v in meta.items() if v is not None)
    (src / "SRC-0001.md").write_text(
        "---\nid: SRC-0001\nstatus: active\n" + head + "---\n"
        '<a id="p1"></a>\n## Pagina 1\n\n' + LONG + "\n", encoding="utf-8")
    code, out = run_script(COMPLETENESS, "--root", str(project_root), "--source", "SRC-0001")
    assert code == 2 and out["status"] == "error"
    assert out["details"][0]["code"] == "STATE_CORRUPT"
