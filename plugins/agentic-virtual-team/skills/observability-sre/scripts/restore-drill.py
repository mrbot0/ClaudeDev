#!/usr/bin/env python3
"""restore-drill.py: ripristina un backup in staging e controlla i dati. Mai in produzione."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, restore  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "restore-drill"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = restore.drill(paths.project_root(args.root), args.backup, args.env, args.version)
    summary = {Status.PASS: "Backup ripristinato e controllato",
               Status.FAIL: "Ripristino non riuscito",
               Status.ERROR: "Prova di ripristino interrotta",
               Status.NOT_RUN: "Prova di ripristino non eseguita"}[status]
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="restore-drill.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--backup", required=True, help="percorso o nome del backup")
    parser.add_argument("--env", required=True, help="solo staging")
    parser.add_argument("--version", help="versione del rilascio: registra l'esito per la checklist")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
