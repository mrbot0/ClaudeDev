#!/usr/bin/env python3
"""mcp-health.py: controlla la configurazione dei server MCP (skill mcp-usage)."""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import mcp, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Result, Status, run_cli  # noqa: E402

TOOL = "mcp-health"
VERSION = "1.0.0"
STATES = {"MCP_CONFIGURED": "configured", "MCP_NOT_VERIFIED": "not_verified",
          "MCP_UNAVAILABLE": "unavailable"}


def handler(args) -> Result:
    root = paths.project_root(args.root)
    names = list(dict.fromkeys(n.strip() for n in args.servers.split(",") if n.strip()))
    if not names:
        raise AvtError("ARGS_INVALID", "--servers non indica alcun server.")
    home = Path(os.environ.get("AVT_HOME") or Path.home())
    details = mcp.check(root, home, names)
    servers = {d.where: STATES[d.code] for d in details}
    bad = [n for n, state in servers.items() if state == "unavailable"]
    status = Status.FAIL if bad else Status.PASS
    summary = (f"Server non disponibili: {', '.join(bad)}" if bad
               else f"{len(names)} server controllati: nessuno non disponibile")
    return Result(TOOL, VERSION, status, summary, details, extra={"servers": servers})


def main() -> int:
    parser = argparse.ArgumentParser(prog="mcp-health.py", description=__doc__)
    parser.add_argument("--root")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check")
    p.add_argument("--servers", required=True)
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
