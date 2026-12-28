#!/usr/bin/env python3
"""totals-reconcile.py: i totali di un modello analitico confrontati con la fonte, gruppo per gruppo."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, reconcile  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "totals-reconcile"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = reconcile.run(
        root, args.model, args.source, args.metrics, model_null=args.model_null, source_null=args.source_null,
        model_decimal=args.model_decimal, source_decimal=args.source_decimal)
    near = sum(item["within_tolerance"] or 0 for item in extra["metrics"])
    summary = {"pass": "Totali uguali alla fonte", "fail": "Totali diversi, o metriche non confrontabili",
               "not_run": "Totali non confrontati, o non tutti"}[status]
    if status == "pass" and any(item["total_equal"] is False for item in extra["metrics"]):
        summary = "Gruppi uguali alla fonte entro la tolleranza, un totale generale no"
    summary += f" ({len(extra['metrics'])} metriche"
    summary += f"; {near} gruppi diversi entro la tolleranza)" if near else ")"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="totals-reconcile.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--model", required=True, help="modello analitico: file SQLite, o cartella con un <tabella>.csv per tabella")
    parser.add_argument("--source", required=True, help="come --model, per la fonte")
    parser.add_argument("--metrics", required=True, nargs="+", help="tutti i file che definiscono metriche, in YAML")
    for side in ("model", "source"):
        parser.add_argument(f"--{side}-null", help="testo che nei CSV vuol dire NULL, tra virgolette: '\\N'")
        parser.add_argument(f"--{side}-decimal", choices=(".", ","), help="separatore decimale dei numeri scritti come testo")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
