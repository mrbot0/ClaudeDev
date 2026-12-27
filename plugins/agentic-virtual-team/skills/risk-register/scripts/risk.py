#!/usr/bin/env python3
"""risk.py: punteggio, rischi sopra la soglia e revisioni scadute del registro dei rischi."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, risks  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "risk"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "score":
        status, details, extra = risks.score(root, args.id, args.save)
        summary = (f"{args.id}: punteggio non calcolato" if extra["score"] is None
                   else f"{args.id}: punteggio {extra['score']} su 25")
    elif args.command == "top":
        if args.min_score is not None and not 1 <= args.min_score <= 25:
            raise AvtError("ARGS_INVALID", "--min-score: un intero da 1 a 25")
        status, details, extra = risks.top(root, args.min_score)
        summary = (f"{len(extra['risks'])} rischi da {extra['min_score']} in su, "
                   f"{extra['total']} aperti")
    else:
        status, details, extra = risks.stale(root)
        summary = f"{len(extra['overdue'])} revisioni scadute, {extra['total']} rischi aperti"
    if status == "fail":
        summary += "; ci sono errori da correggere"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="risk.py", description=__doc__)
    parser.add_argument("--root")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("score", help="punteggio di un rischio")
    one.add_argument("--id", required=True)
    one.add_argument("--save", action="store_true", help="scrive il punteggio nella voce")
    high = commands.add_parser("top", help="rischi sopra la soglia")
    high.add_argument("--min-score", type=int, help="di norma `risk.escalation_score`")
    commands.add_parser("stale", help="rischi con la revisione scaduta")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
