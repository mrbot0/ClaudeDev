#!/usr/bin/env python3
"""slice.py: fetta di contesto per un agente, non salvata (skill context-pack)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import context, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "slice"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    result = context.make_slice(root, args.agent, args.task, args.max_tokens)
    omitted = f", omesse {len(result['omitted'])} sezioni" if result["omitted"] else ""
    return Result(TOOL, VERSION, Status.PASS,
                  f"Fetta v{result['context_version']}: {result['tokens']} token{omitted}",
                  extra=result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="slice.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--agent", required=True)
    parser.add_argument("--task", help="Wnn-Tnn (aggiunge i file vicini al task), Wnn-<nome> o ID della fase")
    parser.add_argument("--max-tokens", type=int, help="tetto di token della fetta")
    return run_cli(TOOL, VERSION, parser, handler, argv)


if __name__ == "__main__":
    sys.exit(main())
