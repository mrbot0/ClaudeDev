#!/usr/bin/env python3
"""guardrail-check.py: controlla un diff contro le regole anti over-engineering."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import config, guardrails, paths, scheduler  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "guardrail-check"
VERSION = "1.0.0"


def _non_negative(raw: str) -> int:
    value = int(raw)
    if value < 0:
        raise ValueError(raw)
    return value


def handler(args) -> Result:
    root = paths.project_root(args.root)
    params = config.load_parameters(root, scheduler.profile(root))
    text = guardrails.read_input(root, args.diff, "Diff", "DIFF_NOT_FOUND")
    extra, details = guardrails.check_diff(text, args.expected_n, params)
    errors = sum(1 for d in details if d.severity == "error")
    if errors:
        return Result(TOOL, VERSION, Status.FAIL, f"{errors} regole violate", details, extra=extra)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Guardrail rispettati ({extra['abstractions']} nuove astrazioni)",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="guardrail-check.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check")
    p.add_argument("--diff", required=True)
    p.add_argument("--expected-n", type=_non_negative, metavar="N")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
