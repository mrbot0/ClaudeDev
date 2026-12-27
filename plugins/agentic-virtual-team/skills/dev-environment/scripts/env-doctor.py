#!/usr/bin/env python3
"""env-doctor.py: strumenti, versioni e server MCP richiesti da project.yaml."""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import envdoctor, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "env-doctor"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    home = Path(os.environ.get("AVT_HOME") or Path.home())
    status, details, extra = envdoctor.check(root, home)
    problems = [d for d in details if d.severity == "error"]
    if status == Status.PASS:
        summary = (f"Ambiente pronto: {len(extra['tools'])} strumenti e versioni, "
                   f"{len(extra['mcp'])} server MCP configurati")
    elif status == Status.NOT_RUN:
        summary = "Niente da controllare in project.yaml"
    else:
        summary = clip("Ambiente non pronto: " + "; ".join(d.message for d in problems[:5]), 400)
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="env-doctor.py", description=__doc__)
    parser.add_argument("--root")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
