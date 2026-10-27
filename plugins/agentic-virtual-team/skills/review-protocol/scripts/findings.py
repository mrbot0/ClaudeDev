#!/usr/bin/env python3
"""findings.py: registra, valida, elenca e aggiorna i rilievi di revisione (skill review-protocol)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import findings, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "findings"
VERSION = "1.0.0"


def _invalid(details) -> Result:
    errors = sum(1 for d in details if d.severity == "error")
    return Result(TOOL, VERSION, Status.FAIL, f"Rilievo non valido: {errors} errori",
                  cap_details(list(details)))


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "add":
        try:
            fnd_id = findings.add(root, findings.read_input(root, args.file))
        except findings.InvalidFinding as exc:
            return _invalid(exc.details)
        rel = (paths.area_path(root, "rilievi") / f"{fnd_id}.md").relative_to(root).as_posix()
        return Result(TOOL, VERSION, Status.PASS, f"Registrato {fnd_id} (open)", [],
                      extra={"id": fnd_id, "path": rel})
    if args.command == "validate":
        details = findings.validate(root, findings.read_input(root, args.file))
        if details:
            return _invalid(details)
        return Result(TOOL, VERSION, Status.PASS, "Rilievo valido", [])
    if args.command == "list":
        items, total, skipped, skipped_count = findings.listing_with_skips(
            root, args.task, args.status, args.wave)
        note = f" ({skipped_count} file saltati)" if skipped_count else ""
        return Result(TOOL, VERSION, Status.PASS, f"{total} rilievi del task {args.task}{note}",
                      skipped,
                      extra={"findings": items, "total": total})
    findings.set_status(root, args.id, args.status, args.resolution)
    return Result(TOOL, VERSION, Status.PASS, f"{args.id} ora {args.status}", [])


def main() -> int:
    parser = argparse.ArgumentParser(prog="findings.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add")
    p.add_argument("--file", required=True, help="rilievo YAML senza id; - per stdin")
    p = sub.add_parser("validate")
    p.add_argument("file", help="rilievo YAML o voce FND-n.md; - per stdin")
    p = sub.add_parser("list")
    p.add_argument("--task", required=True, metavar="Wnn-Tnn")
    p.add_argument("--status")
    p.add_argument("--wave", metavar="Wnn")
    p = sub.add_parser("set-status")
    p.add_argument("--id", required=True, metavar="FND-n")
    p.add_argument("--status", required=True)
    p.add_argument("--resolution")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
