#!/usr/bin/env python3
"""contract-test.py: esempi di un contratto OpenAPI contro i loro schemi, o risposte GET di un fornitore."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import contracttest, openapi, paths  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "contract-test"
VERSION = "1.0.0"


def handler(args) -> Result:
    root = paths.project_root(args.root)
    doc = openapi.load(root, args.contract)
    if args.provider_url is None:
        status, details, counts = contracttest.check_examples(doc)
        summary = (f"Esempi: {counts['examples_checked']} controllati, {counts['examples_wrong']} "
                   f"sbagliati, {counts['examples_unchecked']} non controllabili")
        mode = "examples"
    else:
        status, details, counts = contracttest.check_provider(root, doc, args.provider_url)
        summary = (f"Fornitore: {counts['operations_verified']} operazioni GET conformi, "
                   f"{counts['operations_unverified']} non verificate, "
                   f"{counts['operations_never_called']} non GET mai chiamate")
        mode = "provider"
    wrong = sum(d.code == "CONTRACT_VIOLATION" for d in details)
    if wrong:
        summary += f"; {wrong} violazioni del contratto"
    return Result(TOOL, VERSION, Status(status), summary, details, extra={"mode": mode, **counts})


def main() -> int:
    parser = argparse.ArgumentParser(prog="contract-test.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("--contract", required=True, help="contratto OpenAPI 3.0 o 3.1")
    parser.add_argument("--provider-url", help="indirizzo ammesso da dast_allowlist, mai produzione")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
