#!/usr/bin/env python3
"""budget.py: consumo dei token, stima per flusso e controllo del budget (skill budget-control)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import budget, paths  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "budget"
VERSION = "1.0.0"


def _add(root, args) -> Result:
    out = budget.add(root, args.agent, args.task, args.tokens, args.model)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Registrati {args.tokens} token per {args.agent} su {args.task}: "
                  f"{out['total']}/{out['budget']} ({out['percent']}%)", [], extra=out)


def _estimate(root, args) -> Result:
    est, details = budget.estimate(root, args.flow)
    return Result(TOOL, VERSION, Status.PASS,
                  f"Stima del flusso {args.flow}: {est['total']} token "
                  f"({est['percent']}% del budget)", details, extra=est)


def _report(root, args) -> Result:
    rep = budget.report(root, args.phase, args.wave)
    return Result(TOOL, VERSION, Status.PASS, f"Consumo registrato: {rep['total']} token", [],
                  extra=rep)


def _check(root, args) -> Result:
    st = budget.status(root)
    summary = f"Budget: {st['total']}/{st['budget']} token ({st['percent']}%)"
    if st["total"] > st["budget"]:
        return Result(TOOL, VERSION, Status.FAIL, f"Budget superato. {summary}",
                      [Detail("BUDGET_EXCEEDED", "error",
                              f"Consumati {st['total']} token su {st['budget']}.")], extra=st)
    details = []
    if st["tight"]:
        details.append(Detail("BUDGET_WARNING", "warning",
                              f"Consumato il {st['percent']}% del budget: budget stretto."))
    return Result(TOOL, VERSION, Status.PASS, summary, details, extra=st)


HANDLERS = {"add": _add, "estimate": _estimate, "report": _report, "check": _check}


def handler(args) -> Result:
    return HANDLERS[args.command](paths.project_root(args.root), args)


def main() -> int:
    parser = argparse.ArgumentParser(prog="budget.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add")
    p.add_argument("--agent", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--tokens", required=True, type=int)
    p.add_argument("--model")
    p = sub.add_parser("estimate")
    p.add_argument("--flow", required=True)
    p = sub.add_parser("report")
    p.add_argument("--phase")
    p.add_argument("--wave")
    sub.add_parser("check")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
