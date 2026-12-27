#!/usr/bin/env python3
"""deps-check.py: manifest e lockfile allineati, dipendenze mancanti, inutilizzate, in conflitto o
ripetute."""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import depcheck, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "deps-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = depcheck.check(paths.project_root(args.root))
    codes = Counter(d.code for d in details if d.severity != "info")
    counted = ", ".join(f"{code} {n}" for code, n in sorted(codes.items()))
    what = {Status.PASS: "Dipendenze allineate", Status.FAIL: "Problemi nelle dipendenze",
            Status.NOT_RUN: "Controllo non completo"}.get(status, "Controllo in errore")
    summary = f"{what}: {counted}" if counted else what
    if codes["IMPORTS_NOT_CHECKED"] and extra["imports_not_checked"]:
        summary += f"; importazioni non controllate per {', '.join(extra['imports_not_checked'])}"
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="deps-check.py", description=__doc__)
    parser.add_argument("--root")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
