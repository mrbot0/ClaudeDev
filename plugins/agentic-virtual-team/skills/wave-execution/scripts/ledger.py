#!/usr/bin/env python3
"""ledger.py: registro delle wave (skill wave-execution)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from cvt import ledger, paths  # noqa: E402
from cvt.errors import CvtError  # noqa: E402
from cvt.result import Result, Status, run_cli  # noqa: E402

TOOL = "ledger"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "append":
        for item in args.field:
            if "=" not in item:
                raise CvtError("ARGS_INVALID", f"--field richiede k=v: {item!r}")
        line = ledger.append(root, args.task, args.event, list(args.field))
        return Result(TOOL, VERSION, Status.PASS,
                      f"Evento {args.event} registrato per {args.task}", [],
                      extra={"line": line})
    state = ledger.resume(root, args.wave)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Ripresa {args.wave}: {len(state['completed'])} task completati", [],
                  extra=state)


def main() -> int:
    parser = argparse.ArgumentParser(prog="ledger.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("append")
    p.add_argument("--task", required=True)
    p.add_argument("--event", required=True)
    p.add_argument("--field", action="append", default=[])
    p = sub.add_parser("resume")
    p.add_argument("--wave", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
