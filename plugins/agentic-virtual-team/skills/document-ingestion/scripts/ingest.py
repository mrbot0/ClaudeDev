#!/usr/bin/env python3
"""ingest.py: converte documenti in fonti normalizzate SRC con ancore (skill document-ingestion)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import ingest, paths  # noqa: E402
from avt.result import Result, run_cli  # noqa: E402

TOOL = "ingest"
VERSION = "1.0.0"


def _positive(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        number = 0
    if number < 1:
        raise argparse.ArgumentTypeError(f"serve un intero maggiore di 0: {value!r}")
    return number


def handler(args) -> Result:
    root = paths.project_root(args.root)
    report = ingest.ingest_paths(root, [Path(args.path)], args.group_size)
    status = ingest.overall_status(report)
    details = report.pop("details")
    summary = (f"{len(report['created'])} fonti create ({len(report['unreadable'])} illeggibili), "
               f"{len(report['skipped'])} saltate, {len(report['superseded'])} sostituite, "
               f"{len(report['remaining'])} rimanenti")
    return Result(TOOL, VERSION, status, summary, details, extra=report)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ingest.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("path")
    parser.add_argument("--group-size", type=_positive)
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
