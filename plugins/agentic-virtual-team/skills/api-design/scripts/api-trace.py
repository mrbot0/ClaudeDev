#!/usr/bin/env python3
"""api-trace.py: collega le operazioni del contratto ai requisiti (skill api-design)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import openapi, paths, requirements  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "api-trace"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    doc = openapi.load(root, args.contract)
    reqs = requirements.load(root, args.requirements)
    endpoints, details, totals = openapi.trace_full(doc, reqs)
    extra = {"endpoints": endpoints, "endpoints_total": totals["operations"]}
    if totals["errors"]:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"{totals['errors']} problemi di tracciabilita", details, extra=extra)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{totals['operations']} operazioni collegate ai requisiti", details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="api-trace.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--contract", required=True)
    parser.add_argument("--requirements", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
