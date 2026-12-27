#!/usr/bin/env python3
"""sbom.py: inventario dei componenti (SBOM) di un artefatto, con syft."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, sbom  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "sbom"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, details, extra = sbom.generate(paths.project_root(args.root), args.artifact, args.format,
                                            args.version, args.platform)
    summary = {Status.PASS: f"SBOM con {extra['components']} componenti",
               Status.FAIL: "SBOM non valido",
               Status.ERROR: "SBOM non generato",
               Status.NOT_RUN: "SBOM non disponibile"}[status]
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="sbom.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--artifact", required=True, help="file del progetto o immagine@sha256:...")
    parser.add_argument("--format", choices=sorted(sbom.FORMATS), default="cyclonedx")
    parser.add_argument("--platform", help="solo e sempre per un'immagine, per esempio linux/amd64")
    parser.add_argument("--version", help="versione del rilascio: registra l'esito per la checklist")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
