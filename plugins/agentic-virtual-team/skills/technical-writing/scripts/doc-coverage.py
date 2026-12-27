#!/usr/bin/env python3
"""doc-coverage.py: ogni requisito con interfaccia utente ha una sezione scritta che lo cita."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, userdocs  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "doc-coverage"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = userdocs.coverage(root, args.requirements, args.docs)
    summary = {"pass": "Funzioni visibili documentate", "fail": "Funzioni da documentare",
               "not_run": "Copertura non verificata, o non del tutto"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['visible_features']} funzioni visibili, "
                  f"{extra['pages']} pagine)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="doc-coverage.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--requirements", required=True, help="documento dei requisiti")
    parser.add_argument("--docs", required=True, help="cartella della documentazione utente")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
