#!/usr/bin/env python3
"""wave-size.py: rapporto tra lunghezza del piano e codice esistente, per wave (skill wave-planning)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import config, paths, scheduler, waveplan  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "wave-size"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    limit = float(config.load_parameters(root, scheduler.profile(root))["wave.max_plan_to_code_ratio"])
    found, details = waveplan.load_dir(root, args.waves)
    rows, skipped = waveplan.sizes(root, found)
    details = details + skipped
    for row in rows:
        if row["ratio"] is not None and row["ratio"] > limit:
            details.append(Detail("PLAN_TOO_LONG", "error",
                                  f"{row['id']}: il piano ha {row['plan_lines']} righe contro "
                                  f"{row['code_lines']} di codice (rapporto {row['ratio']}, "
                                  f"massimo {limit})", row["id"]))
    extra = {"waves": rows}
    errors = [d for d in details if d.severity == "error"]
    if errors:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(errors)} problemi nel rapporto piano/codice",
                      details, extra=extra)
    if all(row["ratio"] is None for row in rows):
        message = "Nessuna wave ha codice misurabile: ripetere il controllo dopo l'implementazione"
        return Result(TOOL, VERSION, Status.NOT_RUN, message,
                      details + [Detail("CODE_NOT_AVAILABLE", "error", message)], extra=extra)
    measured = sum(1 for row in rows if row["ratio"] is not None)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{measured} wave su {len(rows)} misurate, tutte entro il rapporto {limit}",
                  details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="wave-size.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--waves", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
