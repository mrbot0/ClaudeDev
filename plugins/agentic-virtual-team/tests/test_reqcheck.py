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


DIFF = "skills/requirements-elicitation/scripts/req-diff.py"


def _req(rid, title="Esporta", criteria=("Criterio uno.",), state="approvato"):
    items = "".join(f"  - {c}\n" for c in criteria)
    return (f"### {rid} — {title}\n- **Descrizione:** Testo.\n"
            f"- **Criteri di accettazione:**\n{items}- **Stato:** {state}\n")


def _nfr(measure="≤ 300 ms", state="approvato"):
    return (f"### NFR-0001 — Tempo\n- **Categoria:** prestazioni\n- **Misura:** {measure}\n"
            f"- **Come si verifica:** test\n- **Stato:** {state}\n")


def _diff(old, new):
    return reqcheck.diff(requirements.parse_text(old, "a.md"), requirements.parse_text(new, "b.md"))


def test_diff_added_removed_modified():
    old = make_requirements(reqs=[_req("REQ-0001"), _req("REQ-0002")], nfrs=[_nfr()])
    new = make_requirements(reqs=[_req("REQ-0001", criteria=("Criterio uno.", "Criterio due.")),
                                  _req("REQ-0003")], nfrs=[_nfr("≤ 500 ms")])
    assert _diff(old, new) == {
        "added": ["REQ-0003"], "removed": ["REQ-0002"],
        "modified": [{"id": "NFR-0001", "fields": ["Misura"]},
                     {"id": "REQ-0001", "fields": ["Criteri di accettazione"]}]}


def test_diff_status_rimosso_counts_as_removed():
    old = make_requirements(reqs=[_req("REQ-0001"), _req("REQ-0002")], nfrs=[])
    new = make_requirements(reqs=[_req("REQ-0001"), _req("REQ-0002", state="rimosso")], nfrs=[])
    assert _diff(old, new) == {"added": [], "removed": ["REQ-0002"], "modified": []}


def test_diff_title_change():
    old = make_requirements(reqs=[_req("REQ-0001")], nfrs=[])
    new = make_requirements(reqs=[_req("REQ-0001", title="Altro titolo")], nfrs=[])
    assert _diff(old, new)["modified"] == [{"id": "REQ-0001", "fields": ["titolo"]}]


def test_diff_whitespace_only_is_not_a_change():
    old = make_requirements(reqs=[_req("REQ-0001")], nfrs=[])
    new = old.replace("Testo.", "Testo.   ").replace("Esporta", "Esporta ")
    assert _diff(old, new) == {"added": [], "removed": [], "modified": []}


def test_resolve_version(project_root):
    base = area_path(project_root, "requisiti")
    assert reqcheck.resolve_version(project_root, "3") == str(base / "versioni" / "v3.md")
    assert reqcheck.resolve_version(project_root, "corrente") == str(base / "requisiti.md")
    assert reqcheck.resolve_version(project_root, "docs/x.md") == "docs/x.md"


def test_cli_versions(project_root, run_script):
    write_requirements(project_root, make_requirements(reqs=[_req("REQ-0001")], nfrs=[]),
                       "versioni/v1.md")
    write_requirements(project_root, make_requirements(
        reqs=[_req("REQ-0001"), _req("REQ-0002")], nfrs=[]))
    code, out = run_script(DIFF, "--root", str(project_root), "1", "corrente")
    assert code == 0 and out["status"] == "pass"
    assert out["added"] == ["REQ-0002"] and out["removed"] == [] and out["modified"] == []
    code, out = run_script(DIFF, "--root", str(project_root), "1", "7")
    assert code == 1 and out["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"


LINT = "skills/requirements-quality/scripts/req-lint.py"
LEXICON = ["veloce", "sicuro (senza misura)", "dovrebbe", "TBD", "e/o", "ecc.", "???"]


def _lint(reqs=(), nfrs=(), lexicon=LEXICON, bodies=None):
    text = make_requirements(reqs=list(reqs), nfrs=list(nfrs), bodies=bodies)
    return reqcheck.lint(requirements.parse_text(text, "r.md"), lexicon), text


def _lreq(descr="Esporta.", extra=""):
    return (f"### REQ-0001 — A\n- **Descrizione:** {descr}\n{extra}"
            "- **Criteri di accettazione:**\n  - Criterio.\n- **Stato:** bozza\n")


def _lnfr(measure="95° percentile ≤ 300 ms"):
    return (f"### NFR-0001 — T\n- **Categoria:** prestazioni\n- **Misura:** {measure}\n"
            "- **Come si verifica:** test\n- **Stato:** bozza\n")


def test_lint_codes():
    found, text = _lint(reqs=[_lreq("L'esportazione deve essere veloce")], nfrs=[])
    assert [d.code for d in found] == ["AMBIGUOUS_TERM"]
    line = next(i for i, l in enumerate(text.split("\n"), 1) if "veloce" in l)
    assert found[0].where == f"r.md:{line}"
    found, _ = _lint(reqs=[_lreq("Il sistema dovrebbe esportare")], nfrs=[])
    assert [d.code for d in found] == ["WEAK_VERB"]
    found, _ = _lint(reqs=[], nfrs=[_lnfr("TBD")])
    assert [d.code for d in found] == ["TBD_FOUND"]
    found, _ = _lint(reqs=[], nfrs=[_lnfr("entro 300")])
    assert [d.code for d in found] == ["NUMBER_WITHOUT_UNIT"]
    assert _lint(reqs=[], nfrs=[_lnfr()])[0] == []


def test_lint_criteria_and_verification_lines_are_checked():
    req = _lreq().replace("Criterio.", "Risponde in modo veloce, ecc.")
    found, text = _lint(reqs=[req], nfrs=[])
    assert sorted(d.code for d in found) == ["AMBIGUOUS_TERM", "AMBIGUOUS_TERM"]
    line = next(i for i, l in enumerate(text.split("\n"), 1) if "Risponde" in l)
    assert {d.where for d in found} == {f"r.md:{line}"}
    nfr = _lnfr().replace("- **Come si verifica:** test", "- **Come si verifica:** TODO")
    assert [d.code for d in _lint(reqs=[], nfrs=[nfr])[0]] == ["TBD_FOUND"]


def test_lint_ignores_priority_and_comments():
    req = _lreq(extra="- **Priorità:** Should <!-- Must | Should | Could | Won't -->\n").replace(
        "bozza", "bozza <!-- bozza | da chiarire | approvato | rimosso -->")
    assert _lint(reqs=[req], nfrs=[])[0] == []
    comment = _lreq("Esporta. <!-- veloce, TBD -->")
    assert _lint(reqs=[comment], nfrs=[])[0] == []


def test_lint_word_boundaries():
    lex = ["sicuro", "veloce"]
    assert _lint(reqs=[_lreq("Garantisce la sicurezza")], nfrs=[], lexicon=lex)[0] == []
    assert [d.code for d in _lint(reqs=[_lreq("Un accesso sicuro")], nfrs=[],
                                  lexicon=lex)[0]] == ["AMBIGUOUS_TERM"]
    assert _lint(reqs=[_lreq("Più veloceX")], nfrs=[], lexicon=lex)[0] == []
    out = _lint(reqs=[_lreq()], nfrs=[], lexicon=lex, bodies={"Fuori ambito": "app veloce\n"})[0]
    assert out == []
    found = _lint(reqs=[_lreq("Elenco e/o dettaglio ???")], nfrs=[])[0]
    assert sorted(d.code for d in found) == ["AMBIGUOUS_TERM", "TBD_FOUND"]


def test_lint_skips_removed_and_non_checked_sections():
    removed = _lreq("Deve essere veloce").replace("bozza", "rimosso")
    bodies = {"Glossario": "- **Veloce:** TBD veloce.\n", "Domande aperte": "veloce TBD\n"}
    assert _lint(reqs=[removed], nfrs=[], bodies=bodies)[0] == []
    found, _ = _lint(reqs=[], nfrs=[], bodies={"Scenari": "Un utente veloce entro 5\n"})
    assert sorted(d.code for d in found) == ["AMBIGUOUS_TERM", "NUMBER_WITHOUT_UNIT"]


def test_lint_ids_and_dates_not_numbers():
    found, _ = _lint(reqs=[_lreq("come REQ-0012, entro il 17/10/2026")], nfrs=[])
    assert found == []
    found, _ = _lint(reqs=[_lreq("entro il 2026-10-17 come NFR-0004")], nfrs=[])
    assert found == []


def test_lint_one_code_per_word():
    found, _ = _lint(reqs=[_lreq("Dovrebbe essere TBD")], nfrs=[], lexicon=["dovrebbe", "TBD"])
    assert sorted(d.code for d in found) == ["TBD_FOUND", "WEAK_VERB"]


def test_lint_custom_lexicon(project_root, run_script):
    cal = area_path(project_root, "calibrazione", create=True)
    (cal / "parametri.yaml").write_text(
        "profiles:\n  cloud:\n    requirements.ambiguous_lexicon:\n      value: [zippy]\n",
        encoding="utf-8")
    write_requirements(project_root, make_requirements(
        reqs=[_lreq("Export zippy e veloce")], nfrs=[]))
    code, out = run_script(LINT, "--root", str(project_root),
                           ".team-memory/progetto/requisiti/requisiti.md")
    assert code == 1
    assert [d["code"] for d in out["details"]] == ["AMBIGUOUS_TERM"]
    assert "zippy" in out["details"][0]["message"]


def test_cli_lint(project_root, run_script):
    rel = ".team-memory/progetto/requisiti/requisiti.md"
    write_requirements(project_root, make_requirements())
    code, out = run_script(LINT, "--root", str(project_root), rel)
    assert code == 0 and out["status"] == "pass"
    write_requirements(project_root, make_requirements(reqs=[_lreq("Deve essere veloce")]))
    code, out = run_script(LINT, "--root", str(project_root), rel)
    assert code == 1 and out["status"] == "fail"
    code, out = run_script(LINT, "--root", str(project_root), "manca.md")
    assert code == 1 and out["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"


def _timed(func):
    import time
    start = time.perf_counter()
    result = func()
    return result, time.perf_counter() - start


def test_lint_performance_lexicon_line():
    line = "veloce " * 150_000
    found, took = _timed(lambda: _lint(reqs=[_lreq(line)], nfrs=[])[0])
    assert [d.code for d in found] == ["AMBIGUOUS_TERM"] and took < 10


@pytest.mark.parametrize("char", ["A", "1"])
def test_lint_performance_comparison_line(char):
    found, took = _timed(lambda: _lint(reqs=[_lreq("entro " + char * 200_000)], nfrs=[])[0])
    assert took < 10 and all(d.code == "NUMBER_WITHOUT_UNIT" for d in found)


def test_lint_performance_many_requirements():
    reqs = [_lreq("Esporta entro 5").replace("REQ-0001", f"REQ-{i:04d}") for i in range(1, 10_000)]
    nfrs = [_lnfr("entro 5").replace("NFR-0001", f"NFR-{i:04d}") for i in range(1, 10_000)]
    found, took = _timed(lambda: _lint(reqs=reqs, nfrs=nfrs)[0])
    assert len(found) == 19_998 and took < 10


def test_lint_fields_under_malformed_heading_not_attributed():
    bad = "### REQ-1 — x\n- **Descrizione:** veloce\n"
    other = "### Altro titolo\n- **Descrizione:** veloce\n"
    assert _lint(reqs=[_lreq(), bad, other], nfrs=[])[0] == []


def test_lint_fenced_scenari_skipped_and_one_numbers_finding():
    body = "```\nveloce entro 5\n```\n"
    assert _lint(reqs=[], nfrs=[], bodies={"Scenari": body})[0] == []
    found, _ = _lint(reqs=[], nfrs=[_lnfr("entro 5 e 7 e 9")])
    assert [d.code for d in found] == ["NUMBER_WITHOUT_UNIT"]
    found, _ = _lint(reqs=[], nfrs=[_lnfr("5, 7, 9")])
    assert len(found) == 1 and "5, 7, 9" in found[0].message
