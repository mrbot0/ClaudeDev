#!/usr/bin/env python3
"""oversight-audit.py: controlla le regole del manager sui file di stato (skill oversight)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import oversight, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "oversight-audit"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    rules = oversight.audit(root, args.wave, args.phase)
    details = [d for rule in rules for d in rule.details()]
    broken = [r for r in rules if r.outcome == oversight.VIOLATED]
    unknown = [r for r in rules if r.outcome == oversight.NOT_EVALUATED]
    extra = {"rules": [r.to_dict() for r in rules],
             "halt_codes": [r.code for r in broken if r.code in oversight.HALT_CODES]}
    if args.record:
        extra["report_path"] = oversight.record_audit(root, args.wave, args.phase, rules)
    status = (Status.FAIL if any(d.severity == "error" for d in details)
              else Status.NOT_RUN if unknown else Status.PASS)
    return Result(TOOL, VERSION, status,
                  f"Audit {args.wave or args.phase}: {len(broken)} regole violate, "
                  f"{len(unknown)} non valutate su {len(rules)}", cap_details(details), extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="oversight-audit.py", description=__doc__)
    parser.add_argument("--root")
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--wave")
    scope.add_argument("--phase")
    parser.add_argument("--record", action="store_true",
                        help="scrive stato/supervisione/audit-<fase o wave>.md")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
