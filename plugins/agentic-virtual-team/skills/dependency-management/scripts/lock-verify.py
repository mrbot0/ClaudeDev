#!/usr/bin/env python3
"""lock-verify.py: verifica che l'installazione dal lockfile sia riproducibile, senza installare."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import lockverify, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "lock-verify"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = lockverify.verify(paths.project_root(args.root))
    what = {Status.PASS: "Installazione riproducibile dal lockfile",
            Status.FAIL: "Installazione non riproducibile",
            Status.NOT_RUN: "Verifica non completa"}.get(status, "Verifica in errore")
    first = next((d for d in details if d.severity == "error"), details[0] if details else None)
    return Result(TOOL, VERSION, status,
                  clip(f"{what} ({first.code}: {first.message})", 300) if first else what, details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="lock-verify.py", description=__doc__)
    parser.add_argument("--root")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
