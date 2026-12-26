import json
import shutil
from pathlib import Path

import pytest
import yaml

from avt import findings, ledger, scheduler, trace, wavegate
from avt.errors import AvtError

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = PLUGIN_ROOT / "tests" / "fixtures" / "waves" / "wave-03-ordini.md"
SCRIPT = "skills/wave-exit-gate/scripts/wave-gate.py"
T0 = "2026-10-17T10:00:00+02:00"
T1 = "2026-10-17T11:00:00+02:00"
T2 = "2026-10-17T12:00:00+02:00"


def _tm(root):
    return root / ".team-memory"


def _at(monkeypatch, when):
    monkeypatch.setenv("AVT_NOW", when)


def _done(root, agent, task, status="DONE", started=T2):
    state = scheduler._load(root)
    state["done"].append({"agent": agent, "task": task, "status": status, "model": "sonnet",
                          "started": started, "finished": T2})
    scheduler._save(root, state)


def _finding(root, num, **fields):
    meta = {"type": "finding", "reviewer": "SecuritySAST", "wave": "W03", "task": "W03-T01",
            "severity": "important", "evidence": "x", "status": "open", "duplicate_of": None}
    meta.update(fields)
    d = _tm(root) / "rilievi"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"FND-{num:04d}.md").write_text(
        "---\n" + yaml.safe_dump(meta) + "---\ncorpo\n", encoding="utf-8")


def _ruling(root, subject, status="active"):
    d = _tm(root) / "progetto" / "decisioni"
    d.mkdir(parents=True, exist_ok=True)
    (d / "RUL-0001.md").write_text(
        "---\n" + yaml.safe_dump({"type": "ruling", "subject": subject, "status": status})
        + "---\n", encoding="utf-8")


def _tool(root, name, status, run_at=T0):
    d = _tm(root) / "stato" / "wave" / "W03.tools"
    d.mkdir(parents=True, exist_ok=True)
    data = {"tool": name, "status": status}
    if run_at is not None:
        data["run_at"] = run_at
    (d / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")


def _green(root, monkeypatch):
    waves = root / "docs" / "waves"
    waves.mkdir(parents=True)
    shutil.copy(FIXTURE, waves / "wave-03-ordini.md")
    _at(monkeypatch, T0)
    for task in ("W03-T01", "W03-T02"):
        ledger.append(root, task, "finish", ["DONE", "tests=5/5"])
        ledger.append(root, task, "complete", [])
    cfg = _tm(root) / "config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text(
        yaml.safe_dump({"name": "p", "checks": {"level3": ["pytest"]}}), encoding="utf-8")
    _tool(root, "pytest", "pass")
    for agent, suffix in wavegate.POST_CODE:
        _done(root, agent, f"W03-{suffix}")
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_ordini.py").write_text(
        "# REQ_0010\n# REQ-0011\ndef test_REQ_0012_x(): pass\n", encoding="utf-8")


@pytest.fixture
def green(project_root, monkeypatch):
    _green(project_root, monkeypatch)
    return project_root


def codes(root):
    return [d.code for d in wavegate.check(root, "W03")]


def _drop(root, agent):
    state = scheduler._load(root)
    state["done"] = [d for d in state["done"] if d["agent"] != agent]
    scheduler._save(root, state)


def test_green_wave(green):
    assert wavegate.check(green, "W03") == []


def test_task_not_complete(green):
    path = ledger.ledger_path(green, "W03")
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines()
             if "W03-T02 | complete" not in ln]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    details = wavegate.check(green, "W03")
    assert [(d.code, d.where) for d in details] == [("TASK_NOT_COMPLETE", "W03-T02")]


def test_tests_failing(green, monkeypatch):
    _at(monkeypatch, T1)
    ledger.append(green, "W03-T01", "finish", ["DONE", "tests=4/5"])
    details = wavegate.check(green, "W03")
    assert [(d.code, d.where) for d in details] == [("TESTS_FAILING", "W03-T01")]


def test_tool_fail_names_tool(green):
    _tool(green, "pytest", "fail")
    details = wavegate.check(green, "W03")
    assert [d.code for d in details] == ["TESTS_FAILING"]
    assert "pytest" in details[0].message


def test_blocking_finding(green):
    _finding(green, 2)
    details = wavegate.check(green, "W03")
    assert [(d.code, d.where) for d in details] == [("OPEN_BLOCKING_FINDING", "FND-0002")]


@pytest.mark.parametrize("fields", [{"duplicate_of": "FND-0001"}, {"severity": "minor"},
                                    {"status": "addressed"},
                                    {"wave": "W04", "task": "W04-T01"}])
def test_non_blocking_findings(green, fields):
    _finding(green, 2, **fields)
    assert codes(green) == []


def test_unreadable_finding(green):
    d = _tm(green) / "rilievi"
    d.mkdir(parents=True)
    (d / "FND-0003.md").write_text("senza frontmatter", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        wavegate.check(green, "W03")
    assert exc.value.code == "FINDING_INVALID"


def test_req_not_covered(green):
    (green / "tests" / "test_ordini.py").write_text(
        "# REQ_0010\ndef test_REQ_0012_x(): pass\n", encoding="utf-8")
    details = wavegate.check(green, "W03")
    assert [d.code for d in details] == ["REQ_NOT_COVERED"]
    assert "REQ-0011" in details[0].message


def test_req_in_non_test_file_does_not_cover(green):
    (green / "tests" / "test_ordini.py").write_text("# REQ_0010\n# REQ_0012\n", encoding="utf-8")
    (green / "notes.md").write_text("REQ-0011", encoding="utf-8")
    assert codes(green) == ["REQ_NOT_COVERED"]


def test_tools(green):
    (_tm(green) / "stato" / "wave" / "W03.tools" / "pytest.json").unlink()
    assert codes(green) == ["REQUIRED_TOOL_NOT_RUN"]
    _tool(green, "pytest", "not_run")
    assert codes(green) == ["REQUIRED_TOOL_NOT_RUN"]
    _tool(green, "pytest", "error")
    assert codes(green) == ["REQUIRED_TOOL_NOT_RUN"]
    (_tm(green) / "config" / "project.yaml").write_text(
        yaml.safe_dump({"name": "p", "checks": {"level3": []}}), encoding="utf-8")
    assert codes(green) == ["REQUIRED_TOOL_NOT_RUN"]


def test_tool_result_without_run_at_is_stale(green):
    _tool(green, "pytest", "pass", run_at=None)
    details = wavegate.check(green, "W03")
    assert [(d.code, d.where) for d in details] == [("REQUIRED_TOOL_NOT_RUN", "pytest")]
    assert "precedente all'ultimo complete" in details[0].message


def test_level3_result_older_than_last_complete(green, monkeypatch):
    """Il livello 3 passa, poi un task registra `complete`: il gate rifiuta finché il livello 3
    non gira di nuovo (I1)."""
    from avt import checks_wave
    from fakes import FakeRunner
    FakeRunner(monkeypatch).set("pytest")
    _at(monkeypatch, T1)
    status, _, _ = checks_wave.run_level3(green, None, "W03", 600)
    assert status.value == "pass" and codes(green) == []
    data = json.loads((_tm(green) / "stato/wave/W03.tools/pytest.json").read_text("utf-8"))
    assert data["run_at"] == T1
    _at(monkeypatch, T2)
    ledger.append(green, "W03-T01", "complete", [])
    details = wavegate.check(green, "W03")
    assert [(d.code, d.where) for d in details] == [("REQUIRED_TOOL_NOT_RUN", "pytest")]
    assert "precedente all'ultimo complete" in details[0].message
    checks_wave.run_level3(green, None, "W03", 600)
    assert codes(green) == []


def test_post_code_missing(green):
    _drop(green, "SecuritySAST")
    details = wavegate.check(green, "W03")
    assert [d.code for d in details] == ["POST_CODE_STEP_MISSING"]
    assert "SecuritySAST" in details[0].message


def test_post_code_started_before_last_complete(green):
    _drop(green, "SecuritySAST")
    _done(green, "SecuritySAST", "W03-post-code", started="2026-10-17T09:00:00+02:00")
    assert codes(green) == ["POST_CODE_STEP_MISSING"]


def test_post_code_without_started(green):
    _drop(green, "SecuritySAST")
    state = scheduler._load(green)
    state["done"].append({"agent": "SecuritySAST", "task": "W03-post-code", "status": "DONE"})
    scheduler._save(green, state)
    assert codes(green) == ["POST_CODE_STEP_MISSING"]


def test_post_code_skip_ruling(green):
    _drop(green, "SecuritySAST")
    _ruling(green, "salto:sviluppo:SecuritySAST")
    assert codes(green) == []
    _ruling(green, "salto:sviluppo:SecuritySAST", status="superseded")
    assert codes(green) == ["POST_CODE_STEP_MISSING"]


def test_post_code_blocked(green):
    _drop(green, "TestingRegression")
    _done(green, "TestingRegression", "W03-post-code", status="BLOCKED")
    assert codes(green) == ["POST_CODE_STEP_MISSING"]


def test_cli(green, run_script):
    code, out = run_script(SCRIPT, "--root", str(green), "check", "--wave", "W03")
    assert code == 0 and out["status"] == "pass" and out["details"] == []
    code, out = run_script(SCRIPT, "--root", str(green), "check", "--wave", "W09")
    assert code == 1 and out["details"][0]["code"] == "WAVE_NOT_FOUND"


def test_cli_fail_lists_details(green, run_script):
    _finding(green, 2)
    code, out = run_script(SCRIPT, "--root", str(green), "check", "--wave", "W03")
    assert code == 1 and out["status"] == "fail"
    assert out["details"][0]["code"] == "OPEN_BLOCKING_FINDING"


def test_findings_blocking_filters():
    items = [{"id": "a", "status": "open", "severity": "critical", "wave": "W01",
              "task": "W01-T01"},
             {"id": "b", "status": "open", "severity": "important", "wave": "W02",
              "task": "W02-T01"}]
    assert [i["id"] for i in findings.blocking(items)] == ["a", "b"]
    assert [i["id"] for i in findings.blocking(items, wave="W02")] == ["b"]
    assert [i["id"] for i in findings.blocking(items, task="W01-T01")] == ["a"]


def test_trace_refs_excludes_dirs(tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "test_x.py").write_text("REQ-0001", encoding="utf-8")
    (tmp_path / "test_y.py").write_text("NFR_0002 REQ-0003", encoding="utf-8")
    refs = trace.requirement_refs(tmp_path)
    assert set(refs) == {"NFR-0002", "REQ-0003"}
    assert refs["REQ-0003"] == ["test_y.py"]


def _write_wave(root, text):
    path = root / "docs" / "waves" / "wave-03-ordini.md"
    path.write_text(text, encoding="utf-8")


def test_zero_task_wave_fails(green):
    _write_wave(green, "---\ntype: wave\nid: W03\nrequirements: [REQ-0010]\n---\n"
                       "## Obiettivo\nNiente task.\n")
    details = wavegate.check(green, "W03")
    assert [(d.code, d.where) for d in details] == [("TASK_NOT_COMPLETE", "W03")]
    assert details[0].message == "nessun task nel file di wave"


def test_task_problems_are_wave_invalid(green):
    text = FIXTURE.read_text(encoding="utf-8").replace(
        "* **File:** crea `src/ordini/elenco.py`; modifica `src/ordini/router.py`; "
        "test `tests/ordini/test_elenco.py`", "* **File:** da definire")
    _write_wave(green, text)
    details = wavegate.check(green, "W03")
    assert [(d.code, d.where, d.severity) for d in details] == \
        [("WAVE_INVALID", "W03-T01", "error")]
    assert "campo File senza percorsi" in details[0].message


def test_task_requirement_not_in_frontmatter_must_be_covered(green):
    text = FIXTURE.read_text(encoding="utf-8").replace(
        "- **Requisiti:** REQ-0012", "- **Requisiti:** REQ-0012, REQ-0099")
    _write_wave(green, text)
    assert [(d.code, d.where) for d in wavegate.check(green, "W03")] == \
        [("REQ_NOT_COVERED", "REQ-0099")]


def test_malformed_heading_fails_the_gate(green, run_script):
    text = FIXTURE.read_text(encoding="utf-8").replace("### W03-T01 — Elenco ordini",
                                                       "### W03-T01 Elenco ordini")
    _write_wave(green, text)
    code, res = run_script(SCRIPT, "--root", str(green), "check", "--wave", "W03")
    assert code == 1 and res["details"][0]["code"] == "WAVE_INVALID"


@pytest.mark.parametrize("data", [b"---\nk: " + b"[" * 5000 + b"\n---\n",
                                  b"---\nk: \xff\xfe\n---\n"])
def test_hostile_finding_is_finding_invalid(green, data, run_script):
    """M3: un FND annidato o non UTF-8, da findings.load e dal gate: FINDING_INVALID, mai
    INTERNAL_ERROR."""
    d = _tm(green) / "rilievi"
    d.mkdir(parents=True)
    (d / "FND-0003.md").write_bytes(data)
    with pytest.raises(AvtError) as exc:
        findings.load(green)
    assert exc.value.code == "FINDING_INVALID"
    code, out = run_script(SCRIPT, "--root", str(green), "check", "--wave", "W03")
    assert [d["code"] for d in out["details"]] == ["FINDING_INVALID"] and code == 2


@pytest.mark.parametrize("level3", [
    [{"name": "con", "command": ["x"]}],                         # nome di dispositivo
    [{"command": ["x"]}],                                        # voce senza nome
    ["pytest", {"name": "PyTest", "command": ["x"]}],            # doppione di maiuscole
    ["pytest", "pytest"],
    "pytest"])
def test_level3_entries_validated_like_run_checks(green, level3):
    """M7: il gate legge `checks.level3` con le stesse regole di run-checks (entry_specs)."""
    (_tm(green) / "config" / "project.yaml").write_text(
        yaml.safe_dump({"name": "p", "checks": {"level3": level3}}), encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        wavegate.check(green, "W03")
    assert exc.value.code == "CONFIG_INVALID"


def test_non_ascii_digits_close_the_gate(green):
    """T8: rilievo, titolo di task e requisito con cifre non ASCII non passano in silenzio."""
    text = FIXTURE.read_text(encoding="utf-8")
    _write_wave(green, text.replace("- **Requisiti:** REQ-0012",
                                    "- **Requisiti:** REQ-0012, REQ-٠٠٩٩"))
    assert [(d.code, d.where) for d in wavegate.check(green, "W03")] == \
        [("REQ_NOT_COVERED", "REQ-٠٠٩٩")]
    _write_wave(green, text.replace("### W03-T01 — ", "### W٠٣-T٠١ — "))
    with pytest.raises(AvtError) as exc:
        wavegate.check(green, "W03")
    assert exc.value.code == "WAVE_INVALID"
    _write_wave(green, text)
    _finding(green, 2)
    d = _tm(green) / "rilievi"
    (d / "FND-0002.md").replace(d / "FND-٠٠٠٢.md")
    with pytest.raises(AvtError) as exc:
        wavegate.check(green, "W03")
    assert exc.value.code == "FINDING_INVALID"
