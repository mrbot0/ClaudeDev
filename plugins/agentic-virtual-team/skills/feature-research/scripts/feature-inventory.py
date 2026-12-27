#!/usr/bin/env python3
"""feature-inventory.py: endpoint, rotte, schermate, componenti e comandi trovati nel codice."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import features, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "feature-inventory"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = features.inventory_result(
        features.inventory(paths.project_root(args.root), args.src))
    counts = ", ".join(f"{kind} {n}" for kind, n in extra["counts"].items())
    doubts = "" if status == "pass" else ", con punti dubbi o non letti"
    return Result(TOOL, VERSION, Status(status), f"Trovati {extra['items_total']} elementi ({counts})"
                  f"{doubts}. Cerca solo le forme in `coverage`: completa a mano", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="feature-inventory.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--src", default=".", help="cartella dei sorgenti (tutta la radice)")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
