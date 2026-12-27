#!/usr/bin/env python3
"""zap-run.py: scansione ZAP di un ambiente ammesso; `full` è attiva e vuole l'approvazione."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import dast, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "zap-run"
VERSION = "1.0.0"
SUMMARY = {"pass": "Scansione completata senza avvisi di rischio medio o alto",
           "fail": "Scansione completata con problemi", "error": "Scansione non riuscita",
           "not_run": "Scansione non eseguita"}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = dast.zap_run(root, args.url, args.mode, args.auth, args.approval)
    return Result(TOOL, VERSION, Status(status), SUMMARY[status], details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="zap-run.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--url", required=True, help="indirizzo di un ambiente in dast_allowlist")
    parser.add_argument("--mode", required=True, choices=sorted(dast.SCANS))
    parser.add_argument("--auth", help="YAML con value_env (variabile col valore) e header")
    parser.add_argument("--approval", help="APR-n dell'utente, obbligatoria con --mode full")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
