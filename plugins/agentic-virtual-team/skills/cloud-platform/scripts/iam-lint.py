#!/usr/bin/env python3
"""iam-lint.py: caratteri jolly e accessi pubblici nelle politiche IAM (JSON o YAML)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import iam, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "iam-lint"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = iam.check(root, args.policies, args.provider)
    summary = {"pass": "Nessun permesso troppo ampio",
               "fail": "Permessi troppo ampi o politiche non riconosciute",
               "not_run": "Politiche non controllate, o non tutte"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['files']} file, "
                  f"{extra['statements']} voci)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="iam-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--policies", required=True, help="cartella o file delle politiche")
    parser.add_argument("--provider", required=True, choices=iam.PROVIDERS)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
