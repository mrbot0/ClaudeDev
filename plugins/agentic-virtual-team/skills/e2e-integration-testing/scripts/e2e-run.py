#!/usr/bin/env python3
"""e2e-run.py: esegue una suite end-to-end di checks.e2e, dopo aver controllato l'ambiente."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import e2e, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "e2e-run"
VERSION = "1.0.0"


def _summary(status: str, extra: dict, details: list) -> str:
    name = f"Suite {extra['suite']} su {extra['environment']}"
    if status == "pass":
        return (f"{name}: {extra['passed']} test riusciti, {extra['skipped']} saltati, "
                f"{extra['flaky']} instabili")
    if status == "fail" and extra["failed"]:
        return f"{name}: {extra['failed']} test falliti"
    what = {"fail": "non superata", "error": "in errore"}.get(status, "non eseguita")
    first = details[0] if details else None
    return clip(f"{name}: {what}" + (f" ({first.code}: {first.message})" if first else ""), 300)


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = e2e.run(root, args.suite, args.env)
    return Result(TOOL, VERSION, Status(status), _summary(status, extra, details), details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="e2e-run.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--suite", required=True, help="nome di una suite di checks.e2e")
    parser.add_argument("--env", help="nome di un ambiente di environments (predefinito: dev)")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
