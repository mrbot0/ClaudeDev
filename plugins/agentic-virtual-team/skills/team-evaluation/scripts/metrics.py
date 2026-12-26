#!/usr/bin/env python3
"""metrics.py: metriche per agente e per modello (skill team-evaluation)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import metrics, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "metrics"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    data, details = metrics.compute(root, args.wave, args.flow)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Metriche su {data['tasks']} task, {len(data['by_agent'])} agenti, "
                  f"{len(data['by_model'])} modelli", details, extra=data)


def main() -> int:
    parser = argparse.ArgumentParser(prog="metrics.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--wave")
    parser.add_argument("--flow")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
