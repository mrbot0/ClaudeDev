#!/usr/bin/env python3
"""release-record.py: registra avvio e fine di un rilascio. Non rilascia: lo fa la pipeline del progetto."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, releases  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "release-record"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "start":
        details, extra = releases.start(root, args.env, args.version, args.artifact, args.approval)
        if details:
            return Result(TOOL, VERSION, Status.FAIL, f"Avvio rifiutato: {len(details)} requisiti mancanti per "
                          f"{args.version} in {args.env}. Non rilasciare", details, extra=extra)
        row = extra["release"]
        summary = f"Avvio registrato: {row['version']} in {row['env']}"
    else:
        row = releases.finish(root, args.result, args.env)
        summary = f"Fine registrata: {row['version']} in {row['env']}, {row['result']}"
    return Result(TOOL, VERSION, Status.PASS, summary, extra={"release": row})


def main() -> int:
    parser = argparse.ArgumentParser(prog="release-record.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("start")
    p.add_argument("--env", required=True, help="nome di environments in project.yaml")
    p.add_argument("--version", required=True)
    p.add_argument("--artifact", required=True, action="append", help="file del progetto o riferimento con "
                   "@sha256:; ripetibile")
    p.add_argument("--approval", help="APR con la riga che release-checklist.py dà in approval_line")
    p = sub.add_parser("finish")
    p.add_argument("--result", required=True, choices=releases.RESULTS)
    p.add_argument("--env", help="serve solo con più rilasci in corso")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
