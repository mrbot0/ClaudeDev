#!/usr/bin/env python3
"""acceptance-report.py: verdetto di accettazione e requisiti scoperti dalla matrice."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import acceptance, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "acceptance-report"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = acceptance.report(root, args.matrix, args.requirements, args.tests,
                                               args.results)
    summary = (f"{extra['covered']} requisiti su {extra['requirements']} coperti, "
               f"{extra['gaps_total']} da completare")
    if status == "not_run":
        summary += ": dati mancanti, accettazione non verificata"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="acceptance-report.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--matrix", required=True)
    parser.add_argument("--requirements", default=acceptance.DEFAULT_REQUIREMENTS,
                        help="documento dei requisiti (predefinito: quello del progetto)")
    parser.add_argument("--tests", help="cartella dei test, la stessa data a trace-tests.py")
    parser.add_argument("--results", nargs="+", help="gli stessi file JUnit XML")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
