#!/usr/bin/env python3
"""commit-lint.py: messaggi di commit di un intervallo secondo Conventional Commits 1.0."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import commits, paths  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "commit-lint"
VERSION = "1.2.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    found = commits.read(root, args.base, args.head)
    if not found:
        text = "Nessun commit nell'intervallo"
        return Result(TOOL, VERSION, Status.NOT_RUN, text, [Detail("NO_COMMITS", "warning", text)],
                      extra={"commits": 0, "invalid": 0, "level": None})
    bad = commits.problems(found)
    level = None if bad else commits.level(found)
    summary = (f"{len(bad)} commit fuori formato su {len(found)}" if bad
               else f"{len(found)} commit in formato, cambio più alto: {level}")
    return Result(TOOL, VERSION, Status.FAIL if bad else Status.PASS, summary,
                  cap_details(bad or commits.squash_warnings(found)),
                  extra={"commits": len(found), "invalid": len(bad), "level": level})


def main() -> int:
    parser = argparse.ArgumentParser(prog="commit-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--from", dest="base", required=True, help="riferimento iniziale, escluso")
    parser.add_argument("--to", dest="head", default="HEAD", help="riferimento finale, compreso")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
