#!/usr/bin/env python3
"""rollback-plan-check.py: piano di rollback completo e provato in staging. Non esegue i suoi comandi."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, rollback  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "rollback-plan-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = rollback.check(paths.project_root(args.root), args.plan,
                                             args.artifact or ())
    summary = "Piano di rollback valido" if status == "pass" else "Piano di rollback non valido"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="rollback-plan-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--plan", required=True, help="piano di rollback in Markdown")
    parser.add_argument("--artifact", action="append",
                        help="registra l'esito rollback per questo artefatto; ripetibile")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
