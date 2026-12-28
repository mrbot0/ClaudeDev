"""Contratto dei dati su un CSV (S5 del piano 2F): regole chiuse per colonna.

Una colonna dichiarata deve esserci, una non dichiarata è una violazione, e una cella vuota è ammessa solo se lo
dice il contratto. Un valore scritto in un'altra forma (`1,5`, `NaN`, `28/02/2026`) è una violazione: il tipo non si
indovina. I valori non si mostrano mai: colonna, righe e conteggio."""
import datetime
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import blake2b
from pathlib import Path

from avt import inputs, strictyaml, tabular
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails, clip

TYPES = ("string", "integer", "number", "boolean", "date", "datetime")
_RULES = {"type", "required", "unique", "min", "max", "allowed", "max_empty"}
_KINDS = {"string": "testi", "integer": "numeri interi", "number": "numeri", "boolean": "true o false",
          "date": "date AAAA-MM-GG", "datetime": "date e ore ISO 8601"}
_SHOWN = 5


@dataclass
class _Column:
    name: str
    type: str
    read: Callable
    required: bool = True
    unique: bool = False
    low: object = None
    high: object = None
    allowed: frozenset | None = None
    max_empty: float | None = None
    empty: int = 0
    seen: set = field(default_factory=set)
    zones: set = field(default_factory=set)
    problems: dict = field(default_factory=dict)  # regola -> [conteggio, prime righe]
    hints: Counter = field(default_factory=Counter)

    def add(self, rule: str, line: int) -> None:
        found = self.problems.setdefault(rule, [0, []])
        found[0] += 1
        if len(found[1]) < _SHOWN:
            found[1].append(line)


def _bad(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", f"contratto: {message}", status="fail")


def _reader(kind: str) -> Callable:
    """Il lettore stretto del tipo: `None` se il testo non è di quel tipo."""
    if kind == "integer":
        return tabular.integer
    if kind == "number":
        return tabular.number
    if kind == "boolean":
        return {"true": True, "True": True, "TRUE": True, "false": False, "False": False, "FALSE": False}.get
    if kind in ("date", "datetime"):
        def read(text: str):
            found = tabular.moment(text)
            return found if found and (found[0] == "date") == (kind == "date") else None
        return read
    return str


def _bound(value, kind: str, where: str):
    """Un limite o un valore ammesso, nella stessa forma dei valori letti."""
    if kind in ("integer", "number"):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) < 1e300:
            return value
        raise _bad(f"{where}: serve un numero")
    if isinstance(value, (datetime.date, datetime.datetime)):
        value = value.isoformat()
    if not isinstance(value, str):
        raise _bad(f"{where}: serve un testo: metti tra virgolette numeri, sì/no e date")
    if kind == "string":
        return value
    found = _reader(kind)(value)
    if found is None:
        raise _bad(f"{where}: serve una {'data AAAA-MM-GG' if kind == 'date' else 'data e ora ISO 8601'}")
    return found


def _column(name, raw) -> _Column:
    if not isinstance(name, str):
        raise _bad(f"nome di colonna non testuale: {clip(name)}: mettilo tra virgolette")
    where = f"colonna {clip(name, 60)}"
    if not isinstance(raw, dict) or raw.get("type") not in TYPES:
        raise _bad(f"{where}: serve type tra {', '.join(TYPES)}")
    unknown = sorted(clip(k, 40) for k in raw if k not in _RULES)
    if unknown:
        raise _bad(f"{where}: regole sconosciute: {', '.join(unknown[:5])}. Ammesse: {', '.join(sorted(_RULES))}")
    kind = raw["type"]
    column = _Column(name, kind, _reader(kind))
    for rule in ("required", "unique"):
        value = raw.get(rule, getattr(column, rule))
        if not isinstance(value, bool):
            raise _bad(f"{where}: {rule} è true o false")
        setattr(column, rule, value)
    if "max_empty" in raw:
        share = raw["max_empty"]
        if column.required or isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 <= share <= 1:
            raise _bad(f"{where}: max_empty è una quota da 0 a 1 e vuole required: false")
        column.max_empty = share
    for rule, attribute in (("min", "low"), ("max", "high")):
        if rule in raw:
            if kind in ("string", "boolean"):
                raise _bad(f"{where}: {rule} vale per numeri e date")
            setattr(column, attribute, _bound(raw[rule], kind, f"{where}, {rule}"))
    if column.low is not None and column.high is not None and _above(column.low, column.high) is not False:
        raise _bad(f"{where}: min supera max, o uno solo ha il fuso orario")
    if "allowed" in raw:
        values = raw["allowed"]
        if kind == "boolean" or not isinstance(values, list) or not values:
            raise _bad(f"{where}: allowed è una lista non vuota di valori, e non serve per boolean")
        column.allowed = frozenset(_bound(value, kind, f"{where}, allowed") for value in values)
    return column


def load(root: Path, arg: str) -> tuple[list[_Column], frozenset[str] | None]:
    """(colonne, testi che valgono vuoto; `None` se il contratto non li dichiara)."""
    _, text = inputs.read_text(root, arg, label="Contratto", missing_code="INPUT_NOT_FOUND", errors="strict")
    data = strictyaml.load(text, "contratto")
    unknown = sorted(clip(k, 40) for k in data if k not in ("columns", "null_text"))
    if unknown:
        raise _bad(f"chiavi sconosciute: {', '.join(unknown[:5])}. Ammesse: columns, null_text")
    columns, nulls = data.get("columns"), data.get("null_text")
    if not isinstance(columns, dict) or not columns:
        raise _bad("columns è una mappa nome della colonna -> regole")
    if nulls is not None and (not isinstance(nulls, list) or not all(isinstance(n, str) and n for n in nulls)):
        raise _bad("null_text è la lista dei testi che valgono vuoto, tra virgolette, o [] se non ce n'è nessuno")
    return [_column(name, raw) for name, raw in columns.items()], None if nulls is None else frozenset(n.strip() for n in nulls)


def _above(one, two) -> bool | None:
    """`one > two`; `None` se solo uno dei due ha il fuso orario e non si possono confrontare."""
    if isinstance(one, tuple):
        if one[0] != two[0] and "aware" in (one[0], two[0]):
            return None
        return one[1] > two[1]
    return one > two


def _hint(column: _Column, text: str) -> str:
    if "," in text:
        return "virgola: non si sa se separa i decimali o le migliaia"
    if tabular.null_like(text):
        return "testo come NULL o NaN: dichiaralo in null_text se vale vuoto"
    if column.type == "integer" and tabular.number(text) is not None:
        return "numeri con decimali: pandas scrive così gli interi di una colonna con vuoti (usa Int64)"
    if text.lstrip("-").isdigit():
        return "zeri iniziali o cifre non normali: se è un codice, il tipo è string"
    return ""


def _cell(column: _Column, text: str, line: int, nulls: frozenset | None) -> None:
    bare = text.strip()
    if not bare or (nulls and bare in nulls):
        column.empty += 1
        if column.required:
            column.add("vuoto", line)
        return
    value = column.read(text)
    if value is None:
        column.add("tipo", line)
        column.hints[_hint(column, text)] += 1
        return
    if column.allowed is not None and value not in column.allowed:
        column.add("ammessi", line)
    elif nulls is None and column.type == "string" and column.allowed is None and tabular.null_like(text):
        column.add("dubbio", line)
    if column.type == "datetime":
        column.zones.add(value[0])
    if (column.low is not None and _above(column.low, value) is not False
            or column.high is not None and _above(value, column.high) is not False):
        column.add("limiti", line)
    if column.unique:
        key = blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest() if column.type == "string" else value
        if key in column.seen:
            column.add("unico", line)
        column.seen.add(key)


def _report(column: _Column, rows: int, where: str) -> list[Detail]:
    messages = {"tipo": f"non sono {_KINDS[column.type]}", "vuoto": "sono vuoti e la colonna è obbligatoria",
                "ammessi": "non sono tra i valori ammessi", "limiti": "sono fuori dai limiti, o senza un fuso confrontabile",
                "unico": "ripetono un valore già visto"}
    out = []
    for rule, message in messages.items():
        if rule in column.problems:
            count, lines = column.problems[rule]
            hint = "; ".join(h for h, _ in column.hints.most_common(2) if h) if rule == "tipo" else ""
            out.append(Detail("CONTRACT_VIOLATION", "error", f"{clip(column.name, 60)}: {count} valori {message} (righe "
                              f"{', '.join(map(str, lines))}{'…' if count > len(lines) else ''}){f': {hint}' if hint else ''}", where))
    if column.max_empty is not None and column.empty > column.max_empty * rows:
        out.append(Detail("CONTRACT_VIOLATION", "error", f"{clip(column.name, 60)}: {column.empty} vuoti su {rows} righe, oltre la "
                          f"quota {column.max_empty:g}", where))
    if len(column.zones) > 1:
        out.append(Detail("CONTRACT_VIOLATION", "error", f"{clip(column.name, 60)}: alcune ore hanno il fuso e altre no: non si "
                          "possono ordinare", where))
    if "dubbio" in column.problems:
        count, lines = column.problems["dubbio"]
        out.append(Detail("NULL_AMBIGUOUS", "warning", f"{clip(column.name, 60)}: {count} testi come NULL, NA o NaN (righe "
                          f"{', '.join(map(str, lines))}{'…' if count > len(lines) else ''}): vuoti o testo? Dichiara null_text nel "
                          "contratto, [] se sono testo", where))
    return out


def check(root: Path, data: str, contract: str) -> tuple[str, dict, list[Detail]]:
    """(stato, conteggi, rilievi) di un CSV contro il suo contratto."""
    columns, nulls = load(root, contract)
    names, rows = tabular.rows(root, data)
    where, details = clip(data), CappedDetails()
    index = {name: i for i, name in enumerate(names)}
    for column in columns:
        if column.name not in index:
            details.add(Detail("CONTRACT_VIOLATION", "error", f"{clip(column.name, 60)}: la colonna manca", where))
    declared = {column.name for column in columns}
    headed = any(name in declared for name in names)
    for number, name in enumerate(names, 1):
        if name not in declared:  # senza intestazione il nome sarebbe un valore: si dice solo dov'è
            details.add(Detail("CONTRACT_VIOLATION", "error", f"La colonna {number} del file non è nel contratto"
                               + ("" if headed else ". Nessun nome corrisponde: la prima riga è l'intestazione?"), where))
    present = [(index[column.name], column) for column in columns if column.name in index]
    count = 0
    for line, values in rows:
        count += 1
        for i, column in present:
            _cell(column, values[i], line, nulls)
    for _, column in present:
        details.extend(_report(column, count, where))
    if not count:
        details.add(Detail("TABLE_EMPTY", "warning", "Nessuna riga di dati: il contratto non è stato provato", where))
    found = details.result()
    status = ("fail" if details.error_total else
              "not_run" if any(d.code in ("NULL_AMBIGUOUS", "TABLE_EMPTY") for d in found) else "pass")
    empty = {clip(c.name, 60): round(c.empty / count, 4) for _, c in present if c.empty}
    return status, {"rows": count, "columns": len(names), "empty": empty}, found
