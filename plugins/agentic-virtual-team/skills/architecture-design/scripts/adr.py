#!/usr/bin/env python3
"""adr.py: crea, elenca, attiva e sostituisce gli ADR (skill architecture-design)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import adr, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "adr"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "new":
        adr_id = adr.new(root, args.title, args.requirements)
        rel = (paths.area_path(root, "adr") / f"{adr_id}.md").relative_to(root).as_posix()
        return Result(TOOL, VERSION, Status.PASS, f"Creato {adr_id} (proposed)", [],
                      extra={"id": adr_id, "path": rel})
    if args.command == "list":
        adrs, details = adr.list_adrs(root)
        return Result(TOOL, VERSION, Status.PASS, f"{len(adrs)} ADR", details,
                      extra={"adrs": adrs})
    if args.command == "activate":
        adr.activate(root, args.adr, args.approval)
        return Result(TOOL, VERSION, Status.PASS,
                      f"{args.adr} attivo con l'approvazione {args.approval}", [])
    adr.supersede(root, args.old, args.by)
    return Result(TOOL, VERSION, Status.PASS, f"{args.old} sostituito da {args.by}", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="adr.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("new")
    p.add_argument("--title", required=True)
    p.add_argument("--requirements")
    sub.add_parser("list")
    p = sub.add_parser("activate")
    p.add_argument("adr", metavar="ADR-n")
    p.add_argument("--approval", required=True, metavar="APR-m")
    p = sub.add_parser("supersede")
    p.add_argument("old", metavar="ADR-n")
    p.add_argument("--by", required=True, metavar="ADR-m")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
