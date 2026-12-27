#!/usr/bin/env python3
"""resilience-lint.py: chiamate esterne senza timeout, ritentativi senza limite, errori ignorati."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, resilience  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "resilience-lint"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = resilience.lint(root, args.files)
    return Result(TOOL, VERSION, Status(status), resilience.summary(status, details, extra),
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="resilience-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--files", nargs="+", required=True, metavar="FILE",
                        help="file Python, JavaScript o TypeScript del progetto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
