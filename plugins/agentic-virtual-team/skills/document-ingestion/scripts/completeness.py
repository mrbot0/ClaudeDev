#!/usr/bin/env python3
"""completeness.py: pagine, fogli o slide estratti e da leggere con OCR o visione (skill document-ingestion)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import completeness, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "completeness"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    stats, details = completeness.check(root, args.source)
    if details:
        return Result(TOOL, VERSION, Status.FAIL, f"{args.source} incompleta: {details[0].message}",
                      details, extra=stats)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{args.source} completa: {stats['pages_extracted']} unità su {stats['pages_total']}",
                  details, extra=stats)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="completeness.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--source", required=True)
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
