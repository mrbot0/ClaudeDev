#!/usr/bin/env python3
"""api-surface-diff.py: differenze di interfaccia tra due contratti OpenAPI o due cartelle Python."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import apisurface, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "api-surface-diff"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = apisurface.check(root, args.old, args.new)
    what = "operazioni" if extra["engine"] == "openapi" else "firme"
    summary = {"pass": "Interfaccia conservata", "fail": "L'interfaccia e cambiata",
               "not_run": "Interfaccia non confrontata, o non tutta: vedi gli avvisi"}[status]
    if "hint" in extra:
        summary += f". {extra['hint']}"
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['compared']} {what} confrontate)",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="api-surface-diff.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--old", required=True, help="contratto o cartella Python del sorgente")
    parser.add_argument("--new", required=True, help="contratto o cartella Python della destinazione")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
