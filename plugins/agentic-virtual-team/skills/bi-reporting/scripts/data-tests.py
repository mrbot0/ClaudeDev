#!/usr/bin/env python3
"""data-tests.py: valori mancanti, chiavi ripetute, riferimenti e conteggi nelle tabelle di un modello analitico."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import datatests, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "data-tests"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = datatests.run(root, args.data, args.tests, args.null)
    summary = {"pass": "Prove superate", "fail": f"{extra['errors']} prove non superate o non eseguibili",
               "not_run": "Prove non eseguite, o non tutte"}[status]
    summary += f" ({extra['tests']} prove su {len(extra['tables'])} tabelle"
    summary += f"; {len(extra['untested'])} tabelle senza prove)" if extra["untested"] else ")"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="data-tests.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--data", required=True, help="file SQLite, o cartella con un <tabella>.csv per tabella")
    parser.add_argument("--tests", required=True, help="prove da eseguire, in YAML")
    parser.add_argument("--null", help="testo che nei CSV vuol dire NULL, tra virgolette: '\\N'")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
