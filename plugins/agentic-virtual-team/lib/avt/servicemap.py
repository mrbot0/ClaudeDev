"""Servizi equivalenti tra AWS, GCP e Azure, dalla tabella della skill `cloud-platform` (05 §5.5)."""

import re
from functools import lru_cache
from pathlib import Path

from avt import options
from avt.result import Detail
from avt.text import clip

PROVIDERS = ("aws", "gcp", "azure")
TABLE = Path(__file__).resolve().parents[2] / "skills/cloud-platform/references/servizi.yaml"
_VENDORS = ("amazon ", "aws ", "google cloud ", "google ", "gcp ", "microsoft azure ", "microsoft ",
            "azure ")
_ACRONYM = re.compile(r"([^()]+)\(([^()]+)\)")


@lru_cache(maxsize=1)
def load() -> list[dict]:
    return options.parse_yaml_map(TABLE.read_text(encoding="utf-8"), TABLE.name)["services"]


def _names(service: str) -> set[str]:
    """Il nome, la sigla tra parentesi e gli stessi senza il fornitore (`Amazon S3` e `s3`). Ogni
    prefisso vale da solo: `Google Cloud Storage` e `cloud storage`, `Google Cloud Armor` `armor`."""
    name = " ".join(service.casefold().split())
    acronym = _ACRONYM.fullmatch(name)
    names = {name, *(part.strip() for part in acronym.groups())} if acronym else {name}
    return (names | {n[len(v):] for n in names for v in _VENDORS if n.startswith(v)}) - {""}


def find(service: str, source: str, target: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) per `service` del fornitore `source`. Un servizio che non e in
    tabella si dichiara: non vuol dire che non abbia equivalenti."""
    wanted = _names(service)
    matches = [{"category": row["name"], "services": row[target], "note": row.get("note", "")}
               for row in load() if any(wanted & _names(s) for s in row[source])]
    extra = {"service": clip(service), "from": source, "to": target, "matches": matches}
    if not matches:
        return "not_run", extra, [Detail(
            "SERVICE_UNKNOWN", "warning", f"{clip(service)}: non è nella tabella per {source}: "
            "cerca l'equivalente nella documentazione ufficiale")]
    details = [Detail("NO_EQUIVALENT", "warning", f"{clip(service)} ({match['category']}): nessun "
                      f"servizio gestito equivalente su {target}")
               for match in matches if not match["services"]]
    return "pass", extra, details
