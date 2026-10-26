import pytest

from avt import practices
from avt.errors import AvtError

BRIEF = "skills/practice-brief/scripts/practice-brief.py"
SIZE = "skills/practice-brief/scripts/brief-size.py"

WAVE = """---
type: wave
id: W01
---

## Task

### W01-T01: Esempio
- **Agente:** BackendEngineer
- **File:** crea `src/a.py`, test `tests/test_a.py`
- **Interfacce:**
  - Produce: `f()`
- **Requisiti:** REQ-0001
"""

LESSON = """---
schema_version: 1
id: LES-0001
type: lesson
level: project
author: LessonsLearned
created: 2026-10-17T21:10:00+02:00
status: active
signal: test_failure
rule: "Gli importi si rappresentano in decimale"
agents: [BackendEngineer]
tags: [{tag}]
confidence: 0.9
---
"""


def _practice(bpr, applies_to, title="Titolo", severity="important", good="ok()",
              bad="ko()"):
    return (f"---\nschema_version: 1\nid: {bpr}\ntype: practice\ntitle: \"{title}\"\n"
            f"applies_to: [{', '.join(applies_to)}]\nrationale: \"Motivo di {bpr}\"\n"
            f"example_good: {good!r}\nexample_bad: {bad!r}\ncheck: judgment\n"
            f"severity: {severity}\n---\n")


def _project_catalog(root):
    folder = root / ".team-memory" / "conoscenza" / "buone-pratiche"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _general_catalog():
    folder = practices.paths.general_memory() / "buone-pratiche"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _wave(root):
    folder = root / "docs" / "waves"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "wave-01-x.md").write_text(WAVE, encoding="utf-8")


def _lesson(root, tag):
    folder = root / ".team-memory" / "lezioni"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "LES-0001.md").write_text(LESSON.format(tag=tag), encoding="utf-8")


def _codes(details):
    return [d.code for d in details]


def test_catalog_precedence(project_root):
    with pytest.raises(AvtError) as exc:
        practices.catalog(project_root)
    assert exc.value.code == "CATALOG_MISSING" and exc.value.status == "fail"
    (_project_catalog(project_root) / "BPR-0051.md").write_text(
        _practice("BPR-0051", ["python"], title="Progetto"), encoding="utf-8")
    general = _general_catalog()
    (general / "BPR-0051.md").write_text(
        _practice("BPR-0051", ["python"], title="Generale"), encoding="utf-8")
    (general / "BPR-0052.md").write_text(_practice("BPR-0052", ["go"]), encoding="utf-8")
    (general / "_indice.md").write_text("# indice\n", encoding="utf-8")
    items, details = practices.catalog(project_root)
    assert details == []
    assert [(p["id"], p["title"]) for p in items] == [("BPR-0051", "Progetto"),
                                                       ("BPR-0052", "Titolo")]
    assert items[0]["path"].endswith("BPR-0051.md") and ".team-memory" in items[0]["path"]


def test_catalog_only_general(project_root):
    (_general_catalog() / "BPR-0001.md").write_text(_practice("BPR-0001", ["python"]),
                                                    encoding="utf-8")
    items, _ = practices.catalog(project_root)
    assert [p["id"] for p in items] == ["BPR-0001"]


def test_catalog_skips_bad_entries(project_root):
    folder = _project_catalog(project_root)
    (folder / "BPR-0001.md").write_text(_practice("BPR-0001", ["python"]), encoding="utf-8")
    (folder / "BPR-0002.md").write_text("niente frontmatter", encoding="utf-8")
    (folder / "BPR-0003.md").write_text(_practice("BPR-0009", ["python"]), encoding="utf-8")
    big = folder / "BPR-0004.md"
    with open(big, "wb") as f:
        f.truncate(practices.MAX_INPUT_BYTES + 1)
    bomb = "---\ntype: practice\nid: BPR-0005\na: &a [x, x, x, x, x, x, x, x, x, x]\n"
    for i in range(1, 8):
        bomb += f"{chr(97 + i)}: &{chr(97 + i)} [{', '.join(['*' + chr(96 + i)] * 10)}]\n"
    (folder / "BPR-0005.md").write_text(bomb + "---\n", encoding="utf-8")
    (folder / "BPR-0006.md").write_text("---\ntype: knowledge\nid: BPR-0006\n---\n",
                                        encoding="utf-8")
    items, details = practices.catalog(project_root)
    assert [p["id"] for p in items] == ["BPR-0001"]
    assert sorted(d.where for d in details) == [f"BPR-000{i}.md" for i in range(2, 7)]
    assert all(d.severity == "warning" for d in details)
    assert "INPUT_TOO_LARGE" in _codes(details)


def _link_dir(target, link):
    """Collegamento a una cartella: simbolico, altrimenti giunzione di Windows."""
    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    winapi = pytest.importorskip("_winapi")
    winapi.CreateJunction(str(target), str(link))


def test_catalog_skips_linked_folder(project_root, tmp_path):
    outside = tmp_path / "fuori"
    outside.mkdir()
    (outside / "BPR-0001.md").write_text(_practice("BPR-0001", ["python"]), encoding="utf-8")
    (project_root / ".team-memory" / "conoscenza").mkdir(parents=True)
    _link_dir(outside, project_root / ".team-memory" / "conoscenza" / "buone-pratiche")
    items, details = practices.catalog(project_root)
    assert items == [] and _codes(details) == ["PRACTICE_UNREADABLE"]


def test_brief_refuses_linked_output(project_root, tmp_path):
    _wave(project_root)
    (_project_catalog(project_root) / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["python"]), encoding="utf-8")
    outside = tmp_path / "altrove"
    outside.mkdir()
    (project_root / ".team-memory" / "stato").mkdir()
    _link_dir(outside, project_root / ".team-memory" / "stato" / "wave")
    with pytest.raises(AvtError) as exc:
        practices.brief(project_root, "W01", "python")
    assert exc.value.code == "OUTPUT_INVALID"
    assert list(outside.iterdir()) == []


def test_brief_size_refuses_link(project_root, tmp_path, run_script):
    outside = tmp_path / "altrove"
    outside.mkdir()
    (outside / "b.md").write_text("x\n", encoding="utf-8")
    _link_dir(outside, project_root / "link")
    code, out = run_script(SIZE, "--file", "link/b.md")
    assert code == 1 and out["details"][0]["code"] == "INPUT_UNREADABLE"


def test_brief_contents(project_root):
    _wave(project_root)
    folder = _project_catalog(project_root)
    (folder / "BPR-0002.md").write_text(
        _practice("BPR-0002", ["python"], title="Timeout HTTP", severity="minor",
                  good="httpx.get(url, timeout=5.0)", bad="httpx.get(url)"), encoding="utf-8")
    (folder / "BPR-0003.md").write_text(
        _practice("BPR-0003", ["python", "httpx"], title="Importi", severity="critical"),
        encoding="utf-8")
    (folder / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["typescript"], title="Tipi stretti"), encoding="utf-8")
    _lesson(project_root, "python")
    out, details = practices.brief(project_root, "W01", "python")
    assert out == project_root / ".team-memory" / "stato" / "wave" / \
        "W01-buone-pratiche-python.md"
    assert details == []
    text = out.read_text(encoding="utf-8")
    assert "Tipi stretti" not in text and "BPR-0001" not in text
    assert text.index("### BPR-0003 — Importi") < text.index("### BPR-0002 — Timeout HTTP")
    assert "Motivo di BPR-0002" in text
    assert "```python\nhttpx.get(url, timeout=5.0)\n```" in text
    assert "```python\nhttpx.get(url)\n```" in text
    assert "## Lezioni collegate" in text
    assert "LES-0001" in text and "Gli importi si rappresentano in decimale" in text
    assert "W01-T01" in text
    assert "\r" not in out.read_bytes().decode("utf-8")


def test_brief_framework_and_lessons_filtered(project_root):
    _wave(project_root)
    config = project_root / ".team-memory" / "config"
    config.mkdir(parents=True)
    (config / "project.yaml").write_text("stack:\n  frameworks: [fastapi]\n", encoding="utf-8")
    folder = _project_catalog(project_root)
    (folder / "BPR-0001.md").write_text(_practice("BPR-0001", ["fastapi"], title="Dipendenze"),
                                        encoding="utf-8")
    _lesson(project_root, "go")
    out, details = practices.brief(project_root, "W01", "python")
    text = out.read_text(encoding="utf-8")
    assert "### BPR-0001 — Dipendenze" in text and details == []
    assert "LES-0001" not in text


def test_brief_examples_clipped_and_fenced(project_root):
    _wave(project_root)
    folder = _project_catalog(project_root)
    long = "x" * 5000
    (folder / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["python"], good="a = ```b```", bad=long), encoding="utf-8")
    out, _ = practices.brief(project_root, "W01", "python")
    text = out.read_text(encoding="utf-8")
    assert "````python\na = ```b```\n````" in text
    assert "x" * 1999 + "…" in text and "x" * 2001 not in text


def test_brief_no_practices(project_root):
    _wave(project_root)
    (_project_catalog(project_root) / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["python"]), encoding="utf-8")
    out, details = practices.brief(project_root, "W01", "go")
    assert _codes(details) == ["NO_PRACTICES_FOR_LANG"]
    assert details[0].severity == "warning"
    text = out.read_text(encoding="utf-8")
    assert out.name == "W01-buone-pratiche-go.md"
    assert "Nessuna pratica del catalogo per go" in text


def test_brief_catalog_missing_writes_nothing(project_root):
    _wave(project_root)
    with pytest.raises(AvtError) as exc:
        practices.brief(project_root, "W01", "python")
    assert exc.value.code == "CATALOG_MISSING"
    assert not (project_root / ".team-memory" / "stato" / "wave").exists()


def test_brief_wave_not_found(project_root):
    _project_catalog(project_root)
    with pytest.raises(AvtError) as exc:
        practices.brief(project_root, "W07", "python")
    assert exc.value.code == "WAVE_NOT_FOUND"


def test_brief_script(project_root, run_script):
    _wave(project_root)
    (_project_catalog(project_root) / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["python"]), encoding="utf-8")
    code, out = run_script(BRIEF, "--wave", "W01", "--lang", "python")
    assert code == 0 and out["status"] == "pass"
    assert out["file"] == ".team-memory/stato/wave/W01-buone-pratiche-python.md"
    assert out["practices"] == ["BPR-0001"]
    code, out = run_script(BRIEF, "--wave", "W01", "--lang", "go")
    assert code == 0 and out["details"][0]["code"] == "NO_PRACTICES_FOR_LANG"
    (project_root / ".team-memory" / "conoscenza" / "buone-pratiche" / "BPR-0001.md").unlink()
    (project_root / ".team-memory" / "conoscenza" / "buone-pratiche").rmdir()
    code, out = run_script(BRIEF, "--wave", "W01", "--lang", "python")
    assert code == 1 and out["details"][0]["code"] == "CATALOG_MISSING"


@pytest.mark.parametrize("args", [
    ["--wave", "../W01", "--lang", "python"],
    ["--wave", "W01", "--lang", "py/../x"],
    ["--wave", "W01", "--lang", "Python"],
    ["--wave", "W01", "--lang", "x" * 31],
])
def test_brief_args(project_root, run_script, args):
    code, out = run_script(BRIEF, *args)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert not (project_root / ".team-memory").exists()


def test_brief_size(tmp_path):
    path = tmp_path / "b.md"
    path.write_text("\n".join(f"riga {i}\n" for i in range(81)), encoding="utf-8")
    details = practices.brief_size(path, 80)
    assert _codes(details) == ["BRIEF_TOO_LONG"] and details[0].severity == "error"
    assert "81" in details[0].message
    path.write_text("\n\n".join(f"riga {i}" for i in range(80)) + "\n  \n", encoding="utf-8")
    assert practices.brief_size(path, 80) == []


def test_brief_size_script(project_root, run_script):
    calib = project_root / ".team-memory" / "calibrazione"
    calib.mkdir(parents=True)
    (calib / "parametri.yaml").write_text(
        "profiles:\n  cloud:\n    practice_brief.max_lines: {value: 30}\n", encoding="utf-8")
    (project_root / "b.md").write_text("x\n" * 31, encoding="utf-8")
    code, out = run_script(SIZE, "--file", "b.md")
    assert code == 1 and out["details"][0]["code"] == "BRIEF_TOO_LONG"
    assert out["lines"] == 31 and out["max_lines"] == 30
    (project_root / "b.md").write_text("x\n" * 30, encoding="utf-8")
    code, out = run_script(SIZE, "--file", "b.md")
    assert code == 0 and out["status"] == "pass"
    code, out = run_script(SIZE, "--file", "manca.md")
    assert code == 1 and out["details"][0]["code"] == "INPUT_NOT_FOUND"
    code, out = run_script(SIZE, "--file", "../fuori.md")
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"


def test_brief_size_too_large(project_root, run_script):
    with open(project_root / "b.md", "wb") as f:
        f.truncate(practices.MAX_INPUT_BYTES + 1)
    code, out = run_script(SIZE, "--file", "b.md")
    assert code == 1 and out["details"][0]["code"] == "INPUT_TOO_LARGE"
