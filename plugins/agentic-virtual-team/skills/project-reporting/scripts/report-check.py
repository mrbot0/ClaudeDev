#!/usr/bin/env python3
"""report-check.py: titoli, campi e lunghezza dei messaggi per l'utente (skill project-reporting)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, reporting  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "report-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    path = Path(args.message)
    if not path.is_absolute():
        path = root / path
    details = reporting.check(path, args.kind)
    if details:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"Messaggio non valido: {len(details)} problemi", details)
    return Result(TOOL, VERSION, Status.PASS, "Messaggio valido", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="report-check.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="controlla un messaggio")
    p.add_argument("message")
    p.add_argument("--kind", required=True, choices=sorted(reporting.REQUIRED_HEADINGS))
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
