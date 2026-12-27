"""Confronto tra lo schema di partenza e quello di destinazione (07 §3.3, decisione Q7).

Si leggono solo `CREATE TABLE`, `ALTER TABLE ... ADD` e le forme con cui pg_dump scrive la numerazione. Ogni
altra istruzione che può cambiare lo schema, e ogni pezzo non riconosciuto, si dichiara e l'esito è `not_run`. I
tipi si confrontano con una mappa scritta dall'utente: un tipo senza voce è `TYPE_MISMATCH`, mai un'ipotesi. Valori
predefiniti, `CHECK` e collation si confrontano come testo: due letterali diversi sono una perdita, due espressioni
diverse non si sanno giudicare (`not_run`) finché la mappa non le dichiara uguali in `expressions`; due letterali si
dichiarano uguali solo per una colonna. I nomi si confrontano senza schema e senza distinguere le maiuscole, perché
ogni motore le tratta a modo suo."""

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from avt import inputs, options, sqldialect
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.sqldialect import LITERALS, NAME, WORD, Token
from avt.text import CappedDetails, clip

MAX_TYPES = 1000
Type = tuple[str, tuple | None, str]  # (nome, argomenti, seguito come `UNSIGNED`)


class _Unknown(Exception):
    """(posizione, che cosa non è stato letto)."""


@dataclass(frozen=True)
class Expr:
    """Un'espressione: il testo da confrontare e, se è un solo valore scritto, `(genere, valore)`, con il tipo
    dell'eventuale `::tipo`."""
    text: str
    literal: tuple | None = None
    cast: Type | None = None


@dataclass
class Column:
    type: Type
    required: bool = False
    auto: tuple[int | None, int | None] | None = None  # numerazione automatica: (inizio, passo), `None` se non noti
    always: bool = False  # GENERATED ALWAYS: chi scrive non può scegliere il numero
    sequence: str | None = None  # la sequenza di `nextval('...')`
    default: Expr | None = None
    collation: Expr | None = None


@dataclass
class Table:
    name: str
    columns: dict[str, Column] = field(default_factory=dict)
    unsure: set[str] = field(default_factory=set)  # colonne non lette per intero
    kind: str = ""  # TEMPORARY, UNLOGGED
    primary: tuple[str, ...] | None = None  # nell'ordine scritto
    unique: set[frozenset] = field(default_factory=set)
    strict: set[frozenset] = field(default_factory=set)  # UNIQUE NULLS NOT DISTINCT
    collation: Expr | None = None
    rowid: bool = True
    foreign: list[tuple] = field(default_factory=list)  # (colonne, tabella, colonne riferite o None, delete, update)
    checks: list[Expr] = field(default_factory=list)
    indexes: int = 0
    partial: bool = False  # un ALTER su questa tabella non è stato letto


@dataclass
class Schema:
    tables: dict[str, Table] = field(default_factory=dict)
    notes: list[Detail] = field(default_factory=list)  # ciò che non è stato letto
    broken: bool = False
    sequences: dict[str, tuple[tuple, int]] = field(default_factory=dict)  # ((inizio, passo), posizione)
    unique_index: bool = False  # c'è un CREATE UNIQUE INDEX, che non si legge


# ------------------------------------------------------------------ elementi


class _Tokens:
    """Una vista `[at, end)` sugli elementi di un'istruzione, con le parentesi già abbinate."""

    def __init__(self, items: list[Token], closing: dict[int, int], at: int, end: int) -> None:
        self.items, self.closing, self.at, self.end = items, closing, at, end

    def key(self, ahead: int = 0) -> str:
        i = self.at + ahead
        return self.items[i][0] if i < self.end else ""

    def more(self) -> bool:
        return self.at < self.end

    def fail(self, what: str) -> _Unknown:
        token = self.items[min(self.at, len(self.items) - 1)]
        return _Unknown(token[3], what)

    def accept(self, *words: str) -> bool:
        if all(self.key(i) == word for i, word in enumerate(words)):
            self.at += len(words)
            return True
        return False

    def name(self) -> str:
        """Un nome, senza lo schema davanti."""
        while True:
            if not self.more() or self.items[self.at][1] not in (WORD, NAME):
                raise self.fail("nome non riconosciuto")
            value = self.items[self.at][2]
            self.at += 1
            if not self.accept("."):
                return value.casefold()

    def group(self) -> "_Tokens":
        """Il contenuto della parentesi che comincia qui."""
        close = self.closing.get(self.at) if self.key() == "(" else None
        if close is None or close >= self.end:
            raise self.fail("parentesi non riconosciuta")
        inner = _Tokens(self.items, self.closing, self.at + 1, close)
        self.at = close + 1
        return inner

    def parts(self) -> list["_Tokens"]:
        """Le parti separate da virgole fuori dalle parentesi."""
        out, start, i = [], self.at, self.at
        while i < self.end:
            if self.items[i][0] == "(" and i in self.closing:
                i = self.closing[i]
            elif self.items[i][0] == ",":
                out.append(_Tokens(self.items, self.closing, start, i))
                start = i + 1
            i += 1
        return [*out, _Tokens(self.items, self.closing, start, self.end)]

    def bare(self) -> "_Tokens":
        """La stessa vista senza le parentesi attorno."""
        at, end = self.at, self.end
        while end - at > 1 and self.items[at][0] == "(" and self.closing.get(at) == end - 1:
            at, end = at + 1, end - 1
        return _Tokens(self.items, self.closing, at, end)


def _view(items: list[Token]) -> _Tokens:
    closing, opened = {}, []
    for i, (key, *_rest) in enumerate(items):
        if key == "(":
            opened.append(i)
        elif key == ")" and opened:
            closing[opened.pop()] = i
    return _Tokens(items, closing, 0, len(items))


# ------------------------------------------------------------------ tipi

_MORE_WORDS = {"PRECISION", "VARYING", "LARGE", "OBJECT", "RAW"}
_AFTER_TYPE = (("WITH", "TIME", "ZONE"), ("WITHOUT", "TIME", "ZONE"), ("WITH", "LOCAL", "TIME", "ZONE"),
               ("UNSIGNED",), ("SIGNED",), ("ZEROFILL",), ("FOR", "BIT", "DATA"), ("[", "]"))
_POSTGRES = {
    "INT": "INTEGER", "INT4": "INTEGER", "INT8": "BIGINT", "INT2": "SMALLINT", "CHARACTER VARYING": "VARCHAR",
    "CHAR VARYING": "VARCHAR", "CHARACTER": "CHAR", "BPCHAR": "CHAR", "BOOL": "BOOLEAN", "DECIMAL": "NUMERIC",
    "FLOAT8": "DOUBLE PRECISION", "FLOAT4": "REAL", "FLOAT": "DOUBLE PRECISION"}
_SERIAL = {"SERIAL": "INTEGER", "SERIAL4": "INTEGER", "BIGSERIAL": "BIGINT", "SERIAL8": "BIGINT",
           "SMALLSERIAL": "SMALLINT", "SERIAL2": "SMALLINT"}


_SYSTEM = {"postgres": "PG_CATALOG", "mssql": "SYS", "db2": "SYSIBM"}  # lo schema dei tipi predefiniti


def _type(tokens: _Tokens, dialect: str) -> Type:
    if not tokens.more() or tokens.items[tokens.at][1] not in (WORD, NAME):
        raise tokens.fail("tipo non riconosciuto")
    schema = ""
    while tokens.key(1) == ".":
        schema = tokens.items[tokens.at][2].upper()
        tokens.at += 2
    words = [tokens.name().upper()]
    if schema and schema != _SYSTEM.get(dialect):
        words = [f"{schema}.{words[0]}"]  # `altro.numeric` non è `numeric`
    while tokens.key() in _MORE_WORDS or (words[0] == "NATIONAL" and tokens.key() in ("CHAR", "CHARACTER")) or (
            words[0] == "LONG" and tokens.key() == "VARCHAR"):
        words.append(tokens.key())
        tokens.at += 1
    name, args, after = " ".join(words), None, []
    if tokens.key() == "(":
        args = tuple(tuple(part.items[i][2] if part.items[i][1] not in LITERALS else f"'{part.items[i][2]}'"
                           for i in range(part.at, part.end)) for part in tokens.group().parts())
    found = True
    while found:
        found = next((words for words in _AFTER_TYPE if tokens.accept(*words)), None)
        if found:
            after.extend(found)
    if dialect != "postgres":
        return name, args, " ".join(after)
    free = name == "BPCHAR" and args is None  # a differenza di `char`, non taglia a un carattere
    name, end = _POSTGRES.get(name, name) if (name, args is None) != ("FLOAT", False) else name, " ".join(after)
    if name in ("TIMESTAMP", "TIME"):
        name, end = (name + "TZ" if end == "WITH TIME ZONE" else name), "" if end.endswith("TIME ZONE") else end
    if name == "NUMERIC" and args and len(args) == 1:
        args = (*args, ("0",))
    if name == "CHAR" and args is None and not free:
        args = (("1",),)
    return name, args, end


# ------------------------------------------------------------------ espressioni

_NUMBER = re.compile(r"[0-9]{1,100}(?:\.[0-9]{0,100})?|\.[0-9]{1,100}")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "b": "\b", "Z": "\x1a"}


def _literal(tokens: _Tokens, dialect: str) -> tuple | None:
    """`(genere, valore)` se la vista è un solo valore scritto, con segno o prefisso."""
    items = tokens.items[tokens.at:tokens.end]
    keys = [item[0] for item in items]
    if len(items) == 2 and keys[0] in ("+", "-") and _NUMBER.fullmatch(keys[1]):
        return "n", Decimal(keys[1]) * (-1 if keys[0] == "-" else 1)
    if len(items) == 1 and items[0][1] == WORD and keys[0] in ("TRUE", "FALSE", "NULL"):
        return ("null", None) if keys[0] == "NULL" else ("b", keys[0] == "TRUE")
    if len(items) == 1 and _NUMBER.fullmatch(keys[0]):
        return "n", Decimal(keys[0])
    if not items or items[-1][1] not in LITERALS or len(items) > 2:
        return None
    prefix, raw = keys[0] if len(items) == 2 else "", items[-1][2]
    if prefix in ("Q", "NQ") and dialect == "oracle":
        return "s", raw
    if prefix not in ("", "N", "E") or (prefix == "E" and "\\" in raw):
        return None
    if dialect == "mysql":
        raw = re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[1]), raw, flags=re.S)
    # in Oracle il testo vuoto è NULL
    return ("null", None) if dialect == "oracle" and not raw else ("s", raw.replace("''", "'"))


def _expr(tokens: _Tokens, dialect: str) -> Expr:
    tokens = tokens.bare()
    text = " ".join(f"'{raw}'" if kind in LITERALS else raw.upper() for _, kind, raw, _ in tokens.items[tokens.at:tokens.end])
    value = _literal(tokens, dialect)
    # pg_dump scrive 'x'::character varying: conta il valore, se il cast è il tipo della colonna
    cast = next((i for i in range(tokens.at, tokens.end) if tokens.items[i][0] == "::"), None) if dialect == "postgres" else None
    if cast is not None:
        after = _Tokens(tokens.items, tokens.closing, cast + 1, tokens.end)
        try:
            kind = _type(after, dialect)
        except _Unknown:
            return Expr(text)
        if not after.more() and (value := _literal(_Tokens(tokens.items, tokens.closing, tokens.at, cast).bare(), dialect)):
            return Expr(text, value, kind)
    return Expr(text, value)


def _same_literal(a: tuple, b: tuple, numeric: bool = False) -> bool | None:
    """Se due valori scritti sono lo stesso, in una colonna di numeri o no; `None` se dipende dal tipo della colonna."""
    if numeric and {a[0], b[0]} <= {"n", "s"} and all(_NUMBER.fullmatch(str(v).removeprefix("-")) for _, v in (a, b)):
        return Decimal(a[1]) == Decimal(b[1])
    if a[0] == b[0]:
        return a[1] == b[1]
    kinds = {a[0]: a[1], b[0]: b[1]}
    if "n" in kinds and "b" in kinds:
        return kinds["n"] == kinds["b"] if kinds["n"] in (0, 1) else None
    if "s" in kinds and "b" in kinds:
        return (kinds["s"] == "1") == kinds["b"] if kinds["s"] in ("0", "1") else None
    if "s" in kinds and "n" in kinds and _NUMBER.fullmatch(kinds["s"].removeprefix("-")):
        if Decimal(kinds["s"]) != kinds["n"]:
            return False
        return True if kinds["s"] == str(kinds["n"]) else None  # '01' e 1 sono uguali solo in una colonna di numeri
    return None


@lru_cache(maxsize=4096)
def _shown(kind: Type) -> str:
    name, args, after = kind
    inner = "" if args is None else "(" + ",".join(" ".join(a) for a in args) + ")"
    return clip(redact(f"{name}{inner}{' ' * bool(after)}{after}"), 80)


# cifre che ci stanno sempre negli interi di PostgreSQL, e ordine di grandezza degli interi con segno
_DIGITS = {"SMALLINT": 4, "INTEGER": 9, "BIGINT": 18, "REAL": 6, "DOUBLE PRECISION": 15}
_RANK = {"TINYINT": 1, "SMALLINT": 2, "MEDIUMINT": 3, "INT": 3, "INTEGER": 3, "BIGINT": 4}
_NUMERIC = set(_RANK) | set(_DIGITS) | {"NUMBER", "NUMERIC", "DECIMAL", "DEC", "FLOAT", "DOUBLE"}
_TIMES = {"TIMESTAMP", "TIME", "DATETIME", "DATETIME2", "DATETIMEOFFSET", "TIMESTAMPTZ", "TIMETZ"}


def _sizes(args: tuple | None) -> list[int] | None:
    out = []
    for arg in args or ():
        if not re.fullmatch("[0-9]{1,9}", arg[0] if arg else "") or (arg[1:] and arg[1].upper() not in ("CHAR", "BYTE")):
            return None
        out.append(int(arg[0]))
    return out


_NUMBERS = {"NUMBER", "NUMERIC", "DECIMAL", "DEC"}
_WHOLE = {"oracle": [38, 0], "mysql": [10, 0], "mssql": [18, 0], "db2": [5, 0]}  # DECIMAL senza argomenti
_LONG = {"TINYTEXT": [255], "TEXT": [65535], "MEDIUMTEXT": [16777215]}  # in MySQL


def _limits(kind: Type, dialect: str) -> tuple[str, list[int] | None]:
    """Nome e dimensioni di un tipo di partenza; una lista vuota se non ha limite, `None` se non si sa."""
    name, args, _ = kind
    if dialect == "oracle" and name in ("INTEGER", "INT", "SMALLINT"):
        return "NUMBER", [38, 0]
    if dialect == "oracle" and args and args[0] == ("*",):
        args = (("38",), *args[1:])
    if args is not None:
        return name, [] if [a.upper() for arg in args for a in arg] == ["MAX"] else _sizes(args)
    if name in _NUMBERS and name != "NUMBER":
        return name, _WHOLE.get(dialect, [])
    if dialect == "mysql" and name in _LONG:
        return name, _LONG[name]
    return name, [1] if name in ("CHAR", "NCHAR") or (dialect == "mssql" and "CHAR" in name) else []


def _fits(old: Type, new: Type, dialect: str) -> bool | None:
    """Se ogni valore del tipo di partenza sta in quello PostgreSQL di destinazione; `None` se non si sa."""
    (name, size), after, (target, limits, _) = _limits(old, dialect), old[2], new
    limit = _sizes(limits)
    zone = after.startswith("WITH ") or name in ("DATETIMEOFFSET", "TIMESTAMPTZ", "TIMETZ")
    if zone and target in ("TIMESTAMP", "TIME", "DATE"):
        return False  # il fuso sparisce
    if target == "DATE" and (name in ("DATETIME", "DATETIME2", "TIMESTAMP") or (name == "DATE" and dialect == "oracle")):
        return False  # l'ora sparisce
    if size is None or limit is None:
        return None
    if name in _RANK:  # la lunghezza di INT(11) è solo di visualizzazione
        need = _RANK[name] + ("UNSIGNED" in after and name in ("SMALLINT", "INT", "INTEGER", "BIGINT"))
        if target == "NUMERIC":
            return not limit or limit[0] - limit[-1] >= 20 or None
        return _RANK[target] >= need if target in _RANK else None
    text = "CHAR" in name or "TEXT" in name or "LOB" in name or name in ("LONG", "XML", "XMLTYPE", "CHARACTER LARGE OBJECT")
    if not size:
        if name in _NUMBERS and target in ("NUMERIC", *_DIGITS):
            return target == "NUMERIC" and not limit
        return (target == "TEXT" or not limit) if text and target in ("TEXT", "VARCHAR", "CHAR") else None
    if target == "TEXT" or (target == "VARCHAR" and not limit) or (
            target == "BYTEA" and (name in ("RAW", "BINARY", "VARBINARY") or after == "FOR BIT DATA")):
        return True
    if name in _NUMBERS:
        whole, scale = size[0] - (size[1] if len(size) > 1 else 0), size[1] if len(size) > 1 else 0
        if target == "NUMERIC":
            return not limit or (limit[0] - limit[-1] >= whole and limit[-1] >= scale)
        if target in ("REAL", "DOUBLE PRECISION"):
            return size[0] <= _DIGITS[target]
        return scale == 0 and whole <= _DIGITS[target] if target in _DIGITS else None
    if name in _TIMES:
        return size[0] <= (limit[0] if limit else 6) if target in _TIMES else None
    if name == "FLOAT":
        return size[0] <= {"REAL": 24, "DOUBLE PRECISION": 53}[target] if target in ("REAL", "DOUBLE PRECISION") else None
    return size[0] <= limit[0] if text and target in ("VARCHAR", "CHAR") and limit else None


_HOLE = re.compile(r"[a-z]")
_ANY = ((".", ".", "."),)


class TypeMap:
    """La mappa dei tipi. `n` minuscola vale per un argomento qualunque, `(...)` per tutti; vince la voce con
    meno segnaposto. `expressions` elenca le espressioni diverse già verificate come uguali: ovunque, o per una
    sola colonna con `tabella.colonna: {partenza: destinazione}`."""

    def __init__(self, data: dict) -> None:
        if unknown := set(data) - {"source", "target", "types", "expressions"}:
            raise _invalid(f"chiavi non previste: {clip(', '.join(sorted(map(str, unknown))))}")
        self.source, self.target = (self._dialect(data, key) for key in ("source", "target"))
        types = data.get("types")
        if not isinstance(types, dict) or not types:
            raise _invalid("types deve essere una mappa non vuota: TIPO: tipo di destinazione")
        if len(types) > MAX_TYPES:
            raise _invalid(f"al massimo {MAX_TYPES} tipi")
        self.rules: dict[tuple, dict[tuple | None, list[Type]]] = {}
        self.known: dict[Type, list[tuple[Type, bool]] | None] = {}
        for key, value in types.items():
            name, args, after = self._parse(key, self.source)
            holes = self._holes(args)
            targets = [self._parse(v, self.target) for v in (value if isinstance(value, list) else [value])]
            if not targets:
                raise _invalid(f"{clip(key)}: nessun tipo di destinazione")
            if any(self._holes(t[1]) - holes for t in targets):
                raise _invalid(f"{clip(key)}: il tipo di destinazione usa un segnaposto che non c'è")
            args = None if args is None else tuple(
                tuple(w if _HOLE.fullmatch(w) or w[:1] == "'" else w.upper() for w in a) for a in args)
            group = self.rules.setdefault((name, after, args if args == _ANY else None if args is None else len(args)), {})
            shape = self._shape(args)
            if any(self._shape(other) == shape for other in group if self._holes(args) or other == args):
                raise _invalid(f"{clip(key)}: due voci per lo stesso tipo")
            group[args] = targets
        # per colonna, o "" se vale ovunque: {testo di partenza: (destinazione, coppia da mostrare)}
        self.pairs: dict[str, dict[str, tuple[Expr, str]]] = {}
        pairs = data.get("expressions", {})
        if not isinstance(pairs, dict):
            raise _invalid("expressions deve essere una mappa espressione: espressione")
        everywhere = {key: value for key, value in pairs.items() if not isinstance(value, dict)}
        self._declare("", everywhere)
        for key, value in pairs.items():
            if isinstance(value, dict):
                place = str(key).strip().casefold()
                if not re.fullmatch(r"[^.]+\.[^.]+", place) or not value or place in self.pairs:
                    raise _invalid(f"expressions: {clip(key)} deve essere una sola volta tabella.colonna, con le sue coppie")
                self._declare(place, value)
        if sum(map(len, self.pairs.values())) > MAX_TYPES:
            raise _invalid(f"expressions: al massimo {MAX_TYPES} coppie")

    def _declare(self, place: str, pairs: dict) -> None:
        if len(pairs) > MAX_TYPES:
            raise _invalid(f"expressions: al massimo {MAX_TYPES} coppie")
        found = self.pairs.setdefault(place, {})
        for key, value in pairs.items():
            old, new = self._expression(key, self.source), self._expression(value, self.target)
            if not place and (old.literal or new.literal):
                raise _invalid(f"expressions: {clip(redact(f'{old.text} = {new.text}'))}: un valore scritto si dichiara uguale solo "
                               "per una colonna, con tabella.colonna: {partenza: destinazione}")
            if old.text in found:
                raise _invalid(f"expressions: {clip(key)} compare due volte")
            found[old.text] = new, clip(redact(f"{old.text} = {new.text}"))

    @staticmethod
    def _expression(value, dialect: str) -> Expr:
        text = str(value).strip()  # un numero o un booleano di YAML si scrive come in SQL
        reading = sqldialect.read(text, dialect) if isinstance(value, (str, int, float)) and 0 < len(text) <= 2000 else None
        if reading is None or len(reading.statements) != 1 or reading.broken is not None or ";" in text:
            raise _invalid(f"expressions: non è un'espressione: {clip(value)}")
        return _expr(_view(reading.statements[0]), dialect)

    @staticmethod
    def _dialect(data: dict, key: str) -> str:
        if data.get(key) not in sqldialect.LEXERS:
            raise _invalid(f"{key} deve essere uno di {', '.join(sqldialect.LEXERS)}")
        return data[key]

    @staticmethod
    def _parse(value, dialect: str) -> Type:
        if not isinstance(value, str) or len(value) > 500:
            raise _invalid(f"tipo non valido: {clip(value)}")
        reading = sqldialect.read(value, dialect)
        if len(reading.statements) != 1 or reading.broken is not None or ";" in value:
            raise _invalid(f"tipo non valido: {clip(value)}")
        tokens = _view(reading.statements[0])
        try:
            kind = _type(tokens, dialect)
        except _Unknown:
            raise _invalid(f"tipo non valido: {clip(value)}") from None
        if tokens.more():
            raise _invalid(f"tipo non valido: {clip(value)}")
        return kind

    @staticmethod
    def _holes(args: tuple | None) -> set[str]:
        return {word for arg in args or () for word in arg if _HOLE.fullmatch(word)}

    @staticmethod
    def _shape(args: tuple | None) -> tuple | None:
        return None if args is None else tuple(tuple("?" if _HOLE.fullmatch(w) else w for w in a) for a in args)

    def accepted(self, kind: Type) -> list[tuple[Type, bool]] | None:
        """I tipi ammessi nella destinazione, e se perdono un argomento della partenza; `None`
        se la mappa non ha una voce, o ne ha due ugualmente precise."""
        name, args, after = kind
        kind = (name, None if args is None else tuple(tuple(w if w[:1] == "'" else w.upper() for w in a) for a in args), after)
        if kind not in self.known:
            self.known[kind] = self._find(*kind)
        return self.known[kind]

    def _find(self, name: str, args: tuple | None, after: str) -> list[tuple[Type, bool]] | None:
        matches = []
        for pattern, targets in self.rules.get((name, after, None if args is None else len(args)), {}).items():
            values = self._match(pattern, args)
            if values is not None:
                holes = self._holes(pattern)
                matches.append((len(holes), [
                    ((t[0], t[1] and tuple(tuple(values.get(w, w) for w in a) for a in t[1]), t[2]),
                     bool(holes - self._holes(t[1]))) for t in targets]))
        if not matches and args is not None:
            targets = self.rules.get((name, after, _ANY), {}).get(_ANY)
            return targets and [((t[0], args, t[2]), False) if t[1] == _ANY else (t, True) for t in targets]
        fewest = min((count for count, _ in matches), default=0)
        best = [targets for count, targets in matches if count == fewest]
        return best[0] if len(best) == 1 else None

    @staticmethod
    def _match(pattern: tuple | None, args: tuple | None) -> dict[str, str] | None:
        values: dict[str, str] = {}
        for expected, found in zip(pattern or (), args or ()):
            if len(expected) != len(found):
                return None
            for want, word in zip(expected, found):
                if _HOLE.fullmatch(want) and word.isdigit():
                    if values.setdefault(want, word) != word:
                        return None
                elif want != word:
                    return None
        return values


def _invalid(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", f"Mappa dei tipi: {message}", status="fail")


def _same_type(a: Type, b: Type) -> bool:
    def plain(kind: Type) -> tuple:
        return kind[0], kind[1] and tuple(tuple(w if w[:1] == "'" else w.upper() for w in a) for a in kind[1]), kind[2]

    return plain(a) == plain(b)


# ------------------------------------------------------------------ istruzioni

_COLUMN_STARTS = {"NOT", "NULL", "CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK", "REFERENCES", "COLLATE", "COMMENT", "GENERATED",
                  "AUTO_INCREMENT", "IDENTITY", "ON", "ENABLE", "FOR", "WITH", "CHARACTER", "CHARSET"}
_HARMLESS = {"SET", "USE", "COMMENT", "INSERT", "SELECT", "GRANT", "REVOKE", "BEGIN", "COMMIT", "START", "PROMPT", "PRINT"}
_DDL = {"CREATE", "ALTER", "DROP", "RENAME", "EXEC", "EXECUTE", "INTO"}
_STORAGE = {"PCTFREE", "PCTUSED", "INITRANS", "MAXTRANS"}
# dopo le colonne: ciò che riguarda solo come il motore conserva i dati. Il resto si dichiara
_TAIL = {"SEGMENT", "CREATION", "IMMEDIATE", "DEFERRED", "NOCOMPRESS", "COMPRESS", "BASIC", "LOGGING", "NOLOGGING", "NOCACHE",
         "CACHE", "MONITORING", "NOMONITORING", "NOPARALLEL", "DEFAULT", "CHARACTER", "STRICT", ","}
_TAIL_VALUES = _STORAGE | {"TABLESPACE", "ON", "TEXTIMAGE_ON", "ENGINE", "AUTO_INCREMENT", "CHARSET", "SET", "ROW_FORMAT",
                           "COMMENT", "IN", "KEY_BLOCK_SIZE"}
_TAIL_WITH = {"FILLFACTOR", "DATA_COMPRESSION", "NONE", "ROW", "PAGE", "=", ","}
_SEQUENCE_WORDS = (("NO", "MINVALUE"), ("NO", "MAXVALUE"), ("NO", "CYCLE"), ("NO", "CACHE"), ("NO", "ORDER"), ("NOMINVALUE",),
                   ("NOMAXVALUE",), ("NOCYCLE",), ("NOCACHE",), ("NOORDER",), ("ORDER",), ("NOKEEP",), ("NOSCALE",), (",",))
_AUTO = re.compile(r"\bNEXTVAL\b|\bNEXT VALUE FOR\b")
_NEXTVAL = re.compile(r"""NEXTVAL \( '(?:[^'.]+\.)?"?([^'".]+)"?'(?: :: REGCLASS)? \)""")
_OTHER_CHANGES = {"DROP", "MODIFY", "CHANGE", "RENAME"}  # in un ALTER TABLE, dopo un primo ADD


def _column_list(tokens: _Tokens) -> list[str]:
    """`(a, b(10) ASC)`: i nomi, senza ordine. Un prefisso resta nel nome: `b(10)` non è `b`."""
    names = []
    for part in tokens.group().parts():
        names.append(part.name())
        if part.key() == "(":
            names[-1] += f"({' '.join(t[2] for t in part.items[part.at + 1:part.closing.get(part.at, part.at + 1)])})"
            part.group()
        part.accept("ASC") or part.accept("DESC")
        if part.more():
            raise part.fail("elenco di colonne non riconosciuto")
    return names


def _action(tokens: _Tokens) -> str:
    for words in (("SET", "NULL"), ("SET", "DEFAULT"), ("NO", "ACTION"), ("CASCADE",), ("RESTRICT",)):
        if tokens.accept(*words):
            return "NO ACTION" if words[0] == "RESTRICT" else " ".join(words)
    raise tokens.fail("azione di una chiave esterna non riconosciuta")


def _reference(tokens: _Tokens, columns: list[str]) -> tuple:
    table = tokens.name()
    wanted = _column_list(tokens) if tokens.key() == "(" else None
    actions = {"DELETE": "NO ACTION", "UPDATE": "NO ACTION"}
    while tokens.key() == "ON" and tokens.key(1) in actions:
        which = tokens.key(1)
        tokens.at += 2
        actions[which] = _action(tokens)
    if wanted and len(wanted) != len(columns):
        raise tokens.fail("chiave esterna non riconosciuta")
    return tuple(columns), table, wanted and tuple(wanted), actions["DELETE"], actions["UPDATE"]


_HARMLESS_OPTIONS = (("ENABLE",), ("VALIDATE",), ("NOT", "DEFERRABLE"), ("INITIALLY", "IMMEDIATE"), ("COMPUTE", "STATISTICS"),
                     ("LOGGING",), ("NOLOGGING",))


def _options(tokens: _Tokens) -> None:
    """Dopo un vincolo: opzioni che non cambiano ciò che il vincolo garantisce."""
    while tokens.more():
        if tokens.key() in _STORAGE and tokens.key(1).isdigit():
            tokens.at += 2
        elif tokens.accept("USING", "INDEX"):  # con o senza il nome dell'indice
            if tokens.more() and tokens.items[tokens.at][1] == NAME:
                tokens.name()
        elif tokens.accept("WITH") or tokens.accept("STORAGE"):
            tokens.group()
        elif tokens.accept("TABLESPACE") or tokens.accept("USING") or (
                tokens.key(1) not in ("DELETE", "UPDATE") and tokens.accept("ON")):
            tokens.name()
        elif not any(tokens.accept(*words) for words in _HARMLESS_OPTIONS):
            raise tokens.fail("opzione di un vincolo non riconosciuta")


def _integer(tokens: _Tokens) -> int:
    sign = -1 if tokens.accept("-") else 1
    if not re.fullmatch("[0-9]{1,40}", tokens.key()):
        raise tokens.fail("numerazione automatica: numero non riconosciuto")
    tokens.at += 1
    return sign * int(tokens.items[tokens.at - 1][0])


def _identity(tokens: _Tokens, dialect: str) -> tuple[int, int]:
    """(inizio, passo) dopo `IDENTITY`. Le opzioni stanno tra parentesi, o in Oracle anche senza."""
    inside = tokens.key() == "("
    options = tokens.group() if inside else tokens
    start = step = 1
    if dialect == "mssql":
        if inside:
            start = _integer(options)
            if not options.accept(","):
                raise options.fail("IDENTITY non riconosciuta")
            step = _integer(options)
    else:
        while options.more():
            if options.accept("START"):
                options.accept("WITH")
                start = _integer(options)
            elif options.accept("INCREMENT"):
                options.accept("BY")
                step = _integer(options)
            elif options.accept("MINVALUE") or options.accept("CACHE"):
                _integer(options)
            elif options.accept("MAXVALUE"):
                if _integer(options) < 2 ** 31 - 1:
                    raise options.fail("numerazione automatica con un massimo")
            elif options.accept("SEQUENCE", "NAME") or options.accept("AS"):  # AS: il tipo, in CREATE SEQUENCE
                options.name()
            elif not any(options.accept(*words) for words in _SEQUENCE_WORDS):
                break
    if inside and options.more():
        raise options.fail("opzione della numerazione automatica non riconosciuta")
    return start, step


def _cluster(tokens: _Tokens) -> None:
    tokens.accept("CLUSTERED") or tokens.accept("NONCLUSTERED")


def _collation(tokens: _Tokens) -> Expr:
    return Expr(f"COLLATE {tokens.name().upper()}")


class _Reader:
    def __init__(self, dialect: str, where: str, lines: sqldialect.Lines) -> None:
        self.dialect, self.where, self.lines = dialect, where, lines
        self.schema = Schema()

    def note(self, position: int, message: str) -> None:
        self.schema.notes.append(Detail("SQL_UNCHECKED", "warning", message, f"{self.where}:{self.lines.at(position)}"))

    # ---- istruzioni

    def statement(self, items: list[Token]) -> None:
        while items and items[0][0] == "/":  # SQL*Plus: esegue ciò che precede
            items = items[1:]
        if not items:
            return
        tokens, first = _view(items), items[0]
        try:
            if tokens.accept("CREATE"):
                kind = ""
                while tokens.key() in ("GLOBAL", "LOCAL", "TEMPORARY", "TEMP", "UNLOGGED"):
                    kind = "UNLOGGED" if tokens.key() == "UNLOGGED" else "TEMPORARY"
                    tokens.at += 1
                if tokens.accept("TABLE"):
                    return self._create(tokens, kind)
                if self.dialect == "postgres" and not kind and tokens.accept("SEQUENCE"):
                    return self._sequence(tokens)
                self.schema.unique_index = self.schema.unique_index or tokens.key() == "UNIQUE"
            elif tokens.accept("ALTER", "TABLE"):
                return self._alter(tokens)
            elif self.dialect == "postgres" and tokens.accept("ALTER", "SEQUENCE"):
                return self._alter_sequence(tokens)
            elif first[0] in _HARMLESS and first[1] == WORD and not any(t[1] == WORD and t[0] in _DDL for t in items[1:]
                                                                       if first[0] != "INSERT" or t[0] != "INTO"):
                return None
        except _Unknown as exc:
            return self.note(*exc.args)
        words = " ".join(t[0] for t in items[:3] if t[1] == WORD)
        return self.note(first[3], f"Istruzione non letta: {clip(words, 60) or '?'}. Si leggono solo CREATE TABLE e ALTER "
                         "TABLE ... ADD: il suo effetto va controllato a mano")

    def _create(self, tokens: _Tokens, kind: str) -> None:
        tokens.accept("IF", "NOT", "EXISTS")
        begin = tokens.at
        name = tokens.name()
        if tokens.key() != "(":
            raise tokens.fail("CREATE TABLE senza elenco di colonne")
        body = tokens.group()
        if name in self.schema.tables:
            raise _Unknown(tokens.items[begin][3], f"Tabella {clip(name)} creata due volte, o in due schemi: la seconda non è "
                           "letta")
        table = self.schema.tables[name] = Table(name, kind=kind)
        for part in body.parts():
            self._element(table, part)
        while tokens.more():
            self._tail(table, tokens)

    @staticmethod
    def _tail(table: Table, tokens: _Tokens) -> None:
        key = tokens.key()
        if tokens.accept("WITHOUT", "ROWID"):
            table.rowid = False
        elif tokens.accept("COLLATE"):
            tokens.accept("=")
            table.collation = _collation(tokens)
        elif tokens.accept("STORAGE"):
            tokens.group()
        elif key == "WITH" and tokens.key(1) == "(":
            tokens.at += 1
            group = tokens.group()
            if any(t[0] not in _TAIL_WITH and not t[0].isdigit() for t in group.items[group.at:group.end]):
                raise tokens.fail(f"opzioni di {clip(table.name)} non lette")
        elif key in _TAIL_VALUES and tokens.key(1) != "COMMIT" and tokens.at + 1 < tokens.end:
            tokens.at += 1
            tokens.accept("=")
            tokens.at += 1
        elif key in _TAIL:
            tokens.at += 1
        else:
            raise tokens.fail(f"Dopo le colonne di {clip(table.name)} c'è altro che non è letto")

    def _sequence(self, tokens: _Tokens) -> None:
        tokens.accept("IF", "NOT", "EXISTS")
        begin = tokens.at
        name = tokens.name()
        if name in self.schema.sequences:
            raise tokens.fail(f"Sequenza {clip(name)} creata due volte, o in due schemi")
        self.schema.sequences[name] = (None, None), tokens.items[begin][3]  # finché non è letta per intero
        numbers = _identity(tokens, self.dialect)
        if tokens.more():
            raise tokens.fail(f"Sequenza {clip(name)}: opzione non letta")
        self.schema.sequences[name] = numbers, tokens.items[begin][3]

    def _alter_sequence(self, tokens: _Tokens) -> None:
        tokens.accept("IF", "EXISTS")
        name = tokens.name()
        if (tokens.accept("OWNER", "TO") or tokens.accept("OWNED", "BY")) and tokens.name() and not tokens.more():
            return
        if name in self.schema.sequences:
            self.schema.sequences[name] = (None, None), self.schema.sequences[name][1]
        raise tokens.fail(f"ALTER SEQUENCE {clip(name)}: si leggono solo OWNED BY e OWNER TO")

    def _alter(self, tokens: _Tokens) -> None:
        tokens.accept("IF", "EXISTS")
        tokens.accept("ONLY")
        begin = tokens.at
        name = tokens.name()
        table = self.schema.tables.get(name)
        if (tokens.accept("OWNER", "TO") or tokens.accept("CHECK", "CONSTRAINT")) and tokens.name() and not tokens.more() and (
                table or name in self.schema.sequences):
            return  # il proprietario non è lo schema; CHECK CONSTRAINT riattiva un vincolo già scritto
        if table is None:
            raise _Unknown(tokens.items[begin][3], f"ALTER TABLE su {clip(name)}, che il file non crea")
        notes = len(self.schema.notes)
        try:
            self._changes(table, tokens)
        except _Unknown:
            table.partial = True
            raise
        table.partial = table.partial or len(self.schema.notes) > notes

    def _changes(self, table: Table, tokens: _Tokens) -> None:
        tokens.accept("WITH", "CHECK")
        unread = f"ALTER TABLE {clip(table.name)}: si leggono solo ADD, ALTER COLUMN ... SET DEFAULT e ADD GENERATED"
        if tokens.key() not in ("ADD", "ALTER"):
            raise tokens.fail(unread)
        for part in tokens.parts():
            if part.accept("ALTER"):
                part.accept("COLUMN")
                name = part.name()
                column = table.columns.get(name)
                if column and part.accept("SET", "DEFAULT") and part.more():
                    column.default = column.auto = column.sequence = None
                    self._default(column, part)
                    continue
                if column and part.accept("ADD") and part.key() == "GENERATED":
                    self._clause(table, column, name, part)
                    if not part.more():
                        continue
                raise part.fail(unread)
            if part.key() in _OTHER_CHANGES:
                raise part.fail(unread)
            part.accept("ADD")
            part.accept("COLUMN")
            part.accept("IF", "NOT", "EXISTS")
            if part.key() == "(":
                group = part.group()
                if part.more():
                    raise part.fail("ALTER TABLE ... ADD non riconosciuto")
                for inner in group.parts():
                    self._element(table, inner)
            else:
                self._element(table, part)

    # ---- elementi di una tabella

    def _element(self, table: Table, tokens: _Tokens) -> None:
        try:
            if tokens.accept("CONSTRAINT") and tokens.key() not in ("PRIMARY", "UNIQUE", "CHECK", "FOREIGN"):
                tokens.name()
            key = tokens.key()
            if key in ("PRIMARY", "UNIQUE", "FOREIGN", "CHECK", "DEFAULT"):
                return self._constraint(table, tokens)
            if (key in ("KEY", "INDEX", "FULLTEXT", "SPATIAL") and self.dialect == "mysql") or (
                    key == "INDEX" and self.dialect == "mssql"):
                table.indexes += 1
                return None
            if key in ("LIKE", "EXCLUDE", "PERIOD") and tokens.items[tokens.at][1] == WORD:
                raise tokens.fail(f"{key} in una tabella non è letto")
            return self._column(table, tokens)
        except _Unknown as exc:
            return self.note(exc.args[0], f"{clip(table.name)}: {exc.args[1]}")

    def _constraint(self, table: Table, tokens: _Tokens) -> None:
        if tokens.accept("PRIMARY", "KEY"):
            _cluster(tokens)
            columns = _column_list(tokens)
            table.primary = tuple(columns)
        elif tokens.accept("UNIQUE"):
            strict = self._nulls(tokens)
            tokens.accept("KEY") or tokens.accept("INDEX")
            _cluster(tokens)
            if tokens.key() != "(":
                tokens.name()
            names = frozenset(_column_list(tokens))
            table.unique.add(names)
            table.strict.update({names} if strict else ())
        elif tokens.accept("FOREIGN", "KEY"):
            if tokens.key() != "(":
                tokens.name()
            columns = _column_list(tokens)
            if not tokens.accept("REFERENCES"):
                raise tokens.fail("chiave esterna non riconosciuta")
            table.foreign.append(_reference(tokens, columns))
        elif tokens.accept("CHECK"):
            table.checks.append(_expr(tokens.group(), self.dialect))
        elif tokens.accept("DEFAULT"):  # SQL Server: DEFAULT valore FOR colonna
            begin = tokens.at
            while tokens.more() and tokens.key() != "FOR":
                tokens.at = tokens.closing.get(tokens.at, tokens.at) + 1
            value = _Tokens(tokens.items, tokens.closing, begin, tokens.at)
            if not tokens.accept("FOR"):
                raise tokens.fail("valore predefinito non riconosciuto")
            column = table.columns.get(tokens.name())
            if column is None:
                raise tokens.fail("valore predefinito di una colonna non letta")
            self._default(column, value)
        else:
            raise tokens.fail("vincolo non riconosciuto")
        _options(tokens)

    @staticmethod
    def _nulls(tokens: _Tokens) -> bool:
        """Dopo `UNIQUE`, in PostgreSQL: `NULLS NOT DISTINCT` rifiuta anche due NULL."""
        if tokens.accept("NULLS", "NOT", "DISTINCT"):
            return True
        tokens.accept("NULLS", "DISTINCT")
        return False

    def _default(self, column: Column, tokens: _Tokens) -> None:
        value = _expr(tokens, self.dialect)
        if _AUTO.search(value.text) and not value.literal:
            column.auto = column.auto or (None, None)
            if self.dialect == "postgres" and (found := _NEXTVAL.fullmatch(value.text)):
                column.sequence = found[1].casefold()
        elif value.text and value.literal != ("null", None):
            if value.cast and (value.cast[0], value.cast[2]) != (column.type[0], column.type[2]) or (
                    value.cast and value.cast[1] not in (None, column.type[1])):
                value = Expr(value.text)  # il cast può cambiare il valore prima che arrivi alla colonna
            column.default = value

    def _column(self, table: Table, tokens: _Tokens) -> None:
        begin = tokens.at
        name = tokens.name()
        if name in table.columns or name in table.unsure:
            table.unsure.add(name)
            raise _Unknown(tokens.items[begin][3], f"colonna {clip(name)} ripetuta, anche solo con maiuscole diverse")
        if tokens.key() == "AS":
            table.unsure.add(name)
            raise tokens.fail(f"colonna calcolata {clip(name)} non letta")
        table.unsure.add(name)  # finché non è letta per intero
        column = Column(_type(tokens, self.dialect))
        if self.dialect == "postgres" and column.type[0] in _SERIAL:
            column = Column((_SERIAL[column.type[0]], None, ""), required=True, auto=(1, 1))
        table.columns[name] = column
        while tokens.more():
            self._clause(table, column, name, tokens)
        table.unsure.discard(name)

    def _clause(self, table: Table, column: Column, name: str, tokens: _Tokens) -> None:
        if tokens.accept("CONSTRAINT"):
            tokens.name()
        elif tokens.accept("NOT", "NULL"):
            column.required = True
        elif tokens.accept("NULL") or tokens.accept("ENABLE"):
            pass
        elif tokens.accept("DEFAULT"):
            begin = tokens.at
            while tokens.more() and (tokens.at == begin or tokens.key() not in _COLUMN_STARTS):
                if tokens.accept("::"):
                    _type(tokens, self.dialect)  # `character varying` non è l'inizio di un altro pezzo
                else:
                    tokens.at = tokens.closing.get(tokens.at, tokens.at) + 1
            self._default(column, _Tokens(tokens.items, tokens.closing, begin, tokens.at))
        elif tokens.accept("PRIMARY", "KEY"):
            table.primary = (name,)
            _cluster(tokens)
        elif tokens.accept("UNIQUE"):
            strict = self._nulls(tokens)
            tokens.accept("KEY")
            _cluster(tokens)
            table.unique.add(frozenset({name}))
            table.strict.update({frozenset({name})} if strict else ())
        elif tokens.accept("CHECK"):
            table.checks.append(_expr(tokens.group(), self.dialect))
        elif tokens.accept("REFERENCES"):
            table.foreign.append(_reference(tokens, [name]))
        elif tokens.accept("GENERATED"):
            always = tokens.accept("ALWAYS") or not tokens.accept("BY", "DEFAULT")
            tokens.accept("ON", "NULL")
            if not tokens.accept("AS"):
                raise tokens.fail("colonna generata non riconosciuta")
            if tokens.accept("IDENTITY"):
                column.auto, column.required, column.always = _identity(tokens, self.dialect), True, always
            else:
                column.default = Expr("GENERATED " + _expr(tokens.group(), self.dialect).text)
                tokens.accept("STORED") or tokens.accept("VIRTUAL")
        elif tokens.accept("IDENTITY"):
            column.auto, column.required = _identity(tokens, self.dialect), True
        elif tokens.accept("AUTO_INCREMENT") or tokens.accept("AUTOINCREMENT"):
            column.auto = (1, 1)
        elif tokens.accept("COLLATE"):
            column.collation = _collation(tokens)
        elif tokens.accept("CHARACTER", "SET") or tokens.accept("CHARSET"):
            tokens.name()
        elif tokens.key() == "COMMENT" and tokens.at + 1 < tokens.end and tokens.items[tokens.at + 1][1] in LITERALS:
            tokens.at += 2
        else:
            raise tokens.fail(f"colonna {clip(name)}: seguito non riconosciuto")


_RESTRICT = re.compile(r"^\\(?:un)?restrict .*$", re.M)


def read_schema(root: Path, arg: str, dialect: str) -> Schema:
    where, text = sqldialect.read_file(root, arg)
    if dialect == "postgres":  # comandi di psql che pg_dump mette in testa e in coda
        text = _RESTRICT.sub(lambda m: " " * len(m[0]), text)
    lines, reading = sqldialect.Lines(text), sqldialect.read(text, dialect)
    reader = _Reader(dialect, where, lines)
    for items in reading.statements:
        reader.statement(items)
    schema = reader.schema
    for position, _, message in reading.notes:
        reader.note(position, message)
    if reading.broken is not None:
        schema.broken = True
        schema.notes.append(Detail("SQL_UNREADABLE", "error", "Commento, testo o nome mai chiuso: da qui in poi il file non è "
                                   "letto", f"{where}:{lines.at(reading.broken)}"))
    elif not schema.tables:
        schema.notes.append(Detail("NO_SQL_STATEMENTS", "warning", "Nessuna tabella letta", where))
    used = set()
    for table in schema.tables.values():
        for column in table.columns.values():
            if column.sequence in schema.sequences:
                used.add(column.sequence)
                column.auto = schema.sequences[column.sequence][0]
        for name in table.primary or ():
            if (column := table.columns.get(name.partition("(")[0])) is not None:
                column.required = True
                if dialect == "sqlite" and len(table.primary) == 1 and table.rowid and column.type == ("INTEGER", None, ""):
                    column.auto = column.auto or (1, 1)  # INTEGER PRIMARY KEY si numera da sola
    for name, (_, position) in schema.sequences.items():
        if name not in used:
            reader.note(position, f"Sequenza {clip(name)}: nessuna colonna letta la usa, non si confronta")
    return schema


# ------------------------------------------------------------------ confronto


_PLACES = 20  # colonne o tabelle elencate per ogni coppia dichiarata


class _Compare:
    def __init__(self, source: Schema, target: Schema, types: TypeMap) -> None:
        self.source, self.target, self.types = source, target, types
        self.details = CappedDetails()
        self.errors = self.columns = 0
        self.partial = False
        self.loose = False  # un ALTER sulla tabella in esame non è stato letto
        self.used: dict[tuple[str, str], list[str]] = {}  # dove servono le coppie dichiarate in `expressions`

    def error(self, code: str, message: str, where: str) -> None:
        if self.loose:
            return self.unsure(f"{message}. Un ALTER su questa tabella non è stato letto: controlla a mano", where, code)
        self.errors += 1
        self.details.add(Detail(code, "error", message, clip(where)))

    def warn(self, code: str, message: str, where: str | None) -> None:
        self.details.add(Detail(code, "warning", message, where and clip(where)))

    def unsure(self, message: str, where: str, code: str = "SQL_UNCHECKED") -> None:
        """Una differenza che lo script non sa giudicare: l'esito non può essere `pass`."""
        self.partial = True
        self.warn(code, message, where)

    def same(self, old: Expr, new: Expr, where: str, numeric: bool = False) -> bool | None:
        """`None` se le due espressioni sono diverse e non si sa se vogliono dire la stessa cosa."""
        both = old.literal and new.literal
        value = _same_literal(old.literal, new.literal, numeric) if both else old.text == new.text or None
        if not value:
            for place in (where, ""):
                pair = self.types.pairs.get(place, {}).get(old.text)
                if pair and (pair[0].text == new.text or (pair[0].literal and new.literal and not pair[0].cast and _same_literal(
                        pair[0].literal, new.literal, numeric))):
                    self.used.setdefault((place, old.text), []).append(where)
                    return True
        return value

    def run(self) -> None:
        for name, old in self.source.tables.items():
            new = self.target.tables.get(name)
            if new is None:
                self.error("COLUMN_MISSING", f"Tabella assente nella destinazione, con {len(old.columns)} colonne", name)
                continue
            if not old.kind and new.kind:
                self.error("CONSTRAINT_MISSING", f"Tabella {new.kind} nella destinazione: i dati non sono al sicuro", name)
            elif old.kind and (old.kind != new.kind or self.types.source != self.types.target):
                self.unsure(f"Tabella {old.kind} nella partenza: durata dei dati e visibilità cambiano da un motore all'altro", name)
            self.loose = old.partial or new.partial
            self._collations(old, new, name)
            self._columns(old, new)
            self._keys(old, new)
            self._foreign_keys(old, new)
            self._checks(old, new)
            if old.indexes or new.indexes:
                self.warn("SQL_UNCHECKED", "Gli indici non univoci non si confrontano", name)
            self.loose = False
        for name in self.target.tables:
            if name not in self.source.tables:
                self.warn("SCHEMA_EXTRA", "Tabella che la partenza non ha", name)
        for place, pairs in self.types.pairs.items():
            for old, (_, shown) in pairs.items():
                found = self.used.get((place, old))
                if found:
                    places = [clip(name) for name in dict.fromkeys(found)]
                    more = f" e altre {len(places) - _PLACES}" if len(places) > _PLACES else ""
                    self.warn("EXPRESSION_DECLARED", f"Dichiarate uguali nella mappa: {shown} ({len(found)} volte: "
                              f"{', '.join(places[:_PLACES])}{more})", place or None)
                else:
                    self.warn("EXPRESSION_UNUSED", f"Coppia della mappa mai usata: {shown}", place or None)

    def _collations(self, old: Table | Column, new: Table | Column, where: str) -> None:
        default = Expr("COLLATE DEFAULT")
        if old.collation and not self.same(old.collation, new.collation or default, where):
            self.unsure(f"{clip(old.collation.text)}, nella destinazione {clip((new.collation or default).text)}: confronti, ordine "
                        "e UNIQUE possono cambiare", where)
        elif new.collation and not old.collation:
            self.warn("SCHEMA_EXTRA", f"{clip(new.collation.text)} che la partenza non ha", where)

    def _columns(self, old: Table, new: Table) -> None:
        for name, a in old.columns.items():
            where = f"{old.name}.{name}"
            b = new.columns.get(name)
            if name in old.unsure or name in new.unsure:
                continue
            if b is None:
                self.error("COLUMN_MISSING", "Colonna assente nella destinazione", where)
                continue
            self.columns += 1
            self._types(a, b, where)
            if a.required and not b.required:
                self.error("CONSTRAINT_MISSING", "NOT NULL assente nella destinazione", where)
            elif b.required and not a.required:
                self.warn("SCHEMA_EXTRA", "NOT NULL che la partenza non ha: una riga con NULL non si carica", where)
            self._auto(a, b, where)
            self._collations(a, b, where)
            if a.default is None:
                if b.default is not None:
                    self.warn("SCHEMA_EXTRA", "Valore predefinito che la partenza non ha", where)
            elif b.default is None:
                self.error("CONSTRAINT_MISSING", "Valore predefinito " + ("sostituito dalla numerazione automatica" if b.auto else
                           "assente nella destinazione"), where)
            elif (same := self.same(a.default, b.default, where, {a.type[0], b.type[0]} <= _NUMERIC)) is None:
                self.unsure("Valore predefinito scritto in modo diverso: se un test prova che è lo stesso, dichiaralo in "
                            "expressions nella mappa dei tipi, per questa colonna se è un valore scritto", where)
            elif not same:
                self.error("CONSTRAINT_MISSING", "Valore predefinito diverso nella destinazione", where)
        for name in new.columns:
            if name not in old.columns and name not in old.unsure:
                self.warn("SCHEMA_EXTRA", "Colonna che la partenza non ha", f"{new.name}.{name}")

    def _types(self, a: Column, b: Column, where: str) -> None:
        accepted = self.types.accepted(a.type)
        if accepted is None:
            return self.error("TYPE_MISMATCH", f"{_shown(a.type)}: nessuna voce certa nella mappa dei tipi (nella destinazione è "
                              f"{_shown(b.type)})", where)
        found = [lossy for kind, lossy in accepted if _same_type(kind, b.type)]
        if not found:
            return self.error("TYPE_MISMATCH", f"{_shown(a.type)} doveva diventare "
                              f"{' o '.join(_shown(kind) for kind, _ in accepted[:5])}, è {_shown(b.type)}", where)
        fits = _fits(a.type, b.type, self.types.source) if self.types.target == "postgres" else None
        if all(found) and not fits:
            return self.unsure(f"{_shown(a.type)} diventa {_shown(b.type)}: la voce della mappa non porta con sé tutti gli "
                               "argomenti, e possono perdersi " + (
                "cifre, caratteri, ora o fuso" if fits is False else "valori o limiti") + ". Scrivi una voce per questo tipo esatto "
                "dopo aver guardato i dati", where, "TYPE_LOSSY")
        if fits is False:
            self.warn("TYPE_LOSSY", f"{_shown(a.type)} diventa {_shown(b.type)}: la mappa lo dichiara, ma si "
                      "possono perdere cifre, caratteri, ora o fuso", where)
        return None

    def _auto(self, a: Column, b: Column, where: str) -> None:
        if not a.auto:
            if b.auto:
                self.warn("SCHEMA_EXTRA", "Numerazione automatica che la partenza non ha", where)
            return
        if not b.auto:
            return self.error("CONSTRAINT_MISSING", "Numerazione automatica assente nella destinazione", where)
        if a.always and not b.always:
            self.warn("CONSTRAINT_MISSING", "GENERATED ALWAYS nella partenza, non nella destinazione: chi scrive può scegliere il "
                      "numero", where)
        (start, step), (new_start, new_step) = a.auto, b.auto
        if step and new_step and step != new_step:
            self.error("CONSTRAINT_MISSING", f"Numerazione automatica con passo {step}, nella destinazione {new_step}", where)
        elif (step or 1) != (new_step or 1) or (start or 1) != (new_start or 1) and not (
                new_start and new_start > (start or 1) and (step or 1) > 0):
            self.unsure(f"Numerazione automatica da {start or '?'}, nella destinazione da {new_start or '?'}: i nuovi numeri "
                        "possono ripetere quelli esistenti", where)

    def _keys(self, old: Table, new: Table) -> None:
        def shown(columns) -> str:
            return clip(", ".join(sorted(columns)))

        before, after = frozenset(old.primary or ()), frozenset(new.primary or ())
        if before and before != after:
            self.error("CONSTRAINT_MISSING", f"Chiave primaria ({shown(before)}) assente o su altre colonne", old.name)
        elif after and not before:
            self.warn("SCHEMA_EXTRA", "Chiave primaria che la partenza non ha", old.name)
        for columns in sorted(old.unique - new.unique - {after}, key=sorted):
            if self.target.unique_index:
                self.unsure(f"UNIQUE ({shown(columns)}) assente: controlla se è uno degli indici univoci non letti", old.name)
            else:
                self.error("CONSTRAINT_MISSING", f"UNIQUE ({shown(columns)}) assente nella destinazione" + (
                    ": su un prefisso serve un indice univoco su left(colonna, n)" if "(" in "".join(columns) else ""), old.name)
        for columns in sorted(new.unique - old.unique - {before}, key=sorted):
            self.warn("SCHEMA_EXTRA", f"UNIQUE ({shown(columns)}) che la partenza non ha", old.name)
        for columns in sorted((old.strict & new.unique) - new.strict, key=sorted):
            if any(name in old.columns and not old.columns[name].required for name in columns):
                self.error("CONSTRAINT_MISSING", f"UNIQUE ({shown(columns)}): nella destinazione manca NULLS NOT DISTINCT, e due NULL "
                           "sono accettati", old.name)
        if self.types.source in ("mssql", "oracle") and self.types.target != self.types.source:
            for columns in sorted((old.unique & new.unique) - new.strict, key=sorted):
                nullable = any(name in old.columns and not old.columns[name].required for name in columns)
                if nullable and self.types.source == "mssql":
                    self.error("CONSTRAINT_MISSING", f"UNIQUE ({shown(columns)}): SQL Server rifiuta due NULL, la destinazione li "
                               "accetta. Serve NULLS NOT DISTINCT, da PostgreSQL 15", old.name)
                elif nullable and len(columns) > 1:
                    self.unsure(f"UNIQUE ({shown(columns)}): Oracle rifiuta due righe uguali con una parte NULL, la destinazione le "
                                "accetta senza NULLS NOT DISTINCT", old.name)

    def _foreign_keys(self, old: Table, new: Table) -> None:
        left: dict[tuple, Counter] = {}
        for key, refs in self._foreign(self.target, new):
            left.setdefault(key, Counter())[refs] += 1
        rest = []
        for key, refs in self._foreign(self.source, old):  # prima le uguali, poi quelle di cui non si sa tutto
            if left.get(key, {}).get(refs):
                self._take(left[key], refs)
            else:
                rest.append((key, refs))
        for key, refs in rest:
            label = f"Chiave esterna ({clip(', '.join(sorted(key[0])))}) verso {clip(key[1])}"
            same = left.get(key)
            if same and (refs is None or None in same):
                self._take(same, None if refs is not None else next(reversed(same)))
                self.unsure(f"{label}: le colonne riferite non sono scritte in entrambi gli schemi", old.name)
            else:
                self.error("CONSTRAINT_MISSING", f"{label} assente, o con altre colonne o azioni (ON DELETE {key[2]}, ON UPDATE "
                           f"{key[3]})", old.name)
        for key, same in left.items():
            if same:
                self.warn("SCHEMA_EXTRA", f"Chiave esterna ({clip(', '.join(sorted(key[0])))}) verso {clip(key[1])} che la partenza "
                          "non ha", old.name)

    @staticmethod
    def _take(counts: Counter, key) -> None:
        counts[key] -= 1
        if not counts[key]:
            del counts[key]

    @staticmethod
    def _foreign(schema: Schema, table: Table) -> list[tuple]:
        """[((colonne, tabella, azioni), coppie di colonne o `None`)]. Senza colonne indicate valgono quelle della
        chiave primaria, nel suo ordine, se la tabella è nel file."""
        out = []
        for columns, name, wanted, delete, update in table.foreign:
            if wanted is None:
                other = schema.tables.get(name)
                if other and other.primary and len(other.primary) == len(columns):
                    wanted = other.primary
            out.append(((frozenset(columns), name, delete, update), wanted and frozenset(zip(columns, wanted))))
        return out

    def _checks(self, old: Table, new: Table) -> None:
        left = Counter(check.text for check in new.checks)
        rest = []
        for item in old.checks:
            pair = self.types.pairs[""][item.text][0].text if item.text in self.types.pairs[""] else ""
            if left[item.text]:
                left[item.text] -= 1
            elif left[pair]:
                left[pair] -= 1
                self.used.setdefault(("", item.text), []).append(old.name)
            else:
                rest.append(item)
        extra = sum(left.values())
        if len(rest) > extra:
            self.error("CONSTRAINT_MISSING", f"{len(old.checks)} CHECK nella partenza, {len(new.checks)} nella destinazione: ne "
                       f"mancano {len(rest) - extra}", old.name)
        elif rest:
            self.unsure(f"{len(rest)} CHECK scritti in modo diverso: se un test prova che dicono la stessa cosa, dichiarali in "
                        "expressions nella mappa dei tipi", old.name)
        if extra > len(rest):
            self.warn("SCHEMA_EXTRA", f"{extra - len(rest)} CHECK che la partenza non ha", old.name)


def check(root: Path, source: str, target: str, type_map: str) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi) del confronto tra due file SQL."""
    _, text = inputs.read_text(root, type_map, label="Mappa dei tipi", missing_code="INPUT_NOT_FOUND", errors="strict")
    types = TypeMap(options.parse_yaml_map(text, clip(type_map)))
    old, new = read_schema(root, source, types.source), read_schema(root, target, types.target)
    compare = _Compare(old, new, types)
    notes = old.notes + new.notes
    if not (old.broken or new.broken) and old.tables and new.tables:
        compare.run()
    compare.details.extend(notes)
    broken = old.broken or new.broken
    extra = {"source": types.source, "target": types.target, "tables": len(old.tables), "columns": compare.columns,
             "errors": compare.errors + old.broken + new.broken, "not_read": len(notes)}
    status = "fail" if compare.errors or broken else "not_run" if notes or compare.partial else "pass"
    return status, extra, compare.details.result()
