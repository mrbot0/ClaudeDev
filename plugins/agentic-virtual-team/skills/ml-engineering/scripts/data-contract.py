#!/usr/bin/env python3
"""data-contract.py: controlla un CSV contro il suo contratto (tipi, vuoti, unicità, limiti, valori ammessi)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import datacontract, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "data-contract"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = datacontract.check(root, args.data, args.contract)
    summary = {"pass": "I dati rispettano il contratto", "fail": "I dati violano il contratto",
               "not_run": "Contratto non verificato"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['rows']} righe, {extra['columns']} colonne)", details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="data-contract.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--data", required=True, help="file CSV con intestazione")
    parser.add_argument("--contract", required=True, help="file YAML del contratto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
