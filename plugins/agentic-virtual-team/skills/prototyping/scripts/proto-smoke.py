#!/usr/bin/env python3
"""proto-smoke.py: il prototipo risponde e mostra l'etichetta PROTOTIPO. Non esegue comandi."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, prototype  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "proto-smoke"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = prototype.smoke(paths.project_root(args.root), args.path, args.url)
    summary = {"pass": "Il prototipo risponde ed è etichettato",
               "fail": "Il prototipo non risponde o non è etichettato",
               "not_run": "Prototipo provato solo in parte"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({len(extra['pages'])} pagine, "
                  f"{extra['files']} file)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="proto-smoke.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="cartella prototipi/<nome>")
    parser.add_argument("--url", help="prototipo già avviato, solo su questa macchina")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
