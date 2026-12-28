"""Lettore di CSV con intestazione, a flusso e con tetti (S5 del piano 2F), e lettura stretta dei valori.

Un valore si riconosce solo nella forma non ambigua: `1,5`, `1.234,56`, `007`, `NaN` e ` 1` non sono numeri, e
`28/02/2026` non è una data. Python ne accetterebbe alcuni (`float("1_000")`, `float("NaN")`): qui no. Una cella
vuota è vuota; `NULL` o `NA` sono testo, e chi chiama decide se dichiararli dubbi (`null_like`)."""
import math
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from avt import dataverify, inputs
from avt.errors import AvtError
from avt.text import clip

MAX_FILE_BYTES = 1024 ** 3
MAX_ROWS = 2_000_000
MAX_COLUMNS = 2000
_MAX_NUMBER_CHARS = 400  # oltre, `int` e `float` costano troppo o rifiutano
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
_INTEGER = re.compile(r"-?(?:0|[1-9][0-9]*)")
_MOMENT = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[T ]([0-9]{2}:[0-9]{2})(:[0-9]{2})?(?:\.([0-9]{1,9}))?"
                     r"(Z|[+-][0-9]{2}:?[0-9]{2})?)?")
# Le scrive chi esporta un vuoto: un elenco solo, anche per `datatests`. `#N/D` è di Excel in italiano.
NULL_TEXTS = frozenset({"null", "na", "n/a", "#n/a", "n/d", "#n/d", "nan", "none", "nil", "<na>", "\\n"})

Rows = Iterator[tuple[int, list[str]]]


def rows(root: Path, arg: str, *, label: str = "File dei dati") -> tuple[list[str], Rows]:
    """(colonne, righe come (numero della riga nel file, valori)). Un file che non è un CSV con la virgola è
    `FORMAT_UNSUPPORTED`; una riga con un numero diverso di campi ferma la lettura."""
    where = clip(arg)
    path = inputs.resolve(root, arg, kind="file", label=label, missing_code="INPUT_NOT_FOUND")[1]
    if path.suffix.lower() != ".csv":
        raise AvtError("FORMAT_UNSUPPORTED", f"{where}: si leggono solo CSV con intestazione: esporta i dati in .csv",
                       status="not_run")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"{where} supera {MAX_FILE_BYTES} byte", status="fail")
    records = dataverify._records(path, where)
    header = next(records, None)
    if header is None or header[1] == [""]:
        raise _invalid(f"{where}: manca la riga d'intestazione")
    names = header[1]
    if len(names) == 1 and re.search(r"[;\t|]", names[0]):
        raise AvtError("FORMAT_UNSUPPORTED", f"{where}: il separatore deve essere la virgola, e il punto quello dei decimali",
                       status="not_run")
    if len(names) > MAX_COLUMNS:
        raise AvtError("INPUT_TOO_LARGE", f"{where} ha più di {MAX_COLUMNS} colonne", status="fail")
    if not all(name.strip() for name in names) or len({name.strip().casefold() for name in names}) != len(names):
        raise _invalid(f"{where}: una colonna senza nome, o due con lo stesso nome a meno di maiuscole e spazi")
    return names, _rows(records, len(names), where)


def _rows(records, width: int, where: str) -> Rows:
    count, blank = 0, []  # righe vuote non ancora seguite da dati: in fondo al file non sono righe
    for record in records:
        if record[2] is None and len(record[1]) == 1 and not record[1][0].strip():
            blank.append(record)
            if len(blank) > MAX_ROWS:
                raise AvtError("INPUT_TOO_LARGE", f"{where} supera {MAX_ROWS} righe", status="fail")
            continue
        for number, values, _ in (*blank, record):
            yield _row(number, values, width, count, where)
            count += 1
        blank.clear()


def _row(number: int, values: list[str], width: int, count: int, where: str) -> tuple[int, list[str]]:
    if len(values) != width:
        raise _invalid(f"{where}:{number}: {len(values)} campi invece di {width}")
    if count >= MAX_ROWS:
        raise AvtError("INPUT_TOO_LARGE", f"{where} supera {MAX_ROWS} righe", status="fail")
    return number, values


def _invalid(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", message, status="fail")


def null_like(text: str) -> bool:
    """`NULL`, `NA`, `NaN` e simili: chi legge non può sapere se è un vuoto o un testo."""
    text = text.strip()
    return len(text) <= 5 and text.casefold() in NULL_TEXTS


def number(text: str) -> float | None:
    if len(text) > _MAX_NUMBER_CHARS or not _NUMBER.fullmatch(text):
        return None
    value = float(text)
    return value if math.isfinite(value) else None


def integer(text: str) -> int | None:
    return int(text) if len(text) <= _MAX_NUMBER_CHARS and _INTEGER.fullmatch(text) else None


def moment(text: str) -> tuple[str, datetime] | None:
    """(`date`, `naive` o `aware`, valore) di una data ISO 8601 estesa, con o senza ora e fuso."""
    match = _MOMENT.fullmatch(text)
    if match is None:
        return None
    day, clock, seconds, fraction, zone = match.groups()
    if fraction and not seconds:
        return None
    try:
        if clock is None:
            return "date", datetime.fromisoformat(day)
        offset = "" if zone is None else "+00:00" if zone == "Z" else f"{zone[:3]}:{zone[-2:]}"
        micro = f".{fraction[:6]:0<6}" if fraction else ""
        return ("aware" if offset else "naive"), datetime.fromisoformat(f"{day}T{clock}{seconds or ':00'}{micro}{offset}")
    except ValueError:
        return None
