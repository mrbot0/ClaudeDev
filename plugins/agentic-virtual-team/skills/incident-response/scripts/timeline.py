#!/usr/bin/env python3
"""timeline.py: cronologia di un incidente dai log, in UTC; dichiara righe senza data e orari senza fuso."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import incidents, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "timeline"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = incidents.timeline(root, args.logs, args.start, args.end, offsets=args.offset,
                                                limit=args.limit)
    summary = "Cronologia costruita" if status == "pass" else "Cronologia incompleta o vuota"
    return Result(TOOL, VERSION, Status(status), f"{summary}: {extra['events_total']} eventi nella finestra, "
                  f"{extra['files_total']} file letti", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="timeline.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--logs", required=True, help="cartella o file dei log, dentro la radice")
    parser.add_argument("--from", dest="start", required=True, help="inizio, ISO 8601 con il fuso")
    parser.add_argument("--to", dest="end", required=True, help="fine, ISO 8601 con il fuso")
    parser.add_argument("--offset", action="append", default=[], metavar="FILE=+HH:MM",
                        help="fuso confermato di un log che non lo scrive; ripetibile")
    parser.add_argument("--limit", type=int, default=incidents.DEFAULT_LIMIT, help="eventi mostrati")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
