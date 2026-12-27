#!/usr/bin/env python3
"""installer-test.py: installa, verifica, aggiorna e toglie un programma, solo in un ambiente usa e getta."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import installertest, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "installer-test"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = installertest.check(root)
    summary = {"pass": "Installazione, aggiornamento e disinstallazione riusciti",
               "fail": "Installer da correggere", "error": "Prova interrotta",
               "not_run": "Installer non provato, o non tutto"}[status]
    done = ", ".join(s["step"] for s in extra["steps"]) or "nessuno"
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['system']}; passi eseguiti: {done})", details,
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="installer-test.py", description=__doc__)
    parser.add_argument("--root")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
