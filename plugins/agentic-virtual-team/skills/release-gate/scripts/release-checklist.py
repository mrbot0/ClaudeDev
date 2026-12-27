#!/usr/bin/env python3
"""release-checklist.py: ciò che manca per rilasciare una versione, dagli esiti già registrati. È l'anteprima di
release-record.py start: stessi controlli, non registra e non rilascia."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, releases  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "release-checklist"
VERSION = "1.0.0"


def handler(args) -> Result:
    details, extra = releases.checklist(paths.project_root(args.root), args.env, args.version,
                                        args.artifact, args.approval)
    summary = (f"{len(details)} requisiti mancanti per {args.version}" if details
               else f"Requisiti presenti per {args.version}")
    return Result(TOOL, VERSION, Status.FAIL if details else Status.PASS, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="release-checklist.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check")
    p.add_argument("--env", required=True, help="nome di environments in project.yaml")
    p.add_argument("--version", required=True)
    p.add_argument("--artifact", required=True, action="append", help="file del progetto o riferimento con "
                   "@sha256:; ripetibile")
    p.add_argument("--approval", help="APR del rilascio in produzione; senza, il risultato dà in approval_line la riga da "
                   "copiare nella domanda")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
