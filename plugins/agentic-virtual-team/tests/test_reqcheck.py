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


COVERAGE = "skills/requirements-quality/scripts/req-coverage.py"
REFS = "skills/requirements-quality/scripts/req-refs.py"
BASE = ("prestazioni", "sicurezza", "disponibilità", "usabilità", "manutenibilità")


def _cnfr(category, rid="NFR-0001", state="approvato"):
    return (f"### {rid} — {category}\n- **Categoria:** {category}\n- **Misura:** 5 ms\n"
            f"- **Come si verifica:** test\n- **Stato:** {state}\n")


def _cov(categories, tags=(), state="approvato"):
    nfrs = [_cnfr(c, f"NFR-{i:04d}", state) for i, c in enumerate(categories, 1)]
    doc = requirements.parse_text(make_requirements(reqs=[], nfrs=nfrs), "r.md")
    return reqcheck.coverage(doc, list(tags))


def test_coverage_constants():
    assert reqcheck.BASE_CATEGORIES == BASE
    assert reqcheck.TAG_CATEGORIES["payments"] == ("sicurezza", "conformità", "disponibilità")
    assert set(reqcheck.TAG_CATEGORIES) == {"pii", "payments", "security", "hot_path", "ui", "porting"}


def test_coverage_base():
    extra, found = _cov(BASE)
    assert found == [] and extra["missing"] == [] and extra["covered"] == list(BASE)
    extra, found = _cov(BASE[:3] + BASE[4:])
    assert [(d.code, d.where) for d in found] == [("NFR_CATEGORY_MISSING", "usabilità")]
    assert extra["missing"] == ["usabilità"] and extra["required"] == list(BASE)


def test_coverage_tags():
    extra, found = _cov(BASE, tags=["pii"])
    assert [d.where for d in found] == ["privacy", "conformità"]
    assert extra["required"] == list(BASE) + ["privacy", "conformità"]
    assert _cov(BASE + ("Privacy", "conformità"), tags=["pii"])[1] == []
    # un NFR rimosso non copre
    nfrs = [_cnfr(c, f"NFR-{i:04d}") for i, c in enumerate(BASE, 1)]
    nfrs.append(_cnfr("privacy", "NFR-0009", state="rimosso"))
    doc = requirements.parse_text(make_requirements(reqs=[], nfrs=nfrs), "r.md")
    assert "privacy" in [d.where for d in reqcheck.coverage(doc, ["pii"])[1]]
    # le categorie in comune tra più tag non si ripetono
    required = _cov(BASE, tags=["payments", "security"])[0]["required"]
    assert len(required) == len(set(required))


def test_coverage_unknown_tag():
    with pytest.raises(AvtError) as exc:
        _cov(BASE, tags=["blockchain"])
    assert exc.value.code == "ARGS_INVALID"


def test_cli_coverage(project_root, run_script):
    rel = ".team-memory/progetto/requisiti/requisiti.md"
    nfrs = [_cnfr(c, f"NFR-{i:04d}") for i, c in enumerate(BASE, 1)]
    write_requirements(project_root, make_requirements(reqs=[], nfrs=nfrs))
    code, out = run_script(COVERAGE, "--root", str(project_root), rel)
    assert code == 0 and out["status"] == "pass" and out["missing"] == []
    code, out = run_script(COVERAGE, "--root", str(project_root), rel, "--tags", "pii,ui")
    assert code == 1
    assert [d["where"] for d in out["details"]] == ["privacy", "conformità", "accessibilità"]
    code, out = run_script(COVERAGE, "--root", str(project_root), rel, "--tags", "blockchain")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(COVERAGE, "--root", str(project_root), "manca.md")
    assert code == 1 and out["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"


def _refs(reqs=(), nfrs=(), bodies=None):
    text = make_requirements(reqs=list(reqs), nfrs=list(nfrs), bodies=bodies)
    return reqcheck.refs(requirements.parse_text(text, "r.md")), text


def _line(text, needle):
    return next(i for i, l in enumerate(text.split("\n"), 1) if needle in l)


def test_refs_ids():
    found, text = _refs(reqs=[_lreq("Come REQ-0099 e NFR-0042.")], nfrs=[])
    where = f"r.md:{_line(text, 'REQ-0099')}"
    assert [(d.code, d.where) for d in found] == [("UNDEFINED_ID", where)] * 2
    assert "REQ-0099" in found[0].message and "NFR-0042" in found[1].message
    removed = "### REQ-0001 — Vecchio\n- **Descrizione:** x\n- **Stato:** rimosso\n"
    cites = _lreq("Vedi REQ-0001.").replace("REQ-0001 — A", "REQ-0002 — A")
    assert _refs(reqs=[removed, cites], nfrs=[])[0] == []


def test_refs_ids_in_scenari_and_headings_not_counted():
    found, text = _refs(reqs=[_lreq()], nfrs=[],
                        bodies={"Scenari": "Usa REQ-0050.\n```\nREQ-0060\n```\n"})
    assert [d.where for d in found] == [f"r.md:{_line(text, 'Usa REQ-0050')}"]
    # un titolo malformato non è una citazione
    assert _refs(reqs=[_lreq(), "### REQ-9 — storto\n"], nfrs=[])[0] == []


def test_refs_terms():
    gloss = "- **Ordine:** richiesta.\n\n| Termine | Definizione |\n|---|---|\n| Cliente | chi compra |\n"
    ok = _lreq("Un *ordine* di un _cliente_.", "- **Attori:** **amministratore**\n")
    assert _refs(reqs=[ok], nfrs=[], bodies={"Glossario": gloss})[0] == []
    bad = _lreq("Emette una *fattura* per l'_Ordine  Speciale_.")
    found, text = _refs(reqs=[bad], nfrs=[], bodies={"Glossario": gloss})
    assert [d.code for d in found] == ["UNDEFINED_TERM", "UNDEFINED_TERM"]
    assert "fattura" in found[0].message
    assert found[0].where == f"r.md:{_line(text, 'fattura')}"
    # confronto senza maiuscole e con spazi compressi
    spaced = "- **ordine speciale:** x\n"
    assert _refs(reqs=[bad.replace("*fattura*", "*Ordine*")], nfrs=[],
                 bodies={"Glossario": gloss + spaced})[0] == []


def test_refs_terms_bold_labels_and_scenari():
    text_req = _lreq("**Attori:** nessuno, snake_case_word e 2*3*4.")
    assert _refs(reqs=[text_req], nfrs=[])[0] == []
    found, _ = _refs(reqs=[], nfrs=[], bodies={"Scenari": "Il *carrello* si svuota.\n"})
    assert [d.code for d in found] == ["UNDEFINED_TERM"]
    assert _refs(reqs=[], nfrs=[], bodies={"Scenari": "```\n*carrello*\n```\n"})[0] == []


def test_refs_terms_in_criteria_items():
    req = _lreq().replace("  - Criterio.", "  - Dato un *carrello* pieno.")
    found, text = _refs(reqs=[req], nfrs=[])
    assert [(d.code, d.where) for d in found] == [
        ("UNDEFINED_TERM", f"r.md:{_line(text, 'carrello')}")]


def test_cli_refs(project_root, run_script):
    rel = ".team-memory/progetto/requisiti/requisiti.md"
    write_requirements(project_root, make_requirements())
    code, out = run_script(REFS, "--root", str(project_root), rel)
    assert code == 0 and out["status"] == "pass"
    write_requirements(project_root, make_requirements(reqs=[_lreq("Vedi REQ-0099")]))
    code, out = run_script(REFS, "--root", str(project_root), rel)
    assert code == 1 and out["details"][0]["code"] == "UNDEFINED_ID"
    code, out = run_script(REFS, "--root", str(project_root), "manca.md")
    assert code == 1 and out["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"


@pytest.mark.parametrize("char", ["*", "_"])
def test_refs_performance_emphasis_line(char):
    for line in (char * 1_000_000, ("a " + char) * 300_000, (char + "a ") * 300_000):
        _, took = _timed(lambda: _refs(reqs=[_lreq(line)], nfrs=[])[0])
        assert took < 10


def test_refs_inline_code_and_spaced_delimiters_are_not_terms():
    for text in ("Accetta file `*.py` e `*.js`", "Calcola 2 * 3 * 4", "x _ y _ z",
                 "Vale a * b * c e a _ b _ c", "Usa `_privato_` e `*glob*`"):
        assert _refs(reqs=[_lreq(text)], nfrs=[])[0] == [], text
    found, _ = _refs(reqs=[_lreq("Il *carrello* e `*codice*` e _prezzo_")], nfrs=[])
    assert ["carrello" in d.message or "prezzo" in d.message for d in found] == [True, True]


def test_refs_id_in_inline_code_is_not_a_citation():
    assert _refs(reqs=[_lreq("Esempio: `REQ-0099` non citato")], nfrs=[])[0] == []
    assert len(_refs(reqs=[_lreq("Vedi REQ-0099 e `REQ-0098`")], nfrs=[])[0]) == 1


def test_refs_terms_only_in_descriptive_fields():
    extra = "- **Priorità:** *alta*\n- **Interfaccia:** _API_\n"
    assert _refs(reqs=[_lreq(extra=extra)], nfrs=[])[0] == []


def test_refs_removed_requirement_terms_not_checked():
    removed = ("### REQ-0001 — Vecchio\n- **Descrizione:** Un *fantasma*.\n- **Stato:** rimosso\n")
    assert _refs(reqs=[removed], nfrs=[])[0] == []


def test_coverage_comma_only_tags_means_no_tags():
    extra, found = _cov(BASE, tags=[""])
    assert found == [] and extra["required"] == list(BASE)


def test_cli_coverage_comma_tags(project_root, run_script):
    nfrs = [_cnfr(c, f"NFR-{i:04d}") for i, c in enumerate(BASE, 1)]
    write_requirements(project_root, make_requirements(reqs=[], nfrs=nfrs))
    code, out = run_script(COVERAGE, "--root", str(project_root),
                           ".team-memory/progetto/requisiti/requisiti.md", "--tags", ",")
    assert code == 0 and out["required"] == list(BASE)


PERF_LINES = {"spaced-stars": "* a " * 250_000, "spaced-underscores": "_ a " * 250_000,
              "backticks": "`" * 1_000_000, "open-backticks": "`a " * 300_000,
              "mixed": "*a _b " * 160_000}


@pytest.mark.parametrize("name", list(PERF_LINES))
def test_refs_performance_more_lines(name):
    _, took = _timed(lambda: _refs(reqs=[_lreq(PERF_LINES[name])], nfrs=[])[0])
    assert took < 10


DUP = "skills/requirements-quality/scripts/req-dup.py"
_TEN = "esportare ordini cliente file formato csv intervallo date amministratore sistema"
_REL = ".team-memory/progetto/requisiti/requisiti.md"


def _dreq(rid, text=_TEN, title="Esportazione ordini", state="approvato"):
    return (f"### {rid} — {title}\n- **Descrizione:** {text}\n- **Criteri di accettazione:**\n"
            f"  - Criterio uno.\n- **Stato:** {state}\n")


def _dnfr(rid, measure="tempo risposta elenco ordini 300 ms", state="approvato"):
    return (f"### {rid} — Tempo ordini\n- **Categoria:** prestazioni\n- **Misura:** {measure}\n"
            f"- **Come si verifica:** test\n- **Stato:** {state}\n")


def _dup(reqs=(), nfrs=(), threshold=0.8):
    doc = requirements.parse_text(make_requirements(reqs=list(reqs), nfrs=list(nfrs)), "r.md")
    return reqcheck.duplicates(doc, threshold)


def test_dup_pair():
    other = _TEN.replace("sistema", "portale")
    found = _dup(reqs=[_dreq("REQ-0001"), _dreq("REQ-0002", other), _dreq("REQ-0003", "altro")])
    assert [(d.code, d.where) for d in found] == [("NEAR_DUPLICATE", "REQ-0001,REQ-0002")]
    assert "0.8" in found[0].message
    # REQ e NFR simili non si confrontano
    assert _dup(reqs=[_dreq("REQ-0001", title="Tempo ordini", text="tempo risposta elenco ordini 300 ms")],
                nfrs=[_dnfr("NFR-0001")], threshold=0.5) == []
    # un REQ rimosso non si confronta
    assert _dup(reqs=[_dreq("REQ-0001"), _dreq("REQ-0002", state="rimosso")]) == []
    # due NFR simili si confrontano
    found = _dup(nfrs=[_dnfr("NFR-0001"), _dnfr("NFR-0002")])
    assert [d.where for d in found] == ["NFR-0001,NFR-0002"]


def test_dup_threshold_validation():
    for bad in (0, 1.5, -0.1, float("nan")):
        with pytest.raises(AvtError) as exc:
            _dup(threshold=bad)
        assert exc.value.code == "ARGS_INVALID"
    assert _dup(reqs=[_dreq("REQ-0001"), _dreq("REQ-0002")], threshold=1) != []


def test_dup_matches_brute_force():
    import itertools
    import random
    rng = random.Random(7)
    vocab = [f"parola{chr(97 + i)}{chr(97 + j)}" for i in range(6) for j in range(6)]
    reqs = [_dreq(f"REQ-{n:04d}", " ".join(rng.sample(vocab, rng.randint(1, 14))), title="Titolo")
            for n in range(1, 120)]
    doc = requirements.parse_text(make_requirements(reqs=reqs, nfrs=[]), "r.md")
    sets = [reqcheck._dup_words(r) for r in doc.requirements]
    for threshold in (0.3, 0.5, 0.8, 1):
        expected = [f"{a.id},{b.id}" for (a, x), (b, y) in itertools.combinations(
            list(zip(doc.requirements, sets)), 2) if x and y
            and len(x & y) / len(x | y) >= threshold]
        assert expected or threshold == 1
        reqs = [r for r in doc.requirements]
        found = sorted(reqcheck._similar_pairs(sets, threshold))
        assert [f"{reqs[i].id},{reqs[j].id}" for i, j, _ in found] == expected


def test_dup_performance_many_distinct_requirements():
    import random
    vocab = [chr(97 + a) + chr(97 + b) + chr(97 + c) + chr(97 + d)
             for a in range(5) for b in range(5) for c in range(5) for d in range(4)]
    rng = random.Random(1)
    reqs = [_dreq(f"REQ-{n:04d}", " ".join(rng.sample(vocab, 12)), title="Titolo")
            for n in range(1, 3001)]
    found, took = _timed(lambda: _dup(reqs=reqs))
    assert found == [] and took < 10


def test_dup_performance_shared_vocabulary():
    # otto parole comuni a tutti più una coda diversa: pochi falsi candidati, nessun O(n^2) di confronti
    common = " ".join(f"comune{chr(97 + i)}" for i in range(8))
    reqs = [_dreq(f"REQ-{n:04d}", f"{common} unico{chr(97 + n % 26)}{chr(97 + n // 26 % 26)}"
                  f"{chr(97 + n // 676)}", title="Titolo") for n in range(1, 3001)]
    found, took = _timed(lambda: _dup(reqs=reqs, threshold=0.95))
    assert found == [] and took < 10


def test_cli_dup(project_root, run_script):
    write_requirements(project_root, make_requirements(
        reqs=[_dreq("REQ-0001"), _dreq("REQ-0002", _TEN.replace("sistema", "portale"))], nfrs=[]))
    code, out = run_script(DUP, "--root", str(project_root), _REL)
    assert code == 1 and out["status"] == "fail" and out["threshold"] == 0.8
    assert [d["where"] for d in out["details"]] == ["REQ-0001,REQ-0002"]
    code, out = run_script(DUP, "--root", str(project_root), _REL, "--threshold", "0.99")
    assert code == 0 and out["status"] == "pass"
    for bad in ("0", "1.5", "abc"):
        code, out = run_script(DUP, "--root", str(project_root), _REL, "--threshold", bad)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID", bad
    code, out = run_script(DUP, "--root", str(project_root), "manca.md")
    assert code == 1 and out["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"


def test_dup_default_from_parameters(project_root, run_script):
    def pair(first, second):
        write_requirements(project_root, make_requirements(
            reqs=[_dreq("REQ-0001", first, title="T"), _dreq("REQ-0002", second, title="T")],
            nfrs=[]))
        return run_script(DUP, "--root", str(project_root), _REL)

    base = [f"base{chr(97 + i)}" for i in range(15)]
    # con "criterio" e "uno" dei criteri: 17 parole in comune su 20 = 0.85
    code, out = pair(" ".join(base + ["alfa"]), " ".join(base + ["beta", "gamma"]))
    assert code == 1 and out["threshold"] == 0.8 and "0.85" in out["details"][0]["message"]
    # 15 in comune su 20 = 0.75
    code, out = pair(" ".join(base[:13] + ["alfa"]), " ".join(base[:13] + ["beta", "gamma", "delta", "epsilon"]))
    assert code == 0, out
    cal = area_path(project_root, "calibrazione", create=True)
    (cal / "parametri.yaml").write_text(
        "profiles:\n  cloud:\n    requirements.duplicate_threshold:\n      value: 0.7\n",
        encoding="utf-8")
    code, out = pair(" ".join(base[:13] + ["alfa"]), " ".join(base[:13] + ["beta", "gamma", "delta", "epsilon"]))
    assert code == 1 and out["threshold"] == 0.7


def test_dup_output_capped():
    reqs = [_dreq(f"REQ-{n:04d}") for n in range(1, 201)]
    doc = requirements.parse_text(make_requirements(reqs=reqs, nfrs=[]), "r.md")
    (found, total), took = _timed(lambda: reqcheck.duplicate_pairs(doc, 0.8))
    assert total == 19900 and len(found) == 101 and took < 5
    assert [d.where for d in found[:3]] == ["REQ-0001,REQ-0002", "REQ-0001,REQ-0003", "REQ-0001,REQ-0004"]
    assert found[99].where == "REQ-0001,REQ-0101"
    assert found[100].code == "NEAR_DUPLICATE" and "altre 19800 coppie omesse" in found[100].message
    assert reqcheck.duplicates(doc, 0.8) == found


def test_cli_dup_capped(project_root, run_script):
    reqs = [_dreq(f"REQ-{n:04d}") for n in range(1, 201)]
    write_requirements(project_root, make_requirements(reqs=reqs, nfrs=[]))
    code, out = run_script(DUP, "--root", str(project_root), _REL)
    assert code == 1 and out["status"] == "fail" and out["pairs_total"] == 19900
    assert len(out["details"]) == 101 and "19900" in out["summary"]


# ---- revisione finale ----

def test_dup_repeated_id_is_compared_once():
    reqs = [_dreq("REQ-0001")] * 50_000
    found, took = _timed(lambda: _dup(reqs=reqs))
    assert found == [] and took < 5


def test_dup_invalid_parameter_is_a_configuration_error(project_root, run_script):
    write_requirements(project_root, make_requirements(reqs=[_dreq("REQ-0001")], nfrs=[]))
    cal = area_path(project_root, "calibrazione", create=True)
    for bad in ("2", "0", "-0.5", ".nan", "1" + "0" * 400):  # tipo sbagliato: CONFIG_INVALID
        (cal / "parametri.yaml").write_text(
            "profiles:\n  cloud:\n    requirements.duplicate_threshold:\n"
            f"      value: {bad}\n", encoding="utf-8")
        code, out = run_script(DUP, "--root", str(project_root), _REL)
        assert code == 2 and out["status"] == "error", bad
        assert out["details"][0]["code"] == "PARAMETER_INVALID"
    code, out = run_script(DUP, "--root", str(project_root), _REL, "--threshold", "2")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_resolve_version_long_number_is_a_path(project_root):
    arg = "9" * 5000
    assert reqcheck.resolve_version(project_root, arg) == arg
    assert reqcheck.resolve_version(project_root, "123456789").endswith("v123456789.md")


def test_cli_doc_details_are_capped(project_root, run_script):
    rel = ".team-memory/progetto/requisiti/requisiti.md"
    reqs = [f"### REQ-{i:04d} — R\n- **Stato:** bozza\n" for i in range(1, 5001)]
    write_requirements(project_root, make_requirements(reqs=reqs, nfrs=[]))
    code, out = run_script(DOC, "--root", str(project_root), "validate", rel)
    assert code == 1 and len(out["details"]) == 1001 and out["summary"].startswith("5000 ")
    assert out["details"][-1]["code"] == "DETAILS_TRUNCATED"
    assert "su 5000" in out["details"][-1]["message"]
