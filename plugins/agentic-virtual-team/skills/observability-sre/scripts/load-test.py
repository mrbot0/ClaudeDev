#!/usr/bin/env python3
"""load-test.py: test di carico con k6 in staging, confrontato con gli NFR. Mai in produzione."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import loadtest, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "load-test"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = loadtest.check(paths.project_root(args.root), args.script, args.env,
                                             args.thresholds)
    summary = {Status.PASS: f"NFR rispettati con {extra['requests']:g} richieste",
               Status.FAIL: "NFR non rispettati",
               Status.ERROR: "Test di carico non riuscito",
               Status.NOT_RUN: "NFR non verificati"}[status]
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="load-test.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--script", required=True, help="script di k6")
    parser.add_argument("--env", required=True, help="solo staging")
    parser.add_argument("--thresholds", required=True, help="file YAML delle soglie degli NFR")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
