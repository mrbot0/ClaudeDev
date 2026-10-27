#!/usr/bin/env python3
"""bundle-size.py: peso gzip dei file .js, .mjs e .css di una cartella di build rispetto al
limite (--limit-kb o il parametro frontend.bundle_max_kb)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import bundle, paths  # noqa: E402
from avt.text import clip  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "bundle-size"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    extra, details = bundle.measure(root, args.build, args.limit_kb)
    skipped = sum(1 for d in details if d.code == "FILE_SKIPPED")
    note = f", {skipped} voci saltate" if skipped else ""
    if not extra["files_total"]:  # niente misurato non e mai un successo
        return Result(TOOL, VERSION, Status.NOT_RUN,
                      f"Nessun file del bundle misurato sotto {clip(args.build)}{note}",
                      details, extra=extra)
    if any(d.severity == "error" for d in details):
        return Result(TOOL, VERSION, Status.FAIL,
                      f"Bundle di {extra['total_kb']} KB gzip oltre il limite di "
                      f"{extra['limit_kb']} KB ({extra['files_total']} file{note})",
                      details, extra=extra)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Bundle di {extra['total_kb']} KB gzip entro il limite di "
                  f"{extra['limit_kb']} KB ({extra['files_total']} file{note})",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="bundle-size.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--build", required=True)
    parser.add_argument("--limit-kb", type=float)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
