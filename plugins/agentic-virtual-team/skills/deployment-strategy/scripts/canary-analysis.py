#!/usr/bin/env python3
"""canary-analysis.py: errori e latenza del canary rispetto alla versione precedente, finestra per finestra."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import canary, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "canary-analysis"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = canary.analyse(paths.project_root(args.root), args.baseline, args.canary,
                                             args.env)
    summary = {"pass": "Canary entro le soglie", "fail": "Canary oltre le soglie: torna indietro",
               "not_run": "Canary non valutabile: non proseguire"}[status]
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="canary-analysis.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--baseline", required=True, help="misure JSON della versione precedente")
    parser.add_argument("--canary", required=True, help="misure JSON della versione nuova")
    parser.add_argument("--env", help="ambiente di produzione: serve solo con più rilasci in corso")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
