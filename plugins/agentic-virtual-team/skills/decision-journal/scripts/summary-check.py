#!/usr/bin/env python3
"""summary-check.py: sezioni, collegamenti e ID del riepilogo (skill decision-journal)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import journal, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "summary-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    details = journal.check_summary(root, Path(args.file))
    if details:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"Riepilogo non valido: {len(details)} problemi", details)
    return Result(TOOL, VERSION, Status.PASS, "Riepilogo valido", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="summary-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("file")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
