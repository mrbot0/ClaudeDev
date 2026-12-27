#!/usr/bin/env python3
"""ddl-compile.py: lo schema SQL si crea davvero, in SQLite in memoria o in PostgreSQL usa e getta."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import ddl, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "ddl-compile"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = ddl.check(root, args.schema, args.engine)
    if status == "pass":
        summary = ("Schema creato in PostgreSQL" if args.engine == "postgres" else
                   f"Schema creato in SQLite ({extra['objects']} oggetti): i tipi non sono verificati "
                   "per PostgreSQL")
    else:
        summary = {"fail": "Lo schema non si crea", "error": "Controllo interrotto",
                   "not_run": "Schema non controllato"}[status]
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="ddl-compile.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("schema", help="file SQL dello schema")
    parser.add_argument("--engine", choices=ddl.ENGINES, default="sqlite")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
