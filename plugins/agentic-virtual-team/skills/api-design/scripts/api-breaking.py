#!/usr/bin/env python3
"""api-breaking.py: modifiche incompatibili tra due contratti OpenAPI (skill api-design)."""
import argparse
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import openapi, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "api-breaking"
VERSION = "1.0.0"


def _oasdiff(root, old_doc, new_doc, old_arg, new_arg, oasdiff):
    """oasdiff solo su richiesta esplicita, in una cartella temporanea e mai con `$ref` non locali."""
    if not oasdiff:
        raise AvtError("TOOL_NOT_FOUND", "oasdiff non e installato: controllo non eseguito",
                       status="not_run")
    if openapi.has_external_refs(old_doc) or openapi.has_external_refs(new_doc):
        raise AvtError("EXTERNAL_REF_PRESENT",
                       "Un contratto ha $ref non locali: oasdiff non viene avviato",
                       status="not_run")
    argv = [oasdiff, "breaking", str(openapi.contract_path(root, old_arg).resolve()),
            str(openapi.contract_path(root, new_arg).resolve()), "-f", "json"]
    openapi.check_argv(argv)
    with tempfile.TemporaryDirectory() as work:
        text = openapi.run_tool(argv, cwd=work)
    return openapi.oasdiff_changes(text)


def handler(args) -> Result:
    root = paths.project_root(args.root)
    old_doc = openapi.load(root, args.old)
    new_doc = openapi.load(root, args.new)
    engine = "oasdiff" if args.engine == "oasdiff" else "internal"
    if engine == "oasdiff":
        changes = _oasdiff(root, old_doc, new_doc, args.old, args.new, shutil.which("oasdiff"))
    else:
        changes = openapi.breaking_internal(old_doc, new_doc)
    if not changes:
        return Result(TOOL, VERSION, Status.PASS, "Nessuna modifica incompatibile", [],
                      extra={"engine": engine, "changes": []})
    details = [Detail("BREAKING_CHANGE", "error", f"{c['rule']}: {c['detail']}",
                      f"{c['method']} {c['path']}".strip()) for c in changes]
    return Result(TOOL, VERSION, Status.FAIL, f"{len(changes)} modifiche incompatibili", details,
                  extra={"engine": engine, "changes": changes})


def main() -> int:
    parser = argparse.ArgumentParser(prog="api-breaking.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("--engine", choices=("auto", "internal", "oasdiff"), default="auto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
