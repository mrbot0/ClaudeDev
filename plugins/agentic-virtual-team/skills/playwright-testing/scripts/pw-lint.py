#!/usr/bin/env python3
"""pw-lint.py: controlla i test Playwright (attese fisse, selettori fragili, asserzioni, ID)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, playwright  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "pw-lint"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    extra, details = playwright.lint(root, args.path)
    errors = sum(1 for d in details if d.severity == "error")
    warnings = len(details) - errors
    if errors:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"{errors} problemi bloccanti e {warnings} avvisi in {extra['files']} file",
                      details, extra=extra)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{extra['files']} file e {extra['tests']} test controllati, {warnings} avvisi",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="pw-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
