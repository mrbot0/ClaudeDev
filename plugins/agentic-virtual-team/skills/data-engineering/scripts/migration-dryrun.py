#!/usr/bin/env python3
"""migration-dryrun.py: applica e annulla la migrazione con i comandi di checks.migrations su un
ambiente di environments che non è la produzione."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import migrations, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "migration-dryrun"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, steps = migrations.dry_run(root, args.target)
    summary = {
        Status.PASS: f"Migrazione applicata e annullata su {clip(args.target)}",
        Status.NOT_RUN: "Prova della migrazione non eseguita",
    }.get(status, f"Prova della migrazione non riuscita su {clip(args.target)}")
    return Result(TOOL, VERSION, status, summary, details,
                  extra={"target": clip(args.target), "steps": steps})


def main() -> int:
    parser = argparse.ArgumentParser(prog="migration-dryrun.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--target", required=True, help="nome di una voce di environments")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
