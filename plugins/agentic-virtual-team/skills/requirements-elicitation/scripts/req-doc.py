#!/usr/bin/env python3
"""req-doc.py: validazione del documento dei requisiti (skill requirements-elicitation)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, reqcheck, requirements  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "req-doc"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    doc = requirements.load(root, args.file)
    problems = reqcheck.validate(doc)
    extra = {"requirements": sum(r.kind == "REQ" for r in doc.requirements),
             "nfr": sum(r.kind == "NFR" for r in doc.requirements)}
    if problems:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(problems)} problemi nel documento dei requisiti",
                      cap_details(problems), extra=extra)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Documento valido: {extra['requirements']} requisiti, {extra['nfr']} non funzionali",
                  [], extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="req-doc.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate")
    p.add_argument("file")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
