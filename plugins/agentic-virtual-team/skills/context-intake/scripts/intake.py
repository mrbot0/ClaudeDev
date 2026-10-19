#!/usr/bin/env python3
"""intake.py: liste di controllo e registro delle domande di contesto (skill context-intake)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import intake, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "intake"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "checklist":
        items = intake.checklist(args.type)
        if args.set:
            intake.set_type(root, args.type)
        suffix = "; tipo registrato" if args.set else ""
        return Result(TOOL, VERSION, Status.PASS,
                      f"{len(items)} voci per il tipo {args.type}{suffix}", [],
                      extra={"items": items})
    if args.command == "missing":
        items = intake.missing(root)
        return Result(TOOL, VERSION, Status.PASS, f"{len(items)} voci senza risposta", [],
                      extra={"items": items})
    if args.command == "asked":
        items = intake.asked(root, args.topic)
        return Result(TOOL, VERSION, Status.PASS, f"{len(items)} domande già fatte", [],
                      extra={"items": items})
    row = intake.record(root, args.question, args.answer, args.item, args.topic, args.agent)
    return Result(TOOL, VERSION, Status.PASS, "Risposta registrata", [], extra={"recorded": row})


def main() -> int:
    parser = argparse.ArgumentParser(prog="intake.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("checklist")
    p.add_argument("type")
    p.add_argument("--set", action="store_true")
    sub.add_parser("missing")
    p = sub.add_parser("asked")
    p.add_argument("--topic")
    p = sub.add_parser("record")
    p.add_argument("--question", required=True)
    p.add_argument("--answer", required=True)
    p.add_argument("--item")
    p.add_argument("--topic")
    p.add_argument("--agent")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
