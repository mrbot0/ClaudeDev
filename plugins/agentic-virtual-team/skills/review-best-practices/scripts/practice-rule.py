#!/usr/bin/env python3
"""practice-rule.py: prova con Semgrep la regola di una pratica del catalogo e ne scrive l'esito."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, practice_rules  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "practice-rule"
VERSION = "1.0.0"


def handler(args) -> Result:
    practice_rules.check_bpr(args.practice)
    root = paths.project_root(args.root)
    tested, details = practice_rules.test_rule(root, args.practice)
    extra = {"practice": args.practice, "rule_tested": tested}
    if tested is None:
        return Result(TOOL, VERSION, Status.NOT_RUN,
                      f"{args.practice}: semgrep assente, regola non provata", details,
                      extra=extra)
    if tested:
        return Result(TOOL, VERSION, Status.PASS,
                      f"{args.practice}: regola provata, rule_tested: true", details,
                      extra=extra)
    why = ("la regola non è valida" if any(d.code == "RULE_INVALID" for d in details)
           else "la regola non distingue gli esempi")
    return Result(TOOL, VERSION, Status.FAIL, f"{args.practice}: {why}, rule_tested: false",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="practice-rule.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate", help="prova la regola scritta in rule_file")
    gen.add_argument("--practice", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
