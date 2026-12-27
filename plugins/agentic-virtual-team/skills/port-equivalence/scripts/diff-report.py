#!/usr/bin/env python3
"""diff-report.py: giudica i risultati di diff-harness.py con le classificazioni delle differenze."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import equivalence, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "diff-report"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = equivalence.report(root, args.results, args.classification)
    summary = {"pass": "Nessuna differenza aperta",
               "fail": "Differenze aperte, bug nel nuovo o approvazioni mancanti",
               "not_run": "Equivalenza non dimostrata"}[status]
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="diff-report.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--results", required=True, help="file scritto da diff-harness.py")
    parser.add_argument("--classification", help="file YAML con la classe di ogni differenza")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
