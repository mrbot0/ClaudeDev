#!/usr/bin/env python3
"""eval-offline.py: calcola le metriche dalle predizioni e le confronta con soglie fissate in git e con la baseline."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import offlineeval, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "eval-offline"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = offlineeval.check(root, predictions=args.predictions, baseline=args.baseline, metrics=args.metrics,
                                               repeat=args.repeat)
    summary = {"pass": "Soglie superate, e il vantaggio sulla baseline non è un caso" if extra.get("baseline_chance") is not None else
               "Soglie superate, baseline battuta senza una prova che non sia un caso", "fail": "Valutazione non superata",
               "not_run": "Valutazione non conclusa"}[status]
    if extra["metrics"]:
        summary += f" ({extra['examples']} esempi, metriche fissate nel commit {extra['metrics_commit'][:12]})"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="eval-offline.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--predictions", required=True, help="CSV del modello: id, expected, predicted e, se serve, score")
    parser.add_argument("--baseline", required=True, help="CSV della baseline, sugli stessi esempi")
    parser.add_argument("--metrics", required=True, help="file YAML di soglie e metrica principale, già in un commit")
    parser.add_argument("--repeat", help="CSV di un secondo addestramento uguale")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
