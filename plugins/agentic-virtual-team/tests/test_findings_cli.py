import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from avt import entries, findings
from avt.paths import area_path

SCRIPT = "skills/review-protocol/scripts/findings.py"

SAMPLE = {
    "level": "project", "author": "SecuritySAST", "reviewer": "SecuritySAST",
    "wave": "W03", "task": "W03-T02", "severity": "important", "category": "injection",
    "file": "src/ordini/repository.py", "line": 88,
    "evidence": "Query costruita concatenando order_id",
    "tool_result": "semgrep:rule-id", "suggested_fix": "Usare parametri della query",
    "confidence": 0.9, "status": "open", "resolution": None, "duplicate_of": None,
}


def _dir(root):
    return area_path(root, "rilievi", create=True)


def _file(tmp_path, data, name="r.yaml"):
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return str(path)


def _codes(out):
    return [d["code"] for d in out["details"]]


def _nothing_written(root):
    d = area_path(root, "rilievi")
    return (not d.exists() or not list(d.iterdir())) and \
        not (area_path(root, "stato") / "ids.json").exists()


def _store(root, number, **extra):
    fid = f"FND-{number:04d}"
    meta = {"schema_version": 1, "id": fid, "type": "finding",
            "created": f"2026-10-17T10:{number % 60:02d}:00+02:00", **SAMPLE, **extra}
    entries.write_entry(_dir(root) / f"{fid}.md", meta, "")
    return fid


def test_add_and_validate(project_root, run_script, tmp_path):
    code, out = run_script(SCRIPT, "validate", _file(tmp_path, SAMPLE))
    assert code == 0 and out["status"] == "pass"
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, SAMPLE))
    assert code == 0 and out["id"] == "FND-0001"
    assert out["path"].endswith("rilievi/FND-0001.md")
    meta, _ = entries.read_entry(_dir(project_root) / "FND-0001.md")
    assert meta["type"] == "finding" and meta["status"] == "open" and meta["schema_version"] == 1
    assert meta["id"] == "FND-0001" and str(meta["created"]).startswith("2026-10-17T10:00:00")
    assert entries.validate_entry(meta, project_root) == []
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, SAMPLE))
    assert out["id"] == "FND-0002"
    assert len(findings.load(project_root)) == 2


def test_add_defaults_and_stdin(project_root):
    data = {k: v for k, v in SAMPLE.items() if k not in ("status", "resolution", "duplicate_of")}
    data["type"] = "finding"
    data["schema_version"] = 1
    data["created"] = "2000-01-01T00:00:00+00:00"
    proc = subprocess.run(
        [sys.executable, str(Path(__file__).resolve().parent.parent / SCRIPT), "--root",
         str(project_root), "add", "--file", "-"], input=yaml.safe_dump(data),
        capture_output=True, text=True, encoding="utf-8")
    out = json.loads(proc.stdout)
    assert proc.returncode == 0 and out["id"] == "FND-0001"
    meta, _ = entries.read_entry(_dir(project_root) / "FND-0001.md")
    assert meta["status"] == "open" and meta["duplicate_of"] is None
    assert str(meta["created"]).startswith("2026-10-17T10:00:00")  # lo assegna lo script


def test_add_rejects_id_and_foreign_type(project_root, run_script, tmp_path):
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, {**SAMPLE, "id": "FND-0099"}))
    assert code != 0 and "ARGS_INVALID" in _codes(out)
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, {**SAMPLE, "type": "lesson"}))
    assert code != 0 and "ARGS_INVALID" in _codes(out)
    assert _nothing_written(project_root)


@pytest.mark.parametrize("change,expected", [
    ({"evidence": ""}, "EVIDENCE_MISSING"),
    ({"evidence": ["a", "b"]}, "EVIDENCE_MISSING"),
    ({"file": ""}, "LOCATION_MISSING"),
    ({"file": ["x"]}, "LOCATION_MISSING"),
    ({"line": 0}, "LOCATION_MISSING"),
    ({"line": "88"}, "LOCATION_MISSING"),
    ({"line": True}, "LOCATION_MISSING"),
    ({"line": None}, "LOCATION_MISSING"),
    ({"line": None, "category": ["api-design"]}, "LOCATION_MISSING"),
    ({"severity": "blocker"}, "SEVERITY_INVALID"),
    ({"severity": ["critical"]}, "SEVERITY_INVALID"),
    ({"status": "closed"}, "SCHEMA_INVALID"),
])
def test_validate_codes(project_root, run_script, tmp_path, change, expected):
    data = {**SAMPLE, **change}
    code, out = run_script(SCRIPT, "validate", _file(tmp_path, data))
    assert code == 1 and out["status"] == "fail"
    assert expected in _codes(out)
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, data))
    assert code == 1 and expected in _codes(out)
    assert _nothing_written(project_root)  # niente file e nessun ID consumato
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, SAMPLE, "ok.yaml"))
    assert out["id"] == "FND-0001"


def test_validate_no_line_for_design_findings(project_root, run_script, tmp_path):
    data = {**SAMPLE, "line": None, "category": "api-design"}
    code, out = run_script(SCRIPT, "validate", _file(tmp_path, data))
    assert code == 0, out
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, data))
    assert code == 0
    meta, _ = entries.read_entry(_dir(project_root) / "FND-0001.md")
    assert meta["line"] is None
    code, out = run_script(SCRIPT, "validate", str(_dir(project_root) / "FND-0001.md"))
    assert code == 0 and out["status"] == "pass"


def test_validate_stored_entry(project_root, run_script):
    _store(project_root, 1)
    code, out = run_script(SCRIPT, "validate", str(_dir(project_root) / "FND-0001.md"))
    assert code == 0 and out["status"] == "pass"


def test_validate_missing_and_garbage(project_root, run_script, tmp_path):
    code, out = run_script(SCRIPT, "validate", "nope.yaml")
    assert code == 1 and "INPUT_NOT_FOUND" in _codes(out)
    path = tmp_path / "l.yaml"
    path.write_text("- a\n- b\n", encoding="utf-8")
    code, out = run_script(SCRIPT, "validate", str(path))
    assert code == 1 and "INPUT_INVALID" in _codes(out)


def test_list_filters_and_cap(project_root, run_script):
    for n in range(1, 1201):
        _store(project_root, n, task="W01-T01", wave="W01",
               status="parked" if n % 100 == 0 else "open")
    _store(project_root, 1201, task="W01-T02", wave="W01")
    code, out = run_script(SCRIPT, "list", "--task", "W01-T01")
    assert code == 0
    assert len(out["findings"]) == 1000 and out["total"] == 1200
    assert out["findings"][0]["id"] == "FND-0001"
    code, out = run_script(SCRIPT, "list", "--task", "W01-T01", "--status", "parked")
    assert out["total"] == 12 and len(out["findings"]) == 12
    code, out = run_script(SCRIPT, "list", "--task", "W01-T02", "--wave", "W01")
    assert [f["id"] for f in out["findings"]] == ["FND-1201"]
    code, out = run_script(SCRIPT, "list", "--task", "W01-T02", "--wave", "W02")
    assert out["total"] == 0 and out["findings"] == []


@pytest.mark.parametrize("extra", [["--task", "../x"], ["--task", "W01-T01", "--status", "bad"],
                                   ["--task", "W01-T01", "--wave", "x"], []])
def test_list_args_invalid(project_root, run_script, extra):
    code, out = run_script(SCRIPT, "list", *extra)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_list_skips_unreadable_entries_with_warning(project_root, run_script):
    _store(project_root, 1)
    d = _dir(project_root)
    (d / "FND-0002.md").write_text("niente frontmatter", encoding="utf-8")
    (d / "FND-0003.md").write_bytes(b"#" * (5 * 1024 * 1024 + 1))
    _store(project_root, 4, task="W09-T09")
    code, out = run_script(SCRIPT, "list", "--task", "W03-T02")
    assert code == 0 and out["status"] == "pass"
    assert [f["id"] for f in out["findings"]] == ["FND-0001"] and out["total"] == 1
    skipped = [x for x in out["details"] if x["code"] == "FINDING_SKIPPED"]
    assert sorted(x["where"] for x in skipped) == ["FND-0002.md", "FND-0003.md"]
    assert all(x["severity"] == "warning" for x in skipped)
    assert "2" in out["summary"]
    # il caricamento dei cancelli resta fail-closed
    with pytest.raises(Exception):
        findings.load(project_root)


def test_list_skipped_warnings_are_capped(project_root, run_script):
    d = _dir(project_root)
    for n in range(1, 1102):
        (d / f"FND-{n:04d}.md").write_text("x", encoding="utf-8")
    code, out = run_script(SCRIPT, "list", "--task", "W03-T02")
    assert code == 0 and len(out["details"]) <= 1001
    assert out["details"][-1]["code"] == "DETAILS_TRUNCATED"


@pytest.mark.parametrize("resolution", ["a\n— b", "rinviato\r\n— motivo", "solo testo", " — x"])
def test_set_status_resolution_one_line(project_root, run_script, resolution):
    fid = _store(project_root, 1)
    code, out = run_script(SCRIPT, "set-status", "--id", fid, "--status", "parked",
                           "--resolution", resolution)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


@pytest.mark.parametrize("res", ["rinviato - fuori ambito", "rinviato – fuori ambito"])
def test_set_status_resolution_other_dashes(project_root, run_script, res):
    fid = _store(project_root, 1)
    code, out = run_script(SCRIPT, "set-status", "--id", fid, "--status", "rejected",
                           "--resolution", res)
    assert code == 0


def test_set_status_clears_stale_resolution(project_root, run_script):
    fid = _store(project_root, 1)
    path = _dir(project_root) / f"{fid}.md"
    run_script(SCRIPT, "set-status", "--id", fid, "--status", "parked",
               "--resolution", "rinviato — fuori ambito")
    run_script(SCRIPT, "set-status", "--id", fid, "--status", "addressed")
    assert entries.read_entry(path)[0]["resolution"] is None


def test_args_invalid_is_exit_2_everywhere(project_root, run_script, tmp_path):
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, {**SAMPLE, "id": "FND-0099"}))
    assert code == 2 and out["status"] == "error" and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "add", "--file", _file(tmp_path, {**SAMPLE, "type": "lesson"}))
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_validate_md_must_be_inside_root(project_root, run_script, tmp_path):
    outside = tmp_path / "FND-0001.md"
    entries.write_entry(outside, {"schema_version": 1, "id": "FND-0001", "type": "finding",
                                  "created": "2026-10-17T10:00:00+02:00", **SAMPLE}, "")
    for arg in (str(outside), "../FND-0001.md"):
        code, out = run_script(SCRIPT, "validate", arg)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID", arg


def test_set_status_rules(project_root, run_script):
    fid = _store(project_root, 1)
    path = _dir(project_root) / f"{fid}.md"
    code, out = run_script(SCRIPT, "set-status", "--id", fid, "--status", "parked")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "set-status", "--id", fid, "--status", "parked",
                           "--resolution", "senza trattino")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert entries.read_entry(path)[0]["status"] == "open"
    code, out = run_script(SCRIPT, "set-status", "--id", fid, "--status", "parked",
                           "--resolution", "rinviato — fuori ambito")
    assert code == 0 and out["status"] == "pass"
    meta, _ = entries.read_entry(path)
    assert meta["status"] == "parked" and meta["resolution"] == "rinviato — fuori ambito"
    assert meta["file"] == SAMPLE["file"]
    code, out = run_script(SCRIPT, "set-status", "--id", fid, "--status", "addressed")
    assert code == 0 and entries.read_entry(path)[0]["status"] == "addressed"
    code, out = run_script(SCRIPT, "set-status", "--id", fid, "--status", "weird")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "set-status", "--id", "FND-0042", "--status", "addressed")
    assert code == 1 and out["details"][0]["code"] == "FINDING_NOT_FOUND"


def test_set_status_duplicate_and_bad_id(project_root, run_script):
    first = _store(project_root, 1)
    dup = _store(project_root, 2, duplicate_of=first)
    code, out = run_script(SCRIPT, "set-status", "--id", dup, "--status", "addressed")
    assert code == 1 and out["details"][0]["code"] == "FINDING_IS_DUPLICATE"
    assert entries.read_entry(_dir(project_root) / f"{dup}.md")[0]["status"] == "open"
    for bad in ("../x", "ADR-0001", "FND-1", "FND-0001/../x", ""):
        code, out = run_script(SCRIPT, "set-status", "--id", bad, "--status", "addressed")
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID", bad


def test_add_yaml_bomb(project_root, run_script, tmp_path):
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    for i in range(1, 12):
        lines.append(f"a{i}: &a{i} [" + ", ".join([f"*a{i - 1}"] * 10) + "]")
    path = tmp_path / "bomb.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    code, out = run_script(SCRIPT, "add", "--file", str(path))
    assert code == 1 and "INPUT_TOO_LARGE" in _codes(out)
    assert _nothing_written(project_root)


def test_add_oversized_file(project_root, run_script, tmp_path):
    path = tmp_path / "big.yaml"
    path.write_bytes(b"#" * (5 * 1024 * 1024 + 1))
    code, out = run_script(SCRIPT, "add", "--file", str(path))
    assert code == 1 and "INPUT_TOO_LARGE" in _codes(out)


def test_add_alias_expansion_on_write_is_refused(project_root, run_script, tmp_path):
    # pochi nodi ma una stringa lunga ripetuta da alias: il testo scritto supererebbe il tetto
    big = "x" * 100_000
    data = f"long_text: &s \"{big}\"\n" + "".join(f"c{i}: *s\n" for i in range(60))
    base = yaml.safe_dump(SAMPLE, allow_unicode=True, sort_keys=False)
    path = tmp_path / "alias.yaml"
    path.write_text(base + data, encoding="utf-8")
    code, out = run_script(SCRIPT, "add", "--file", str(path))
    assert code == 1 and "INPUT_TOO_LARGE" in _codes(out)
    assert _nothing_written(project_root)


def test_long_text_is_clipped_in_messages(project_root, run_script, tmp_path):
    data = {**SAMPLE, "status": "x" * 5000}
    code, out = run_script(SCRIPT, "validate", _file(tmp_path, data))
    assert code == 1
    assert all(len(d["message"]) < 600 for d in out["details"])


def test_check_function_non_mapping():
    assert findings.check([], Path(".")) != []
