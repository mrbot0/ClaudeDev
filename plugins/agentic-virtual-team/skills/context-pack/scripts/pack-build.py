#!/usr/bin/env python3
"""pack-build.py: assembla il pacchetto di contesto CTX (skill context-pack)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import context, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "pack-build"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    try:
        pack_id, details = context.build_pack(root, args.version)
    except context.CheckFailed as exc:
        return Result(TOOL, VERSION, Status.FAIL, "Pacchetto non costruito", exc.details)
    path = paths.area_path(root, "pacchetti") / f"{pack_id}.md"
    return Result(TOOL, VERSION, Status.PASS, f"Pacchetto {pack_id} costruito (versione {args.version})",
                  details, extra={"id": pack_id, "path": str(path), "version": args.version})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pack-build.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="costruisce il pacchetto dalla bozza bozza-v<N>.md")
    build.add_argument("--version", type=int, required=True, help="numero di versione N")
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
