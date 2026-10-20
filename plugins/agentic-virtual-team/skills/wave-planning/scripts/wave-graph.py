#!/usr/bin/env python3
"""wave-graph.py: grafo Mermaid delle dipendenze tra wave e percorso critico (skill wave-planning)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, waveplan  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "wave-graph"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    found, details = waveplan.load_dir(root, args.waves)
    known = {w.id for w in found}
    for wave in found:
        for dep in dict.fromkeys(waveplan._deps(wave)):
            if dep not in known:
                details.append(Detail("DEPENDENCY_UNKNOWN", "warning",
                                      f"{wave.id} dipende da {dep}, che non esiste: l'arco non è nel grafo",
                                      wave.id))
    for ring in waveplan.cycles(found):
        details.append(Detail("DEPENDENCY_CYCLE", "error",
                              "Dipendenze circolari: " + " -> ".join(ring), ring[0]))
    errors = [d for d in details if d.severity == "error"]
    if errors:
        return Result(TOOL, VERSION, Status.FAIL,
                      f"{len(errors)} problemi: il grafo non si disegna", details)
    critical = waveplan.critical_path(found)
    total = sum(len(w.tasks) for w in found if w.id in set(critical))
    return Result(TOOL, VERSION, Status.PASS,
                  f"{len(found)} wave; percorso critico {' -> '.join(critical)} ({total} task)",
                  details, extra={"mermaid": waveplan.mermaid(found, critical),
                                  "critical_path": critical})


def main() -> int:
    parser = argparse.ArgumentParser(prog="wave-graph.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--waves", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
