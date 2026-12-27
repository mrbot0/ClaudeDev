#!/usr/bin/env python3
"""diff-harness.py: esegue vecchio e nuovo modulo sugli stessi ingressi e confronta uscite e codici."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import equivalence, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "diff-harness"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = equivalence.run(root, args.module, args.inputs, args.normalize)
    summary = {"pass": "Nessuna differenza nei casi eseguiti",
               "fail": "Il nuovo si comporta in modo diverso dal vecchio",
               "not_run": "Equivalenza non dimostrata"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} (modulo {args.module})", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="diff-harness.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--module", required=True, help="nome in porting.modules di project.yaml")
    parser.add_argument("--inputs", required=True, help="cartella con un file per caso, passato su stdin")
    parser.add_argument("--normalize", help="file YAML delle regole di normalizzazione")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
