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
    if args.level not in (1, 2):
        return Result(TOOL, VERSION, Status.NOT_RUN,
                      f"Livello {args.level} non disponibile",
                      [Detail("LEVEL_NOT_AVAILABLE", "warning",
                              f"Il livello {args.level} non è ancora disponibile.")])
    if not args.files:
        raise AvtError("ARGS_INVALID",
                       f"Il livello {args.level} richiede --files"
                       + (" (o --from-hook)." if args.level == 1 else "."))
    if args.level == 1:
        timeout = checks.timeout_from_env(os.environ)
        status, details, results = checks.run_level1(root, args.files, timeout)
    else:
        timeout = checks.timeout_from_env(os.environ, default=checks.LEVEL2_TIMEOUT_S)
        status, details, results = checks.run_level2(root, args.files, timeout)
    level = args.level
    summaries = {
        Status.PASS: f"Livello {level}: {len(results)} controlli superati",
        Status.FAIL: f"Livello {level}: controlli falliti",
        Status.ERROR: f"Livello {level}: strumenti in errore o oltre il tempo",
        Status.NOT_RUN: f"Livello {level}: controlli non eseguiti",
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
