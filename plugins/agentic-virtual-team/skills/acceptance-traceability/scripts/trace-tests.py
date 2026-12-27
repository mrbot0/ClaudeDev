#!/usr/bin/env python3
"""trace-tests.py: collega i requisiti ai test che li citano e ai loro esiti JUnit."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import acceptance, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "trace-tests"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = acceptance.trace(root, args.requirements, args.tests,
                                              args.results or [])
    extra.pop("rows")  # le stesse righe sono in matrix_md
    summary = f"{extra['covered']} requisiti su {extra['requirements']} coperti da un test verde"
    if status == "not_run":
        summary += ": dati mancanti, copertura non verificata"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="trace-tests.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--requirements", required=True)
    parser.add_argument("--tests", required=True, help="cartella dei test")
    parser.add_argument("--results", nargs="+", help="uno o più file JUnit XML")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
