#!/usr/bin/env python3
"""dast-triage.py: rapporto JSON di ZAP in rilievi pronti per findings.py add."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import dast, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "dast-triage"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = dast.triage(root, args.report, args.task, args.wave)
    summary = f"{extra['findings_total']} rilievi da {extra['alerts_total']} avvisi di ZAP"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="dast-triage.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--report", required=True, help="rapporto JSON di ZAP")
    parser.add_argument("--task", help="Wnn-Tnn da scrivere nei rilievi")
    parser.add_argument("--wave", help="Wnn da scrivere nei rilievi")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
