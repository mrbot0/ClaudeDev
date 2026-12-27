#!/usr/bin/env python3
"""message-schema.py: messaggi JSON di esempio contro lo schema di un evento o di una coda."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import messages, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "message-schema"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, details, extra = messages.check(root, args.schema, args.samples)
    summary = (f"{extra['messages_checked']} messaggi controllati, "
               f"{extra['messages_invalid']} non validi")
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="message-schema.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--schema", required=True, help="JSON Schema, in JSON o YAML")
    parser.add_argument("--samples", required=True, help="cartella con i messaggi .json")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
