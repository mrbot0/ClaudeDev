#!/usr/bin/env python3
"""practice-brief.py: scrive il brief delle buone pratiche di una wave per un linguaggio."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, practices  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "practice-brief"
VERSION = "1.0.0"


def handler(args) -> Result:
    practices.check_wave(args.wave)
    practices.check_lang(args.lang)
    root = paths.project_root(args.root)
    out, details = practices.brief(root, args.wave, args.lang)
    chosen = practices.brief_ids(out.read_text(encoding="utf-8"))
    extra = {"file": out.relative_to(root).as_posix(), "practices": chosen}
    return Result(TOOL, VERSION, Status.PASS,
                  f"Brief scritto con {len(chosen)} pratiche: {extra['file']}", details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="practice-brief.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--wave", required=True)
    parser.add_argument("--lang", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
