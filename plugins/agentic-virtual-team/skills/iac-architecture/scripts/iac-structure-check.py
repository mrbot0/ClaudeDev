#!/usr/bin/env python3
"""iac-structure-check.py: versioni, stato remoto, ambienti, etichette e segreti nei file Terraform/OpenTofu."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import iacstructure, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "iac-structure-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = iacstructure.check(root, args.path, args.env_dir, args.module_dir, args.tags)
    summary = {"pass": "Struttura conforme", "fail": "Struttura da correggere",
               "not_run": "Struttura non controllata, o non tutta"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['files']} file, "
                  f"{len(extra['environments'])} ambienti, {len(extra['modules'])} moduli)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="iac-structure-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="cartella del progetto IaC")
    parser.add_argument("--env-dir", default="ambienti", help="sottocartella degli ambienti")
    parser.add_argument("--module-dir", default="moduli", help="sottocartella dei moduli")
    parser.add_argument("--tags", default=iacstructure.DEFAULT_TAGS, help="etichette obbligatorie, con virgole")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
