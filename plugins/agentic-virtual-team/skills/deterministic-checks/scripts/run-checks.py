#!/usr/bin/env python3
"""run-checks.py: controlli deterministici sui file cambiati (skill deterministic-checks)."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import checks, checks_target, checks_wave, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "run-checks"
VERSION = "1.0.0"


def handler(args) -> Result:
    level = args.level
    if args.wave is not None and level != 3:
        raise AvtError("ARGS_INVALID", "--wave vale solo con --level 3.")
    if args.target is not None and level != 4:
        raise AvtError("ARGS_INVALID", "--target vale solo con --level 4.")
    if level == 4 and args.files:
        raise AvtError("ARGS_INVALID", "Il livello 4 non accetta --files.")
    if level in (1, 2) and not args.files:
        raise AvtError("ARGS_INVALID",
                       f"Il livello {level} richiede --files"
                       + (" (o --from-hook)." if level == 1 else "."))
    if level == 4 and not args.target:
        raise AvtError("ARGS_INVALID", "Il livello 4 richiede --target <ambiente>.")
    root = paths.project_root(args.root)
    if level == 1:
        timeout = checks.timeout_from_env(os.environ)
        status, details, results = checks.run_level1(root, args.files, timeout)
    elif level == 2:
        timeout = checks.timeout_from_env(os.environ, default=checks_wave.LEVEL2_TIMEOUT_S)
        status, details, results = checks_wave.run_level2(root, args.files, timeout)
    elif level == 3:
        timeout = checks.timeout_from_env(os.environ, default=checks_wave.LEVEL3_TIMEOUT_S)
        status, details, results = checks_wave.run_level3(root, args.files, args.wave, timeout)
    else:
        timeout = checks.timeout_from_env(os.environ, default=checks_target.LEVEL4_TIMEOUT_S)
        status, details, results = checks_target.run_level4(root, args.target, timeout)
    summaries = {
        Status.PASS: f"Livello {level}: {len(results)} controlli superati",
        Status.FAIL: f"Livello {level}: controlli falliti",
        Status.ERROR: f"Livello {level}: strumenti in errore o oltre il tempo",
        Status.NOT_RUN: f"Livello {level}: controlli non eseguiti",
    }
    summary = summaries[status]
    if any(d.code == "TARGET_NOT_ALLOWED" for d in details):
        summary = f"Livello 4: destinazione {clip(args.target)} non ammessa, nessuno strumento avviato"
    extra = {"results": results}
    if level == 3 and args.wave is not None:
        extra["wave"] = args.wave
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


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
    p.add_argument("--wave")
    p.add_argument("--target")
    p.add_argument("--from-hook", action="store_true")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
