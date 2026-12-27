#!/usr/bin/env python3
"""schema-diff.py: schema di partenza e di destinazione, secondo una mappa dei tipi dichiarata."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, schemadiff  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "schema-diff"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = schemadiff.check(root, args.source, args.target, args.type_map)
    summary = {"pass": "Schema coerente con la mappa dei tipi", "fail": f"{extra['errors']} differenze o errori",
               "not_run": f"{extra['not_read']} punti non letti: il confronto non è completo"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['tables']} tabelle, {extra['columns']} colonne "
                  "confrontate)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="schema-diff.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--source", required=True, help="file .sql dello schema di partenza")
    parser.add_argument("--target", required=True, help="file .sql dello schema di destinazione")
    parser.add_argument("--type-map", required=True, help="file YAML con source, target e types")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
