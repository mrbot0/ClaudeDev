#!/usr/bin/env python3
"""authz-matrix.py: matrice ruoli × risorse dei requisiti confrontata con le dichiarazioni
`authz:` dei test."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import authz, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "authz-matrix"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = authz.check(root, args.requirements, args.tests)
    summary = ("Matrice ruoli × risorse non dichiarata" if status == "not_run" else
               f"Coppie ruolo × risorsa provate: {extra['covered']} su {extra['pairs']}")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="authz-matrix.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--requirements", required=True, help="documento dei requisiti")
    parser.add_argument("--tests", required=True, help="cartella dei test")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
