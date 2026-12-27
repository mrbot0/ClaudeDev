#!/usr/bin/env python3
"""feature-gap.py: codice, requisiti e matrice dei concorrenti a confronto, per ID o nome dichiarato."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import features, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "feature-gap"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = features.gap(paths.project_root(args.root), args.requirements,
                                          args.src, args.map, args.matrix, args.product)
    summary = {"pass": "Ogni requisito è collegato al codice",
               "fail": "Requisiti senza codice collegato o riferimenti sbagliati",
               "not_run": "Confronto parziale: l'inventario ha dubbi, controlla nel codice"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({len(extra['requirements'])} requisiti, "
                  f"{extra['items_total']} elementi)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="feature-gap.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--requirements", required=True, help="documento dei requisiti")
    parser.add_argument("--src", default=".", help="cartella dei sorgenti (tutta la radice)")
    parser.add_argument("--map", help="YAML: lista di {name, requirements, items}")
    parser.add_argument("--matrix", help="CSV dei concorrenti: funzionalità × prodotto")
    parser.add_argument("--product", help="colonna del nostro prodotto nella matrice")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
