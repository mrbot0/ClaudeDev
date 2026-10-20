#!/usr/bin/env python3
"""req-lint.py: parole ambigue, verbi deboli, segnaposto e numeri senza unità (skill requirements-quality)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import config, paths, reqcheck, requirements, scheduler  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "req-lint"
VERSION = "1.0.0"
PARAMETER = "requirements.ambiguous_lexicon"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    doc = requirements.load(root, args.file)
    lexicon = config.load_parameters(root, scheduler.profile(root)).get(PARAMETER)
    if not isinstance(lexicon, list):
        raise AvtError("PARAMETER_INVALID", f"Il parametro {PARAMETER} deve essere un elenco",
                       status="error")
    found = reqcheck.lint(doc, lexicon)
    if found:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(found)} rilievi nel testo dei requisiti",
                      cap_details(found))
    return Result(TOOL, VERSION, Status.PASS, "Nessun rilievo nel testo dei requisiti", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="req-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("file")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
