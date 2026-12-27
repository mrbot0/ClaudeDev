"""`slo-calc.py` e `alert-rules.py`: budget di errore e regole di allarme."""
import json

import pytest

from avt import requirements, slo
from avt.errors import AvtError
from fakes import FakeRunner

SLO = {"name": "api", "requirement": "NFR-0003", "objective": 99.9, "window_days": 30}
START, END = "2026-09-17T00:00:00+02:00", "2026-10-17T00:00:00+02:00"  # adesso: 2026-10-17T10:00


def calc(root, bad=500, total=1_000_000, slos=None, window=None, measures=None, raw=None):
    (root / "slo.yaml").write_text(json.dumps({"slos": slos or [SLO]}), encoding="utf-8")
    data = {"window": window or {"start": START, "end": END},
            "measurements": measures if measures is not None else {"api": {"total": total, "bad": bad}}}
    (root / "m.json").write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
    return slo.calculate(root, "slo.yaml", "m.json")


def codes(result):
    return [d.code for d in result[1]]


def test_budget_left(project_root):
    status, details, extra = calc(project_root)
    assert (status, details) == ("pass", [])
    assert extra["slos"][0]["budget_used_percent"] == 50.0 and extra["slos"][0]["budget_left"] == 500


@pytest.mark.parametrize("bad,status", [(999, "pass"), (1000, "fail"), (1001, "fail")])
def test_exhausted_exactly(project_root, bad, status):
    result = calc(project_root, bad)
    assert result[0] == status and codes(result) == ["ERROR_BUDGET_EXHAUSTED"] * (status == "fail")


@pytest.mark.parametrize("kw,code", [
    ({"total": 0, "bad": 0}, "NOT_ENOUGH_DATA"), ({"measures": {}}, "NOT_ENOUGH_DATA"),
    ({"total": 900, "bad": 0}, "NOT_ENOUGH_DATA"),  # il budget non vale neppure un errore
    ({"window": {"start": "2026-10-10T00:00:00Z", "end": "2026-10-17T00:00:00Z"}}, "WINDOWS_NOT_COMPARABLE"),
    ({"window": {"start": "2026-09-20T00:00:00Z", "end": "2026-10-20T00:00:00Z"}}, "WINDOWS_NOT_COMPARABLE"),
    ({"window": {"start": "2026-07-17T00:00:00Z", "end": "2026-08-16T00:00:00Z"}}, "RESULT_STALE"),
    ({"window": {"start": START}}, "METRICS_INVALID"), ({"raw": ""}, "METRICS_INVALID"),
    ({"raw": "[]"}, "METRICS_INVALID"), ({"raw": "[" * 100000}, "METRICS_INVALID"),
    ({"bad": 2_000_000}, "METRICS_INVALID"), ({"bad": -1}, "METRICS_INVALID"),
    ({"bad": True}, "METRICS_INVALID"), ({"bad": 0.5}, "METRICS_INVALID"),
    ({"total": 10 ** 40}, "METRICS_INVALID")])
def test_no_answer_is_not_a_pass(project_root, kw, code):
    result = calc(project_root, **kw)
    assert result[0] == "not_run" and codes(result) == [code]


def test_one_exhausted_and_one_missing(project_root):
    result = calc(project_root, 5000, slos=[SLO, {**SLO, "name": "web"}])
    assert result[0] == "fail" and set(codes(result)) == {"ERROR_BUDGET_EXHAUSTED", "NOT_ENOUGH_DATA"}


@pytest.mark.parametrize("change", [
    {"objective": 0.999}, {"objective": 100}, {"objective": "99.9"}, {"objective": float("nan")},
    {"window_days": 0}, {"window_days": 1000}, {"requirement": "REQ-0001"}, {"requirement": None},
    {"name": ""}, {"soglia": 3}])
def test_invalid_slo(project_root, change):
    with pytest.raises(AvtError) as caught:
        calc(project_root, slos=[{**SLO, **change}])
    assert caught.value.code == "INPUT_INVALID"


def test_empty_and_duplicate_slo(project_root):
    with pytest.raises(AvtError):
        calc(project_root, slos=[SLO, SLO])
    (project_root / "slo.yaml").write_text("slos: []", encoding="utf-8")
    with pytest.raises(AvtError):
        slo.calculate(project_root, "slo.yaml", "m.json")


# ---------------------------------------------------------------- regole di allarme

ALERT = {"alert": "ErroriAlti", "expr": "x > 1", "annotations": {"runbook_url": "docs/runbook/errori.md"}}


def rules(root, *items, name="regole/a.yaml", raw=None):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw if raw is not None else json.dumps(
        {"groups": [{"name": "g", "rules": list(items)}]}), encoding="utf-8")
    book = root / "docs/runbook/errori.md"
    book.parent.mkdir(parents=True, exist_ok=True)
    book.write_text("# Errori", encoding="utf-8")
    config = root / ".team-memory/config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "project.yaml").write_text("schema_version: 1\n", encoding="utf-8")
    return slo.check_rules(root, name.split("/")[0])


def test_good_rules(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("promtool", stdout="SUCCESS: 1 rules found")
    status, details, extra = rules(project_root, ALERT)
    assert (status, details, extra["alerts"]) == ("pass", [], 1)
    assert fake.argvs("promtool")[0][1:3] == ["check", "rules"]


@pytest.mark.parametrize("annotations", [
    None, {}, {"runbook_url": ""}, {"runbook_url": 3}, {"runbook_url": "docs/runbook/manca.md"},
    {"runbook_url": "../fuori.md"}, {"runbook_url": "vuoto.md"}])
def test_alert_without_runbook(project_root, monkeypatch, annotations):
    FakeRunner(monkeypatch).set("promtool")
    (project_root / "vuoto.md").write_text(" \n", encoding="utf-8")
    result = rules(project_root, {**ALERT, "annotations": annotations})
    assert result[0] == "fail" and codes(result) == ["RUNBOOK_MISSING"]


def test_external_runbook_is_declared(project_root, monkeypatch):
    FakeRunner(monkeypatch).set("promtool")
    for url in ("https://wiki.example.com/x", "docs/{{ $labels.job }}.md"):
        result = rules(project_root, {**ALERT, "annotations": {"runbook_url": url}})
        assert result[0] == "pass" and codes(result) == ["RUNBOOK_NOT_VERIFIED"]


def test_promtool_results(project_root, monkeypatch):
    FakeRunner(monkeypatch).set("promtool", returncode=1, stderr="could not parse expression")
    assert codes(rules(project_root, ALERT)) == ["RULE_INVALID"]
    FakeRunner(monkeypatch)
    result = rules(project_root, ALERT)
    assert result[0] == "not_run" and codes(result) == ["TOOL_NOT_INSTALLED"]
    # senza promtool il controllo dei runbook si fa lo stesso
    result = rules(project_root, {**ALERT, "annotations": {}})
    assert result[0] == "fail"


@pytest.mark.parametrize("raw,status,code", [
    ("", "not_run", "NO_RULES"), ("groups: []", "not_run", "NO_RULES"),
    ("groups: [{name: g, rules: [{record: a, expr: b}]}]", "not_run", "NO_RULES"),
    ("groups: [{name: g, rules: [3]}]", "fail", "RULE_INVALID"), ("a: [", "fail", "RULE_INVALID"),
    ("groups: 3", "fail", "RULE_INVALID"), ("altro: 1", "not_run", "FORMAT_UNSUPPORTED"),
    ("kind: PrometheusRule\nspec: {groups: []}", "not_run", "FORMAT_UNSUPPORTED")])
def test_rule_files(project_root, monkeypatch, raw, status, code):
    FakeRunner(monkeypatch).set("promtool")
    result = rules(project_root, raw=raw)
    assert result[0] == status and code in codes(result)


def test_empty_folder(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("promtool")
    result = rules(project_root, name="regole/nota.txt", raw="x")
    assert result[0] == "not_run" and codes(result) == ["NO_RULES"] and fake.calls == []


def test_cli(project_root, run_script):
    calc(project_root, 5000)
    code, data = run_script("skills/observability-sre/scripts/slo-calc.py", "--slo", "slo.yaml",
                            "--metrics", "m.json")
    assert code == 1 and data["details"][0]["code"] == "ERROR_BUDGET_EXHAUSTED"
    code, data = run_script("skills/observability-sre/scripts/alert-rules.py", "--rules", "manca")
    assert code == 1 and data["details"][0]["code"] == "INPUT_NOT_FOUND"


def test_window_tolerance_and_age(project_root):
    def window(start, end):
        return codes(calc(project_root, window={"start": start, "end": end}))
    end = "2026-10-17T00:00:00Z"
    assert window("2026-09-16T00:00:00Z", end) == []  # 31 giorni su 30
    assert window("2026-09-15T00:00:00Z", end) == ["WINDOWS_NOT_COMPARABLE"]  # 32
    assert window("2026-09-19T00:00:00Z", end) == ["WINDOWS_NOT_COMPARABLE"]  # 28
    assert window("2026-09-15T12:00:00Z", "2026-10-15T12:00:00Z") == []  # meno di due giorni fa
    assert window("2026-09-15T00:00:00Z", "2026-10-15T00:00:00Z") == ["RESULT_STALE"]


def test_repeated_keys(project_root):
    raw = ('{"window": {"start": "%s", "end": "%s"}, "measurements": {"api": {"total": 1000000, "bad": 5000}, '
           '"api": {"total": 1000000, "bad": 0}}}' % (START, END))
    result = calc(project_root, raw=raw)
    assert result[0] == "not_run" and codes(result) == ["METRICS_INVALID"]
    calc(project_root)
    (project_root / "slo.yaml").write_text(
        "slos:\n  - {name: api, requirement: NFR-0003, objective: 99.9, objective: 90, window_days: 30}\n",
        encoding="utf-8")
    with pytest.raises(AvtError) as caught:
        slo.calculate(project_root, "slo.yaml", "m.json")
    assert caught.value.code == "INPUT_INVALID"


def test_every_file_of_the_folder(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("promtool")
    rules(project_root, {**ALERT, "annotations": {}}, name="regole/b.rules")
    result = rules(project_root, ALERT)
    assert result[0] == "fail" and [(d.code, d.where) for d in result[1]] == [("RUNBOOK_MISSING", "regole/b.rules")]
    assert sum(a.endswith(("a.yaml", "b.rules")) for a in fake.argvs("promtool")[-1]) == 2
    rules(project_root, ALERT, name="regole/b.rules")


@pytest.mark.parametrize("name,text,counts", [
    ("README.md", "# Regole\ni groups: vanno nei file .yaml\n", False), (".gitkeep", "", False),
    ("prova.yml", "rule_files: [a.yaml]\ntests: []\n", False), ("c.json", "{", False),
    ("c.json", '{"groups": []}', True), ("c.json", '{\n  "groups": []\n}', True),
    ("regole.txt", "# x\ngroups:\n- name: g\n", True), ("regole.txt", "'groups': []", True)])
def test_other_files_of_the_folder(project_root, monkeypatch, name, text, counts):
    fake = FakeRunner(monkeypatch).set("promtool")
    rules(project_root, ALERT)
    (project_root / "regole" / name).write_text(text, encoding="utf-8")
    result = rules(project_root, ALERT)
    assert (result[0], [(d.code, d.where) for d in result[1]]) == (
        ("not_run", [("FILE_SKIPPED", f"regole/{name}")]) if counts else ("pass", []))
    assert counts or result[2]["ignored"] == [f"regole/{name}"]
    assert not any(a.endswith(name) for a in fake.argvs("promtool")[-1])


def test_unreadable_and_utf16_files(project_root, monkeypatch):
    FakeRunner(monkeypatch).set("promtool")
    rules(project_root, ALERT)
    other = project_root / "regole/c.txt"
    other.write_bytes("groups: []".encode("utf-16"))
    assert codes(rules(project_root, ALERT)) == ["FILE_SKIPPED"]
    other.write_bytes(b"x" * (requirements.MAX_INPUT_BYTES + 1))
    result = rules(project_root, ALERT)
    assert result[0] == "not_run" and codes(result) == ["FILE_SKIPPED"]


@pytest.mark.parametrize("limit,other", [("MAX_WALK_ENTRIES", "b.yaml"), ("MAX_RULE_FILES", "b.yaml"),
                                         ("MAX_RULE_FILES", "b.txt")])
def test_folder_not_read_to_the_end(project_root, monkeypatch, limit, other):
    FakeRunner(monkeypatch).set("promtool")
    monkeypatch.setattr(slo, limit, 1)
    for name in (other, "c.txt"):
        rules(project_root, name=f"regole/{name}", raw=json.dumps({"groups": [{"rules": [ALERT]}]}) * other.endswith("yaml"))
    result = rules(project_root, ALERT)
    assert result[0] == "not_run" and "WALK_TRUNCATED" in codes(result)


def test_alias_cascade(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("promtool")
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    lines += [f"a{n}: &a{n} [{', '.join([f'*a{n - 1}'] * 10)}]" for n in range(1, 8)]
    result = rules(project_root, raw="\n".join([*lines, "groups: []"]))
    assert result[0] == "fail" and "RULE_INVALID" in codes(result) and fake.calls == []
