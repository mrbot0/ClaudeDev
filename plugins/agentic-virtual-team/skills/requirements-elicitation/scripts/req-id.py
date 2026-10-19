#!/usr/bin/env python3
"""req-id.py: nuovi ID REQ/NFR senza collisioni con quelli scritti a mano (skill requirements-elicitation)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, reqcheck  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "req-id"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    new_id = reqcheck.next_requirement_id(root, args.prefix)
    return Result(TOOL, VERSION, Status.PASS, f"Assegnato {new_id}", [], extra={"id": new_id})


def main() -> int:
    parser = argparse.ArgumentParser(prog="req-id.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("next")
    p.add_argument("prefix")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
