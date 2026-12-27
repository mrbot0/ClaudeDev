#!/usr/bin/env python3
"""advisories.py: vulnerabilità note delle dipendenze di un manifest, con osv-scanner (usa la rete)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import advisories, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "advisories"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = advisories.check(paths.project_root(args.root), args.manifest)
    if status == Status.FAIL:
        summary = f"{len(extra['vulnerable']) or 'Una o più'} vulnerabilità note"
    elif status == Status.PASS:
        summary = "Nessuna vulnerabilità nota"
    else:
        summary = f"Vulnerabilità non controllate: {details[0].message}"
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="advisories.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--manifest", required=True, help="manifest o lockfile nel progetto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
