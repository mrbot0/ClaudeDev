#!/usr/bin/env python3
"""signature-check.py: firma del codice di un programma Windows o macOS."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import codesign, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "signature-check"
VERSION = "1.0.0"
_PRESENT = {True: "firma presente", False: "firma assente", None: "presenza della firma non nota"}
_VALID = {True: "valida", False: "non valida", None: "validità non controllata"}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = codesign.check(root, args.file)
    summary = _PRESENT[extra["signature_present"]]
    if extra["signature_present"] is not False:
        summary += f", {_VALID[extra['signature_valid']]}"
    if any(d.code == "CODESIGN_OTHER_SIGNER" for d in details):
        summary += " ma di un altro firmatario"
    return Result(TOOL, VERSION, Status(status), summary[0].upper() + summary[1:], details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="signature-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--file", required=True, help="programma, .msi o pacchetto .app")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
