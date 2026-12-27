#!/usr/bin/env python3
"""staleness.py: voci di conoscenza esterna scadute o senza data (solo lettura)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, staleness  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "staleness"
VERSION = "1.0.0"


def handler(args) -> Result:
    if args.max_age_days is not None and not 1 <= args.max_age_days <= 3650:
        raise AvtError("ARGS_INVALID", "--max-age-days: un intero da 1 a 3650")
    status, details, extra = staleness.check(paths.project_root(args.root), args.max_age_days)
    summary = {"pass": f"{extra['checked']} voci, nessuna scaduta",
               "fail": f"{len(extra['items'])} voci scadute su {extra['checked']} lette",
               "not_run": "Nessuna voce di conoscenza: la conoscenza esterna non è verificata"}[status]
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="staleness.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--max-age-days", type=int, help="di norma `knowledge.max_age_days`")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
