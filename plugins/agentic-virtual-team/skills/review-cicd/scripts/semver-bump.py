#!/usr/bin/env python3
"""semver-bump.py: versione SemVer successiva dai messaggi di commit; non crea tag né file."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import commits, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402
from avt.text import cap_details  # noqa: E402

TOOL = "semver-bump"
VERSION = "1.2.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    current = args.current if args.current is not None else commits.version_of(args.base)
    found = commits.read(root, args.base, args.head, ancestor=True)
    if current is None:
        raise AvtError("ARGS_INVALID", "--from non è un tag MAJOR.MINOR.PATCH: indica la versione di "
                       "partenza con --current")
    commits.bump(current, [])  # la versione di partenza si controlla prima dei commit
    extra = {"current": current, "next": None, "level": None, "commits_total": len(found),
             "commits": commits.listed(found)}
    if not found:
        text = "Nessun commit nell'intervallo: nessuna versione da proporre"
        return Result(TOOL, VERSION, Status.NOT_RUN, text, [Detail("NO_COMMITS", "warning", text)],
                      extra=extra)
    bad = commits.problems(found)
    if bad:
        return Result(TOOL, VERSION, Status.FAIL, f"{len(bad)} commit fuori formato su {len(found)}: "
                      "nessuna versione proposta", cap_details(bad), extra=extra)
    extra.update(next=commits.bump(current, found), level=commits.level(found))
    details = [Detail("BUMP_UNCERTAIN", "warning", "Un revert conta come patch: se toglie qualcosa di "
                      "già rilasciato è una modifica incompatibile", c.sha[:12])
               for c in found if c.type == "revert" and not c.breaking]
    details += commits.squash_warnings(found)
    details += [Detail("BUMP_UNCERTAIN", "warning", text)
                for text in commits.newer_tags(root, current, extra["next"])]
    change = extra["level"]
    if change == "major" and commits.parse_version(current)[1] == 0:
        change = "modifica incompatibile: prima della 1.0 alza il minor"
    summary = (f"Nessun commit cambia il comportamento: si resta a {current}"
               if extra["level"] == "none" else f"{current} -> {extra['next']} ({change})")
    return Result(TOOL, VERSION, Status.PASS, summary, cap_details(details), extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="semver-bump.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--from", dest="base", required=True, help="ultimo rilascio, di norma un tag")
    parser.add_argument("--to", dest="head", default="HEAD", help="riferimento finale, compreso")
    parser.add_argument("--current", help="versione di partenza, se --from non è un tag di versione")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
