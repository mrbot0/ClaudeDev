#!/usr/bin/env python3
"""postmortem-check.py: sezioni del postmortem, orari con il fuso, azioni con responsabile e scadenza."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import incidents, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "postmortem-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = incidents.postmortem(root, args.file)
    summary = "Postmortem completo" if status == "pass" else "Postmortem da completare"
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['actions']} azioni)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="postmortem-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("file", help="postmortem in Markdown")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
