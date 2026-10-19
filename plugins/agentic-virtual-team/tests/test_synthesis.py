import pytest

import docfactory
from avt import ingest

CITE = "skills/document-synthesis/scripts/cite-check.py"
NUMBERS = "skills/document-synthesis/scripts/numbers-check.py"
CONTRADICTIONS = "skills/document-synthesis/scripts/contradiction-candidates.py"


@pytest.fixture
def base(project_root, tmp_path):
    """SRC-0001 (md, par1..par2) e SRC-0002 (xlsx, foglio Costi)."""
    inbox = tmp_path / "input"
    inbox.mkdir()
    doc = inbox / "a.md"
    doc.write_text("Il sistema ha un solo ambiente.\n\nUtenti contemporanei: 50\n", encoding="utf-8")
    xlsx = docfactory.make_xlsx(inbox / "b.xlsx", {"Costi": [
        ["Voce", "Importo"], ["Budget", "1.250,50"], ["Altro", 99.5], ["Totale", 4000]]})
    ingest.ingest_paths(project_root, [doc, xlsx], None)
    return project_root


def _pack(root, text, name="pacchetto.md"):
    path = root / name
    path.write_text(text, encoding="utf-8")
    return name


def _run(run_script, script, root, *args):
    return run_script(script, "--root", str(root), *args)


def _codes(out):
    return [d["code"] for d in out["details"]]


def test_cite_ok(base, run_script):
    pack = _pack(base, "---\nauthor: x\n---\n# Pacchetto\n\n"
                       "- Il budget è di 1.250,50 euro [S:SRC-0002 Costi!B2]\n\n"
                       "## Domande aperte\n\nChi approva il budget?\n")
    code, out = _run(run_script, CITE, base, pack)
    assert code == 0 and out["status"] == "pass", out
    code, out = _run(run_script, NUMBERS, base, pack)
    assert code == 0 and out["status"] == "pass", out


def test_claim_without_citation(base, run_script):
    pack = _pack(base, "# P\n\n- Con citazione [S:SRC-0001 par1]\n- Senza citazione\n")
    code, out = _run(run_script, CITE, base, pack)
    assert code == 1
    assert _codes(out) == ["CLAIM_WITHOUT_CITATION"]
    assert out["details"][0]["where"].endswith(":4")


def test_claim_where_counts_frontmatter(base, run_script):
    pack = _pack(base, "---\nauthor: x\n---\nSenza citazione\n")
    code, out = _run(run_script, CITE, base, pack)
    assert out["details"][0]["where"].endswith(":4")


def test_citation_not_found(base, run_script):
    pack = _pack(base, "- A [S:SRC-0009 p.1]\n- B [S:SRC-0001 par99]\n- C [S: SRC-0001, p.1]\n")
    code, out = _run(run_script, CITE, base, pack)
    assert code == 1
    assert _codes(out) == ["CITATION_NOT_FOUND"] * 3


def test_citation_variants(base, run_script):
    pack = _pack(base, "- A [S:SRC-0001 par 1]\n- B [S:SRC-0001 par1; SRC-0002 Costi!B2]\n")
    code, out = _run(run_script, CITE, base, pack)
    assert code == 0 and out["details"] == [], out


def test_citation_superseded_is_warning(base, run_script):
    from avt.paths import area_path
    src = area_path(base, "fonti") / "SRC-0001.md"
    src.write_text(src.read_text(encoding="utf-8").replace("status: active", "status: superseded"),
                   encoding="utf-8")
    pack = _pack(base, "- A [S:SRC-0001 par1]\n")
    code, out = _run(run_script, CITE, base, pack)
    assert code == 0 and out["status"] == "pass"
    assert _codes(out) == ["CITATION_SUPERSEDED"] and out["details"][0]["severity"] == "warning"


def test_claims_exclusions():
    from avt import synthesis
    body = ("# Titolo\n\nRiga uno\n| a | b |\n|---|---|\n```\ncodice\n```\n"
            "## Domande aperte\nDomanda?\n### Sotto\nAltra?\n## Altro\nRiga due\n")
    assert [text for _, text in synthesis.claims(body)] == ["Riga uno", "| a | b |", "Riga due"]
    assert synthesis.claims(body)[0][0] == 3


def test_numbers(base, run_script):
    ok = _pack(base, "- Budget 1250.50 [S:SRC-0002 Costi!B2]\n"
                     "- REQ-0012 vale per SRC-0002: 1.250,50 [S:SRC-0002 Costi!B2]\n", "ok.md")
    code, out = _run(run_script, NUMBERS, base, ok)
    assert code == 0, out
    bad = _pack(base, "- Budget 1.300,00 [S:SRC-0002 Costi!B2]\n", "bad.md")
    code, out = _run(run_script, NUMBERS, base, bad)
    assert code == 1 and _codes(out) == ["NUMBER_NOT_IN_SOURCE"]
    mismatch = _pack(base, "- Budget 4000 [S:SRC-0002 Costi!B2]\n", "mismatch.md")
    code, out = _run(run_script, NUMBERS, base, mismatch)
    assert code == 1 and _codes(out) == ["NUMBER_MISMATCH"]


def test_numbers_function():
    from avt import synthesis
    assert synthesis.numbers("REQ-0012 e SRC-0002 [S:SRC-0001 p.12] 1.250,50 euro, 7 voci, 45%") == \
        ["1.250,50", "45%"]
    assert synthesis.digits("1.250,50") == synthesis.digits("1250.50") == "125050"


def test_contradictions(project_root, tmp_path, run_script):
    inbox = tmp_path / "input"
    inbox.mkdir()
    first = inbox / "a.md"
    first.write_text("Utenti contemporanei: 50\n", encoding="utf-8")
    second = inbox / "b.md"
    second.write_text("Altro testo.\n", encoding="utf-8")
    third = inbox / "c.md"
    third.write_text("| Chiave | Valore |\n|---|---|\n| Utenti contemporanei | 200 |\n", encoding="utf-8")
    ingest.ingest_paths(project_root, [first, second, third], None)
    code, out = _run(run_script, CONTRADICTIONS, project_root, "--sources", "SRC-0001,SRC-0003")
    assert code == 0 and out["status"] == "pass"
    [cand] = out["candidates"]
    assert cand["key"] == "utenti contemporanei"
    assert [(v["value"], v["source"]) for v in cand["values"]] == [("50", "SRC-0001"), ("200", "SRC-0003")]
    other = inbox / "d.md"
    other.write_text("Utenti contemporanei: 50.\nAltro.\n", encoding="utf-8")
    ingest.ingest_paths(project_root, [other], None)
    code, out = _run(run_script, CONTRADICTIONS, project_root, "--sources", "SRC-0001,SRC-0004")
    assert code == 0 and out["candidates"] == [], out


def test_cli_errors(base, run_script):
    for script in (CITE, NUMBERS):
        code, out = _run(run_script, script, base, "manca.md")
        assert code == 1 and out["details"][0]["code"] == "PACK_NOT_FOUND"
    code, out = _run(run_script, CONTRADICTIONS, base, "--sources", "SRC-0099")
    assert code == 1 and out["details"][0]["code"] == "SOURCE_NOT_FOUND"


def test_numbers_unverified(base, run_script):
    for name, line in (("u1.md", "- Budget 1.300,00 [S:SRC-0002 Costi!B99]\n"),
                       ("u2.md", "- Budget 9.999,00\n"),
                       ("u3.md", "- Budget 1.250,50 [S:SRC-0009 p.1]\n")):
        pack = _pack(base, line, name)
        code, out = _run(run_script, NUMBERS, base, pack)
        assert code == 1 and _codes(out) == ["NUMBER_UNVERIFIED"], out
    pack = _pack(base, "- Budget 1.250,50 [S:SRC-0009 p.1; SRC-0002 Costi!B2]\n", "u4.md")
    code, out = _run(run_script, NUMBERS, base, pack)
    assert code == 0 and out["details"] == [], out
