#!/usr/bin/env python3
"""signature.py: verifica con cosign che un artefatto sia firmato dall'identità attesa. Non firma."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, signature  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "signature"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = signature.verify(paths.project_root(args.root), args.artifact, args.bundle,
                                                 args.identity, args.issuer, args.version)
    summary = {Status.PASS: "Firma valida, dell'identità attesa",
               Status.FAIL: "Firma assente, non valida o di un'altra identità",
               Status.ERROR: "Verifica non riuscita",
               Status.NOT_RUN: "Firma non verificata"}[status]
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="signature.py", description=__doc__)
    verify = parser.add_subparsers(dest="command", required=True).add_parser("verify")
    parser.add_argument("--root")
    verify.add_argument("--artifact", required=True, help="file del progetto o immagine@sha256:...")
    verify.add_argument("--bundle", help="file della firma (solo per un file)")
    verify.add_argument("--identity", required=True, help="identità intera del firmatario")
    verify.add_argument("--issuer", required=True, help="indirizzo https dell'emittente")
    verify.add_argument("--version", help="versione del rilascio: registra l'esito per la checklist")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
