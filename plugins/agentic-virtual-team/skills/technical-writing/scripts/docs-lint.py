#!/usr/bin/env python3
"""docs-lint.py: collegamenti interni e markdownlint sulle pagine Markdown; i collegamenti esterni non si aprono."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, userdocs  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "docs-lint"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = userdocs.lint(root, args.path)
    summary = {"pass": "Pagine a posto", "fail": "Pagine da correggere",
               "error": "markdownlint non ha dato un esito leggibile",
               "not_run": "Controllo non eseguito, o non completo"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['pages']} pagine, {extra['links']} "
                  f"collegamenti, {extra['external_links']} esterni non aperti)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="docs-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="cartella o pagina Markdown")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
