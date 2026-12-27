#!/usr/bin/env python3
"""i18n-check.py: confronta i file di traduzione (JSON, YAML) con quello di base."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import i18n, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "i18n-check"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    status, extra, details = i18n.check(root, args.base, args.other, args.icu)
    summary = {"pass": "Traduzioni allineate alla base", "fail": "Traduzioni da correggere",
               "not_run": "Traduzioni non controllate del tutto"}[status]
    return Result(TOOL, VERSION, Status(status),
                  f"{summary} ({extra['keys']} chiavi, {len(extra['files'])} file confrontati, "
                  f"{extra['unchecked']} messaggi non controllati)", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="i18n-check.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--base", required=True, help="file della lingua di partenza")
    parser.add_argument("--other", required=True, nargs="+", help="file delle altre lingue")
    parser.add_argument("--icu", action="store_true",
                        help="tutti i messaggi sono ICU, anche se nessuno ha un tipo")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
