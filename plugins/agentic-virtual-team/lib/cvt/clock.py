"""Orologio: unica fonte dell'ora corrente (CVT_NOW per i test)."""
import os
from datetime import datetime

from .errors import CvtError


def parse_iso(s: str) -> datetime:
    """Legge un ISO 8601 con fuso; rifiuta orari senza fuso."""
    try:
        text = s.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    except (ValueError, AttributeError):
        raise CvtError("SCHEMA_INVALID", f"data/ora ISO 8601 non valida: {s!r}") from None
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise CvtError("SCHEMA_INVALID", f"data/ora senza fuso orario: {s!r}")
    return dt


def now() -> datetime:
    """Ora corrente con fuso; da CVT_NOW se impostata."""
    env = os.environ.get("CVT_NOW")
    if env:
        return parse_iso(env)
    return datetime.now().astimezone()


def iso(dt: datetime) -> str:
    """ISO 8601 a secondi interi, con fuso."""
    if dt.tzinfo is None:
        raise CvtError("SCHEMA_INVALID", "data/ora senza fuso orario")
    return dt.replace(microsecond=0).isoformat()
