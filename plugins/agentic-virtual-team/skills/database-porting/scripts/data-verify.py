#!/usr/bin/env python3
"""data-verify.py: gli stessi dati in due file SQLite o in due cartelle di esportazioni CSV. Non si collega a database."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import dataverify, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "data-verify"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = dataverify.verify(root, args.source, args.target, args.tables, args.sample, args.null,
                                               args.key)
    rows = sum(item["source_rows"] for item in extra["tables"])
    summary = {"pass": "Dati uguali", "fail": f"{extra['errors']} differenze o errori",
               "not_run": "Dati non confrontati, o non tutti"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({len(extra['tables'])} tabelle, {rows} righe di partenza)",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="data-verify.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--source", required=True, help="file SQLite, o cartella con un <tabella>.csv per tabella")
    parser.add_argument("--target", required=True, help="come --source, per la destinazione")
    parser.add_argument("--tables", required=True, help="tabelle da confrontare, separate da virgole")
    parser.add_argument("--key", action="append", default=[], metavar="TABELLA=COLONNE",
                        help="chiave di una tabella, ripetibile; con SQLite vale la chiave primaria")
    parser.add_argument("--sample", type=int, default=20, help="righe diverse da mostrare per tabella (0-1000)")
    parser.add_argument("--null", help="testo che nei CSV vuol dire NULL, per esempio \\N")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
