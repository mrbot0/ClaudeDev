#!/usr/bin/env python3
"""eol-check.py: fine del supporto di una versione, da endoflife.date (usa la rete)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import eol, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "eol-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = eol.check(root, args.product, args.version)
    if details:
        summary = details[0].message
    elif extra["eol"]:
        summary = f"{extra['product']} {extra['cycle']}: supporto fino al {extra['eol']}"
    else:
        summary = f"{extra['product']} {extra['cycle']}: supportata, fine non ancora annunciata"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="eol-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--product", required=True, help="nome su endoflife.date, es. nodejs")
    parser.add_argument("--version", required=True, help="versione in uso o proposta, es. 22.11.0")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
