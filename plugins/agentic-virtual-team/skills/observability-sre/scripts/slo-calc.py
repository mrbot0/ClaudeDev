#!/usr/bin/env python3
"""slo-calc.py: budget di errore degli SLO da un file di misure."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, slo  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "slo-calc"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = slo.calculate(paths.project_root(args.root), args.slo, args.metrics)
    summary = {Status.PASS: f"Budget disponibile per {len(extra['slos'])} SLO",
               Status.FAIL: "Budget di errore esaurito",
               Status.ERROR: "Calcolo non riuscito",
               Status.NOT_RUN: "Budget non calcolabile per tutti gli SLO"}[status]
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="slo-calc.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--slo", required=True, help="file YAML degli SLO")
    parser.add_argument("--metrics", required=True, help="file JSON delle misure")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
