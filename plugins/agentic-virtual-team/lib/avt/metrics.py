"""Metriche di squadra (decisione F14): dai registri delle wave, dai rilievi e dal budget."""
import json
import re
from pathlib import Path

from . import budget, clock, findings, flows, ledger, models, paths, routing
from .diffs import FileChange
from .errors import AvtError
from .locking import atomic_write_text, file_lock
from .result import Detail

ESCAPES_FILE = "difetti-attribuiti.json"
_LEDGER_SUFFIX = ".ledger.md"
_MSEL = re.compile(r"MSEL-\d+")
_REVIEWER_ERROR = "errore del revisore"


def _ratio(num: int, den: int) -> float | None:
    """Rapporto arrotondato; con denominatore 0 il valore non è definito (None)."""
    return round(num / den, 4) if den else None


def _ledger_waves(root: Path) -> list[str]:
    folder = paths.area_path(root, "wave")
    if not folder.is_dir():
        return []
    return sorted(p.name[:-len(_LEDGER_SUFFIX)] for p in folder.glob(f"*{_LEDGER_SUFFIX}"))


def _events(root: Path, wave: str | None, since) -> list[dict]:
    rows: list[dict] = []
    for name in ([wave] if wave else _ledger_waves(root)):
        rows += [r for r in ledger.read(root, name) if clock.at_or_after(r["time"], since)]
    return rows


def _start_files(fields: list[str]) -> list[str]:
    for f in fields:
        if f.startswith("files="):
            return [x for x in f[len("files="):].split(",") if x]
    return []


def _tasks(rows: list[dict], details: list[Detail], root: Path) -> dict[str, dict]:
    """Per task: agente e modello dal primo `start`, giri, escalation, durata."""
    tasks: dict[str, dict] = {}
    for r in rows:
        t = tasks.get(r["task"])
        if r["event"] == "start" and t is None:
            f = r["fields"]
            tasks[r["task"]] = {"agent": f[0] if f else None,
                                "model": f[1] if len(f) > 1 else None,
                                "started": clock.parse_iso(r["time"]), "fix": 0,
                                "escalated": False, "completed": None}
            if len(f) > 2 and _MSEL.fullmatch(f[2]):
                try:
                    models.load(root, f[2])
                except AvtError as exc:
                    if exc.code != "MSEL_NOT_FOUND":
                        raise
                    details.append(Detail("MSEL_NOT_FOUND", "warning",
                                          f"{r['task']}: scelta del modello {f[2]} non trovata",
                                          r["task"]))
        elif t is not None:
            if r["event"] == "fix-round":
                t["fix"] += 1
            elif r["event"] == "escalate":
                t["escalated"] = True
            elif r["event"] == "complete" and t["completed"] is None:
                t["completed"] = clock.parse_iso(r["time"])
    return {k: v for k, v in tasks.items() if v["agent"] and v["model"]}


def _read_escapes(path: Path) -> list[dict]:
    """Le attribuzioni registrate: una lista, o una mappa con la lista in `attributions`."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AvtError("INPUT_INVALID", f"{path.name} non è un JSON valido: {exc}",
                       status="fail") from exc
    if isinstance(data, dict):
        data = data.get("attributions")
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        raise AvtError("INPUT_INVALID", f"{path.name}: attesa una lista di attribuzioni.",
                       status="fail")
    return data


def _escapes(root: Path, wave: str | None, details: list[Detail]) -> list[dict]:
    path = paths.area_path(root, "stato") / ESCAPES_FILE
    if not path.is_file():
        details.append(Detail("NO_ESCAPE_DATA", "warning",
                              f"Nessun dato sui difetti sfuggiti ({ESCAPES_FILE}): escaped = 0"))
        return []
    data = _read_escapes(path)
    return [x for x in data if wave is None or str(x.get("task") or "").startswith(f"{wave}-")]


def _findings(root: Path, wave: str | None, since) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for f in findings.load(root):
        reviewer = f.get("reviewer")
        if not isinstance(reviewer, str) or not clock.at_or_after(f.get("created"), since):
            continue
        if wave is not None and not (f.get("wave") == wave
                                     or str(f.get("task") or "").startswith(f"{wave}-")):
            continue
        slot = out.setdefault(reviewer, {"total": 0, "false": 0})
        slot["total"] += 1
        resolution = str(f.get("resolution") or "").lower()
        if f.get("status") == "rejected" or (
                f.get("status") == "parked" and _REVIEWER_ERROR in resolution):
            slot["false"] += 1
    return out


def _blank() -> dict:
    return {"tasks": 0, "completed": 0, "clean": 0, "fix": 0, "escalated": 0, "durations": [],
            "escaped": 0, "findings": 0, "false": 0}


def _row(acc: dict, tokens: int, with_findings: bool) -> dict:
    row = {"tasks": acc["tasks"],
           "first_pass": _ratio(acc["clean"], acc["completed"]),
           "avg_fix_rounds": _ratio(acc["fix"], acc["tasks"]),
           "escalation_rate": _ratio(acc["escalated"], acc["tasks"]),
           "duration_s": (round(sum(acc["durations"]) / len(acc["durations"]), 1)
                          if acc["durations"] else None),
           "tokens": tokens,
           "tokens_per_task": _ratio(tokens, acc["tasks"]),
           "escaped": acc["escaped"]}
    if with_findings:
        row["findings"] = acc["findings"]
        row["false_positive_rate"] = (_ratio(acc["false"], acc["findings"])
                                      if acc["findings"] else 0.0)
    return row


def compute(root: Path, wave: str | None, flow: str | None) -> tuple[dict, list[Detail]]:
    since = None
    if flow is not None:
        recorded = flows.load_recorded(root)
        if recorded.get("flow") != flow:
            raise AvtError("FLOW_MISMATCH",
                           f"Il flusso registrato è {recorded.get('flow')!r}, non {flow!r}",
                           status="fail")
        since = flows.recorded_at(recorded)
    details: list[Detail] = []
    tasks = _tasks(_events(root, wave, since), details, root)
    by_agent: dict[str, dict] = {}
    by_model: dict[str, dict] = {}
    for t in tasks.values():
        for group, key in ((by_agent, t["agent"]), (by_model, t["model"])):
            acc = group.setdefault(key, _blank())
            acc["tasks"] += 1
            acc["fix"] += t["fix"]
            acc["escalated"] += 1 if t["escalated"] else 0
            if t["completed"] is not None:
                acc["completed"] += 1
                acc["clean"] += 1 if t["fix"] == 0 else 0
                acc["durations"].append((t["completed"] - t["started"]).total_seconds())
    for reviewer, f in _findings(root, wave, since).items():
        acc = by_agent.setdefault(reviewer, _blank())
        acc["findings"], acc["false"] = f["total"], f["false"]
    for item in _escapes(root, wave, details):
        reviewers = item.get("reviewers") if isinstance(item.get("reviewers"), list) else []
        names = {r for r in reviewers if isinstance(r, str)}
        # `developer` lo scrive `attribute`; `agent` è ammesso nelle attribuzioni scritte a mano
        names.update(item[k] for k in ("developer", "agent") if isinstance(item.get(k), str))
        for name in names:
            by_agent.setdefault(name, _blank())["escaped"] += 1
        task = tasks.get(str(item.get("task")))
        if task:
            by_model[task["model"]]["escaped"] += 1
    spent = budget.report(root, None, wave)
    out = {"by_agent": {k: _row(v, spent["by_agent"].get(k, 0), True)
                        for k, v in sorted(by_agent.items())},
           "by_model": {k: _row(v, spent["by_model"].get(k, 0), False)
                        for k, v in sorted(by_model.items())},
           "tasks": len(tasks)}
    return out, details


def load_defects(path: Path) -> list[dict]:
    """Legge e valida il file dei difetti `[{"id", "files": [...], ...}]`."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise AvtError("INPUT_INVALID", f"File dei difetti non leggibile: {path} ({exc})",
                       status="fail") from exc
    except ValueError as exc:
        raise AvtError("INPUT_INVALID", f"{path.name} non è un JSON valido: {exc}",
                       status="fail") from exc
    if not isinstance(data, list):
        raise AvtError("INPUT_INVALID", f"{path.name}: attesa una lista di difetti.",
                       status="fail")
    for i, d in enumerate(data):
        files = d.get("files") if isinstance(d, dict) else None
        if (not isinstance(d, dict) or not isinstance(d.get("id"), str) or not d["id"]
                or not isinstance(files, list) or not all(isinstance(f, str) for f in files)):
            raise AvtError("INPUT_INVALID",
                           f"{path.name}: difetto {i + 1} senza `id` testuale o senza `files` "
                           "(lista di percorsi).", status="fail")
    return data


def record(root: Path, attributions: list[dict]) -> Path:
    """Registra le attribuzioni in `stato/difetti-attribuiti.json`, che `compute` legge: quelle di
    un difetto già presente si sostituiscono, le altre restano."""
    path = paths.area_path(root, "stato", create=True) / ESCAPES_FILE
    with file_lock(path):
        new = {a["defect"] for a in attributions}
        kept = [a for a in (_read_escapes(path) if path.is_file() else [])
                if a.get("defect") not in new]
        atomic_write_text(path, json.dumps({"attributions": kept + attributions},
                                           ensure_ascii=False, indent=2) + "\n")
    return path


def attribute(root: Path, defects: list[dict]) -> tuple[list[dict], list[Detail]]:
    """Per ogni difetto: ultimo task che ha toccato uno dei file e revisori previsti."""
    starts = []
    for name in _ledger_waves(root):
        for r in ledger.read(root, name):
            if r["event"] == "start" and len(r["fields"]) >= 2:
                starts.append((clock.parse_iso(r["time"]), r["task"], r["fields"][0],
                               set(_start_files(r["fields"]))))
    rules = routing.load_rules(root)
    out, details = [], []
    for d in defects:
        wanted = set(d["files"])
        found = None
        for when, task, agent, files in starts:
            if files & wanted and (found is None or when >= found[0]):
                found = (when, task, agent)
        if found is None:
            details.append(Detail("UNATTRIBUTED", "warning",
                                  f"Difetto {d['id']}: nessun task ha toccato i suoi file",
                                  d["id"]))
            out.append({"defect": d["id"], "task": None, "developer": None, "reviewers": []})
            continue
        routed = routing.route(rules, [FileChange(path=f) for f in d["files"]],
                               set(), set(), False)
        out.append({"defect": d["id"], "task": found[1], "developer": found[2],
                    "reviewers": [r["agent"] for r in routed["reviewers"]]})
    return out, details
