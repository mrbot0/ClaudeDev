"""Testo preso dai documenti dell'utente e rilievi in uscita, entrambi con un tetto.

`clip` taglia una stringa del documento prima che entri in un messaggio, in un `where` o in un
extra (gli alias YAML ripetono la stessa stringa lunga in molti punti). `cap_details` limita il
numero di rilievi di uno script e aggiunge un riepilogo col totale vero."""

from .result import Detail

MAX_TEXT_CHARS = 200
MAX_DETAILS = 1000


def clip(value, limit: int = MAX_TEXT_CHARS) -> str:
    """Al massimo `limit` caratteri, `…` in coda se tagliato. Un valore non stringa diventa il
    suo testo solo se e uno scalare (numero, booleano, nullo); altrimenti il nome del tipo,
    cosi una struttura (anche con alias a cascata) non si serializza mai."""
    if not isinstance(value, str):
        if value is None or isinstance(value, (bool, float)):
            value = str(value)
        elif isinstance(value, int):
            value = str(value) if -10 ** 30 < value < 10 ** 30 else f"<{type(value).__name__}>"
        else:
            value = f"<{type(value).__name__}>"
    return value if len(value) <= limit else value[:limit - 1] + "…"


def cap_details(details: list[Detail], limit: int = MAX_DETAILS) -> list[Detail]:
    """Al massimo `limit` rilievi piu uno di riepilogo (`DETAILS_TRUNCATED`) col totale vero.
    Sotto il tetto la lista non cambia; sopra, gli errori vengono prima degli avvisi (ordine
    stabile), cosi il taglio non toglie un errore finche ci sono avvisi da togliere."""
    if len(details) <= limit:
        return details
    errors = [d for d in details if d.severity == "error"]
    others = [d for d in details if d.severity != "error"]
    kept = (errors + others)[:limit]
    dropped_errors = max(0, len(errors) - limit)
    return kept + [Detail(
        "DETAILS_TRUNCATED", "error" if dropped_errors else "warning",
        f"Mostrati {limit} rilievi su {len(details)} (di cui {len(errors)} errori): "
        f"{len(details) - limit} omessi")]
