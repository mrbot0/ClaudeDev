#!/usr/bin/env python3
"""deps-update.py: propone gli aggiornamenti delle dipendenze e li applica su un ramo nuovo, con i test
del progetto. Usa la rete attraverso i gestori di pacchetti; mai push."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import depupdate, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "deps-update"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "propose":
        status, details, extra = depupdate.propose(root, args.kind)
        count = len(extra["proposals"])
        summary = f"{count} proposte scritte" if count else "Nessuna proposta"
        if status != Status.PASS:
            summary = clip(f"{summary}; {details[0].code}: {details[0].message}", 300)
        return Result(TOOL, VERSION, status, summary, details, extra=extra)
    status, details, extra = depupdate.apply(root, args.proposal, args.branch, args.approval)
    if status == Status.PASS:
        summary = (f"Aggiornamento e test riusciti: commit {extra['commit'][:12]} sul ramo "
                   f"{extra['branch']}. Il ramo corrente non è cambiato")
    else:
        summary = clip(f"Aggiornamento non applicato: {details[0].message}", 300)
    return Result(TOOL, VERSION, status, summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="deps-update.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    propose = sub.add_parser("propose", help="scrive le proposte in stato/dipendenze/")
    propose.add_argument("--kind", choices=depupdate.KINDS)
    apply = sub.add_parser("apply", help="applica una proposta su un ramo nuovo")
    apply.add_argument("--proposal", required=True)
    apply.add_argument("--branch", required=True)
    apply.add_argument("--approval", help="APR-n positiva, obbligatoria per un major")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
