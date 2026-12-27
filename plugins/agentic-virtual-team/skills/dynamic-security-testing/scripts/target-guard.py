#!/usr/bin/env python3
"""target-guard.py: dice se un indirizzo si può scansionare (in dast_allowlist, mai produzione)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import checks_target, paths  # noqa: E402
from avt.redact import redact  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "target-guard"
VERSION = "1.0.0"


def handler(args) -> Result:
    url = checks_target.check_url(paths.project_root(args.root), args.url)
    return Result(TOOL, VERSION, Status.PASS, "Indirizzo ammesso", extra={"url": clip(redact(url))})


def main() -> int:
    parser = argparse.ArgumentParser(prog="target-guard.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--url", required=True, help="indirizzo da controllare")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
