#!/usr/bin/env python3
"""devcontainer-build.py: costruisce il devcontainer del progetto e ne prova l'avvio. Esegue ciò che il
progetto dichiara: con --inspect elenca soltanto le voci che toccano la macchina."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import devcontainer, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "devcontainer-build"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = devcontainer.check(paths.project_root(args.root), args.inspect)
    if args.inspect and status == Status.PASS:
        summary = (f"{extra['file']}: {len(details)} voci toccano la macchina dell'utente. Niente è "
                   "stato eseguito")
    elif status == Status.PASS:
        summary = f"{extra['file']}: costruzione e avvio di prova riusciti"
    else:
        first = next((d for d in details if d.code != "HOST_ACCESS"), None)
        summary = clip(f"Prova del devcontainer non superata: {first.message}" if first
                       else "Prova del devcontainer non superata", 300)
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="devcontainer-build.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--inspect", action="store_true",
                        help="legge il file ed elenca ciò che tocca la macchina, senza eseguire nulla")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
