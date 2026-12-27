#!/usr/bin/env python3
"""config-check.py: lint e prova della configurazione dei server (Ansible, PowerShell DSC). Non applica mai niente."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import onprem, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "config-check"
VERSION = "1.0.0"
_LINT = {"pass": "Configurazione senza errori", "fail": "Configurazione da correggere",
         "not_run": "Lint non completo", "error": "Lint non riuscito"}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "lint":
        status, extra, details = onprem.lint(root, args.tool, args.env)
        return Result(TOOL, VERSION, Status(status), f"{_LINT[status]} ({args.tool}, {extra['env']})", details,
                      extra=extra)
    status, extra, details = onprem.check(root, args.tool, args.env, args.approval)
    changing = sum(bool(host["changed"]) for host in extra["hosts"])
    summary = {"pass": f"Prova riuscita su {extra.get('hosts_total', 0)} server, almeno {changing} da cambiare; "
                       "niente è stato applicato",
               "fail": "Prova fallita", "not_run": "Prova non eseguita", "error": "Prova non riuscita"}[status]
    refused = {"PLAN_NEEDS_APPROVAL": "serve l'approvazione", "LINT_ERROR": "una configurazione esce dalla cartella"}
    if status == "fail" and details[0].code in refused:
        summary = f"Prova non lanciata: {refused[details[0].code]}"
    return Result(TOOL, VERSION, Status(status), f"{summary} ({args.tool}, {extra['env']})", details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="config-check.py", description=__doc__)
    parser.add_argument("--root")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("lint", "controlla i file, senza collegarsi ai server"),
                       ("check", "chiede ai server che cosa cambierebbe, senza cambiarlo")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--tool", choices=onprem.TOOLS, required=True)
        command.add_argument("--env", metavar="E", required=True, help="ambiente dichiarato in onprem.<strumento>")
        if name == "check":
            command.add_argument("--approval", metavar="APR", help="action approvata con la riga esatta")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
