#!/usr/bin/env python3
"""research-log.py: registro delle ricerche online (skill web-research-policy)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, research  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "research-log"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "open":
        try:
            rs_id = research.open_research(root, args.question, args.reason, args.decision_ref)
        except research.AlreadyInSources as exc:
            return Result(TOOL, VERSION, Status.FAIL, exc.message,
                          [Detail(exc.code, "error", exc.message, exc.where)])
        return Result(TOOL, VERSION, Status.PASS, f"Aperta la ricerca {rs_id}", [],
                      extra={"id": rs_id})
    sources = [s for s in args.sources.split(",")]
    answer_file = Path(args.answer_file)
    if not answer_file.is_absolute():
        answer_file = root / answer_file
    try:
        out = research.close_research(root, args.id, sources, answer_file)
    except AvtError as exc:
        if exc.status != "fail":
            raise
        return Result(TOOL, VERSION, Status.FAIL, exc.message,
                      [Detail(exc.code, "error", exc.message, args.id)])
    return Result(TOOL, VERSION, Status.PASS, f"Chiusa la ricerca {args.id}", [], extra=out)


def main() -> int:
    parser = argparse.ArgumentParser(prog="research-log.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("open")
    p.add_argument("--question", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--decision-ref", required=True)
    p = sub.add_parser("close")
    p.add_argument("--id", required=True)
    p.add_argument("--sources", required=True)
    p.add_argument("--answer-file", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
