#!/usr/bin/env python3
"""api-impl-check.py: ogni operazione del contratto ha una rotta nel codice e un test."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import apiimpl, openapi, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "api-impl-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    doc = openapi.load(root, args.contract)
    status, details, extra = apiimpl.check(root, doc, args.src, args.tests)
    total = extra["operations_total"]
    summary = "Nessuna operazione nel contratto" if not total else (
        f"{total} operazioni: {extra['implemented']} implementate "
        f"({extra['implemented_uncertain']} incerte), {extra['tested']} con test "
        f"({extra['tested_uncertain']} incerte)")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="api-impl-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--contract", required=True, help="contratto OpenAPI")
    parser.add_argument("--src", required=True, help="cartella dei sorgenti")
    parser.add_argument("--tests", required=True, help="cartella dei test; puo essere la stessa")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
