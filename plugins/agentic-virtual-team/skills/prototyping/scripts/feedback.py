#!/usr/bin/env python3
"""feedback.py: commenti dell'utente sul prototipo, per requisito."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, prototype  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "feedback"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "add":
        entry = prototype.add_feedback(root, args.req, args.text, args.requirements)
        return Result(TOOL, VERSION, Status.PASS, f"Commento registrato per {args.req}",
                      extra={"entry": entry, "path": prototype.FEEDBACK})
    extra = prototype.list_feedback(root, args.req, args.requirements)
    return Result(TOOL, VERSION, Status.PASS, f"{extra['total']} commenti su "
                  f"{len(extra['requirements'])} requisiti", extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="feedback.py", description=__doc__)
    parser.add_argument("--root")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="registra un commento")
    add.add_argument("--req", required=True, help="ID del requisito, REQ-nnnn o NFR-nnnn")
    add.add_argument("--text", required=True, help="parole dell'utente")
    show = commands.add_parser("list", help="elenca i commenti")
    show.add_argument("--req", help="solo quelli di un requisito")
    for command in (add, show):
        command.add_argument("--requirements", default=prototype.REQUIREMENTS,
                             help="documento dei requisiti")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
