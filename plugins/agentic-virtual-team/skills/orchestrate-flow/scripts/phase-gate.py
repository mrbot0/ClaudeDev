#!/usr/bin/env python3
"""phase-gate.py: verifica il gate di chiusura di una fase (skill orchestrate-flow)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, phasegate  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "phase-gate"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    details, extra = phasegate.check(root, args.phase, args.wave)
    errors = [d for d in details if d.severity == "error"]
    if errors:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"Fase {args.phase}: gate non superato ({len(errors)} motivi)",
                      details, extra=extra)
    return Result(TOOL, VERSION, Status.PASS, f"Fase {args.phase}: gate superato", details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="phase-gate.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("phase", metavar="fase")
    parser.add_argument("--wave")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
