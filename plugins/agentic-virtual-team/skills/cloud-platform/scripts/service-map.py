#!/usr/bin/env python3
"""service-map.py: servizi equivalenti tra AWS, GCP e Azure."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, servicemap  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "service-map"
VERSION = "1.0.0"


def handler(args) -> Result:
    paths.project_root(args.root)
    if args.source == args.target:
        raise AvtError("ARGS_INVALID", "--from e --to devono essere diversi.")
    status, extra, details = servicemap.find(args.service, args.source, args.target)
    found = list(dict.fromkeys(s for match in extra["matches"] for s in match["services"]))
    summary = (f"{clip(args.service)} su {args.target}: {', '.join(found) or 'nessun equivalente'}"
               if status == "pass" else "Servizio non in tabella")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="service-map.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--service", required=True, help="nome del servizio, es. S3")
    parser.add_argument("--from", required=True, dest="source", choices=servicemap.PROVIDERS)
    parser.add_argument("--to", required=True, dest="target", choices=servicemap.PROVIDERS)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
