import shutil
from pathlib import Path

import pytest

from avt import contracts

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = PLUGIN_ROOT / "tests" / "fixtures" / "waves" / "wave-03-ordini.md"
SCRIPT = "skills/contract-first/scripts/contracts-check.py"


def _setup(root, text=None, contracts_present=("db-sessione-v1.md", "auth-v2.yaml")):
    waves = root / "docs" / "waves"
    waves.mkdir(parents=True)
    dest = waves / "wave-03-ordini.md"
    if text is None:
        shutil.copy(FIXTURE, dest)
    else:
        dest.write_text(text, encoding="utf-8", newline="\n")
    cdir = root / ".team-memory" / "progetto" / "contratti"
    cdir.mkdir(parents=True)
    for name in contracts_present:
        (cdir / name).write_text("x\n", encoding="utf-8")
    return waves


def _fixture_text():
    return FIXTURE.read_text(encoding="utf-8")


def test_available_takes_highest_version(tmp_path):
    _setup(tmp_path, contracts_present=("auth-v2.yaml", "auth-v3.yaml", "db-sessione-v1.md", "note.txt"))
    assert contracts.available(tmp_path) == {"auth": 3, "db-sessione": 1}


def test_available_without_folder(tmp_path):
    assert contracts.available(tmp_path) == {}


def test_all_cited(tmp_path):
    waves = _setup(tmp_path)
    assert contracts.check(tmp_path, waves) == []


def test_missing_citation(tmp_path):
    text = _fixture_text().replace(
        "- `auth.deps.require_role(role: str)` (W02-T01) [contratto: auth-v2]",
        "- `auth.deps.require_role(role: str)` (W02-T01)")
    waves = _setup(tmp_path, text)
    details = contracts.check(tmp_path, waves)
    assert [d.code for d in details] == ["CONTRACT_MISSING"]
    assert "require_role" in details[0].message
    assert details[0].where == "wave-03-ordini.md"


def test_missing_citation_in_uses_of_other_wave(tmp_path):
    text = _fixture_text().replace("  * Usa: `get_session()` (W01-T03) [contratto: db-sessione-v1]",
                                   "  * Usa: `get_session()` (W01-T03)")
    waves = _setup(tmp_path, text)
    details = contracts.check(tmp_path, waves)
    assert [(d.code, d.where) for d in details] == [("CONTRACT_MISSING", "W03-T01")]


def test_missing_file(tmp_path):
    waves = _setup(tmp_path, contracts_present=("db-sessione-v1.md",))
    details = contracts.check(tmp_path, waves)
    assert details and all(d.code == "CONTRACT_MISSING" for d in details)
    assert all("auth-v2" in d.message for d in details)


def test_superseded(tmp_path):
    waves = _setup(tmp_path, contracts_present=("db-sessione-v1.md", "auth-v2.yaml", "auth-v3.yaml"))
    details = contracts.check(tmp_path, waves)
    assert details and all(d.code == "CONTRACT_VERSION_MISMATCH" for d in details)
    assert all("auth-v2" in d.message and "auth-v3" in d.message for d in details)


def test_same_wave_use_needs_no_contract(tmp_path):
    text = _fixture_text().replace("  * Usa: `get_session()` (W01-T03) [contratto: db-sessione-v1]",
                                   "  * Usa: `list_orders(page)` (W03-T02)")
    waves = _setup(tmp_path, text)
    assert contracts.check(tmp_path, waves) == []


def test_cli_pass(run_script, project_root):
    _setup(project_root)
    code, out = run_script(SCRIPT, "--root", str(project_root), "check", "--waves", "docs/waves/")
    assert code == 0 and out["status"] == "pass"


def test_cli_fail(run_script, project_root):
    _setup(project_root, contracts_present=())
    code, out = run_script(SCRIPT, "--root", str(project_root), "check", "--waves", "docs/waves/")
    assert code == 1 and out["details"][0]["code"] == "CONTRACT_MISSING"


def test_cli_no_waves(run_script, project_root):
    (project_root / "docs" / "waves").mkdir(parents=True)
    code, out = run_script(SCRIPT, "--root", str(project_root), "check", "--waves", "docs/waves/")
    assert code == 3 and out["details"][0]["code"] == "NO_WAVES"


def test_cli_invalid_wave(run_script, project_root):
    waves = _setup(project_root)
    (waves / "wave-09-rotta.md").write_text("niente front matter\n", encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", str(project_root), "check", "--waves", "docs/waves/")
    assert code == 1 and out["details"][0]["code"] == "WAVE_INVALID"


@pytest.mark.parametrize("producer", ["da W01-T03", "W01-T03", "[W01-T03]", "(W٠١-T٠٣)"])
def test_other_wave_producer_without_parentheses_needs_contract(tmp_path, producer):
    text = _fixture_text().replace("  * Usa: `get_session()` (W01-T03) [contratto: db-sessione-v1]",
                                   f"  * Usa: `get_session()` {producer}")
    waves = _setup(tmp_path, text)
    details = contracts.check(tmp_path, waves)
    assert [(d.code, d.where) for d in details] == [("CONTRACT_MISSING", "W03-T01")]
