#!/usr/bin/env python3
"""wave-gate.py: verifica le condizioni di uscita di una wave (skill wave-exit-gate)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, wavegate  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "wave-gate"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    details = wavegate.check(root, args.wave)
    errors = [d for d in details if d.severity == "error"]
    if errors:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"Wave {args.wave}: {len(errors)} condizioni di uscita non soddisfatte",
                      details)
    if details:
        return Result(TOOL, VERSION, Status.PASS,
                      f"Wave {args.wave}: chiusa con {len(details)} eccezioni da riportare all'utente",
                      details)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Wave {args.wave}: tutte le condizioni di uscita sono soddisfatte", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="wave-gate.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check")
    p.add_argument("--wave", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
