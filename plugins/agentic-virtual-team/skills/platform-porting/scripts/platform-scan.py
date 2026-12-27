#!/usr/bin/env python3
"""platform-scan.py: codice legato a un sistema operativo o a un'architettura."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, platformscan  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "platform-scan"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = platformscan.scan(root, args.path, args.targets)
    count = sum(extra["found"].values())
    summary = ("Nessuna dipendenza dalla piattaforma nei file letti" if status == "pass"
               else f"{count} occorrenze da valutare" if count else "Codice non letto, o non tutto")
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['files']} file letti, "
                  f"{extra['not_read_total']} in linguaggi non letti)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="platform-scan.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="cartella o file del codice")
    parser.add_argument("--targets", required=True, help="destinazioni: windows,linux,macos,x64,arm64")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
