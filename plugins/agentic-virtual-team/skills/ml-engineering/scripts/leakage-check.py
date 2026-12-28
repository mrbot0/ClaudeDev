#!/usr/bin/env python3
"""leakage-check.py: cerca nei file le fughe di dati tra addestramento, validazione e prova."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import leakage, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "leakage-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = leakage.check(
        root, train=args.train, test=args.test, validation=args.validation, target=args.target, keys=args.key or [],
        groups=args.group or [], times=args.time, ignore=args.ignore)
    doubts = sum(d.code == "LEAKAGE_SUSPECTED" for d in details)
    clean = f"Nessuna fuga dimostrata, {doubts} {'sospetto' if doubts == 1 else 'sospetti'} da spiegare" if doubts else "Nessuna fuga visibile nei file"
    summary = {"pass": clean, "fail": "Sospetta fuga di dati",
               "not_run": "Fughe non verificate del tutto"}[status]
    rows = ", ".join(f"{name} {count}" for name, count in extra["rows"].items())
    return Result(TOOL, VERSION, Status(status), f"{summary} (righe: {rows})", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="leakage-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--train", required=True, help="CSV di addestramento")
    parser.add_argument("--test", required=True, help="CSV di prova")
    parser.add_argument("--validation", help="CSV di validazione")
    parser.add_argument("--target", required=True, help="colonna del risultato da prevedere")
    parser.add_argument("--key", action="append", help="colonna con un valore diverso per ogni riga (ripetibile: ognuna si giudica da sola)")
    parser.add_argument("--group", action="append", help="colonna della persona o dell'oggetto a cui appartengono più righe (ripetibile)")
    parser.add_argument("--time", help="colonna con la data dell'esempio")
    parser.add_argument("--ignore", action="append", help="colonna che il modello non usa (ripetibile)")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
