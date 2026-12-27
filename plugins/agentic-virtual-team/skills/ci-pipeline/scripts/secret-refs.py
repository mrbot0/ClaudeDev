#!/usr/bin/env python3
"""secret-refs.py: segreti in chiaro, nomi non documentati e lavori di produzione senza approvazione."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, pipelines  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "secret-refs"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = pipelines.secret_refs(root, args.path, args.platform, args.docs)
    production = sum(kind == "production" for jobs in extra["jobs"].values() for kind in jobs.values())
    summary = {"pass": "I lavori dichiarati di produzione hanno l'approvazione scritta nel file. Quali lo siano lo dice "
                       "checks.pipelines, non questo controllo: falla confermare all'utente",
               "fail": "Segreti, approvazioni o classificazioni da correggere", "error": "checks.pipelines da correggere",
               "not_run": "Controllo non completo: ciò che manca è nei dettagli"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({len(extra['files'])} file, {production} lavori di "
                  f"produzione, {len(extra['secrets'])} nomi di segreti)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="secret-refs.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--path", required=True, help="file della pipeline o cartella")
    parser.add_argument("--platform", choices=pipelines.PLATFORMS, help="se il nome del file non la dice")
    parser.add_argument("--docs", default=pipelines.DEFAULT_DOCS, help="documento con i nomi dei segreti")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
