#!/usr/bin/env python3
"""validate-assignment.py: controlla il piano di assegnazione di un responsabile (skill lead-planning)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

import yaml  # noqa: E402

from avt import assignments, paths  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "validate-assignment"
VERSION = "1.0.0"


def _plan_invalid(message: str) -> Result:
    return Result(TOOL, VERSION, Status.FAIL, message, [Detail("PLAN_INVALID", "error", message)])


def handler(args) -> Result:
    root = paths.project_root(args.root)
    path = Path(args.plan)
    try:
        plan = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return _plan_invalid(f"Piano illeggibile o YAML non valido ({path}): {exc}")
    if not isinstance(plan, dict):
        return _plan_invalid(f"Il piano {path} deve contenere una mappa")
    details = assignments.validate(root, plan, args.lead)
    if details:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(details)} problemi nel piano", details)
    return Result(TOOL, VERSION, Status.PASS, "Piano di assegnazione valido", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="validate-assignment.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate")
    p.add_argument("plan")
    p.add_argument("--lead", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
