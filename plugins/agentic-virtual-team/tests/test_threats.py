"""`threat-coverage.py check`: STRIDE per elemento, LINDDUN sui dati personali, rischi accettati."""
import time

import pytest

from avt import approvals, threats
from conftest import PLUGIN_ROOT

LINE = "accept risk: M-06 4f99a4448b958bdf43e0a5a9cdd0b59d"
SCRIPT = "skills/threat-modeling/scripts/threat-coverage.py"
EXAMPLE = (PLUGIN_ROOT / "skills/threat-modeling/references/esempio-modello-minacce.md").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def accepted(project_root):
    """L'approvazione APR-0001 citata dall'esempio, con il sì dell'utente."""
    _approval(project_root, "approve")


def _approval(root, answer, kind="action", line=LINE):
    (root / "domanda.md").write_text(
        f"---\nquestion: |\n  Accetti che resti questo rischio?\n  {line}\noptions:\n"
        "- {id: approve, label: Sì, consequences: resta}\n- {id: altro, label: Altro, consequences: si riparla}\n"
        "- {id: reject, label: No, consequences: si corregge}\nrecommendation: approve\n---\n", encoding="utf-8")
    apr = approvals.create(root, "architettura", "action", root / "domanda.md")
    path = root / f".team-memory/stato/approvazioni/{apr}.md"  # `create` rifiuta la riga in un'`approval`
    path.write_text(path.read_text("utf-8").replace("kind: action", f"kind: {kind}"), encoding="utf-8")
    if answer:
        approvals.record(root, apr, answer)
    return apr


def _check(root, model=EXAMPLE):
    (root / "m.md").write_text(model, encoding="utf-8")
    return threats.check(root, "m.md")


def _errors(result):
    return [(d.code, int(d.where.rsplit(":", 1)[1])) for d in result[2] if d.severity == "error"]


def _line(text, needle):
    return next(n for n, line in enumerate(text.split("\n"), 1) if needle in line)


def _change(old, new):
    assert old in EXAMPLE, old
    return EXAMPLE.replace(old, new, 1)


def test_the_example_of_the_skill_passes(project_root):
    status, extra, details = _check(project_root)
    assert (status, details) == ("pass", [])
    assert extra == {"elements": 3, "flows": 2, "boundary_flows": ["F-01"], "threats": 7,
                     "accepted": ["M-06"], "pending_acceptance": [], "acceptance_lines": [LINE]}


SF01 = next(line for line in EXAMPLE.split("\n") if line.startswith("| F-01 | n/a: vedi M-01"))
LF01 = next(line for line in EXAMPLE.split("\n") if line.startswith("| F-01 | n/a: un identificativo"))


@pytest.mark.parametrize("old,new,code,at", [
    (SF01 + "\n", "", "ELEMENT_NOT_ASSESSED", "| F-01 | E-01"),
    (LF01 + "\n", "", "ELEMENT_NOT_ASSESSED", "| F-01 | E-01"),
    ("| E-01 | M-01 |", "| E-01 | |", "CATEGORY_MISSING", "| E-01 | |"),
    ("| E-01 | M-01 |", "| E-01 | n/a |", "CATEGORY_MISSING", "| E-01 | n/a |"),
    ("| E-01 | M-01 |", "| E-01 | n/a: - |", "CATEGORY_MISSING", "| E-01 | n/a: - |"),
    ("| E-01 | M-01 |", "| E-01 | da vedere |", "CATEGORY_MISSING", "da vedere"),
    ("| E-01 | M-01 |", "| E-01 | vedi sopra |", "PARSE_ERROR", "vedi sopra"),
    ("| E-01 | M-01 |", "| E-01 | n/a: da valutare |", "CATEGORY_MISSING", "da valutare"),
    ("| E-01 | M-01 |", "| E-01 | n/a: non applicabile |", "CATEGORY_MISSING", "non applicabile"),
    ("| Secondo fattore e blocco progressivo dei tentativi |", "| Da decidere |", "THREAT_WITHOUT_MITIGATION", "Da decidere"),
    ("| Titolare del prodotto |", "| ThreatModeling |", "ACCEPTED_RISK_WITHOUT_OWNER", "| M-06 | Il messaggio"),
    ("| Titolare del prodotto |", "| `threat-modeling` |", "ACCEPTED_RISK_WITHOUT_OWNER", "| M-06 | Il messaggio"),
    ("| Titolare del prodotto |", "| da nominare |", "ACCEPTED_RISK_WITHOUT_OWNER", "| M-06 | Il messaggio"),
    ("| APR-0001 |", "| APR-0999 |", "APPROVAL_NOT_FOUND", "APR-0999"),
    ("E-02 | API ordini | processo | Rete applicativa | sì |", "E-02 | API ordini | processo | Rete applicativa | no |", "PARSE_ERROR", "| F-01 | E-01"),
    ("flowchart LR", "ciao", "PARSE_ERROR", "ciao"),
    ("flowchart LR", "flowchart LR\n    E02 --> CACHE[(Redis)]", "PARSE_ERROR", "Redis"),
    ("flowchart LR", "flowchart LR\n    CACHE[(Redis)]", "PARSE_ERROR", "Redis"),
    ("E02 -->|F-02| E03", "E02 -->|F-02| E03\n    E03 -->|copia| E01", "PARSE_ERROR", "copia"),
    ("E02 -->|F-02| E03", "E03 -->|F-02| E02", "PARSE_ERROR", "E03 -->"),
    ("E02 -->|F-02| E03", "E02 -->|F-02| E09", "ELEMENT_UNDEFINED", "E09"),
    ("E02 -->|F-02| E03", "E02 -->|F-02| E03\n    E02 -->|F-02| E03", "ELEMENT_DUPLICATE", "| F-02 | E-02 | E-03"),
    ("E02 -->|F-02| E03", "%% E02 -->|F-02| E03", "ELEMENT_UNDEFINED", "| F-02 | E-02 | E-03"),
    ("    end\n    E01", "    E01", "PARSE_ERROR", "E02 -->|F-02|"),
    ("| E-01 | M-01 |", "| E-01 | M-99 |", "ELEMENT_UNDEFINED", "M-99"),
    ("| E-01 | M-01 |", "| E-01 | M-05 |", "PARSE_ERROR", "| E-01 | M-05 |"),
    ("| Secondo fattore e blocco progressivo dei tentativi |", "| - |", "THREAT_WITHOUT_MITIGATION", "| M-01 | E-01 | S |"),
    ("| Secondo fattore e blocco progressivo dei tentativi |", "| TBD |", "THREAT_WITHOUT_MITIGATION", "| M-01 | E-01 | S |"),
    ("| Prova automatica di 6 accessi falliti |", "| |", "PARSE_ERROR", "| M-01 | E-01 | S |"),
    ("| Titolare del prodotto |", "| |", "ACCEPTED_RISK_WITHOUT_OWNER", "| M-06 | Il messaggio"),
    ("| rischio accettato |", "| Rischio accettato |", "PARSE_ERROR", "| Rischio accettato |"),
    ("| M-06 | Il messaggio", "| M-05 | Il messaggio", "ACCEPTED_RISK_WITHOUT_OWNER", "rischio accettato"),
    ("| APR-0001 |", "| ok |", "PARSE_ERROR", "| ok |"),
    ("| S | Accesso", "| s | Accesso", "PARSE_ERROR", "| s | Accesso"),
    ("| 4 | 4 | Secondo", "| 6 | 4 | Secondo", "PARSE_ERROR", "| 6 | 4 |"),
    ("| E-02 | API ordini | processo |", "| E-02 | API ordini | Processo |", "PARSE_ERROR", "| Processo |"),
    ("| Rete applicativa | sì |\n| E-03", "| Rete applicativa | forse |\n| E-03", "PARSE_ERROR", "forse"),
    ("| F-02 | E-02 | E-03 |", "| F-02 | E-02 | E-09 |", "ELEMENT_UNDEFINED", "E-09"),
    ("| E-03 | Database ordini |", "| E-02 | Database ordini |", "ELEMENT_DUPLICATE", "| E-02 | Database"),
    ("| Elemento | S | T | R | I | D | E |", "| Elemento | S | T | R | I | D |", "PARSE_ERROR", "| Elemento | S |"),
    ("[E-02 API ordini]", "[API ordini]", "PARSE_ERROR", "[API ordini]"),
    ("[E-02 API ordini]", "[E-08 API ordini]", "ELEMENT_UNDEFINED", "E-08"),
    ("## Flussi", "## Flusso", "PARSE_ERROR", "## Flusso"),
    ("## Valutazione STRIDE", "## Valutazione stride", "PARSE_ERROR", "stride"),
])
def test_errors_have_code_and_line(project_root, old, new, code, at):
    model = _change(old, new)
    result = _check(project_root, model)
    assert result[0] == "fail"
    assert (code, _line(model, at)) in _errors(result)


def test_threat_that_no_cell_cites(project_root):
    model = _change("| E-01 | M-01 |", "| E-01 | n/a: secondo fattore |")
    assert _errors(_check(project_root, model)) == [("PARSE_ERROR", _line(model, "| M-01 | E-01"))]


def test_linddun_is_required_only_with_personal_data(project_root):
    start, end = EXAMPLE.index("## Valutazione LINDDUN"), EXAMPLE.index("## Minacce")
    model = EXAMPLE[:start] + EXAMPLE[end:]
    assert {c for c, _ in _errors(_check(project_root, model))} >= {"ELEMENT_NOT_ASSESSED"}
    plain = model.replace("| sì |", "| no |")
    for extra in (", Divulgazione",):
        plain = plain.replace(extra, "")
    plain = "\n".join(line for line in plain.split("\n") if not line.startswith(("| M-06", "| M-07")))
    plain = plain[:plain.index("## Rischi accettati")]
    assert _check(project_root, plain)[0] == "pass"


def test_pending_acceptance_is_reported(project_root):
    status, extra, details = _check(project_root, _change("| APR-0001 |", "| in attesa |"))
    assert (status, extra["pending_acceptance"]) == ("pass", ["M-06"])
    assert [(d.code, d.severity) for d in details] == [("APPROVAL_PENDING", "warning")]


@pytest.mark.parametrize("answer,kind,line,code", [
    ("approve", "action", LINE, None), (None, "action", LINE, "APPROVAL_PENDING"),
    ("reject", "action", LINE, "APPROVAL_NEGATIVE"), ("altro", "action", LINE, "APPROVAL_NEGATIVE"),
    ("approve", "approval", LINE, "APPROVAL_NOT_FOUND"),  # il sì alla fase non basta
    ("approve", "action", "accept risk: M-06", "APPROVAL_MISMATCH"),
    ("approve", "action", LINE.replace("6", "5", 1), "APPROVAL_MISMATCH"),
    ("approve", "action", LINE + "0", "APPROVAL_MISMATCH"),
    ("approve", "action", "non " + LINE, "APPROVAL_MISMATCH")])
def test_acceptance_needs_the_answer_of_the_user(project_root, answer, kind, line, code):
    model = _change("APR-0001", _approval(project_root, answer, kind, line))
    result = _check(project_root, model)
    assert result[0] == ("fail" if code else "pass")
    assert _errors(result) == ([(code, _line(model, "APR-0002"))] if code else [])


@pytest.mark.parametrize("old,new", [
    ("| E-01, E-02 | Rilevabilità | La reg", "| E-01 | Rilevabilità | La reg"),
    ("| Rilevabilità | La reg", "| Rilevabilità, I | La reg"), ("rivela se un'email ha", "rivela se un telefono ha"),
    ("già un account | 3 | 2 |", "già un account | 4 | 2 |"), ("già un account | 3 | 2 |", "già un account | 3 | 5 |")])
def test_changed_threat_needs_a_new_answer(project_root, old, new):
    result = _check(project_root, _change(old, new))
    assert "APPROVAL_MISMATCH" in [code for code, _ in _errors(result)]
    line = result[1]["acceptance_lines"][0]
    assert line != LINE and any(line in d.message for d in result[2] if d.code == "APPROVAL_MISMATCH")


def test_spacing_and_other_columns_do_not_change_the_line(project_root):
    text = _change("| E-01, E-02 | Rilevabilità | La registrazione rivela", "| E-02,E-01 | Rilevabilità |  La  registrazione rivela")
    assert _check(project_root, text.replace("Titolare del prodotto", "Direzione"))[0] == "pass"


def test_pending_risk_prints_the_line_to_approve(project_root):
    status, extra, details = _check(project_root, _change("| APR-0001 |", "| in attesa |"))
    assert status == "pass" and extra["acceptance_lines"] == [LINE] and LINE in details[0].message


@pytest.mark.parametrize("text,at", [("<!-->\n\n", None), ("<!--->\n", None), ("<!-- a\n-->\n<!--\n", 3),
                                     ("<!-->\n<!-- --\n", 2)])
def test_html_comments_as_in_commonmark(project_root, text, at):
    # in coda: una freccia `-->` del diagramma chiuderebbe il commento
    result = _check(project_root, EXAMPLE + text)
    assert _errors(result) == ([("PARSE_ERROR", EXAMPLE.count("\n") + at)] if at else [])
    assert at or _check(project_root, text + EXAMPLE)[0] == "pass"


def test_the_skill_quotes_the_line_of_the_example():
    assert f"`{LINE}`" in (PLUGIN_ROOT / "skills/threat-modeling/SKILL.md").read_text(encoding="utf-8")


def test_acceptance_does_not_approve_the_phase(project_root):
    assert _check(project_root)[0] == "pass" and not approvals.is_approved(project_root, "architettura")


@pytest.mark.parametrize("old,new", [
    ("E02[E-02 API ordini]", 'E02["E-02 API ordini (REST) [v2]"]'),
    ("|F-01|", '|"F-01 ordini (HTTPS)"|'),
    ("subgraph internet [Internet]", 'subgraph "Internet (pubblica)"'),
    ("subgraph internet [Internet]", 'subgraph internet["Internet (pubblica)"]')])
def test_quoted_labels_may_have_brackets(project_root, old, new):
    assert _check(project_root, _change(old, new))[2] == []


@pytest.mark.parametrize("old,new", [("E02[E-02 API ordini]", "E02[E-02 API ordini (REST)]"),
                                     ("subgraph internet [Internet]", "subgraph internet [Internet (pubblica)]")])
def test_unquoted_brackets_explain_the_quotes(project_root, old, new):
    model = _change(old, new)
    first = next(d for d in _check(project_root, model)[2] if d.code == "PARSE_ERROR")
    assert int(first.where.rsplit(":", 1)[1]) == _line(model, new) and "virgolette" in first.message


@pytest.mark.parametrize("model", ["", "# Titolo\n", "```\n" + EXAMPLE, "<!-- " + EXAMPLE])
def test_empty_or_hidden_is_never_a_pass(project_root, model):
    assert _check(project_root, model)[0] == "fail"


def test_huge_model_is_linear(project_root):
    n = 8000
    drawn = "\n".join(f"    n{i}[(E-{i + 1000} x)]" for i in range(n))
    model = _change("| E-02 | API", "".join(f"| E-{i + 1000} | x | archivio | Z | no |\n" for i in range(n)) + "| E-02 | API")
    model = model.replace(SF01, "".join(f"| E-{i + 1000} |" + " n/a: x |" * 6 + "\n" for i in range(n)) + SF01)
    model = model.replace("flowchart LR", f"flowchart LR\n{drawn}")
    start = time.perf_counter()
    assert _check(project_root, model)[0] == "pass"
    assert time.perf_counter() - start < 10


def test_cli(project_root, run_script):
    _check(project_root)
    code, data = run_script(SCRIPT, "--root", str(project_root), "check", "m.md")
    assert (code, data["status"], data["threats"]) == (0, "pass", 7)
    code, data = run_script(SCRIPT, "--root", str(project_root), "check", "no.md")
    assert (code, data["details"][0]["code"]) == (1, "INPUT_NOT_FOUND")


def test_the_skill_quotes_the_columns_of_the_checker():
    skill = (PLUGIN_ROOT / "skills/threat-modeling/SKILL.md").read_text(encoding="utf-8")
    for name, spec in threats.SECTIONS.items():
        assert f"`{name}`" in skill, name
        if spec.columns:
            assert " \\| ".join(spec.columns) in skill, name
