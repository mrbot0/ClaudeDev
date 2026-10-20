#!/usr/bin/env python3
"""options-score.py: confronto pesato delle alternative (skill architecture-design)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import options, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "options-score"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    opts = options.load_yaml(root, args.options)
    weights = options.load_yaml(root, args.weights)
    data, found = options.score(opts, weights)
    details = cap_details(found)
    errors = [d for d in found if d.severity == "error"]
    if errors:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(errors)} problemi nelle valutazioni",
                      details, extra=data)
    best = ", ".join(data["best"])
    return Result(TOOL, VERSION, Status.PASS,
                  f"{len(data['scores'])} alternative confrontate: migliore {best}",
                  details, extra=data)


def main() -> int:
    parser = argparse.ArgumentParser(prog="options-score.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--options", required=True)
    parser.add_argument("--weights", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
