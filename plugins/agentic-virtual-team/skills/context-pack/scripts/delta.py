#!/usr/bin/env python3
"""delta.py: differenze tra due versioni del pacchetto (skill context-pack)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import context, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "delta"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    result = context.delta(root, args.old, args.new)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Delta v{args.old} -> v{args.new}: {len(result['added'])} aggiunti, "
                  f"{len(result['removed'])} tolti, {len(result['changed_sections'])} sezioni cambiate",
                  extra=result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="delta.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("old", type=int, help="versione precedente (N-1)")
    parser.add_argument("new", type=int, help="versione nuova (N)")
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
