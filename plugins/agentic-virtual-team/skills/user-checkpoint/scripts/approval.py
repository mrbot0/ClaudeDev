#!/usr/bin/env python3
"""approval.py: approvazioni e notifiche per l'utente (skill user-checkpoint)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import approvals, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "approval"
VERSION = "1.3.0"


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
    if args.command == "check":
        line = args.line.strip()
        if not line or "\n" in line:
            raise AvtError("ARGS_INVALID", "--line: serve una sola riga non vuota")
        if approvals.missing_lines(root, args.id, [line], ("action",)):
            raise AvtError("APPROVAL_MISMATCH", f"{args.id} non autorizza questa azione: la domanda "
                           f"non contiene, da sola su una riga, `{clip(line)}`", status="fail")
        spent = approvals.used(root, args.id)
        if spent is not None:
            raise AvtError("APPROVAL_STALE", f"{args.id} è già servita: {clip(spent)}", status="fail")
        approvals.check_window(line)
        if args.once:
            approvals.mark_used(root, args.id, line)
        return Result(TOOL, VERSION, Status.PASS, f"{args.id} autorizza questa azione"
                      + (", una volta sola: il sì ora è usato" if args.once else ""), [])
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
    p = sub.add_parser("check")
    p.add_argument("--id", required=True)
    p.add_argument("--line", required=True)
    p.add_argument("--once", action="store_true", help="segna il sì come usato: da lanciare subito prima dell'azione")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
