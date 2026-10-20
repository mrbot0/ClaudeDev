import pytest
import reqfactory
from reqfactory import EXAMPLE_REQ, make_requirements

from avt import requirements
from avt.errors import AvtError


def _doc(text=None):
    return requirements.parse_text(text if text is not None else make_requirements(), "r.md")


def test_parse_example_of_spec():
    doc = _doc()
    assert [r.id for r in doc.requirements] == ["REQ-0012", "NFR-0004"]
    req, nfr = doc.requirements
    assert req.kind == "REQ" and req.title == "Esportazione degli ordini in CSV"
    assert len(req.items["Criteri di accettazione"]) == 2
    assert req.fields["Priorità"] == "Must"
    assert req.status == "approvato" and req.active
    assert nfr.fields["Misura"].startswith("95° percentile")
    assert nfr.kind == "NFR" and nfr.section == "Requisiti non funzionali"
    assert nfr.status == "approvato"
    assert doc.problems == []
    assert "ordine" in {k.lower() for k in doc.glossary}
    assert [t for t, _ in doc.sections] == reqfactory.SECTIONS


def test_removed_is_defined_but_not_active():
    doc = _doc(make_requirements(reqs=[EXAMPLE_REQ.replace("approvato ", "Rimosso  ")]))
    req = doc.requirements[0]
    assert req.status == "rimosso" and not req.active
    assert "REQ-0012" in requirements.defined_ids(doc)


def test_id_variants():
    bad = "### REQ-12 — X\n- **Stato:** bozza\n\n### req-0012 - X\n- **Stato:** bozza\n"
    doc = _doc(make_requirements(reqs=[bad], nfrs=[]))
    assert doc.requirements == []
    assert [p.code for p in doc.problems] == ["ID_FORMAT", "ID_FORMAT"]
    doc = _doc(make_requirements(reqs=["### REQ-0013 – X\n- **Stato:** bozza\n"], nfrs=[]))
    assert [r.id for r in doc.requirements] == ["REQ-0013"] and doc.problems == []
    doc = _doc(make_requirements(reqs=["### NFR-0001 — X\n- **Stato:** bozza\n"], nfrs=[]))
    assert [p.code for p in doc.problems] == ["ID_FORMAT"]
    assert "Requisiti funzionali" in doc.problems[0].message


def test_heading_variants():
    bold = _doc(make_requirements(reqs=["### **REQ-0013** — X ###\n- **Stato:** bozza\n"], nfrs=[]))
    assert [r.id for r in bold.requirements] == ["REQ-0013"] and bold.problems == []
    assert bold.requirements[0].title == "X"
    for level in (1, 4, 6):
        text = make_requirements(reqs=[f"{'#' * level} REQ-0013 — X\n- **Stato:** bozza\n"], nfrs=[])
        doc = _doc(text)
        assert [r.id for r in doc.requirements] == ["REQ-0013"]
        assert [p.code for p in doc.problems] == ["ID_FORMAT"]
        assert f"livello {level}" in doc.problems[0].message
    doc = _doc(make_requirements(reqs=["## REQ-0013 — X\n- **Stato:** bozza\n"], nfrs=[]))
    assert [r.id for r in doc.requirements] == ["REQ-0013"]
    assert [t for t, _ in doc.sections] == reqfactory.SECTIONS
    assert [p.code for p in doc.problems] == ["ID_FORMAT"]


@pytest.mark.parametrize("value, status, active", [
    ("rimosso — sostituito da REQ-0014", "rimosso", False),
    ("da chiarire (manca il volume)", "da chiarire", True),
    ("Approvato", "approvato", True),
    ("approvatissimo", "approvatissimo", True),
    ("", "", True)])
def test_status_with_reason(value, status, active):
    text = make_requirements(reqs=[f"### REQ-0001 — A\n- **Stato:** {value}\n"], nfrs=[])
    req = _doc(text).requirements[0]
    assert req.status == status and req.active is active


def test_crlf_and_bom():
    clean = _doc()
    messy = _doc("\ufeff" + make_requirements().replace("\n", "\r\n"))
    assert [(r.id, r.fields, r.items, r.line) for r in messy.requirements] == \
        [(r.id, r.fields, r.items, r.line) for r in clean.requirements]
    assert messy.problems == clean.problems
    assert messy.sections == clean.sections


def test_numbered_sections_and_table_glossary():
    text = make_requirements(
        bodies={"Glossario": "| Termine | Definizione |\n|---|---|\n| Ordine | richiesta |\n"})
    doc = _doc(text.replace("## Scenari", "## 3. Scenari"))
    assert "Scenari" in dict(doc.sections)
    assert list(doc.glossary) == ["Ordine"]
    scenes = requirements.section_text(doc, "scenari")
    assert scenes and all(isinstance(n, int) for n, _ in scenes)


def test_load_errors(project_root):
    with pytest.raises(AvtError) as exc:
        requirements.load(project_root, "manca.md")
    assert exc.value.code == "REQUIREMENTS_NOT_FOUND" and exc.value.status == "fail"
    big = project_root / "big.md"
    big.write_bytes(b"x" * (requirements.MAX_INPUT_BYTES + 1))
    with pytest.raises(AvtError) as exc:
        requirements.load(project_root, "big.md")
    assert exc.value.code == "INPUT_TOO_LARGE" and exc.value.status == "fail"
    path = reqfactory.write_requirements(project_root, make_requirements())
    assert len(requirements.load(project_root, str(path)).requirements) == 2


def test_unclosed_comments_are_linear():
    import time
    start = time.perf_counter()
    doc = _doc("<!--" * (5 * 1024 * 1024 // 4))
    assert time.perf_counter() - start < 5
    assert doc.lines == [""]


def test_comments_keep_line_numbers():
    lines = requirements._clean("a<!-- x\ny -->b\nc<!-- open\nd\ne")
    assert lines == ["a", "b", "c", "", ""]
