#!/usr/bin/env python3
"""pii-scan.py: dati personali in file e cartelle; il valore trovato non si mostra mai."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, piiscan  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "pii-scan"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = piiscan.scan(root, args.path)
    summary = f"{extra['files']} file controllati, {sum(extra['found'].values())} dati personali"
    if status == "not_run":
        summary += ": controllo incompleto, non vale come successo"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="pii-scan.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, nargs="+", help="file o cartelle del progetto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
