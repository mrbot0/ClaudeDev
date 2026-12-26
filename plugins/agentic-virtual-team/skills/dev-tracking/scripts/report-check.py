#!/usr/bin/env python3
"""report-check.py: sezioni, stato e scostamenti del report di un task (skill dev-tracking)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import devtrack, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "report-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    details = devtrack.check_report(root, Path(args.file))
    errors = sum(1 for d in details if d.severity == "error")
    if any(d.code == "DRIFT_CHECK_FAILED" for d in details):
        return Result(TOOL, VERSION, Status.ERROR,
                      f"Controllo degli scostamenti non riuscito ({errors} problemi)", details)
    if errors:
        return Result(TOOL, VERSION, Status.FAIL, f"Report non valido: {errors} problemi",
                      details)
    return Result(TOOL, VERSION, Status.PASS, "Report valido", details)


def main() -> int:
    parser = argparse.ArgumentParser(prog="report-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("file")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
