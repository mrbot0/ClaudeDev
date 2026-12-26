#!/usr/bin/env python3
"""req-coverage.py: categorie di requisiti non funzionali non coperte (skill requirements-quality)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, reqcheck, requirements  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "req-coverage"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    doc = requirements.load(root, args.file)
    extra, found = reqcheck.coverage(doc, args.tags.split(",") if args.tags else [])
    if found:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"{len(found)} categorie di NFR non coperte", found, extra=extra)
    return Result(TOOL, VERSION, Status.PASS, "Tutte le categorie di NFR richieste sono coperte",
                  [], extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="req-coverage.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("file")
    parser.add_argument("--tags", help="tag del progetto separati da virgola (pii, payments, ...)")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
