#!/usr/bin/env python3
"""wave-validate.py: dipendenze, file, interfacce e copertura del piano delle wave (skill wave-planning)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import config, paths, requirements, scheduler, waveplan  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "wave-validate"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    max_tasks = int(config.load_parameters(root, scheduler.profile(root))["wave.max_tasks"])
    found, details = waveplan.load_dir(root, args.waves)
    doc = requirements.load(root, args.requirements)
    details = details + waveplan.validate(root, found, doc, max_tasks)
    extra = {"waves": len(found), "tasks": sum(len(w.tasks) for w in found)}
    errors = [d for d in details if d.severity == "error"]
    if errors:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(errors)} problemi nel piano delle wave",
                      cap_details(details), extra=extra)
    return Result(TOOL, VERSION, Status.PASS,
                  f"{extra['waves']} wave e {extra['tasks']} task validi", cap_details(details),
                  extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="wave-validate.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--waves", default="docs/waves")
    parser.add_argument("--requirements", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
