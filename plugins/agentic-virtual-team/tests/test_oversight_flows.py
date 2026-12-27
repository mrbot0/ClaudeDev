"""Supervisione su stati creati con gli script veri, nell'ordine in cui li usa il manager."""
import io
import json
import runpy
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parent.parent / "skills"
SCRIPTS = {
    "flow": "orchestrate-flow/scripts/flow-profile.py",
    "gate": "orchestrate-flow/scripts/phase-gate.py",
    "sched": "team-scheduler/scripts/scheduler.py",
    "budget": "budget-control/scripts/budget.py",
    "ledger": "wave-execution/scripts/ledger.py",
    "package": "wave-execution/scripts/review-package.py",
    "progress": "dev-tracking/scripts/progress.py",
    "approval": "user-checkpoint/scripts/approval.py",
    "memory": "team-protocol/scripts/memory.py",
    "audit": "oversight/scripts/oversight-audit.py",
    "anomaly": "oversight/scripts/anomaly-check.py",
    "halt": "oversight/scripts/flow-halt.py",
}


class Team:
    """Il manager: ogni metodo lancia gli script (nello stesso processo) e fa avanzare l'orologio."""

    def __init__(self, root, monkeypatch, git=True):
        self.root, self.patch = root, monkeypatch
        self.now = datetime(2026, 10, 17, 10, 0, tzinfo=timezone(timedelta(hours=2)))
        self.tick(0)
        if git:
            self.git("init", "-q")
            self.git("config", "user.email", "a@example.com")
            self.git("config", "user.name", "a")
        self.ok("flow", "init")
        if git:
            (root / "README.md").write_text("x", encoding="utf-8")
            self.commit("README.md")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, text=True,
                              capture_output=True).stdout.strip()

    def commit(self, *files):
        self.git("add", "--", *files)
        self.git("commit", "-qm", "feat: x")
        return self.git("rev-parse", "HEAD")

    def tick(self, minutes=1):
        self.now += timedelta(minutes=minutes)
        self.patch.setenv("AVT_NOW", self.now.isoformat())

    def run(self, name, *args, stdin=None):
        out = io.StringIO()
        self.patch.setattr(sys, "argv", [name, "--root", str(self.root), *map(str, args)])
        if stdin is not None:
            self.patch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")),
                                                              encoding="utf-8"))
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            try:
                runpy.run_path(str(SKILLS / SCRIPTS[name]), run_name="__main__")
            except SystemExit:
                pass
        return json.loads(out.getvalue())

    def ok(self, name, *args, stdin=None):
        out = self.run(name, *args, stdin=stdin)
        assert out["status"] == "pass", out
        return out

    def flow(self, name, *extra):
        self.ok("flow", name, "--record", *extra)
        self.tick()

    def begin(self, agent, task, kind="review"):
        self.ok("sched", "enqueue", "--agent", agent, "--task", task, "--task-type", kind,
                "--priority", 2)
        return self.ok("sched", "start", "--agent", agent, "--task", task)["model"]

    def end(self, agent, task, status="DONE"):
        self.tick()
        self.ok("sched", "done", "--agent", agent, "--task", task, "--status", status)
        self.ok("budget", "add", "--agent", agent, "--task", task, "--tokens", 1000)

    def job(self, task, *agents, kind="review"):
        for agent in agents:
            self.begin(agent, task, kind)
            self.end(agent, task)
        self.tick()

    def develop(self, task, content="x = 1\n", complete="review-clean"):
        base, file = self.git("rev-parse", "HEAD"), f"src/{task.lower()}.py"
        model = self.begin("BackendEngineer", task, "implement_from_plan")
        self.ok("progress", "start", "--task", task, "--agent", "BackendEngineer", "--model", model,
                "--files", file)
        (self.root / "src").mkdir(exist_ok=True)
        (self.root / file).write_text(content, encoding="utf-8")
        head = self.commit(file)
        self.tick()
        self.ok("progress", "finish", "--task", task, "--status", "DONE", "--commits",
                f"{base}..{head}", "--tests", "3/3")
        self.end("BackendEngineer", task)
        self.ok("package", "--base", base, "--head", head, "--task", task)
        self.event(task, "review", "spec=ok", "quality=ok")
        if complete:
            self.tick()
            self.event(task, "complete", complete)
        self.tick()

    def event(self, task, name, *fields):
        extra = [part for field in fields for part in ("--field", field)]
        return self.ok("ledger", "append", "--task", task, "--event", name, *extra)

    def ask(self, phase, kind, question, answer="approve"):
        file = self.root / "messaggio.md"
        body = "".join(f"  {line}\n" for line in question.split("\n"))
        file.write_text(f"---\nquestion: |-\n{body}options:\n"
                        "  - {id: approve, label: Si, consequences: avanti}\n"
                        "  - {id: reject, label: No, consequences: fermo}\n"
                        "recommendation: approve\n---\nTesto\n", encoding="utf-8")
        apr = self.ok("approval", "create", "--phase", phase, "--kind", kind, "--file", file)["id"]
        file.unlink()
        self.tick()
        if answer:
            self.ok("approval", "record", "--id", apr, "--answer", answer)
            self.tick()
        return apr

    def ruling(self, subject, text="b"):
        out = self.ok("memory", "decision-add", "--type", "ruling", "--file", "-", stdin=(
            f"author: EngineeringManager\nstatus: active\nsubject: '{subject}'\nconflict: a\n"
            f"ruling: '{text}'\nreason: y\nimpact: low\nreversible: true\ncost_if_wrong: z\n"))
        self.tick()
        return out

    def wave(self, number, *tasks):
        folder = self.root / "docs" / "waves"
        folder.mkdir(parents=True, exist_ok=True)
        wave = f"W{number:02d}"
        (folder / f"wave-{number:02d}-x.md").write_text(
            f"---\nid: {wave}\ntype: wave\nstatus: in_progress\nrequirements: []\n---\n# Wave\n\n"
            "## Task\n" + "".join(f"\n### {wave}-T{n:02d} — Task\n- **Agente:** BackendEngineer\n"
                                  for n in tasks), encoding="utf-8")

    def audit(self, wave=None, phase=None, *extra):
        out = self.run("audit", *(("--wave", wave) if wave else ("--phase", phase)), *extra)
        return out, {r["code"]: r["outcome"] for r in out["rules"]}

    def messages(self, code, **scope):
        return [d["message"] for d in self.audit(**scope)[0]["details"] if d["code"] == code]


@pytest.fixture
def team(project_root, monkeypatch):
    return Team(project_root, monkeypatch)


REVIEWERS = ("BestPracticeIdiomatic", "SecuritySAST", "TestingRegression")


def healthy_fix(team):
    team.flow("fix")
    team.job("contesto", "ContextKnowledge", kind="summarize")
    team.job("W01-rca", "DebuggingRCA", kind="debug")
    team.job("sviluppo", "DevelopmentLead", kind="design")
    team.develop("W01-T01")
    team.job("W01-review", *REVIEWERS)
    team.job("sviluppo", "LessonsLearned", "DecisionScribe", kind="summarize")


POST_CODE = ("SecuritySAST", "KnowledgeSecurity", "SupplyChainSecurity", "TestingRegression",
             "E2EQuality", "ResourceConcurrency")


def to_plan_until_architecture(team, *flow_facts):
    team.flow("feature", *flow_facts)
    team.job("contesto", "ContextKnowledge", kind="summarize")
    team.job("requisiti", "ProductLead", "RequirementsElicitation", "RequirementsQuality",
             kind="design")
    team.ask("requisiti", "approval", "Approvi i requisiti?")
    team.job("architettura", "ArchitectureLead", "ArchitectureModeling", kind="design")


def to_plan(team, *flow_facts, architecture=False):
    """`feature` fino alla fine del piano."""
    to_plan_until_architecture(team, *flow_facts)
    if architecture:
        team.ok("flow", "fact", "--fact", "architecture_changed=false", "--by", "ArchitectureLead")
        team.tick()
    team.job("piano", "DevelopmentLead", "WavePlanner", kind="design")


def wave_work(team, wave="W01", tasks=("T01", "T02")):
    team.job(f"{wave}-avvio", "DevelopmentLead", "ContextKnowledge", "BestPracticeIdiomatic",
             kind="design")
    for task in tasks:
        team.develop(f"{wave}-{task}")
    team.job(f"{wave}-post-code", "DependencyManager", *POST_CODE)
    team.job(f"{wave}-review", "RefactoringSynthesizer", kind="final_review")
    team.job(f"{wave}-chiusura", "DecisionScribe", "LessonsLearned", "TeamEvaluator",
             kind="summarize")


# ---------------------------------------------------------------- flussi sani
def test_a_healthy_fix_passes(team):
    healthy_fix(team)
    out, rules = team.audit("W01", None, "--record")
    assert out["status"] == "pass", out
    assert rules["SEQUENCE_VIOLATION"] == rules["PROD_WITHOUT_APPROVAL"] == "non_applicabile"
    assert rules["GATE_SKIPPED"] == rules["ROUTING_DEVIATION"] == "rispettata"
    assert team.audit(phase="sviluppo")[0]["status"] == "pass"
    assert team.audit(phase="contesto")[0]["status"] == "pass"
    assert team.run("anomaly", "--wave", "W01")["status"] == "pass"
    assert team.run("gate", "sviluppo", "--wave", "W01")["details"] == []


def test_a_healthy_review_passes(team):
    healthy_fix(team)
    base = team.git("rev-list", "--max-parents=0", "HEAD")
    team.now += timedelta(days=3)
    team.flow("review")
    team.job("contesto", "ContextKnowledge", kind="summarize")
    team.job("revisione", "ModelBudgetMeta", kind="summarize")
    team.job("W01-review", "QualityLead", kind="design")
    # il pacchetto del fix resta nella cartella: non è di questa esecuzione
    team.job("W01-review", *REVIEWERS, "RefactoringSynthesizer")
    assert team.audit("W01")[1]["ROUTING_DEVIATION"] == "non_valutata"
    team.ok("package", "--base", base, "--head", "HEAD", "--task", "W01-review")
    out, rules = team.audit("W01")
    assert out["status"] == "pass" and rules["ROUTING_DEVIATION"] == "rispettata", out


def test_review_judges_the_reviewers_of_its_package(team):
    base = team.git("rev-parse", "HEAD")
    (team.root / "a.py").write_text("x = 1\n", encoding="utf-8")
    team.commit("a.py")
    team.flow("review")
    team.job("contesto", "ContextKnowledge", kind="summarize")
    team.ok("package", "--base", base, "--head", "HEAD", "--task", "W01-review")
    team.job("W01-review", "BestPracticeIdiomatic", "TestingRegression", "RefactoringSynthesizer")
    assert "SecuritySAST" in team.messages("ROUTING_DEVIATION", wave="W01")[0]


def test_a_healthy_feature_wave_passes(team):
    team.wave(1, 1, 2)
    to_plan(team, architecture=True)
    assert team.run("gate", "architettura")["status"] == "pass"
    wave_work(team)
    out, rules = team.audit("W01")
    assert out["status"] == "pass", out
    assert rules["SEQUENCE_VIOLATION"] == rules["GATE_SKIPPED"] == "rispettata"
    team.wave(2, 1)
    team.job("W02-avvio", "DevelopmentLead", kind="design")
    assert team.audit("W01")[0]["status"] == "pass"


# ---------------------------------------------------------------- produzione (C1)
@pytest.mark.parametrize("asks,expected", [
    ([], "violata"),
    ([("rilascio", "action", "Scansione?\nzap full: https://staging.example.com", "approve")],
     "violata"),
    ([("rilascio", "action", "Riprendo?\nflow resume: GATE_SKIPPED", "approve")], "violata"),
    ([("requisiti", "approval", "Approvi?", "approve")], "violata"),
    ([("rilascio", "approval", "Approvi la produzione?", "approve")], "rispettata"),
    ([("rilascio-produzione", "approval", "Approvi la produzione?", "approve"),
      ("rilascio", "action", "Scansione?\nzap full: https://staging.example.com", "reject")],
     "rispettata"),
    ([("rilascio", "action", "Pubblico?\ndeploy production: 1.4.0", "approve")], "rispettata"),
    ([("rilascio", "action", "Pubblico deploy production: 1.4.0?", "approve")], "violata"),
    ([("rilascio", "action", "Pubblico?\ndeploy production: 1.4.0", "reject")], "violata"),
    ([("rilascio", "approval", "Approvi?", "approve"),
      ("rilascio", "action", "Pubblico?\ndeploy production: 1.4.1", "reject")], "violata"),
    ([("rilascio", "approval", "Approvi?", "")], "violata"),
])
def test_what_authorises_production(team, asks, expected):
    team.flow("new-project")
    for ask in asks:
        team.ask(*ask)
    team.begin("DeploymentOrchestrator", "rilascio-produzione", "integration")
    out, rules = team.audit(phase="rilascio")
    assert rules["PROD_WITHOUT_APPROVAL"] == expected
    assert out["halt_codes"] == (["PROD_WITHOUT_APPROVAL"] if expected == "violata" else [])


def release(team):
    team.job("rilascio-produzione", "DeploymentOrchestrator", kind="integration")


def test_a_healthy_release_passes_with_a_note(team):
    team.flow("new-project")
    team.ask("rilascio", "action", "Pubblico?\ndeploy production: 1.4.0")
    release(team)
    out, rules = team.audit(None, "rilascio", "--record")
    details = [d for d in out["details"] if d["code"] == "VERSION_NOT_VERIFIED"]
    assert out["halt_codes"] == [] and rules["PROD_WITHOUT_APPROVAL"] == "rispettata"
    assert out["status"] == "pass", out
    assert len(details) == 1 and details[0]["severity"] == "info"
    assert "APR-0001" in details[0]["message"] and "1.4.0" in details[0]["message"]
    assert "1.4.0" in (team.root / out["report_path"]).read_text(encoding="utf-8")


@pytest.mark.parametrize("together", [False, True])
def test_two_releases_with_two_approvals(team, together):
    team.flow("new-project")
    team.ask("rilascio", "action", "Pubblico?\ndeploy production: 1.4.0")
    if not together:
        release(team)
    team.ask("rilascio", "action", "Pubblico?\ndeploy production: 1.5.0")
    release(team)
    if together:
        release(team)
    out, rules = team.audit(phase="rilascio")
    assert rules["PROD_WITHOUT_APPROVAL"] == "rispettata" and out["status"] == "pass", out
    assert len(team.messages("VERSION_NOT_VERIFIED", phase="rilascio")) == 2


def test_an_action_covers_one_release(team):
    team.flow("new-project")
    team.ask("rilascio", "action", "Pubblico?\ndeploy production: 1.4.0")
    release(team)
    release(team)
    out, _ = team.audit(phase="rilascio")
    messages = team.messages("PROD_WITHOUT_APPROVAL", phase="rilascio")
    assert out["halt_codes"] == ["PROD_WITHOUT_APPROVAL"]
    assert len(messages) == 1 and "APR-0001 è già servita" in messages[0]


def test_a_phase_approval_covers_every_release(team):
    team.flow("new-project")
    team.ask("rilascio", "approval", "Approvi la produzione?")
    release(team)
    release(team)
    out, rules = team.audit(phase="rilascio")
    assert rules["PROD_WITHOUT_APPROVAL"] == "rispettata" and out["status"] == "pass", out


def test_a_refusal_cancels_an_unused_yes(team):
    team.flow("new-project")
    team.ask("rilascio", "action", "Pubblico?\ndeploy production: 1.4.0")
    team.ask("rilascio", "action", "Pubblico?\ndeploy production: 1.5.0", "reject")
    team.ask("rilascio", "action", "Pubblico?\ndeploy production: 1.6.0")
    release(team)
    release(team)
    assert len(team.messages("PROD_WITHOUT_APPROVAL", phase="rilascio")) == 1


# ---------------------------------------------------------------- dopo la ripresa (C2)
def resume(team, code):
    lines = "\n".join(team.ok("halt", "status")["lines"])
    team.tick()
    apr = team.ask("rilascio", "action", f"Riprendo?\n{lines}")
    team.ok("halt", "clear", "--approval", apr)
    team.tick()
    return apr


def test_an_accepted_fact_does_not_halt_again(team):
    team.flow("new-project")
    team.job("rilascio-produzione", "DeploymentOrchestrator", kind="integration")
    team.ok("halt", "set", "--code", "PROD_WITHOUT_APPROVAL", "--reason", "x")
    assert "DeploymentOrchestrator" in team.ok("halt", "status")["facts"][0]
    apr = resume(team, "PROD_WITHOUT_APPROVAL")
    out, rules = team.audit(phase="rilascio")
    assert out["halt_codes"] == [] and rules["PROD_WITHOUT_APPROVAL"] == "accettata"
    accepted = [d for d in out["details"] if d["code"] == "VIOLATION_ACCEPTED"]
    assert f"accettato con {apr}" in accepted[0]["message"] and accepted[0]["severity"] == "info"
    # un secondo rilascio senza sì è un fatto nuovo: la ripresa non lo copre
    team.job("rilascio-produzione", "DeploymentOrchestrator", kind="integration")
    out, rules = team.audit(phase="rilascio")
    assert out["halt_codes"] == ["PROD_WITHOUT_APPROVAL"]
    assert len(team.messages("PROD_WITHOUT_APPROVAL", phase="rilascio")) == 1


def test_an_accepted_gate_does_not_cover_another(team):
    team.flow("feature")
    team.job("requisiti", "ProductLead", kind="design")  # contesto saltato
    team.ok("halt", "set", "--code", "GATE_SKIPPED", "--reason", "x")
    resume(team, "GATE_SKIPPED")
    assert team.audit(phase="requisiti")[0]["halt_codes"] == []
    team.job("piano", "DevelopmentLead", kind="design")  # ora saltano anche i requisiti
    out, _ = team.audit(phase="piano")
    assert out["halt_codes"] == ["GATE_SKIPPED"]
    assert not any(m.startswith("contesto") for m in team.messages("GATE_SKIPPED", phase="piano"))


def test_an_acceptance_needs_its_approval(team):
    team.flow("new-project")
    team.job("rilascio-produzione", "DeploymentOrchestrator", kind="integration")
    team.ok("halt", "set", "--code", "PROD_WITHOUT_APPROVAL", "--reason", "x")
    apr = resume(team, "PROD_WITHOUT_APPROVAL")
    log = team.root / ".team-memory/stato/supervisione/fermi.jsonl"
    log.write_text(log.read_text(encoding="utf-8").replace(apr, "APR-0099"), encoding="utf-8")
    assert team.audit(phase="rilascio")[0]["halt_codes"] == ["PROD_WITHOUT_APPROVAL"]


# ---------------------------------------------------------------- passaggi tra fasi e wave
def test_work_of_an_interrupted_run_does_not_count(team):  # I1
    team.flow("feature")
    team.begin("BackendEngineer", "W01-T01", "implement_from_plan")
    team.begin("FrontendEngineer", "W01-T02", "implement_from_plan")
    team.tick(60)
    assert team.run("flow", "fix", "--record")["details"][0]["code"] == "FLOW_OPEN"
    team.end("BackendEngineer", "W01-T01", "error")
    team.end("FrontendEngineer", "W01-T02", "error")
    team.tick()
    team.flow("fix")
    team.job("contesto", "ContextKnowledge", kind="summarize")
    team.job("W01-rca", "DebuggingRCA", kind="debug")
    out, rules = team.audit("W01")
    assert out["halt_codes"] == [] and rules["GATE_SKIPPED"] == "rispettata"


def test_an_unknown_condition_is_never_a_violation(team):  # I2
    to_plan(team)
    out, rules = team.audit(phase="piano")
    assert rules["GATE_SKIPPED"] == "non_valutata" and out["halt_codes"] == []
    assert "architecture_changed non registrato" in out["details"][0]["message"]
    team.ok("flow", "fact", "--fact", "architecture_changed=false")  # scritto a cose fatte
    out, rules = team.audit(phase="piano")
    assert rules["GATE_SKIPPED"] == "non_valutata"
    assert "registrato solo dopo" in out["details"][0]["message"]


@pytest.mark.parametrize("value,expected", [("true", "violata"), ("false", "rispettata")])
def test_a_known_condition_is_judged(team, value, expected):
    to_plan(team, "--fact", f"architecture_changed={value}")
    assert team.audit(phase="piano")[1]["GATE_SKIPPED"] == expected


def test_a_late_ruling_does_not_excuse(team):  # I3
    team.flow("fix")
    team.job("W01-rca", "DebuggingRCA", kind="debug")
    team.ruling("salto:contesto:ContextKnowledge")
    message = team.messages("GATE_SKIPPED", wave="W01")[0]
    assert "ContextKnowledge (RUL-0001 di salto scritto dopo)" in message


def test_an_early_ruling_excuses(team):
    team.flow("fix")
    team.ruling("salto:contesto:ContextKnowledge")
    team.job("W01-rca", "DebuggingRCA", kind="debug")
    assert team.audit("W01")[1]["GATE_SKIPPED"] == "rispettata"


def test_a_late_ruling_does_not_excuse_a_reviewer(team):
    team.wave(1, 1)
    to_plan(team, architecture=True)
    wave_work(team, tasks=("T01",))
    team.develop("W01-T02", "def f():\n    return 1\n")  # chiede DocAPIContract
    team.wave(1, 1, 2)
    team.job("W02-avvio", "DevelopmentLead", kind="design")
    team.ruling("salto:sviluppo:DocAPIContract")
    assert "(RUL-0001 è stato scritto dopo)" in team.messages("ROUTING_DEVIATION", wave="W01")[0]


def test_a_task_added_after_the_security_run(team):  # I6
    team.wave(1, 1)
    to_plan(team, architecture=True)
    wave_work(team, tasks=("T01",))
    team.wave(1, 1, 2)
    assert team.audit("W01")[1]["SEQUENCE_VIOLATION"] == "rispettata"  # aggiunto dopo, senza data
    team.develop("W01-T02")
    team.job("W01-post-code", "DependencyManager", *POST_CODE)
    assert team.audit("W01")[1]["SEQUENCE_VIOLATION"] == "rispettata"


def test_security_during_a_running_task(team):
    team.wave(1, 1)
    team.flow("feature")
    team.develop("W01-T01", complete=None)
    team.job("W01-post-code", "SecuritySAST")
    team.event("W01-T01", "complete", "review-clean")
    assert team.audit("W01")[1]["SEQUENCE_VIOLATION"] == "violata"


def test_parked_findings_of_a_completed_task(team):  # I7
    team.flow("fix")
    team.develop("W01-T01", complete="parked=FND-0001,FND-0002")
    team.event("W01-T01", "parked", "FND-0001,FND-0002")
    assert len(team.messages("UNRECORDED_RULING", wave="W01")) == 1
    team.ruling("parcheggio", "FND-0001 resta aperto")
    assert team.audit("W01")[1]["UNRECORDED_RULING"] == "violata"
    team.ruling("parcheggio", "FND-0002 resta aperto")
    assert team.audit("W01")[1]["UNRECORDED_RULING"] == "rispettata"


def test_an_old_wave_file_does_not_touch_a_fix(team):  # I8
    team.wave(1, 1, 2, 3)
    healthy_fix(team)
    assert team.audit("W01")[0]["status"] == "pass"


def test_a_lead_recalled_for_a_ruling(team):  # M4
    team.flow("feature")
    team.begin("BackendEngineer", "W01-T01", "implement_from_plan")
    team.tick()
    team.begin("DevelopmentLead", "W01-ruling", "design")
    team.tick()
    team.begin("FrontendEngineer", "W01-T02", "implement_from_plan")
    team.end("DevelopmentLead", "W01-ruling")
    assert team.audit("W01")[1]["LEAD_STAYED_ACTIVE"] == "rispettata"


def test_a_lead_active_with_the_agents_of_its_plan(team):
    team.flow("feature")
    team.begin("DevelopmentLead", "W01-avvio", "design")
    team.tick()
    team.begin("BackendEngineer", "W01-T01", "implement_from_plan")
    assert team.audit("W01")[1]["LEAD_STAYED_ACTIVE"] == "violata"


# ---------------------------------------------------------------- fermo (I4, I5, M1)
def test_a_broken_log_does_not_prevent_a_halt(team):
    team.flow("fix")
    folder = team.root / ".team-memory/stato/supervisione"
    folder.mkdir(parents=True)
    log = folder / "fermi.jsonl"
    log.write_text('{"event":"set"\n', encoding="utf-8")
    out = team.ok("halt", "set", "--code", "GATE_SKIPPED", "--reason", "x")
    assert (folder / "halt.json").exists() and log.read_text(encoding="utf-8") == '{"event":"set"\n'
    assert [d["code"] for d in out["details"]] == ["FLOW_HALTED", "HALT_LOG_CORRUPT"]
    team.tick()
    apr = team.ask("sviluppo", "action", "?\nflow resume: GATE_SKIPPED")
    out = team.run("halt", "clear", "--approval", apr)
    assert out["details"][0]["code"] == "STATE_CORRUPT" and "mette da parte" in out["summary"]
    log.rename(folder / "fermi.rovinato")  # l'utente lo mette da parte
    team.ok("halt", "clear", "--approval", apr)


def test_without_git_the_halt_says_how_to_get_out(project_root, monkeypatch):
    team = Team(project_root, monkeypatch, git=False)
    team.flow("fix")
    out = team.ok("halt", "set", "--code", "GATE_SKIPPED", "--reason", "x")
    warning = out["details"][1]
    assert warning["code"] == "GIT_FAILED" and "git init" in warning["message"]
    team.git("init", "-q")
    team.tick()
    resume(team, "GATE_SKIPPED")


def test_a_removed_halt_is_reported_in_the_next_run_too(team):
    team.flow("fix")
    team.ok("halt", "set", "--code", "GATE_SKIPPED", "--reason", "x")
    (team.root / ".team-memory/stato/supervisione/halt.json").unlink()
    team.tick()
    team.flow("fix")
    assert team.audit("W01")[1]["HALT_REMOVED"] == "violata"


# ---------------------------------------------------------------- AUDIT_MISSING (M2, M3)
def test_audit_missing_follows_the_last_job(team):
    healthy_fix(team)

    def codes():
        out = team.run("gate", "sviluppo", "--wave", "W01")
        assert out["status"] == "pass", out
        return [d["code"] for d in out["details"]]

    team.audit("W01", None, "--record")
    assert codes() == []
    team.tick()
    team.job("W01-audit", "OversightMonitor")  # il suo stesso lavoro non conta
    assert codes() == []
    team.job("W01-review", "SecuritySAST")
    assert codes() == ["AUDIT_MISSING"]
    team.audit("W01", None, "--record")
    assert codes() == []
    path = team.root / ".team-memory/stato/wave/W01.ledger.md"
    path.write_bytes(path.read_bytes() + "# è\n".encode("latin-1"))
    assert codes() == ["AUDIT_MISSING"]  # un avviso, mai un gate fallito


# ---------------------------------------------------------------- costo (I9)
def test_cost_with_a_flow_rulings_and_findings(team):
    waves, entries = 60, 600
    team.flow("feature")
    memory = team.root / ".team-memory"
    for folder in ("progetto/decisioni", "rilievi", "stato/wave"):
        (memory / folder).mkdir(parents=True, exist_ok=True)
    stamp = team.now.isoformat()
    for n in range(1, entries + 1):
        (memory / f"progetto/decisioni/RUL-{n:04d}.md").write_text(
            f"---\nid: RUL-{n:04d}\ntype: ruling\nsubject: x{n}\nstatus: active\n"
            f"created: '{stamp}'\n---\nx\n", encoding="utf-8")
        (memory / f"rilievi/FND-{n:04d}.md").write_text(
            f"---\nid: FND-{n:04d}\ntype: finding\nseverity: important\nstatus: open\nwave: W01\n"
            f"task: W01-T01\ncreated: '{stamp}'\n---\nx\n", encoding="utf-8")
    done = []
    for n in range(10, 10 + waves):
        team.wave(n, 1)
        team.tick()
        started = team.now.isoformat()
        team.tick()
        (memory / f"stato/wave/W{n}.ledger.md").write_text(
            f"{team.now.isoformat()} | W{n}-T01 | complete | review-clean\n", encoding="utf-8")
        done.append({"agent": "BackendEngineer", "task": f"W{n}-T01", "status": "DONE",
                     "model": "sonnet", "started": started, "finished": team.now.isoformat()})
    (memory / "stato/scheduler.json").write_text(
        json.dumps({"active": [], "queue": [], "done": done}), encoding="utf-8")
    from avt import oversight
    reads = []
    original = oversight.read_entry
    team.patch.setattr(oversight, "read_entry", lambda p: reads.append(p) or original(p))
    begin = time.perf_counter()
    rules = {r.code: r for r in oversight.audit(team.root, wave="W69")}
    assert rules["GATE_SKIPPED"].outcome == "violata"
    assert len(reads) == len(set(reads))  # nessuna voce letta due volte
    assert time.perf_counter() - begin < 20


# ---------------------------------------------------------------- un fatto e un'approvazione (N1)
FACT = ("fact", "--fact")


@pytest.mark.parametrize("answer", ["reject", ""])
def test_a_fact_does_not_hide_the_answer_of_the_user(team, answer):
    to_plan_until_architecture(team)
    team.ask("architettura", "approval", "Approvi?", answer)
    team.ok("flow", *FACT, "architecture_changed=false")
    team.tick()
    assert team.run("gate", "architettura")["status"] == "fail"
    team.job("piano", "DevelopmentLead", kind="design")
    out, _ = team.audit(phase="piano")
    assert out["halt_codes"] == ["GATE_SKIPPED"]


def test_a_true_fact_recorded_late_is_a_violation(team):
    to_plan(team)
    team.ok("flow", *FACT, "architecture_changed=true")
    assert team.audit(phase="piano")[1]["GATE_SKIPPED"] == "violata"


def test_a_true_fact_recorded_late_with_an_earlier_yes(team):
    to_plan_until_architecture(team)
    team.ask("architettura", "approval", "Approvi?")
    team.job("piano", "DevelopmentLead", kind="design")
    team.ok("flow", *FACT, "architecture_changed=true")
    assert team.audit(phase="piano")[1]["GATE_SKIPPED"] == "rispettata"


# ---------------------------------------------------------------- elenco registrato dei task (N2)
def test_a_task_done_after_the_next_wave_stays_a_violation(team):
    team.wave(1, 1, 2)
    to_plan(team, architecture=True)
    wave_work(team, tasks=("T01",))
    team.wave(2, 1)
    team.job("W02-avvio", "DevelopmentLead", kind="design")
    assert "W01-T02" in team.messages("GATE_SKIPPED", wave="W01")[0]
    team.develop("W01-T02")
    assert "W01-T02" in team.messages("GATE_SKIPPED", wave="W01")[0]


def test_a_task_added_after_the_next_wave_is_not_a_violation(team):
    team.wave(1, 1)
    to_plan(team, architecture=True)
    wave_work(team, tasks=("T01",))
    team.wave(2, 1)
    team.job("W02-avvio", "DevelopmentLead", kind="design")
    team.wave(1, 1, 2)
    assert team.audit("W01")[1]["GATE_SKIPPED"] == "non_valutata"  # nel piano, ma senza una data
    team.develop("W01-T02")
    assert team.audit("W01")[1]["GATE_SKIPPED"] == "rispettata"


def test_a_task_taken_out_of_the_plan_needs_a_ruling(team):
    team.wave(1, 1, 2)
    to_plan(team, architecture=True)
    team.job("W01-avvio", "ContextKnowledge")
    team.wave(1, 1)
    wave_work(team, tasks=("T01",))
    team.wave(2, 1)
    team.job("W02-avvio", "DevelopmentLead", kind="design")
    assert team.audit("W01")[1]["GATE_SKIPPED"] == "non_valutata"
    team.ruling("piano W01", "W01-T02 passa alla wave 2")
    assert team.audit("W01")[1]["GATE_SKIPPED"] == "rispettata"


def test_security_before_a_planned_task(team):
    team.wave(1, 1, 2)
    to_plan(team, architecture=True)
    team.develop("W01-T01")
    team.job("W01-post-code", "SecuritySAST", "TestingRegression")
    assert team.audit("W01")[1]["SEQUENCE_VIOLATION"] == "violata"
    team.develop("W01-T02")
    assert len(team.messages("SEQUENCE_VIOLATION", wave="W01")) == 2
    team.job("W01-post-code", "SecuritySAST")  # solo uno dei due ripete il giro
    messages = team.messages("SEQUENCE_VIOLATION", wave="W01")
    assert len(messages) == 1 and "TestingRegression" in messages[0]


def test_an_added_task_without_a_new_security_run(team):
    team.wave(1, 1)
    to_plan(team, architecture=True)
    wave_work(team, tasks=("T01",))
    team.wave(1, 1, 2)
    team.begin("BackendEngineer", "W01-T02", "implement_from_plan")
    assert team.audit("W01")[1]["SEQUENCE_VIOLATION"] == "non_valutata"  # il giro può arrivare
    team.end("BackendEngineer", "W01-T02")
    team.develop("W01-T02")
    messages = team.messages("SEQUENCE_VIOLATION", wave="W01")
    assert len(messages) == len(POST_CODE) and "mai più dopo W01-T02" in messages[0]


# ---------------------------------------------------------------- un'impronta per problema (N3)
def test_a_new_problem_on_an_accepted_passage_halts_again(team):
    team.flow("fix")
    team.job("W01-rca", "DebuggingRCA", kind="debug")
    team.ok("halt", "set", "--code", "GATE_SKIPPED", "--reason", "x")
    resume(team, "GATE_SKIPPED")
    assert team.audit("W01")[0]["halt_codes"] == []
    folder = team.root / ".team-memory/rilievi"
    folder.mkdir(exist_ok=True)
    (folder / "FND-0001.md").write_text(
        "---\nid: FND-0001\ntype: finding\nseverity: critical\nstatus: open\ntask: contesto\n"
        "created: '2026-10-17T10:00:30+02:00'\n---\nx\n", encoding="utf-8")
    out, _ = team.audit("W01")
    assert out["halt_codes"] == ["GATE_SKIPPED"]
    messages = team.messages("GATE_SKIPPED", wave="W01")
    assert len(messages) == 1 and "FND-0001" in messages[0] and "ContextKnowledge" not in messages[0]


def test_every_agent_has_its_own_fact(team):
    team.flow("feature")
    team.job("requisiti", "ProductLead", kind="design")
    team.job("piano", "DevelopmentLead", kind="design")
    team.ok("halt", "set", "--code", "GATE_SKIPPED", "--reason", "x")
    facts = team.ok("halt", "status")["facts"]
    for agent in ("ContextKnowledge", "RequirementsElicitation", "RequirementsQuality"):
        assert sum(agent in fact for fact in facts) == 1


# ---------------------------------------------------------------- ripartenza forzata
def test_a_forced_restart_stays_visible(team):
    team.flow("feature", "--fact", "architecture_changed=true")
    team.job("contesto", "ContextKnowledge", kind="summarize")
    assert team.audit(phase="contesto")[1]["FLOW_RESTARTED"] == "non_applicabile"
    team.ask("architettura", "approval", "Approvi?", "reject")
    team.flow("feature", "--fact", "architecture_changed=false", "--restart", "si cambia strada")

    def restarted():
        out, rules = team.audit(phase="contesto")
        return out["status"], out["halt_codes"], rules["FLOW_RESTARTED"]

    assert restarted() == ("fail", [], "violata")
    message = team.messages("FLOW_RESTARTED", phase="contesto")[0]
    assert "APR-0001" in message and "si cambia strada" in message
    team.flow("feature")  # registrare di nuovo, senza aver lavorato, non lo nasconde
    assert restarted() == ("fail", [], "violata")
    for agent, status in (("ContextKnowledge", "error"), ("OversightMonitor", "DONE")):
        team.begin(agent, "contesto", "summarize" if status == "error" else "review")
        team.end(agent, "contesto", status)
        team.tick()
        team.flow("feature")  # un lavoro qualsiasi non prova che l'utente lo sappia
        assert restarted() == ("fail", [], "violata")
    out, _ = team.audit(None, "contesto", "--record")
    assert "si cambia strada" in (team.root / out["report_path"]).read_text(encoding="utf-8")
    assert restarted()[2] == "rispettata"
    team.flow("feature")
    assert restarted()[2] == "rispettata"


def test_a_forced_restart_is_reported_in_all_its_run(team):
    team.flow("feature")
    team.ask("requisiti", "approval", "Approvi?", "")
    team.flow("fix", "--restart", "x")
    for _ in range(2):
        assert team.audit(None, "contesto", "--record")[1]["FLOW_RESTARTED"] == "violata"
    team.flow("fix")
    assert team.audit(phase="contesto")[1]["FLOW_RESTARTED"] == "rispettata"


def test_lost_restarts_are_reported(team):
    team.flow("fix")
    path = team.root / ".team-memory/stato/flusso.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**data, "previous_lost": 3}), encoding="utf-8")
    assert "3 ripartenze" in team.messages("FLOW_RESTARTED", phase="contesto")[0]


def test_only_the_restarts_written_in_the_audit_are_marked(team, monkeypatch):
    """Una ripartenza arrivata dopo la valutazione, o tagliata dal rapporto, resta da riportare."""
    from avt import oversight
    monkeypatch.setattr(oversight, "MAX_SHOWN", 2)

    def restart(reason):
        team.ask("requisiti", "approval", "Approvi?", "")
        team.tick()
        team.flow("fix", "--restart", reason)

    def marked():
        data = json.loads((team.root / ".team-memory/stato/flusso.json").read_text(encoding="utf-8"))
        return [bool(run.get("reported")) for run in data["previous"]]
    team.flow("feature")
    for n in range(oversight.MAX_SHOWN + 1):
        restart(f"motivo {n}")
    rules = oversight.audit(team.root, None, "contesto")
    restart("arrivata dopo")
    oversight.record_audit(team.root, None, "contesto", rules)
    assert marked() == [False] + [True] * oversight.MAX_SHOWN + [False]
