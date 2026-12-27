"""`service-map.py` e `infracost-adapter.py`."""
import json
import os
import sys

import pytest
import yaml

from avt import infracost, servicemap, tools
from avt.errors import AvtError
from avt.result import Detail
from fakes import FakeRunner

MAP = "skills/cloud-platform/scripts/service-map.py"
COST = "skills/cloud-platform/scripts/infracost-adapter.py"
NEW = {"currency": "USD", "summary": {"projects": 1, "resources": 2, "total_monthly_cost": "12.345"},
       "projects": [{"project_name": "a", "resources": [
           {"name": "x", "is_supported": True}, {"name": "y", "is_supported": True}]}]}
OLD = {"version": "0.2", "currency": "EUR", "totalMonthlyCost": "7.3",
       "summary": {"totalDetectedResources": 3, "totalUnsupportedResources": 0},
       "projects": [{"name": "a", "metadata": {}}]}


# ---------------------------------------------------------------- servizi

def test_table_is_well_formed():
    rows = servicemap.load()
    assert len({row["id"] for row in rows}) == len(rows) >= 20
    for row in rows:
        assert set(row) <= {"id", "name", "note", *servicemap.PROVIDERS}
        assert row["name"]
        for provider in servicemap.PROVIDERS:
            assert all(isinstance(s, str) and s for s in row[provider])


@pytest.mark.parametrize("service,source,target,expected", [
    ("Amazon S3", "aws", "gcp", "Cloud Storage"), ("s3", "aws", "azure", "Azure Blob Storage"),
    ("  LAMBDA ", "aws", "gcp", "Cloud Run functions"), ("Pub/Sub", "gcp", "aws", "Amazon SNS"),
    ("Key Vault", "azure", "aws", "AWS Secrets Manager"),
    ("Google Cloud Storage", "gcp", "aws", "Amazon S3"), ("Google Cloud Run", "gcp", "aws", "AWS Fargate"),
    ("Google Cloud SQL", "gcp", "aws", "Amazon RDS"), ("Google Cloud Tasks", "gcp", "aws", "Amazon SQS"),
    ("Google Cloud Pub/Sub", "gcp", "aws", "Amazon SNS"),
    ("Azure Kubernetes Service (AKS)", "azure", "aws", "Amazon EKS")])
def test_equivalents(service, source, target, expected):
    status, extra, details = servicemap.find(service, source, target)
    assert (status, details) == ("pass", [])
    assert expected in [s for m in extra["matches"] for s in m["services"]]


def test_unknown_service_is_declared():
    for service in ("Servizio Inventato", "", "x" * 10_000):
        status, extra, details = servicemap.find(service, "aws", "gcp")
        assert (status, [d.code for d in details]) == ("not_run", ["SERVICE_UNKNOWN"])
        assert extra["matches"] == [] and len(details[0].message) < 500


def test_no_equivalent():
    status, _, details = servicemap.find("AWS Device Farm", "aws", "azure")
    assert status == "pass" and [(d.code, d.severity) for d in details] == [
        ("NO_EQUIVALENT", "warning")]


def test_map_script(run_script, project_root):
    code, out = run_script(MAP, "--root", str(project_root), "--service", "S3", "--from", "aws", "--to", "gcp")
    assert (code, out["status"]) == (0, "pass")
    code, out = run_script(MAP, "--root", str(project_root), "--service", "S3", "--from", "aws", "--to", "aws")
    assert (code, out["details"][0]["code"]) == (2, "ARGS_INVALID")


# ---------------------------------------------------------------- infracost

@pytest.fixture
def iac(project_root):
    (project_root / "iac").mkdir()
    (project_root / "iac/main.tf").write_text("# vuoto", encoding="utf-8")
    return project_root


def _codes(details):
    return [d.code for d in details]


def test_missing_tool_is_not_run(iac, monkeypatch):
    FakeRunner(monkeypatch)
    status, _, details = infracost.estimate(iac, "iac")
    assert (status, _codes(details)) == ("not_run", ["TOOL_NOT_INSTALLED"])


def test_estimate(iac, monkeypatch):
    fake = FakeRunner(monkeypatch).set("infracost", stdout=json.dumps(NEW))
    status, extra, details = infracost.estimate(iac, "iac")
    assert (status, _codes(details)) == ("pass", ["COST_ESTIMATE"])
    assert extra["cost"] == {"monthly": "12.35", "currency": "USD"}
    assert fake.argvs("infracost") == [
        ["infracost", "scan", str(iac / "iac"), "--json", "--no-color"]]


def test_older_versions_use_breakdown(iac, monkeypatch):
    calls = []

    def run(argv, cwd, timeout_s, env=None):
        calls.append(argv)
        assert not [k for k in env if "KEY" in k or "TOKEN" in k]
        old = argv[1] == "breakdown"
        return tools.ToolRun("infracost", argv, 0 if old else 1, json.dumps(OLD) if old else "",
                             "" if old else 'Error: unknown command "scan"', False, False, False, 0)
    monkeypatch.setattr(tools, "run", run)
    status, extra, _ = infracost.estimate(iac, "iac")
    assert status == "pass" and extra["cost"] == {"monthly": "7.30", "currency": "EUR"}
    assert calls[1][1:] == ["breakdown", "--path", str(iac / "iac"), "--format", "json",
                            "--no-color"]


def test_incomplete_estimate_is_never_a_success(iac, monkeypatch):
    data = json.loads(json.dumps(NEW))
    data["projects"][0]["resources"][1]["is_supported"] = False
    old = {**OLD, "summary": {"totalDetectedResources": 3, "totalUnsupportedResources": 2}}
    counts = {**OLD, "summary": {"totalDetectedResources": 3,
                                 "unsupportedResourceCounts": {"aws_x": 2}}}
    for answer, unsupported in ((data, 1), (old, 2), (counts, 2)):
        FakeRunner(monkeypatch).set("infracost", stdout=json.dumps(answer))
        status, extra, details = infracost.estimate(iac, "iac")
        assert status == "not_run" and _codes(details) == ["COST_ESTIMATE", "COST_INCOMPLETE"]
        assert extra["cost"]["monthly"] and extra["unsupported"] == unsupported


def test_free_resources_do_not_count(iac, monkeypatch):
    free = {**OLD, "summary": {"totalDetectedResources": 3, "totalNoPriceResources": 2}}
    FakeRunner(monkeypatch).set("infracost", stdout=json.dumps(free))
    assert infracost.estimate(iac, "iac")[0] == "pass"


def test_partial_amount_is_in_the_summary():
    cost = {"monthly": "7.30", "currency": "EUR"}
    assert infracost.summary({"cost": cost, "unsupported": 0}) == "Stima: 7.30 EUR al mese"
    assert infracost.summary({"cost": cost, "unsupported": 2}) == (
        "Stima parziale: 7.30 EUR al mese, senza 2 risorse non prezzate")
    assert "non disponibile" in infracost.summary({"cost": None, "unsupported": 2})


@pytest.mark.parametrize("change", [
    {"errors": ["x"]}, {"diagnostics": [{"critical": True, "message": "x"}]},
    {"projects": [{"error": "x"}]}, {"projects": [{"diagnostics": [{"critical": True}]}]}])
def test_unread_projects_are_an_error(iac, monkeypatch, change):
    FakeRunner(monkeypatch).set("infracost", stdout=json.dumps({**NEW, **change}))
    status, _, details = infracost.estimate(iac, "iac")
    assert (status, _codes(details)) == ("error", ["TOOL_ERROR"])


@pytest.mark.parametrize("total", [None, "", "abc", "NaN", "-1", True, [], "1e999999"])
def test_no_total_is_never_a_success(iac, monkeypatch, total):
    data = {**NEW, "summary": {"total_monthly_cost": total}}
    FakeRunner(monkeypatch).set("infracost", stdout=json.dumps(data))
    status, extra, _ = infracost.estimate(iac, "iac")
    assert status in ("not_run", "error") and extra["cost"] is None


@pytest.mark.parametrize("answer", [
    {"returncode": 1, "stdout": json.dumps(NEW)}, {"stdout": ""}, {"stdout": "[]"},
    {"stdout": "{}"}, {"stdout": json.dumps(NEW), "truncated": True}, {"stdout": "[" * 100_000},
    {"stdout": json.dumps({**OLD, "projects": [{"metadata": {"errors": [{"message": "x"}]}}]})}])
def test_bad_output_is_an_error(iac, monkeypatch, answer):
    FakeRunner(monkeypatch).set("infracost", **answer)
    status, _, details = infracost.estimate(iac, "iac")
    assert (status, _codes(details)) == ("error", ["TOOL_ERROR"])


def test_timeout_and_login(iac, monkeypatch):
    fake = FakeRunner(monkeypatch).set("infracost", returncode=None, timed_out=True)
    assert _codes(infracost.estimate(iac, "iac")[2]) == ["TOOL_TIMEOUT"]
    fake.set("infracost", returncode=1, stderr="failed to log in: not logged in ico-SEGRETO")
    status, _, details = infracost.estimate(iac, "iac")
    assert (status, _codes(details)) == ("not_run", ["TOOL_NOT_CONFIGURED"])
    fake.set("infracost", returncode=1, stderr="boom ico-SEGRETO")
    assert "SEGRETO" not in infracost.estimate(iac, "iac")[2][0].message


def test_nothing_is_sent_without_iac(project_root, monkeypatch):
    (project_root / "iac").mkdir()
    fake = FakeRunner(monkeypatch).set("infracost", stdout=json.dumps(NEW))
    status, _, details = infracost.estimate(project_root, "iac")
    assert (status, _codes(details), fake.calls) == ("not_run", ["NO_FILES"], [])
    for arg, code in (("assente", "PATH_NOT_FOUND"), ("..", "INPUT_OUTSIDE_ROOT")):
        with pytest.raises(AvtError) as exc:
            infracost.estimate(project_root, arg)
        assert exc.value.code == code


def test_linked_folder_is_refused(iac, tmp_path):
    try:
        os.symlink(iac / "iac", iac / "link", target_is_directory=True)
    except OSError:
        pytest.skip("collegamenti non disponibili")
    with pytest.raises(AvtError) as exc:
        infracost.estimate(iac, "link")
    assert exc.value.code == "INPUT_UNREADABLE"


def test_cost_script_with_a_fake_tool(iac, run_script):
    package = iac / "finto"
    package.mkdir()
    (package / "infracost_finto.py").write_text(
        f"import os\nprint({json.dumps(NEW)!r})\n", encoding="utf-8")
    cfg = iac / ".team-memory/config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump(
        {"tools": {"infracost": [sys.executable, "-m", "infracost_finto"]}}), encoding="utf-8")
    env = {"PYTHONPATH": str(package), "INFRACOST_API_KEY": "ico-SEGRETO"}
    code, out = run_script(COST, "--path", "iac", env=env)
    assert (code, out["status"]) == (0, "pass"), out
    assert "SEGRETO" not in json.dumps(out)
    code, out = run_script(COST)
    assert (code, out["details"][0]["code"]) == (2, "ARGS_INVALID")


@pytest.mark.parametrize("data", [
    {"currency": "USD", "projects": [], "totalMonthlyCost": "0"},
    {"currency": "USD", "projects": [{"resources": []}], "summary": {"total_monthly_cost": "0"}}])
def test_nothing_read_is_not_a_zero_cost(iac, monkeypatch, data):
    FakeRunner(monkeypatch).set("infracost", stdout=json.dumps(data))
    status, extra, details = infracost.estimate(iac, "iac")
    assert (status, extra["cost"], _codes(details)) == ("not_run", None, ["COST_INCOMPLETE"])


def test_unread_project_is_an_error(iac, monkeypatch):
    data = {**NEW, "projects": [{"errors": [{"message": "x"}], "resources": []}]}
    FakeRunner(monkeypatch).set("infracost", stdout=json.dumps(data))
    assert _codes(infracost.estimate(iac, "iac")[2]) == ["TOOL_ERROR"]


@pytest.mark.parametrize("text,code", [
    ("module registry: unauthorized for private git repo", "TOOL_ERROR"),
    ("No INFRACOST_API_KEY environment variable is set", "TOOL_NOT_CONFIGURED"),
    ("run `infracost auth login`", "TOOL_NOT_CONFIGURED"), ("Invalid API key", "TOOL_NOT_CONFIGURED")])
def test_only_infracost_login_is_a_configuration_problem(iac, monkeypatch, text, code):
    FakeRunner(monkeypatch).set("infracost", returncode=1, stderr=text)
    assert _codes(infracost.estimate(iac, "iac")[2]) == [code]


def test_skipped_files_are_reported(iac, monkeypatch):
    FakeRunner(monkeypatch).set("infracost", stdout=json.dumps(NEW))
    real = infracost.bounded_walk

    def walk(*args, skipped, **kwargs):
        skipped.append(Detail("FILE_SKIPPED", "warning", "Collegamento non seguito", "iac/x.tf"))
        return real(*args, skipped=skipped, **kwargs)
    monkeypatch.setattr(infracost, "bounded_walk", walk)
    status, _, details = infracost.estimate(iac, "iac")
    assert status == "pass" and "FILE_SKIPPED" in _codes(details)
