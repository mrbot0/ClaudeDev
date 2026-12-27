import json
import shutil
from pathlib import Path

import pytest
import yaml

from avt import config, flows
from avt.agents import AGENTS
from avt.defaults import DEFAULT_MODEL_RANGES, TASK_TYPE_SHIFT
from avt.errors import AvtError

PLUGIN = Path(__file__).resolve().parent.parent
TEMPLATE = PLUGIN / "skills" / "orchestrate-flow" / "templates" / "profiles.yaml"
SCRIPT = "skills/orchestrate-flow/scripts/flow-profile.py"


@pytest.fixture
def cfg(project_root):
    d = project_root / ".team-memory" / "config"
    d.mkdir(parents=True)
    shutil.copy(TEMPLATE, d / "profiles.yaml")
    return d


def _code(excinfo):
    return excinfo.value.code


def test_evaluate():
    ev = flows.evaluate
    assert ev("stack.cloud != none", {"stack": {"cloud": "aws"}}, {}) is True
    assert ev("stack.cloud != none", {"stack": {"cloud": "none"}}, {}) is False
    assert ev("stack.cloud != none", {}, {}) is False
    assert ev("stack.cloud != none", {"stack": {}}, {}) is False
    assert ev("wave == first", {}, {}) == "runtime"
    assert ev("wave == first", {}, {"wave": "first"}) is True
    assert ev("wave == first", {}, {"wave": "second"}) is False
    assert ev("smoke_tests_requested", {}, {"smoke_tests_requested": "false"}) is False
    assert ev("smoke_tests_requested", {}, {"smoke_tests_requested": "true"}) is True
    assert ev("smoke_tests_requested", {}, {}) == "runtime"
    for bad in ("stack.cloud >= 2", "foo == 1", "", "a == b == c"):
        with pytest.raises(AvtError) as e:
            ev(bad, {}, {})
        assert _code(e) == "CONDITION_INVALID" and e.value.status == "fail"


def test_resolve_new_project_cloud_none(project_root, cfg):
    (cfg / "project.yaml").write_text("stack:\n  cloud: none\n", encoding="utf-8")
    out = flows.resolve(project_root, "new-project", {})
    phases = {p["id"]: p for p in out["phases"]}
    arch_agents = [a for s in phases["architettura"]["steps"] for a in s["agents"]]
    assert "CloudPlatformEngineer" not in arch_agents
    assert any(s["agents"] == ["CloudPlatformEngineer"] for s in out["skipped"]
               if s["phase"] == "architettura")
    dev = phases["sviluppo"]
    assert dev["per_wave"] is True and dev["gate"] == "wave_exit"
    step = next(s for s in dev["steps"] if s["agents"] == ["DevEnvironment", "CIPipelineEngineer"])
    assert step["condition"] == "runtime" and step["when"] == "wave == first"
    assert phases["contesto"]["gate"] == "none"


def test_resolve_without_project_yaml(project_root, cfg):
    out = flows.resolve(project_root, "new-project", {})
    skipped = [s["agents"] for s in out["skipped"]]
    assert ["CloudPlatformEngineer"] in skipped


def test_resolve_all_core_flows(project_root, cfg):
    for flow in ("new-project", "feature", "fix", "review", "ingest-docs"):
        out = flows.resolve(project_root, flow, {})
        assert out["id"] == flow and out["phases"]
        for ph in out["phases"]:
            for st in ph["steps"]:
                assert set(st["agents"]) <= set(AGENTS)
            if ph["lead"]:
                assert ph["lead"] in AGENTS


def test_dynamic_steps(project_root, cfg):
    out = flows.resolve(project_root, "feature", {})
    dev = next(p for p in out["phases"] if p["id"] == "sviluppo")
    kinds = [s["dynamic"] for s in dev["steps"]]
    assert "developers_from_plan" in kinds and "plus_routing" in kinds
    plus = next(s for s in dev["steps"] if s["dynamic"] == "plus_routing")
    assert "SecuritySAST" in plus["agents"]
    last = dev["steps"][-1]
    assert last["priority"] == 4 and last["parallel"] is True
    arch = next(p for p in out["phases"] if p["id"] == "architettura")
    assert arch["gate"] == "approval" and arch["gate_when"] == "architecture_changed"


def test_unknown_flow(project_root, cfg):
    with pytest.raises(AvtError) as e:
        flows.resolve(project_root, "studio", {})
    assert _code(e) == "FLOW_UNKNOWN" and e.value.status == "fail"


def test_port_flow(project_root, cfg):
    phases = {p["id"]: p for p in flows.resolve(project_root, "port", {})["phases"]}
    assert list(phases) == ["contesto", "requisiti", "architettura", "piano", "sviluppo", "accettazione"]
    assert [phases[p]["gate"] for p in ("requisiti", "architettura")] == ["approval", "approval"]
    assert phases["piano"]["lead"] == "PortingLead"
    steps = phases["sviluppo"]["steps"]
    order = [next(i for i, s in enumerate(steps) if test(s)) for test in (
        lambda s: s.get("dynamic") == "developers_from_plan", lambda s: s["agents"] == ["PortEquivalenceVerifier"],
        lambda s: s.get("dynamic") == "plus_routing")]
    assert order == sorted(order) and not steps[order[1]].get("optional")


def test_release_flow(project_root, cfg):
    phases = flows.resolve(project_root, "release", {})["phases"]
    assert [p["id"] for p in phases] == ["contesto", "rilascio"]
    last = phases[-1]
    agents = [a for step in last["steps"] for a in step["agents"]]
    assert last["lead"] == "DeliveryLead" and last["gate"] == "approval"
    assert agents.index("SupplyChainSecurity") < agents.index("DeploymentOrchestrator") < agents.index("ObservabilitySRE")
    assert "CloudCostFinOps" not in agents  # nel modello stack.cloud è none


def test_flow_added_after_the_project_was_created(project_root, cfg):
    """Un profiles.yaml copiato prima della fase 2D non ha `release`: si usa quello del plugin."""
    path = project_root / ".team-memory/config/profiles.yaml"
    old = yaml.safe_load(path.read_text(encoding="utf-8"))
    del old["flows"]["release"]
    path.write_text(yaml.safe_dump(old), encoding="utf-8")
    assert flows.resolve(project_root, "release", {})["phases"][-1]["lead"] == "DeliveryLead"


def test_profiles_missing(project_root):
    with pytest.raises(AvtError) as e:
        flows.resolve(project_root, "feature", {})
    assert _code(e) == "CONFIG_MISSING" and e.value.status == "not_run"


def _write_profile(cfg, step_yaml, extra=""):
    text = ("schema_version: 1\nflows:\n  feature:\n    phases:\n      - id: contesto\n"
            f"        steps:\n          - {step_yaml}\n{extra}        gate: none\n")
    (cfg / "profiles.yaml").write_text(text, encoding="utf-8")


def test_profile_unknown_agent(project_root, cfg):
    _write_profile(cfg, "[Ghost]")
    with pytest.raises(AvtError) as e:
        flows.load_profiles(project_root)
    assert _code(e) == "CONFIG_INVALID"


def test_profile_invalid_structure(project_root, cfg):
    _write_profile(cfg, "{parallel: [ContextKnowledge], pippo: 1}")
    with pytest.raises(AvtError) as e:
        flows.load_profiles(project_root)
    assert _code(e) == "CONFIG_INVALID"
    _write_profile(cfg, "[ContextKnowledge]", "        colore: blu\n")
    with pytest.raises(AvtError) as e:
        flows.load_profiles(project_root)
    assert _code(e) == "CONFIG_INVALID"
    _write_profile(cfg, "[ContextKnowledge]")
    (cfg / "profiles.yaml").write_text(
        (cfg / "profiles.yaml").read_text(encoding="utf-8").replace("none", "boh"),
        encoding="utf-8")
    with pytest.raises(AvtError) as e:
        flows.load_profiles(project_root)
    assert _code(e) == "CONFIG_INVALID"


def test_record_and_load(project_root, cfg):
    with pytest.raises(AvtError) as e:
        flows.load_recorded(project_root)
    assert _code(e) == "FLOW_NOT_RECORDED" and e.value.status == "not_run"
    resolved = flows.resolve(project_root, "fix", {})
    path = flows.record(project_root, "fix", {}, resolved)
    assert path.name == "flusso.json"
    data = flows.load_recorded(project_root)
    assert data["flow"] == "fix" and data["schema_version"] == 1
    assert data["resolved"]["id"] == "fix" and data["facts"] == {}


def test_cli_record(project_root, cfg, run_script):
    flusso = project_root / ".team-memory" / "stato" / "flusso.json"
    code, out = run_script(SCRIPT, "feature", "--fact", "architecture_changed=false")
    assert code == 0 and out["status"] == "pass" and out["recorded"] is None
    assert out["flow"]["id"] == "feature" and not flusso.exists()
    code, out = run_script(SCRIPT, "feature", "--fact", "architecture_changed=false", "--record")
    assert code == 0 and out["recorded"]
    data = json.loads(flusso.read_text(encoding="utf-8"))
    assert data["flow"] == "feature" and data["facts"] == {"architecture_changed": "false"}


def test_cli_bad_fact(project_root, cfg, run_script):
    for bad in ("pippo=1", "wave"):
        code, out = run_script(SCRIPT, "feature", "--fact", bad)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_cli_unknown_flow(project_root, cfg, run_script):
    code, out = run_script(SCRIPT, "studio")
    assert code == 1 and out["details"][0]["code"] == "FLOW_UNKNOWN"


def test_init_creates_all(project_root):
    out = flows.init_config(project_root)
    assert out == {"created": ["project.yaml", "profiles.yaml", "routing.yaml", "models.yaml"],
                   "existing": []}
    assert config.load_project(project_root)["name"] == "project"
    models = config.load_models(project_root)
    assert models["agents"] == DEFAULT_MODEL_RANGES
    assert models["task_types"] == TASK_TYPE_SHIFT
    assert flows.resolve(project_root, "new-project", {})["id"] == "new-project"


def test_init_keeps_existing(project_root):
    cfg_dir = project_root / ".team-memory" / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "project.yaml").write_text("name: mio\n", encoding="utf-8")
    out = flows.init_config(project_root)
    assert out["existing"] == ["project.yaml"]
    assert out["created"] == ["profiles.yaml", "routing.yaml", "models.yaml"]
    assert (cfg_dir / "project.yaml").read_text(encoding="utf-8") == "name: mio\n"


def test_init_name_slug(tmp_path, monkeypatch):
    root = tmp_path / "Multi Ag Plugin"
    root.mkdir()
    flows.init_config(root)
    assert config.load_project(root)["name"] == "multi-ag-plugin"
    assert flows.project_slug(Path("--Già__Fatto!!")) == "gi-fatto"


def test_cli_init_twice(project_root, run_script):
    code, out = run_script(SCRIPT, "init")
    assert code == 0 and out["status"] == "pass"
    assert out["created"] == ["project.yaml", "profiles.yaml", "routing.yaml", "models.yaml"]
    assert out["details"] == []
    code, out = run_script(SCRIPT, "init")
    assert code == 0 and out["created"] == []
    assert [d["code"] for d in out["details"]] == ["CONFIG_EXISTS"] * 4
    assert all(d["severity"] == "warning" for d in out["details"])


def test_cli_init_rejects_fact_and_record(project_root, run_script):
    for extra in (["--fact", "wave=first"], ["--record"]):
        code, out = run_script(SCRIPT, "init", *extra)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert not (project_root / ".team-memory" / "config").exists()


def test_evaluate_knows_the_tools_key():
    project = {"tools": {"mypy": "mypy"}}
    assert flows.evaluate("tools.mypy != none", project, {}) is True
    assert flows.evaluate("tools.mypy != none", {}, {}) is False
    # chiave facoltativa `environment` (versioni degli strumenti)
    project = {"environment": {"versions": {"node": "22"}}}
    assert flows.evaluate("environment.versions.node == 22", project, {}) is True


def test_every_flow_phase_accepts_an_approval():
    from avt.approvals import PHASES
    text = (Path(__file__).parents[1] / "skills/orchestrate-flow/templates/profiles.yaml").read_text(encoding="utf-8")
    used = {phase["id"] for flow in yaml.safe_load(text)["flows"].values() for phase in flow["phases"]}
    assert used <= set(PHASES)


# ---------------------------------------------------------------- fatti a esecuzione iniziata
def _flusso(root):
    return json.loads((root / ".team-memory/stato/flusso.json").read_text(encoding="utf-8"))


def test_fact_keeps_the_run_and_leaves_a_trace(project_root, cfg, run_script, monkeypatch):
    code, out = run_script(SCRIPT, "fact", "--fact", "architecture_changed=false")
    assert code == 3 and out["details"][0]["code"] == "FLOW_NOT_RECORDED"
    run_script(SCRIPT, "feature", "--record")
    before = _flusso(project_root)
    monkeypatch.setenv("AVT_NOW", "2026-10-17T11:00:00+02:00")
    args = (SCRIPT, "fact", "--fact", "architecture_changed=false", "--by", "ArchitectureLead")
    code, out = run_script(*args)
    assert code == 0 and out["changed"] == ["architecture_changed"]
    data = _flusso(project_root)
    assert data["recorded"] == before["recorded"] and data["resolved"] == before["resolved"]
    assert data["facts"] == {"architecture_changed": "false"}
    assert data["fact_log"] == [{"name": "architecture_changed", "value": "false", "previous": None,
                                 "at": "2026-10-17T11:00:00+02:00", "by": "ArchitectureLead",
                                 "reason": None}]
    code, out = run_script(*args)  # lo stesso valore: nulla da scrivere
    assert code == 0 and out["changed"] == [] and _flusso(project_root) == data


def test_fact_does_not_change_a_value_silently(project_root, cfg, run_script):
    run_script(SCRIPT, "feature", "--fact", "architecture_changed=false", "--record")
    before = _flusso(project_root)
    code, out = run_script(SCRIPT, "fact", "--fact", "architecture_changed=true")
    assert code == 1 and out["details"][0]["code"] == "FACT_CONFLICT"
    assert _flusso(project_root) == before
    code, out = run_script(SCRIPT, "fact", "--fact", "architecture_changed=true",
                           "--change", "nuovo servizio")
    data = _flusso(project_root)
    assert code == 0 and data["facts"] == {"architecture_changed": "true"}
    assert data["fact_log"][0]["previous"] == "false"
    assert data["fact_log"][0]["reason"] == "nuovo servizio"


def test_fact_updates_the_steps_that_depend_on_it(project_root, cfg, run_script):
    def smoke():
        phases = _flusso(project_root)["resolved"]["phases"]
        release = next(p for p in phases if p["id"] == "rilascio")
        return [s["condition"] for s in release["steps"] if "PlaywrightTest" in s["agents"]]

    run_script(SCRIPT, "new-project", "--record")
    assert smoke() == ["runtime"]
    run_script(SCRIPT, "fact", "--fact", "smoke_tests_requested=false")
    assert smoke() == [False]
    run_script(SCRIPT, "fact", "--fact", "smoke_tests_requested=true", "--change", "chiesti")
    assert smoke() == [True]
    run_script(SCRIPT, "new-project", "--fact", "smoke_tests_requested=false", "--record")
    assert smoke() == []
    run_script(SCRIPT, "fact", "--fact", "smoke_tests_requested=true", "--change", "chiesti")
    assert smoke() == [True]


def test_fact_bad_arguments(project_root, cfg, run_script):
    run_script(SCRIPT, "feature", "--record")
    before = _flusso(project_root)
    for bad in (["fact"], ["fact", "--fact", "wave=first"], ["fact", "--fact", "pippo=true"],
                ["fact", "--fact", "architecture_changed=forse"],
                ["fact", "--fact", "architecture_changed=true", "--by", "Nessuno"],
                ["fact", "--fact", "architecture_changed=true", "--change", " "],
                ["fact", "--fact", "architecture_changed=true", "--record"],
                ["feature", "--by", "ArchitectureLead"]):
        code, out = run_script(SCRIPT, *bad)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID", bad
    assert _flusso(project_root) == before


def test_fact_cannot_remove_an_approval(project_root, cfg, run_script):
    run_script(SCRIPT, "feature", "--record")
    run_script(SCRIPT, "fact", "--fact", "architecture_changed=true")
    before = _flusso(project_root)
    for extra in ([], ["--change", "ripensamento"]):
        code, out = run_script(SCRIPT, "fact", "--fact", "architecture_changed=false", *extra)
        assert code == 1 and out["details"][0]["code"] == "FACT_CONFLICT"
    assert "approvazione" in out["summary"] and _flusso(project_root) == before


# ---------------------------------------------------------------- una nuova esecuzione
def _queue(root, agent="ProductLead", task="requisiti", start=False):
    from avt import scheduler
    scheduler.enqueue(root, agent, task, "design", 1)
    if start:
        scheduler.start(root, agent, task)


def _ask(root, tmp_path, phase, answer, kind="approval"):
    from avt import approvals
    message = tmp_path / "m.md"
    message.write_text("---\nquestion: ok?\noptions:\n  - {id: ok, label: a, consequences: b}\n"
                       "  - {id: reject, label: a, consequences: b}\nrecommendation: ok\n---\n",
                       encoding="utf-8")
    apr = approvals.create(root, phase, kind, message)
    if answer:
        approvals.record(root, apr, answer)
    return apr


def _start(run_script, *extra, minute=30, flow="fix"):
    return run_script(SCRIPT, flow, "--record", *extra,
                      env={"AVT_NOW": f"2026-10-17T10:{minute}:00+02:00"})


def test_active_work_always_blocks_a_new_run(project_root, cfg, run_script):
    from avt import scheduler
    run_script(SCRIPT, "feature", "--record")
    before = _flusso(project_root)
    _queue(project_root, start=True)
    for extra in ([], ["--restart", "lo abbandono"]):
        code, out = _start(run_script, *extra)
        assert code == 1 and out["details"][0]["code"] == "FLOW_OPEN"
        assert "ProductLead su requisiti" in out["summary"] and "done" in out["summary"]
    assert _flusso(project_root) == before
    scheduler.done(project_root, "ProductLead", "requisiti", "error")  # un agente che non risponde più
    assert _start(run_script)[0] == 0


def test_a_halt_always_blocks_a_new_run(project_root, cfg, run_script):
    from avt import oversight, scheduler
    run_script(SCRIPT, "feature", "--record")
    _queue(project_root, start=True)
    oversight.set_halt(project_root, "GATE_SKIPPED", "x")
    scheduler.done(project_root, "ProductLead", "requisiti", "error")  # si chiude anche a flusso fermo
    code, out = _start(run_script, "--restart", "x")
    assert code == 1 and out["details"][0]["code"] == "FLOW_HALTED"


def test_an_open_release_needs_a_reason(project_root, cfg, run_script):
    from avt import releases
    run_script(SCRIPT, "feature", "--record")
    log = project_root / releases.LOG
    start = {"event": "start", "env": "production", "version": "1.4.0", "production": True, "approval": "APR-0001",
             "approval_line": None, "migrations": [], "at": "2026-10-17T10:00:00+02:00",
             "artifacts": [{"artifact": "dist/app.tar.gz", "digest": "a" * 64}]}
    log.write_text(json.dumps(start) + "\n", encoding="utf-8")
    code, out = _start(run_script)
    assert code == 1 and out["details"][0]["code"] == "FLOW_OPEN"
    assert "rilascio di 1.4.0 in production non concluso" in out["summary"]
    log.write_text("{\n", encoding="utf-8")
    assert "registro dei rilasci illeggibile (STATE_CORRUPT)" in _start(run_script)[1]["summary"]
    end = {"event": "finish", "env": "production", "version": "1.4.0", "result": "ok",
           "at": "2026-10-17T10:05:00+02:00"}
    log.write_text(json.dumps(start) + "\n" + json.dumps(end) + "\n", encoding="utf-8")
    assert _start(run_script)[0] == 0


@pytest.mark.parametrize("case", ["queue", "rejected", "pending"])
def test_open_work_needs_a_reason(project_root, cfg, run_script, tmp_path, case):
    from avt import scheduler
    run_script(SCRIPT, "feature", "--record")
    if case == "queue":
        _queue(project_root)
    else:
        _ask(project_root, tmp_path, "requisiti", "reject" if case == "rejected" else None)
    what = "ProductLead su requisiti" if case == "queue" else "APR-0001"
    code, out = _start(run_script)
    assert code == 1 and out["details"][0]["code"] == "FLOW_OPEN"
    assert what in out["summary"] and "--restart" in out["summary"]
    assert _start(run_script, "--restart", " ")[0] == 2
    code, out = _start(run_script, "--restart", "l'utente cambia\nidea")
    assert code == 0 and [(d["code"], d["severity"]) for d in out["details"]] \
        == [("FLOW_RESTARTED", "warning")]
    assert what in out["details"][0]["message"]
    previous = _flusso(project_root)["previous"]
    assert [(p["flow"], p["started"][11:16], p["ended"][11:16], p["reason"]) for p in previous] \
        == [("feature", "10:00", "10:30", "l'utente cambia idea")]
    assert len(previous[0]["open"]) == 1 and what in previous[0]["open"][0]
    assert scheduler.status_view(project_root)["queue"] == []  # il vecchio lavoro non riparte da solo


def test_what_does_not_hold_a_run_open(project_root, cfg, run_script, tmp_path):
    run_script(SCRIPT, "new-project", "--record")
    _ask(project_root, tmp_path, "requisiti", "reject")
    _ask(project_root, tmp_path, "requisiti", "ok")  # rifatta e approvata
    _ask(project_root, tmp_path, "requisiti", "reject", "action")
    _ask(project_root, tmp_path, "rilascio", "reject")
    _ask(project_root, tmp_path, "rilascio-produzione", "ok")
    code, out = _start(run_script)
    assert code == 0 and out["details"] == []
    previous = _flusso(project_root)["previous"]
    assert (previous[0]["reason"], previous[0]["open"]) == (None, [])
    _ask(project_root, tmp_path, "requisiti", "ok")
    assert _start(run_script, minute=31)[0] == 0
    assert [p["flow"] for p in _flusso(project_root)["previous"]] == ["new-project", "fix"]


def test_history_has_a_limit(project_root, cfg):
    resolved = flows.resolve(project_root, "fix", {})
    for _ in range(flows.MAX_PREVIOUS + 3):
        flows.record(project_root, "fix", {}, resolved)
    assert len(flows.load_recorded(project_root)["previous"]) == flows.MAX_PREVIOUS


def test_a_forced_restart_is_not_pushed_out(project_root, cfg, tmp_path):
    resolved = flows.resolve(project_root, "fix", {})
    flows.record(project_root, "feature", {}, resolved)
    _ask(project_root, tmp_path, "requisiti", "reject")
    flows.record(project_root, "fix", {}, resolved, "lo abbandono")
    _ask(project_root, tmp_path, "requisiti", "ok")
    for _ in range(flows.MAX_PREVIOUS + 5):
        flows.record(project_root, "fix", {}, resolved)
    previous = flows.load_recorded(project_root)["previous"]
    assert len(previous) == flows.MAX_PREVIOUS + 1 and previous[0]["reason"] == "lo abbandono"


def test_forced_restarts_over_the_limit_are_counted(project_root, cfg, tmp_path):
    resolved = flows.resolve(project_root, "fix", {})
    flows.record(project_root, "fix", {}, resolved)
    _ask(project_root, tmp_path, "requisiti", "reject")  # stesso secondo: resta aperta ogni volta
    for _ in range(flows.MAX_ABANDONED + 3):
        flows.record(project_root, "fix", {}, resolved, "x")
    data = flows.load_recorded(project_root)
    assert len(data["previous"]) == flows.MAX_ABANDONED and data["previous_lost"] == 3
    flows.mark_reported(project_root, data["previous"], 2)
    assert flows.load_recorded(project_root)["previous_lost"] == 1  # una persa dopo la lettura resta
    flows.mark_reported(project_root, [], 1)
    flows.record(project_root, "fix", {}, resolved, "x")
    assert flows.load_recorded(project_root)["previous_lost"] == 0  # la più vecchia era già riportata


@pytest.mark.parametrize("trace", ["queue", "done", "wave", "cancelled", "custom", "approval"])
def test_a_missing_flow_file_does_not_skip_the_checks(project_root, cfg, run_script, tmp_path, trace):
    from avt import scheduler
    if trace == "approval":
        _ask(project_root, tmp_path, "requisiti", "ok")
    else:
        task = {"wave": "W01-avvio", "custom": "fase-del-progetto"}.get(trace, "requisiti")
        _queue(project_root, task=task, start=trace in ("done", "wave", "custom"))
        if trace == "cancelled":
            scheduler.cancel(project_root, "ProductLead", task, "prova")
        elif trace != "queue":
            scheduler.done(project_root, "ProductLead", task, "DONE")
    code, out = _start(run_script)
    assert code == 1 and out["details"][0]["code"] == "FLOW_OPEN" and "flusso.json" in out["summary"]
    assert _start(run_script, "--restart", "file perso")[0] == 0
    run = _flusso(project_root)["previous"][0]
    assert (run["flow"], run["started"]) == (None, None) and "flusso.json assente" in run["open"][0]
    assert scheduler.status_view(project_root)["queue"] == []


def test_the_first_flow_starts_after_mail_and_actions(project_root, cfg, run_script, tmp_path):
    from avt import scheduler
    _queue(project_root, "MailArchiveAnalyst", "mail", start=True)
    scheduler.done(project_root, "MailArchiveAnalyst", "mail", "DONE")
    _ask(project_root, tmp_path, "contesto", None, "action")
    code, out = _start(run_script)
    assert code == 0 and out["details"] == [] and _flusso(project_root)["previous"] == []


def test_an_unreadable_flow_needs_a_reason(project_root, cfg, run_script):
    path = project_root / ".team-memory/stato/flusso.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{", encoding="utf-8")
    assert _start(run_script)[1]["details"][0]["code"] == "FLOW_OPEN"
    assert _start(run_script, "--restart", "file rovinato")[0] == 0
    assert "illeggibile" in _flusso(project_root)["previous"][0]["open"][0]


@pytest.mark.parametrize("args", [["feature", "--restart", "x"], ["init", "--restart", "x"],
                                  ["fact", "--fact", "architecture_changed=true", "--restart", "x"]])
def test_restart_goes_with_record(project_root, cfg, run_script, args):
    code, out = run_script(SCRIPT, *args)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
