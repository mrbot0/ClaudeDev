#!/usr/bin/env python3
"""trace-matrix.py: matrice requisiti -> componenti (skill architecture-design)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import archmodel, paths, requirements  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "trace-matrix"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    doc = requirements.load(root, args.requirements)
    model = archmodel.load(root, args.model)
    matrix, details = archmodel.trace(doc, model)
    extra = {"matrix": matrix,
             "uncovered": [d.where for d in details if d.code == "REQ_UNCOVERED"],
             "orphans": [d.where for d in details if d.code == "COMPONENT_ORPHAN"]}
    errors = [d for d in details if d.severity == "error"]
    if errors:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(errors)} problemi di tracciabilità",
                      cap_details(details), extra=extra)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Tracciabilità completa: {len(matrix)} requisiti collegati ai componenti",
                  cap_details(details), extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="trace-matrix.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--requirements", required=True)
    parser.add_argument("--model", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
