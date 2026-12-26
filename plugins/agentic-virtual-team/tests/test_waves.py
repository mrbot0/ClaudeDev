import shutil
from pathlib import Path

import pytest

from avt.errors import AvtError
from avt.waves import find_wave, parse_index, parse_wave

FIXTURES = Path(__file__).parent / "fixtures" / "waves"
FIXTURE = FIXTURES / "wave-03-ordini.md"


def test_parse_fixture():
    w = parse_wave(FIXTURE)
    assert w.id == "W03"
    assert list(w.tasks) == ["W03-T01", "W03-T02"]
    t2 = w.tasks["W03-T02"]
    assert t2.title == "Esportazione CSV"
    assert t2.creates == ["src/ordini/export.py"]
    assert t2.modifies == ["src/ordini/router.py"]
    assert t2.tests == ["tests/ordini/test_export.py"]
    assert t2.files == ["src/ordini/export.py", "src/ordini/router.py", "tests/ordini/test_export.py"]
    assert t2.agent == "BackendEngineer"
    assert t2.requirements == ["REQ-0012"]
    assert t2.uses == [
        "`get_session()` (W01-T03) [contratto: db-sessione-v1]",
        '`require_role("admin")` (W02-T01) [contratto: auth-v2]',
    ]
    assert t2.produces == ["`export_orders(start: date, end: date) -> Iterator[str]`"]
    assert t2.problems == []
    t1 = w.tasks["W03-T01"]
    assert t1.title == "Elenco ordini"
    assert t1.agent == "BackendEngineer"
    assert t1.requirements == ["REQ-0010", "REQ-0011"]
    assert t1.uses == ["`get_session()` (W01-T03) [contratto: db-sessione-v1]"]
    assert t1.produces == ["`list_orders(page: int) -> list[Order]`"]
    assert t1.problems == []
    assert len(w.receives) == 2
    assert "[contratto: auth-v2]" in w.receives[1]
    assert "## Vincoli globali" not in t2.text
    assert "Controllo di uscita" not in t2.text
    assert "Passo 5: commit" in t2.text
    assert "Passo 5: commit" not in t1.text
    assert "Controllo di uscita" in w.sections
    assert "W03-T01" not in w.sections["Focus di revisione"]


def _wave(tmp_path, body, front="type: wave\nid: W01"):
    p = tmp_path / "wave-01-x.md"
    p.write_text(f"---\n{front}\n---\n\n{body}", encoding="utf-8")
    return p


def test_missing_field_is_a_problem(tmp_path):
    p = _wave(tmp_path, "### W01-T01: Senza file\n"
                        "- **Agente:** BackendEngineer\n"
                        "- **Interfacce:**\n  - Produce: `f()`\n"
                        "- **Requisiti:** REQ-0001\n")
    t = parse_wave(p).tasks["W01-T01"]
    assert t.problems == ["campo File mancante"]
    assert t.files == []


def test_nested_bullets_and_nfr(tmp_path):
    p = _wave(tmp_path, "### W01-T01 - Titolo\n"
                        "- **Agente:** A · **Altro:** x\n"
                        "- **File:** crea `a.py`, `b.py`; test `t.py`; modifica `a.py`\n"
                        "- **Interfacce:**\n"
                        "  - Usa:\n"
                        "    - `x()` (W00-T01)\n"
                        "    - `y()` (W00-T02)\n"
                        "  - Produce: `f(a, b) -> dict[str, int]`, `g()`\n"
                        "- **Requisiti:** REQ-0001, NFR-0002\n")
    t = parse_wave(p).tasks["W01-T01"]
    assert t.creates == ["a.py", "b.py"]
    assert t.files == ["a.py", "b.py", "t.py"]
    assert t.uses == ["`x()` (W00-T01)", "`y()` (W00-T02)"]
    assert t.produces == ["`f(a, b) -> dict[str, int]`", "`g()`"]
    assert t.requirements == ["REQ-0001", "NFR-0002"]
    assert t.problems == []


@pytest.mark.parametrize("front", ["type: wave_index\nid: W03", "type: wave\nid: X3", "type: wave\nid: W3"])
def test_not_a_wave(tmp_path, front):
    with pytest.raises(AvtError) as exc:
        parse_wave(_wave(tmp_path, "", front))
    assert exc.value.code == "WAVE_INVALID"
    assert exc.value.status == "fail"


def test_no_frontmatter(tmp_path):
    p = tmp_path / "wave-01.md"
    p.write_text("niente\n", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        parse_wave(p)
    assert exc.value.code == "WAVE_INVALID"
    assert exc.value.status == "fail"


def test_find_wave(tmp_path):
    waves = tmp_path / "docs" / "waves"
    waves.mkdir(parents=True)
    shutil.copy(FIXTURE, waves / "wave-03-ordini.md")
    assert find_wave(tmp_path, "W03") == waves / "wave-03-ordini.md"
    with pytest.raises(AvtError) as exc:
        find_wave(tmp_path, "W09")
    assert exc.value.code == "WAVE_NOT_FOUND"
    assert exc.value.status == "fail"


def test_find_wave_unreadable_file(tmp_path):
    waves = tmp_path / "docs" / "waves"
    waves.mkdir(parents=True)
    (waves / "wave-09-rotta.md").write_text("---\nid: [W09\n---\n", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        find_wave(tmp_path, "W09")
    assert exc.value.code == "WAVE_INVALID"
    assert exc.value.status == "fail"
    assert "wave-09-rotta.md" in exc.value.message


def test_find_wave_duplicate(tmp_path):
    waves = tmp_path / "docs" / "waves"
    waves.mkdir(parents=True)
    shutil.copy(FIXTURE, waves / "wave-03-ordini.md")
    shutil.copy(FIXTURE, waves / "wave-03-bis.md")
    with pytest.raises(AvtError) as exc:
        find_wave(tmp_path, "W03")
    assert exc.value.code == "WAVE_INVALID"


def test_parse_index(tmp_path):
    assert parse_index(tmp_path) == {}
    waves = tmp_path / "docs" / "waves"
    waves.mkdir(parents=True)
    shutil.copy(FIXTURES / "00-indice.md", waves / "00-indice.md")
    assert parse_index(tmp_path)["waves"] == ["W01", "W02", "W03"]


@pytest.mark.parametrize("heading", ["### W01-T01 Elenco ordini", "### W01-T01",
                                     "### Task W01-T01: Elenco", "### W٠١-T٠١ — Elenco",
                                     "### W01-T0١ — Elenco"])
def test_malformed_task_heading_is_invalid(tmp_path, heading):
    p = _wave(tmp_path, f"## Task\n{heading}\n- **Agente:** BackendEngineer\n")
    with pytest.raises(AvtError) as exc:
        parse_wave(p)
    assert exc.value.code == "WAVE_INVALID" and exc.value.status == "fail"
    assert heading in exc.value.message


@pytest.mark.parametrize("value", ["REQ-0001", "{a: 1}", "5"])
def test_requirements_not_a_list_is_invalid(tmp_path, value):
    p = _wave(tmp_path, "", f"type: wave\nid: W01\nrequirements: {value}")
    with pytest.raises(AvtError) as exc:
        parse_wave(p)
    assert exc.value.code == "WAVE_INVALID" and "requirements" in exc.value.message


def test_file_line_without_paths_is_a_problem(tmp_path):
    p = _wave(tmp_path, "### W01-T01: Senza percorsi\n"
                        "- **Agente:** BackendEngineer\n"
                        "- **File:** da definire\n"
                        "- **Interfacce:**\n  - Produce: `f()`\n"
                        "- **Requisiti:** REQ-0001\n")
    assert parse_wave(p).tasks["W01-T01"].problems == ["campo File senza percorsi"]


def test_requirements_alias_bomb_is_not_repr(tmp_path):
    lines = ['a: &a "' + "x" * 300 + '"', "l0: &l0 [" + ", ".join(["*a"] * 10) + "]"]
    for i in range(1, 9):
        lines.append(f"l{i}: &l{i} [" + ", ".join([f"*l{i - 1}"] * 10) + "]")
    p = _wave(tmp_path, "", "type: wave\nid: W01\n" + "\n".join(lines)
              + "\nrequirements: {k: *l8}")
    with pytest.raises(AvtError) as exc:
        parse_wave(p)
    assert exc.value.code == "WAVE_INVALID" and len(exc.value.message) < 1000
    assert "dict" in exc.value.message
