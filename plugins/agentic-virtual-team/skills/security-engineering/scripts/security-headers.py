#!/usr/bin/env python3
"""security-headers.py: valore delle intestazioni di sicurezza di una pagina, solo su un indirizzo
ammesso da dast_allowlist e mai in produzione."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import headers, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "security-headers"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = headers.check(root, args.url)
    summary = {"pass": "Intestazioni di sicurezza adeguate",
               "fail": "Intestazioni di sicurezza assenti o deboli",
               "not_run": "Intestazioni della pagina non verificate"}[status]
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="security-headers.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--url", required=True, help="pagina di un ambiente del progetto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
