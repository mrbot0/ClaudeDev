#!/usr/bin/env python3
"""flow-halt.py: ferma il flusso, lo mostra o lo fa ripartire con il sì dell'utente (skill oversight)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import oversight, paths  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "flow-halt"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "clear":
        view = oversight.clear_halt(root, args.approval)
        return Result(TOOL, VERSION, Status.PASS, f"Fermo tolto con {args.approval}: {view['reason']}",
                      [], extra={"halted": False})
    view = (oversight.set_halt(root, args.code, args.reason) if args.command == "set"
            else oversight.halt_view(root))
    if view is None:
        return Result(TOOL, VERSION, Status.PASS, "Il flusso non è fermo", [], extra={"halted": False})
    message = f"Flusso fermo: {view['reason']}"
    return Result(TOOL, VERSION, Status.PASS, message,
                  [Detail("FLOW_HALTED", "warning", message, "halt.json"),
                   *oversight.halt_problems(root)],
                  extra={"halted": True, "set_at": view["set_at"], "lines": view["lines"],
                         "facts": list(view["facts"].values())})


def main() -> int:
    parser = argparse.ArgumentParser(prog="flow-halt.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("set")
    p.add_argument("--code", required=True)
    p.add_argument("--reason", required=True)
    sub.add_parser("status")
    p = sub.add_parser("clear")
    p.add_argument("--approval", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
