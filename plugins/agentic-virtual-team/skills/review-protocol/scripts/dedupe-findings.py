#!/usr/bin/env python3
"""dedupe-findings.py: marca i rilievi aperti uguali come duplicati (skill review-protocol)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import config, findings, paths, scheduler  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "dedupe-findings"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    params = config.load_parameters(root, scheduler.profile(root))
    distance = params["findings.near_line_distance"]
    if isinstance(distance, bool) or not isinstance(distance, int) or distance < 0:
        raise AvtError("PARAMETER_INVALID",
                       f"findings.near_line_distance deve essere un intero >= 0, non {distance!r}")
    pairs, total, skipped = findings.dedupe_with_skips(root, args.task, args.wave, distance)
    scope = args.task or args.wave
    return Result(TOOL, VERSION, Status.PASS,
                  f"{total} duplicati marcati in {scope}", skipped,
                  extra={"pairs": pairs, "total": total})


def main() -> int:
    parser = argparse.ArgumentParser(prog="dedupe-findings.py", description=__doc__)
    parser.add_argument("--root")
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--task", metavar="Wnn-Tnn")
    scope.add_argument("--wave", metavar="Wnn")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
