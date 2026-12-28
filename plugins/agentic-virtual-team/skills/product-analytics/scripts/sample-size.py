#!/usr/bin/env python3
"""sample-size.py: quante unità servono a un esperimento, e per quanti giorni, prima di avviarlo."""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, samplesize  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "sample-size"
VERSION = "1.0.0"


def number(text: str) -> float:
    """Un numero con il punto decimale: niente `nan`, `inf`, virgole o segni."""
    if not re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,15})?", text):
        raise argparse.ArgumentTypeError("serve un numero positivo con il punto decimale, per esempio 0.05")
    return float(text)


def handler(args) -> Result:
    paths.project_root(args.root)
    status, extra, details = samplesize.plan(
        args.metric, baseline=args.baseline, sd=args.sd, mde=args.mde, mde_relative=args.mde_relative, alpha=args.alpha,
        power=args.power, variants=args.variants, metrics=args.metrics, daily=args.daily, share=args.share)
    summary = f"{extra['n_per_group']} unità per gruppo, {extra['total']} in {extra['groups']} gruppi"
    summary += (f"; {extra['days']} giorni, {extra['days_full_weeks']} a settimane intere" if extra["days"]
                else "; durata non calcolata")
    if status == "not_run":
        summary = f"Numero solo indicativo, l'approssimazione non vale: {summary}"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="sample-size.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--metric", required=True, choices=samplesize.METRICS, help="proporzione (conversione) o media")
    parser.add_argument("--baseline", type=number, help="valore di oggi; per una proporzione da 0 a 1")
    parser.add_argument("--sd", type=number, help="deviazione standard misurata, solo per una media")
    parser.add_argument("--mde", type=number, help="effetto minimo che interessa, in valore assoluto (0.02: da 10%% a 12%%)")
    parser.add_argument("--mde-relative", type=number, help="lo stesso, come quota di --baseline (0.2: da 10%% a 12%%)")
    parser.add_argument("--alpha", type=number, default=0.05, help="rischio di falso positivo, due code (0.05)")
    parser.add_argument("--power", type=number, default=0.8, help="probabilità di vedere l'effetto, se c'è (0.8)")
    parser.add_argument("--variants", type=int, default=1, help="varianti confrontate con il controllo (1)")
    parser.add_argument("--metrics", type=int, default=1, help="metriche che decidono l'esito (1)")
    parser.add_argument("--daily", type=int, help="unità nuove al giorno che possono entrare nell'esperimento")
    parser.add_argument("--share", type=number, help="quota di --daily assegnata all'esperimento (1)")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
