"""`staleness.py`: voci di conoscenza scadute o senza data."""
import os
import time
import tracemalloc

import pytest

from avt import paths, staleness

SCRIPT = "skills/external-knowledge/scripts/staleness.py"


def _knw(number, *, general=True, status="active", drop=(), **fields):
    meta = {"schema_version": 1, "id": f"KNW-{number:04d}", "type": "knowledge", "level": "general",
            "author": "KnowledgeCurator", "created": '"2026-10-01T10:00:00+02:00"', "status": status,
            "kind": "version", "subject": "fastapi", "statement": "ultima stabile 0.121",
            "source_urls": '["https://pypi.org/project/fastapi/"]', "checked": "2026-10-01",
            "expires": "2026-10-31", **fields}
    text = "".join(f"{k}: {v}\n" for k, v in meta.items() if k not in drop)
    folder = paths.area_path(None if general else ROOT[0], "conoscenza", general=general, create=True)
    path = folder / f"{meta['id']}.md"
    path.write_text(f"---\n{text}---\n", encoding="utf-8")
    return path


ROOT = [None]


@pytest.fixture(autouse=True)
def _root(project_root):
    ROOT[0] = project_root


def test_fresh(run_script):
    _knw(1)
    _knw(2, general=False)
    code, data = run_script(SCRIPT)
    assert code == 0 and data["checked"] == 2 and data["items"] == []


@pytest.mark.parametrize("fields", [
    {"expires": "2026-10-16"}, {"drop": ["checked"]}, {"drop": ["expires"], "checked": "2026-09-16"},
    {"checked": "2026-08-01", "expires": "2027-01-01"},  # `expires` troppo lontana
    {"checked": "2026-12-01"},  # controllata nel futuro
    {"checked": "ieri"}, {"expires": "mai"}, {"checked": "[1]"}, {"checked": "2026"}])
def test_stale(run_script, fields):
    _knw(1)
    _knw(2, **fields)
    code, data = run_script(SCRIPT)
    assert code == 1 and [d["code"] for d in data["details"]] == ["STALE_ENTRIES"]
    assert [i["id"] for i in data["items"]] == ["KNW-0002"] and data["items"][0]["reason"]


@pytest.mark.parametrize("fields", [
    {}, {"expires": "2026-10-17"}, {"drop": ["expires"], "checked": "2026-09-17"},
    {"checked": '"2026-10-01T10:00:00+02:00"'}, {"checked": "2026-10-01T10:00:00+02:00"}])
def test_not_stale(run_script, fields):
    _knw(1, **fields)
    assert run_script(SCRIPT)[0] == 0


def test_max_age(run_script, local_parameter):
    _knw(1)
    assert run_script(SCRIPT, "--max-age-days", "16")[0] == 0
    assert run_script(SCRIPT, "--max-age-days", "15")[0] == 1
    assert run_script(SCRIPT, "--max-age-days", "0")[0] == 2
    local_parameter("knowledge.max_age_days", 10)
    assert run_script(SCRIPT)[0] == 1


def test_closed_entries_do_not_count(run_script):
    _knw(1)
    _knw(2, status="obsolete", expires="2020-01-01")
    _knw(3, status="proposed", expires="2020-01-01")
    code, data = run_script(SCRIPT)
    assert code == 1 and [i["id"] for i in data["items"]] == ["KNW-0003"]


def test_nothing_to_check(run_script):
    code, data = run_script(SCRIPT)
    assert code == 3 and data["details"][0]["code"] == "NO_FILES"


@pytest.mark.parametrize("text", ["", "niente", "---\nx: [\n---\n", "---\nchecked: 2026-13-45\n---\n",
                                  "---\n- 1\n---\n", "---\nid: KNW-0002\ntype: risk\n---\n",
                                  pytest.param("x" * (5 * 1024 * 1024 + 1), id="enorme")])
def test_unreadable_is_not_fresh(run_script, text):
    _knw(1)
    _knw(2).write_text(text, encoding="utf-8")
    code, data = run_script(SCRIPT)
    assert code == 1 and data["details"][0]["severity"] == "error"


def test_link_is_not_read(run_script, tmp_path):
    outside = tmp_path / "fuori.md"
    outside.write_text("---\nsegreto: x\n---\n", encoding="utf-8")
    path = _knw(1)
    path.unlink()
    try:
        os.symlink(outside, path)
    except OSError:
        pytest.skip("collegamenti non permessi")
    code, data = run_script(SCRIPT)
    assert code == 1 and data["details"][0]["code"] == "FILE_SKIPPED"


def test_uppercase_suffix_is_read(run_script):
    path = _knw(1, expires="2020-01-01")
    path.rename(path.with_name("KNW-0001.MD"))
    assert run_script(SCRIPT)[0] == 1


def test_subfolder_is_declared(run_script):
    path = _knw(1)
    (path.parent / "vecchie").mkdir()
    _knw(2, expires="2020-01-01").rename(path.parent / "vecchie" / "KNW-0002.md")
    code, data = run_script(SCRIPT)
    assert code == 0 and [(d["code"], d["severity"]) for d in data["details"]] == [
        ("FILE_SKIPPED", "warning")]


def _bomb(levels=7):
    """Alias annidati: poche righe, 10**levels valori se qualcuno li espande."""
    lines = ["l0: &l0 [x, x, x, x, x, x, x, x, x, x]"]
    lines += [f"l{i}: &l{i} [" + ", ".join([f"*l{i - 1}"] * 10) + "]" for i in range(1, levels)]
    return "\n".join(lines) + "\n"


def _bounded(call):
    """Il risultato di `call`, che non deve espandere gli alias: poca memoria e poco tempo."""
    start = time.perf_counter()
    tracemalloc.start()
    try:
        return call()
    finally:
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert peak < 20_000_000 and time.perf_counter() - start < 10


@pytest.mark.parametrize("field", ["checked", "expires", "subject", "kind"])
def test_aliases_are_not_expanded(project_root, field):
    path = _knw(1, drop=[field])
    text = path.read_text(encoding="utf-8")
    path.write_text(f"---\n{_bomb()}{field}: *l6\n{text[4:]}", encoding="utf-8")
    status, details, _ = _bounded(lambda: staleness.check(project_root))
    assert status == "fail" and [d.code for d in details] == ["INPUT_TOO_LARGE"]
