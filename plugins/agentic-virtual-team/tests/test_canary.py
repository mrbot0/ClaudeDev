"""Confronto canary (piano 2D, P4)."""
import json
import subprocess

import pytest
from test_releases import IMAGE, YES, ask, flow, settings, staged, start

from avt import canary, releases
from avt.errors import AvtError

SCRIPT = "skills/deployment-strategy/scripts/canary-analysis.py"


START, NOW = "2026-10-17T09:59:30+02:00", "2026-10-17T12:00:00+02:00"
ENVS = '{staging: "https://s.example.test", production: "https://app.example.com"}'


@pytest.fixture(autouse=True)
def opened(project_root, monkeypatch):
    """La 1.4.0 è in rilascio in produzione dalle 9:59:30; ora sono le 12."""
    subprocess.run(["git", "init", "-q", str(project_root)], check=True)
    settings(project_root, ENVS)
    flow(project_root)
    old = {"env": "production", "version": "1.3.0", "at": "2026-10-16T10:00:00+02:00"}  # prima c'era la 1.3.0
    (project_root / releases.LOG).write_text("".join(json.dumps({**old, **row}) + "\n" for row in (
        {"event": "start", "production": True, "approval": None, "migrations": [],
         "artifacts": [{"artifact": IMAGE, "digest": "a" * 64}]},
        {"event": "finish", "result": "ok"})), encoding="utf-8")
    monkeypatch.setenv("AVT_NOW", START)
    staged(project_root)
    assert start(project_root, approval=ask(project_root, YES)) == []
    monkeypatch.setenv("AVT_NOW", NOW)
    return project_root


def window(hour=10, requests=10_000, errors=10, p95=200, **other):
    return {"start": f"2026-10-17T{hour}:00:00+02:00", "end": f"2026-10-17T{hour}:05:00+02:00",
            "requests": requests, "errors": errors, "latency_p95": p95, **other}


@pytest.fixture
def run(project_root):
    def _run(new, old=None, env=None, **top):
        for name, version, windows in (("b", "1.3.0", old or [window()]), ("c", "1.4.0", new)):
            data = {"version": version, "latency_unit": "ms", "windows": windows}
            if name == "c":
                data.update(top)
            (project_root / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
        status, details, _ = canary.analyse(project_root, "b.json", "c.json", env)
        return status, [d.code for d in details]
    return _run


@pytest.mark.parametrize("changes,expected", [
    ({}, ("pass", [])),
    ({"errors": 60}, ("pass", [])),  # +0,5 punti esatti
    ({"errors": 61}, ("fail", ["ERROR_RATE_EXCEEDED"])),
    ({"p95": 240}, ("pass", [])),  # +20% esatto
    ({"p95": 240.1}, ("fail", ["LATENCY_EXCEEDED"])),
    ({"errors": 10_000, "p95": 900}, ("fail", ["ERROR_RATE_EXCEEDED", "LATENCY_EXCEEDED"])),
    ({"requests": 0, "errors": 0, "p95": None}, ("not_run", ["NOT_ENOUGH_DATA"])),
    ({"requests": 199, "errors": 0}, ("not_run", ["NOT_ENOUGH_DATA"])),
    ({"requests": 200, "errors": 0}, ("pass", []))])
def test_thresholds(run, changes, expected):
    assert run([window(**changes)]) == expected


def test_baseline_without_requests(run):
    assert run([window()], [window(requests=0, errors=0, p95=None)]) == ("not_run", ["NOT_ENOUGH_DATA"])


def test_an_exceeded_window_wins_over_a_missing_one(run):
    old = [window(10), window(11)]
    assert run([window(10, errors=900), window(11, requests=0, errors=0)], old)[0] == "fail"
    assert run([window(10), window(11, requests=0, errors=0)], old)[0] == "not_run"


@pytest.mark.parametrize("windows,top,expected", [
    ([], {}, "NOT_ENOUGH_DATA"),
    ([window(11)], {}, "WINDOWS_NOT_COMPARABLE"),
    ([window(10), window(11)], {}, "WINDOWS_NOT_COMPARABLE"),
    ([window()], {"version": "1.3.0"}, "WINDOWS_NOT_COMPARABLE"),
    ([window()], {"latency_unit": None}, "METRICS_INVALID"),
    ([window()], {"latency_unit": []}, "METRICS_INVALID"),
    ([window()], {"version": None}, "METRICS_INVALID"),
    ([window()], {"windows": None}, "METRICS_INVALID"),
    ([window(p95=None)], {}, "METRICS_INVALID"),
    ([window(p95=0)], {}, "METRICS_INVALID"),
    ([window(p95=float("nan"))], {}, "METRICS_INVALID"),
    ([window(p95=float("inf"))], {}, "METRICS_INVALID"),
    ([window(requests=-1)], {}, "METRICS_INVALID"),
    ([window(requests=True)], {}, "METRICS_INVALID"),
    ([window(errors=10_001)], {}, "METRICS_INVALID"),
    ([window(errors=None)], {}, "METRICS_INVALID"),
    ([window(start="2026-10-17T10:00:00")], {}, "METRICS_INVALID"),
    ([window(end="2026-10-17T09:00:00+02:00")], {}, "METRICS_INVALID"),
    ([window(), window()], {}, "METRICS_INVALID"),
    (["x"], {}, "METRICS_INVALID")])
def test_unusable_data_never_pass(run, windows, top, expected):
    assert run(windows, **top) == ("not_run", [expected])


def test_units_are_converted(run):
    assert run([window(p95=0.2)], latency_unit="s") == ("pass", [])
    assert run([window(p95=0.3)], latency_unit="s") == ("fail", ["LATENCY_EXCEEDED"])


@pytest.mark.parametrize("text", ["", "{", "[]", "[" * 100_000, "9" * 10_000],
                         ids=["vuoto", "aperto", "lista", "annidato", "numero"])
def test_malformed_file(project_root, text):
    (project_root / "b.json").write_text(text, encoding="utf-8")
    assert canary.analyse(project_root, "b.json", "b.json")[0] == "not_run"


@pytest.mark.parametrize("value", ["0", "-1", "50", ".nan"])
def test_threshold_that_does_not_protect(run, local_parameter, value):
    local_parameter("deploy.max_error_rate_increase", value)
    with pytest.raises(AvtError) as err:
        run([window()])
    assert err.value.code == "PARAMETER_INVALID"


@pytest.mark.parametrize("errors,p95,expected", [
    (500, 200, ("pass", [])),  # base al 5% esatto
    (501, 200, ("not_run", ["BASELINE_UNHEALTHY"])),
    (10_000, 200, ("not_run", ["BASELINE_UNHEALTHY"])),
    (501, 900, ("fail", ["BASELINE_UNHEALTHY", "LATENCY_EXCEEDED"]))])
def test_a_broken_baseline_proves_nothing(run, errors, p95, expected):
    assert run([window(errors=errors, p95=p95)], [window(errors=errors)]) == expected


def test_swapped_files_are_found_by_the_version(run, project_root):
    run([window()])
    status, details, _ = canary.analyse(project_root, "c.json", "b.json")
    assert (status, [d.code for d in details]) == ("not_run", ["WINDOWS_NOT_COMPARABLE"])
    assert "1.4.0" in details[0].message
    assert run([window()], version="1.4.1") == ("not_run", ["WINDOWS_NOT_COMPARABLE"])


def test_the_baseline_is_the_version_in_production(run, project_root):
    releases.finish(project_root, "ok")
    staged(project_root, "1.5.0")
    assert start(project_root, version="1.5.0", approval=ask(project_root, YES.replace("1.4.0", "1.5.0"))) == []
    late = {"start": "2026-10-17T12:00:00+02:00", "end": "2026-10-17T12:05:00+02:00"}

    def compare(old):
        (project_root / "b.json").write_text(json.dumps(
            {"version": old, "latency_unit": "ms", "windows": [window(**late)]}), encoding="utf-8")
        (project_root / "c.json").write_text(json.dumps(
            {"version": "1.5.0", "latency_unit": "ms", "windows": [window(**late)]}), encoding="utf-8")
        return canary.analyse(project_root, "b.json", "c.json")[0]
    import os
    os.environ["AVT_NOW"] = "2026-10-17T13:00:00+02:00"  # monkeypatch lo rimette a posto
    assert (compare("1.4.0"), compare("1.3.0")) == ("pass", "not_run")


@pytest.fixture
def history(run, project_root):
    """Il canary della 1.4.0 dopo i rilasci indicati, che il registro dà già in produzione."""
    def _history(*done, base="1.3.0", env="production", **window_of):
        path = project_root / releases.LOG
        row = {"env": env, "at": "2026-10-16T10:00:00+02:00"}
        rows = []
        for version, result in done:
            rows += [{**row, "event": "start", "version": version, "production": True, "approval": None,
                      "migrations": [], "artifacts": [{"artifact": IMAGE, "digest": "a" * 64}]},
                     {**row, "event": "finish", "version": version, "result": result}]
        kept = [line for line in path.read_text(encoding="utf-8").splitlines() if '"2026-10-16' not in line]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows) + "\n".join(kept) + "\n", encoding="utf-8")
        run([window(**window_of)])
        text = (project_root / "b.json").read_text(encoding="utf-8").replace("1.3.0", base)
        (project_root / "b.json").write_text(text, encoding="utf-8")
        status, details, _ = canary.analyse(project_root, "b.json", "c.json")
        return status, [(d.code, d.severity) for d in details]
    return _history


NOT_COMPARABLE = ("not_run", [("WINDOWS_NOT_COMPARABLE", "warning")])
UNVERIFIED = ("BASELINE_NOT_VERIFIED", "warning")


def test_the_baseline_is_not_a_version_taken_away(history):
    for result in ("rolled-back", "failed"):
        assert history(("1.3.0", result)) == NOT_COMPARABLE, result
        assert history(("1.2.0", "ok"), ("1.3.0", result)) == NOT_COMPARABLE, result
        assert history(("1.2.0", "ok"), ("1.3.0", result), base="1.2.0") == ("pass", [])
    assert history(("1.3.0", "ok"), ("1.3.0", "rolled-back"), ("1.3.0", "ok")) == ("pass", [])  # rimessa


def test_a_baseline_the_register_does_not_know(history):
    assert history() == ("pass", [UNVERIFIED])
    assert history(("1.2.0", "failed")) == ("pass", [UNVERIFIED])  # non si sa che cosa c'era prima
    assert history(("1.3.0", "rolled-back"), env="prod-us") == ("pass", [UNVERIFIED])  # un altro ambiente
    assert history(errors=9000)[0] == "fail"
    assert history(requests=0, errors=0) == ("not_run", [UNVERIFIED, ("NOT_ENOUGH_DATA", "warning")])


def test_the_baseline_after_a_late_rollback(run, project_root):
    releases.finish(project_root, "ok")
    for version in ("1.5.0", "1.6.0"):
        staged(project_root, version)
        assert start(project_root, version=version,
                     approval=ask(project_root, YES.replace("1.4.0", version))) == []
        if version == "1.5.0":
            releases.finish(project_root, "ok")
            releases.finish(project_root, "rolled-back", "production")
    assert releases.in_production(project_root)[1] == "1.4.0"


def test_without_an_open_release(run, project_root):
    releases.finish(project_root, "ok")
    assert run([window()]) == ("not_run", ["RELEASE_NOT_OPEN"])
    assert start(project_root, "staging", artifacts=[IMAGE]) == []  # in staging non c'è un canary
    assert run([window()]) == ("not_run", ["RELEASE_NOT_OPEN"])


def test_two_open_productions(run, project_root):
    settings(project_root, '{staging: "https://s.example.test", production: "https://app.example.com", '
                           'prod-us: "https://us.example.com"}')
    staged(project_root, "1.6.0")
    assert start(project_root, "prod-us", "1.6.0", approval=ask(
        project_root, "Pubblico?\ndeploy production: 1.6.0 prod-us <A>")) == []
    assert run([window()]) == ("not_run", ["RELEASE_NOT_OPEN"])
    assert run([window()], env="production") == ("pass", [])
    assert run([window()], env="prod-us") == ("not_run", ["WINDOWS_NOT_COMPARABLE"])


@pytest.mark.parametrize("start_at,end_at", [
    ("2001-01-01T10:00:00+02:00", "2001-01-01T10:05:00+02:00"),
    ("2026-10-17T09:59:29+02:00", "2026-10-17T10:05:00+02:00"),  # comincia prima del rilascio
    ("2026-10-17T11:58:00+02:00", "2026-10-17T12:00:01+02:00"),  # finisce nel futuro
    ("2026-10-17T10:00:00+02:00", "2026-10-17T10:00:59+02:00")])
def test_windows_of_this_release(run, start_at, end_at):
    windows = [window(start=start_at, end=end_at)]
    assert run(windows, windows) == ("not_run", ["WINDOWS_NOT_COMPARABLE"])


def test_the_shortest_window(run):
    windows = [window(start=START, end="2026-10-17T10:00:30+02:00")]
    assert run(windows, windows) == ("pass", [])


def test_minimum_requests_with_a_wide_threshold(run, local_parameter, project_root):
    path = project_root / ".team-memory/config/project.yaml"
    before = path.read_text(encoding="utf-8")
    local_parameter("deploy.max_error_rate_increase", "2.0")
    path.write_text(path.read_text(encoding="utf-8") + before.replace("schema_version: 1\n", ""), encoding="utf-8")
    few, enough = window(requests=99, errors=0), window(requests=100, errors=0)
    assert run([few], [few])[0] == "not_run" and run([enough], [enough])[0] == "pass"


@pytest.mark.parametrize("name,value,ok", [
    ("deploy.max_latency_increase", "0.5", True), ("deploy.max_latency_increase", "0.51", False),
    ("deploy.max_error_rate_increase", "2.0", True), ("deploy.max_error_rate_increase", "2.01", False)])
def test_limits_of_the_thresholds(run, local_parameter, project_root, name, value, ok):
    path = project_root / ".team-memory/config/project.yaml"
    before = path.read_text(encoding="utf-8")
    local_parameter(name, value)
    path.write_text(path.read_text(encoding="utf-8") + before.replace("schema_version: 1\n", ""), encoding="utf-8")
    if ok:
        assert run([window()])[0] == "pass"
    else:
        with pytest.raises(AvtError):
            run([window()])


def test_repeated_keys_are_refused(run, project_root):
    run([window()])
    path = project_root / "c.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"errors": 10', '"errors": 9000, "errors": 10'),
                    encoding="utf-8")
    status, details, _ = canary.analyse(project_root, "b.json", "c.json")
    assert (status, [d.code for d in details]) == ("not_run", ["METRICS_INVALID"])


def test_overlapping_windows(run):
    half = window(start="2026-10-17T10:03:00+02:00", end="2026-10-17T10:08:00+02:00")
    assert run([window(), half], [window(), half]) == ("not_run", ["METRICS_INVALID"])


def test_script(run, run_script):
    run([window(errors=61)])
    exit_code, out = run_script(SCRIPT, "--baseline", "b.json", "--canary", "c.json")
    assert exit_code == 1 and out["canary_version"] == "1.4.0" and out["min_requests"] == 200
    exit_code, out = run_script(SCRIPT, "--baseline", "manca.json", "--canary", "c.json")
    assert exit_code == 1 and out["details"][0]["code"] == "INPUT_NOT_FOUND"
    exit_code, out = run_script(SCRIPT, "--baseline", "../b.json", "--canary", "c.json")
    assert out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
