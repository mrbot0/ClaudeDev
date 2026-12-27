#!/usr/bin/env python3
"""cost-diff.py: variazione tra due stime mensili salvate da infracost-adapter.py. Senza rete."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import costdiff, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "cost-diff"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, extra, details = costdiff.compare(paths.project_root(args.root), args.before, args.after)
    return Result(TOOL, VERSION, Status(status), costdiff.summary(extra), details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="cost-diff.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--before", required=True, help="risultato JSON di infracost-adapter.py prima della modifica")
    parser.add_argument("--after", required=True, help="risultato JSON dopo la modifica, stessa cartella")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
