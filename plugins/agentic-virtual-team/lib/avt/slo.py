"""Budget di errore degli SLO e regole di allarme (piano 2D, P11).

SLO, in YAML:

    slos:
      - {name: api-ordini, requirement: NFR-0003, objective: 99.9, window_days: 30}

Misure, in JSON, dello stesso periodo (`bad`: richieste fallite o più lente della soglia dello SLO):

    {"window": {"start": "...", "end": "..."}, "measurements": {"api-ordini": {"total": 1000000, "bad": 300}}}

Misure assenti, vecchie o di un altro periodo sono `not_run`: il budget non si conosce."""

import json
import re
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path

import yaml

from avt import clock, config, inputs, options, pkgtools, sbom, tools
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.result import Detail, Status
from avt.text import CappedDetails, cap_details, clip
from avt.walk import bounded_walk

MAX_SLOS = 200
MAX_COUNT = 10 ** 15
WINDOW_TOLERANCE = Fraction(5, 100)
MAX_AGE = timedelta(days=2)
_SLO_KEYS = {"name", "requirement", "objective", "window_days"}
_NFR = re.compile(r"NFR-[0-9]{4}")

MAX_WALK_ENTRIES = 10_000
MAX_RULE_FILES = 500
MAX_IGNORED = 50
PROMTOOL_TIMEOUT_S = 120.0
_RULE_SUFFIXES = (".yml", ".yaml", ".rules")
# una riga che comincia con `groups:`, come in un file di regole in YAML o JSON
_GROUPS = re.compile(r"^[ \t]*\{?[ \t]*(['\"]?)groups\1[ \t]*:", re.M)
_RUNBOOK_KEYS = ("runbook_url", "runbook")


class _Unusable(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class _NotRules(Exception):
    """Un file che non contiene regole di allarme."""


# ---------------------------------------------------------------- chiavi ripetute

def _unique(pairs: list[tuple[str, object]]) -> dict:
    """Con una chiave ripetuta JSON tiene l'ultima: una misura cattiva sparirebbe."""
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("chiave ripetuta")
    return data


def unique_map(text: str, label: str) -> dict:
    """`options.parse_yaml_map`, ma una chiave ripetuta è `INPUT_INVALID`."""
    data = options.parse_yaml_map(text, label)
    pending, seen = [yaml.compose(text, Loader=yaml.SafeLoader)], set()
    while pending:
        node = pending.pop()
        if id(node) in seen:  # alias
            continue
        seen.add(id(node))
        if isinstance(node, yaml.MappingNode):
            keys = [key.value for key, _ in node.value if isinstance(key, yaml.ScalarNode)]
            if len(set(keys)) != len(keys):
                raise AvtError("INPUT_INVALID", f"{label}: una chiave è ripetuta alla riga "
                                                f"{node.start_mark.line + 1} o sotto", status="fail")
            pending += [value for _, value in node.value]
        elif isinstance(node, yaml.SequenceNode):
            pending += node.value
    return data


# ---------------------------------------------------------------- budget di errore

def _read_slos(root: Path, arg: str) -> list[dict]:
    _, text = inputs.read_text(root, arg, label="--slo", missing_code="INPUT_NOT_FOUND")
    items = unique_map(text, "--slo").get("slos")
    if not isinstance(items, list) or not 0 < len(items) <= MAX_SLOS:
        raise AvtError("INPUT_INVALID", f"--slo: serve `slos`, da 1 a {MAX_SLOS} voci", status="fail")
    names = set()
    for number, item in enumerate(items, 1):
        def bad(why: str) -> AvtError:
            return AvtError("INPUT_INVALID", f"--slo, voce {number}: {why}", status="fail")

        if not isinstance(item, dict) or set(item) != _SLO_KEYS:
            raise bad(f"servono solo {', '.join(sorted(_SLO_KEYS))}")
        name, objective, days = item["name"], item["objective"], item["window_days"]
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or name in names:
            raise bad("name vuoto, troppo lungo o ripetuto")
        names.add(name)
        if not isinstance(item["requirement"], str) or not _NFR.fullmatch(item["requirement"]):
            raise bad("requirement deve essere un NFR-nnnn: uno SLO viene da un requisito")
        # 0.999 vorrebbe dire 0,999%: si rifiuta invece di indovinare
        if isinstance(objective, bool) or not isinstance(objective, (int, float)) or not 50 <= objective < 100:
            raise bad("objective è una percentuale da 50 a meno di 100, per esempio 99.9")
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 366:
            raise bad("window_days è un intero da 1 a 366")
    return items


def _read_measures(root: Path, arg: str) -> tuple[datetime, datetime, dict]:
    _, text = inputs.read_text(root, arg, label="--metrics", missing_code="INPUT_NOT_FOUND")
    try:
        data = json.loads(text, object_pairs_hook=_unique)
        window, measures = data["window"], data["measurements"]
        start, end = clock.parse_iso(window["start"]), clock.parse_iso(window["end"])
        if not isinstance(measures, dict):
            raise TypeError
    except (ValueError, RecursionError, KeyError, TypeError, AvtError):
        raise _Unusable("METRICS_INVALID", "--metrics: serve il JSON con `window` (start ed end con il "
                                           "fuso) e `measurements`, senza chiavi ripetute") from None
    if end <= start:
        raise _Unusable("METRICS_INVALID", "--metrics: end non segue start")
    now = clock.now()
    if end > now:
        raise _Unusable("WINDOWS_NOT_COMPARABLE", "il periodo misurato non è ancora finito")
    if now - end > MAX_AGE:
        raise _Unusable("RESULT_STALE", f"le misure finiscono il {clock.iso(end)}: non dicono nulla di oggi")
    return start, end, measures


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_COUNT


def _budget(slo: dict, start: datetime, end: datetime, measures: dict) -> dict:
    wanted = timedelta(days=slo["window_days"])
    if abs(Fraction((end - start) / timedelta(seconds=1)) / Fraction(wanted / timedelta(seconds=1)) - 1
           ) > WINDOW_TOLERANCE:
        raise _Unusable("WINDOWS_NOT_COMPARABLE", f"lo SLO vale su {slo['window_days']} giorni, le misure ne "
                                                  f"coprono {(end - start) / timedelta(days=1):.1f}")
    measure = measures.get(slo["name"])
    if measure is None:
        raise _Unusable("NOT_ENOUGH_DATA", "nessuna misura")
    if (not isinstance(measure, dict) or not _count(measure.get("total")) or not _count(measure.get("bad"))
            or measure["bad"] > measure["total"]):
        raise _Unusable("METRICS_INVALID", "total e bad devono essere interi, con bad non oltre total")
    total, bad = measure["total"], measure["bad"]
    budget = total * (100 - Fraction(str(slo["objective"]))) / 100
    if budget < 1:
        raise _Unusable("NOT_ENOUGH_DATA", f"{total} richieste sono poche per un obiettivo di "
                                           f"{slo['objective']}%: il budget non vale neppure un errore")
    return {"name": clip(slo["name"]), "requirement": slo["requirement"], "objective": slo["objective"],
            "total": total, "bad": bad, "budget": float(budget), "budget_left": float(budget - bad),
            "budget_used_percent": round(float(100 * bad / budget), 2), "exhausted": bad >= budget}


def calculate(root: Path, slo_file: str, metrics: str) -> sbom.Answer:
    """`slo-calc.py`: quanto resta del budget di errore di ogni SLO."""
    slos = _read_slos(Path(root), slo_file)
    details, rows, extra = [], [], {"slos": []}
    try:
        start, end, measures = _read_measures(Path(root), metrics)
    except _Unusable as exc:
        return Status.NOT_RUN, [Detail(exc.code, "warning", exc.message)], extra
    for slo in slos:
        try:
            row = _budget(slo, start, end, measures)
        except _Unusable as exc:
            details.append(Detail(exc.code, "warning", exc.message, clip(slo["name"])))
            continue
        rows.append(row)
        if row["exhausted"]:
            details.append(Detail(
                "ERROR_BUDGET_EXHAUSTED", "error", f"{row['bad']} errori su un budget di {row['budget']:g} "
                f"({row['budget_used_percent']:g}%), obiettivo {row['objective']}% ({row['requirement']})",
                row["name"]))
    status = (Status.FAIL if any(d.severity == "error" for d in details)
              else Status.NOT_RUN if details else Status.PASS)
    return status, details, {"slos": rows, "measured_until": clock.iso(end)}


# ---------------------------------------------------------------- regole di allarme

def _alerts(text: str) -> list[tuple[str, dict]]:
    """Gli allarmi di un file di regole di Prometheus: nome e annotazioni. `_NotRules` se è un file di
    test di promtool."""
    try:
        data = options.parse(text)
        if options.count_nodes(data, options.MAX_NODES) > options.MAX_NODES:
            raise _Unusable("RULE_INVALID", "troppi elementi (alias a cascata?)")
    except options.PARSE_ERRORS:
        raise _Unusable("RULE_INVALID", "YAML non valido") from None
    if data is None:
        return []
    if isinstance(data, dict) and "tests" in data and "groups" not in data:
        raise _NotRules
    if not isinstance(data, dict) or "groups" not in data:
        raise _Unusable("FORMAT_UNSUPPORTED", "non è un file di regole di Prometheus (manca `groups`): di "
                        "una risorsa PrometheusRule estrai `spec`")
    found = []
    groups = data["groups"] or []
    for group in groups if isinstance(groups, list) else [None]:
        rules = (group.get("rules") or []) if isinstance(group, dict) else None
        if not isinstance(rules, list) or not all(isinstance(r, dict) for r in rules):
            raise _Unusable("RULE_INVALID", "un gruppo o una regola non ha la forma attesa")
        for rule in rules:
            if "alert" in rule:
                notes = rule.get("annotations")
                found.append((clip(rule["alert"]), notes if isinstance(notes, dict) else {}))
    return found


def _runbook(root: Path, notes: dict) -> tuple[str, str] | None:
    """(codice, motivo) se il runbook manca o non si può aprire da qui."""
    value = next((notes[k] for k in _RUNBOOK_KEYS if notes.get(k)), None)
    if not isinstance(value, str) or not value.strip():
        return "RUNBOOK_MISSING", "nessuna annotazione runbook_url"
    if "{{" in value or re.match(r"https?://", value, re.I):
        return "RUNBOOK_NOT_VERIFIED", "runbook esterno o calcolato: non aperto, controllalo a mano"
    try:
        text = inputs.read_text(root, value.split("#")[0], label="runbook", missing_code="RUNBOOK_MISSING")[1]
    except AvtError as exc:
        return "RUNBOOK_MISSING", exc.message
    return None if text.strip() else ("RUNBOOK_MISSING", "il runbook è vuoto")


def _unread(root: Path, rel: str) -> Detail | None:
    """Un file con un'altra estensione: pesa sull'esito solo se può contenere regole."""
    try:
        text = inputs.read_text(root, rel, label=clip(rel), missing_code="INPUT_NOT_FOUND")[1]
    except AvtError:
        return Detail("FILE_SKIPPED", "warning", "file illeggibile: può contenere regole", clip(rel))
    if _GROUPS.search(text.replace("\x00", "").lstrip("\ufffd")):  # anche in UTF-16
        return Detail("FILE_SKIPPED", "warning", "sembra un file di regole ma non è stato letto: rinominalo in "
                      f"{', '.join(_RULE_SUFFIXES)}", clip(rel))
    return None


def check_rules(root: Path, rules: str) -> sbom.Answer:
    """`alert-rules.py`: ogni allarme ha un runbook, e promtool accetta i file."""
    base, path = inputs.resolve(Path(root), rules, kind="any", label="--rules", missing_code="INPUT_NOT_FOUND")
    details, truncated, files, ignored = CappedDetails(), False, [path], []
    if path.is_dir():
        walked, truncated = bounded_walk(base, path, accept=lambda n: True, max_entries=MAX_WALK_ENTRIES,
                                         skipped=details)
        files = [found for found, _ in walked if found.suffix.lower() in _RULE_SUFFIXES]
        others = [rel_posix(base, found) for found, _ in walked if found.suffix.lower() not in _RULE_SUFFIXES]
        truncated = truncated or len(others) > MAX_RULE_FILES
        for rel in others[:MAX_RULE_FILES]:  # Prometheus può caricare regole da un file con qualunque nome
            detail = _unread(base, rel)
            if detail:
                details.add(detail)
            else:
                ignored.append(clip(rel))
    if truncated or len(files) > MAX_RULE_FILES:
        details.add(Detail("WALK_TRUNCATED", "warning", f"oltre {MAX_WALK_ENTRIES} voci o {MAX_RULE_FILES} "
                           "file: indica una cartella più piccola"))
        files = files[:MAX_RULE_FILES]
    gaps, alerts, readable = details.total > 0, 0, []
    runbooks: dict = {}  # molti allarmi citano lo stesso file
    for file in files:
        rel = rel_posix(base, file)
        try:
            found = _alerts(inputs.read_text(base, rel, label=clip(rel), missing_code="INPUT_NOT_FOUND")[1])
        except _NotRules:
            ignored.append(clip(rel))
            continue
        except _Unusable as exc:
            invalid = exc.code == "RULE_INVALID"
            gaps = gaps or not invalid
            details.add(Detail(exc.code, "error" if invalid else "warning", exc.message, clip(rel)))
            continue
        readable.append(str(file))
        alerts += len(found)
        for name, notes in found:
            key = str([notes.get(k) for k in _RUNBOOK_KEYS])
            if key not in runbooks:
                runbooks[key] = _runbook(base, notes)
            problem = runbooks[key]
            if problem:
                details.add(Detail(problem[0], "error" if problem[0] == "RUNBOOK_MISSING" else "warning",
                                   f"{name}: {problem[1]}", clip(rel)))
    if not alerts:
        gaps = True
        details.add(Detail("NO_RULES", "warning", "nessun allarme da controllare", clip(rules)))
    broken = _promtool(base, readable) if readable else []
    for detail in broken:
        details.add(detail)
    shown = details.result()
    if any(d.severity == "error" and d.code not in ("TOOL_ERROR", "TOOL_TIMEOUT") for d in shown):
        status = Status.FAIL
    elif any(d.severity == "error" for d in broken):
        status = Status.ERROR
    else:
        status = Status.NOT_RUN if gaps or broken else Status.PASS
    return status, cap_details(shown), {"files": len(files), "alerts": alerts,
                                               "ignored": ignored[:MAX_IGNORED]}


def _promtool(root: Path, files: list[str]) -> list[Detail]:
    command = tools.plain_command("promtool", config.load_project(root), root)
    for argv in tools.batches([*command, "check", "rules"], files, cwd=root):
        run = tools.run(argv, root, PROMTOOL_TIMEOUT_S)
        detail = pkgtools.broken(run, "promtool", None, PROMTOOL_TIMEOUT_S)
        if detail is not None:
            return [detail]
        if run.returncode:
            return [Detail("RULE_INVALID", "error", f"promtool: {pkgtools.tail(run) or 'nessun messaggio'}")]
    return []
