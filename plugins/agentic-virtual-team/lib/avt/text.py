"""Testo preso dai documenti dell'utente e rilievi in uscita, entrambi con un tetto.

`clip` taglia una stringa del documento prima che entri in un messaggio, in un `where` o in un
extra (gli alias YAML ripetono la stessa stringa lunga in molti punti). `cap_details` limita il
numero di rilievi di uno script e aggiunge un riepilogo col totale vero; `CappedDetails` fa lo
stesso mentre i rilievi arrivano."""

from collections.abc import Iterable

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


class CappedDetails:
    """Rilievi con un tetto, riempiti uno alla volta: in memoria restano al massimo `limit` errori
    e `limit` altri, qualunque sia il numero dei rilievi. Sotto il tetto `result` li ridà
    nell'ordine d'arrivo; sopra, gli errori vengono prima degli avvisi (ordine stabile), così il
    taglio non toglie un errore finché ci sono avvisi da togliere, e in coda c'è un riepilogo
    `DETAILS_TRUNCATED` col totale vero."""

    def __init__(self, limit: int = MAX_DETAILS) -> None:
        self.limit = limit
        self.ordered: list[Detail] = []  # i primi `limit + 1`, nell'ordine d'arrivo
        self.errors: list[Detail] = []
        self.others: list[Detail] = []
        self.total = 0
        self.error_total = 0

    def add(self, detail: Detail) -> None:
        self.total += 1
        if detail.severity == "error":
            self.error_total += 1
            if len(self.errors) < self.limit:
                self.errors.append(detail)
        elif len(self.others) < self.limit:
            self.others.append(detail)
        if len(self.ordered) <= self.limit:
            self.ordered.append(detail)

    append = add  # come una lista: `walk.bounded_walk` ci scrive i file saltati

    def extend(self, details: Iterable[Detail]) -> None:
        for detail in details:
            self.add(detail)

    def result(self) -> list[Detail]:
        if self.total <= self.limit:
            return list(self.ordered)
        kept = (self.errors + self.others)[:self.limit]
        return kept + [Detail(
            "DETAILS_TRUNCATED", "error" if self.error_total > self.limit else "warning",
            f"Mostrati {self.limit} rilievi su {self.total} (di cui {self.error_total} errori): "
            f"{self.total - self.limit} omessi")]


def cap_details(details: Iterable[Detail], limit: int = MAX_DETAILS) -> list[Detail]:
    """Una lista nuova con al massimo `limit` rilievi più uno di riepilogo: le regole sono quelle
    di `CappedDetails`."""
    capped = CappedDetails(limit)
    capped.extend(details)
    return capped.result()
