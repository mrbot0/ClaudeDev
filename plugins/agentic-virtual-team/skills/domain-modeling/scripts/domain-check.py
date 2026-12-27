#!/usr/bin/env python3
"""domain-check.py: chiavi, relazioni, glossario e invarianti del modello del dominio."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import domainmodel, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "domain-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = domainmodel.check(root, args.model, args.glossary)
    errors = sum(d.severity == "error" for d in details)
    summary = (f"Modello coerente: {extra['entities']} entità, {extra['aggregates']} aggregati, "
               f"{extra['invariants']} invarianti" if status == "pass" else f"{errors} problemi nel modello")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="domain-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--model", required=True, help="modello del dominio (Markdown)")
    parser.add_argument("--glossary", required=True, help="documento dei requisiti con «## Glossario»")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
