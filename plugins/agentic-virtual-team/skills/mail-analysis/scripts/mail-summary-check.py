#!/usr/bin/env python3
"""mail-summary-check.py: prove dei punti e struttura del riepilogo della posta (skill mail-analysis)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import mailsummary, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "mail-summary-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, extra, details = mailsummary.check(paths.project_root(args.root), args.summary)
    summary = (f"Riepilogo in regola: {extra['points']} punti in {extra['threads']} thread"
               if status == "pass" else f"{extra['problems']} problemi nel riepilogo")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mail-summary-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("summary", help="riepilogo.md dentro la cartella dell'archivio")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
