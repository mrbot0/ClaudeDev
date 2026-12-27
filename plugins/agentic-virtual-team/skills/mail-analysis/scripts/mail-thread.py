#!/usr/bin/env python3
"""mail-thread.py: ricostruisce i thread di un archivio di posta (skill mail-analysis)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import mailthread, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "mail-thread"
VERSION = "1.0.0"


def _hours(value: str) -> int:
    if not (value.isascii() and value.isdigit() and len(value) <= 5
            and 1 <= int(value) <= 87_600):
        raise argparse.ArgumentTypeError("serve un numero di ore tra 1 e 87600")
    return int(value)


def handler(args) -> Result:
    status, extra, details = mailthread.build(paths.project_root(args.root), args.input,
                                               args.window_hours)
    return Result(TOOL, VERSION, Status(status), f"{extra['threads']} thread", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mail-thread.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--input", required=True, help="messaggi.jsonl dell'archivio")
    parser.add_argument("--window-hours", type=_hours, default=mailthread.WINDOW_HOURS,
                        help="distanza massima tra messaggi uniti per oggetto e persone")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
