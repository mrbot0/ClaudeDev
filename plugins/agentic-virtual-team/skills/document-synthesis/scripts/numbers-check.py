#!/usr/bin/env python3
"""numbers-check.py: ogni numero del pacchetto compare nella fonte citata (skill document-synthesis)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, synthesis  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "numbers-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    details = synthesis.check_numbers(root, Path(args.pack))
    errors = [d for d in details if d.severity == "error"]
    if errors:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"{len(errors)} numeri non verificati in {args.pack}: {errors[0].message}", details)
    return Result(TOOL, VERSION, Status.PASS, f"Numeri in regola in {args.pack}", details)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="numbers-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("pack")
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
