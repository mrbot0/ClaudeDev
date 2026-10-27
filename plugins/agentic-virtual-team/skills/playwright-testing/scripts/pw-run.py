#!/usr/bin/env python3
"""pw-run.py: esegue i test Playwright del progetto e normalizza il report JSON."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, playwright  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "pw-run"
VERSION = "1.0.0"


def _summary(status: str, counts: dict, details: list) -> str:
    total = sum(counts[k] for k in ("passed", "failed", "skipped", "flaky"))
    if status == "pass":
        return (f"{counts['passed']} test riusciti su {total} ({counts['skipped']} saltati, "
                f"{counts['flaky']} riusciti solo al nuovo tentativo)")
    if status == "fail":
        outside = counts["errors_outside_tests"]
        return (f"{counts['failed']} test falliti su {total}"
                + (f"; {outside} errori fuori dai test" if outside else ""))
    first = details[0] if details else None
    reason = f"{first.code}: {first.message}" if first else status
    what = "strumento in errore" if status == "error" else "test non eseguiti"
    return clip(f"Playwright: {what} ({reason})", 300)


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, counts, details = playwright.run(root, args.grep, args.project)
    return Result(TOOL, VERSION, Status(status), _summary(status, counts, details), details,
                  extra=counts)


def main() -> int:
    parser = argparse.ArgumentParser(prog="pw-run.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--grep")
    parser.add_argument("--project")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
