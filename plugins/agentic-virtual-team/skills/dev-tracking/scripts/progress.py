#!/usr/bin/env python3
"""progress.py: avanzamento dei task e vista "in lavorazione" (skill dev-tracking)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import agents, ledger, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "progress"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    cmd = args.command
    if cmd == "start":
        agents.require_agent(args.agent)
        line = ledger.start(root, args.task, args.agent, args.model, args.files,
                            args.selection, base=args.base)
        return Result(TOOL, VERSION, Status.PASS, f"Task {args.task} avviato", [],
                      extra={"line": line})
    if cmd == "step-done":
        line = ledger.step_done(root, args.task, args.step, args.note)
        return Result(TOOL, VERSION, Status.PASS,
                      f"Passo {args.step} di {args.task} completato", [],
                      extra={"line": line})
    if cmd == "finish":
        line = ledger.finish(root, args.task, args.status, args.commits, args.tests)
        return Result(TOOL, VERSION, Status.PASS,
                      f"Task {args.task} concluso ({args.status})", [],
                      extra={"line": line})
    active, details = ledger.now_view(root)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{len(active)} task in lavorazione, {len(details)} fermi", details,
                  extra={"active": active})


def main() -> int:
    parser = argparse.ArgumentParser(prog="progress.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("start")
    p.add_argument("--task", required=True)
    p.add_argument("--agent", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--files", nargs="+", required=True)
    p.add_argument("--selection")
    p.add_argument("--base")
    p = sub.add_parser("step-done")
    p.add_argument("--task", required=True)
    p.add_argument("--step", required=True)
    p.add_argument("--note", required=True)
    p = sub.add_parser("finish")
    p.add_argument("--task", required=True)
    p.add_argument("--status", required=True)
    p.add_argument("--commits")
    p.add_argument("--tests")
    sub.add_parser("now")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
