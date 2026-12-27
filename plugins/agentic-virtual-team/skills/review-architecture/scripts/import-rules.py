#!/usr/bin/env python3
"""import-rules.py: cicli di importazione e importazioni che violano gli strati del progetto."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import importrules, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "import-rules"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = importrules.check(root)
    scope = "cicli e strati" if extra["layers"] else "solo cicli"
    read = [f"{name}: {n} file letti" for name, n in extra["checked"].items()]
    read += [f"{name}: {n} file non letti" for name, n in extra["unchecked"].items()]
    summary = (f"{extra['cycles_total']} cicli, {extra['violations_total']} violazioni degli strati "
               f"({scope}; {extra['edges']} importazioni). {'; '.join(read) or 'Nessun file'}")
    if extra["layers"] and extra["edges_judged"] < extra["edges"]:
        summary += (f". {extra['edges'] - extra['edges_judged']} importazioni fuori dagli strati, "
                    "non giudicate")
    if status == "not_run":
        summary = f"Controllo incompleto, vedi gli avvisi. Nella parte letta: {summary}"
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="import-rules.py", description=__doc__)
    parser.add_argument("--root")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
