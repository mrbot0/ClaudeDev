#!/usr/bin/env python3
"""input-capture.py: da una registrazione JSONL a un file per caso, senza segreti né dati personali."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import inputcapture, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "input-capture"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = inputcapture.capture(root, args.source, args.out)
    summary = {"pass": f"Scritti {extra['cases']} casi da {extra['records']} registrazioni",
               "fail": "Restano segreti o dati personali: nessun caso scritto",
               "not_run": "Nessun caso da scrivere"}[status]
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="input-capture.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--source", required=True, help='file JSONL, una riga {"input": ...} per caso')
    parser.add_argument("--out", required=True, help="cartella nuova o vuota in cui scrivere i casi")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
