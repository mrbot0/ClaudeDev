#!/usr/bin/env python3
"""sbom-scan.py: vulnerabilità note dei componenti di un SBOM, con osv-scanner."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, sbom  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "sbom-scan"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = sbom.scan(paths.project_root(args.root), args.sbom, args.artifact, args.version)
    summary = {Status.PASS: f"Nessuna vulnerabilità che blocca in {extra['checked']} componenti",
               Status.FAIL: "Vulnerabilità che bloccano il rilascio",
               Status.ERROR: "Scansione non riuscita",
               Status.NOT_RUN: "Vulnerabilità non controllate, o non per tutti i componenti"}[status]
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="sbom-scan.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--sbom", required=True, help="file scritto da sbom.py")
    parser.add_argument("--artifact", help="artefatto a cui l'SBOM deve corrispondere, con --version")
    parser.add_argument("--version", help="versione del rilascio: registra l'esito per la checklist")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
