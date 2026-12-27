"""Dati di test sintetici da uno schema (`gen-data.py`, M9 del piano 2A).

**Stessi byte.** Stesso schema, seme e `VERSION` danno lo stesso file. I numeri casuali non vengono da
`random`, i cui metodi possono cambiare tra le versioni di Python, ma da SHA-256 di
`VERSION|seme|riga|contatore`: e uno standard fisso. Nulla dipende dall'ordine di un insieme ne da
`PYTHONHASHSEED`. Ogni riga ha la sua sequenza: chiederne di piu non cambia le prime.

**Mai un dato sbagliato.** Ogni valore si riconvalida con `jsonschema_lite` e ogni riga anche dopo la
scrittura in JSON. Cio che lo schema chiede e qui non si sa fare e `SCHEMA_INVALID`.

**Nessun dato personale.** Email e indirizzi web usano `example.com`, gli IP gli intervalli della
documentazione (RFC 5737 e 3849). Un valore che `pii-scan.py` segnalerebbe si scarta: IBAN e carte escono
con cifre di controllo sbagliate. Se lo schema non lascia alternative: `PII_FOUND`."""
import base64
import datetime
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path

from avt import inputs, piiscan
from avt.contracttest import check_version
from avt.errors import AvtError
from avt.jsonschema_lite import (
    COUNTS, INTEGER_FORMATS, LIMITS, STRING_FORMATS, SUPPORTED, Schemas, _exact, _plain,
)
from avt.links import is_link
from avt.locking import atomic_write_text
from avt.openapi import _lookup
from avt.options import MAX_NODES, count_nodes, parse_yaml_map
from avt.paths import is_reserved_name
from avt.regex_gen import TextFor
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import cap_details, clip

VERSION = "1.0.0"  # entra nella sequenza casuale: va cambiata se cambiano i dati prodotti
MAX_ROWS = 10_000
MAX_WORK = 10_000_000  # passi in tutto
MAX_DEPTH = 60
SOFT_DEPTH = 6  # da qui solo il necessario: gli schemi ricorsivi finiscono
ATTEMPTS = 30
EDGE_ROWS = 8
MAX_EDGE_CHARS = 10_000
MAX_EDGE_ITEMS = 100
OUT_FOLDER = ("tests", "data")
_INF = math.inf
_KINDS = ("string", "integer", "number", "boolean", "object", "array", "null")
_OBJECT = {"properties", "patternProperties", "additionalProperties", "required", "minProperties",
           "maxProperties"}
_ARRAY = {"items", "prefixItems", "minItems", "maxItems", "uniqueItems"}
_RECHECK = ("not", "anyOf", "oneOf", "allOf", "enum", "const", "uniqueItems", *COUNTS)
_WORDS = ("tavolo lampada quaderno finestra giardino mercato montagna fiume strada ponte libro "
          "matita sedia porta chiave orologio valigia bicicletta treno barca pane olio sale farina "
          "zucchero arancia limone mela pera ciliegia martello vite legno vetro carta stoffa "
          "bottone cestino scaffale magazzino").split()
_EDGE_TEXTS = ("", "àèìòù ß Ω 漢字 🙂", "'\";<b>&\\%{}--", " spazi ai lati ", "riga 1\nriga 2\ttab", "0")
_EDGE_FORMATS = {
    "date": ("1970-01-01", "9999-12-31", "2000-02-29", "0001-01-01", "2100-02-28"),
    "date-time": ("1970-01-01T00:00:00Z", "9999-12-31T23:59:59Z", "2000-02-29T12:00:00.999Z",
                  "2026-03-29T02:30:00+01:00", "2026-10-25T02:30:00-11:00"),
    "email": ("a@example.com", "nome+etichetta@example.com", "x" * 64 + "@example.com"),
    "uri": ("https://example.com", "https://example.com/a%20b?x=1&y=#fine"),
    "ipv4": ("192.0.2.0", "203.0.113.255"), "ipv6": ("2001:db8::", "2001:db8:ffff::ffff"),
    "byte": ("", "AA=="),
}


class _Rng:
    """Interi casuali riproducibili: SHA-256 in modalita contatore. Il resto della divisione ha
    almeno 64 bit di margine, quindi la distribuzione e uniforme a ogni effetto pratico."""

    def __init__(self, key: str) -> None:
        self.key, self.counter = key, 0

    def below(self, limit: int) -> int:
        size = (limit.bit_length() + 71) // 8
        data = b""
        while len(data) < size:
            data += hashlib.sha256(f"{self.key}|{self.counter}".encode()).digest()
            self.counter += 1
        return int.from_bytes(data[:size], "big") % limit

    def between(self, low: int, high: int) -> int:
        return low + self.below(high - low + 1)

    def choice(self, items):
        return items[self.below(len(items))]


class _Impossible(Exception):
    """Nessun valore trovato in `where`; `personal`: solo valori che sembrano dati personali."""

    def __init__(self, where: str, personal: bool = False) -> None:
        super().__init__(where)
        self.where, self.personal = where or "(radice)", personal


class _Miss(Exception):
    """Questo tentativo non da un testo: se ne fa un altro."""


class _Maker:
    def __init__(self, document, schema) -> None:
        self.schemas, self.schema = Schemas(document), schema
        self.work = 0
        self.edge: int | None = None  # numero della riga di casi limite
        self.skipped: dict[str, str] = {}
        self.texts: dict[str, TextFor] = {}
        self.heights = self._heights()

    def charge(self, amount: int = 1) -> None:
        self.work += amount
        if self.work > MAX_WORK:
            raise AvtError("INPUT_TOO_LARGE", f"I dati richiesti superano {MAX_WORK} passi di lavoro: "
                           "riduci --rows o i minimi dello schema", status="fail")

    # ------------------------------------------------------------ altezza degli schemi

    def _heights(self) -> dict[int, float]:
        """Livelli di oggetti ed elenchi che ogni schema obbliga a creare; infinito se una ricorsione
        obbligatoria non finisce."""
        nodes = [node for _, node in self.schemas.reachable(self.schema)][::-1]
        heights = {id(node): _INF for node in nodes}
        changed = True
        while changed:
            changed = False
            self.charge(len(nodes))
            for node in nodes:
                height = self._node_height(node, heights)
                if height < heights[id(node)]:
                    heights[id(node)], changed = height, True
        return heights

    def _node_height(self, node: dict, heights: dict) -> float:
        def of(child) -> float:
            return heights.get(id(child), _INF) if isinstance(child, dict) else 0

        if "$ref" in node:
            target = of(_lookup(self.schemas.document, node["$ref"])[1])
            if self.schemas._ref_alone():
                return target
        else:
            target = 0
        parts = [target, *map(of, node.get("allOf", ()))]
        parts += [min(map(of, node[key])) for key in ("anyOf", "oneOf") if key in node]
        if "enum" in node or "const" in node:
            return max(parts)
        kinds = self._kinds([node])
        costs = []
        if "object" in kinds:
            known = node.get("properties", {})
            self.charge(len(node.get("required", ())))
            costs.append(1 + max((of(known.get(n)) for n in node.get("required", ())), default=0))
        if "array" in kinds:
            items = [*node.get("prefixItems", ()), node.get("items")] if node.get("minItems") else []
            costs.append(1 + max(map(of, items), default=0))
        if not costs or set(kinds) - {"object", "array"}:
            costs = [0]
        return max(*parts, min(costs))

    def _height(self, schemas: list) -> float:
        return max((self.heights.get(id(s), 0) for s in schemas), default=0)

    # ------------------------------------------------------------ scelta

    def _flatten(self, schemas: list, rng: _Rng, depth: int, where: str, first: bool
                 ) -> list[dict]:
        """Le mappe da rispettare insieme: `$ref` e `allOf` seguiti, un ramo di `anyOf` e `oneOf`
        scelto (nei casi limite, al primo tentativo, a turno). Che le altre parti di `oneOf` e `not` siano rispettate lo dice la riconvalida."""
        out, seen, stack = [], set(), list(reversed(schemas))
        while stack:
            node = stack.pop()
            self.charge()
            if node is True:
                continue
            if not isinstance(node, dict):
                raise _Impossible(where)
            if id(node) in seen:
                continue
            seen.add(id(node))
            if "$ref" in node:
                stack.append(_lookup(self.schemas.document, node["$ref"])[1])
                if self.schemas._ref_alone():
                    continue
            out.append(node)
            stack.extend(reversed(node.get("allOf", ())))
            for key in ("anyOf", "oneOf"):
                if key in node:
                    heights = [self._height([branch]) for branch in node[key]]
                    limit = min(heights) if depth >= SOFT_DEPTH else _INF
                    usable = [b for b, h in zip(node[key], heights) if h <= limit and h < _INF]
                    if not usable:
                        raise _Impossible(where)
                    stack.append(usable[self.edge % len(usable)] if first and self.edge is not None
                                 else rng.choice(usable))
        return out

    @staticmethod
    def _kinds(parts: list[dict]) -> list[str]:
        """I tipi ammessi da tutte le parti; senza `type` li dicono le altre parole chiave."""
        allowed, typed = set(_KINDS), False
        for part in parts:
            if "type" not in part:
                continue
            typed = True
            kinds = set(part["type"]) if isinstance(part["type"], list) else {part["type"]}
            if "number" in kinds:
                kinds.add("integer")
            if part.get("nullable") is True:
                kinds.add("null")
            allowed &= kinds
        if typed:
            if "number" in allowed:
                allowed.discard("integer")
            return [k for k in _KINDS if k in allowed]
        keys = {key for part in parts for key in part}
        for kind, words in (("object", _OBJECT), ("array", _ARRAY), ("number", {*LIMITS, "multipleOf"})):
            if keys & words:
                return [kind]
        integer = any(part.get("format") in INTEGER_FORMATS for part in parts)
        return ["integer" if integer else "string"]

    def value(self, schemas: list, rng: _Rng, depth: int, where: str):
        """Un valore che rispetta tutti gli `schemas`, oppure `_Impossible`."""
        if depth > MAX_DEPTH:
            raise _Impossible(where)
        personal = 0
        for attempt in range(ATTEMPTS):
            self.charge()
            parts = self._flatten(schemas, rng, depth, where, attempt == 0)
            try:
                value = self._draw(parts, rng, depth, where, attempt)
            except _Miss:
                continue
            except _Impossible:  # un altro ramo potrebbe riuscire, il resto no
                if not any(key in part for part in parts for key in ("anyOf", "oneOf")):
                    raise
                continue
            scalar = not isinstance(value, (dict, list))
            if scalar or any(key in part for part in parts for key in _RECHECK):
                if not self.valid(value, schemas):
                    continue
            if (scalar or any("enum" in p or "const" in p for p in parts)) and piiscan.find(
                    json.dumps(value, ensure_ascii=False, default=_plain)):
                personal += 1
                continue
            return value
        raise _Impossible(where, personal > 0)

    def valid(self, value, schemas: list) -> bool:
        self.schemas.steps = 0  # il tetto di `Schemas` vale per ogni valore, il nostro per tutti
        fits = not any(self.schemas.violations(value, schema) for schema in schemas)
        self.charge(self.schemas.steps)
        return fits

    def _draw(self, parts: list[dict], rng: _Rng, depth: int, where: str, attempt: int):
        edge = None if self.edge is None else self.edge + attempt
        for part in parts:
            if "enum" in part or "const" in part:
                values = [part["const"]] if "const" in part else part["enum"]
                if not values:
                    raise _Impossible(where)
                return _plain(rng.choice(values) if edge is None or attempt >= len(values)
                              else values[edge % len(values)])
        kinds = self._kinds(parts)
        if not kinds:
            raise _Impossible(where)
        if len(kinds) > 1 and "null" in kinds:
            if depth >= SOFT_DEPTH or (rng.below(10) == 0 if edge is None else edge == 2):
                return None
            kinds.remove("null")
        if depth >= SOFT_DEPTH:  # `_KINDS` ha prima i tipi semplici
            kinds = kinds[:1]
        kind = rng.choice(kinds)
        if kind == "null":
            return None
        if kind == "boolean":
            return bool(rng.below(2) if edge is None else edge % 2)
        if kind in ("integer", "number"):
            return self._number(parts, kind, rng, where, edge if attempt < 5 else None)
        if kind == "string":
            return self._string(parts, rng, where, attempt, edge)
        return getattr(self, f"_{kind}")(parts, rng, depth, where)

    # ------------------------------------------------------------ numeri

    def _number(self, parts: list[dict], kind: str, rng: _Rng, where: str, edge: int | None):
        lows, highs = [], []  # (limite, escluso)
        step, grid = Fraction(1), kind == "integer"
        for part in parts:
            for key, out in (("minimum", lows), ("maximum", highs)):
                strict = part.get("exclusiveM" + key[1:])
                if key in part:
                    out.append((_exact(part[key]), strict is True))
                if strict is not None and not isinstance(strict, bool):
                    out.append((_exact(strict), True))
            bound = INTEGER_FORMATS.get(part.get("format"))
            if bound:
                lows.append((Fraction(-bound), False))
                highs.append((Fraction(bound - 1), False))
            if "multipleOf" in part:
                other = _exact(part["multipleOf"])
                step = other if not grid else Fraction(  # minimo comune multiplo di due frazioni
                    math.lcm(step.numerator, other.numerator),
                    math.gcd(step.denominator, other.denominator))
                grid = True
        low = max(lows, default=None)
        high = min(highs, key=lambda b: (b[0], not b[1]), default=None)
        first = low[0] if low else high[0] - 1000 * max(step, 1) if high else Fraction(0)
        last = high[0] if high else first + 1000 * max(step, 1)
        base = Fraction(0)
        if not grid:  # due decimali, o mille parti di un intervallo piu stretto
            step = Fraction(1, 100)
            if last - first < 10 * step:
                base, step = first, (last - first) / 1000 or Fraction(1)
        start, end = math.ceil((first - base) / step), math.floor((last - base) / step)
        start += bool(low and low[1] and base + start * step == low[0])
        end -= bool(high and high[1] and base + end * step == high[0])
        if start > end:
            raise _Impossible(where)
        index = rng.between(start, end)
        if edge is not None:
            zero = 0 if base == 0 else start
            index = (zero, start if low else zero - 1, end if high else zero + 1, zero - 1, zero + 1)[edge % 5]
        exact = base + index * step
        try:
            return int(exact) if exact.denominator == 1 else float(exact)
        except OverflowError:
            raise _Impossible(where) from None

    # ------------------------------------------------------------ testi

    def _string(self, parts: list[dict], rng: _Rng, where: str, attempt: int, edge: int | None) -> str:
        low = max((int(p["minLength"]) for p in parts if "minLength" in p), default=0)
        high = min((int(p["maxLength"]) for p in parts if "maxLength" in p), default=None)
        if high is not None and low > high:
            raise _Impossible(where)
        self.charge(low)
        form = next((p["format"] for p in parts if p.get("format") in STRING_FORMATS), None)
        pattern = next((p["pattern"] for p in parts if "pattern" in p), None)
        if edge is not None and attempt < EDGE_ROWS:
            text = self._edge_text(form, pattern, low, high, rng, where, edge % EDGE_ROWS)
            if text is not None:
                return text
        if form and (pattern is None or attempt < ATTEMPTS // 3):
            return self._formatted(form, rng, high, low)
        if pattern is None:
            return self._words(rng, low, high)
        # prima un testo comune: un'espressione che accetta un'email non deve dare un dominio vero
        common = (lambda: rng.choice(_WORDS), lambda: self._words(rng, low, high),
                  lambda: self._formatted("email", rng, high), lambda: self._formatted("uri", rng, high),
                  lambda: f"{rng.choice(_WORDS)}@example.com", lambda: "https://example.com")
        if attempt < len(common):
            return common[attempt]()
        text = self._matching(pattern, rng, low, high)
        if text is None:
            raise _Miss
        return text

    def _matching(self, pattern: str, rng: _Rng, low: int, high: int | None) -> str | None:
        if pattern not in self.texts:
            self.texts[pattern] = TextFor(self.schemas._pattern(pattern))
        return self.texts[pattern].make(rng, low, high, self.charge)

    def _edge_text(self, form, pattern, low: int, high: int | None, rng: _Rng, where: str,
                   edge: int) -> str | None:
        """Il caso limite numero `edge`, o `None` se per questo testo non c'e."""
        if form:
            values = _EDGE_FORMATS.get(form, ())
            return values[edge] if edge < len(values) else None
        if edge < len(_EDGE_TEXTS):
            return _EDGE_TEXTS[edge] if pattern is None else None
        size = high if edge == len(_EDGE_TEXTS) else low
        if size is None:
            return None
        if size > MAX_EDGE_CHARS:
            self.skipped[where] = f"lunghezza massima oltre {MAX_EDGE_CHARS} caratteri non provata"
            return None
        return (self._words(rng, size, size) if pattern is None
                else self._matching(pattern, rng, size, size))

    def _words(self, rng: _Rng, low: int, high: int | None) -> str:
        words = [rng.choice(_WORDS) for _ in range(rng.between(1, 3))]
        size = sum(map(len, words)) + len(words) - 1
        while size < low:
            words.append(rng.choice(_WORDS))
            size += len(words[-1]) + 1
        text = " ".join(words)
        if len(text) > (size if high is None else high):
            text = text[:high]
        return text[:-1] + "o" if text.endswith(" ") else text

    def _formatted(self, form: str, rng: _Rng, high: int | None, low: int = 0) -> str:
        word, number = rng.choice(_WORDS), rng.below(10_000)
        day = datetime.date.fromordinal(rng.between(730_120, 741_442)).isoformat()  # 2000-2030
        if form == "date":
            return day
        if form == "date-time":
            clock = rng.below(86_400)
            return f"{day}T{clock // 3600:02}:{clock // 60 % 60:02}:{clock % 60:02}Z"
        if form == "email":
            text = f"{word}.{number}".ljust(min(low - len("@example.com"), 64), "x") + "@example.com"
            return text if high is None or len(text) <= high else f"{word[0]}{number % 10}@example.com"
        if form == "uri":
            text = f"https://example.com/{word}/{number}".ljust(low, "x")
            return text if high is None or len(text) <= high else "https://example.com"
        if form == "ipv4":
            return f"{rng.choice(('192.0.2', '198.51.100', '203.0.113'))}.{rng.below(256)}"
        if form == "ipv6":
            return f"2001:db8::{rng.between(1, 0xFFFF):x}"
        if form == "uuid":  # versione 4, variante RFC 9562
            digits = f"{rng.below(1 << 128):032x}"
            return "-".join((digits[:8], digits[8:12], f"4{digits[13:16]}",
                             f"{rng.choice('89ab')}{digits[17:20]}", digits[20:]))
        size = max(0, math.ceil(low / 4) * 3 - 2)  # n byte diventano 4 caratteri ogni 3, per eccesso
        return base64.b64encode(self._words(rng, size, high and high // 4 * 3).encode()).decode()

    # ------------------------------------------------------------ oggetti ed elenchi

    def _property(self, parts: list[dict], name: str) -> list | None:
        """Gli schemi della proprieta `name`, con le regole del validatore; `None` se vietata."""
        out: list = []
        for part in parts:
            known = part.get("properties", {})
            own = [known[name]] if name in known else []
            own += [child for source, child in part.get("patternProperties", {}).items()
                    if self.schemas._pattern(source).search(name, self.charge)]
            out += own or [part.get("additionalProperties", True)]
        return None if any(schema is False for schema in out) else out

    def _object(self, parts: list[dict], rng: _Rng, depth: int, where: str) -> dict:
        low = max((int(p["minProperties"]) for p in parts if "minProperties" in p), default=0)
        high = min((int(p["maxProperties"]) for p in parts if "maxProperties" in p), default=_INF)
        known = list(dict.fromkeys(str(n) for p in parts for n in p.get("properties", ())))
        wanted = dict.fromkeys(str(n) for p in parts for n in p.get("required", ()))
        self.charge(len(known) + len(wanted) + low)
        if low > high or len(wanted) > high:
            raise _Impossible(where)
        schemas = {name: self._property(parts, name) for name in (*known, *wanted)}
        for name in known:
            child = schemas[name]
            if name in wanted or child is None or len(wanted) >= high or self._height(child) == _INF:
                continue
            # meno facoltative in profondita: uno schema ricorsivo crescerebbe senza misura
            asked = (self.edge != 0 if self.edge is not None and depth < 2
                     else rng.below(4) < max(1, 3 - depth))
            if len(wanted) < low or (asked and depth < SOFT_DEPTH):
                wanted[name] = None
        is_map = not schemas and any(isinstance(p.get("additionalProperties"), dict) for p in parts)
        size = max(low, len(wanted))
        if is_map and depth < SOFT_DEPTH:
            size = max(size, 0 if self.edge == 0 else int(min(rng.between(1, 3), high)))
        self._invent(parts, schemas, wanted, size, rng, where)
        order = [n for n in known if n in wanted] + [n for n in wanted if n not in known]
        out = {}
        for name in order:
            here = f"{where}.{clip(name)}".lstrip(".")
            if schemas[name] is None:
                raise _Impossible(here)
            out[name] = self.value(schemas[name], rng, depth + 1, clip(here))
        return out

    def _invent(self, parts, schemas: dict, wanted: dict, size: int, rng: _Rng, where: str) -> None:
        """Aggiunge a `wanted` nomi non dichiarati finche sono `size`: liberi (`voce_1`) o presi da
        `patternProperties`."""
        sources = [source for p in parts for source in p.get("patternProperties", ())]
        for number in range(1, size + ATTEMPTS):
            if len(wanted) >= size:
                return
            self.charge()
            names = [f"voce_{number}"]
            if sources:
                names.append(self._matching(sources[number % len(sources)], rng, 0, None))
            for name in names:
                if name is not None and name not in schemas:
                    child = self._property(parts, name)
                    if child is not None:
                        schemas[name], wanted[name] = child, None
                        break
        if len(wanted) < size:
            raise _Impossible(where)

    def _array(self, parts: list[dict], rng: _Rng, depth: int, where: str) -> list:
        low = max((int(p["minItems"]) for p in parts if "minItems" in p), default=0)
        high = min((int(p["maxItems"]) for p in parts if "maxItems" in p), default=None)
        self.charge(low)
        if high is not None and low > high:
            raise _Impossible(where)

        def child(index: int) -> list:
            out = []
            for part in parts:
                first = part.get("prefixItems", ())
                out.append(first[index] if index < len(first) else part.get("items", True))
            return out

        extra = max(0, 3 - depth // 2)  # meno elementi in profondita: gli alberi restano piccoli
        most = low + extra if high is None else min(high, low + extra)
        size = rng.between(low, most)
        if self.edge == 0 or depth >= SOFT_DEPTH:
            size = low
        elif self.edge == 1 and high is not None:
            size = high if high <= max(low, MAX_EDGE_ITEMS) else size
            if size != high:
                self.skipped[where] = f"numero massimo di elementi oltre {MAX_EDGE_ITEMS} non provato"
        unique = any(p.get("uniqueItems") is True for p in parts)
        out, seen, edge = [], set(), self.edge
        for index in range(size):
            schemas = child(index)
            if edge is not None:  # elementi con casi limite diversi
                self.edge = edge + index
            if index >= low and (any(s is False for s in schemas) or self._height(schemas) == _INF):
                break
            for _ in range(ATTEMPTS if unique else 1):
                item = self.value(schemas, rng, depth + 1, clip(f"{where}[{index}]"))
                key = json.dumps(item, sort_keys=True, default=_plain) if unique else index
                if key not in seen:
                    seen.add(key)
                    out.append(item)
                    break
                self.edge = None  # un doppione: il prossimo tentativo e casuale
            else:
                if index < low:
                    raise _Impossible(where)
                break
        self.edge = edge
        return out

    # ------------------------------------------------------------ righe

    def line(self, key: str, edge: int | None) -> str:
        """Una riga in JSON, riconvalidata dopo la scrittura."""
        rng = _Rng(key)
        for _ in range(ATTEMPTS):
            self.edge = edge  # un tentativo interrotto puo averlo cambiato
            row = self.value([self.schema], rng, 0, "")
            try:
                text = json.dumps(row, ensure_ascii=False, allow_nan=False, default=_plain)
                text.encode("utf-8")
            except (TypeError, ValueError):  # un valore YAML senza forma JSON, un surrogato isolato
                raise _Impossible("") from None
            if self.valid(json.loads(text), [self.schema]):
                return text
        raise _Impossible("")


# ---------------------------------------------------------------- ingresso e uscita

def _bad_schema(message: str) -> AvtError:
    return AvtError("SCHEMA_INVALID", message, status="fail")


def _load(root: Path, arg: str) -> tuple[dict, dict]:
    """(documento, schema) di `file` o `file#/percorso/dello/schema`."""
    name, mark, pointer = arg.partition("#")
    _, text = inputs.read_text(root, name, label="Lo schema", missing_code="INPUT_NOT_FOUND",
                               errors="strict")
    try:
        try:  # YAML 1.1 legge `1e+300` come testo: un file JSON si legge come JSON
            document = json.loads(text)
        except (ValueError, RecursionError):
            document = parse_yaml_map(text, "Schema")
    except AvtError as exc:
        raise _bad_schema(clip(exc.message)) if exc.code == "INPUT_INVALID" else exc from None
    if not isinstance(document, dict):
        raise _bad_schema("Lo schema deve essere una mappa")
    if count_nodes(document, MAX_NODES) > MAX_NODES:
        raise AvtError("INPUT_TOO_LARGE", f"Lo schema supera {MAX_NODES} nodi", status="fail")
    if "swagger" in document or "asyncapi" in document:
        raise AvtError("CONTRACT_FORMAT_UNSUPPORTED", "Si leggono JSON Schema e contratti OpenAPI 3.0 e "
                       "3.1, non Swagger 2 né AsyncAPI", status="not_run")
    if "openapi" in document:
        check_version(document)
        if not pointer:
            parts = document.get("components")
            names = parts.get("schemas") if isinstance(parts, dict) else None
            known = ", ".join(map(str, names)) if isinstance(names, dict) else "nessuno"
            raise _bad_schema("Per un contratto indica lo schema: <file>#/components/schemas/<Nome> "
                              f"(ci sono: {clip(known)})")
    found, schema = _lookup(document, mark + pointer) if pointer else (True, document)
    if not found or not isinstance(schema, dict):
        raise _bad_schema(f"Schema non trovato nel file: {clip(mark + pointer)}")
    if not SUPPORTED & set(schema):
        raise _bad_schema("Lo schema non ha vincoli: non dice quali dati servono")
    return document, schema


def _out_path(root: Path, out: str) -> tuple[Path, str]:
    base, path = inputs.locate(root, out, label="--out")
    parts = path.relative_to(base).parts
    if (parts[:2] != OUT_FOLDER or len(parts) < 3 or path.suffix != ".json"
            or any(is_reserved_name(p) or p.endswith((".", " ")) or not p.isprintable()
                   or set(p) & set('<>:"|?*') for p in parts)):
        raise AvtError("ARGS_INVALID", f"--out: serve un file .json dentro tests/data/, non {clip(out)}")
    current = base
    for part in parts:
        current = current / part
        if is_link(current):
            raise AvtError("INPUT_UNREADABLE", f"--out passa da un collegamento: {clip(out)}",
                           status="fail")
    return path, "/".join(parts)


def _write(path: Path, shown: str, text: str) -> None:
    """Scrive il file; uno gia presente con altro contenuto non si sostituisce mai."""
    if path.exists():
        same = path.is_file() and path.stat().st_size <= MAX_INPUT_BYTES
        if not same or path.read_bytes() != text.encode("utf-8"):
            raise AvtError("OUTPUT_EXISTS", f"{clip(shown)} esiste con un altro contenuto: scegli un altro "
                           "nome o eliminalo", status="fail")
        return
    atomic_write_text(path, text)


def generate(root: Path, schema_arg: str, seed: int, rows: int, edge_cases: bool = False,
             out: str | None = None) -> tuple[str, dict, list[Detail]]:
    """`gen-data.py`: (stato, dati o percorso scritto, rilievi). Con `edge_cases` alle `rows` righe se
    ne aggiungono altre con i valori ai limiti."""
    if not 1 <= rows <= MAX_ROWS:
        raise AvtError("ARGS_INVALID", f"--rows va da 1 a {MAX_ROWS}")
    target = _out_path(root, out) if out is not None else None
    document, schema = _load(root, schema_arg)
    extra: dict = {"schema": clip(schema_arg), "seed": seed, "rows": rows, "edge_rows": 0,
                   "generator_version": VERSION}
    problems = Schemas(document).problems(schema)
    details = [Detail("SCHEMA_KEYWORD_UNSUPPORTED", "info", p.message, p.where or None)
               if p.kind == "note" else Detail("SCHEMA_INVALID", "error", p.message, p.where or None)
               for p in problems]
    if any(d.severity == "error" for d in details):
        return "fail", extra, cap_details(details)
    maker = _Maker(document, schema)
    if maker.heights[id(schema)] == _INF:
        raise _bad_schema("Ricorsione obbligatoria: nessun dato finito rispetta lo schema")
    plan = [(f"{VERSION}|{seed}|{i}", None) for i in range(rows)]
    if edge_cases:
        plan += [(f"{VERSION}|{seed}|limite|{i}", i) for i in range(EDGE_ROWS)]
        extra["edge_rows"] = EDGE_ROWS
    lines, size = [], 0
    try:
        for key, edge in plan:
            lines.append(maker.line(key, edge))
            size += len(lines[-1].encode("utf-8")) + 2
            if size > MAX_INPUT_BYTES - 4:
                raise AvtError("INPUT_TOO_LARGE", f"I dati superano {MAX_INPUT_BYTES} byte: riduci --rows",
                               status="fail")
    except _Impossible as exc:
        if exc.personal:
            raise AvtError("PII_FOUND", f"{exc.where}: lo schema ammette solo valori che sembrano dati "
                           "personali veri; allarga il vincolo o usa valori riservati agli esempi",
                           status="fail") from None
        raise _bad_schema(f"{exc.where}: nessun valore trovato che rispetti i vincoli") from None
    text = "[\n" + ",\n".join(lines) + "\n]\n"
    if piiscan.find(text):  # per esempio il nome di una proprieta
        raise AvtError("PII_FOUND", "Lo schema contiene un dato che sembra personale", status="fail")
    details += [Detail("EDGE_CASE_SKIPPED", "info", message, where or None)
                for where, message in maker.skipped.items()]
    extra["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if target is None:
        extra["data"] = json.loads(text)
    else:
        _write(*target, text)
        extra["path"] = target[1]
    return "pass", extra, cap_details(details)
