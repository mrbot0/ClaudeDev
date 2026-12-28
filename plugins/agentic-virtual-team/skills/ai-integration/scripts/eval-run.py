#!/usr/bin/env python3
"""eval-run.py: esegue un set di valutazione di un componente AI, con soglie per gruppo e tetto di spesa."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import aieval, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "eval-run"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = aieval.evaluate(root, args.set, dry_run=args.dry_run)
    if not extra:
        summary = "Nessuna chiamata: il set contiene dati personali"
    else:
        head = {"pass": "Soglie superate e costo entro il limite", "fail": "Valutazione non superata",
                "error": "Valutazione interrotta da un errore del comando",
                "not_run": "Valutazione non eseguita, o non completa"}[status]
        calls, cost = extra["calls"], extra["cost"]
        spent = f"spesi {aieval.written(cost['total'])} {cost['currency']}" if calls["done"] else \
            f"nel caso peggiore costa {aieval.written(cost['worst_case'])} {cost['currency']}"
        unknown = " più una chiamata di costo ignoto" if cost["unknown_calls"] else ""
        left = "registro della spesa illeggibile" if cost["remaining"] is None else \
            f"restano {aieval.written(cost['remaining'])} su {aieval.written(cost['max_total_cost'])}"
        summary = (f"{head} ({calls['done']} chiamate su {calls['planned']}, {spent}{unknown}, {left}, prezzi del "
                   f"{cost['prices_date']})")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="eval-run.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--set", required=True, help="nome della valutazione in ai.evals di project.yaml")
    parser.add_argument("--dry-run", action="store_true", help="solo controlli e costo massimo, nessuna chiamata")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
