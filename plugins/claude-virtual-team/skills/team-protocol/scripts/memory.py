#!/usr/bin/env python3
"""memory.py: comandi della memoria di squadra (skill team-protocol)."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

import yaml  # noqa: E402

from cvt import agents, clock, entries, ids, paths  # noqa: E402
from cvt.errors import CvtError  # noqa: E402
from cvt.locking import atomic_write_text  # noqa: E402
from cvt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "memory"
VERSION = "1.0.0"
AGENT_STATUSES = ("DONE", "DONE_WITH_CONCERNS", "NEEDS_CONTEXT", "BLOCKED")
# Tipi proponibili (R17): finding, approval e board hanno strumenti dedicati.
PROPOSE_PREFIX = {
    "decision": "DEC", "ruling": "RUL", "lesson": "LES", "risk": "RSK", "knowledge": "KNW",
}
PROPOSE_AREA = {
    "decision": "decisioni", "ruling": "decisioni", "lesson": "lezioni",
    "risk": "rischi", "knowledge": "conoscenza",
}


def _plain(value):
    if isinstance(value, datetime):
        return clock.iso(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _load_yaml_map(file: str) -> tuple[dict, str]:
    """Voce da file: frontmatter `.md` (con corpo) oppure YAML semplice (corpo vuoto)."""
    path = Path(file)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CvtError("SCHEMA_INVALID", f"File illeggibile: {file} ({exc})") from None
    if text.startswith("\ufeff"):
        text = text[1:]
    if text.startswith("---"):
        meta, body = entries.read_entry(path)
        return meta, body
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise CvtError("SCHEMA_INVALID", f"File YAML illeggibile: {file} ({exc})") from None
    if not isinstance(data, dict):
        raise CvtError("SCHEMA_INVALID", f"Il file YAML deve contenere una mappa: {file}")
    return data, ""


def _fail(summary: str, details: list[Detail]) -> Result:
    return Result(TOOL, VERSION, Status.FAIL, summary, details)


def _to_dt(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise CvtError("SCHEMA_INVALID", f"data/ora senza fuso orario: {value}")
        return value
    return clock.parse_iso(str(value))


def _scan(directory: Path):
    """Voci leggibili di una cartella e avvisi per quelle illeggibili."""
    found, warnings = [], []
    if directory.is_dir():
        for f in sorted(directory.glob("*.md")):
            if f.name.startswith("_"):
                continue
            try:
                meta, _ = entries.read_entry(f)
            except CvtError as exc:
                warnings.append(Detail(exc.code, "warning", exc.message, str(f)))
                continue
            found.append((f, meta))
    return found, warnings


def _write_new(root, meta, area, prefix, general=False, body="") -> Result:
    """Valida con ID segnaposto, poi assegna l'ID reale e scrive."""
    check = dict(meta, id=f"{prefix}-0000")
    problems = entries.validate_entry(check, root)
    if problems:
        return _fail("Voce non valida: nulla scritto", problems)
    entry_id = ids.next_id(prefix, root)
    meta = dict(meta, id=entry_id)
    target = paths.area_path(root, area, general=general, create=True) / f"{entry_id}.md"
    entries.write_entry(target, meta, body)
    return Result(TOOL, VERSION, Status.PASS, f"Voce {entry_id} scritta", [],
                  extra={"id": entry_id, "path": str(target)})


def _prepare(data: dict, level: str) -> dict:
    meta = dict(data)
    meta.setdefault("schema_version", 1)
    meta.setdefault("level", level)
    meta.setdefault("created", clock.iso(clock.now()))
    return meta


def cmd_next_id(args, root):
    entry_id = ids.next_id(args.prefix, root)
    return Result(TOOL, VERSION, Status.PASS, f"Assegnato {entry_id}", [],
                  extra={"id": entry_id})


def cmd_decision_add(args, root):
    data, body = _load_yaml_map(args.file)
    meta = _prepare(data, "project")
    meta["type"] = args.type
    prefix = "DEC" if args.type == "decision" else "RUL"
    return _write_new(root, meta, "decisioni", prefix, body=body)


def cmd_propose(args, root):
    if args.area not in paths.AREAS:
        raise CvtError("AREA_UNKNOWN", f"Area sconosciuta: {args.area}")
    data, body = _load_yaml_map(args.file)
    etype = data.get("type")
    if not isinstance(etype, str) or etype not in PROPOSE_PREFIX:
        raise CvtError("SCHEMA_INVALID", f"tipo non proponibile: {etype!r}")
    if args.area != PROPOSE_AREA[etype]:
        raise CvtError("AREA_UNKNOWN",
                       f"Area '{args.area}' non ammessa per il tipo {etype}: "
                       f"usare '{PROPOSE_AREA[etype]}'", status="fail")
    general = etype == "knowledge"
    meta = _prepare(data, "general" if general else "project")
    meta["status"] = "proposed"
    return _write_new(root, meta, args.area, PROPOSE_PREFIX[etype], general=general,
                      body=body)


def cmd_validate(args, root):
    meta, _ = entries.read_entry(Path(args.file))
    problems = entries.validate_entry(meta, root)
    if problems:
        return _fail("Voce non valida", problems)
    return Result(TOOL, VERSION, Status.PASS, "Voce valida")


def cmd_status_report(args, root):
    try:
        data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CvtError("STATUS_INVALID", f"Contratto di stato illeggibile: {exc}") from None
    if not isinstance(data, dict):
        raise CvtError("STATUS_INVALID", "Il contratto di stato deve essere un oggetto JSON")
    problems = []
    for key in ("agent", "task", "status", "summary", "report_path"):
        v = data.get(key)
        if not isinstance(v, str) or not v.strip():
            problems.append(Detail("STATUS_INVALID", "error",
                                   f"Chiave '{key}' mancante o vuota", key))
    st = data.get("status")
    if isinstance(st, str) and st.strip() and st not in AGENT_STATUSES:
        problems.append(Detail("STATUS_INVALID", "error",
                               f"status non ammesso {st!r}; attesi: {list(AGENT_STATUSES)}",
                               "status"))
    if problems:
        return _fail("Contratto di stato non valido", problems)
    if st in ("DONE", "DONE_WITH_CONCERNS"):
        rp = Path(data["report_path"])
        if not rp.is_absolute():
            rp = root / rp
        if not rp.is_file():
            return _fail("Report mancante", [Detail(
                "REPORT_MISSING", "error",
                f"Il file del report non esiste: {data['report_path']}", "report_path")])
    return Result(TOOL, VERSION, Status.PASS, "Contratto di stato valido")


def cmd_board_read(args, root):
    agents.require_agent(args.agent)
    since = clock.parse_iso(args.since) if args.since else None
    found, warnings = _scan(paths.area_path(root, "bacheca"))
    items = []
    for f, meta in found:
        if meta.get("type") != "board" or meta.get("to") not in (None, args.agent):
            continue
        try:
            created = _to_dt(meta.get("created"))
        except CvtError as exc:
            warnings.append(Detail(exc.code, "warning", exc.message, str(f)))
            continue
        if since is not None and created <= since:
            continue
        items.append((created, _plain(meta)))
    items.sort(key=lambda p: p[0])
    return Result(TOOL, VERSION, Status.PASS, f"{len(items)} voci in bacheca", warnings,
                  extra={"items": [m for _, m in items]})


def cmd_lessons(args, root):
    agents.require_agent(args.agent)
    techs = {t.strip() for t in (args.tech or "").split(",") if t.strip()}
    found, warnings = _scan(paths.area_path(root, "lezioni"))
    gen, gen_warn = _scan(paths.area_path(root, "lezioni", general=True))
    items = []
    for _, meta in found + gen:
        if meta.get("type") != "lesson" or meta.get("status") != "active":
            continue
        ag, tags = meta.get("agents") or [], meta.get("tags") or []
        if args.agent in ag or techs & set(tags):
            items.append(_plain(meta))
    items.sort(key=lambda m: m.get("confidence") or 0, reverse=True)
    return Result(TOOL, VERSION, Status.PASS, f"{len(items)} lezioni", warnings + gen_warn,
                  extra={"items": items})


def _subject(meta: dict) -> str:
    for key in ("subject", "title"):
        if meta.get(key):
            return str(meta[key])
    for key in ("decision", "ruling", "text"):
        if meta.get(key):
            return str(meta[key])[:60]
    return ""


def cmd_reindex(args, root):
    if args.area not in paths.AREAS:
        raise CvtError("AREA_UNKNOWN", f"Area sconosciuta: {args.area}")
    directory = paths.area_path(root, args.area, create=True)
    found, warnings = _scan(directory)
    rows = ["| ID | tipo | stato | data | oggetto |", "|---|---|---|---|---|"]
    for f, meta in found:
        cells = [meta.get("id") or f.stem, meta.get("type"), meta.get("status"),
                 _plain(meta.get("created")), _subject(meta)]
        text = [str(c if c is not None else "").replace("|", "\\|").replace("\n", " ")
                for c in cells]
        rows.append("| " + " | ".join(text) + " |")
    atomic_write_text(directory / "_indice.md", "\n".join(rows) + "\n")
    return Result(TOOL, VERSION, Status.PASS, f"Indice di '{args.area}': {len(found)} voci",
                  warnings, extra={"count": len(found)})


def cmd_read_slice(args, root):
    agents.require_agent(args.agent)
    found, warnings = _scan(paths.area_path(root, "pacchetti"))
    packs = [(f, m) for f, m in found
             if f.name.startswith("CTX-") and isinstance(m.get("version"), int)]
    if not packs:
        msg = "Nessun pacchetto di contesto disponibile"
        if warnings:
            msg += "; pacchetti illeggibili: " + ", ".join(
                Path(w.where).name for w in warnings if w.where)
        raise CvtError("CONTEXT_MISSING", msg, status="not_run")
    f, meta = max(packs, key=lambda p: p[1]["version"])
    return Result(TOOL, VERSION, Status.PASS, f"Pacchetto di contesto v{meta['version']}", warnings,
                  extra={"path": str(f), "context_version": meta["version"]})


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="memory.py", description="Memoria di squadra")
    p.add_argument("--root", default=None, help="radice del progetto")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("next-id")
    s.add_argument("prefix")
    s = sub.add_parser("decision-add")
    s.add_argument("--type", required=True, choices=["decision", "ruling"])
    s.add_argument("--file", required=True)
    s = sub.add_parser("propose")
    s.add_argument("--area", required=True)
    s.add_argument("--file", required=True)
    s = sub.add_parser("validate")
    s.add_argument("file")
    s = sub.add_parser("status-report")
    s.add_argument("--file", required=True)
    s = sub.add_parser("board-read")
    s.add_argument("--agent", required=True)
    s.add_argument("--since")
    s = sub.add_parser("lessons")
    s.add_argument("--agent", required=True)
    s.add_argument("--tech")
    s = sub.add_parser("reindex")
    s.add_argument("--area", required=True)
    s = sub.add_parser("read-slice")
    s.add_argument("--agent", required=True)
    s.add_argument("--task")
    return p


HANDLERS = {
    "next-id": cmd_next_id, "decision-add": cmd_decision_add, "propose": cmd_propose,
    "validate": cmd_validate, "status-report": cmd_status_report,
    "board-read": cmd_board_read, "lessons": cmd_lessons, "reindex": cmd_reindex,
    "read-slice": cmd_read_slice,
}


def handle(args) -> Result:
    root = paths.project_root(args.root)
    return HANDLERS[args.command](args, root)


if __name__ == "__main__":
    sys.exit(run_cli(TOOL, VERSION, build_parser(), handle))
