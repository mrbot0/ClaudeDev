#!/usr/bin/env python3
"""openapi-lint.py: controllo dei contratti OpenAPI (skill api-design)."""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import openapi, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "openapi-lint"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    doc = openapi.load(root, args.contract)
    spectral = shutil.which("spectral")
    engine = args.engine
    if engine == "auto":
        engine = "spectral" if spectral else "internal"
    elif engine == "spectral" and not spectral:
        raise AvtError("TOOL_NOT_FOUND", "spectral non e installato: controllo non eseguito",
                       status="not_run")
    if engine == "spectral":
        argv = [spectral, "lint", str(openapi.contract_path(root, args.contract)), "-f", "json"]
        details = openapi.spectral_details(openapi.run_tool(argv))
    else:
        details = openapi.lint_internal(doc)
    blocking = [d for d in details if d.severity == "error"]
    warnings = len(details) - len(blocking)
    if blocking:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"{len(blocking)} problemi nel contratto ({warnings} avvisi)",
                      details, extra={"engine": engine})
    return Result(TOOL, VERSION, Status.PASS, f"Contratto valido ({warnings} avvisi)",
                  details, extra={"engine": engine})


def main() -> int:
    parser = argparse.ArgumentParser(prog="openapi-lint.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("contract")
    parser.add_argument("--engine", choices=("auto", "internal", "spectral"), default="auto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
