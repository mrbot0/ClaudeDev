#!/usr/bin/env python3
"""scheduler.py: coda, priorità, dipendenze e limiti degli agenti (skill team-scheduler)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, scheduler  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "scheduler"
VERSION = "1.0.0"


def _signals(path: str | None) -> dict | None:
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AvtError("ARGS_INVALID", f"File dei segnali illeggibile: {path} ({exc})") from exc
    if not isinstance(data, dict):
        raise AvtError("ARGS_INVALID", "Il file dei segnali deve contenere un oggetto JSON.")
    return data


def handler(args) -> Result:
    root = paths.project_root(args.root)
    cmd = args.command
    if cmd == "enqueue":
        deps = [d.strip() for d in (args.depends_on or "").split(",") if d.strip()]
        item = scheduler.enqueue(root, args.agent, args.task, args.task_type, args.priority,
                                 deps, args.reason or "", _signals(args.signals))
        return Result(TOOL, VERSION, Status.PASS,
                      f"{args.agent} in coda per {args.task} (priorità {args.priority})",
                      [], extra={"item": item})
    if cmd == "next":
        info = scheduler.halt_info(root)
        if info is not None:
            msg = f"Flusso fermo{scheduler.halt_reason(info)}"
            return Result(TOOL, VERSION, Status.PASS,
                          "Nessun agente da avviare: flusso fermo",
                          [Detail("FLOW_HALTED", "warning", msg)], extra={"batch": []})
        batch, skipped = scheduler.next_batch_report(root, args.max)
        details = [Detail(s["code"], "warning",
                          f"{s['agent']} su {s['task']} scartato: {s['message']}", s["task"])
                   for s in skipped]
        return Result(TOOL, VERSION, Status.PASS, f"{len(batch)} agenti da avviare ora",
                      details, extra={"batch": batch})
    if cmd == "start":
        out = scheduler.start(root, args.agent, args.task, args.model, args.selection)
        return Result(TOOL, VERSION, Status.PASS,
                      f"{args.agent} avviato su {args.task} con {out['model']}", [],
                      extra=out)
    if cmd == "cancel":
        blocked = scheduler.cancel(root, args.agent, args.task, args.reason)
        details = [Detail("DEPENDENTS_BLOCKED", "warning",
                          f"{t} dipende da {args.task}, annullato: non potrà partire.", t)
                   for t in blocked]
        return Result(TOOL, VERSION, Status.PASS,
                      f"{args.agent} su {args.task} annullato; {len(blocked)} task bloccati",
                      details, extra={"blocked_dependents": blocked})
    if cmd == "done":
        unblocked = scheduler.done(root, args.agent, args.task, args.status)
        return Result(TOOL, VERSION, Status.PASS,
                      f"{args.agent} ha chiuso {args.task} ({args.status}); "
                      f"{len(unblocked)} task sbloccati", [],
                      extra={"unblocked": unblocked})
    view = scheduler.status_view(root)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{len(view['active'])} attivi, {len(view['queue'])} in coda, "
                  f"{view['free_slots']} posti liberi", [], extra=view)


def _priority(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"priorità non valida: {value!r}") from None
    if not 1 <= n <= 4:
        raise argparse.ArgumentTypeError("la priorità deve essere tra 1 e 4")
    return n


def main() -> int:
    parser = argparse.ArgumentParser(prog="scheduler.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("enqueue")
    p.add_argument("--agent", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--task-type", required=True)
    p.add_argument("--priority", type=_priority, required=True)
    p.add_argument("--depends-on")
    p.add_argument("--reason")
    p.add_argument("--signals")
    p = sub.add_parser("next")
    p.add_argument("--max", type=int)
    p = sub.add_parser("start")
    p.add_argument("--agent", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--model")
    p.add_argument("--selection")
    p = sub.add_parser("cancel")
    p.add_argument("--agent", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--reason", required=True)
    p = sub.add_parser("done")
    p.add_argument("--agent", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--status", required=True)
    sub.add_parser("status")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
