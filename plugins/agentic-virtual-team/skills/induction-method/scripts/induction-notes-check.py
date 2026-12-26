#!/usr/bin/env python3
"""induction-notes-check.py: invariante, caso base, passo e complessita nel report di un task."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import guardrails, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "induction-notes-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    text = guardrails.read_input(root, args.file, "Report", "REPORT_NOT_FOUND")
    details = guardrails.check_induction(text)
    if details:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"Note di induzione incomplete: {len(details)} problemi", details)
    return Result(TOOL, VERSION, Status.PASS, "Note di induzione complete", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="induction-notes-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("file")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
