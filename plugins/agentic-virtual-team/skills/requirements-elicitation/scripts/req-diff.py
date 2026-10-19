#!/usr/bin/env python3
"""req-diff.py: differenze tra due versioni del documento dei requisiti (skill requirements-elicitation)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, reqcheck, requirements  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "req-diff"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    old = requirements.load(root, reqcheck.resolve_version(root, args.old))
    new = requirements.load(root, reqcheck.resolve_version(root, args.new))
    changes = reqcheck.diff(old, new)
    summary = (f"{len(changes['added'])} aggiunti, {len(changes['modified'])} modificati, "
               f"{len(changes['removed'])} rimossi")
    return Result(TOOL, VERSION, Status.PASS, summary, [], extra=changes)


def main() -> int:
    parser = argparse.ArgumentParser(prog="req-diff.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("old", help="N, 'corrente' o percorso")
    parser.add_argument("new", help="N, 'corrente' o percorso")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
