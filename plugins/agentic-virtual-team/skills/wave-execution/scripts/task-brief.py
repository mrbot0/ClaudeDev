#!/usr/bin/env python3
"""task-brief.py: estrae il brief di un task dal file di wave (skill wave-execution)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import briefs, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "task-brief"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    out, details = briefs.write_brief(root, Path(args.wave_file), args.task)
    return Result(TOOL, VERSION, Status.PASS, f"Brief di {args.task} scritto in {out.name}",
                  details, extra={"path": str(out)})


def main() -> int:
    parser = argparse.ArgumentParser(prog="task-brief.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("wave_file")
    parser.add_argument("task")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
