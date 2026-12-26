import json
import os

import pytest
from fakes import FakeRunner

from avt import practice_rules, practices
from avt.entries import read_entry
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
    (_general_catalog() / "BPR-0002.md").write_text(_practice("BPR-0002", ["python"]),
                                                    encoding="utf-8")
    items, details = practices.catalog(project_root)
    assert [p["id"] for p in items] == ["BPR-0002"]
    assert _codes(details) == ["PRACTICE_UNREADABLE"]


def test_catalog_only_refused_folders_is_missing(project_root, tmp_path):
    _wave(project_root)
    outside = tmp_path / "fuori"
    outside.mkdir()
    (outside / "BPR-0001.md").write_text(_practice("BPR-0001", ["python"]), encoding="utf-8")
    (project_root / ".team-memory" / "conoscenza").mkdir(parents=True)
    _link_dir(outside, project_root / ".team-memory" / "conoscenza" / "buone-pratiche")
    with pytest.raises(AvtError) as exc:
        practices.catalog(project_root)
    assert exc.value.code == "CATALOG_MISSING" and exc.value.status == "fail"
    with pytest.raises(AvtError) as exc:
        practices.brief(project_root, "W01", "python")
    assert exc.value.code == "CATALOG_MISSING"
    assert not (project_root / ".team-memory" / "stato").exists()


def test_catalog_unreadable_folder_is_missing(project_root, monkeypatch):
    _project_catalog(project_root)

    def boom(folder):
        raise PermissionError(13, "negato")

    monkeypatch.setattr(practices, "_entry_files", boom)
    with pytest.raises(AvtError) as exc:
        practices.catalog(project_root)
    assert exc.value.code == "CATALOG_MISSING"


def test_catalog_byte_budget(project_root, monkeypatch):
    folder = _project_catalog(project_root)
    for i in range(1, 5):
        (folder / f"BPR-000{i}.md").write_text(_practice(f"BPR-000{i}", ["python"]),
                                               encoding="utf-8")
    size = (folder / "BPR-0001.md").stat().st_size
    monkeypatch.setattr(practices, "MAX_SCAN_BYTES", size * 2 + 1)
    items, details = practices.catalog(project_root)
    assert [p["id"] for p in items] == ["BPR-0001", "BPR-0002"]
    assert _codes(details) == ["CATALOG_TRUNCATED"] and details[0].where == "BPR-0003.md"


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


def _load_script(rel, name):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).resolve().parent.parent / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_brief_size_reads_once(project_root, monkeypatch, capsys):
    mod = _load_script(SIZE, "brief_size_script")
    (project_root / "b.md").write_text("x\n" * 81, encoding="utf-8")
    calls = []
    real = practices.count_lines
    monkeypatch.setattr(practices, "count_lines", lambda p: calls.append(p) or real(p))
    monkeypatch.setattr("sys.argv", ["brief-size.py", "--file", "b.md"])
    assert mod.main() == 1
    out = json.loads(capsys.readouterr().out)
    assert out["details"][0]["code"] == "BRIEF_TOO_LONG" and out["lines"] == 81
    assert len(calls) == 1


def test_brief_ids_come_from_selection(project_root, run_script):
    _wave(project_root)
    (_project_catalog(project_root) / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["python"], good="### BPR-0777 — spoof",
                  bad="x\n### BPR-0778 — spoof"), encoding="utf-8")
    out, ids, _ = practices.write_brief(project_root, "W01", "python")
    assert ids == ["BPR-0001"]
    code, data = run_script(BRIEF, "--wave", "W01", "--lang", "python")
    assert code == 0 and data["practices"] == ["BPR-0001"]


def _write_lesson(folder, name, text):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


def _lesson_text(lesson_id, tag="python", rule="Regola"):
    return LESSON.format(tag=tag).replace("LES-0001", lesson_id).replace(
        "Gli importi si rappresentano in decimale", rule)


def _alias_bomb(lesson_id):
    text = f"---\ntype: lesson\nid: {lesson_id}\nstatus: active\ntags: [python]\n"
    text += "a: &a [x, x, x, x, x, x, x, x, x, x]\n"
    for i in range(1, 8):
        text += f"{chr(97 + i)}: &{chr(97 + i)} [{', '.join(['*' + chr(96 + i)] * 10)}]\n"
    return text + "---\n"


def test_brief_hostile_lessons(project_root):
    import time
    _wave(project_root)
    (_project_catalog(project_root) / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["python"]), encoding="utf-8")
    lezioni = project_root / ".team-memory" / "lezioni"
    _write_lesson(lezioni, "LES-0001.md", _lesson_text("LES-0001", rule="Buona"))
    _write_lesson(lezioni, "LES-0002.md", _alias_bomb("LES-0002"))
    _write_lesson(lezioni, "LES-0003.md", b"---\ntype: lesson\nrule: \xff\xfe\n---\n")
    with open(lezioni / "LES-0004.md", "wb") as f:
        f.truncate(practices.MAX_INPUT_BYTES + 1)
    _write_lesson(practices.paths.general_memory() / "lezioni", "GLES-0001.md",
                  _lesson_text("GLES-0001", rule="Generale"))
    start = time.perf_counter()
    out, details = practices.brief(project_root, "W01", "python")
    assert time.perf_counter() - start < 2
    text = out.read_text(encoding="utf-8")
    assert "- LES-0001: Buona" in text and "- GLES-0001: Generale" in text
    assert _codes(details) == ["LESSONS_UNREADABLE"] * 3
    assert sorted(d.where for d in details) == ["LES-0002.md", "LES-0003.md", "LES-0004.md"]
    assert all(d.severity == "warning" for d in details)


def test_brief_linked_lessons_folder(project_root, tmp_path):
    _wave(project_root)
    (_project_catalog(project_root) / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["python"]), encoding="utf-8")
    outside = tmp_path / "fuori"
    _write_lesson(outside, "LES-0001.md", _lesson_text("LES-0001", rule="Fuori"))
    _link_dir(outside, project_root / ".team-memory" / "lezioni")
    out, details = practices.brief(project_root, "W01", "python")
    assert "Fuori" not in out.read_text(encoding="utf-8")
    assert _codes(details) == ["LESSONS_UNREADABLE"]


def test_brief_lessons_stop_at_cap(project_root, monkeypatch):
    _wave(project_root)
    (_project_catalog(project_root) / "BPR-0001.md").write_text(
        _practice("BPR-0001", ["python"]), encoding="utf-8")
    lezioni = project_root / ".team-memory" / "lezioni"
    for i in range(1, 4):
        _write_lesson(lezioni, f"LES-000{i}.md", _lesson_text(f"LES-000{i}"))
    read = []
    real = practices._guarded_entry
    monkeypatch.setattr(practices, "_guarded_entry", lambda p: read.append(p.name) or real(p))
    monkeypatch.setattr(practices, "MAX_BRIEF_LESSONS", 2)
    out, _ = practices.brief(project_root, "W01", "python")
    text = out.read_text(encoding="utf-8")
    assert "LES-0002" in text and "LES-0003" not in text
    assert [n for n in read if n.startswith("LES")] == ["LES-0001.md", "LES-0002.md"]


# ---------------------------------------------------------------- practice-rule (K12)

RULE = "skills/review-best-practices/scripts/practice-rule.py"
RULE_YAML = ("rules:\n  - id: no-ko\n    pattern: ko()\n    message: niente ko\n"
             "    languages: [python]\n    severity: WARNING\n")


def _mechanical(bpr, rule_file="buone-pratiche/regole/no-ko.yaml", check="mechanical",
                applies_to=("python",), tested=None):
    text = (f"---\nschema_version: 1\nid: {bpr}\ntype: practice\ntitle: \"Niente ko\"\n"
            f"applies_to: [{', '.join(applies_to)}]\nrationale: \"Motivo\"\n"
            f"example_good: \"ok()\\n\"\nexample_bad: \"ko()\\n\"\ncheck: {check}\n"
            f"severity: important\n")
    if rule_file is not None:
        text += f"rule_file: {rule_file}\n"
    if tested is not None:
        text += f"rule_tested: {str(tested).lower()}\n"
    return text + "---\nCorpo della pratica.\n"


def _rule_setup(root, folder=None, bpr="BPR-0001", rule_name="no-ko.yaml", **kw):
    folder = _project_catalog(root) if folder is None else folder
    (folder / "regole").mkdir(exist_ok=True)
    (folder / "regole" / rule_name).write_text(RULE_YAML, encoding="utf-8")
    entry = folder / f"{bpr}.md"
    entry.write_text(_mechanical(bpr, **kw), encoding="utf-8")
    return entry


def _semgrep_out(*paths):
    return json.dumps({"results": [{"check_id": "no-ko", "path": p, "start": {"line": 1}}
                                   for p in paths], "errors": []})


def _meta(entry):
    return read_entry(entry)


def test_rule_passes(project_root, monkeypatch):
    entry = _rule_setup(project_root)
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    ok, details = practice_rules.test_rule(project_root, "BPR-0001")
    assert ok is True and details == []
    argv, cwd = fake.calls[0]
    assert "--metrics=off" in argv and "--json" in argv and "--config" in argv
    assert "good.py" in argv and "bad.py" in argv
    limit = [a for a in argv if a.startswith("--max-target-bytes=")]
    assert len(limit) == 1 and int(limit[0].split("=")[1]) > practices.MAX_INPUT_BYTES
    assert not cwd.is_relative_to(project_root)  # cartella temporanea
    assert not cwd.exists()  # e poi tolta
    meta, body = _meta(entry)
    assert meta["rule_tested"] is True and body == "Corpo della pratica.\n"
    assert meta["rule_file"] == "buone-pratiche/regole/no-ko.yaml" and meta["id"] == "BPR-0001"


SPEC_RULE = "buone-pratiche/regole/BPR-0051.semgrep.yml"  # forma dello spec 00 §3.5


@pytest.mark.parametrize("where", ["project", "general"])
def test_rule_spec_form(project_root, monkeypatch, where):
    folder = _project_catalog(project_root) if where == "project" else _general_catalog()
    entry = _rule_setup(project_root, folder=folder, bpr="BPR-0051",
                        rule_name="BPR-0051.semgrep.yml", rule_file=SPEC_RULE)
    FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    ok, details = practice_rules.test_rule(project_root, "BPR-0051")
    assert ok is True and details == []
    assert _meta(entry)[0]["rule_tested"] is True
    item = next(p for p in practices.catalog(project_root)[0] if p["id"] == "BPR-0051")
    assert practice_rules.rule_path(item) == folder / "regole" / "BPR-0051.semgrep.yml"
    assert item["rule_tested"] is True


def test_rule_general_memory_entry(project_root, monkeypatch):
    entry = _rule_setup(project_root, folder=_general_catalog())
    assert not (project_root / ".team-memory" / "conoscenza").exists()
    FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    ok, _ = practice_rules.test_rule(project_root, "BPR-0001")
    assert ok is True and _meta(entry)[0]["rule_tested"] is True


@pytest.mark.parametrize("spec", [
    {"returncode": 4, "stderr": "invalid pattern"},
    {"returncode": 5, "stderr": "invalid yaml"},
    {"returncode": 7, "stderr": "invalid config"},
    {"returncode": 8, "stderr": "invalid language"},
    {"stdout": json.dumps({"results": [], "errors": [
        {"level": "error", "type": "Rule parse error", "message": "x"}]})},
    {"stdout": json.dumps({"results": [], "errors": [
        {"level": "error", "type": ["InvalidRuleSchemaError", "x"], "message": "x"}]})},
    # M11: un esempio che non si analizza e un difetto del contenuto (S9), non dello strumento
    {"stdout": json.dumps({"results": [], "errors": [
        {"level": "error", "type": "Syntax error", "message": "x"}]})},
    {"stdout": json.dumps({"results": [], "errors": [
        {"level": "error", "type": ["PartialParsing", "x"], "message": "x"}]})},
    {"stdout": json.dumps({"results": [], "errors": [
        {"level": "error", "type": "Lexical error", "message": "x"}]})},
])
def test_rule_broken_rule_fails(project_root, monkeypatch, spec):
    entry = _rule_setup(project_root, tested=True)
    FakeRunner(monkeypatch).set("semgrep", **spec)
    ok, details = practice_rules.test_rule(project_root, "BPR-0001")
    assert ok is False and _codes(details) == ["RULE_INVALID"]
    assert _meta(entry)[0]["rule_tested"] is False


def test_rule_ascii_ids_only(project_root):
    entry = _rule_setup(project_root)
    arabic = "BPR-٠٠٠٢"
    (entry.parent / f"{arabic}.md").write_text(_mechanical(arabic), encoding="utf-8")
    items, details = practices.catalog(project_root)
    assert [p["id"] for p in items] == ["BPR-0001"] and details == []
    for value in (arabic, "BPR-١٢٣٤"):
        with pytest.raises(AvtError) as exc:
            practice_rules.test_rule(project_root, value)
        assert exc.value.code == "ARGS_INVALID"


def test_rule_path_too_long(project_root):
    entry = _rule_setup(project_root)
    item = {"path": str(entry), "rule_file": "buone-pratiche/" + "a" * 600}
    with pytest.raises(AvtError) as exc:
        practice_rules.rule_path(item)
    assert exc.value.code == "RULE_FILE_INVALID"


def test_rule_fails(project_root, monkeypatch):
    entry = _rule_setup(project_root, tested=True)
    FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("good.py", "bad.py"))
    ok, details = practice_rules.test_rule(project_root, "BPR-0001")
    assert ok is False and _codes(details) == ["RULE_TEST_FAILED"]
    assert _meta(entry)[0]["rule_tested"] is False
    _rule_setup(project_root, tested=True)
    FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out())  # nulla sul file sbagliato
    ok, details = practice_rules.test_rule(project_root, "BPR-0001")
    assert ok is False and _codes(details) == ["RULE_TEST_FAILED"]
    assert _meta(entry)[0]["rule_tested"] is False


@pytest.mark.parametrize("kw", [{"check": "judgment"}, {"rule_file": None}])
def test_rule_not_applicable(project_root, monkeypatch, kw):
    entry = _rule_setup(project_root, **kw)
    before = entry.read_bytes()
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == "RULE_NOT_APPLICABLE" and exc.value.status == "fail"
    assert fake.calls == [] and entry.read_bytes() == before


def test_rule_tool_missing(project_root, monkeypatch):
    entry = _rule_setup(project_root, tested=True)
    before = entry.read_bytes()
    FakeRunner(monkeypatch)  # semgrep non preparato: mancante
    ok, details = practice_rules.test_rule(project_root, "BPR-0001")
    assert ok is None and _codes(details) == ["TOOL_NOT_INSTALLED"]
    assert entry.read_bytes() == before


@pytest.mark.parametrize("spec,code", [
    ({"timed_out": True, "returncode": None}, "TOOL_TIMEOUT"),
    ({"returncode": 2, "stderr": "boom"}, "TOOL_ERROR"),
    ({"returncode": None, "stderr": "Avvio non riuscito"}, "TOOL_ERROR"),
    ({"stdout": "non json"}, "TOOL_ERROR"),
    ({"stdout": "[]"}, "TOOL_ERROR"),
    ({"stdout": _semgrep_out("bad.py"), "truncated": True}, "TOOL_ERROR"),
    ({"stdout": '{"results": [], "errors": [{"level": "error", "message": "x"}]}'},
     "TOOL_ERROR"),
    ({"stdout": '{"results": [], "errors": [{"level": "error", "type": "Timeout"}]}'},
     "TOOL_ERROR"),
])
def test_rule_tool_error_writes_nothing(project_root, monkeypatch, spec, code):
    entry = _rule_setup(project_root, tested=True)
    before = entry.read_bytes()
    FakeRunner(monkeypatch).set("semgrep", **spec)
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == code and exc.value.status == "error"
    assert entry.read_bytes() == before


@pytest.mark.parametrize("rule_file", [
    "../fuori.yaml", "buone-pratiche/../fuori.yaml", "fuori.yaml",
    "regole/no-ko.yaml",  # relativo alla cartella del catalogo: non è la forma dello spec
    "buone-pratiche/regole/manca.yaml", "buone-pratiche/regole", "buone-pratiche"])
def test_rule_file_invalid(project_root, monkeypatch, rule_file):
    entry = _rule_setup(project_root, rule_file=rule_file)
    base = entry.parent.parent
    (base / "fuori.yaml").write_text(RULE_YAML, encoding="utf-8")
    (base / "regole").mkdir(exist_ok=True)
    (base / "regole" / "no-ko.yaml").write_text(RULE_YAML, encoding="utf-8")
    before = entry.read_bytes()
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == "RULE_FILE_INVALID" and exc.value.status == "fail"
    assert fake.calls == [] and entry.read_bytes() == before


def test_rule_file_absolute_outside(project_root, monkeypatch, tmp_path):
    outside = tmp_path / "fuori.yaml"
    outside.write_text(RULE_YAML, encoding="utf-8")
    _rule_setup(project_root, rule_file=f"'{outside.as_posix()}'")
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == "RULE_FILE_INVALID" and fake.calls == []


def test_rule_file_link(project_root, monkeypatch, tmp_path):
    outside = tmp_path / "fuori"
    outside.mkdir()
    (outside / "no-ko.yaml").write_text(RULE_YAML, encoding="utf-8")
    entry = _rule_setup(project_root, rule_file="buone-pratiche/collegate/no-ko.yaml")
    _link_dir(outside, entry.parent / "collegate")
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == "RULE_FILE_INVALID" and fake.calls == []


def test_rule_file_too_large(project_root, monkeypatch):
    entry = _rule_setup(project_root)
    with open(entry.parent / "regole" / "no-ko.yaml", "wb") as f:
        f.truncate(practices.MAX_INPUT_BYTES + 1)
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == "INPUT_TOO_LARGE" and fake.calls == []


def test_rule_unknown_practice(project_root):
    _rule_setup(project_root)
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0099")
    assert exc.value.code == "PRACTICE_NOT_FOUND" and exc.value.status == "fail"
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "../BPR-0001")
    assert exc.value.code == "ARGS_INVALID"


def test_rule_language_extension(project_root, monkeypatch):
    _rule_setup(project_root, applies_to=("django", "typescript", "python"))
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.ts"))
    ok, _ = practice_rules.test_rule(project_root, "BPR-0001")
    assert ok is True and "good.ts" in fake.calls[0][0]
    _rule_setup(project_root, applies_to=("django",))
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == "RULE_NOT_APPLICABLE"


@pytest.mark.parametrize("args", [
    ["generate", "--practice", "../x"],
    ["generate", "--practice", "BPR-1"],
    ["generate"],
    ["altro", "--practice", "BPR-0001"],
])
def test_rule_args(project_root, run_script, args):
    entry = _rule_setup(project_root)
    before = entry.read_bytes()
    code, out = run_script(RULE, *args)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert entry.read_bytes() == before


def test_rule_script(project_root, run_script):
    entry = _rule_setup(project_root, tested=True)
    config = project_root / ".team-memory" / "config"
    config.mkdir(parents=True)
    (config / "project.yaml").write_text(
        "tools:\n  semgrep: [semgrep-che-non-esiste-avt]\n", encoding="utf-8")
    before = entry.read_bytes()
    code, out = run_script(RULE, "generate", "--practice", "BPR-0001")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "TOOL_NOT_INSTALLED"
    assert out["practice"] == "BPR-0001" and out["rule_tested"] is None
    assert entry.read_bytes() == before
    entry.write_text(_mechanical("BPR-0001", check="judgment"), encoding="utf-8")
    code, out = run_script(RULE, "generate", "--practice", "BPR-0001")
    assert code == 1 and out["details"][0]["code"] == "RULE_NOT_APPLICABLE"


def test_rule_args_invalid_from_runner_is_error(project_root, monkeypatch):
    """S16: un argomento rifiutato da `tools.run` (lanciatore .cmd) arriva come `error`."""
    from avt import tools
    entry = _rule_setup(project_root)
    before = entry.read_bytes()
    real = tools.run
    monkeypatch.setattr(tools, "run", lambda argv, cwd, t, env=None:
                        real(["semgrep.cmd", "a&b"], cwd, t, env))
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == "ARGS_INVALID" and exc.value.status == "error"
    assert entry.read_bytes() == before


def _tools_config(root, semgrep):
    import yaml
    config = root / ".team-memory" / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "project.yaml").write_text(yaml.safe_dump({"tools": {"semgrep": semgrep}}),
                                         encoding="utf-8")


@pytest.mark.parametrize("command", [
    ["semgrep", "--config", "p/python"], ["semgrep", "p/python"],
    ["python", "-m", "--config"], ["--config", "x", "semgrep"]])
def test_rule_declared_command_with_flags_refused(project_root, monkeypatch, command):
    """I4: practice-rule usa le stesse regole di sast per `tools.semgrep`: niente opzioni
    proprie (un registro remoto aggirerebbe le regole solo locali)."""
    entry = _rule_setup(project_root)
    before = entry.read_bytes()
    _tools_config(project_root, command)
    fake = FakeRunner(monkeypatch).set("semgrep").set("python")
    with pytest.raises(AvtError) as exc:
        practice_rules.test_rule(project_root, "BPR-0001")
    assert exc.value.code == "CONFIG_INVALID" and exc.value.status == "error"
    assert fake.calls == [] and entry.read_bytes() == before


def test_rule_relative_program_resolved_from_root(project_root, monkeypatch):
    from pathlib import Path
    _rule_setup(project_root)
    _tools_config(project_root, ["bin/semgrep"])
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    ok, _ = practice_rules.test_rule(project_root, "BPR-0001")
    program = Path(fake.calls[0][0][0])
    assert ok is True and program.is_absolute()
    assert program.resolve() == (project_root / "bin" / "semgrep").resolve()


def test_rule_disables_nosem(project_root, monkeypatch):
    """S11: un `# nosemgrep` nell'esempio giusto non deve far superare la prova."""
    _rule_setup(project_root)
    fake = FakeRunner(monkeypatch).set("semgrep", stdout=_semgrep_out("bad.py"))
    practice_rules.test_rule(project_root, "BPR-0001")
    assert "--disable-nosem" in fake.calls[0][0]


def test_catalog_non_regular_entry_unreadable(project_root, monkeypatch):
    """M5: una voce del catalogo che non e un file regolare non si apre (una FIFO bloccherebbe)."""
    import os
    import stat as _stat
    folder = _project_catalog(project_root)
    (folder / "BPR-0001.md").write_text(_practice("BPR-0001", ["python"]), encoding="utf-8")
    (folder / "BPR-0002.md").write_text(_practice("BPR-0002", ["python"]), encoding="utf-8")
    real = os.lstat

    def fake(path, *a, **k):
        info = real(path, *a, **k)
        if os.path.basename(os.fspath(path)) == "BPR-0002.md":
            return os.stat_result((_stat.S_IFIFO | 0o644,) + tuple(info)[1:10], {
                k: getattr(info, k, 0) for k in ('st_file_attributes', 'st_reparse_tag')})
        return info
    monkeypatch.setattr(os, "lstat", fake)
    items, details, _ = practices.catalog_report(project_root)
    assert [p["id"] for p in items] == ["BPR-0001"]
    bad = [d for d in details if d.code == "PRACTICE_UNREADABLE"]
    assert len(bad) == 1 and "regolare" in bad[0].message


def test_lesson_file_ascii_digits_only():
    """M10: solo cifre ASCII: cifre di altri alfabeti non fanno un nome di lezione."""
    assert practices._LESSON_FILE.fullmatch("LES-0001.md")
    assert practices._LESSON_FILE.fullmatch("LES-\u0661\u0662\u0663\u0664.md") is None


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="os.mkfifo assente")
def test_brief_size_fifo_argument(project_root, run_script):
    os.mkfifo(project_root / "pipe")
    code, out = run_script(SIZE, "--file", "pipe")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "INPUT_UNREADABLE"
