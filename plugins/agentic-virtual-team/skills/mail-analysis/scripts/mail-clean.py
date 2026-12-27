#!/usr/bin/env python3
"""mail-clean.py: separa il testo nuovo da citazioni, firme e avvisi legali (skill mail-analysis)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import mailthread, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "mail-clean"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, extra, details = mailthread.clean(paths.project_root(args.root), args.input)
    return Result(TOOL, VERSION, Status(status), f"{extra['cleaned']} messaggi puliti su {extra['messages']}", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mail-clean.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--input", required=True, help="messaggi.jsonl dell'archivio")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
