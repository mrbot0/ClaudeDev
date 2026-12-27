#!/usr/bin/env python3
"""flow-profile.py: profilo risolto di un flusso del team (skill orchestrate-flow)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from avt import flows, paths  # noqa: E402
from avt.errors import AvtError  # noqa: E402
from avt.result import Detail, Result, Status, run_cli  # noqa: E402

TOOL = "flow-profile"
VERSION = "1.0.0"


def _parse_facts(items: list[str]) -> dict[str, str]:
    facts: dict[str, str] = {}
    for item in items:
        name, sep, value = item.partition("=")
        if not sep or not name:
            raise AvtError("ARGS_INVALID", f"--fact deve avere la forma nome=valore: {item!r}")
        if name not in flows.RUNTIME_FACTS:
            raise AvtError("ARGS_INVALID",
                           f"Fatto sconosciuto '{name}' (ammessi: {', '.join(flows.RUNTIME_FACTS)})")
        facts[name] = value
    return facts


def _init(args) -> Result:
    if args.fact or args.record:
        raise AvtError("ARGS_INVALID", "init non ammette --fact né --record.")
    root = paths.project_root(args.root)
    out = flows.init_config(root)
    details = [Detail("CONFIG_EXISTS", "warning",
                      f"{name} esiste già: lasciato invariato.", name)
               for name in out["existing"]]
    summary = (f"Configurazione: {len(out['created'])} file creati, "
               f"{len(out['existing'])} già presenti")
    return Result(TOOL, VERSION, Status.PASS, summary, details,
                  extra={"created": out["created"], "existing": out["existing"]})


def _fact(args) -> Result:
    if args.record or not args.fact:
        raise AvtError("ARGS_INVALID", "fact vuole almeno un --fact e non ammette --record.")
    facts = _parse_facts(args.fact)
    root = paths.project_root(args.root)
    changed = flows.record_fact(root, facts, args.by or "EngineeringManager", args.change)
    summary = f"Fatti registrati: {', '.join(changed)}" if changed else "Fatti già registrati: nulla cambia"
    return Result(TOOL, VERSION, Status.PASS, summary, [],
                  extra={"changed": changed, "facts": flows.load_recorded(root)["facts"]})


def handler(args) -> Result:
    if args.restart is not None and (not args.record or args.flow in ("init", "fact")):
        raise AvtError("ARGS_INVALID", "--restart vale solo con <flusso> --record.")
    if args.flow == "fact":
        return _fact(args)
    if args.by or args.change is not None:
        raise AvtError("ARGS_INVALID", "--by e --change valgono solo con fact.")
    if args.flow == "init":
        return _init(args)
    facts = _parse_facts(args.fact)
    root = paths.project_root(args.root)
    resolved = flows.resolve(root, args.flow, facts)
    recorded, details = None, []
    if args.record:
        recorded = str(flows.record(root, args.flow, facts, resolved, args.restart))
        previous = flows.load_recorded(root)["previous"]
        if previous and previous[-1]["open"]:
            details = [Detail("FLOW_RESTARTED", "warning", f"{previous[-1]['flow'] or 'Flusso'} "
                              f"abbandonato, dillo all'utente. Restava aperto: "
                              f"{'; '.join(previous[-1]['open'])}", "flusso.json")]
    summary = (f"Flusso {args.flow}: {len(resolved['phases'])} fasi, "
               f"{len(resolved['skipped'])} passi saltati")
    return Result(TOOL, VERSION, Status.PASS, summary, details,
                  extra={"flow": resolved, "recorded": recorded})


def main() -> int:
    parser = argparse.ArgumentParser(prog="flow-profile.py", description=__doc__)
    parser.add_argument("--root")
    parser.add_argument("flow", metavar="init|fact|flusso")
    parser.add_argument("--fact", action="append", default=[], metavar="nome=valore")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--restart", metavar="motivo",
                        help="con --record: abbandona un'esecuzione con lavori in coda o approvazioni aperte")
    parser.add_argument("--by", metavar="Agente", help="con fact: chi stabilisce il fatto")
    parser.add_argument("--change", metavar="motivo", help="con fact: cambia un valore già registrato")
    return run_cli(TOOL, VERSION, parser, handler)


if __name__ == "__main__":
    sys.exit(main())
