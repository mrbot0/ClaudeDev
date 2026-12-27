#!/usr/bin/env python3
"""dedupe.py: segnalazioni che si somigliano, proposte da confermare; non unisce e non chiude nulla."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, support  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "dedupe"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = support.dedupe(root, args.reports, args.threshold)
    return Result(TOOL, VERSION, Status(status), f"{extra['groups_total']} gruppi di possibili doppioni, da "
                  f"confermare, su {extra['reports']} segnalazioni", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="dedupe.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--reports", required=True, help="segnalazioni in YAML o JSON")
    parser.add_argument("--threshold", type=float, default=support.DEFAULT_THRESHOLD,
                        help="somiglianza minima, in (0, 1]")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
