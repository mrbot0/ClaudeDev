#!/usr/bin/env python3
"""license-check.py: compatibilità della licenza di una dipendenza con quella del progetto."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import licenses, paths  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "license-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    paths.project_root(args.root)
    found = licenses.compare(args.license, args.project_license)
    pair = f"{clip(args.license) or '(vuota)'} in un progetto {clip(args.project_license)}"
    notes = "; ".join(found.notes)
    details = []
    if found.verdict == licenses.INCOMPATIBLE:
        details.append(Detail("LICENSE_INCOMPATIBLE", "error", f"{pair}: {notes}"))
    elif found.verdict == licenses.UNKNOWN:
        details.append(Detail("LICENSE_UNKNOWN", "error", f"{pair}: {notes}"))
    word = {licenses.COMPATIBLE: "compatibile", licenses.INCOMPATIBLE: "incompatibile",
            licenses.UNKNOWN: "non riconosciuta"}[found.verdict]
    return Result(TOOL, VERSION, Status.FAIL if details else Status.PASS, f"{pair}: {word}", details,
                  extra={"verdict": found.verdict, "notes": list(found.notes)})


def main() -> int:
    parser = argparse.ArgumentParser(prog="license-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--license", required=True, help="espressione SPDX della dipendenza")
    parser.add_argument("--project-license", required=True,
                        help="espressione SPDX del progetto, o `proprietary`")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
