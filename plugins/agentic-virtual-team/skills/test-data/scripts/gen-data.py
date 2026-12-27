#!/usr/bin/env python3
"""gen-data.py: dati di test sintetici da uno schema; stesso schema, seme e versione, stessi byte."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import gendata, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "gen-data"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = gendata.generate(root, args.schema, args.seed, args.rows,
                                              args.edge_cases, args.out)
    summary = (f"{extra['rows']} righe generate con seme {args.seed}, più {extra['edge_rows']} di casi "
               "limite" if status == "pass" else "Schema non utilizzabile: nessun dato generato")
    return Result(TOOL, gendata.VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="gen-data.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--schema", required=True,
                        help="JSON Schema, oppure contratto#/components/schemas/Nome")
    parser.add_argument("--seed", required=True, type=int)
    parser.add_argument("--rows", required=True, type=int)
    parser.add_argument("--edge-cases", action="store_true", help="aggiunge righe con i casi limite")
    parser.add_argument("--out", help="file .json da scrivere in tests/data/")
    return run_cli(TOOL, gendata.VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
