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


def _oasdiff(old_doc, new_doc, oasdiff):
    """oasdiff solo su richiesta esplicita, in una cartella temporanea e mai con `$ref` non locali."""
    if not oasdiff:
        raise AvtError("TOOL_NOT_FOUND", "oasdiff non e installato: controllo non eseguito",
                       status="not_run")
    if openapi.has_external_refs(old_doc) or openapi.has_external_refs(new_doc):
        raise AvtError("EXTERNAL_REF_PRESENT",
                       "Un contratto ha $ref non locali: oasdiff non viene avviato",
                       status="not_run")
    with tempfile.TemporaryDirectory() as work:
        # lo strumento legge solo copie JSON dei documenti gia validati, mai i file dell'utente
        old_copy = openapi.write_canonical(old_doc, work, "old.json")
        new_copy = openapi.write_canonical(new_doc, work, "new.json")
        argv = [oasdiff, "breaking", str(old_copy), str(new_copy), "-f", "json"]
        openapi.check_argv(argv)
        text = openapi.run_tool(argv, cwd=work)
    return openapi.oasdiff_changes(text)


def handler(args) -> Result:
    root = paths.project_root(args.root)
    old_doc = openapi.load(root, args.old)
    new_doc = openapi.load(root, args.new)
    engine = "oasdiff" if args.engine == "oasdiff" else "internal"
    if engine == "oasdiff":
        found = _oasdiff(old_doc, new_doc, shutil.which("oasdiff"))
        changes, total = found[:openapi.MAX_CHANGES], len(found)
    else:
        # il motore interno raccoglie gia al massimo MAX_CHANGES voci e conta le altre
        changes, total = openapi.breaking_internal(old_doc, new_doc)
    if not total:
        return Result(TOOL, VERSION, Status.PASS, "Nessuna modifica incompatibile", [],
                      extra={"engine": engine, "changes": [], "changes_total": 0})
    details = [Detail("BREAKING_CHANGE", "error", f"{c['rule']}: {c['detail']}",
                      f"{c['method']} {c['path']}".strip()) for c in changes]
    if total > len(changes):
        details.append(Detail("BREAKING_CHANGE", "error",
                              f"... altre {total - len(changes)} modifiche omesse"))
    return Result(TOOL, VERSION, Status.FAIL, f"{total} modifiche incompatibili", details,
                  extra={"engine": engine, "changes": changes, "changes_total": total})


def main() -> int:
    parser = argparse.ArgumentParser(prog="api-breaking.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("--engine", choices=("auto", "internal", "oasdiff"), default="auto")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
