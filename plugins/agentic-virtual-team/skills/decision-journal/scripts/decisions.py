#!/usr/bin/env python3
"""decisions.py: raccolta delle voci strutturate per il riepilogo (skill decision-journal)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import journal, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "decisions"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    out = journal.collect(root, args.since)
    count = len(json.loads(out.read_text(encoding="utf-8"))["items"])
    return Result(TOOL, VERSION, Status.PASS, f"Raccolte {count} voci dal {args.since}", [],
                  extra={"path": str(out), "count": count})


def main() -> int:
    parser = argparse.ArgumentParser(prog="decisions.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("collect")
    p.add_argument("--since", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
