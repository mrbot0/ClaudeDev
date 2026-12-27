#!/usr/bin/env python3
"""registry-check.py: ultima versione stabile di un pacchetto dal registro pubblico (usa la rete)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, registries  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "registry-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = registries.check(root, args.ecosystem, args.package, args.public)
    summary = (f"{args.package}: ultima versione stabile {extra['latest_stable']}"
               if extra["latest_stable"] else f"{args.package}: nessuna versione stabile")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="registry-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--ecosystem", required=True, choices=registries.ECOSYSTEMS)
    parser.add_argument("--package", required=True, help="nome pubblico; per Maven gruppo:artefatto")
    parser.add_argument("--public", action="store_true",
                        help="hai trovato questo nome in una documentazione pubblica")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
