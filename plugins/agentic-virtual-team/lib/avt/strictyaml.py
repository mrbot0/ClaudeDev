"""YAML dei file che decidono un esito: set dei casi, contratto dei dati, metriche.

Con YAML l'ultima di due chiavi uguali vince in silenzio: una soglia scritta due volte varrebbe quella sbagliata, quindi
una ripetizione è un errore. I messaggi dicono solo la riga: il testo del file può contenere dati personali."""
from avt import i18n, options
from avt.errors import AvtError


def load(text: str, label: str) -> dict:
    """La mappa scritta in `text`. Errori come `AvtError` di stato `fail`, senza il testo del file."""
    try:
        data, repeated = i18n.parse_yaml(text, label)
    except AvtError as exc:
        if exc.code == "INPUT_TOO_LARGE":
            raise
        mark = getattr(exc.__cause__, "problem_mark", None) or getattr(exc.__cause__, "context_mark", None)
        raise _bad(label, f"YAML non valido{f', riga {mark.line + 1}' if mark else ''}") from None
    if repeated:
        raise _bad(label, f"chiave ripetuta, riga {repeated[0][1]}: una delle due non avrebbe effetto")
    if not isinstance(data, dict):
        raise _bad(label, "la radice deve essere una mappa")
    if options.count_nodes(data, options.MAX_NODES) > options.MAX_NODES:
        raise AvtError("INPUT_TOO_LARGE", f"{label} supera {options.MAX_NODES} nodi", status="fail")
    return data


def _bad(label: str, message: str) -> AvtError:
    return AvtError("INPUT_INVALID", f"{label}: {message}", status="fail")
