#!/usr/bin/env python3
"""module-order.py: ordine di porting dei moduli di una cartella, dal grafo degli import."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, portorder  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "module-order"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = portorder.order(root, args.path)
    summary = (f"{extra['files']} moduli in {len(extra['levels'])} livelli, "
               f"{extra['cycles']} gruppi da portare insieme")
    if status == "not_run":
        summary = f"Ordine non certo, vedi gli avvisi. Nella parte letta: {summary}"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="module-order.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="cartella del sorgente, dentro la radice")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
