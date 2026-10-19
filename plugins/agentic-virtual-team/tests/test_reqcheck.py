import json

import pytest
from reqfactory import (EXAMPLE_NFR, EXAMPLE_REQ, SECTIONS, _summary, make_requirements,
                        write_requirements)

from avt import reqcheck, requirements
from avt.errors import AvtError
from avt.paths import area_path

DOC = "skills/requirements-elicitation/scripts/req-doc.py"
RID = "skills/requirements-elicitation/scripts/req-id.py"
SUMMARY = "skills/decision-journal/scripts/summary-check.py"


def _codes(text):
    return [d.code for d in reqcheck.validate(requirements.parse_text(text, "r.md"))]


def test_validate_ok():
    assert _codes(make_requirements()) == []


def test_validate_problems():
    assert _codes(make_requirements(omit=("Glossario",))) == ["SECTION_MISSING"]
    swapped = SECTIONS[:5] + [SECTIONS[6], SECTIONS[5]] + SECTIONS[7:]
    assert _codes(make_requirements(order=swapped)) == ["SECTION_ORDER"]
    assert _codes(make_requirements(reqs=[EXAMPLE_REQ, EXAMPLE_REQ], nfrs=[])) == ["ID_DUPLICATE"]
    no_crit = "### REQ-0001 — A\n- **Criteri di accettazione:** vedi sotto\n- **Stato:** bozza\n"
    assert _codes(make_requirements(reqs=[no_crit])) == ["NO_ACCEPTANCE_CRITERIA"]
    assert _codes(make_requirements(reqs=[no_crit.replace("bozza", "rimosso")])) == []
    for misura in ("veloce", "300"):
        nfr = EXAMPLE_NFR.replace("95° percentile ≤ 300 ms con 50 utenti contemporanei", misura)
        assert _codes(make_requirements(nfrs=[nfr])) == ["NFR_NOT_MEASURABLE"]
    nfr = EXAMPLE_NFR.replace("- **Come si verifica:** test di carico k6 in staging\n", "")
    assert _codes(make_requirements(nfrs=[nfr])) == ["NFR_NO_VERIFICATION"]
    assert _codes(make_requirements(nfrs=[nfr.replace("approvato", "rimosso")])) == []


def test_next_id_skips_handwritten(project_root):
    write_requirements(project_root, make_requirements(
        reqs=["### REQ-0007 — A\n- **Stato:** bozza\n"], nfrs=[]))
    assert reqcheck.next_requirement_id(project_root, "REQ") == "REQ-0008"
    assert reqcheck.next_requirement_id(project_root, "REQ") == "REQ-0009"
    assert reqcheck.next_requirement_id(project_root, "NFR") == "NFR-0001"
    counter = area_path(project_root, "stato") / "ids.json"
    before = counter.read_text(encoding="utf-8")
    for bad in ("ADR", "../REQ", "req"):
        with pytest.raises(AvtError) as exc:
            reqcheck.next_requirement_id(project_root, bad)
        assert exc.value.code == "ARGS_INVALID"
    assert counter.read_text(encoding="utf-8") == before
    assert json.loads(before) == {"REQ": 9, "NFR": 1}


def test_invalid_prefix_writes_nothing(project_root):
    with pytest.raises(AvtError):
        reqcheck.next_requirement_id(project_root, "../REQ")
    assert not (project_root / ".team-memory").exists()


def test_cli_req_doc(project_root, run_script):
    rel = ".team-memory/progetto/requisiti/requisiti.md"
    write_requirements(project_root, make_requirements())
    code, out = run_script(DOC, "--root", str(project_root), "validate", rel)
    assert code == 0 and out["status"] == "pass"
    assert out["requirements"] == 1 and out["nfr"] == 1
    code, out = run_script(DOC, "--root", str(project_root), "validate", "manca.md")
    assert code == 1 and out["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"
    (project_root / "big.md").write_bytes(b"x" * (requirements.MAX_INPUT_BYTES + 1))
    code, out = run_script(DOC, "--root", str(project_root), "validate", "big.md")
    assert code == 1 and out["details"][0]["code"] == "INPUT_TOO_LARGE"
    write_requirements(project_root, make_requirements(omit=("Glossario",)), "x.md")
    code, out = run_script(DOC, "--root", str(project_root), "validate",
                           ".team-memory/progetto/requisiti/x.md")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "SECTION_MISSING"


def test_cli_req_id(project_root, run_script):
    code, out = run_script(RID, "--root", str(project_root), "next", "REQ")
    assert code == 0 and out["id"] == "REQ-0001"
    code, out = run_script(RID, "--root", str(project_root), "next", "ADR")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_journal_uses_requirements_parser(project_root, run_script):
    write_requirements(project_root, make_requirements())
    rel = _summary(project_root, extra="REQ-0012 definito, REQ-0099 no.\n")
    code, out = run_script(SUMMARY, "--root", str(project_root), rel)
    broken = [d for d in out["details"] if d["code"] == "BROKEN_LINK"]
    assert len(broken) == 1 and "REQ-0099" in broken[0]["message"]



def test_journal_accepts_handwritten_heading_variants(project_root, run_script):
    variants = ["### **REQ-0013** — X\n- **Stato:** bozza\n",
                "#### REQ-0014 — Y\n- **Stato:** bozza\n"]
    write_requirements(project_root, make_requirements(reqs=variants, nfrs=[]))
    rel = _summary(project_root, extra="REQ-0013 e REQ-0014 esistono, REQ-0099 no.\n")
    code, out = run_script(SUMMARY, "--root", str(project_root), rel)
    broken = [d for d in out["details"] if d["code"] == "BROKEN_LINK"]
    assert len(broken) == 1 and "REQ-0099" in broken[0]["message"]
