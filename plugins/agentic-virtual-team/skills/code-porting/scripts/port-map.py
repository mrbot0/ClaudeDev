#!/usr/bin/env python3
"""port-map.py: nomi pubblici del sorgente senza un corrispondente nella destinazione."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, portmap  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "port-map"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = portmap.check(root, args.source, args.target, args.renames)
    summary = (f"{extra['matched']} nomi abbinati su {extra['source_symbols']}, {extra['missing']} mancanti, "
               f"{extra['ambiguous']} ambigui, {extra['extra']} in piu")
    if status == "not_run":
        summary = f"Confronto incompleto, vedi gli avvisi. Nella parte letta: {summary}"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="port-map.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--source", required=True, help="cartella o file del sorgente")
    parser.add_argument("--target", required=True, help="cartella o file della destinazione")
    parser.add_argument("--renames", help="YAML vecchio: nuovo, per i nomi cambiati di proposito")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
