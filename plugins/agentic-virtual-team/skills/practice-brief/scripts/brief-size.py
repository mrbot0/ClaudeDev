#!/usr/bin/env python3
"""brief-size.py: controlla che il brief delle buone pratiche resti entro practice_brief.max_lines."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, practices  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "brief-size"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    limit = practices.max_lines(root)
    path = practices.input_path(root, args.file)
    lines = practices.count_lines(path)
    details = practices.size_details(lines, limit, path.name)
    extra = {"lines": lines, "max_lines": limit}
    if details:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"Brief troppo lungo: {lines} righe su {limit}", details, extra=extra)
    return Result(TOOL, VERSION, Status.PASS, f"Brief entro il limite: {lines} righe su {limit}",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="brief-size.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--file", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
