"""`domain-check.py`: formato fisso del modello, chiavi, relazioni, glossario, invarianti."""
import re
import time

import pytest

from avt import domainmodel
from avt.errors import AvtError
from conftest import PLUGIN_ROOT

SCRIPT = "skills/domain-modeling/scripts/domain-check.py"
EXAMPLE = (PLUGIN_ROOT / "skills/domain-modeling/references/esempio-modello.md").read_text(encoding="utf-8")
GLOSSARY = """# Requisiti

## Requisiti funzionali

### REQ-0001 — Clienti
- **Stato:** approvato

### REQ-0002 — Ordini
- **Stato:** approvato

### REQ-0003 — Vecchio
- **Stato:** rimosso

## Glossario

- **Cliente:** chi compra
- **Ordine:** richiesta di acquisto
- **Riga d'ordine:** un prodotto con la quantità
- **Importo:** somma con valuta
"""


def _check(root, model=EXAMPLE, glossary=GLOSSARY):
    (root / "modello.md").write_text(model, encoding="utf-8")
    (root / "requisiti.md").write_text(glossary, encoding="utf-8")
    return domainmodel.check(root, "modello.md", "requisiti.md")


def _errors(result):
    return [(d.code, int(d.where.rsplit(":", 1)[1])) for d in result[2] if d.severity == "error"]


def _line(text, needle):
    return next(n for n, line in enumerate(text.split("\n"), 1) if needle in line)


def _change(old, new):
    assert EXAMPLE.count(old) >= 1, old
    return EXAMPLE.replace(old, new, 1)


def test_the_example_of_the_skill_passes(project_root):
    status, extra, details = _check(project_root)
    assert (status, details) == ("pass", [])
    assert extra == {"entities": 3, "value_objects": 1, "aggregates": 2, "invariants": 3,
                     "relations": 2, "contexts": 0}


@pytest.mark.parametrize("old,new,code,at", [
    ("uuid id PK\n        text email", "uuid id\n        text email", "ENTITY_WITHOUT_KEY", "CLIENTE {"),
    ("CLIENTE ||--o{ ORDINE", "CLIENTE ||--o{ FATTURA", "RELATION_UNDEFINED_TARGET", "FATTURA"),
    ("CLIENTE ||--o{ ORDINE", "Cliente ||--o{ ORDINE", "RELATION_UNDEFINED_TARGET", "Cliente ||"),
    ("||--o{", "--", "CARDINALITY_MISSING", "CLIENTE -- ORDINE"),
    ("||--o{", "||--", "CARDINALITY_MISSING", "CLIENTE ||-- ORDINE"),
    ("||--o{", "..o{", "CARDINALITY_MISSING", "CLIENTE ..o{"),
    ("| CLIENTE | Cliente |", "| CLIENTE | Acquirente |", "TERM_NOT_IN_GLOSSARY", "Acquirente"),
    ("| CLIENTE | Cliente |", "| CLIENTE | cliente |", "TERM_NOT_IN_GLOSSARY", "| cliente |"),
    ("| Importo | Importo |", "| Importo | Denaro |", "TERM_NOT_IN_GLOSSARY", "Denaro"),
    ("| Cliente | REQ-0001 |", "| Cliente | - |", "INVARIANT_WITHOUT_REQUIREMENT", "INV-03"),
    ("| Cliente | REQ-0001 |", "| Cliente | REQ-0009 |", "UNDEFINED_ID", "INV-03"),
    ("| Cliente | REQ-0001 |", "| Cliente | REQ-0003 |", "UNDEFINED_ID", "INV-03"),
    ("| Cliente | REQ-0001 |", "| Cliente | REQ-1 |", "PARSE_ERROR", "INV-03"),
    ("| INV-02 |", "| INV-01 |", "ELEMENT_DUPLICATE", "maggiore di zero"),
    ("| ORDINE | Ordine | Ordine |", "| ORDINE | Ordine | Vendita |", "ELEMENT_UNDEFINED", "Vendita"),
    ("| Ordine | ORDINE | Il", "| Ordine | CARRELLO | Il", "ELEMENT_UNDEFINED", "CARRELLO"),
    ("| Ordine | ORDINE | Il", "| Ordine | CLIENTE | Il", "PARSE_ERROR", "| Ordine | CLIENTE"),
    ("ORDINE, RIGA_ORDINE |", "ORDINE, Riga |", "ELEMENT_UNDEFINED", "ORDINE, Riga"),
    ("## Aggregati", "## aggregati", "PARSE_ERROR", "## aggregati"),
    ("| Entità | Termine | Aggregato |", "| Entità | Aggregato | Termine |", "PARSE_ERROR", "| Entità | Agg"),
    ("| Cliente | Cliente | Chi", "| Cliente | Chi", "PARSE_ERROR", "| CLIENTE | Cliente | Chi"),
    ("text nome", "text nome !", "PARSE_ERROR", "text nome !"),
    ("numero PK", "numero pk", "PARSE_ERROR", "numero pk"),
    ("prodotto\n", "numero\n", "ELEMENT_DUPLICATE", "text numero"),
    (' : "effettua"', "", "PARSE_ERROR", "CLIENTE ||--o{ ORDINE"),
])
def test_errors_have_code_and_line(project_root, old, new, code, at):
    model = _change(old, new)
    result = _check(project_root, model)
    assert result[0] == "fail"
    assert (code, _line(model, at)) in _errors(result)


def test_entity_only_in_the_table_or_only_in_the_diagram(project_root):
    model = _change("    CLIENTE {", "    MAGAZZINO {\n        int id PK\n    }\n    CLIENTE {")
    assert _errors(_check(project_root, model)) == [("ELEMENT_UNDEFINED", _line(model, "MAGAZZINO"))]
    model = _change("| RIGA_ORDINE | Riga", "| SCONTO | Ordine | Ordine | x |\n| RIGA_ORDINE | Riga")
    assert _errors(_check(project_root, model)) == [("ELEMENT_UNDEFINED", _line(model, "SCONTO"))]


def test_contexts_need_a_reason_in_the_requirements(project_root):
    section = ("## Contesti delimitati\n\n| Contesto | Aggregati | Motivo |\n|---|---|---|\n"
               "| Vendite | Ordine | {} |\n| Anagrafica | Cliente | Gruppi diversi, REQ-0001 |\n\n## Invarianti")
    good = _change("## Invarianti", section.format("Regole proprie, REQ-0002"))
    result = _check(project_root, good)
    assert result[0] == "pass" and result[1]["contexts"] == 2
    bad = _change("## Invarianti", section.format("Più ordinato"))
    assert _errors(_check(project_root, bad)) == [("PARSE_ERROR", _line(bad, "Più ordinato"))]
    ghost = good.replace("proprie, REQ-0002", "proprie, REQ-9999")
    assert _errors(_check(project_root, ghost)) == [("UNDEFINED_ID", _line(ghost, "REQ-9999"))]
    partial = good.replace("| Anagrafica | Cliente |", "| Anagrafica | Ordine |")
    assert {c for c, _ in _errors(_check(project_root, partial))} == {"PARSE_ERROR", "ELEMENT_DUPLICATE"}


@pytest.mark.parametrize("cut", ["## Diagramma ER", "## Entità", "## Aggregati", "## Invarianti"])
def test_missing_section(project_root, cut):
    start = EXAMPLE.index(cut)
    end = EXAMPLE.find("\n## ", start)
    result = _check(project_root, EXAMPLE[:start] + EXAMPLE[end + 1:])
    assert result[0] == "fail" and ("PARSE_ERROR", 1) in _errors(result)


@pytest.mark.parametrize("model", ["", "testo\n", "## Entità\n", "```\n" + EXAMPLE, "<!--" + EXAMPLE])
def test_empty_or_hidden_model_is_never_a_pass(project_root, model):
    assert _check(project_root, model)[0] == "fail"


def test_a_table_split_by_a_blank_line_is_an_error(project_root):
    model = _change("| RIGA_ORDINE | Riga", "\n| RIGA_ORDINE | Riga")
    assert ("PARSE_ERROR", _line(model, "| RIGA_ORDINE | Riga")) in _errors(_check(project_root, model))


def test_type_with_a_comma_explains_what_to_write(project_root):
    model = _change("bigint totale_centesimi", "numeric(12,2) totale")
    result = _check(project_root, model)
    assert _errors(result) == [("PARSE_ERROR", _line(model, "numeric(12,2)"))]
    assert "virgola" in result[2][0].message


def test_glossary_missing_or_empty(project_root):
    with pytest.raises(AvtError) as exc:
        _check(project_root, glossary="# Solo un titolo\n")
    assert (exc.value.code, exc.value.status) == ("INPUT_INVALID", "fail")


def test_glossary_file_without_requirements_warns_about_ids(project_root):
    only = GLOSSARY[GLOSSARY.index("## Glossario"):]
    status, _, details = _check(project_root, glossary=only)
    assert status == "pass"
    assert [(d.code, d.severity) for d in details] == [("UNDEFINED_ID", "warning")]


def test_huge_model_is_linear(project_root):
    rows = "".join(f"| E{i} | Ordine | Ordine | x |\n" for i in range(20_000))
    blocks = "".join(f"    E{i} {{\n        int id PK\n    }}\n" for i in range(20_000))
    model = _change("| RIGA_ORDINE | Riga", rows + "| RIGA_ORDINE | Riga").replace("    CLIENTE {", blocks + "    CLIENTE {")
    start = time.perf_counter()
    assert _check(project_root, model)[0] == "pass"
    assert time.perf_counter() - start < 10


def test_cli(project_root, run_script):
    _check(project_root)
    args = ["--root", str(project_root), "--glossary", "requisiti.md", "--model"]
    code, data = run_script(SCRIPT, *args, "modello.md")
    assert (code, data["status"], data["entities"]) == (0, "pass", 3)
    code, data = run_script(SCRIPT, *args, "assente.md")
    assert (code, data["details"][0]["code"]) == (1, "MODEL_NOT_FOUND")
    code, data = run_script(SCRIPT, *args, "../fuori.md")
    assert (code, data["details"][0]["code"]) == (1, "INPUT_OUTSIDE_ROOT")


def test_the_skill_quotes_the_columns_of_the_checker():
    skill = (PLUGIN_ROOT / "skills/domain-modeling/SKILL.md").read_text(encoding="utf-8")
    for name, spec in domainmodel.SECTIONS.items():
        assert re.search(rf"`{re.escape(name)}`", skill), name
        if spec.columns:
            assert " \\| ".join(spec.columns) in skill, name
