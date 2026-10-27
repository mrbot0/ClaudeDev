#!/usr/bin/env python3
"""pw-trace-summary.py: riassume uno zip di traccia Playwright (passo fallito, console, rete)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, playwright  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "pw-trace-summary"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    extra, details = playwright.trace_summary(root, args.trace)
    step = "passo fallito trovato" if extra["failed_step"] else "nessun passo fallito"
    return Result(TOOL, VERSION, Status.PASS,
                  f"Traccia letta: {step}, {extra['console_errors_total']} errori di console, "
                  f"{extra['failed_requests_total']} richieste fallite", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="pw-trace-summary.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--trace", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
