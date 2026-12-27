#!/usr/bin/env python3
"""cert-check.py: scadenza, nomi e catena di un certificato, da un file o da un ambiente ammesso. Mai una chiave."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import certs, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "cert-check"
VERSION = "1.0.0"
_SUMMARY = {"pass": "Certificato valido", "fail": "Certificato da correggere",
            "not_run": "Certificato non controllato per intero"}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.days is not None and not 1 <= args.days <= 365:
        raise AvtError("ARGS_INVALID", "--days: da 1 a 365")
    if args.env and args.name:
        raise AvtError("ARGS_INVALID", "--name vale con --file: di un ambiente si controlla il suo host")
    if args.file and not args.name:
        raise AvtError("ARGS_INVALID", "--file vuole almeno un --name: il nome con cui i client raggiungono il server")
    if args.env:
        status, extra, details = certs.check_env(root, args.env, args.ca, args.days)
    else:
        status, extra, details = certs.check_file(root, args.file, args.name, args.ca, args.days)
    signatures = "firme verificate" if extra["signatures_verified"] else "firme non verificate"
    return Result(TOOL, VERSION, Status(status), f"{_SUMMARY[status]} ({signatures}; ora usata: {extra['checked_at']})",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="cert-check.py", description=__doc__)
    parser.add_argument("--root")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", metavar="F", help="certificato PEM (server, poi intermedi) o DER")
    source.add_argument("--env", metavar="E", help="ambiente di `environments`, mai la produzione")
    parser.add_argument("--name", metavar="HOST", action="append", default=[], help="nome o IP atteso; si può ripetere")
    parser.add_argument("--ca", metavar="F", help="radici dell'azienda, oltre a quelle del sistema")
    parser.add_argument("--days", type=int, metavar="N", help="soglia di scadenza; predefinita: 30 giorni, o un quarto "
                        "della durata se è meno")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
