#!/usr/bin/env python3
"""mem-budget.py: memoria usata da un firmware rispetto al limite, dalla mappa di GNU ld."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import membudget, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "mem-budget"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = membudget.check(root, args.map, args.limit, args.reserve)
    summary = {"pass": "Memoria entro i limiti", "fail": "Memoria oltre il limite",
               "not_run": "Memoria non controllata, o non tutta"}[status]
    used = ", ".join(f"{r['name']} {r['used'] + r['reserved']}/{r['limit'] or '?'}" for r in extra["regions"][:8])
    return Result(TOOL, VERSION, Status(status), f"{summary}{f' ({used} byte)' if used else ''}", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mem-budget.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--map", required=True, help="file .map di GNU ld (-Wl,-Map=...)")
    parser.add_argument("--limit", action="append", default=[], metavar="REGIONE=N",
                        help="byte, con K o M, o percentuale della regione; predefinito: tutta la regione")
    parser.add_argument("--reserve", action="append", default=[], metavar="REGIONE=BYTE",
                        help="stack e heap, che la mappa non contiene")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
