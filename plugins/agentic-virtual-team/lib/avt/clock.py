"""Orologio: unica fonte dell'ora corrente (AVT_NOW per i test)."""
import os
from datetime import datetime

from .errors import AvtError


def parse_iso(s: str) -> datetime:
    """Legge un ISO 8601 con fuso; rifiuta orari senza fuso."""
    try:
        text = s.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    except (ValueError, AttributeError):
        raise AvtError("SCHEMA_INVALID", f"data/ora ISO 8601 non valida: {s!r}") from None
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise AvtError("SCHEMA_INVALID", f"data/ora senza fuso orario: {s!r}")
    return dt


def now() -> datetime:
    """Ora corrente con fuso; da AVT_NOW se impostata."""
    env = os.environ.get("AVT_NOW")
    if env:
        return parse_iso(env)
    return datetime.now().astimezone()


def iso(dt: datetime) -> str:
    """ISO 8601 a secondi interi, con fuso."""
    if dt.tzinfo is None:
        raise AvtError("SCHEMA_INVALID", "data/ora senza fuso orario")
    return dt.replace(microsecond=0).isoformat()


def at_or_after(value, since: datetime | None) -> bool:
    """`value` (ISO 8601) non è precedente a `since`; True se `since` è None.

    Un orario illeggibile o assente non è mai "dopo": la voce non conta.
    """
    if since is None:
        return True
    try:
        return parse_iso(str(value)) >= since
    except AvtError:
        return False
