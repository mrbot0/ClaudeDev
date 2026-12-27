#!/usr/bin/env python3
"""triage-rules.py: area e priorità proposte per ogni segnalazione secondo le regole del progetto."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, support  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "triage-rules"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = support.triage(root, args.reports, args.rules)
    return Result(TOOL, VERSION, Status(status), f"{extra['reports']} proposte, {extra['undecided']} da "
                  "decidere a mano", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="triage-rules.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--reports", required=True, help="segnalazioni in YAML o JSON")
    parser.add_argument("--rules", required=True, help="regole in YAML: aree, impatto, diffusione")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
