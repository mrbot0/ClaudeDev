#!/usr/bin/env python3
"""structured-data-check.py: proprietà obbligatorie del JSON-LD in pagine HTML già scaricate o costruite."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, structureddata  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "structured-data-check"
VERSION = "1.0.0"
_SUMMARY = {"pass": "Proprietà obbligatorie presenti", "fail": "Dati strutturati non validi",
            "not_run": "Dati strutturati non controllati, o non tutti"}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = structureddata.check(root, args.file)
    summary = _SUMMARY[status]
    if status == "pass" and any(d.code == "STRUCTURED_DATA_INVALID" for d in details):
        summary = "Bastano per le pagine che descrivono un prodotto, non per quelle dove si compra"
    types = ", ".join(f"{name} {n}" for name, n in extra["types"].items()) or "nessun tipo della tabella"
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['files']} pagine: {types})", details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="structured-data-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--file", metavar="F", action="append", required=True,
                        help="pagina HTML, o cartella di pagine; si può ripetere")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
