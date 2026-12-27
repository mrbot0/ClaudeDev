#!/usr/bin/env python3
"""mail-summary-draft.py: scrive riepilogo.md da punti.jsonl, note.jsonl e dai dati (skill mail-analysis)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import mailsummary, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "mail-summary-draft"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, extra, details = mailsummary.draft(paths.project_root(args.root), args.input,
                                               args.reviewed)
    summary = (f"riepilogo.md scritto: {extra['points']} punti, {extra['threads']} thread, "
               f"{extra['excluded']} esclusi" if status == "pass"
               else "punti.jsonl o note.jsonl da correggere: riepilogo.md non scritto")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mail-summary-draft.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--input", required=True, help="messaggi.jsonl dell'archivio")
    parser.add_argument("--reviewed", help="thread nuovi o cambiati gia riletti: T-0002, T-0005 - T-0009")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
