#!/usr/bin/env python3
"""alert-rules.py: regole di allarme valide per promtool, ognuna con il suo runbook."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, slo  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "alert-rules"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = slo.check_rules(paths.project_root(args.root), args.rules)
    summary = {Status.PASS: f"{extra['alerts']} allarmi validi e con runbook",
               Status.FAIL: "Regole non valide o senza runbook",
               Status.ERROR: "Controllo non riuscito",
               Status.NOT_RUN: "Regole non controllate, o non tutte"}[status]
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="alert-rules.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--rules", required=True, help="file o cartella delle regole di Prometheus")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
