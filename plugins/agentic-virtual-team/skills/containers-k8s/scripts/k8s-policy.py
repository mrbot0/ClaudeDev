#!/usr/bin/env python3
"""k8s-policy.py: privilegi, utente root, risorse, sonde ed etichette nei manifest Kubernetes."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import k8s, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "k8s-policy"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = k8s.policy(root, args.manifests)
    summary = {"pass": "Regole rispettate", "fail": "Regole non rispettate",
               "not_run": "Controllo non completo: ciò che manca è nei dettagli"}[status]
    return Result(TOOL, VERSION, Status(status), f"{summary} ({extra['files']} file, "
                  f"{extra['containers']} contenitori)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="k8s-policy.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--manifests", required=True, help="file o cartella dei manifest")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
