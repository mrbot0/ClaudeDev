#!/usr/bin/env python3
"""pipeline-lint.py: actionlint per GitHub e struttura YAML per tutte le piattaforme."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, pipelines  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "pipeline-lint"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = pipelines.lint(root, args.path, args.platform)
    summary = {"pass": "Nessun problema", "fail": "Problemi nella pipeline",
               "error": "actionlint non ha dato un esito leggibile",
               "not_run": "Controllo non eseguito, o solo parziale"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({len(extra['files'])} file)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="pipeline-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="file della pipeline o cartella")
    parser.add_argument("--platform", choices=pipelines.PLATFORMS, help="se il nome del file non la dice")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
