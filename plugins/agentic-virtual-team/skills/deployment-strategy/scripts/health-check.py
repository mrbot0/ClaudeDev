#!/usr/bin/env python3
"""health-check.py: GET sui percorsi dichiarati di un ambiente, senza seguire reindirizzamenti."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import health, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "health-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = health.check(paths.project_root(args.root), args.env, args.endpoints,
                                          args.version, args.artifact or ())
    summary = {"pass": "Ambiente in salute", "fail": "Ambiente non in salute",
               "not_run": "Salute dell'ambiente non verificata"}[status]
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="health-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--env", required=True, help="nome di environments in project.yaml")
    parser.add_argument("--endpoints", help="YAML con endpoints: [{path, status}]")
    parser.add_argument("--version", help="con --artifact, in staging: registra l'esito smoke")
    parser.add_argument("--artifact", action="append", help="ripetibile, uno per artefatto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
