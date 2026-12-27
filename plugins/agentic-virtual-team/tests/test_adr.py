import json
from pathlib import Path

import pytest

from avt import adr, entries
from avt.errors import AvtError
from avt.paths import area_path

SCRIPT = "skills/architecture-design/scripts/adr.py"
SECTIONS = ["## Contesto", "## Decisione", "## Alternative considerate", "## Conseguenze"]


def _adr_dir(root):
    return area_path(root, "adr", create=True)


def _write(root, number, status="proposed", **extra):
    adr_id = f"ADR-{number:04d}"
    meta = {"schema_version": 1, "id": adr_id, "type": "adr", "level": "project",
            "author": "ArchitectureModeling", "created": "2026-10-16T09:00:00+02:00",
            "status": status, "requirements": [], **extra}
    entries.write_entry(_adr_dir(root) / f"{adr_id}.md", meta, f"# {adr_id} — Titolo {number}\n")
    return _adr_dir(root) / f"{adr_id}.md"


def _snapshot(root):
    d = _adr_dir(root)
    return {p.name: p.read_bytes() for p in sorted(d.iterdir())}


def test_new_adr(project_root, run_script):
    code, out = run_script(SCRIPT, "new", "--title", "Monolite modulare",
                           "--requirements", "REQ-0014,NFR-0004")
    assert code == 0 and out["status"] == "pass"
    assert out["id"] == "ADR-0001" and out["path"].endswith("progetto/adr/ADR-0001.md")
    path = _adr_dir(project_root) / "ADR-0001.md"
    meta, body = entries.read_entry(path)
    assert meta["status"] == "proposed" and meta["author"] == "ArchitectureModeling"
    assert meta["requirements"] == ["REQ-0014", "NFR-0004"]
    assert meta["type"] == "adr" and meta["level"] == "project" and meta["schema_version"] == 1
    assert str(meta["created"]).startswith("2026-10-17T10:00:00")
    assert entries.validate_entry(meta, project_root) == []
    assert body.splitlines()[0] == "# ADR-0001 — Monolite modulare"
    positions = [body.index(s) for s in SECTIONS]
    assert positions == sorted(positions)
    code, out = run_script(SCRIPT, "new", "--title", "Altro")
    assert out["id"] == "ADR-0002"
    assert entries.read_entry(_adr_dir(project_root) / "ADR-0002.md")[0]["requirements"] == []


@pytest.mark.parametrize("extra", [
    ["--title", ""], ["--title", "   "], ["--title", "a\nb"],
    ["--title", "T", "--requirements", "REQ-12"],
    ["--title", "T", "--requirements", "REQ-0001,"],
    ["--title", "T", "--requirements", "ADR-0001"],
])
def test_new_invalid(project_root, run_script, extra):
    code, out = run_script(SCRIPT, "new", *extra)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert list(_adr_dir(project_root).glob("*.md")) == []
    code, out = run_script(SCRIPT, "new", "--title", "Valido")
    assert out["id"] == "ADR-0001"  # nessun ID consumato


def test_new_skips_hand_written_ids(project_root, run_script):
    _write(project_root, 5)
    code, out = run_script(SCRIPT, "new", "--title", "Nuovo")
    assert out["id"] == "ADR-0006"


def test_list(project_root, run_script):
    _write(project_root, 2, status="active", requirements=["REQ-0001"])
    _write(project_root, 1, status="superseded", superseded_by="ADR-0002")
    (_adr_dir(project_root) / "ADR-0003.md").write_text("niente frontmatter", encoding="utf-8")
    code, out = run_script(SCRIPT, "list")
    assert code == 0 and out["status"] == "pass"
    assert [a["id"] for a in out["adrs"]] == ["ADR-0001", "ADR-0002"]
    assert out["adrs"][0] == {"id": "ADR-0001", "status": "superseded", "title": "Titolo 1",
                              "requirements": [], "supersedes": [], "superseded_by": "ADR-0002"}
    assert out["adrs"][1]["requirements"] == ["REQ-0001"]
    assert [(d["code"], d["severity"]) for d in out["details"]] == [("ADR_UNREADABLE", "warning")]


def test_list_empty(project_root, run_script):
    code, out = run_script(SCRIPT, "list")
    assert code == 0 and out["adrs"] == [] and out["details"] == []
    assert out["tool"] == "adr"


def test_supersede(project_root, run_script):
    _write(project_root, 1, status="active")
    _write(project_root, 2, status="proposed")
    code, out = run_script(SCRIPT, "supersede", "ADR-0001", "--by", "ADR-0002")
    assert code == 0 and out["status"] == "pass"
    old, old_body = entries.read_entry(_adr_dir(project_root) / "ADR-0001.md")
    new, new_body = entries.read_entry(_adr_dir(project_root) / "ADR-0002.md")
    assert old["status"] == "superseded" and old["superseded_by"] == "ADR-0002"
    assert new["status"] == "proposed" and new["supersedes"] == ["ADR-0001"]
    assert old_body == "# ADR-0001 — Titolo 1\n" and new_body == "# ADR-0002 — Titolo 2\n"
    assert entries.validate_entry(old, project_root) == []
    assert entries.validate_entry(new, project_root) == []


def test_supersede_rules(project_root, run_script):
    _write(project_root, 1, status="active")
    _write(project_root, 2, status="proposed")
    _write(project_root, 4, status="active")
    _write(project_root, 5, status="superseded", superseded_by="ADR-0002")
    cases = [
        (["ADR-0001", "--by", "ADR-0003"], 1, "ADR_NOT_FOUND"),
        (["ADR-0003", "--by", "ADR-0002"], 1, "ADR_NOT_FOUND"),
        (["ADR-0001", "--by", "ADR-0004"], 1, "ADR_ACTIVE_IMMUTABLE"),
        (["ADR-0005", "--by", "ADR-0002"], 1, "ADR_ALREADY_SUPERSEDED"),
        (["ADR-0001", "--by", "ADR-0001"], 2, "ARGS_INVALID"),
    ]
    for args, exit_code, detail in cases:
        before = _snapshot(project_root)
        code, out = run_script(SCRIPT, "supersede", *args)
        assert (code, out["details"][0]["code"]) == (exit_code, detail), args
        assert _snapshot(project_root) == before, args


def test_supersede_without_adr_folder(project_root, run_script):
    code, out = run_script(SCRIPT, "supersede", "ADR-0001", "--by", "ADR-0002")
    assert code == 1 and out["details"][0]["code"] == "ADR_NOT_FOUND"
    assert not area_path(project_root, "adr").exists()


def test_supersede_unreadable_file_changes_nothing(project_root, run_script):
    _write(project_root, 1, status="active")
    (_adr_dir(project_root) / "ADR-0002.md").write_text("rotto", encoding="utf-8")
    before = _snapshot(project_root)
    code, out = run_script(SCRIPT, "supersede", "ADR-0001", "--by", "ADR-0002")
    assert code == 2 and out["details"][0]["code"] == "ADR_UNREADABLE"
    assert _snapshot(project_root) == before


BAD_IDS = [
    ("../../x", "ADR-0002"),
    ("ADR-0001", "ADR-0002/../../y"),
    ("ADR-0001/../../x", "ADR-0002"),
    ("ADR-0001\n", "ADR-0002"),
    ("REQ-0001", "ADR-0002"),
    ("ADR-0001", "DEC-0002"),
    ("adr-0001", "ADR-0002"),
]


@pytest.mark.parametrize("old,new", BAD_IDS)
def test_supersede_path_traversal(project_root, monkeypatch, old, new):
    """Review Focus 5: l'ID si controlla prima di costruire un percorso."""
    _write(project_root, 1, status="active")
    _write(project_root, 2, status="proposed")
    before = _snapshot(project_root)
    reads, writes = [], []
    orig_read, orig_write = Path.read_text, Path.write_text

    def spy_read(self, *a, **k):
        reads.append(self)
        return orig_read(self, *a, **k)

    def spy_write(self, *a, **k):
        writes.append(self)
        return orig_write(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", spy_read)
    monkeypatch.setattr(Path, "write_text", spy_write)
    with pytest.raises(AvtError) as exc:
        adr.supersede(project_root, old, new)
    monkeypatch.undo()
    assert exc.value.code == "ARGS_INVALID" and exc.value.status == "error"
    assert reads == [] and writes == []
    assert _snapshot(project_root) == before


def test_supersede_traversal_cli(project_root, run_script):
    _write(project_root, 2, status="proposed")
    for args in (["../../x", "--by", "ADR-0002"], ["ADR-0001", "--by", "ADR-0002/../../y"]):
        code, out = run_script(SCRIPT, "supersede", *args)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_check_id():
    assert adr.check_id("ADR-0012") == "ADR-0012"
    for bad in ("", "ADR-1", "ADR-0001.md", "REQ-0001", None, "ADR-0001 "):
        with pytest.raises(AvtError) as exc:
            adr.check_id(bad)
        assert exc.value.code == "ARGS_INVALID"


def test_output_is_json_object(project_root, run_script):
    code, out = run_script(SCRIPT, "list")
    json.dumps(out)


# ---- revisione finale ----

def _bomb_frontmatter(adr_id, status_ref="l9", levels=9):
    lines = ["---", "schema_version: 1", f"id: {adr_id}", "type: adr", "level: project",
             "author: ArchitectureModeling", 'created: "2026-10-16T09:00:00+02:00"',
             'a: &a "' + "x" * 300 + '"', "l0: &l0 [*a, *a, *a, *a, *a, *a, *a, *a, *a, *a]"]
    for i in range(1, levels + 1):
        lines.append(f"l{i}: &l{i} [" + ", ".join([f"*l{i - 1}"] * 10) + "]")
    lines += [f"status: *{status_ref}", f"superseded_by: *{status_ref}",
              "requirements: [" + ", ".join(["*a"] * 50) + ", REQ-0001, REQ-0001]",
              "supersedes: *l1", "---", f"# {adr_id} — " + "T" * 100_000, ""]
    return "\n".join(lines)


def test_list_ignores_aliased_structures_and_clips(project_root, run_script):
    (_adr_dir(project_root) / "ADR-0001.md").write_text(_bomb_frontmatter("ADR-0001"),
                                                        encoding="utf-8", newline="\n")
    (_adr_dir(project_root) / "ADR-0002.md").write_text(_bomb_frontmatter("ADR-0002", "a"),
                                                        encoding="utf-8", newline="\n")
    code, out = run_script(SCRIPT, "list")
    assert code == 0 and len(json.dumps(out)) < 5000
    first, second = out["adrs"]
    assert first["status"] is None and first["superseded_by"] is None
    assert first["requirements"] == ["REQ-0001"] and first["supersedes"] == []
    assert len(first["title"]) == 200 and len(second["status"]) == 200


def test_supersede_message_and_aliased_frontmatter_are_bounded(project_root):
    _write(project_root, 1)
    (_adr_dir(project_root) / "ADR-0002.md").write_text(_bomb_frontmatter("ADR-0002"),
                                                        encoding="utf-8", newline="\n")
    with pytest.raises(AvtError) as err:
        adr.supersede(project_root, "ADR-0001", "ADR-0002")
    assert err.value.code == "ADR_UNREADABLE" and len(str(err.value)) < 1000
    _write(project_root, 3, status={"x": "y" * 300_000})
    with pytest.raises(AvtError) as err:
        adr.supersede(project_root, "ADR-0001", "ADR-0003")
    assert err.value.code == "ADR_ACTIVE_IMMUTABLE" and len(str(err.value)) < 1000


def test_linked_adr_is_skipped(project_root, monkeypatch):
    linked = _write(project_root, 1)
    _write(project_root, 2)
    monkeypatch.setattr(adr.links, "is_link", lambda p: p == linked)
    adrs, details = adr.list_adrs(project_root)
    assert [a["id"] for a in adrs] == ["ADR-0002"]
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("ADR_UNREADABLE", "warning", "ADR-0001.md")]
    with pytest.raises(AvtError) as err:
        adr.supersede(project_root, "ADR-0001", "ADR-0002")
    assert err.value.code == "ADR_UNREADABLE"


def _alias_bomb(adr_id, copies=150):
    big = "x" * (1024 * 1024)
    return "\n".join(["---", "schema_version: 1", f"id: {adr_id}", "type: adr", "level: project",
                      "author: ArchitectureModeling", 'created: "2026-10-16T09:00:00+02:00"',
                      "status: proposed", "requirements: []", f'x: &a "{big}"',
                      "z: [" + ", ".join(["*a"] * copies) + "]", "---", f"# {adr_id} — T", ""])


def test_supersede_refuses_oversized_rendered_entry(project_root):
    import time
    _write(project_root, 1)
    (_adr_dir(project_root) / "ADR-0002.md").write_text(_alias_bomb("ADR-0002"),
                                                        encoding="utf-8", newline="\n")
    before = _snapshot(project_root)
    start = time.monotonic()
    with pytest.raises(AvtError) as err:
        adr.supersede(project_root, "ADR-0001", "ADR-0002")
    assert err.value.code == "INPUT_TOO_LARGE" and err.value.status == "fail"
    assert time.monotonic() - start < 10
    assert _snapshot(project_root) == before
    _write(project_root, 3)
    adr.supersede(project_root, "ADR-0001", "ADR-0003")
    assert "superseded" in (_adr_dir(project_root) / "ADR-0001.md").read_text(encoding="utf-8")


def test_oversized_adr_file_is_not_read(project_root):
    _write(project_root, 1)
    huge = _adr_dir(project_root) / "ADR-0002.md"
    huge.write_text("---\nid: ADR-0002\n---\n" + "a" * (5 * 1024 * 1024 + 10), encoding="utf-8")
    adrs, details = adr.list_adrs(project_root)
    assert [a["id"] for a in adrs] == ["ADR-0001"]
    assert [(d.code, d.severity, d.where) for d in details] == [
        ("ADR_UNREADABLE", "warning", "ADR-0002.md")]
    with pytest.raises(AvtError) as err:
        adr.supersede(project_root, "ADR-0001", "ADR-0002")
    assert err.value.code == "INPUT_TOO_LARGE" and err.value.status == "fail"


def test_list_reports_non_ascii_digits(project_root, run_script):
    """T8: un nome con cifre non ASCII si segnala, non sparisce dall'elenco."""
    _write(project_root, 1, status="active")
    (_adr_dir(project_root) / "ADR-000\uff11.md").write_text("x", encoding="utf-8")
    code, out = run_script(SCRIPT, "list")
    assert code == 0 and [a["id"] for a in out["adrs"]] == ["ADR-0001"]
    assert [(d["code"], d["severity"], d["where"]) for d in out["details"]] == [
        ("ADR_UNREADABLE", "warning", "ADR-000\uff11.md")]
    assert "cifre non ASCII" in out["details"][0]["message"]
    code, out = run_script(SCRIPT, "new", "--title", "Nuovo")
    assert out["id"] == "ADR-0002"


def _approval(root, number, answer="A", kind="approval"):
    folder = area_path(root, "approvazioni", create=True)
    entries.write_entry(folder / f"APR-{number:04d}.md", {
        "schema_version": 1, "id": f"APR-{number:04d}", "type": "approval", "level": "project",
        "author": "EngineeringManager", "created": "2026-10-17T09:00:00+02:00",
        "status": "pending" if answer is None else "answered", "kind": kind,
        "phase": "architettura", "question": "Approvi?", "answer": answer}, "")


def test_activate(project_root, run_script):
    _write(project_root, 1, requirements=["REQ-0001"])
    _approval(project_root, 1)
    code, out = run_script(SCRIPT, "activate", "ADR-0001", "--approval", "APR-0001")
    assert code == 0 and out["status"] == "pass", out
    meta, body = entries.read_entry(_adr_dir(project_root) / "ADR-0001.md")
    assert meta["status"] == "active" and meta["user_approved"] == "APR-0001"
    assert meta["requirements"] == ["REQ-0001"] and body.startswith("# ADR-0001 — Titolo 1")
    assert entries.validate_entry(meta, project_root) == []
    assert sorted(p.name for p in _adr_dir(project_root).iterdir()) == ["ADR-0001.md"]


def test_activate_rules(project_root, run_script):
    _write(project_root, 1)
    _write(project_root, 2, status="active")
    _write(project_root, 3, status="superseded", superseded_by="ADR-0002")
    _approval(project_root, 1)
    _approval(project_root, 2, answer=None)
    _approval(project_root, 3, answer="reject")
    _approval(project_root, 4, answer="ok", kind="notification")
    _approval(project_root, 5, kind="action")  # il sì a una scansione non approva un'architettura
    before = _snapshot(project_root)
    for adr_id, apr, exit_code, expected in [
            ("ADR-0002", "APR-0001", 1, "ADR_ACTIVE_IMMUTABLE"),
            ("ADR-0003", "APR-0001", 1, "ADR_ALREADY_SUPERSEDED"),
            ("ADR-0009", "APR-0001", 1, "ADR_NOT_FOUND"),
            ("ADR-1", "APR-0001", 2, "ARGS_INVALID"),
            ("ADR-0001", "APR-0002", 1, "APPROVAL_PENDING"),
            ("ADR-0001", "APR-0003", 1, "APPROVAL_NEGATIVE"),
            ("ADR-0001", "APR-0004", 1, "APPROVAL_NOT_FOUND"),
            ("ADR-0001", "APR-0005", 1, "APPROVAL_NOT_FOUND"),
            ("ADR-0001", "APR-0009", 1, "APPROVAL_NOT_FOUND"),
            ("ADR-0001", "../APR-0001", 1, "APPROVAL_NOT_FOUND")]:
        code, out = run_script(SCRIPT, "activate", adr_id, "--approval", apr)
        assert (code, out["details"][0]["code"]) == (exit_code, expected), (adr_id, apr)
    assert _snapshot(project_root) == before


def test_activated_adr_can_be_superseded(project_root, run_script):
    _write(project_root, 1)
    _write(project_root, 2)
    _approval(project_root, 1)
    assert run_script(SCRIPT, "activate", "ADR-0001", "--approval", "APR-0001")[0] == 0
    assert run_script(SCRIPT, "supersede", "ADR-0001", "--by", "ADR-0002")[0] == 0
    code, out = run_script(SCRIPT, "activate", "ADR-0002", "--approval", "APR-0001")
    assert code == 0
    assert entries.read_entry(_adr_dir(project_root) / "ADR-0002.md")[0]["supersedes"] == ["ADR-0001"]
