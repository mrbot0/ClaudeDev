"""Identificativi con numerazione per prefisso, sotto lock."""

import json
import re
from pathlib import Path

from cvt.errors import CvtError
from cvt.locking import atomic_write_text, file_lock
from cvt.paths import area_path

PROJECT_PREFIXES = {
    "REQ", "NFR", "ADR", "DEC", "RUL", "LES", "SRC", "CTX", "RSK", "FND",
    "BRD", "APR", "CAL", "MSEL", "MSG", "PT", "BLIM", "BPAG", "BPRC", "BRUN",
}
GENERAL_PREFIXES = {"GLES", "KNW", "BPR"}
ID_PATTERN = re.compile(r"^([A-Z]+)-(\d{4,})$")


def _read_counters(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CvtError("STATE_CORRUPT", f"Contatori degli ID illeggibili: {path} ({exc})")
    if not isinstance(data, dict) or not all(
        isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in data.values()
    ):
        raise CvtError("STATE_CORRUPT", f"Contatori degli ID non validi: {path}")
    return data


def next_id(prefix: str, root: Path) -> str:
    """Prossimo ID del prefisso (es. DEC-0001); i generali usano la memoria generale."""
    if prefix in PROJECT_PREFIXES:
        counter = area_path(root, "stato", create=True) / "ids.json"
    elif prefix in GENERAL_PREFIXES:
        counter = area_path(root, "config", general=True, create=True) / "ids.json"
    else:
        raise CvtError("PREFIX_UNKNOWN", f"Prefisso di ID sconosciuto: {prefix}")
    with file_lock(counter):
        data = _read_counters(counter)
        number = data.get(prefix, 0) + 1
        data[prefix] = number
        atomic_write_text(counter, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return f"{prefix}-{number:04d}"


def parse_id(entry_id: str) -> tuple[str, int]:
    """Scompone un ID in (prefisso, numero)."""
    match = ID_PATTERN.match(entry_id) if isinstance(entry_id, str) else None
    if not match:
        raise CvtError("ID_FORMAT", f"Formato di ID non valido: {entry_id!r}")
    return match.group(1), int(match.group(2))
