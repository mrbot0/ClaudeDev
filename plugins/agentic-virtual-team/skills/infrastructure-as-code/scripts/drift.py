#!/usr/bin/env python3
"""drift.py: risorse cambiate fuori dal codice, con `terraform plan -refresh-only`. Sola lettura, ma esegue
il codice dei provider, legge lo stato e contatta il cloud."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, terraform  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "drift"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, extra, details = terraform.drift(paths.project_root(args.root), args.env, approval=args.approval)
    return Result(TOOL, VERSION, Status(status), terraform.drift_summary(status, extra, details), details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="drift.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--env", required=True, help="nome in environments e in checks.terraform")
    parser.add_argument("--approval", metavar="APR", help="obbligatoria per la produzione")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
