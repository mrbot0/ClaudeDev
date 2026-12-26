#!/usr/bin/env python3
"""req-dup.py: requisiti quasi uguali per somiglianza di Jaccard (skill requirements-quality)."""
import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import config, paths, reqcheck, requirements, scheduler  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import clip  # noqa: E402

TOOL = "req-dup"
VERSION = "1.0.0"


PARAMETER = "requirements.duplicate_threshold"


def _threshold(args, root) -> float:
    """Soglia da `--threshold` (fuori da (0, 1] -> ARGS_INVALID) o dal parametro configurato
    (non valido -> PARAMETER_INVALID, guasto di configurazione, come in req-lint)."""
    if args.threshold is not None:
        value = args.threshold
        if not 0 < value <= 1:
            raise AvtError("ARGS_INVALID",
                           f"Soglia non valida: {value!r} (ammessi i valori in (0, 1])")
        return value
    raw = config.load_parameters(root, scheduler.profile(root)).get(PARAMETER)
    value = math.nan
    if (isinstance(raw, (int, float)) and not isinstance(raw, bool)) or (
            isinstance(raw, str) and len(raw) <= 40):
        try:
            value = float(raw)
        except (OverflowError, ValueError):
            pass
    if not 0 < value <= 1:
        raise AvtError("PARAMETER_INVALID",
                       f"Il parametro {PARAMETER} vale {clip(raw)!r}: serve un numero in (0, 1]",
                       status="error")
    return value


def handler(args) -> Result:
    root = paths.project_root(args.root)
    threshold = _threshold(args, root)
    found, total = reqcheck.duplicate_pairs(requirements.load(root, args.file), threshold)
    if found:
        return Result(TOOL, VERSION, Status.FAIL, f"{total} coppie di requisiti quasi uguali",
                      found, extra={"threshold": threshold, "pairs_total": total})
    return Result(TOOL, VERSION, Status.PASS, "Nessun requisito quasi duplicato", [],
                  extra={"threshold": threshold, "pairs_total": 0})


def main() -> int:
    parser = argparse.ArgumentParser(prog="req-dup.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("file")
    parser.add_argument("--threshold", type=float)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
