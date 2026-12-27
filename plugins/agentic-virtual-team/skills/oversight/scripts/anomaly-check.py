#!/usr/bin/env python3
"""anomaly-check.py: cerca le anomalie nei registri dell'esecuzione corrente (skill oversight)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import oversight, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "anomaly-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    rules = oversight.anomalies(root, args.wave)
    details = [d for rule in rules for d in rule.details()]
    found = [r for r in rules if r.outcome == oversight.VIOLATED]
    unknown = [r for r in rules if r.outcome == oversight.NOT_EVALUATED]
    status = (Status.FAIL if any(d.severity == "error" for d in details)
              else Status.NOT_RUN if unknown else Status.PASS)
    return Result(TOOL, VERSION, status,
                  f"{len(found)} anomalie, {len(unknown)} controlli non valutati su {len(rules)}",
                  cap_details(details), extra={"rules": [r.to_dict() for r in rules]})


def main() -> int:
    parser = argparse.ArgumentParser(prog="anomaly-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--wave", help="solo questa wave; senza, tutta l'esecuzione corrente")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
