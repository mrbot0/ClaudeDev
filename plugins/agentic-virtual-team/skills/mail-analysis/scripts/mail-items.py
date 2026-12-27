#!/usr/bin/env python3
"""mail-items.py: candidati di un thread (domande, richieste, impegni, date, importi) (skill mail-analysis)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import mailthread, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "mail-items"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, extra, details = mailthread.items(paths.project_root(args.root), args.input, args.thread)
    return Result(TOOL, VERSION, Status(status), f"{extra['total']} candidati in {args.thread}", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mail-items.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--input", required=True, help="messaggi.jsonl dell'archivio")
    parser.add_argument("--thread", required=True, help="ID del thread, per esempio T-0007")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
