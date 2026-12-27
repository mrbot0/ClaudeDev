"""`cost-diff.py`: confronto tra due risultati di `infracost-adapter.py`."""
import json

import pytest

from avt import costdiff
from avt.errors import AvtError

SCRIPT = "skills/finops/scripts/cost-diff.py"


def _estimate(monthly="100.00", currency="EUR", path="infra/ambienti/staging", status="pass", **extra):
    return {"tool": "infracost-adapter", "version": "1.0.0", "status": status, "summary": "x", "details": [],
            "path": path, "cost": {"monthly": monthly, "currency": currency}, "unsupported": 0, **extra}


@pytest.fixture
def diff(project_root):
    def _diff(before, after):
        for name, data in (("a.json", before), ("b.json", after)):
            (project_root / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        status, extra, details = costdiff.compare(project_root, "a.json", "b.json")
        return status, extra, [d.code for d in details]
    return _diff


@pytest.mark.parametrize("before, after, status, percent", [
    ("100.00", "110.00", "pass", "10.00"),   # la soglia compresa non è un superamento
    ("100.00", "110.01", "fail", "10.01"),
    ("30000.00", "33000.01", "fail", "10.00"),  # l'arrotondamento non nasconde il superamento
    ("100.00", "80.00", "pass", "-20.00"),
    ("0.00", "0.00", "pass", "0.00"),
    ("0.00", "0.01", "fail", None),          # da zero la percentuale non esiste
    ("5.00", "0.00", "pass", "-100.00"),
])
def test_threshold(diff, before, after, status, percent):
    got, extra, codes = diff(_estimate(before), _estimate(after))
    assert (got, extra["percent"]) == (status, percent)
    assert codes == (["COST_INCREASE"] if status == "fail" else [])
    assert extra["threshold_percent"] == 10


def test_calibrated_threshold(diff, local_parameter):
    local_parameter("finops.alert_increase_percent", 30)
    assert diff(_estimate(), _estimate("125.00"))[0] == "pass"


@pytest.mark.parametrize("value", [".inf", "-.inf", ".nan", "-1"])
def test_threshold_that_would_hide_increases(diff, local_parameter, value):
    local_parameter("finops.alert_increase_percent", value)
    with pytest.raises(AvtError) as exc:
        diff(_estimate(), _estimate("900.00"))
    assert exc.value.code == "CONFIG_INVALID"


@pytest.mark.parametrize("after", [
    _estimate(currency="USD"), _estimate(path="infra/ambienti/produzione"), _estimate(status="not_run"),
    _estimate(status="error"), {**_estimate(), "cost": None}, _estimate(unsupported=2),
    {**_estimate(), "cost": {"yearly": "100.00", "currency": "EUR"}},
    {**_estimate(), "cost": {"monthly": "100.00", "hourly": "1.00", "currency": "EUR"}},
    {**_estimate(), "details": [{"code": "FILE_SKIPPED"}]}])
def test_not_comparable(diff, after):
    for pair in ((_estimate(), after), (after, _estimate())):
        status, extra, codes = diff(*pair)
        assert (status, codes) == ("not_run", ["COST_NOT_COMPARABLE"]) and extra["percent"] is None


@pytest.mark.parametrize("text", [
    "", "{", "[]", "[" * 100_000, json.dumps({**_estimate(), "tool": "altro"}),
    json.dumps(_estimate("1e9")), json.dumps(_estimate("-1.00")), json.dumps(_estimate(5)),
    json.dumps(_estimate(currency="euro")), json.dumps({**_estimate(), "path": None}),
    json.dumps({**_estimate(), "unsupported": True}), json.dumps({**_estimate(), "status": "ok"})], ids=lambda text: text[-20:])
def test_malformed(diff, text):
    with pytest.raises(AvtError) as exc:
        diff(_estimate(), text)
    assert exc.value.code == "INPUT_INVALID"


def test_same_file_is_not_a_comparison(project_root):
    (project_root / "a.json").write_text(json.dumps(_estimate()), encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        costdiff.compare(project_root, "a.json", "./a.json")
    assert exc.value.code == "ARGS_INVALID"


def test_cli(project_root, run_script):
    (project_root / "a.json").write_text(json.dumps(_estimate()), encoding="utf-8")
    (project_root / "b.json").write_text(json.dumps(_estimate("150.00")), encoding="utf-8")
    base = ("--root", str(project_root), "--before", "a.json", "--after")
    code, out = run_script(SCRIPT, *base, "b.json")
    assert code == 1 and out["percent"] == "50.00" and out["difference"] == "50.00"
    (project_root / "g.json").write_text(" " * (5 * 1024 * 1024 + 1), encoding="utf-8")
    for name, expected in (("no.json", "INPUT_NOT_FOUND"), ("../x.json", "INPUT_OUTSIDE_ROOT"),
                           ("g.json", "INPUT_TOO_LARGE")):
        code, out = run_script(SCRIPT, *base, name)
        assert code == 1 and out["details"][0]["code"] == expected
