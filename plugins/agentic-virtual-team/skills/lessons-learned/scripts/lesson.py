#!/usr/bin/env python3
"""lesson.py: lezioni apprese (skill lessons-learned)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

import yaml  # noqa: E402

from avt import entries, lessons, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "lesson"
VERSION = "1.0.0"


def _load_lesson(file: str) -> dict:
    """Lezione da file o stdin (`-`): YAML semplice oppure frontmatter `.md`."""
    label = "stdin" if file == "-" else file
    try:
        raw = sys.stdin.buffer.read() if file == "-" else Path(file).read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AvtError("SCHEMA_INVALID", f"Input illeggibile: {label} ({exc})") from None
    if text.startswith("\ufeff"):
        text = text[1:]
    if text.startswith("---"):
        parts = entries._split_frontmatter(text)  # noqa: SLF001
        if parts is None:
            raise AvtError("SCHEMA_INVALID", f"Frontmatter mancante o non chiuso: {label}")
        text = parts[0]
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise AvtError("SCHEMA_INVALID", f"YAML illeggibile: {label} ({exc})") from None
    if not isinstance(data, dict):
        raise AvtError("SCHEMA_INVALID", f"L'input YAML deve contenere una mappa: {label}")
    return data


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "add":
        data = _load_lesson(args.file)
        try:
            entry_id = lessons.add(root, data)
        except lessons.LessonRejected as exc:
            return Result(TOOL, VERSION, Status.FAIL, exc.summary, exc.details)
        return Result(TOOL, VERSION, Status.PASS, f"Lezione {entry_id} registrata", [],
                      extra={"id": entry_id})
    if args.command == "dedupe":
        if args.threshold is not None and not 0 <= args.threshold <= 1:
            raise AvtError("ARGS_INVALID", "--threshold deve essere tra 0 e 1")
        pairs = lessons.dedupe(root, args.threshold)
        return Result(TOOL, VERSION, Status.PASS, f"{len(pairs)} coppie simili", [],
                      extra={"pairs": pairs})
    if args.command == "promote-candidates":
        items = lessons.promote_candidates(root)
        return Result(TOOL, VERSION, Status.PASS, f"{len(items)} candidate alla promozione",
                      [], extra={"candidates": items})
    techs = {t.strip() for t in (args.tech or "").split(",") if t.strip()}
    items, warnings = lessons.query(root, args.agent, techs)
    return Result(TOOL, VERSION, Status.PASS, f"{len(items)} lezioni", warnings,
                  extra={"items": items})


def main() -> int:
    parser = argparse.ArgumentParser(prog="lesson.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add")
    p.add_argument("--file", required=True, help="file YAML, oppure - per stdin")
    p = sub.add_parser("dedupe")
    p.add_argument("--threshold", type=float)
    sub.add_parser("promote-candidates")
    p = sub.add_parser("query")
    p.add_argument("--agent", required=True)
    p.add_argument("--tech")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
