#!/usr/bin/env python3
"""mail-ingest.py: legge una cartella di posta salvata e scrive messaggi.jsonl (skill mail-analysis)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import mailbox, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "mail-ingest"
VERSION = "1.0.0"


def handler(args) -> Result:
    status, extra, details = mailbox.ingest(
        paths.project_root(args.root), args.folder, since=args.since, until=args.until,
        xml_mapping=args.xml_mapping, archive=args.archive, general=args.general,
        allow_outside=args.allow_outside)
    return Result(TOOL, VERSION, Status(status),
                  f"{extra['messages']} messaggi nell'archivio ({extra['added']} nuovi, "
                  f"{extra['duplicates']} doppi, {extra['filtered_out']} fuori periodo), "
                  f"{extra['unread_total']} file non letti", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mail-ingest.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("folder", help="cartella (o file) della posta salvata")
    parser.add_argument("--since", help="primo giorno, AAAA-MM-GG")
    parser.add_argument("--until", help="ultimo giorno, AAAA-MM-GG")
    parser.add_argument("--xml-mapping", help="file YAML o nome di una mappatura fornita")
    parser.add_argument("--archive", help="nome dell'archivio (predefinito: nome della cartella)")
    parser.add_argument("--general", action="store_true",
                        help="scrive nella memoria generale, non nel progetto")
    parser.add_argument("--allow-outside", action="store_true",
                        help="ammette una cartella fuori dal progetto, in sola lettura")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
