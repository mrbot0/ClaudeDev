#!/usr/bin/env python3
"""conflict-check.py: marcatori di conflitto rimasti, percorsi non uniti e lockfile in conflitto."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import conflicts, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "conflict-check"
VERSION = "1.1.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = conflicts.check(root, args.files)
    summary = {"pass": "Nessun conflitto rimasto", "fail": "Conflitti da risolvere",
               "not_run": "Alcuni file non sono stati controllati"}[status]
    return Result(TOOL, VERSION, Status(status),
                  f"{summary} ({extra['unmerged_total']} percorsi non uniti, {extra['markers']} "
                  f"marcatori, {extra['lockfiles']} lockfile)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="conflict-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--files", nargs="+", help="file in cui cercare i marcatori; "
                        "senza, tutti quelli tracciati")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
