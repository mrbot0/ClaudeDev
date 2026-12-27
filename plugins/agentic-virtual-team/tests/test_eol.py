"""`eol-check.py`: fine del supporto da endoflife.date, con risposte finte."""
import json

import pytest

from avt import eol, httpget
from avt.errors import AvtError

SCRIPT = "skills/technology-advisory/scripts/eol-check.py"
URL = "https://endoflife.date/api/python.json"


@pytest.fixture
def answer(monkeypatch):
    asked = []

    def _set(body, status=200, pairs=(), truncated=False):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()

        def get(url, headers=None, **_):
            asked.append(url)
            return httpget.Response(status, list(pairs), data, truncated)
        monkeypatch.setattr(httpget, "get", get)
        return asked
    return _set


CYCLES = [{"cycle": "3.13", "eol": "2029-10-31", "lts": False, "latest": "3.13.9"},
          {"cycle": "3.11", "eol": "2027-10-17", "latest": "3.11.14"},
          {"cycle": "3.10", "eol": "2027-10-18"},
          {"cycle": "3.9", "eol": "2026-10-17"}, {"cycle": "3.1", "eol": True},
          {"cycle": "4", "eol": False}, {"cycle": "5", "eol": "presto"}, {"cycle": "6"}]


def _run(root, version, months=None):
    status, details, extra = eol.check(root, "python", version, months)
    return status, [d.code for d in details], extra


@pytest.mark.parametrize("version, status, codes, cycle", [
    ("3.13.2", "pass", [], "3.13"), ("v3.13", "pass", [], "3.13"),
    ("3.11", "pass", ["EOL_WITHIN_MONTHS"], "3.11"),  # soglia: 12 mesi esatti
    ("3.10.1", "pass", [], "3.10"),  # un giorno dopo; e non il ciclo 3.1
    ("3.9.1", "fail", ["EOL_PASSED"], "3.9"),  # finisce oggi
    ("3.1.5", "fail", ["EOL_PASSED"], "3.1"),
    ("4.2", "pass", [], "4")])
def test_cycles(project_root, answer, version, status, codes, cycle):
    asked = answer(CYCLES)
    got = _run(project_root, version)
    assert (got[0], got[1], got[2]["cycle"]) == (status, codes, cycle)
    assert asked == [URL]  # la versione non esce


def test_months_option_and_parameter(project_root, answer, local_parameter):
    answer(CYCLES)
    assert _run(project_root, "3.13", 40)[1] == ["EOL_WITHIN_MONTHS"]
    local_parameter("technology.eol_warning_months", 13)
    assert _run(project_root, "3.10")[1] == ["EOL_WITHIN_MONTHS"]


@pytest.mark.parametrize("version", ["3", "7.1", "5", "6", "3.12"])
def test_unknown_is_never_supported(project_root, answer, version):
    answer(CYCLES)
    with pytest.raises(AvtError) as exc:
        eol.check(project_root, "python", version)
    assert (exc.value.code, exc.value.status) == ("EOL_UNKNOWN", "not_run")


@pytest.mark.parametrize("body, more, code", [
    (b"", {}, "RESPONSE_INVALID"), (b"{}", {}, "RESPONSE_INVALID"), (b"[]", {}, "EOL_UNKNOWN"),
    (b"[1, null]", {}, "RESPONSE_INVALID"), pytest.param(b"[" * 200_000, {}, "RESPONSE_INVALID", id="annidata"),
    (b"[{}", {"truncated": True}, "RESPONSE_INVALID"), (b"", {"status": 404}, "EOL_UNKNOWN"),
    (b"", {"status": 503}, "REGISTRY_UNREACHABLE"),
    (b"", {"status": 301, "pairs": [("Location", "https://evil.example/")]}, "REGISTRY_UNREACHABLE")])
def test_bad_answers(project_root, answer, body, more, code):
    asked = answer(body, **more)
    with pytest.raises(AvtError) as exc:
        eol.check(project_root, "python", "3.13")
    assert (exc.value.code, exc.value.status) == (code, "not_run") and len(asked) == 1


def test_no_network(project_root, monkeypatch):
    def get(*_a, **_k):
        raise httpget.RequestFailed("rete assente")
    monkeypatch.setattr(httpget, "get", get)
    with pytest.raises(AvtError) as exc:
        eol.check(project_root, "python", "3.13")
    assert (exc.value.code, exc.value.status) == ("REGISTRY_UNREACHABLE", "not_run")


@pytest.mark.parametrize("product, version", [("../x", "1"), ("a/b", "1"), ("", "1"),
                                              ("python", ""), ("python", "x" * 200)])
def test_arguments(run_script, project_root, product, version):
    code, data = run_script(SCRIPT, "--product", product, "--version", version)
    assert code == 2 and data["details"][0]["code"] == "ARGS_INVALID"


@pytest.mark.parametrize("more, version, codes", [
    ({"latest": "3.14.1"}, "3.14.1", []), ({"latest": "3.14.1"}, "3.14", []),
    ({"latest": "3.14.1"}, "3.14.999", ["VERSION_UNVERIFIED"]),
    ({"latest": "3.14.1"}, "3.14.0rc1", ["VERSION_UNVERIFIED"]),
    ({}, "3.14.0-beta.1", ["VERSION_UNVERIFIED"]),
    ({"support": "2026-10-17"}, "3.14", ["SUPPORT_ENDED"]), ({"support": False}, "3.14", ["SUPPORT_ENDED"]),
    ({"support": True}, "3.14", []), ({"support": "2027-01-01"}, "3.14", []),
    ({"discontinued": "2020-01-01"}, "3.14", ["PRODUCT_DISCONTINUED"]),
    ({"discontinued": True}, "3.14", ["PRODUCT_DISCONTINUED"]), ({"discontinued": False}, "3.14", [])])
def test_warnings(project_root, answer, more, version, codes):
    answer([{"cycle": "3.14", "eol": "2030-10-31", **more}])
    status, got, _ = _run(project_root, version)
    assert (status, got) == ("pass", codes)


@pytest.mark.parametrize("cycles", [
    [{"cycle": "3.16", "releaseDate": "2027-10-01", "eol": "2032-10-31"}],
    [{"cycle": "3.16", "eol": False}, {"cycle": "3.16", "eol": "2020-01-01"}]])
def test_future_or_ambiguous_cycle(project_root, answer, cycles):
    answer(cycles)
    with pytest.raises(AvtError) as exc:
        eol.check(project_root, "python", "3.16")
    assert exc.value.code == "EOL_UNKNOWN"


def test_flags_are_booleans_or_dates(project_root, answer):
    answer([{"cycle": "3.14", "eol": False, "lts": False, "support": "2027-01-01",
             "extendedSupport": "boh"}])
    extra = _run(project_root, "3.14")[2]
    assert extra["lts"] is False and extra["active_support"] == "2027-01-01"
    assert extra["extended_support"] is None
