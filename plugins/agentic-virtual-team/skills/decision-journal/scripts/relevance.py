#!/usr/bin/env python3
"""relevance.py: regole di rilevanza delle decisioni (skill decision-journal)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import journal, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "relevance"
VERSION = "1.0.0"


def _load(root: Path, name: str):
    path = Path(name)
    if not path.is_absolute():
        path = root / path
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise AvtError("INPUT_INVALID", f"Input illeggibile o JSON non valido: {name} ({exc})",
                       status="fail") from None
    if isinstance(data, dict) and "items" in data:  # file scritto da decisions.py collect
        data = data["items"]
    return data


def handler(args) -> Result:
    root = paths.project_root(args.root)
    found = journal.relevant(root, _load(root, args.input))
    return Result(TOOL, VERSION, Status.PASS, f"{len(found)} voci rilevanti", [],
                  extra={"relevant": found, "count": len(found)})


def main() -> int:
    parser = argparse.ArgumentParser(prog="relevance.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--input", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
