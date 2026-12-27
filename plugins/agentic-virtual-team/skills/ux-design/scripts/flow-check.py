#!/usr/bin/env python3
"""flow-check.py: ogni requisito con interfaccia ha un flusso e ogni schermata citata esiste."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, uxflows  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "flow-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = uxflows.check(paths.project_root(args.root), args.requirements,
                                           args.flows)
    summary = {"pass": "Ogni requisito con interfaccia ha un flusso",
               "fail": "Flussi incompleti o non validi",
               "not_run": "Copertura non verificata per tutti i requisiti"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['flows_total']} flussi, "
                  f"{extra['screens_total']} schermate)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="flow-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--requirements", required=True, help="documento dei requisiti")
    parser.add_argument("--flows", required=True, help="documento dei flussi")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
