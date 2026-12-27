#!/usr/bin/env python3
"""manifest-lint.py: kubeconform, helm lint e hadolint su manifest, chart e Dockerfile."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import k8s, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "manifest-lint"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = k8s.lint(root, args.path, args.values)
    summary = {"pass": "Nessun problema", "fail": "Problemi in manifest, chart o Dockerfile",
               "error": "Uno strumento non ha dato un esito leggibile",
               "not_run": "Controllo non eseguito, o non su tutti i file"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['files']} file)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="manifest-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="file o cartella")
    parser.add_argument("--values", action="append", help="file dei valori per helm lint; ripetibile")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
