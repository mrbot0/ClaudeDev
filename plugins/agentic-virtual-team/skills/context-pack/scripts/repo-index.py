#!/usr/bin/env python3
"""repo-index.py: indice del codice del repository (skill context-pack)."""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, repoindex  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "repo-index"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    selected = [p.strip() for p in args.paths.split(",") if p.strip()] if args.paths else None
    index, details = repoindex.build(root, selected, args.incremental)
    files = index["files"]
    languages = dict(sorted(Counter(e["language"] for e in files.values()).items()))
    symbols = sum(len(e["symbols"]) for e in files.values())
    return Result(TOOL, VERSION, Status.PASS,
                  f"Indice scritto: {len(files)} file, {symbols} simboli", details,
                  extra={"files": len(files), "symbols": symbols, "languages": languages})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="repo-index.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="costruisce l'indice del codice")
    build.add_argument("--paths", help="cartelle o file da indicizzare, separati da virgola")
    build.add_argument("--incremental", action="store_true",
                       help="rianalizza solo i file con impronta cambiata")
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
