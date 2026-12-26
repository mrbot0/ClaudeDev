#!/usr/bin/env python3
"""approval.py: approvazioni e notifiche per l'utente (skill user-checkpoint)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import approvals, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "approval"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "create":
        apr = approvals.create(root, args.phase, args.kind, Path(args.file))
        return Result(TOOL, VERSION, Status.PASS, f"Creata {apr} ({args.kind}, fase {args.phase})",
                      [], extra={"id": apr})
    if args.command == "record":
        out = approvals.record(root, args.id, args.answer, args.notes)
        return Result(TOOL, VERSION, Status.PASS,
                      f"Risposta registrata per {args.id}: {args.answer}", [], extra=out)
    items = approvals.pending(root)
    return Result(TOOL, VERSION, Status.PASS, f"{len(items)} approvazioni in attesa", [],
                  extra={"pending": items})


def main() -> int:
    parser = argparse.ArgumentParser(prog="approval.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create")
    p.add_argument("--phase", required=True)
    p.add_argument("--kind", required=True, choices=sorted(approvals.APPROVAL_KINDS))
    p.add_argument("--file", required=True)
    p = sub.add_parser("record")
    p.add_argument("--id", required=True)
    p.add_argument("--answer", required=True)
    p.add_argument("--notes")
    sub.add_parser("pending")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
