#!/usr/bin/env python3
"""threat-coverage.py: ogni elemento valutato per tutte le categorie, ogni minaccia con una risposta."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, threats  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "threat-coverage"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = threats.check(root, args.model)
    errors = sum(d.severity == "error" for d in details)
    summary = (f"Copertura completa: {extra['elements']} elementi, {extra['flows']} flussi, "
               f"{extra['threats']} minacce, {len(extra['accepted'])} rischi accettati "
               f"({len(extra['pending_acceptance'])} in attesa dell'utente)"
               if status == "pass" else f"{errors} problemi nel modello delle minacce")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="threat-coverage.py", description=__doc__)
    parser.add_argument("--root")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").add_argument("model", help="modello delle minacce (Markdown)")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
