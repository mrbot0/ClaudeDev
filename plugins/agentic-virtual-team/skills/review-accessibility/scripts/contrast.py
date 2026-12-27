#!/usr/bin/env python3
"""contrast.py: rapporto di contrasto WCAG 2.2 di una coppia di colori o di un elenco."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import contrast, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "contrast"
VERSION = "1.0.0"


def handler(args) -> Result:
    if args.pairs is not None:
        if args.fg is not None or args.bg is not None or args.large or args.component:
            raise AvtError("ARGS_INVALID", "--pairs non si usa con --fg, --bg, --large, --component")
        status, extra, details = contrast.check(contrast.load_pairs(paths.project_root(args.root), args.pairs), args.pairs)
    elif args.fg is None or args.bg is None:
        raise AvtError("ARGS_INVALID", "servono --fg e --bg (i colori con # tra virgolette), "
                                       "oppure --pairs")
    else:
        paths.project_root(args.root)  # il contratto comune: senza radice nessuno script risponde
        kind = "large" if args.large else "component" if args.component else "text"
        status, extra, details = contrast.check([{"fg": args.fg, "bg": args.bg, "kind": kind}])
    summary = {"pass": "Contrasto sufficiente", "fail": "Contrasto insufficiente",
               "not_run": "Contrasto non calcolato per tutte le coppie"}[status]
    return Result(TOOL, VERSION, Status(status),
                  f"{summary} ({extra['pairs']} coppie, {extra['low']} sotto la soglia, "
                  f"{extra['unsupported']} non calcolate)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="contrast.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--fg", help="colore del testo o del componente, es. '#777'")
    parser.add_argument("--bg", help="colore accanto o dietro")
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--large", action="store_true", help="testo grande: soglia 3")
    size.add_argument("--component", action="store_true",
                      help="componente, icona o indicatore di focus (1.4.11): soglia 3")
    parser.add_argument("--pairs", help="file YAML o JSON: lista di {name, fg, bg, kind}")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
