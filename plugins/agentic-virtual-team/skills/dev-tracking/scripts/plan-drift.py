#!/usr/bin/env python3
"""plan-drift.py: file toccati contro file dichiarati dal task (skill dev-tracking)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import devtrack, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "plan-drift"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    extra, details = devtrack.drift(root, args.task, args.base, args.head)
    undeclared = len(extra["undeclared"])
    untouched = len(extra["untouched"])
    if any(d.severity == "error" for d in details):
        return Result(TOOL, VERSION, Status.FAIL,
                      f"{args.task}: scostamenti dal piano ({undeclared} non dichiarati, "
                      f"{untouched} non toccati)", details, extra=extra)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{args.task}: nessun file non dichiarato ({untouched} dichiarati non toccati)",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="plan-drift.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--task", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
