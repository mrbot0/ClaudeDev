#!/usr/bin/env python3
"""run-checks.py: controlli deterministici sui file cambiati (skill deterministic-checks)."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import checks, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "run-checks"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.level != 1:
        return Result(TOOL, VERSION, Status.NOT_RUN,
                      f"Livello {args.level} non disponibile",
                      [Detail("LEVEL_NOT_AVAILABLE", "warning",
                              f"Il livello {args.level} è disponibile dal piano 1C.")])
    if not args.files:
        raise AvtError("ARGS_INVALID", "Il livello 1 richiede --files (o --from-hook).")
    timeout = float(os.environ.get("AVT_CHECK_TIMEOUT_S", 20))
    status, details, results = checks.run_level1(root, args.files, timeout)
    summaries = {
        Status.PASS: f"Livello 1: {len(results)} controlli superati",
        Status.FAIL: "Livello 1: controlli falliti",
        Status.ERROR: "Livello 1: strumenti in errore o oltre il tempo",
        Status.NOT_RUN: "Livello 1: controlli non eseguiti",
    }
    return Result(TOOL, VERSION, status, summaries[status], details,
                  extra={"results": results})


def _hook_main() -> int:
    try:
        text = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        out = checks.hook_response(text, os.environ)
    except Exception as exc:  # noqa: BLE001 - il hook non deve mai rompere la sessione
        print(f"run-checks --from-hook: {type(exc).__name__}: {exc}", file=sys.stderr)
        out = {}
    sys.stdout.buffer.write((json.dumps(out) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


def main() -> int:
    if "--from-hook" in sys.argv[1:]:
        return _hook_main()
    parser = argparse.ArgumentParser(prog="run-checks.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run")
    p.add_argument("--level", type=int, choices=[1, 2, 3, 4], required=True)
    p.add_argument("--files", nargs="+")
    p.add_argument("--from-hook", action="store_true")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
