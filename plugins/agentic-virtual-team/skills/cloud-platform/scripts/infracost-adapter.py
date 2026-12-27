#!/usr/bin/env python3
"""infracost-adapter.py: stima mensile del costo dell'infrastruttura con infracost, che interroga un
servizio in rete."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import infracost, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "infracost-adapter"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = infracost.estimate(root, args.path)
    return Result(TOOL, VERSION, Status(status), infracost.summary(extra), details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="infracost-adapter.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="cartella dell'infrastruttura")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
