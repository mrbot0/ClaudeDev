#!/usr/bin/env python3
"""hash.py: impronte SHA-256 dei file e fonti già lette (skill document-ingestion)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, sources  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "hash"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    files = []
    for raw in args.files:
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        if not path.is_file():
            raise AvtError("PATH_NOT_FOUND", f"Il file non esiste: {raw}", "fail")
        files.append((raw, sources.sha256_file(path)))
    active = {}
    for entry in sources.load_manifest(root)["sources"]:
        if entry.get("status") == "active":
            active.setdefault(entry.get("sha256"), entry.get("id"))
    out = [{"path": raw, "sha256": sha, "already_read": active.get(sha)} for raw, sha in files]
    read = sum(1 for f in out if f["already_read"])
    return Result(TOOL, VERSION, Status.PASS, f"{len(out)} file, {read} già letti", [],
                  extra={"files": out})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hash.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("files", nargs="+")
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
