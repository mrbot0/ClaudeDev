#!/usr/bin/env python3
"""gitleaks-adapter.py: cerca segreti con gitleaks nei file di un pacchetto di revisione, senza mai mostrarne il valore."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, sast  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "gitleaks-adapter"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = sast.scan_package(root, "gitleaks", Path(args.diff))
    return Result(TOOL, VERSION, Status(status), sast.summary("gitleaks", status, details, extra),
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="gitleaks-adapter.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan", help="controlla i file aggiunti o modificati del pacchetto")
    scan.add_argument("--diff", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
