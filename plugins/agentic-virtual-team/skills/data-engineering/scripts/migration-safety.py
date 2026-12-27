#!/usr/bin/env python3
"""migration-safety.py: istruzioni distruttive o bloccanti nei file SQL di una migrazione."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import migrations, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "migration-safety"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    extra, details = migrations.check_files(root, args.files, args.dialect)
    total = sum(f["statements"] for f in extra["files"])
    if any(d.severity == "error" for d in details):
        return Result(TOOL, VERSION, Status.FAIL,
                      f"Istruzioni a rischio o illeggibili ({total} istruzioni lette)",
                      details, extra=extra)
    if not total:  # niente letto non e mai un successo
        return Result(TOOL, VERSION, Status.NOT_RUN, "Nessuna istruzione SQL da analizzare",
                      details, extra=extra)
    summary = f"Nessun rilievo tra quelli controllati ({total} istruzioni lette)"
    if details:
        summary = (f"Nessun errore tra i controlli, {len(details)} da leggere a mano "
                   f"({total} istruzioni lette)")
    return Result(TOOL, VERSION, Status.PASS, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="migration-safety.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("files", nargs="+", metavar="file.sql")
    parser.add_argument("--dialect", choices=migrations.DIALECTS,
                        help="predefinito: stack.databases di project.yaml, altrimenti tutti")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
