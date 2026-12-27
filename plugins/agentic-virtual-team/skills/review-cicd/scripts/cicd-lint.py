#!/usr/bin/env python3
"""cicd-lint.py: actionlint, hadolint, tflint e checkov sui file dati, senza le configurazioni del progetto."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import cicd, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "cicd-lint"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = cicd.check(root, args.files)
    summary = {"pass": "Nessun problema", "fail": f"{extra['findings_total']} risultati",
               "error": "Uno strumento non ha dato un esito leggibile",
               "not_run": "Controllo non eseguito, o non su tutti i file"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['files']} file per gli strumenti, "
                  f"{len(extra['unchecked'])} non controllati)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="cicd-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--files", nargs="+", required=True, help="file della modifica, esistenti")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
