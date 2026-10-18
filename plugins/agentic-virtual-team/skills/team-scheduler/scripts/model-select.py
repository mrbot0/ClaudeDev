#!/usr/bin/env python3
"""model-select.py: scelta deterministica del modello per compito (skill team-scheduler)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from cvt import models, paths  # noqa: E402
from cvt.errors import CvtError  # noqa: E402
from cvt.result import Result, Status, run_cli  # noqa: E402

TOOL = "model-select"
VERSION = "1.0.0"


def _hint(value: str) -> int:
    if value not in ("+1", "-1"):
        raise CvtError("ARGS_INVALID", f"--hint accetta +1 o -1, non {value!r}")
    return int(value)


def _signals(path: str | None) -> dict:
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CvtError("ARGS_INVALID", f"File dei segnali illeggibile: {path} ({exc})") from exc
    if not isinstance(data, dict):
        raise CvtError("ARGS_INVALID", "Il file dei segnali deve contenere un oggetto JSON.")
    return data


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "explain":
        msel = models.load(root, args.id)
        return Result(TOOL, VERSION, Status.PASS, f"Spiegazione di {args.id}", [],
                      extra={"explanation": models.explain(msel)})
    msel = models.select_model(
        root, args.agent, args.task, args.task_type, _signals(args.signals),
        fix_round=args.fix_round, previous_model=args.previous_model,
        hint=_hint(args.hint) if args.hint else 0, hint_reason=args.hint_reason)
    msel_id = models.record(root, msel)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{args.agent} su {args.task}: modello {msel['final']} ({msel_id})", [],
                  extra={"id": msel_id, **msel})


def main() -> int:
    parser = argparse.ArgumentParser(prog="model-select.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("select")
    p.add_argument("--agent", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--task-type", required=True)
    p.add_argument("--signals")
    p.add_argument("--fix-round", type=int, default=0)
    p.add_argument("--previous-model")
    p.add_argument("--hint")
    p.add_argument("--hint-reason")
    p = sub.add_parser("explain")
    p.add_argument("--id", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
