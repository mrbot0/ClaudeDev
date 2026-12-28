#!/usr/bin/env python3
"""event-schema.py: il piano degli eventi di prodotto, e gli eventi registrati confrontati con il piano."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import eventplan, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "event-schema"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = eventplan.check(root, args.plan, args.events)
    if extra["recorded"] is None:
        summary = {"pass": "Piano valido", "fail": "Piano da correggere"}[status]
        summary += f" ({extra['planned']} eventi); eventi registrati non controllati"
    else:
        summary = {"pass": "Eventi come nel piano", "fail": "Eventi diversi dal piano",
                   "not_run": "Eventi non verificati, o non tutti"}[status]
        summary += f" ({extra['recorded']} registrati, {extra['seen']} tipi su {extra['planned']})"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="event-schema.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--plan", required=True, help="piano degli eventi, in YAML")
    parser.add_argument("--events", help="eventi registrati in un ambiente di prova, in JSONL")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
