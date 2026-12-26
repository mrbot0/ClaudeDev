#!/usr/bin/env python3
"""attribute-escapes.py: attribuisce i difetti sfuggiti (skill team-evaluation)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import metrics, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "attribute-escapes"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    path = Path(args.defects)
    if not path.is_absolute():
        path = root / path
    attributions, details = metrics.attribute(root, metrics.load_defects(path))
    extra = {"attributions": attributions}
    if args.record:
        extra["recorded"] = metrics.record(root, attributions).relative_to(root).as_posix()
    return Result(TOOL, VERSION, Status.PASS,
                  f"{len(attributions) - len(details)} difetti attribuiti su {len(attributions)}",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="attribute-escapes.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--defects", required=True)
    parser.add_argument("--record", action="store_true",
                        help="registra le attribuzioni in stato/difetti-attribuiti.json")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
