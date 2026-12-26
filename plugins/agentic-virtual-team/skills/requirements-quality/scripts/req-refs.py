#!/usr/bin/env python3
"""req-refs.py: ID citati e termini in corsivo non definiti (skill requirements-quality)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, reqcheck, requirements  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "req-refs"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    found = reqcheck.refs(requirements.load(root, args.file))
    if found:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(found)} riferimenti non definiti",
                      cap_details(found))
    return Result(TOOL, VERSION, Status.PASS, "Tutti gli ID e i termini citati sono definiti", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="req-refs.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("file")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
