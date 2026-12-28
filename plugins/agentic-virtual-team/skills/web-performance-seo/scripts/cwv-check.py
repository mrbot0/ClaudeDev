#!/usr/bin/env python3
"""cwv-check.py: Core Web Vitals di misure già prese, confrontati con le soglie "buone". Non apre pagine."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, webvitals  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "cwv-check"
VERSION = "1.0.0"
_SUMMARY = {"pass": "Core Web Vitals buoni", "fail": "Core Web Vitals oltre la soglia",
            "not_run": "Core Web Vitals non misurati per intero"}
_DATA = {"field": "dati reali", "lab": "dati di laboratorio", "mixed": "dati reali e di laboratorio",
         None: "nessun valore"}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = webvitals.check(root, args.measures, args.lighthouse, args.page)
    devices = ", ".join(sorted({page["device"] for page in extra["pages"]})) or "nessun dispositivo"
    return Result(TOOL, VERSION, Status(status), f"{_SUMMARY[status]} ({extra['pages_total']} pagine; {devices}; "
                  f"{_DATA[extra['data']]})", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="cwv-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--measures", metavar="F", help="file con le misure di tracce o dati reali")
    parser.add_argument("--lighthouse", metavar="F", action="append", default=[], help="rapporto JSON di Lighthouse")
    parser.add_argument("--page", metavar="P", action="append", default=[],
                        help="pagina critica che deve avere le misure: indirizzo o percorso")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
