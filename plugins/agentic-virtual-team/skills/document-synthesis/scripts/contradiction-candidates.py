#!/usr/bin/env python3
"""contradiction-candidates.py: candidati di contraddizione tra fonti (skill document-synthesis)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, synthesis  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "contradiction-candidates"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    ids = [s.strip() for s in args.sources.split(",") if s.strip()]
    if not ids:
        raise AvtError("ARGS_INVALID", "--sources richiede almeno un ID di fonte")
    candidates = synthesis.contradiction_candidates(root, ids)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{len(candidates)} candidati di contraddizione in {len(ids)} fonti", [],
                  extra={"candidates": candidates})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="contradiction-candidates.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--sources", required=True)
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
