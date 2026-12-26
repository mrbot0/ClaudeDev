#!/usr/bin/env python3
"""contracts-check.py: verifica le citazioni dei contratti nei file di wave (skill contract-first)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import contracts, paths  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "contracts-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    waves_dir = root / args.waves
    if not any(waves_dir.glob("wave-*.md")):
        msg = f"Nessun file wave-*.md in {args.waves}"
        return Result(TOOL, VERSION, Status.NOT_RUN, msg, [Detail("NO_WAVES", "error", msg)])
    details = contracts.check(root, waves_dir)
    if details:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(details)} problemi nei contratti citati dalle wave",
                      details)
    return Result(TOOL, VERSION, Status.PASS, "Tutti i contratti citati esistono e sono aggiornati", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="contracts-check.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check")
    p.add_argument("--waves", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
