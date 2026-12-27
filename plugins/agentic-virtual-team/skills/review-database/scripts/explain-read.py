#!/usr/bin/env python3
"""explain-read.py: legge un piano PostgreSQL già salvato (EXPLAIN con FORMAT JSON), senza database."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import explainplan, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "explain-read"
VERSION = "1.0.0"


def _rows(text: str) -> int:
    value = int(text)
    if value < 1:
        raise ValueError(text)
    return value


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = explainplan.check(root, args.file, args.rows)
    clean = (f"Nessun errore tra i controlli, {len(details)} da leggere a mano" if details
             else "Nessun rilievo tra quelli controllati")
    summary = {"pass": clean,
               "fail": "Il piano ha punti da rivedere",
               "not_run": "Controllo solo parziale: vedi gli avvisi"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['nodes']} nodi)", details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="explain-read.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--file", required=True, help="piano salvato, in JSON")
    parser.add_argument("--rows", type=_rows, default=explainplan.DEFAULT_ROWS,
                        help="righe oltre le quali una lettura è grande (predefinito 10000)")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
