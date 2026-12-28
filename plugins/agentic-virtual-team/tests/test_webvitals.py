"""`cwv-check.py`: Core Web Vitals da misure già prese."""
import json

import pytest

from avt import webvitals
from avt.errors import AvtError

SCRIPT = "skills/web-performance-seo/scripts/cwv-check.py"
HOME = "https://staging.example.test/"


def _measure(n=0, **kw):
    return {"page": HOME, "device": "mobile", "source": "trace", "at": f"2026-10-17T10:0{n}:00+02:00",
            "lcp_ms": 2100, "inp_ms": 140, "cls": 0.04, **kw}


def _write(root, data, name="misure.json"):
    (root / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return name


def _check(root, rows, **kw):
    return webvitals.check(root, _write(root, {"measures": rows}), [], **kw)


def _codes(result):
    return [d.code for d in result[2]]


def _report(n=0, url=HOME, form="mobile", **audits):
    values = {"largest-contentful-paint": 2000.5, "cumulative-layout-shift": 0.02, **audits}
    return {"lighthouseVersion": "13.0.1", "fetchTime": f"2026-10-17T10:0{n}:00.000Z", "gatherMode": "navigation",
            "requestedUrl": url, "finalDisplayedUrl": url, "configSettings": {"formFactor": form},
            "audits": {k: {"id": k, "score": 1, "scoreDisplayMode": "numeric", "numericValue": v}
                       for k, v in values.items() if v is not None}}


def _reports(root, *reports):
    return [_write(root, r, f"lh{i}.json") for i, r in enumerate(reports)]


def test_three_good_measures_pass(project_root):
    status, extra, details = _check(project_root, [_measure(0), _measure(1), _measure(2)])
    assert (status, details) == ("pass", [])
    assert extra["pages"] == [{"page": HOME, "device": "mobile",
                               "lcp_ms": {"value": 2100, "source": "trace", "measures": 3},
                               "inp_ms": {"value": 140, "source": "trace", "measures": 3},
                               "cls": {"value": 0.04, "source": "trace", "measures": 3}}]


def test_a_repeated_key_is_refused(project_root):
    row = json.dumps(_measure()).replace('"lcp_ms": 2100', '"lcp_ms": 9000, "lcp_ms": 2000')
    with pytest.raises(AvtError, match="ripetuta"):
        webvitals.check(project_root, _write(project_root, f'{{"measures": [{row}, {row}, {row}]}}'), [])


def test_the_median_decides_not_the_best_nor_the_mean(project_root):
    good = _check(project_root, [_measure(0, lcp_ms=9000), _measure(1), _measure(2)])
    assert good[0] == "pass"
    bad = _check(project_root, [_measure(0, lcp_ms=1000), _measure(1, lcp_ms=2501), _measure(2, lcp_ms=2600)])
    assert bad[0] == "fail" and _codes(bad) == ["CWV_POOR"] and "2501" in bad[2][0].message


@pytest.mark.parametrize("metric, limit, over, poor", [
    ("lcp_ms", 2500, 2501, 4001), ("inp_ms", 200, 201, 501), ("cls", 0.1, 0.101, 0.26)])
def test_thresholds(project_root, metric, limit, over, poor):
    def run(value):
        return _check(project_root, [_measure(n, **{metric: value}) for n in range(3)])
    assert run(limit)[0] == "pass"
    assert run(over)[0] == "fail" and "da migliorare" in run(over)[2][0].message
    assert run(poor)[0] == "fail" and "scarso" in run(poor)[2][0].message


def test_a_null_metric_was_not_measured(project_root):
    status, _, details = _check(project_root, [{**_measure(n), "inp_ms": None} for n in range(3)])
    assert status == "not_run" and [d.code for d in details] == ["CWV_NOT_MEASURED"]


def test_missing_inp_is_never_a_pass(project_root):
    rows = [_measure(n) for n in range(3)]
    for row in rows:
        del row["inp_ms"]
    status, _, details = _check(project_root, rows)
    assert status == "not_run" and [d.code for d in details] == ["CWV_NOT_MEASURED"] and "INP" in details[0].message


def test_one_measure_is_not_enough_and_a_repeated_one_counts_once(project_root):
    for rows in ([_measure()], [_measure()] * 3, [_measure(0), _measure(1)]):
        status, _, details = _check(project_root, rows)
        assert status == "not_run" and {d.code for d in details} == {"NOT_ENOUGH_DATA"}


def test_a_failure_wins_over_a_missing_measure(project_root):
    rows = [_measure(n, cls=0.3) for n in range(3)]
    for row in rows:
        del row["inp_ms"]
    result = _check(project_root, rows)
    assert result[0] == "fail" and set(_codes(result)) == {"CWV_POOR", "CWV_NOT_MEASURED"}


def test_field_data_is_already_a_percentile(project_root):
    field = _measure(source="field", percentile=75)
    del field["at"]
    assert _check(project_root, [field])[0] == "pass"
    for wrong in ({"percentile": 50}, {"percentile": None}):
        with pytest.raises(AvtError) as err:
            _check(project_root, [{**field, **wrong}])
        assert err.value.code == "INPUT_INVALID"


def test_sources_are_judged_apart_and_the_worst_counts(project_root):
    rows = [_measure(n) for n in range(3)] + [_measure(0, source="field", percentile=75, at=None, inp_ms=260)]
    rows[-1].pop("at")
    result = _check(project_root, rows)
    assert result[0] == "fail" and _codes(result) == ["CWV_POOR"]
    assert result[1]["pages"][0]["inp_ms"]["source"] == "field"


def test_devices_and_pages_do_not_mix(project_root):
    rows = [_measure(0), _measure(1), _measure(2, device="desktop")]
    result = _check(project_root, rows)
    assert result[0] == "not_run" and len(result[1]["pages"]) == 2


def test_expected_page_without_measures(project_root):
    rows = [_measure(n, device=device) for n in range(3) for device in ("mobile", "desktop")]
    assert _check(project_root, rows, pages=["/"])[0] == "pass"
    assert _check(project_root, rows, pages=[HOME])[0] == "pass"
    result = _check(project_root, rows, pages=["/", "/carrello"])
    assert result[0] == "not_run" and result[2][0].where == "/carrello"


@pytest.mark.parametrize("value, shown", [
    (1.2, "secondi"), (0.14, "secondi"), (3.9, "secondi"), (0, "zero non è una misura"),
    (0.0, "nessuno ha interagito")])
def test_inp_that_cannot_be_milliseconds(project_root, value, shown):
    """Una traccia può misurare meno di 8 ms (visto: 7,931); sotto 4 il numero è quasi certamente in secondi."""
    with pytest.raises(AvtError) as err:
        _check(project_root, [_measure(inp_ms=value)])
    assert err.value.code == "INPUT_INVALID" and shown in str(err.value)
    assert _check(project_root, [_measure(n, inp_ms=7.931) for n in range(3)])[0] == "pass"


def test_the_same_hour_with_two_values_is_refused(project_root):
    rows = [_measure(n) for n in range(3)]
    same = {"at": "2026-10-17T08:00:00Z"}  # la stessa ora di `_measure(0)`, scritta in un altro fuso
    for change in ({"lcp_ms": 9000}, {"cls": 0.9}, {"inp_ms": 900}):
        with pytest.raises(AvtError) as err:
            _check(project_root, [*rows, _measure(**same, **change)])
        assert err.value.code == "INPUT_INVALID" and "voce 4" in str(err.value)
    assert _check(project_root, [*rows, _measure(**same)])[1]["pages"][0]["lcp_ms"]["measures"] == 3


def test_metrics_of_the_same_hour_are_joined(project_root):
    rows = [{k: v for k, v in _measure(n).items() if k not in out} for n in range(3) for out in (
        ("inp_ms",), ("lcp_ms", "cls"))]
    status, extra, details = _check(project_root, rows)
    assert (status, details) == ("pass", []) and extra["pages"][0]["inp_ms"]["measures"] == 3


def test_a_critical_page_needs_both_devices(project_root):
    rows = [_measure(n, device="desktop") for n in range(3)]
    assert _check(project_root, rows)[0] == "pass"
    result = _check(project_root, rows, pages=["/"])
    assert result[0] == "not_run" and _codes(result) == ["CWV_NOT_MEASURED"]
    assert "mobile" in result[2][0].message and result[2][0].where == "/"
    assert _check(project_root, rows + [_measure(n) for n in range(3)], pages=["/"])[0] == "pass"


def test_the_home_with_and_without_the_slash_is_one_page(project_root):
    bare = HOME.rstrip("/")
    rows = [_measure(0), _measure(1, page=bare), _measure(2, page=bare + "#menu")]
    rows += [_measure(n, device="desktop", page=bare) for n in range(3)]
    for wanted in (bare, HOME, "/"):
        result = _check(project_root, rows, pages=[wanted])
        assert result[0] == "pass" and {p["page"] for p in result[1]["pages"]} == {HOME}


def _field(**kw):
    return {k: v for k, v in _measure(source="field", percentile=75, **kw).items() if k != "at"}


def test_real_data_decides_and_a_slow_lab_is_a_warning(project_root):
    slow = [_measure(n, lcp_ms=3100) for n in range(3)]
    status, extra, details = _check(project_root, [*slow, _field(lcp_ms=1900)])
    assert status == "pass" and [(d.code, d.severity) for d in details] == [("CWV_POOR", "warning")]
    assert extra["pages"][0]["lcp_ms"] == {"value": 1900, "source": "field", "measures": 1}
    assert "3100" in details[0].message and "laboratorio" in details[0].message and extra["data"] == "field"
    assert _check(project_root, slow)[0] == "fail"


def test_the_result_says_if_the_data_is_real(project_root, run_script):
    lab, field = [_measure(n) for n in range(3)], _field()
    del field["inp_ms"]
    for rows, data, shown in ((lab, "lab", "di laboratorio"), ([_field()], "field", "reali"),
                              ([*lab, field], "mixed", "reali e di laboratorio")):
        _write(project_root, {"measures": rows})
        code, out = run_script(SCRIPT, "--measures", "misure.json")
        assert code == 0 and out["data"] == data and f"dati {shown}" in out["summary"]


@pytest.mark.parametrize("change", [
    {"lcp_ms": "2100"}, {"lcp_ms": True}, {"lcp_ms": -1}, {"lcp_ms": 2.1}, {"inp_ms": 0.14}, {"cls": -0.1},
    {"device": "tablet"}, {"source": "stima"}, {"page": "/"}, {"page": "javascript:alert(1)"}, {"at": "ieri"},
    {"at": "2026-10-17T10:00:00"}, {"LCP": 2100}, {"percentile": 75}])
def test_malformed_measures_are_refused(project_root, change):
    with pytest.raises(AvtError) as err:
        _check(project_root, [_measure(**change)])
    assert err.value.code == "INPUT_INVALID" and err.value.status == "fail"


@pytest.mark.parametrize("text", ["", "[]", "measures: []", "measures: 3", "measures: [3]",
                                  "measures: [{lcp_ms: .nan}]", "{", '{"measures": [], "altro": 1}'])
def test_malformed_files_are_refused(project_root, text):
    with pytest.raises(AvtError) as err:
        webvitals.check(project_root, _write(project_root, text, "m.yml"), [])
    assert err.value.code == "INPUT_INVALID"


def test_nan_and_infinite_are_refused(project_root):
    for value in (".nan", ".inf"):
        text = f"measures: [{{page: '{HOME}', device: mobile, source: field, percentile: 75, cls: {value}}}]"
        with pytest.raises(AvtError):
            webvitals.check(project_root, _write(project_root, text, "m.yml"), [])


def test_lighthouse_reports_never_have_inp(project_root):
    names = _reports(project_root, *(_report(n) for n in range(3)))
    status, extra, details = webvitals.check(project_root, None, names)
    assert status == "not_run" and [d.code for d in details] == ["CWV_NOT_MEASURED"]
    assert extra["pages"][0]["lcp_ms"] == {"value": 2000.5, "source": "lighthouse", "measures": 3}


def test_the_mcp_report_has_cls_but_no_performance(project_root):
    """`lighthouse_audit` di chrome-devtools-mcp, visto il 2026-12-27: categorie senza prestazioni, solo il CLS."""
    reports = _reports(project_root, *[_report(n, **{"largest-contentful-paint": None}) for n in range(3)])
    status, _, details = webvitals.check(project_root, None, reports)
    assert status == "not_run" and "lighthouse_audit" in details[0].message and "LCP" in details[0].message


def test_lighthouse_with_inp_from_a_trace(project_root):
    names = _reports(project_root, *(_report(n) for n in range(3)))
    rows = [{k: v for k, v in _measure(n).items() if k not in ("lcp_ms", "cls")} for n in range(3)]
    status, _, _ = webvitals.check(project_root, _write(project_root, {"measures": rows}), names)
    assert status == "pass"


def test_the_same_report_three_times_is_one_measure(project_root):
    names = _reports(project_root, _report(), _report(), _report())
    result = webvitals.check(project_root, None, names)
    assert result[0] == "not_run" and "NOT_ENOUGH_DATA" in _codes(result)


def test_report_without_performance_says_why(project_root):
    """Quello del server MCP Chrome DevTools: la categoria prestazioni non c'è."""
    report = _report()
    report["audits"] = {"document-title": {"id": "document-title", "score": 1}}
    status, _, details = webvitals.check(project_root, None, _reports(project_root, report))
    assert status == "not_run" and "performance_start_trace" in details[0].message


def test_a_redirected_page_is_not_the_requested_one(project_root):
    reports = [_report(n, **{"interaction-to-next-paint": 90}) for n in range(3)]
    for report in reports:
        report["requestedUrl"], report["finalDisplayedUrl"] = HOME + "conto", HOME + "login"
    result = webvitals.check(project_root, None, _reports(project_root, *reports), pages=["/conto"])
    assert result[0] == "not_run" and result[1]["pages"][0]["page"] == HOME + "login"


@pytest.mark.parametrize("change", [
    {"runtimeError": {"code": "NO_FCP", "message": "x"}}, {"audits": None}, {"configSettings": {}},
    {"fetchTime": None}, {"finalDisplayedUrl": None, "finalUrl": None}])
def test_broken_reports(project_root, change):
    names = _reports(project_root, {**_report(), **change})
    try:
        status = webvitals.check(project_root, None, names)[0]
    except AvtError as exc:
        status = exc.code
    assert status in ("not_run", "INPUT_INVALID")


def test_error_audit_is_not_a_zero(project_root):
    reports = [_report(n) for n in range(3)]
    for report in reports:
        report["audits"]["cumulative-layout-shift"] = {"scoreDisplayMode": "error", "score": None, "numericValue": 0}
    result = webvitals.check(project_root, None, _reports(project_root, *reports))
    assert sum("CLS" in d.message for d in result[2]) == 1


def test_query_with_a_token_is_hidden(project_root):
    rows = [_measure(n, page=HOME + "?token=SuperSegreto9", lcp_ms=5000) for n in range(3)]
    result = _check(project_root, rows)
    assert result[0] == "fail" and "SuperSegreto9" not in json.dumps([result[1], [d.message + str(d.where)
                                                                                  for d in result[2]]])


def test_script_exit_codes(project_root, run_script):
    _write(project_root, {"measures": [_measure(n) for n in range(3)]})
    assert run_script(SCRIPT, "--measures", "misure.json")[0] == 0
    _write(project_root, {"measures": [_measure(n, cls=0.5) for n in range(3)]})
    code, data = run_script(SCRIPT, "--measures", "misure.json")
    assert code == 1 and data["details"][0]["code"] == "CWV_POOR"
    assert run_script(SCRIPT, "--measures", "misure.json", "--page", "/altra")[0] == 1
    assert run_script(SCRIPT)[1]["details"][0]["code"] == "ARGS_INVALID"
    assert run_script(SCRIPT, "--measures", "../fuori.json")[1]["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
    assert run_script(SCRIPT, "--lighthouse", "manca.json")[1]["details"][0]["code"] == "INPUT_NOT_FOUND"
