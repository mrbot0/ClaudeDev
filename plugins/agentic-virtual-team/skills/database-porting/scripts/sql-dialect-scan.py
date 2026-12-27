#!/usr/bin/env python3
"""sql-dialect-scan.py: costrutti del dialetto di partenza rimasti nei file .sql, con la conversione per PostgreSQL."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, sqldialect  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "sql-dialect-scan"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = sqldialect.scan(root, args.path, args.dialect, args.converted)
    summary = {"pass": "Nessun costrutto da convertire", "fail": f"{extra['errors']} rilievi da risolvere",
               "not_run": "SQL non letto, o non tutto"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary}, {extra['warnings']} da controllare ({extra['files']} file, "
                  f"{extra['statements']} istruzioni)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="sql-dialect-scan.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="cartella o file .sql")
    parser.add_argument("--dialect", required=True, choices=sqldialect.DIALECTS, help="dialetto di partenza")
    parser.add_argument("--converted", action="store_true", help="l'SQL è già convertito: si legge come PostgreSQL")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
