#!/usr/bin/env python3
"""review-package.py: pacchetto di revisione di un task (skill wave-execution)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import briefs, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "review-package"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    out, counts = briefs.write_package(root, args.base, args.head, args.task)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Pacchetto di {args.task}: {counts['commits']} commit, {counts['files']} file",
                  [], extra={"path": str(out), **counts})


def main() -> int:
    parser = argparse.ArgumentParser(prog="review-package.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--task", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
