"""flow-check.py: ogni requisito con interfaccia ha un flusso, ogni schermata citata esiste."""
import re
import time
from pathlib import Path

import pytest

import reqfactory as rf

SCRIPT = "skills/ux-design/scripts/flow-check.py"
SKILL = Path(__file__).resolve().parent.parent / "skills/ux-design/SKILL.md"
UI = "- **Interfaccia:** UI\n"

FLOWS = """# Flussi

## Schermate

| ID | Nome | Stati |
|---|---|---|
| SCR-01 | Elenco ordini | vuoto, errore |
| SCR-02 | Scelta dell'intervallo | errore |

## FLW-01 — Esportare gli ordini

- **Requisiti:** REQ-0012
- **Errori:** intervallo non valido, resta su SCR-02 con il messaggio

```mermaid
flowchart TD
  SCR-01["Elenco ordini [tutti]"] -->|Esporta [CSV]| SCR-02[Scelta dell'intervallo]
  SCR-02 --> ok{Intervallo valido?}
  ok -->|no| SCR-02
  ok -->|sì| file([File scaricato])
```
"""


def req(number=12, interface="UI", state="approvato"):
    line = f"- **Interfaccia:** {interface}\n" if interface else ""
    return (f"### REQ-{number:04d} — Titolo\n- **Priorità:** Must\n{line}"
            f"- **Criteri di accettazione:**\n  - Dato x, quando y, allora z.\n"
            f"- **Stato:** {state}\n")


@pytest.fixture
def check(project_root, run_script):
    def _check(flows=FLOWS, reqs=(req(),), **kw):
        rf.write_requirements(project_root, rf.make_requirements(reqs=reqs, **kw))
        path = project_root / ".team-memory/progetto/ux/flussi.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(flows, encoding="utf-8", newline="\n")
        code, out = run_script(SCRIPT, "--requirements",
                               ".team-memory/progetto/requisiti/requisiti.md",
                               "--flows", ".team-memory/progetto/ux/flussi.md")
        assert code == {"pass": 0, "fail": 1, "error": 2, "not_run": 3}[out["status"]]
        return out["status"], {d["code"] for d in out["details"]}, out
    return _check


def test_covered_requirement_passes(check):
    status, codes, out = check()
    assert (status, codes) == ("pass", set()), out
    assert out["flows"] == [{"id": "FLW-01", "requirements": ["REQ-0012"],
                             "screens": ["SCR-01", "SCR-02"]}]


def test_screens_never_drawn_are_listed(check):
    out = check(FLOWS.replace("| SCR-02 | Scelta", "| SCR-03 | Aiuto | |\n| SCR-02 | Scelta"))[2]
    assert out["status"] == "pass" and out["unused_screens"] == ["SCR-03"] and out["screens_total"] == 3


def test_requirement_without_flow(check):
    status, codes, out = check(reqs=(req(), req(13)))
    assert status == "fail" and codes == {"REQ_WITHOUT_FLOW"}
    assert "REQ-0013" in out["details"][0]["message"]


@pytest.mark.parametrize("interface", ["API", "nessuna"])
def test_requirement_without_ui_needs_no_flow(check, interface):
    assert check(reqs=(req(), req(13, interface)))[0] == "pass"


def test_api_and_ui_needs_a_flow(check):
    assert check(reqs=(req(), req(13, "API, UI")))[1] == {"REQ_WITHOUT_FLOW"}


@pytest.mark.parametrize("interface", ["", "web", "UI?x"])
def test_undeclared_interface_is_not_a_pass(check, interface):
    status, codes, _ = check(reqs=(req(), req(13, interface)))
    assert status == "not_run" and codes == {"INTERFACE_NOT_DECLARED"}


def test_undeclared_interface_with_a_flow_is_fine(check):
    assert check(reqs=(req(12, ""),))[0] == "pass"


def test_removed_requirement_needs_no_flow_but_cannot_be_cited(check):
    assert check(reqs=(req(), req(13, state="rimosso")))[0] == "pass"
    status, codes, _ = check(FLOWS.replace("REQ-0012", "REQ-0012, REQ-0013"),
                             reqs=(req(), req(13, state="rimosso")))
    assert status == "fail" and codes == {"REQ_NOT_FOUND"}


@pytest.mark.parametrize("old,new", [
    ("SCR-02 --> ok", "SCR-03 --> ok"),             # non definita
    ("resta su SCR-02", "resta su SCR-9"),          # citata nel testo
    ("| SCR-02 | Scelta", "| SCR-04 | Scelta"),     # definita con un altro ID
    ("SCR-02 --> ok", "scr-02 --> ok"),             # maiuscole diverse
    ("SCR-02 --> ok", "SCR_02 --> ok"),
    ("file([File scaricato])", "file[File scaricato]"),  # un rettangolo e una schermata
])
def test_undefined_screen(check, old, new):
    assert old in FLOWS
    status, codes, _ = check(FLOWS.replace(old, new))
    assert status == "fail" and "SCREEN_NOT_DEFINED" in codes


@pytest.mark.parametrize("old,new", [
    ("- **Requisiti:** REQ-0012\n", ""),
    ("- **Errori:** intervallo", "- **Note:** intervallo"),
    ("## FLW-01 —", "### FLW-01 —"),
    ("## FLW-01 —", "## Flw 1 —"),
    ("```mermaid", "```text"),
    ("\n```\n", "\n"),                              # blocco non chiuso
    ("| SCR-02 | Scelta", "| SCR-01 | Scelta"),     # ID ripetuto
])
def test_malformed_flow(check, old, new):
    assert old in FLOWS
    status, codes, _ = check(FLOWS.replace(old, new, 1))
    assert status == "fail" and "UX_FLOW_INVALID" in codes


DRAWN = FLOWS.index("flowchart TD\n") + len("flowchart TD\n")


def with_line(line):
    return FLOWS[:DRAWN] + line + "\n" + FLOWS[DRAWN:]


@pytest.mark.parametrize("line", [
    "%% una nota: a[b] --> (c)", "", "  subgraph ord[Area ordini]\n  SCR-01 --> SCR-02\n  end",
    "SCR-01-->SCR-02-->|sì|file", 'a(["Testo (con parentesi)"]) --> SCR-01',
    "subgraph Area\nsubgraph Altra\nend\nend"])
def test_lines_of_the_closed_format(check, line):
    status, codes, out = check(with_line(line))
    assert (status, codes) == ("pass", set()), out


@pytest.mark.parametrize("line", [
    "SCR-01 --> conf(Pagina di conferma)", "SCR-01 --> x{{Altra schermata}}", "SCR-01 --> y>Schermata]",
    "SCR-01 --> c[[Pagina]]", "SCR-01 --> d[/Pagina/]", "c@{ shape: rect, label: 'Pagina' }",
    "classDef e fill:#fff", "class SCR-01 e", "style SCR-01 fill:#fff", "linkStyle 0 stroke:red",
    'click SCR-01 "x"', "ok -- no --> SCR-02", "SCR-01 --- SCR-02", "SCR-01 -.-> SCR-02",
    "SCR-01 & SCR-02 --> ok", "SCR-01 -->", "--> SCR-01", "SCR-01 SCR-02", "direction LR",
    "SCR-01[Elenco (tutti)]", 'SCR-02["Scelta', "SCR-01 --> SCR-02;;", "SCR-01{Elenco}",
    "SCR-01([Elenco])", "graph TD", "flowchart TD", "end", "subgraph ord[Area]", "subgraph",
    "SCR-01[]", "end([Fine])"])
def test_any_other_line_is_an_error(check, line):
    status, codes, out = check(with_line(line))
    assert status == "fail" and codes == {"UX_FLOW_INVALID"}, out
    if not line.startswith("subgraph ord"):
        assert out["details"][0]["where"].endswith(f":{FLOWS[:DRAWN].count(chr(10)) + 1}")


@pytest.mark.parametrize("head", ["sequenceDiagram", "stateDiagram-v2", "graphTD", "flowchart", ""])
def test_only_flowcharts(check, head):
    status, codes, _ = check(FLOWS.replace("flowchart TD", head))
    assert status == "fail" and "UX_FLOW_INVALID" in codes


def test_graph_and_semicolons(check):
    flows = with_line("subgraph Area;\nSCR-01 --> SCR-02;\nend;").replace("flowchart TD\n", "graph TD;\n")
    status, codes, out = check(flows)
    assert (status, codes) == ("pass", set()), out


@pytest.mark.parametrize("line", ["PaginaConferma --> PaginaFine", "SCR-01 --> conferma",
                                  "SCR-01 --> pagina[Conferma]"])
def test_node_without_a_shape_or_a_screen_id(check, line):
    status, codes, _ = check(with_line(line))
    assert status == "fail" and codes == {"SCREEN_NOT_DEFINED"}


def test_shape_can_come_later_but_only_in_the_same_diagram(check):
    assert check(with_line("SCR-01 --> file"))[0] == "pass"
    status, codes, _ = check(FLOWS + "\n```mermaid\nflowchart LR\n  SCR-01 --> file\n```\n")
    assert status == "fail" and codes == {"SCREEN_NOT_DEFINED"}


def test_screen_named_in_a_label_is_not_a_node(check):
    start = FLOWS[:DRAWN]
    status, codes, out = check(start + "  a([vedi SCR-01]) -->|SCR-02| b([fine])\n```\n")
    assert status == "fail" and codes == {"UX_FLOW_INVALID"} and out["flows"][0]["screens"] == []


def test_fields_as_lists(check):
    flows = FLOWS.replace("- **Requisiti:** REQ-0012", "- **Requisiti:**\n  - REQ-0012\n\n  - REQ-0013")
    flows = flows.replace("- **Errori:** intervallo", "- **Errori:**\n  - intervallo")
    status, codes, out = check(flows, reqs=(req(), req(13)))
    assert (status, codes) == ("pass", set()), out
    assert out["flows"][0]["requirements"] == ["REQ-0012", "REQ-0013"]


@pytest.mark.parametrize("value", ["REQ-0012 (escluso: REQ-0013)", "tutti tranne REQ-0012"])
def test_requirements_field_holds_only_ids(check, value):
    status, codes, _ = check(FLOWS.replace("REQ-0012", value), reqs=(req(), req(13)))
    assert status == "fail" and "UX_FLOW_INVALID" in codes


def test_empty_list_is_an_empty_field(check):
    status, codes, _ = check(FLOWS.replace("- **Requisiti:** REQ-0012", "- **Requisiti:**\n\nREQ-0012"))
    assert status == "fail" and "UX_FLOW_INVALID" in codes


@pytest.mark.parametrize("fence", ["~~~", "````"])
def test_other_fences(check, fence):
    assert check(FLOWS.replace("```", fence))[0] == "pass"


def test_duplicate_flow(check):
    status, codes, _ = check(FLOWS + FLOWS[FLOWS.index("## FLW-01"):])
    assert status == "fail" and codes == {"UX_FLOW_INVALID"}


def test_unknown_or_misspelt_requirement(check):
    for wrong in ("REQ-0099", "REQ-12"):
        status, codes, _ = check(FLOWS.replace("REQ-0012", f"REQ-0012, {wrong}"))
        assert status == "fail" and codes == {"REQ_NOT_FOUND"}


def test_commented_flow_does_not_count(check):
    start = FLOWS.index("## FLW-01")
    status, codes, _ = check(FLOWS[:start] + "<!--\n" + FLOWS[start:].replace("-->", "---") + "-->\n")
    assert status == "fail" and codes == {"REQ_WITHOUT_FLOW"}


def test_malformed_requirement_is_reported(check):
    status, codes, _ = check(reqs=(req(), req(13).replace("REQ-0013", "REQ-13")))
    assert status == "fail" and codes == {"ID_FORMAT"}


def test_nothing_to_check(check):
    status, codes, _ = check("# Flussi\n", reqs=(req(12, "API"),))
    assert status == "not_run" and codes == {"NO_REQUIREMENTS"}


def test_files(project_root, run_script, tmp_path):
    args = ["--requirements", "r.md", "--flows", "f.md"]
    assert run_script(SCRIPT, *args)[1]["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"
    (project_root / "r.md").write_text(rf.make_requirements(reqs=(req(),)), encoding="utf-8")
    assert run_script(SCRIPT, *args)[1]["details"][0]["code"] == "INPUT_NOT_FOUND"
    (tmp_path / "f.md").write_text(FLOWS, encoding="utf-8")
    code, out = run_script(SCRIPT, "--requirements", "r.md", "--flows", "../f.md")
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
    (project_root / "f.md").write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    assert run_script(SCRIPT, *args)[1]["details"][0]["code"] == "INPUT_TOO_LARGE"


@pytest.mark.parametrize("noise", ["[" * 300_000, "SCR-" * 200_000, "|" * 500_000,
                                   '"' * 300_000, "a" * 1_000_000, "a-" * 400_000,
                                   "a-->" * 200_000, "a([" * 200_000, "SCR-01[x" * 100_000],
                         ids=lambda t: t[:4])
def test_linear(check, noise):
    start = time.monotonic()
    check(FLOWS + "\n```mermaid\nflowchart TD\n" + noise + "\n```\n| " + noise + "\n")
    assert time.monotonic() - start < 10


def test_skill_example_passes(check):
    example = re.search(r"^````markdown\n(.*?)^````$", SKILL.read_text(encoding="utf-8"),
                        re.S | re.M)[1]
    status, codes, out = check(example)
    assert (status, codes) == ("pass", set()), out
