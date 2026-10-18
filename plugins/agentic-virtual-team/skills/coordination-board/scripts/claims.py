#!/usr/bin/env python3
"""claims.py: prenotazioni dei file (skill coordination-board)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from cvt import claims, paths  # noqa: E402
from cvt.result import Result, Status, run_cli  # noqa: E402

TOOL = "claims"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    cmd = args.command
    if cmd == "claim":
        done = claims.claim(root, args.files, args.task, args.agent)
        return Result(TOOL, VERSION, Status.PASS,
                      f"{len(done)} file prenotati per {args.task}", [],
                      extra={"files": done})
    if cmd == "release":
        done = claims.release(root, args.task, args.agent, args.files)
        return Result(TOOL, VERSION, Status.PASS,
                      f"{len(done)} file rilasciati per {args.task}", [],
                      extra={"files": done})
    if cmd == "who-owns":
        owner = claims.who_owns(root, args.file)
        summary = "File libero" if owner is None else "File prenotato"
        return Result(TOOL, VERSION, Status.PASS, summary, [], extra={"owner": owner})
    details = claims.sync_check(root, args.agent, args.context_version)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Controllo di sincronizzazione: {len(details)} avvisi", details)


def main() -> int:
    parser = argparse.ArgumentParser(prog="claims.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("claim")
    p.add_argument("--files", nargs="+", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--agent", required=True)
    p = sub.add_parser("release")
    p.add_argument("--task", required=True)
    p.add_argument("--agent", required=True)
    p.add_argument("--files", nargs="+")
    p = sub.add_parser("who-owns")
    p.add_argument("--file", required=True)
    p = sub.add_parser("sync-check")
    p.add_argument("--agent", required=True)
    p.add_argument("--context-version", type=int, required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
