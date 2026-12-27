"""Gate del flusso `port`: ogni wave dice quali moduli porta e ognuno ha un confronto riuscito e attuale."""
import json
import sys

import pytest
import yaml
from reqfactory import make_wave, write_wave

from avt import approvals, equivalence, flows, phasegate, waveplan, wavegate
from avt.errors import AvtError
from avt.requirements import parse_text
from avt.result import Detail
from test_wavegate import _green, _ruling

GATE = "skills/wave-exit-gate/scripts/wave-gate.py"
MISSING = "EQUIVALENCE_NOT_PROVEN"


def _flow(root, flow="port"):
    flows.init_config(root)
    flows.record(root, flow, {}, flows.resolve(root, flow, {}), "prova")


def _modules(root, value):
    path = root / "docs" / "waves" / "wave-03-ordini.md"
    text = "\n".join(ln for ln in path.read_text(encoding="utf-8").split("\n")
                     if not ln.startswith("port_modules:"))
    path.write_text(text.replace("id: W03\n", f"id: W03\nport_modules: {value}\n", 1), encoding="utf-8")


def _found(root):
    return [(d.code, d.severity, d.where) for d in wavegate.check(root, "W03")]


@pytest.fixture
def port(project_root, monkeypatch):
    """Una wave verde nel flusso `port`; `state` dice che cosa risponde l'equivalenza di ogni modulo."""
    _green(project_root, monkeypatch)
    state = {}
    monkeypatch.setattr(equivalence, "proof", lambda root, module: (
        None if state.get(module) == "pass" else
        Detail(MISSING, "error", f"{module}: {state.get(module, 'mai confrontato')}", module),
        module not in state))
    _flow(project_root)
    return project_root, state


def test_other_flows_are_untouched(project_root, monkeypatch):
    _green(project_root, monkeypatch)
    assert _found(project_root) == []  # nessun flusso registrato
    _flow(project_root, "new-project")
    assert _found(project_root) == []


def test_port_wave_must_declare_its_modules(port):
    root, _ = port
    assert _found(root) == [("WAVE_INVALID", "error", "W03")]
    _modules(root, "[]")
    assert _found(root) == []  # wave di impalcatura: lo dice e non porta nulla
    for bad in ("ordini", "[1]", "['']", "{a: b}"):
        _modules(root, bad)
        assert _found(root) == [("WAVE_INVALID", "error", "W03")], bad


def test_every_module_needs_a_standing_equivalence(port):
    root, state = port
    _modules(root, "[ordini, listino, ordini]")
    assert _found(root) == [(MISSING, "error", "ordini"), (MISSING, "error", "listino")]
    state["ordini"] = "pass"
    assert _found(root) == [(MISSING, "error", "listino")]
    state["listino"] = "pass"
    assert _found(root) == []


def test_declared_modules_count_even_without_a_recorded_flow(project_root, monkeypatch):
    _green(project_root, monkeypatch)
    _modules(project_root, "[ordini]")
    assert _found(project_root) == [(MISSING, "error", "ordini")]


@pytest.mark.parametrize("agent, expected", [
    ("`CodePorting`", ("WAVE_INVALID", "error", "W03")), ("CodePorting (opus)", ("WAVE_INVALID", "error", "W03")),
    ("codeporting", ("WAVE_INVALID", "error", "W03")), ("**PlatformPorting**", (MISSING, "warning", "W03")),
    ("DatabasePorting", (MISSING, "warning", "W03"))])
def test_empty_list_with_a_porting_task_is_never_silent(port, agent, expected):
    root, _ = port
    path = root / "docs" / "waves" / "wave-03-ordini.md"
    _modules(root, "[]")
    path.write_text(path.read_text(encoding="utf-8").replace(
        "**Agente:** BackendEngineer", f"**Agente:** {agent}", 1), encoding="utf-8")
    assert _found(root) == [expected]


def _ask(root, tmp_path, line, answer="approve", kind="action"):
    message = tmp_path / "domanda.md"
    message.write_text(f"---\nquestion: |-\n  Chiudo senza prova?\n  {line}\noptions:\n"
                       "  - {id: approve, label: Si, consequences: Nessuna prova}\n"
                       "  - {id: reject, label: No, consequences: Resta aperto}\nrecommendation: reject\n---\nx\n",
                       encoding="utf-8")
    apr = approvals.create(root, "sviluppo", kind, message)
    if answer:
        approvals.record(root, apr, answer)
    return apr


def test_only_the_user_closes_a_module_without_proof(port, tmp_path, run_script):
    root, state = port
    _modules(root, "[ordini]")
    refused = [(MISSING, "error", "ordini")]
    _ruling(root, "salto:sviluppo:PortEquivalenceVerifier")  # un ruling lo scrive il manager: non basta
    assert _found(root) == refused
    _ask(root, tmp_path, "skip equivalence: listino")  # un altro modulo
    _ask(root, tmp_path, "skip equivalence: ordini", answer=None)
    _ask(root, tmp_path, "skip equivalence: ordini", answer="reject")
    assert _found(root) == refused
    with pytest.raises(AvtError, match="kind action"):  # il sì a una fase non porta con sé questa riga
        _ask(root, tmp_path, "skip equivalence: ordini", kind="approval")
    apr = _ask(root, tmp_path, "skip equivalence: ordini")
    assert _found(root) == [(MISSING, "warning", "ordini")]
    code, out = run_script(GATE, "--root", str(root), "check", "--wave", "W03")
    assert code == 0 and out["status"] == "pass"
    assert [d["severity"] for d in out["details"]] == ["warning"] and apr in out["details"][0]["message"]
    assert "1" in out["summary"]
    state["ordini"] = "bug nel nuovo"  # il confronto si può fare: il sì di prima non copre ciò che ha trovato
    assert _found(root) == refused
    del state["ordini"]
    _ask(root, tmp_path, "skip equivalence: ordini", answer="reject")  # conta l'ultima risposta
    assert _found(root) == refused


def test_a_yes_from_a_previous_run_does_not_count(port, tmp_path, monkeypatch):
    root, _ = port
    _modules(root, "[ordini]")
    _ask(root, tmp_path, "skip equivalence: ordini")
    assert _found(root) == [(MISSING, "warning", "ordini")]
    monkeypatch.setenv("AVT_NOW", "2026-10-18T10:00:00+02:00")
    _flow(root)
    assert _found(root) == [(MISSING, "error", "ordini")]


def test_acceptance_rechecks_every_wave(port):
    root, state = port
    _modules(root, "[ordini]")
    write_wave(root, "wave-04-x.md", make_wave("W04", ["W03"], [{}], port_modules=["listino"]))

    def codes():
        details, _ = phasegate.check(root, "accettazione", None)
        return [(d.code, d.where) for d in details if d.code == MISSING]
    assert codes() == [(MISSING, "ordini"), (MISSING, "listino")]
    state.update(ordini="pass", listino="pass")
    assert codes() == []
    state["ordini"] = "risultati vecchi"  # una wave successiva ha cambiato il codice comune
    assert codes() == [(MISSING, "ordini")]
    state["ordini"] = "pass"
    config = root / ".team-memory" / "config" / "project.yaml"
    config.write_text(config.read_text(encoding="utf-8") + "porting: {modules: {dimenticato: {}}}\n", encoding="utf-8")
    assert codes() == [(MISSING, "dimenticato")]  # configurato, ma nessuna wave lo dichiara


def test_acceptance_with_an_unreadable_wave_stays_closed(port):
    root, state = port
    _modules(root, "[]")
    write_wave(root, "wave-04-x.md", "---\ntype: wave\nid: [\n---\n")
    assert "WAVE_INVALID" in [d.code for d in wavegate.closing(root)]


def test_acceptance_needs_every_wave_closed(port):
    root, _ = port
    _modules(root, "[]")
    assert wavegate.closing(root) == []
    write_wave(root, "wave-04-x.md", make_wave("W04", ["W03"], [{}], port_modules=[]))
    details = wavegate.closing(root)
    assert "TASK_NOT_COMPLETE" in [d.code for d in details]
    assert all(d.message.startswith("W04") for d in details)


def test_a_wave_of_earlier_work_is_declared_not_required(port, monkeypatch):
    """Un progetto nato con un altro flusso ha wave chiuse senza `port_modules`: non si riscrivono."""
    root, _ = port
    monkeypatch.setenv("AVT_NOW", "2026-10-18T10:00:00+02:00")
    _flow(root)
    assert _found(root) == []
    assert [(d.severity, d.where) for d in wavegate.closing(root)] == [("warning", "W03")]
    found, _ = waveplan.load_dir(root, "docs/waves")
    assert not any("port_modules" in d.message for d in waveplan.validate(root, found, parse_text("# R\n", "r.md"), 5))
    _modules(root, "[ordini]")  # chi li dichiara è controllato anche se il flusso è stato registrato di nuovo
    assert (MISSING, "error", "ordini") in [(d.code, d.severity, d.where) for d in wavegate.closing(root)]


def test_plan_validation_asks_for_the_modules(project_root):
    doc = parse_text("# R\n", "r.md")

    def codes(**meta):
        write_wave(project_root, "wave-01-a.md", make_wave("W01", [], [{}], **meta))
        found, _ = waveplan.load_dir(project_root, "docs/waves")
        return [d.code for d in waveplan.validate(project_root, found, doc, 5) if d.code == "WAVE_INVALID"]
    assert codes() == []
    _flow(project_root)
    assert codes() == ["WAVE_INVALID"]
    assert codes(port_modules=[]) == codes(port_modules=["ordini"]) == []
    assert codes(port_modules="ordini") == ["WAVE_INVALID"]


def test_plan_validation_counts_the_porting_tasks(project_root):
    _flow(project_root)
    text = make_wave("W01", [], [{}, {}], port_modules=["ordini"]).replace("BackendEngineer", "CodePorting")
    write_wave(project_root, "wave-01-a.md", text)
    found, _ = waveplan.load_dir(project_root, "docs/waves")
    details = waveplan.validate(project_root, found, parse_text("# R\n", "r.md"), 5)
    assert [(d.code, d.severity) for d in details if "CodePorting" in d.message] == [("WAVE_INVALID", "warning")]


def test_unreadable_flow_is_never_taken_for_another_flow(port):
    root, _ = port
    (root / ".team-memory" / "stato" / "flusso.json").write_text("{", encoding="utf-8")
    with pytest.raises(AvtError, match="illeggibile"):
        wavegate.check(root, "W03")


PROGRAM = "import json,sys\nd = json.load(sys.stdin)\nprint(json.dumps({'totale': d['n'] * %s}))\n"


def test_wave_gate_with_a_real_comparison(project_root, monkeypatch, run_script):
    """Dal confronto vero al gate: mai confrontato, equivalente, codice cambiato dopo, bug nel nuovo."""
    root = project_root
    _green(root, monkeypatch)
    _modules(root, "[ordini]")
    config = root / ".team-memory" / "config" / "project.yaml"
    config.write_text(config.read_text(encoding="utf-8") + yaml.safe_dump({"porting": {"modules": {"ordini": {
        "old": [sys.executable, "vecchio.py"], "new": [sys.executable, "nuovo.py"],
        "sources": {"old": ["vecchio.py"], "new": ["nuovo.py"]}}}}}), encoding="utf-8")
    (root / "vecchio.py").write_text(PROGRAM % 2, encoding="utf-8")
    (root / "nuovo.py").write_text(PROGRAM % 2, encoding="utf-8")
    cases = root / "casi"
    cases.mkdir()
    for n in range(3):
        (cases / f"c{n}.json").write_text(json.dumps({"n": n}), encoding="utf-8")

    def gate():
        code, out = run_script(GATE, "--root", str(root), "check", "--wave", "W03")
        return code, [d["message"] for d in out["details"]]

    def compare():
        run_script("skills/port-equivalence/scripts/diff-harness.py", "--root", str(root),
                   "--module", "ordini", "--inputs", "casi")
    code, messages = gate()
    assert code == 1 and "mai confrontato" in messages[0]
    compare()
    assert gate() == (0, [])
    (root / "nuovo.py").write_text(PROGRAM % 3, encoding="utf-8")
    code, messages = gate()  # una correzione dopo l'equivalenza, senza rifarla
    assert code == 1 and len(messages) == 1
    compare()
    code, messages = gate()
    assert code == 1 and "2 differenze aperte" in messages[0]  # con n=0 il risultato è lo stesso
