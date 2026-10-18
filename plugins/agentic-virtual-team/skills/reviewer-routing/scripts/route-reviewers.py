#!/usr/bin/env python3
"""route-reviewers.py: applica la tabella di routing a un diff (skill reviewer-routing)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import diffs, paths, routing  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "route-reviewers"
VERSION = "1.0.0"


def _csv(raw: str | None) -> set[str]:
    return {item.strip() for item in (raw or "").split(",") if item.strip()}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    diff_path = Path(args.diff)
    if not diff_path.is_file():
        message = f"Diff non trovato: {args.diff}"
        return Result(TOOL, VERSION, Status.FAIL, message,
                      [Detail("DIFF_NOT_FOUND", "error", message)])
    rules = routing.load_rules(root)
    text = diff_path.read_text(encoding="utf-8", errors="replace")
    out = routing.route(rules, diffs.parse(text, strict=True), _csv(args.tags), _csv(args.req_categories),
                        args.browser_tests)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{len(out['reviewers'])} revisori, {len(out['before'])} da eseguire prima",
                  [], extra=out)


def main() -> int:
    parser = argparse.ArgumentParser(prog="route-reviewers.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("route")
    p.add_argument("--diff", required=True)
    p.add_argument("--tags")
    p.add_argument("--req-categories")
    p.add_argument("--browser-tests", action="store_true")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
