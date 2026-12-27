"""Supervisione (01 §5): audit delle regole del manager, anomalie e fermo del flusso.

L'audit legge solo file di stato e registri. Esiti di una regola: `violata`; `accettata` (violata, ma
l'utente ha già ripreso il flusso per quel fatto); `rispettata`; `non_applicabile` (non c'è nulla da
giudicare: fuori ambito o senza oggetto); `non_valutata` (c'è, ma mancano i dati: mai "rispettata" per
mancanza di prove). Un file illeggibile ferma solo le regole che lo usano.

Gli orari dei registri hanno la precisione del secondo: due eventi nello stesso secondo non provano
una violazione. Si scrive solo in `stato/supervisione/`."""

import heapq
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path

from avt import (approvals, budget, checks_target, clock, commits, config, diffs, findings, flows, inputs,
                 ledger, links, models, paths, phasegate, releases, routing, scheduler, waves, wavegate)
from avt.agents import AGENTS, DEVELOPERS, SECURITY
from avt.assignments import LEAD_EXTRA, LEAD_GROUPS
from avt.commits import shown
from avt.entries import read_entry
from avt.errors import AvtError
from avt.locking import atomic_write_text, file_lock
from avt.result import Detail
from avt.text import clip

VIOLATED, RESPECTED, NOT_EVALUATED = "violata", "rispettata", "non_valutata"
NOT_APPLICABLE, ACCEPTED = "non_applicabile", "accettata"
MONITOR = "OversightMonitor"
PRODUCTION_TASK = "rilascio-produzione"
# la tabella dei revisori non lo prevede quando import-rules.py trova un ciclo: non serve un ruling
FREE_REVIEWERS = frozenset({"ArchitectureDesignPattern"})
FIX_ROUNDS = 3
BLOCKED_TIMES = 2
REWORK_FILES = 2  # file in più task della stessa wave: oltre questo numero è un'anomalia
MAX_SHOWN = 50
HALT_CODES = ("GATE_SKIPPED", "PROD_WITHOUT_APPROVAL")

_WAVE = re.compile(r"W[0-9]{2,6}")
_PHASE = re.compile(r"[a-z][a-z0-9-]{0,39}")
_WAVE_TASK = re.compile(r"(W[0-9]{2,6})-.+")
_CODE_TASK = re.compile(r"W[0-9]{2,6}-T[0-9]{2,}")
_RULING_ID = re.compile(r"RUL-[0-9]{4,}")
_FINDING_ID = re.compile(r"FND-[0-9]{4,}")
_COMMITS = re.compile(r"commits=(?:[0-9a-f]+\.\.)?([0-9a-f]{7})[0-9a-f]*")
_PACKAGE = re.compile(r"(W[0-9]{2,6}-.+)-([0-9a-f]{7})\.package\.md")


@dataclass
class Rule:
    """Esito di una regola: `violations` sono coppie (messaggio, dove), `facts` le loro impronte."""
    code: str
    severity: str
    title: str
    known: dict[str, str] = field(default_factory=dict)  # impronta già accettata -> APR
    violations: list[tuple[str, str | None]] = field(default_factory=list)
    facts: list[dict[str, str]] = field(default_factory=list)  # per violazione: impronta -> testo
    accepted: list[tuple[str, str]] = field(default_factory=list)  # (messaggio, APR)
    gaps: list[str] = field(default_factory=list)
    notes: list[tuple[str, str, str]] = field(default_factory=list)  # (codice, messaggio, dove)
    judged: int = 0
    reason: str = ""  # perché non è applicabile
    restarts: list[dict | int] = field(default_factory=list)  # per violazione di `_restarted`

    @property
    def outcome(self) -> str:
        if self.violations:
            return VIOLATED
        if self.gaps:
            return NOT_EVALUATED
        if self.accepted:
            return ACCEPTED
        return RESPECTED if self.judged else NOT_APPLICABLE

    def bad(self, message: str, where: str | None = None, fact: str | None = None) -> None:
        if fact in self.known:
            self.accepted.append((shown(message), self.known[fact]))
            return
        self.violations.append((shown(message), None if where is None else shown(where)))
        self.facts.append({} if fact is None else {fact: shown(message)})

    def bad_gate(self, prefix: str, where: str, problem: "_Problem", key: str) -> None:
        """Un messaggio solo per i problemi nuovi dello stesso tipo, un'impronta per ciascuno."""
        fact = {i: f"{key}|{problem.kind}|{i}" for i in problem.items}
        accepted: dict[str, list[str]] = {}
        for item in problem.items:
            if fact[item] in self.known:
                accepted.setdefault(self.known[fact[item]], []).append(problem.items[item])
        for apr, names in accepted.items():
            self.accepted.append((shown(f"{prefix}: {problem.text(names)}"), apr))
        new = [i for i in problem.items if fact[i] not in self.known]
        if new:
            message = f"{prefix}: {problem.text([problem.items[i] for i in new])}"
            self.violations.append((shown(message), shown(where)))
            self.facts.append({fact[i]: shown(f"{prefix}: {problem.text([problem.items[i]])}")
                               for i in new})

    def gap(self, message: str) -> None:
        self.gaps.append(shown(message))

    def details(self) -> list[Detail]:
        severity = "warning" if self.severity == "minore" else "error"
        out = [Detail(self.code, severity, message, where) for message, where in self.violations]
        out += [Detail("VIOLATION_ACCEPTED", "info", f"{self.code}, accettato con {apr}: {message}", apr)
                for message, apr in self.accepted]
        out += [Detail(code, "info", message, where) for code, message, where in self.notes]
        if self.gaps:
            more = f" (e altri {len(self.gaps) - 3} motivi)" if len(self.gaps) > 3 else ""
            partial = "in parte " if self.violations or self.accepted else ""
            out.append(Detail("RULE_NOT_EVALUATED", "warning", f"{self.code} {partial}non valutata: "
                              f"{'; '.join(self.gaps[:3])}{more}", self.code))
        return out

    def to_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity, "outcome": self.outcome,
                "violations": len(self.violations), "gaps": self.gaps[:MAX_SHOWN],
                "reason": self.reason if self.outcome == NOT_APPLICABLE else ""}


@dataclass(frozen=True)
class Work:
    """Una voce dello scheduler: conclusa, o attiva (`finished` None e `status` None)."""
    agent: str
    task: str
    model: str | None
    status: str | None
    started: datetime | None
    finished: datetime | None

    @property
    def closed(self) -> bool:
        return self.status in scheduler.SATISFYING

    @property
    def wave(self) -> str | None:
        match = _WAVE_TASK.fullmatch(self.task)
        return match.group(1) if match else None


def _corrupt(what: str) -> AvtError:
    return AvtError("STATE_CORRUPT", f"{what}: contenuto non valido")


def _time(value, what: str) -> datetime:
    try:
        return clock.parse_iso(value.isoformat() if isinstance(value, datetime) else str(value))
    except AvtError:
        raise _corrupt(what) from None


def _lines(meta: dict) -> set[str]:
    return set(approvals.question_lines(meta))


class Context:
    """I dati dell'esecuzione corrente, letti una volta e solo quando servono a una regola."""

    def __init__(self, root: Path, wave: str | None, phase: str | None):
        self.root, self.wave, self.phase = Path(root), wave, phase
        self._rows: dict[str, list[dict]] = {}
        self._planned: dict[str, list[str]] = {}
        self._plans: dict[str, list[tuple[datetime, list[str]]]] = {}

    @cached_property
    def since(self) -> datetime | None:
        return flows.run_start(self.root)

    @cached_property
    def _scheduler(self) -> tuple[list[Work], list[Work]]:
        """(concluse o attive, in coda) dell'esecuzione corrente."""
        try:
            view, done = scheduler.status_view(self.root), scheduler.done_entries(self.root)
            work = [self._work(e, "finished") for e in done] \
                + [self._work(e, None) for e in view["active"]]
            queue = [Work(str(e["agent"]), str(e["task"]), None, None, None, None)
                     for e in view["queue"]]
        except (AttributeError, KeyError, TypeError, ValueError):
            raise _corrupt("scheduler.json") from None
        return [w for w in work if w is not None], queue

    def _work(self, entry: dict, end: str | None) -> Work | None:
        """None se il lavoro è finito e di un'esecuzione precedente; uno ancora attivo conta sempre."""
        finished = _time(entry[end], "scheduler.json, data di fine") if end else None
        started = entry.get("started")
        started = None if started is None else _time(started, "scheduler.json, data di inizio")
        moment = started or finished
        if end and moment is not None and self.since is not None and moment < self.since:
            return None
        return Work(str(entry["agent"]), str(entry["task"]), entry.get("model"),
                    str(entry["status"]) if end else None, started, finished)

    @property
    def work(self) -> list[Work]:
        return self._scheduler[0]

    @property
    def queue(self) -> list[Work]:
        return self._scheduler[1]

    def in_scope(self, item: Work) -> bool:
        return item.wave == self.wave if self.wave else item.task == self.phase

    @cached_property
    def scoped(self) -> list[Work]:
        return [w for w in self.work if self.in_scope(w)]

    def rows(self, wave: str) -> list[dict]:
        """Eventi del registro della wave nell'esecuzione corrente."""
        if wave not in self._rows:
            try:
                found = ledger.read(self.root, wave)
            except (OSError, ValueError):
                raise _corrupt(f"{wave}.ledger.md") from None
            self._rows[wave] = [r for r in found if clock.at_or_after(r["time"], self.since)]
        return self._rows[wave]

    def waves(self) -> list[str]:
        folder = paths.area_path(self.root, "wave")
        names = (p.name.removesuffix(".ledger.md") for p in folder.glob("W*.ledger.md"))
        return sorted(name for name in names if _WAVE.fullmatch(name))

    def first(self, wave: str, event: str) -> dict[str, datetime]:
        """Task della wave con l'ora del primo evento di quel tipo."""
        out: dict[str, datetime] = {}
        for row in self.rows(wave):
            if row["event"] == event:
                out.setdefault(row["task"], clock.parse_iso(row["time"]))
        return out

    @cached_property
    def _wave_files(self) -> tuple[dict[str, list[Path]], list[str]]:
        """(ID di wave -> file, file illeggibili). Vuoto nei flussi che non lavorano su un piano di
        wave (`fix`, `review`): lì `W01` è un'etichetta e un vecchio file `W01` non c'entra."""
        found: dict[str, list[Path]] = {}
        broken: list[str] = []
        try:
            if not flows.has_wave_plan({"resolved": {"phases": self.phases}}):
                return found, broken
        except AvtError as exc:
            if exc.code != "FLOW_NOT_RECORDED":
                raise
        for path in sorted((self.root / "docs" / "waves").glob("wave-*.md")):
            try:
                meta, _ = read_entry(path)
            except AvtError:
                broken.append(path.name)
                continue
            if meta.get("type") == "wave":
                found.setdefault(str(meta.get("id")), []).append(path)
        return found, broken

    def planned(self, wave: str) -> list[str]:
        """Task di codice della wave: dal suo file, o dal registro se il flusso non ne ha uno."""
        if wave not in self._planned:
            files, broken = self._wave_files
            here = files.get(wave, [])
            if len(here) > 1 or (not here and broken):
                raise AvtError("WAVE_INVALID", f"{wave}: file di wave doppio o illeggibile")
            self._planned[wave] = list(waves.parse_wave(here[0]).tasks) if here else sorted(
                {r["task"] for r in self.rows(wave) if _CODE_TASK.fullmatch(r["task"])})
        return self._planned[wave]

    def plans(self, wave: str) -> list[tuple[datetime, list[str]]]:
        """Gli elenchi dei task del piano registrati in questa esecuzione, con la loro ora."""
        if wave not in self._plans:
            try:
                found = ledger.read_plan(self.root, wave)
            except (OSError, ValueError):
                raise _corrupt(f"{wave}.ledger.md") from None
            self._plans[wave] = [(clock.parse_iso(e["at"]), e["tasks"]) for e in found
                                 if clock.at_or_after(e["at"], self.since)]
        return self._plans[wave]

    def ruled(self, task: str) -> bool:
        """Un ruling attivo cita il task."""
        return any(meta.get("status") == "active" and re.search(rf"\b{task}\b", text)
                   for meta, text in self.rulings.values())

    @cached_property
    def recorded(self) -> dict:
        return flows.load_recorded(self.root)

    @cached_property
    def project(self) -> dict:
        return flows.load_project_or_empty(self.root)

    @cached_property
    def phases(self) -> list[dict]:
        found = self.recorded.get("resolved", {}).get("phases")
        if not isinstance(found, list) or not all(
                isinstance(p, dict) and isinstance(p.get("id"), str) for p in found):
            raise _corrupt("flusso.json, fasi")
        return found

    def facts_at(self, moment: datetime) -> tuple[dict, set[str]]:
        """(fatti registrati a `moment`, nomi dei fatti scritti o cambiati dopo)."""
        facts, late = dict(self.recorded.get("facts") or {}), set()
        for entry in reversed(self.recorded.get("fact_log") or []):
            if _time(entry["at"], "flusso.json, fatti") > moment:
                late.add(entry["name"])
                facts.pop(entry["name"], None)
                if entry.get("previous") is not None:
                    facts[entry["name"]] = entry["previous"]
        return facts, late

    @cached_property
    def wave_phase(self) -> int | None:
        """Indice della fase a cui appartengono i lavori `Wnn-*`."""
        for test in (lambda p: p.get("per_wave") or p.get("gate") == "wave_exit",
                     lambda p: p["id"] in ("sviluppo", "revisione")):
            for index, phase in enumerate(self.phases):
                if test(phase):
                    return index
        return None

    def wave_phase_id(self) -> str:
        index = self.wave_phase
        return "sviluppo" if index is None else self.phases[index]["id"]

    @cached_property
    def approvals(self) -> list[dict]:
        """Voci `APR` dell'esecuzione corrente, in ordine di ID."""
        return approvals.of_run(self.root, self.since)

    def approved(self, counts: Callable[[dict], bool], moment: datetime) -> bool:
        """L'ultima richiesta che `counts` fatta entro `moment` ha già un sì in quel momento."""
        return bool(self.granted(counts, moment))

    def granted(self, counts: Callable[[dict], bool], moment: datetime,
                exact: bool = False) -> list[dict]:
        """Come `approvals.granted`, sulle voci dell'esecuzione corrente."""
        return approvals.granted(self.root, self.approvals, counts, moment, exact)

    @cached_property
    def findings(self) -> list[dict]:
        return findings.load(self.root)

    @cached_property
    def blockers(self) -> dict[str, list[dict]]:
        """Rilievi bloccanti aperti per wave e per task."""
        out: dict[str, list[dict]] = {}
        for item in findings.blocking(self.findings):
            task = str(item.get("task") or "")
            match = _WAVE_TASK.fullmatch(task)
            for key in {task, str(item.get("wave") or ""), match.group(1) if match else ""} - {""}:
                out.setdefault(key, []).append(item)
        return out

    @cached_property
    def rulings(self) -> dict[str, tuple[dict, str]]:
        """`RUL-nnnn` -> (campi, testo intero); campi vuoti se il file è illeggibile."""
        out = {}
        for path in sorted(paths.area_path(self.root, "decisioni").glob("RUL-*.md")):
            try:
                meta, body = read_entry(path)
            except AvtError:
                meta, body = {}, ""  # non salta nulla, ma esiste
            out[path.stem] = (meta, "\n".join([*(str(v) for v in meta.values()), body]))
        return out

    @cached_property
    def _active_rulings(self) -> list[tuple[str, str, datetime | None]]:
        """(ID, subject, ora) dei ruling attivi; ora None se manca: non prova di venire prima."""
        out = []
        for name, (meta, _) in self.rulings.items():
            if meta.get("status") == "active":
                try:
                    out.append((name, str(meta.get("subject") or ""), _created(meta)))
                except AvtError:
                    out.append((name, str(meta.get("subject") or ""), None))
        return out

    def skipped(self, phase: str, moment: datetime | None) -> tuple[set[str], dict[str, str]]:
        """(agenti saltati da un ruling scritto entro `moment`, agente -> ruling scritto dopo)."""
        valid, late, prefix = set(), {}, f"salto:{phase}:"
        for name, subject, created in self._active_rulings:
            if subject.startswith(prefix):
                agent = subject[len(prefix):].strip()
                if moment is None or (created is not None and created <= moment):
                    valid.add(agent)
                else:
                    late[agent] = name
        return valid, {agent: name for agent, name in late.items() if agent not in valid}

    def excused(self, agent: str, phase: str, moment: datetime | None) -> tuple[bool, str]:
        """(un ruling salta l'agente o lo nomina nel `subject`, nota su un ruling tardivo)."""
        valid, late = self.skipped(phase, moment)
        note = late.get(agent)
        if agent in valid:
            return True, ""
        for name, subject, created in self._active_rulings:
            if not subject.startswith("salto:") and re.search(rf"\b{agent}\b", subject):
                if moment is None or (created is not None and created <= moment):
                    return True, ""
                note = name
        return False, f" ({note} è stato scritto dopo)" if note else ""

    @cached_property
    def accepted(self) -> dict[str, str]:
        """Impronta di un fatto -> `APR` con cui l'utente ha tolto il fermo che lo riguardava."""
        out = {}
        try:
            for event in _history(self.root):
                if event["event"] == "clear" and _is_resume(self.root, event.get("approval")):
                    out.update(dict.fromkeys(event.get("facts") or [], event["approval"]))
        except (AvtError, TypeError):
            return {}  # senza un registro leggibile nulla è accettato
        return out


def _is_resume(root: Path, approval_id) -> bool:
    """L'`APR` citata nel registro esiste ed è un sì a una ripresa del flusso."""
    if not isinstance(approval_id, str) or not re.fullmatch(r"APR-[0-9]{4,}", approval_id):
        return False
    path = paths.area_path(root, "approvazioni") / f"{approval_id}.md"
    if not path.is_file():
        return False
    meta = read_entry(path)[0]
    return meta.get("kind") == "action" and approvals.is_positive(root, meta) \
        and any(row.startswith(resume_line("")) for row in _lines(meta))


# ---------------------------------------------------------------- regole
def _limits(ctx: Context, rule: Rule) -> None:
    rule.reason = "nessun lavoro nello scheduler"
    params = config.load_parameters(ctx.root, config.active_profile(ctx.root))
    for name, key, members in (("agenti", "scheduler.max_active", AGENTS),
                               ("sviluppatori", "scheduler.max_developers", DEVELOPERS)):
        limit, running, worst, moment = int(params[key]), [], 0, None
        timed = sorted((w for w in ctx.work if w.started and w.agent in members),
                       key=lambda w: w.started)
        for item in timed:
            while running and running[0] <= item.started.timestamp():
                heapq.heappop(running)
            heapq.heappush(running, item.finished.timestamp() if item.finished else float("inf"))
            if len(running) > worst:
                worst, moment = len(running), item.started
        rule.judged += len(timed)
        if worst > limit:
            rule.bad(f"{worst} {name} attivi insieme alle {clock.iso(moment)}, limite {limit}")
    missing = sum(1 for w in ctx.work if w.started is None)
    if missing:
        rule.gap(f"{missing} lavori senza ora di inizio")


def _position(ctx: Context, item: Work) -> tuple[int, int] | None:
    """(fase, wave) di un lavoro nel flusso registrato; wave 0 per i lavori di fase."""
    if item.wave:
        return None if ctx.wave_phase is None else (ctx.wave_phase, int(item.wave[1:]))
    return next(((i, 0) for i, p in enumerate(ctx.phases) if p["id"] == item.task), None)


def _gates(ctx: Context, rule: Rule) -> None:
    rule.reason = "nessuna fase o wave successiva è partita"
    first: dict[tuple[int, int], datetime] = {}  # primo avvio per fase e wave
    closed: dict[tuple[str, str], datetime] = {}  # (fase o wave, agente) -> prima chiusura
    names: dict[tuple[int, int], str] = {(i, 0): p["id"] for i, p in enumerate(ctx.phases)}
    spot_of: dict[str, tuple[int, int] | None] = {}
    for item in ctx.work:
        if item.agent == MONITOR:
            continue
        if item.task not in spot_of:
            spot_of[item.task] = _position(ctx, item)
        spot = spot_of[item.task]
        if spot is None:
            continue
        name = names.setdefault(spot, item.wave or item.task)
        if item.started is None:
            rule.gap(f"{item.agent} su {item.task}: manca l'ora di inizio")
        elif spot not in first or item.started < first[spot]:
            first[spot] = item.started
        if item.closed:
            key = (name, item.agent)
            closed[key] = min(item.finished, closed.get(key, item.finished))
    has_waves = any(wave for _, wave in names)
    first_wave = min((wave for _, wave in names if wave), default=0)
    later: datetime | None = None  # primo avvio di un lavoro che viene dopo
    for spot in sorted(names, reverse=True):
        index, number = spot
        if later is not None and not (has_waves and index == ctx.wave_phase and number == 0):
            rule.judged += 1
            gate = _Gate(ctx, rule, ctx.phases[index], names[spot] if number else None,
                         number == first_wave, closed, later)
            for problem in gate.problems():
                rule.bad_gate(f"{names[spot]}, lavoro successivo avviato alle {clock.iso(later)}",
                              names[spot], problem, f"{rule.code}|{names[spot]}|{clock.iso(later)}")
        if spot in first and (number or index != ctx.wave_phase or not has_waves):
            later = first[spot] if later is None else min(later, first[spot])


@dataclass
class _Problem:
    """Problemi dello stesso tipo: `items` va dall'ID (agente, task, rilievo) al testo da mostrare."""
    kind: str
    label: str
    items: dict[str, str]

    def text(self, names: list[str]) -> str:
        more = f" e altri {len(names) - 4}" if len(names) > 4 else ""
        return f"{self.label} {', '.join(names[:4])}{more}"


@dataclass
class _Gate:
    """Le condizioni di un gate nel momento in cui è partito il lavoro successivo. Solo quelle che
    restano provate nel tempo: gli esiti degli strumenti e i requisiti coperti cambiano dopo."""
    ctx: Context
    rule: Rule
    phase: dict
    wave: str | None
    is_first: bool
    closed: dict
    moment: datetime

    def problems(self) -> list[_Problem]:
        """Solo i tipi con almeno un problema."""
        ctx, phase, moment = self.ctx, self.phase, self.moment
        out: list[_Problem] = []
        facts, late_facts = ctx.facts_at(moment)
        gate, when = phase.get("gate") or "none", phase.get("gate_when")
        value = flows.evaluate(when, ctx.project, facts) if gate != "none" and when else True
        out.append(self._approval(gate == "approval", when, value, late_facts))
        exit_gate = gate == "wave_exit" and value is not False and self.wave
        if exit_gate:
            out.append(self._tasks())
        required = [phase["lead"]] if phase.get("lead") else []
        for step in phase.get("steps") or []:
            if step.get("optional") or step.get("dynamic"):
                continue
            missing = [a for a in step.get("agents") or [] if not self._done(a)]
            needed = self._needed(step, facts)
            if needed is True:
                required += missing
            elif needed is None and set(missing) - ctx.skipped(phase["id"], moment)[0]:
                self._unknown(step["when"], late_facts, f"non si sa se serviva {', '.join(missing)}")
        if exit_gate:
            required += [agent for agent, _ in wavegate.POST_CODE]
        valid, late = ctx.skipped(phase["id"], moment)
        out.append(_Problem("agente", "agenti non conclusi", {
            a: a + (f" ({late[a]} di salto scritto dopo)" if a in late else "")
            for a in required if a not in valid and not self._done(a)}))
        try:
            out.append(_Problem("rilievo", "rilievi bloccanti ancora aperti", {
                str(f["id"]): str(f["id"]) for f in ctx.blockers.get(self.wave or phase["id"], ())
                if not f.get("created") or _created(f) <= moment}))
        except AvtError as exc:
            self.rule.gap(f"rilievi: {exc.code}")
        return [p for p in out if p.items]

    def _approval(self, declared: bool, when: str | None, value, late: set[str]) -> _Problem:
        """L'ultima `APR` `approval` della fase conta qualunque sia il fatto; senza, decide il fatto."""
        ctx, phase, none = self.ctx, self.phase["id"], _Problem("approvazione", "", {})

        def counts(meta: dict) -> bool:
            return meta.get("phase") in approvals.GATE_PHASES.get(phase, (phase,)) \
                and meta.get("kind") == "approval"

        asked = [m for m in ctx.approvals if counts(m) and _created(m) <= self.moment]
        if asked:
            if ctx.approved(counts, self.moment):
                return none
            last = asked[-1]
            replied = last.get("answer") is not None \
                and _time(last.get("answered_at"), str(last.get("id"))) <= self.moment
            return _Problem("approvazione", "l'utente ha detto no in" if replied else
                            "l'utente non aveva ancora risposto a", {str(last["id"]): str(last["id"])})
        if not declared or value is False and not late:
            return none
        # un `true` scritto dopo prova che il sì serviva; un `false` scritto dopo non prova nulla
        final = flows.evaluate(when, ctx.project, ctx.recorded.get("facts") or {}) if when else True
        if value is True or final is True:
            return _Problem("approvazione", "manca", {phase: "il sì dell'utente"})
        if value is not False:
            self._unknown(when, late, "non si sa se serviva il sì dell'utente")
        return none

    def _done(self, agent: str) -> bool:
        times = (self.closed.get((name, agent)) for name in (self.wave, self.phase["id"]))
        return any(when is not None and when <= self.moment for when in times)

    def _needed(self, step: dict, facts: dict) -> bool | None:
        """Il passo serviva; None se dipende da un fatto non registrato in quel momento."""
        name = flows.runtime_fact(step.get("when"))
        if name is None:
            return step.get("condition") is not False
        if name == "wave" and self.wave:  # si ricava, ma phase-gate non lo impone: mai una violazione
            facts = {**facts, "wave": "first" if self.is_first else "next"}
            return False if flows.evaluate(step["when"], self.ctx.project, facts) is False else None
        value = flows.evaluate(step["when"], self.ctx.project, facts)
        return None if value == "runtime" else value

    def _unknown(self, when: str, late: set[str], effect: str) -> None:
        name = flows.runtime_fact(when) or when
        how = "registrato solo dopo" if name in late else "non registrato"
        self.rule.gap(f"{self.wave or self.phase['id']}: fatto {name} {how}, {effect}")

    def _tasks(self) -> _Problem:
        ctx, moment, open_tasks = self.ctx, self.moment, []
        try:
            completed, started = ctx.first(self.wave, "complete"), ctx.first(self.wave, "start")
            plans, planned = ctx.plans(self.wave), ctx.planned(self.wave)
            before = [tasks for at, tasks in plans if at <= moment]
            after = {t for at, tasks in plans if at > moment for t in tasks}
            for task in dict.fromkeys([*planned, *(t for tasks in before for t in tasks)]):
                if task in completed and completed[task] <= moment:
                    continue
                if task in started and started[task] <= moment or before and task in before[-1]:
                    open_tasks.append(task)
                elif before and task not in planned:
                    if not ctx.ruled(task):
                        self.rule.gap(f"{task} è stato tolto dal piano di {self.wave} senza un RUL che "
                                      "lo citi")
                elif before and task in after:
                    continue  # aggiunto al piano dopo il passaggio
                elif before or task in started:
                    self.rule.gap(f"{task}: non si sa se era già nel piano alla chiusura di {self.wave}")
                else:
                    open_tasks.append(task)
        except AvtError as exc:
            self.rule.gap(f"{self.wave}: {exc.code}")
        return _Problem("task", "task non completi", {t: t for t in open_tasks})


def _created(meta: dict) -> datetime:
    return _time(meta.get("created"), str(meta.get("id")))


def _deploy_lines(meta: dict) -> list[str]:
    """Le righe della produzione, con l'impronta accorciata per i messaggi."""
    return sorted(re.sub(r"(sha256:[0-9a-f]{12})[0-9a-f]+", r"\1…", line)
                  for line in approvals.deploy_lines(meta))


def _register(ctx: Context, rule: Rule) -> list[dict] | None:
    """Tutti i rilasci registrati; None se il registro manca o non si legge."""
    try:
        found = releases.releases(ctx.root)
    except AvtError as exc:
        rule.gap(f"registro dei rilasci: {exc.message}")
        return None
    # il sì già speso di un avvio che il registro non conosce più: è stato cancellato o riscritto
    known = {apr for row in found or [] for apr in (row["approval"], *row["migrations"])}
    for meta in ctx.approvals:
        if meta.get("used") is not None and meta["id"] not in known:
            rule.gap(f"registro dei rilasci: manca l'avvio per cui è servita {meta['id']} "
                     f"({clip(meta['used'], 80)})")
    return found


def _during(job: Work, rows: list[dict]) -> list[dict]:
    """I rilasci avviati o conclusi mentre il lavoro era in corso: chi riprende un rilascio interrotto ne
    registra solo la fine."""
    return [row for row in rows if any(
        job.started <= at and (job.finished is None or at <= job.finished)
        for at in (_time(text, "rilasci.jsonl") for text in (row["at"], *row["ends"])))]


# assegnati allo stesso task dal flusso per indagare e osservare: tabella dei compiti di orchestrate-flow
_ON_PRODUCTION = frozenset({"IncidentResponse", "ObservabilitySRE"})


def _production(ctx: Context, rule: Rule) -> None:
    """Ogni rilascio in produzione del registro vuole il suo sì, dato prima e per quella versione, anche
    fuori da un lavoro. Un lavoro di produzione che non ha registrato nulla è una nota; se il registro
    non c'è, o non si legge, si giudica l'avvio del lavoro."""
    rule.reason = f"nessun lavoro {PRODUCTION_TASK} e nessun rilascio in produzione nel registro"
    rows = _register(ctx, rule)
    try:
        named = releases.production_names(ctx.project)
    except AvtError as exc:  # la dichiarazione è da correggere, ma ciò che il registro dice si giudica
        rule.gap(f"project.yaml: {exc.message}")
        named = []
    public = [row for row in rows or [] if row["production"] or row["env"] in named
              or checks_target.looks_like_production(row["env"])]
    for row in public:  # anche di un'esecuzione precedente: resta aperto finché non si chiude
        if row["result"] is None:
            rule.notes.append(("RELEASE_NOT_FINISHED", shown(
                f"rilascio di {clip(row['version'], 40)} in {clip(row['env'], 40)} delle {row['at']}: mai concluso "
                "nel registro"), shown(row["env"])))
    released = [row for row in public if clock.at_or_after(row["at"], ctx.since)]
    used: dict[str, str] = {}  # `APR` -> ora dell'avvio che l'ha usata
    # prima gli avvii con la versione: gli altri non devono consumare il sì che spetta a loro
    for row in released:
        _judge_version(ctx, rule, row, used)
    jobs = []
    for item in ctx.work:
        if item.agent in _ON_PRODUCTION or (
                item.agent != "DeploymentOrchestrator" and item.task != PRODUCTION_TASK):
            continue
        if item.started is None:
            rule.gap(f"{item.agent} su {item.task}: manca l'ora di inizio")
        elif item.task == PRODUCTION_TASK:
            jobs.append(item)
        elif not _during(item, rows or []):
            rule.gap(f"DeploymentOrchestrator su {item.task}: il registro non dice se staging o "
                     "produzione")
    rule.judged += len(jobs) + len(released)
    for item in sorted(jobs, key=lambda w: w.started):
        if rows is None:
            _judge_start(ctx, rule, item, used)
        elif not _during(item, public):
            rule.notes.append(("VERSION_NOT_VERIFIED", shown(
                f"{item.agent} avviato su {item.task} alle {clock.iso(item.started)}: nessun rilascio in "
                "produzione registrato durante il lavoro. Se ha pubblicato qualcosa, manca dal registro"),
                shown(item.task)))


def _judge_version(ctx: Context, rule: Rule, row: dict, used: dict[str, str]) -> None:
    """Il sì, già dato all'ora della riga, deve essere per quel rilascio."""
    version, env, at = row["version"], row["env"], row["at"]
    saved, forms = row["approval_line"], releases.line_forms(env, version, row["artifacts"])
    wanted = [saved]
    if saved is None:
        try:
            wanted = [releases.approval_line(ctx.project, env, version, row["artifacts"])]
        except AvtError as exc:  # configurazione da correggere: `_production` lo ha già detto
            rule.gap(f"project.yaml: {exc.message}")
            wanted = forms
    elif saved not in forms:  # il registro non è firmato
        rule.bad(f"{clip(version, 40)} in {clip(env, 40)} alle {at}: la riga dell'approvazione salvata nel "
                 "registro non è quella di questa versione, ambiente e artefatti", PRODUCTION_TASK,
                 f"{rule.code}|versione|{env}|{at}|{version}")
        return
    valid = ctx.granted(approvals.asks_production, _time(at, "rilasci.jsonl"), exact=True)
    exact = [m for m in valid if set(wanted) & set(_lines(m))]
    found = next((m for m in exact if m["id"] not in used), None)
    if found:
        used[found["id"]] = at
        return
    silent = next((m for m in valid if m["kind"] == "approval" and not _deploy_lines(m)), None)
    if silent and saved is None:  # `start` non salva una riga che nessuna domanda contiene
        rule.notes.append(("VERSION_NOT_VERIFIED", shown(
            f"rilascio di {version} delle {at}: {silent['id']} approva la fase, ma la domanda non dice "
            "la versione"), silent["id"]))
        return
    if exact:
        why = f"{exact[-1]['id']} è già servita per l'avvio delle {used[exact[-1]['id']]}"
    elif silent:
        why = f"la riga salvata nel registro non è nella domanda di {silent['id']}, né in altre"
    elif valid:
        why = f"il sì era per un altro rilascio, {valid[-1]['id']} `{_deploy_lines(valid[-1])[0]}`"
    else:
        why = "nessun sì alla produzione già registrato"
    rule.bad(f"{clip(version, 40)} in {clip(env, 40)} alle {at} senza approvazione: {why}", PRODUCTION_TASK,
             f"{rule.code}|versione|{env}|{at}|{version}")


def _judge_start(ctx: Context, rule: Rule, item: Work, used: dict[str, str]) -> None:
    """Un avvio, quando il registro dei rilasci non c'è: un'`action` vale per uno, la fase per tutti."""
    moment = clock.iso(item.started)
    valid = ctx.granted(approvals.asks_production, item.started, exact=True)
    free = next((m for m in valid if m["kind"] == "approval"), None)
    if free is None:
        free = next((m for m in valid if m["id"] not in used), None)
        if free is None:
            spent = f": {valid[-1]['id']} è già servita per l'avvio delle " \
                    f"{used[valid[-1]['id']]}" if valid else ""
            rule.bad(f"{item.agent} avviato su {item.task} alle {moment} senza un'approvazione "
                     f"positiva della produzione già registrata{spent}", item.task,
                     f"{rule.code}|avvio|{item.task}|{item.agent}|{moment}")
            return
        used[free["id"]] = moment
    lines = _deploy_lines(free)
    what = f"approva `{lines[0]}`" if lines else "approva la fase senza dire la versione"
    rule.notes.append(("VERSION_NOT_VERIFIED", shown(
        f"avvio delle {moment}: {free['id']} {what}, ma la versione rilasciata non è "
        "registrata e non è verificata"), free["id"]))


def _wave_only(ctx: Context, rule: Rule) -> bool:
    if ctx.wave is None:
        rule.reason = "vale solo per una wave"
    return ctx.wave is not None


def _expected_reviewers(ctx: Context, rule: Rule, rules: list[dict]) -> set[str]:
    """Revisori certi: la tabella applicata ai pacchetti, senza tag né categorie (non registrati).

    Con task di codice contano i pacchetti dei loro commit. In `review` non ce ne sono: conta il
    pacchetto `Wnn-review` scritto in questa esecuzione (dalla data del file, l'unica che c'è)."""
    heads: dict[str, set[str]] = {}
    for row in ctx.rows(ctx.wave):
        for match in filter(None, map(_COMMITS.fullmatch, row["fields"])):
            heads.setdefault(row["task"], set()).add(match.group(1))
    planned, review = ctx.planned(ctx.wave), f"{ctx.wave}-review"
    expected: set[str] = set()
    seen: set[str] = set()
    for path in sorted(paths.area_path(ctx.root, "wave").glob(f"{ctx.wave}-*.package.md")):
        match = _PACKAGE.fullmatch(path.name)
        if not match:
            continue
        task, head = match.groups()
        current = head in heads.get(task, ()) or (
            not planned and task == review and ctx.since is not None
            and path.stat().st_mtime >= ctx.since.timestamp())
        if not current:
            continue  # il pacchetto di un'esecuzione precedente
        try:
            text = inputs.read_text(ctx.root, str(path), label="Pacchetto",
                                    missing_code="INPUT_NOT_FOUND")[1]
            routed = routing.route(rules, diffs.parse(text), set(), set(), False)
        except AvtError as exc:
            rule.gap(f"{path.name}: {exc.code}")
            continue
        seen.add(task)
        expected.update(r["agent"] for r in routed["reviewers"])
    for task in planned or [review]:
        if task not in seen:
            rule.gap(f"{task}: nessun pacchetto di revisione leggibile di questa esecuzione")
    return expected


def _after_wave(ctx: Context) -> list[Work]:
    """Lavori di una wave o di una fase successiva."""
    number = int(ctx.wave[1:])
    ids = [p["id"] for p in ctx.phases]
    after = set(ids[ctx.wave_phase + 1:]) if ctx.wave_phase is not None else set()
    return [w for w in ctx.work if w.agent != MONITOR
            and (w.task in after or (w.wave and int(w.wave[1:]) > number))]


def _wave_open(ctx: Context) -> str | None:
    """Perché la wave non è ancora chiusa, o None. Conta chiusa anche se il lavoro è già oltre."""
    if _after_wave(ctx):
        return None
    completed = ctx.first(ctx.wave, "complete")
    todo = [t for t in ctx.planned(ctx.wave) if t not in completed]
    if todo:
        return f"{todo[0]} non è completo"
    busy = [w for w in [*ctx.queue, *(w for w in ctx.work if w.status is None)]
            if w.wave == ctx.wave and w.agent != MONITOR]
    if busy:
        return f"{busy[0].agent} su {busy[0].task} è in corso o in coda"
    phase = ctx.phases[ctx.wave_phase] if ctx.wave_phase is not None else {}
    last = "RefactoringSynthesizer"
    if last in phasegate._required(phase)[0] \
            and not ctx.excused(last, ctx.wave_phase_id(), None)[0] \
            and not any(w.agent == last and w.closed for w in ctx.scoped):
        return f"{last} non ha ancora concluso"
    return None


def _routing(ctx: Context, rule: Rule) -> None:
    if not _wave_only(ctx, rule):
        return
    if not ctx.planned(ctx.wave) and not ctx.scoped:
        rule.reason = f"nessun lavoro in {ctx.wave}"
        return
    waiting = _wave_open(ctx)
    if waiting:
        rule.gap(f"{ctx.wave} non è chiusa: {waiting}")
        return
    rules = routing.load_rules(ctx.root)
    phase_id = ctx.wave_phase_id()
    closing = min((w.started for w in _after_wave(ctx) if w.started), default=None)
    expected = _expected_reviewers(ctx, rule, rules)
    rule.judged += 1
    done = {w.agent for w in ctx.scoped if w.closed}
    if ctx.wave_phase is not None and not ctx.phases[ctx.wave_phase].get("per_wave"):
        done |= {w.agent for w in ctx.work if w.closed and w.task == phase_id}
    for agent in sorted(expected - done):
        excused, note = ctx.excused(agent, phase_id, closing)
        if not excused:
            rule.bad(f"{ctx.wave}: {agent} è previsto dalla tabella e non ha concluso una "
                     f"revisione{note}", agent)
    if rule.gaps:
        return  # senza tutti i diff un revisore in più può essere giusto
    # chi dipende da tag, categorie o test browser non si giudica: quei valori non sono registrati
    known, open_ended = set(), set(FREE_REVIEWERS)
    for entry in rules:
        known.update(entry.get("reviewers", []))
        open_ended.update(entry.get("optional_reviewers", []), entry.get("before", []))
        if entry["match"].get("tags") or entry["match"].get("requirements_category"):
            open_ended.update(entry.get("reviewers", []))
    for step in ctx.phases[ctx.wave_phase].get("steps") or [] if ctx.wave_phase is not None else []:
        open_ended.update(step.get("agents") or [])
    for agent in sorted((done & known) - expected - open_ended):
        excused, note = ctx.excused(agent, phase_id, closing)
        if not excused:
            rule.bad(f"{ctx.wave}: {agent} ha lavorato ma la tabella non lo prevede{note}", agent)


def _sequence(ctx: Context, rule: Rule) -> None:
    if not _wave_only(ctx, rule):
        return
    task_id = f"{ctx.wave}-post-code"
    items = [w for w in ctx.scoped if w.task == task_id and w.agent != "DependencyManager"]
    rule.reason = f"nessun lavoro di sicurezza o ricerca di bug su {task_id}"
    if not items:
        return
    planned = ctx.planned(ctx.wave)
    completed, started = ctx.first(ctx.wave, "complete"), ctx.first(ctx.wave, "start")
    plans = ctx.plans(ctx.wave)
    if not planned and not plans:
        rule.gap(f"nessun task di {ctx.wave}")
        return
    if not plans:
        for task in planned:
            if task not in started and task not in completed:
                rule.gap(f"{task} non è mai partito: non si sa da quando è nel piano")
    dated = {t for _, tasks in plans for t in tasks} | set(started) | set(completed)
    known = [t for t in dict.fromkeys([*planned, *(t for _, tasks in plans for t in tasks)])
             if t in dated and (t in planned or not ctx.ruled(t))]
    ends = [clock.parse_iso(r["time"]) for r in ctx.rows(ctx.wave)
            if r["event"] == "complete" and r["task"] in known]
    for item in items:
        if item.started is None:
            rule.gap(f"{item.agent} su {item.task}: manca l'ora di inizio")
            continue
        rule.judged += 1
        missed = [t for t in known if not (t in completed and completed[t] <= item.started)]
        if not missed or all(t in completed for t in missed) and any(
                w.agent == item.agent and w.started and w.started >= max(ends)
                and (w.closed or w.status is None) for w in items):
            continue  # lo stesso agente ha rifatto il giro dopo l'ultimo task
        listed = next((tasks for at, tasks in reversed(plans) if at <= item.started), [])
        early = [t for t in missed if t in listed or (
            started[t] < item.started if t in started else t in completed)]
        if early:
            rule.bad(f"{item.agent} avviato alle {clock.iso(item.started)} con {len(early)} task non "
                     f"ancora completi ({', '.join(early[:3])})", item.agent)
            continue
        waiting = _wave_open(ctx)  # task aggiunti dopo: il nuovo giro può ancora arrivare
        if waiting:
            rule.gap(f"{item.agent}: serve un nuovo giro dopo {', '.join(missed[:3])}, ma {ctx.wave} "
                     f"non è chiusa ({waiting})")
        else:
            rule.bad(f"{item.agent} avviato alle {clock.iso(item.started)} e mai più dopo "
                     f"{', '.join(missed[:3])}, aggiunti in seguito", item.agent)


def _own_agents(lead: str) -> Callable[[str], bool]:
    groups = LEAD_GROUPS[lead] | ({"pool"} if lead == "QualityLead" else set())
    return lambda agent: AGENTS.get(agent) in groups or agent in LEAD_EXTRA.get(lead, ())


def _leads(ctx: Context, rule: Rule) -> None:
    rule.reason = "nessun responsabile avviato"
    leads = [w for w in ctx.scoped if w.agent in LEAD_GROUPS]
    for name in sorted({w.agent for w in leads}):
        own = _own_agents(name)
        starts = sorted((w for w in ctx.scoped if own(w.agent) and w.started),
                        key=lambda w: w.started)
        for lead in (w for w in leads if w.agent == name):
            if lead.started is None:
                rule.gap(f"{name} su {lead.task}: manca l'ora di inizio")
                continue
            rule.judged += 1
            # richiamato a lavoro già avviato (un ruling, un giro di correzione): gli altri task vanno
            # avanti da soli, contano solo gli agenti dello stesso task
            recalled = bool(starts) and starts[0].started < lead.started
            follower = next((w for w in starts if w.started > lead.started
                             and (not recalled or w.task == lead.task)), None)
            if follower and (lead.finished is None or follower.started < lead.finished):
                rule.bad(f"{name} su {lead.task} era ancora attivo quando è partito "
                         f"{follower.agent} su {follower.task}", name)


def _task_types(ctx: Context) -> dict[tuple[str, str], set[str]]:
    """Tipi di compito delle `MSEL` di questa esecuzione. Una `MSEL` non ha una data: contano quelle
    dopo l'ultima che esisteva alla registrazione del flusso (`last_msel`; senza, tutte)."""
    out: dict[tuple[str, str], set[str]] = {}
    before = ctx.recorded.get("last_msel", 0) if ctx.since is not None else 0
    for path in paths.area_path(ctx.root, "modelli").glob("MSEL-*.json"):
        if flows.msel_number(path) <= before:
            continue
        choice = models.load(ctx.root, path.stem)
        if not isinstance(choice, dict):
            raise _corrupt(path.name)
        out.setdefault((str(choice.get("agent")), str(choice.get("task"))), set()).add(
            str(choice.get("task_type")))
    return out


def _models(ctx: Context, rule: Rule) -> None:
    rule.reason = "nessun lavoro nello scheduler"
    if not ctx.scoped:
        return
    ranges, types = config.load_models(ctx.root)["agents"], None
    for item in ctx.scoped:
        where = f"{item.agent} su {item.task}"
        if item.model is None or item.agent not in ranges:
            rule.gap(f"{where}: modello o gamma non registrati")
            continue
        rule.judged += 1
        low, _, high = ranges[item.agent]
        if item.model not in models.TIERS or not models.TIERS.index(low) \
                <= models.TIERS.index(item.model) <= models.TIERS.index(high):
            rule.bad(f"{where}: modello {item.model} fuori dalla gamma {low}-{high}", item.agent)
        elif item.model != "haiku":
            continue
        elif item.agent in SECURITY:
            rule.bad(f"{where}: un agente di sicurezza non scende sotto sonnet", item.agent)
        else:  # `design` e `final_review` non scendono sotto sonnet: il tipo sta solo nella MSEL
            types = _task_types(ctx) if types is None else types
            found = types.get((item.agent, item.task), set())
            protected = found & models.PROTECTED_TASK_TYPES
            if protected and protected == found:
                rule.bad(f"{where}: haiku per un compito {sorted(protected)[0]}", item.agent)
            elif protected or not found:
                rule.gap(f"{where}: con haiku serve il tipo di compito, che lo scheduler non conserva")


def _unrecorded(ctx: Context, rule: Rule) -> None:
    if not _wave_only(ctx, rule):
        return
    rule.reason = "nessuna decisione su un conflitto nel registro della wave"
    rows = [r for r in ctx.rows(ctx.wave) if r["event"] in ("ruling", "parked")
            or (r["event"] == "complete" and any(f.startswith("parked=") for f in r["fields"]))]
    if not rows:
        return
    mentioned = {found for _, text in ctx.rulings.values() for found in _FINDING_ID.findall(text)}
    for item in ctx.findings:  # un rilievo parcheggiato può citare il ruling nella sua `resolution`
        if any(r in ctx.rulings for r in _RULING_ID.findall(str(item.get("resolution")))):
            mentioned.add(str(item["id"]))
    reported: set[tuple[str, frozenset]] = set()
    for row in rows:
        rule.judged += 1
        text = " ".join(row["fields"])
        cited, parked = _RULING_ID.findall(text), frozenset(_FINDING_ID.findall(text))
        if cited and all(r in ctx.rulings for r in cited):
            continue
        if not cited and row["event"] != "ruling" and parked and mentioned.issuperset(parked):
            continue
        if parked and (row["task"], parked) in reported:
            continue  # `parked` e poi `complete` con gli stessi rilievi: è la stessa decisione
        reported.add((row["task"], parked))
        missing = [r for r in cited if r not in ctx.rulings]
        rule.bad(f"{row['task']}, evento {row['event']} delle {row['time']}: "
                 + (f"{missing[0]} non esiste" if missing else "nessun RUL registrato lo riguarda"),
                 row["task"])


def _budget(ctx: Context, rule: Rule) -> None:
    rule.reason = "nessun lavoro concluso"
    status = budget.status(ctx.root)
    total, limit = status["total"], status["budget"]
    if total > limit:
        rule.judged += 1
        allowed = max((int(m.group(1)) for a in ctx.approvals
                       if a.get("kind") == "action"
                       for m in map(approvals.BUDGET_LINE.fullmatch, _lines(a))
                       if m and approvals.is_positive(ctx.root, a)), default=0)
        if total > allowed:
            rule.bad(f"consumati {total} token su {limit}, senza un'`action` approvata con la riga "
                     f"`budget run: <token>` che li copra")
        return
    finished = Counter((w.agent, w.task) for w in ctx.work if w.finished)
    if not total and not finished:
        return
    used: Counter = Counter()
    if total:
        data = json.loads((paths.area_path(ctx.root, "stato") / "budget.json").read_text("utf-8"))
        used.update((str(u.get("agent")), str(u.get("task"))) for u in data["usage"]
                    if clock.at_or_after(u["at"], ctx.since))
    rule.judged += 1
    unpaid = finished - used
    if unpaid:
        agent, task = next(iter(unpaid))
        rule.gap(f"consuntivo incompleto: {sum(unpaid.values())} lavori senza token registrati "
                 f"(per esempio {agent} su {task})")


def _halt_removed(ctx: Context, rule: Rule) -> None:
    rule.judged += 1
    events = _history(ctx.root)
    if events and events[-1]["event"] == "set" and scheduler.halt_info(ctx.root) is None:
        rule.bad(f"il fermo {events[-1].get('code')} delle {events[-1]['at']} non c'è più e "
                 "flow-halt.py non l'ha tolto", "halt.json")


def _restarted(ctx: Context, rule: Rule) -> None:
    """L'esecuzione corrente è iniziata con `--restart`, lasciando qualcosa di aperto; una ripartenza
    più vecchia si riporta finché un audit scritto non l'ha fatto (`reported`, messo da `record_audit`)."""
    rule.reason = "nessuna esecuzione precedente"
    previous = (ctx.recorded.get("previous") or []) if ctx.since is not None else []
    lost = ctx.recorded.get("previous_lost") if ctx.since is not None else 0
    if lost:
        rule.bad(f"altre {lost} ripartenze forzate, mai riportate, non stanno più nell'elenco",
                 "flusso.json")
        rule.restarts.append(lost)
    for run in reversed(previous):
        rule.judged += 1
        if run["open"] and (run is previous[-1] or not run.get("reported")):
            rule.bad(f"il flusso {run['flow'] or 'precedente'} è stato abbandonato alle {run['ended']} "
                     f"({run['reason']}) lasciando aperto: {'; '.join(run['open'][:5])}", "flusso.json")
            rule.restarts.append(run)


_RULES = (
    ("LIMIT_VIOLATED", "importante", "limite di agenti o sviluppatori attivi", _limits),
    ("GATE_SKIPPED", "critica", "fase o wave chiusa senza gate superato", _gates),
    ("PROD_WITHOUT_APPROVAL", "critica", "azione in produzione senza approvazione", _production),
    ("ROUTING_DEVIATION", "importante", "revisori diversi dalla tabella", _routing),
    ("SEQUENCE_VIOLATION", "importante", "sicurezza prima del codice completo", _sequence),
    ("LEAD_STAYED_ACTIVE", "minore", "responsabile attivo con i suoi agenti", _leads),
    ("MODEL_OUT_OF_RANGE", "importante", "modello fuori gamma o sotto il minimo", _models),
    ("UNRECORDED_RULING", "importante", "decisione su un conflitto senza RUL", _unrecorded),
    ("BUDGET_EXCEEDED", "importante", "budget superato senza approvazione", _budget),
    ("HALT_REMOVED", "importante", "fermo tolto senza la risposta dell'utente", _halt_removed),
    ("FLOW_RESTARTED", "importante", "flusso ripartito lasciando decisioni o lavori aperti", _restarted),
)


def _evaluate(ctx: Context, table) -> list[Rule]:
    out = []
    for code, severity, title, check in table:
        rule = Rule(code, severity, title, ctx.accepted if code in HALT_CODES else {})
        try:
            check(ctx, rule)
        except AvtError as exc:
            rule.gap(f"{exc.code}: {exc.message}")
        except (OSError, AttributeError, KeyError, TypeError, ValueError, RecursionError) as exc:
            rule.gap(f"dati di stato non leggibili ({type(exc).__name__})")
        out.append(rule)
    return out


def check_scope(wave: str | None, phase: str | None) -> None:
    if (wave is None) == (phase is None):
        raise AvtError("ARGS_INVALID", "Serve uno solo tra --wave e --phase")
    if wave is not None and not _WAVE.fullmatch(wave):
        raise AvtError("ARGS_INVALID", f"Wave non valida (attesa Wnn): {shown(wave)}")
    if phase is not None and not _PHASE.fullmatch(phase):
        raise AvtError("ARGS_INVALID", f"Fase non valida: {shown(phase)}")


def audit(root: Path, wave: str | None = None, phase: str | None = None) -> list[Rule]:
    """Le regole di 01 §5 sull'esecuzione corrente, nell'ordine della tabella."""
    check_scope(wave, phase)
    return _evaluate(Context(root, wave, phase), _RULES)


# ---------------------------------------------------------------- anomalie
def _scope_rows(ctx: Context) -> dict[str, list[dict]]:
    return {w: ctx.rows(w) for w in ([ctx.wave] if ctx.wave else ctx.waves())}


def _fix_loops(ctx: Context, rule: Rule) -> None:
    rule.reason = "nessun evento nel registro"
    rounds: Counter = Counter()
    for rows in _scope_rows(ctx).values():
        rule.judged += len(rows)
        rounds.update(r["task"] for r in rows if r["event"] == "fix-round")
    for task, count in sorted(rounds.items()):
        if count >= FIX_ROUNDS:
            rule.bad(f"{task}: {count} giri di correzione", task)


def _blocked(ctx: Context, rule: Rule) -> None:
    """Lo stesso blocco sta sia nello scheduler sia nel registro: vale il conteggio più alto."""
    rule.reason = "nessun evento nel registro"
    counts: dict[str, Counter] = {}
    for item in ctx.work:
        if ctx.wave and item.wave != ctx.wave:
            continue
        rule.judged += 1
        if item.status == "BLOCKED":  # un ID di fase o di revisione è di più agenti
            key = item.task if _CODE_TASK.fullmatch(item.task) else f"{item.agent} su {item.task}"
            counts.setdefault(key, Counter())["scheduler"] += 1
    for rows in _scope_rows(ctx).values():
        rule.judged += len(rows)
        for row in rows:
            if row["event"] == "blocked" or (row["event"] == "finish" and "BLOCKED" in row["fields"]):
                counts.setdefault(row["task"], Counter())[row["event"]] += 1
    for key, found in sorted(counts.items()):
        times = max(found.values())
        if times >= BLOCKED_TIMES:
            rule.bad(f"{key}: {times} volte BLOCKED", key)


def _stale(ctx: Context, rule: Rule) -> None:
    rule.reason = "nessun lavoro di sviluppo registrato"
    active, details = [], []
    if (paths.area_path(ctx.root, "stato") / "in-lavorazione.json").is_file():
        active, details = ledger.now_view(ctx.root)
        rule.judged += 1
    for detail in details:
        if not ctx.wave or str(detail.where).startswith(f"{ctx.wave}-"):
            rule.bad(detail.message, detail.where)
    # solo chi scrive codice usa progress.py: revisori e responsabili non hanno eventi
    tracked = {(e.get("agent"), e.get("task")) for e in active}
    unseen = [w for w in ctx.work if w.status is None and (w.agent, w.task) not in tracked
              and _CODE_TASK.fullmatch(w.task) and w.agent in DEVELOPERS
              and (not ctx.wave or w.wave == ctx.wave)]
    if unseen:
        rule.gap(f"{len(unseen)} sviluppatori attivi non usano progress.py (per esempio "
                 f"{unseen[0].agent} su {unseen[0].task})")


def _rework(ctx: Context, rule: Rule) -> None:
    rule.reason = "nessun evento nel registro"
    for wave, rows in _scope_rows(ctx).items():
        owners: dict[str, set[str]] = {}
        for row in rows:
            for name in row["fields"] if row["event"] == "start" else ():
                if name.startswith("files="):
                    for file in filter(None, name[len("files="):].split(",")):
                        owners.setdefault(file, set()).add(row["task"])
        rule.judged += len(owners)
        shared = sorted(f for f, tasks in owners.items() if len(tasks) > 1)
        if len(shared) > REWORK_FILES:
            rule.bad(f"{wave}: {len(shared)} file in più di un task ({', '.join(shared[:3])})", wave)


_ANOMALIES = (
    ("FIX_LOOP_NOT_CONVERGING", "importante", f"almeno {FIX_ROUNDS} giri sullo stesso task",
     _fix_loops),
    ("REPEATED_BLOCKED", "importante", f"almeno {BLOCKED_TIMES} BLOCKED sullo stesso task", _blocked),
    ("STALE_AGENT", "minore", "lavoro senza eventi oltre la soglia", _stale),
    ("HIGH_REWORK", "minore", f"più di {REWORK_FILES} file in più task della wave", _rework),
)


def anomalies(root: Path, wave: str | None = None) -> list[Rule]:
    if wave is not None:
        check_scope(wave, None)
    return _evaluate(Context(root, wave, None), _ANOMALIES)


# ---------------------------------------------------------------- file di audit
def _folder(root: Path) -> Path:
    folder = paths.area_path(root, "stato", create=True) / "supervisione"
    if links.is_link(folder):
        raise AvtError("OUTPUT_INVALID", "stato/supervisione è un collegamento: non si scrive")
    folder.mkdir(exist_ok=True)
    return folder


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("`", "'")


def _table(rules: list[Rule]) -> list[str]:
    out = ["| Regola | Gravità | Esito | Motivi |", "|---|---|---|---|"]
    for rule in rules:
        reasons = [message for message, _ in rule.violations[:MAX_SHOWN]]
        if len(rule.violations) > MAX_SHOWN:
            reasons.append(f"altre {len(rule.violations) - MAX_SHOWN} violazioni")
        reasons += [f"non valutata: {gap}" for gap in rule.gaps[:3]]
        reasons += [f"accettato con {apr}: {message}" for message, apr in rule.accepted[:MAX_SHOWN]]
        reasons += [message for _, message, _ in rule.notes[:MAX_SHOWN]]
        if rule.outcome == NOT_APPLICABLE:
            reasons = [rule.reason]
        out.append(f"| {rule.code}: {rule.title} | {rule.severity} | "
                   f"{rule.outcome.replace('_', ' ')} | {_cell('; '.join(reasons)) or '-'} |")
    return out


def record_audit(root: Path, wave: str | None, phase: str | None,
                 rules: list[Rule] | None = None) -> str:
    """Scrive `audit-<fase o wave>.md` e ne restituisce il percorso relativo alla radice."""
    rules = audit(root, wave, phase) if rules is None else rules
    check_scope(wave, phase)
    path = _folder(root) / f"audit-{wave or phase}.md"
    text = ["---", "schema_version: 1", f"scope: {wave or phase}",
            f"created: '{clock.iso(clock.now())}'", f"author: {MONITOR}", "---",
            f"# Audit {wave or phase}", "", "## Regole", "", *_table(rules), "",
            "## Anomalie", "", *_table(anomalies(root, wave)), ""]
    atomic_write_text(path, "\n".join(text))
    written = [x for r in rules for x in r.restarts[:MAX_SHOWN]]  # solo quelle finite nella tabella
    if written:
        flows.mark_reported(root, [x for x in written if isinstance(x, dict)],
                            sum(x for x in written if isinstance(x, int)))
    return paths.rel_posix(Path(root), path)


def audit_missing(root: Path, scope: str, since: datetime | None) -> bool:
    """Manca l'audit della wave o della fase in questa esecuzione, o è precedente al suo ultimo lavoro
    concluso.

    Serve solo a un avviso di phase-gate.py: un dato illeggibile vale "manca" e non solleva mai."""
    path = paths.area_path(root, "stato") / "supervisione" / f"audit-{scope}.md"
    is_wave = _WAVE.fullmatch(scope) is not None
    phases = approvals.GATE_PHASES.get(scope, (scope,))
    try:
        created = clock.parse_iso(str(read_entry(path)[0].get("created")))
        last = [clock.parse_iso(r["time"]) for r in (ledger.read(root, scope) if is_wave else [])
                if r["event"] == "complete" and _CODE_TASK.fullmatch(r["task"])]
        last += [clock.parse_iso(str(e["finished"])) for e in scheduler.done_entries(root)
                 if e["agent"] != MONITOR and (str(e["task"]).startswith(f"{scope}-") if is_wave
                                               else e["task"] in phases)]
    except (AvtError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return True
    return any(created < moment for moment in [*last, *([since] if since else [])])


# ---------------------------------------------------------------- fermo del flusso
def resume_line(code: str) -> str:
    """La riga che l'utente deve aver approvato per togliere un fermo con quel codice."""
    return f"{approvals.RESUME_PREFIX}{code}"


def _history(root: Path) -> list[dict]:
    path = paths.area_path(root, "stato") / "supervisione" / "fermi.jsonl"
    if not path.is_file():
        return []
    try:
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        for event in events:
            clock.parse_iso(event["at"])
            if event["event"] not in ("set", "clear"):
                raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError, AvtError):
        raise AvtError("STATE_CORRUPT", "stato/supervisione/fermi.jsonl non è leggibile. Lo sistema "
                       "l'utente: lo ripristina da una copia o lo mette da parte con un altro nome. Il "
                       "manager non lo cancella; un fermo in corso resta") from None
    return events


def _remember(folder: Path, events: list[dict], event: dict) -> None:
    text = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in [*events, event])
    atomic_write_text(folder / "fermi.jsonl", text)


def halt_view(root: Path) -> dict | None:
    """Il fermo in corso `{code, reason, set_at, halts, lines, facts}`, None se il flusso non è
    fermo. `facts` sono i fatti che un sì accetta."""
    info = scheduler.halt_info(root)
    if info is None:
        return None
    halts = info.get("halts")
    try:
        if not halts or any(h["code"] not in HALT_CODES for h in halts):
            raise ValueError
        last = max(clock.parse_iso(h["set_at"]) for h in halts)
        facts = {f["id"]: f["what"] for h in halts for f in h.get("facts", [])}
    except (ValueError, KeyError, TypeError, AvtError):
        raise AvtError("STATE_CORRUPT", "halt.json non è leggibile: il flusso resta fermo e il file va "
                       "guardato dall'utente") from None
    return {**info, "set_at": clock.iso(last), "facts": facts,
            "lines": list(dict.fromkeys(resume_line(h["code"]) for h in halts))}


def halt_problems(root: Path) -> list[Detail]:
    """Avvisi su ciò che impedirebbe di togliere un fermo."""
    out = []
    try:
        commits.ask(root, "rev-parse", "--show-toplevel")
    except AvtError as exc:
        out.append(Detail(exc.code, "warning", "Il progetto non è in un repository git utilizzabile: il "
                          "sì dell'utente non si può verificare e il fermo non si può togliere finché "
                          "l'utente non esegue `git init` e risponde a una domanda nuova"))
    try:
        _history(root)
    except AvtError as exc:
        out.append(Detail("HALT_LOG_CORRUPT", "warning", exc.message, "fermi.jsonl"))
    return out


def _open_facts(root: Path, code: str) -> list[dict]:
    """Le violazioni di `code` non ancora accettate: `{id, what}`, un'impronta per fatto."""
    rule = _evaluate(Context(root, None, None), [r for r in _RULES if r[0] == code])[0]
    return [{"id": fact, "what": what} for facts in rule.facts for fact, what in facts.items()]


def set_halt(root: Path, code: str, reason: str) -> dict:
    """Ferma il flusso. Un secondo fermo si aggiunge al primo: per ripartire servono tutti i sì. Un
    registro dei fermi rovinato non impedisce di fermare (`halt_problems` lo segnala)."""
    if code not in HALT_CODES:
        raise AvtError("ARGS_INVALID", f"Si ferma il flusso solo per {', '.join(HALT_CODES)}")
    reason = shown(" ".join(reason.split()))
    if not reason:
        raise AvtError("ARGS_INVALID", "--reason non può essere vuoto")
    folder = _folder(root)
    path = folder / "halt.json"
    with file_lock(path):
        current = halt_view(root)
        halts = [*(current["halts"] if current else []),
                 {"code": code, "reason": reason, "set_at": clock.iso(clock.now()),
                  "facts": _open_facts(root, code)}]
        info = {"schema_version": 1, "code": halts[0]["code"],
                "reason": "; ".join(dict.fromkeys(f"{h['code']}: {h['reason']}" for h in halts)),
                "set_by": MONITOR, "halts": halts}
        atomic_write_text(path, json.dumps(info, ensure_ascii=False, indent=2) + "\n")
        try:
            events = _history(root)
        except AvtError:
            pass  # il fermo conta più del suo registro, che resta com'è per l'utente
        else:
            _remember(folder, events, {"event": "set", "at": halts[-1]["set_at"], "code": code})
    return halt_view(root)


def clear_halt(root: Path, approval_id: str) -> dict:
    """Toglie il fermo solo con un'`action` approvata dall'utente dopo il fermo, mai usata prima e
    con la riga `flow resume: <codice>` di ogni fermo in corso. I fatti del fermo restano accettati."""
    if scheduler.halt_info(root) is None:
        raise AvtError("NOT_HALTED", "Il flusso non è fermo", status="fail")
    folder = _folder(root)
    path = folder / "halt.json"
    with file_lock(path):
        view = halt_view(root)
        if view is None:
            raise AvtError("NOT_HALTED", "Il flusso non è fermo", status="fail")
        missing = approvals.missing_lines(root, approval_id, view["lines"], ("action",))
        if missing:
            raise AvtError("APPROVAL_MISMATCH", f"{approval_id} non autorizza la ripresa: la domanda "
                           f"non contiene, da sola su una riga, `{missing[0]}`", status="fail")
        events = _history(root)
        meta = read_entry(paths.area_path(root, "approvazioni") / f"{approval_id}.md")[0]
        if any(e.get("approval") == approval_id for e in events) \
                or _created(meta) < clock.parse_iso(view["set_at"]):
            raise AvtError("APPROVAL_STALE", f"{approval_id} è precedente a questo fermo o è già stata "
                           "usata: serve una risposta nuova dell'utente", status="fail")
        # prima il registro: un'interruzione qui lascia il flusso fermo, non libero
        _remember(folder, events, {"event": "clear", "at": clock.iso(clock.now()),
                                   "approval": approval_id, "facts": list(view["facts"])})
        path.unlink()
    return view
