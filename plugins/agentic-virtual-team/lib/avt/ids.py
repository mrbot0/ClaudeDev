"""Identificativi con numerazione per prefisso, sotto lock."""

import json
import re
from pathlib import Path
from typing import Callable

from avt.errors import AvtError
from avt.locking import atomic_write_text, file_lock
from avt.paths import area_path

PROJECT_PREFIXES = {
    "REQ", "NFR", "ADR", "DEC", "RUL", "LES", "SRC", "CTX", "RSK", "FND",
    "BRD", "APR", "CAL", "MSEL", "MSG", "PT", "BLIM", "BPAG", "BPRC", "BRUN", "RS",
}
GENERAL_PREFIXES = {"GLES", "KNW", "BPR"}
ID_PATTERN = re.compile(r"([A-Z]+)-(\d{4,})\Z", re.ASCII)


def _read_counters(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AvtError("STATE_CORRUPT", f"Contatori degli ID illeggibili: {path} ({exc})")
    if not isinstance(data, dict) or not all(
        isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in data.values()
    ):
        raise AvtError("STATE_CORRUPT", f"Contatori degli ID non validi: {path}")
    return data


def next_id(prefix: str, root: Path, floor: Callable[[], int] | None = None) -> str:
    """Prossimo ID del prefisso (es. DEC-0001); i generali usano la memoria generale.

    `floor`, se dato, è chiamato sotto il lock e restituisce il numero più alto già in uso
    altrove (es. ID scritti a mano): il contatore si porta oltre quel numero."""
    if prefix in PROJECT_PREFIXES:
        counter = area_path(root, "stato", create=True) / "ids.json"
    elif prefix in GENERAL_PREFIXES:
        counter = area_path(root, "config", general=True, create=True) / "ids.json"
    else:
        raise AvtError("PREFIX_UNKNOWN", f"Prefisso di ID sconosciuto: {prefix}")
    with file_lock(counter):
        data = _read_counters(counter)
        number = max(data.get(prefix, 0), floor() if floor else 0) + 1
        data[prefix] = number
        atomic_write_text(counter, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return f"{prefix}-{number:04d}"


def parse_id(entry_id: str) -> tuple[str, int]:
    """Scompone un ID in (prefisso, numero)."""
    match = ID_PATTERN.match(entry_id) if isinstance(entry_id, str) else None
    if not match:
        raise AvtError("ID_FORMAT", f"Formato di ID non valido: {entry_id!r}")
    return match.group(1), int(match.group(2))
