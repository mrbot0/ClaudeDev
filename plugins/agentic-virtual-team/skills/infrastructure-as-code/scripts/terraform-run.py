#!/usr/bin/env python3
"""terraform-run.py: `validate` e `plan` di Terraform o OpenTofu per un ambiente. Mai `apply`. Esegue il
codice dei provider; `plan` legge lo stato e contatta il cloud."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import paths, terraform  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "terraform-run"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    if args.command == "validate":
        status, extra, details = terraform.validate(root, args.env, allow_download=args.allow_download)
        summary = terraform.validate_summary(status)
    else:
        status, extra, details = terraform.plan(root, args.env, approval=args.approval, save=args.save)
        summary = terraform.plan_summary(status, extra)
    return Result(TOOL, VERSION, Status(status), summary, details, extra=extra)


def main() -> int:
    parser = argparse.ArgumentParser(prog="terraform-run.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate")
    p.add_argument("--env", required=True, help="nome in environments e in checks.terraform")
    p.add_argument("--allow-download", action="store_true", help="scarica provider e moduli dalla rete")
    p = sub.add_parser("plan")
    p.add_argument("--env", required=True, help="nome in environments e in checks.terraform")
    p.add_argument("--approval", metavar="APR", help="obbligatoria per la produzione")
    p.add_argument("--save", action="store_true", help="conserva il piano da applicare")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
