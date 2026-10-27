#!/usr/bin/env python3
"""pw-flaky.py: ripete i test Playwright indicati e calcola il tasso di successo di ciascuno."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, playwright  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "pw-flaky"
VERSION = "1.0.0"
MAX_LISTED = 1000


def handler(args) -> Result:
    root = paths.project_root(args.root)
    tests = [t.strip() for t in args.tests.split(",") if t.strip()]
    stats: dict = {}
    status, results, details = playwright.flaky(root, tests, args.repeat, stats)
    repeat, threshold = playwright.flaky_settings(root, args.repeat)  # gia controllati
    outside = stats.get("errors_outside_tests", 0)
    extra = {"repeat": repeat, "threshold": threshold, "errors_outside_tests": outside,
             "tests": results[:MAX_LISTED], "tests_total": len(results)}
    flaky = sum(1 for d in details if d.code == "FLAKY")
    broken = sum(1 for d in details if d.code == "TESTS_FAILED")
    if status == "pass":
        summary = f"{len(results)} test stabili su {repeat} ripetizioni"
    elif status == "fail":
        summary = (f"{flaky} test instabili e {broken} sempre falliti su {len(results)}"
                   + (f"; {outside} errori fuori dai test" if outside else ""))
    else:
        first = details[0] if details else None
        reason = f"{first.code}: {first.message}" if first else status
        what = "strumento in errore" if status == "error" else "test non eseguiti"
        summary = clip(f"Playwright: {what} ({reason})", 300)
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="pw-flaky.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--tests", required=True,
                        help="test separati da virgola: file, file:riga o parte del percorso")
    parser.add_argument("--repeat", type=int)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
