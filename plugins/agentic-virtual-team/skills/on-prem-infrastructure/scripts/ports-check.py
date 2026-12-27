#!/usr/bin/env python3
"""ports-check.py: porte attese contro un rilievo già fatto (nmap, ss, Windows). Non apre connessioni."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, portscan  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "ports-check"
VERSION = "1.0.0"
_SUMMARY = {"pass": "Aperte solo le porte previste", "fail": "Porte diverse da quelle previste",
            "not_run": "Il rilievo non basta per dirlo"}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = portscan.check(root, args.expected, args.scan, args.format, args.host)
    return Result(TOOL, VERSION, Status(status), f"{_SUMMARY[status]} ({extra['hosts_total']} server)", details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="ports-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--expected", metavar="F", required=True, help="porte attese di ogni server, in YAML")
    parser.add_argument("--scan", metavar="F", required=True, help="il rilievo già fatto")
    parser.add_argument("--format", choices=portscan.FORMATS, required=True)
    parser.add_argument("--host", metavar="H", help="con ss e windows: il server che ha dato l'elenco")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
