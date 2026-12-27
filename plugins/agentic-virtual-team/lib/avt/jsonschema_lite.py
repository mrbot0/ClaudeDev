"""Validatore di un sottoinsieme dichiarato di JSON Schema (piano 2A, Task 3 e Task 7).

`Schemas(documento)` risolve i `$ref` locali nel documento e ne ricava il dialetto (OpenAPI 3.0,
OpenAPI 3.1, `$schema`). Due domande distinte:

- `problems(schema)`: che cosa, nello schema e in quelli che raggiunge, non e gestito
  (`unsupported`), e sbagliato (`invalid`) o vale solo come annotazione (`note`, un `format` non
  controllato). Una parola chiave sconosciuta e sempre un problema, mai ignorata;
- `violations(valore, schema)`: dove il valore non rispetta lo schema. Ha senso solo se
  `problems` non da `unsupported` ne `invalid`: chi chiama lo controlla prima.

I messaggi non contengono mai il valore, che puo essere un dato personale. Il lavoro ha un tetto per
confronto (`MAX_STEPS`) e uno per istanza (`MAX_CALLS` volte tanto): oltre, `INPUT_TOO_LARGE`."""
import base64
import binascii
import datetime
import ipaddress
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction

from .errors import AvtError
from .openapi import _lookup
from .regex_lite import Pattern, Unsupported
from .text import clip

MAX_STEPS = 1_000_000
MAX_CALLS = 5  # quanti confronti al tetto si accettano da una stessa istanza
_PLAIN_NAME = re.compile(r"[A-Za-z_-]{1,40}")  # un nome di campo, non un dato (email, token)
MAX_VIOLATIONS = 100
MAX_REF_HOPS = 100
_WHERE_CHARS = 200

TYPES = {"null", "boolean", "integer", "number", "string", "array", "object"}
MAPS = ("properties", "patternProperties")
LISTS = ("allOf", "anyOf", "oneOf", "prefixItems")
SINGLES = ("not", "items", "additionalProperties")
COUNTS = ("minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties")
LIMITS = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum")
SUPPORTED = {"$ref", "type", "enum", "const", "nullable", "required", "uniqueItems", "pattern",
             "multipleOf", "format", *MAPS, *LISTS, *SINGLES, *COUNTS, *LIMITS}
# non cambiano la validita di un valore
ANNOTATIONS = {"title", "description", "default", "example", "examples", "deprecated", "readOnly",
               "writeOnly", "$comment", "externalDocs", "xml", "discriminator", "$defs",
               "definitions", "contentMediaType", "contentEncoding", "contentSchema"}
_NEW_ONLY = {"const", "patternProperties"}  # non esistono in OpenAPI 3.0
_DRAFT = re.compile(r"https?://json-schema\.org/(?:draft/(2019-09|2020-12)|draft-(0[4-7]))/schema#?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]:([0-5][0-9]|60)(\.[0-9]+)?"
                   r"([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])")
_UUID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_EMAIL = re.compile(r"[^\s@]+@[^\s@.]+(\.[^\s@.]+)*")
_URI = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:[^\s<>\"{}|\\^`]*")


@dataclass(frozen=True)
class Problem:
    kind: str  # unsupported | invalid | note
    keyword: str
    message: str
    where: str


@dataclass(frozen=True)
class Violation:
    path: str
    keyword: str
    message: str


# ---------------------------------------------------------------- formati

def _parses(call, text: str) -> bool:
    try:
        call(text)
    except ValueError:
        return False
    return True


def _is_date(text: str) -> bool:
    return bool(_DATE.fullmatch(text)) and _parses(datetime.date.fromisoformat, text)


def _is_base64(text: str) -> bool:
    try:
        base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return False
    return True


STRING_FORMATS = {
    "date": _is_date,
    "date-time": lambda s: s[10:11] in ("T", "t") and _is_date(s[:10])
    and bool(_TIME.fullmatch(s[11:])),
    "uuid": lambda s: bool(_UUID.fullmatch(s)),
    "email": lambda s: s.isascii() and bool(_EMAIL.fullmatch(s)),
    "ipv4": lambda s: _parses(ipaddress.IPv4Address, s),
    "ipv6": lambda s: "%" not in s and _parses(ipaddress.IPv6Address, s),
    "uri": lambda s: s.isascii() and bool(_URI.fullmatch(s)),
    "byte": _is_base64,
}
INTEGER_FORMATS = {"int32": 2 ** 31, "int64": 2 ** 63}
# dicono come trattare il valore, non quali valori sono ammessi
_FREE_FORMATS = {"float", "double", "password", "binary"}


# ---------------------------------------------------------------- valori

def _plain(value):
    """Una data che YAML ha gia convertito torna il testo che JSON avrebbe."""
    if isinstance(value, datetime.datetime):
        return value.isoformat().replace("+00:00", "Z")
    return value.isoformat() if isinstance(value, datetime.date) else value


def type_of(value) -> str | None:
    """Tipo JSON di un valore; `integer` anche per `1.0`, `None` se non e un valore JSON."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return ("integer" if value.is_integer() else "number") if math.isfinite(value) else None
    if isinstance(value, str):
        return "string"
    return {list: "array", dict: "object"}.get(type(value))


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and (isinstance(value, int) or math.isfinite(value))


def _exact(value) -> Fraction:
    return Fraction(repr(value)) if isinstance(value, float) else Fraction(value)


def dialect_of(document) -> str | None:
    """`3.0` (OpenAPI 3.0), `draft-04`...`2020-12`; `None` se dichiara un dialetto sconosciuto."""
    if not isinstance(document, dict):
        return "2020-12"
    if "openapi" in document:
        if str(document["openapi"]).startswith("3.0"):
            return "3.0"
        declared = document.get("jsonSchemaDialect")
        base = isinstance(declared, str) and declared.startswith(
            "https://spec.openapis.org/oas/3.")
        return "2020-12" if declared is None or base else _draft(declared)
    return _draft(document["$schema"]) if "$schema" in document else "2020-12"


def _draft(uri) -> str | None:
    match = _DRAFT.fullmatch(uri) if isinstance(uri, str) else None
    return (match[1] or f"draft-{match[2]}") if match else None


def _join(where: str, part: str) -> str:
    """Percorso allungato di un passo, tagliato in testa: resta corto anche in schemi profondi."""
    text = f"{where}{part}" if part.startswith("[") else f"{where}.{part}".lstrip(".")
    return text if len(text) <= _WHERE_CHARS else "…" + text[1 - _WHERE_CHARS:]


class Schemas:
    """Gli schemi di un documento. Le istanze tengono una cache: il documento non va cambiato."""

    def __init__(self, document=None) -> None:
        self.document = document if isinstance(document, dict) else {}
        self.dialect = dialect_of(document)
        self.steps, self._limit = 0, MAX_STEPS
        self._problems: dict[int, tuple] = {}
        self._patterns: dict[str, Pattern] = {}
        self._active: set[tuple[int, int]] = set()

    def _charge(self, amount: int = 1) -> None:
        self.steps += amount
        if self.steps > self._limit:
            raise AvtError("INPUT_TOO_LARGE",
                           f"Il confronto con gli schemi supera {MAX_STEPS} passi", status="fail")

    # ------------------------------------------------------------ schemi

    def walk(self, schema, where: str = "", seen: set[int] | None = None
             ) -> Iterator[tuple[str, object]]:
        """`(posizione, nodo)` per lo schema e quelli che raggiunge, `$ref` compresi, ognuno una
        volta; anche un nodo che non e uno schema. Oltre un `$ref` la posizione riparte dal suo
        testo. Con lo stesso `seen` piu visite non ripetono gli schemi condivisi."""
        stack, seen = [(where, schema)], set() if seen is None else seen
        while stack:
            at, node = stack.pop()
            if isinstance(node, dict):
                if id(node) in seen:
                    continue
                seen.add(id(node))
            yield at, node
            if not isinstance(node, dict):
                continue
            children: list[tuple[str, object]] = []
            ref = node.get("$ref")
            if isinstance(ref, str):
                known, target = _lookup(self.document, ref)
                if known:
                    children.append((clip(ref), target))
                if self._ref_alone():
                    stack.extend(children)
                    continue
            for key in MAPS:
                if isinstance(node.get(key), dict):
                    children += [(_join(at, f"{key}.{clip(name)}"), child)
                                 for name, child in node[key].items()]
            for key in LISTS:
                if isinstance(node.get(key), list):
                    children += [(_join(at, f"{key}[{i}]"), child)
                                 for i, child in enumerate(node[key])]
            children += [(_join(at, key), node[key]) for key in SINGLES
                         if key in node and not isinstance(node[key], list)]
            stack.extend(reversed(children))

    def reachable(self, schema, where: str = "") -> Iterator[tuple[str, dict]]:
        """Come `walk`, solo gli schemi che sono mappe."""
        return ((at, node) for at, node in self.walk(schema, where) if isinstance(node, dict))

    def constrains(self, schema, seen: set[int] | None = None) -> bool:
        """Falso se lo schema accetta qualunque valore: solo annotazioni, `definitions`, vincoli
        vuoti. Ha senso su uno schema senza `problems`."""
        seen = set() if seen is None else seen  # gia visti senza trovare vincoli
        if not isinstance(schema, dict) or id(schema) in seen:
            return schema is False
        seen.add(id(schema))
        for key, value in schema.items():
            if key == "$ref":
                found = self.constrains(_lookup(self.document, value)[1], seen)
            elif key in MAPS:
                found = any(self.constrains(child, seen) for child in value.values())
            elif key in LISTS:
                found = (all if key == "anyOf" else any)(
                    self.constrains(child, seen) for child in value)
            elif key in ("items", "additionalProperties"):
                found = self.constrains(value, seen)
            elif key == "format":
                found = value in STRING_FORMATS or value in INTEGER_FORMATS
            else:  # `minLength: 0`, `required: []` e `uniqueItems: false` non tolgono nulla
                found = key in SUPPORTED - {"nullable"} and (
                    bool(value) or key in ("const", "enum", *LIMITS) and value is not False
                    or key.startswith("max"))
            if found:
                return True
        return False

    def _ref_alone(self) -> bool:
        """Accanto a `$ref` le altre parole chiave non valgono (OpenAPI 3.0, fino a draft-07)."""
        return self.dialect == "3.0" or str(self.dialect).startswith("draft-")

    def problems(self, schema, where: str = "") -> list[Problem]:
        """I problemi dello schema e di quelli raggiunti."""
        hit = self._problems.get(id(schema))
        if hit is None:
            found: list[Problem] = []
            for at, node in self.walk(schema, where):
                found += self.node_problems(node, at, node is schema)
            hit = self._problems[id(schema)] = (schema, found)  # tiene vivo l'oggetto dell'`id`
        return list(hit[1])

    def node_problems(self, node, where: str, root: bool) -> list[Problem]:
        """I problemi del solo `node`; `root`: e lo schema di partenza, non un sottoschema."""
        out: list[Problem] = []

        def add(kind: str, keyword, message: str) -> None:
            out.append(Problem(kind, clip(keyword), message, where))

        if isinstance(node, bool):
            return out
        if not isinstance(node, dict):
            add("invalid", "", "uno schema deve essere una mappa")
            return out
        alone = "$ref" in node and self._ref_alone()
        for key, value in node.items():
            if not isinstance(key, str):
                add("invalid", key, "parola chiave non testuale")
            elif key.startswith("x-") or key in ANNOTATIONS:
                continue
            elif key == "$schema":
                if self.dialect is None or _draft(value) != self.dialect:
                    add("unsupported", key, "dialetto di JSON Schema non gestito qui")
            elif key in ("$id", "id"):
                if not root:
                    add("unsupported", key, f"{key} annidato: cambia la base dei $ref")
            elif key not in SUPPORTED or self._foreign(key):
                add("unsupported", key, f"parola chiave non gestita: {clip(key)}")
            elif alone and key != "$ref":
                add("unsupported", key, f"{key} accanto a $ref non vale in questo dialetto: usa "
                                        "allOf")
            else:
                self._shape(key, value, add)
        if self.dialect is None and root and "$schema" not in node:
            add("unsupported", "$schema", "dialetto di JSON Schema non gestito")
        return out

    def _foreign(self, key: str) -> bool:
        """Parola chiave gestita ma assente dal dialetto del documento."""
        if key == "nullable":
            return self.dialect != "3.0"
        if key == "const" and self.dialect == "draft-04":
            return True
        if key == "prefixItems":
            return self.dialect != "2020-12"
        return self.dialect == "3.0" and key in _NEW_ONLY

    def _shape(self, key: str, value, add) -> None:
        """La forma del valore di una parola chiave; i sottoschemi li controlla la visita."""
        def expect(ok: bool, message: str) -> None:
            if not ok:
                add("invalid", key, f"{key}: {message}")

        if key == "$ref":
            self._ref_shape(value, add)
        elif key == "type":
            kinds = value if isinstance(value, list) and self.dialect != "3.0" else [value]
            allowed = TYPES - {"null"} if self.dialect == "3.0" else TYPES
            expect(bool(kinds) and all(isinstance(k, str) and k in allowed for k in kinds),
                   f"tipo non valido: {clip(value)}")
        elif key == "enum":
            expect(isinstance(value, list), "serve una lista")
        elif key == "required":
            expect(isinstance(value, list) and all(isinstance(v, str) for v in value),
                   "serve una lista di nomi")
        elif key in ("nullable", "uniqueItems"):
            expect(isinstance(value, bool), "serve vero o falso")
        elif key in COUNTS:
            expect(type_of(value) == "integer" and value >= 0, "serve un intero non negativo")
        elif key in LIMITS:
            boolean = key.startswith("exclusive") and self.dialect in ("3.0", "draft-04")
            expect(isinstance(value, bool) if boolean else _number(value),
                   "in questo dialetto serve vero o falso" if boolean else "serve un numero")
        elif key == "multipleOf":
            expect(_number(value) and value > 0, "serve un numero positivo")
        elif key in MAPS:
            expect(isinstance(value, dict) and all(isinstance(k, str) for k in value),
                   "serve una mappa con nomi testuali")
            if key == "patternProperties" and isinstance(value, dict):
                for source in value:
                    self._pattern_shape(key, source, add)
        elif key in LISTS:
            expect(isinstance(value, list) and bool(value), "serve una lista non vuota di schemi")
        elif key == "pattern":
            self._pattern_shape(key, value, add)
        elif key == "items" and isinstance(value, list):
            add("unsupported", key, "items come lista non e gestito: usa prefixItems")
        elif key == "format":
            known = (*STRING_FORMATS, *INTEGER_FORMATS, *_FREE_FORMATS)
            if not isinstance(value, str):
                expect(False, "serve un testo")
            elif value not in known:
                add("note", key, f"formato non controllato: {clip(value)}")

    def _ref_shape(self, ref, add) -> None:
        if not isinstance(ref, str):
            return add("invalid", "$ref", "$ref deve essere un testo")
        if ref != "#" and not ref.startswith("#/"):
            return add("unsupported", "$ref", f"$ref non locale, non seguito: {clip(ref)}")
        node = {"$ref": ref}
        for _ in range(MAX_REF_HOPS):
            if not isinstance(node, dict) or not isinstance(node.get("$ref"), str):
                return None
            known, node = _lookup(self.document, node["$ref"])
            if not known:  # un $ref esterno piu avanti lo segnala il suo nodo
                return add("invalid", "$ref", f"$ref non risolto: {clip(ref)}")
        return add("invalid", "$ref", f"$ref circolare o catena troppo lunga: {clip(ref)}")

    def _pattern_shape(self, key: str, source, add) -> None:
        try:
            self._pattern(source)
        except Unsupported as exc:
            add("unsupported", key, f"espressione regolare non gestita ({exc}): {clip(source)}")
        except (re.error, TypeError) as exc:
            add("invalid", key, f"espressione regolare non valida ({exc}): {clip(source)}")

    def _pattern(self, source) -> Pattern:
        if not isinstance(source, str):
            raise TypeError("serve un testo")
        if source not in self._patterns:
            self._patterns[source] = Pattern(source)
        return self._patterns[source]

    # ------------------------------------------------------------ valori

    def violations(self, value, schema, *, direction: str | None = None) -> list[Violation]:
        """Dove `value` non rispetta `schema`, al massimo `MAX_VIOLATIONS`. Con `direction`
        (`request` o `response`) una proprieta obbligatoria `readOnly` puo mancare nella richiesta
        e una `writeOnly` nella risposta."""
        absent = {"request": "readOnly", "response": "writeOnly", None: None}[direction]
        out: list[Violation] = []
        self._active.clear()
        self._limit = min(self.steps + MAX_STEPS, MAX_STEPS * MAX_CALLS)
        try:
            self._check(value, schema, "", out, absent, schema)
        except RecursionError:
            raise AvtError("INPUT_TOO_LARGE", "Valore o schema annidato troppo in profondita",
                           status="fail") from None
        return out[:MAX_VIOLATIONS]

    def _fits(self, value, schema, absent) -> bool:
        out: list[Violation] = []
        self._check(value, schema, "", out, absent, schema)
        return not out

    def _check(self, value, schema, path: str, out: list, absent, owner) -> None:
        """`owner`: lo schema piu esterno per lo stesso valore, da cui si leggono le proprieta
        dichiarate in un altro ramo di `allOf`."""
        self._charge()
        if schema is True or len(out) >= MAX_VIOLATIONS:
            return
        if not isinstance(schema, dict):
            out.append(Violation(path, "false", "nessun valore e ammesso qui"))
            return
        mark = (id(value), id(schema))
        if mark in self._active:
            raise AvtError("SCHEMA_INVALID", "Lo schema rimanda a se stesso senza scendere nel "
                                             "valore", status="fail")
        self._active.add(mark)
        try:
            found: list[Violation] = []
            self._apply(_plain(value), schema, path, found, absent, owner)
            if found and isinstance(value, datetime.datetime):
                # YAML ha perso il testo: la data poteva avere uno spazio al posto della `T`
                other: list[Violation] = []
                self._apply(_plain(value).replace("T", " "), schema, path, other, absent, owner)
                found = other and found
            out += found
        finally:
            self._active.discard(mark)

    def _apply(self, value, schema: dict, path: str, out: list, absent, owner) -> None:
        def fail(keyword: str, message: str) -> None:
            out.append(Violation(path, keyword, message))

        if "$ref" in schema:
            known, target = _lookup(self.document, schema["$ref"])
            if not known:
                raise AvtError("SCHEMA_INVALID", f"$ref non risolto: {clip(schema['$ref'])}",
                               status="fail")
            self._check(value, target, path, out, absent, owner)
            if self._ref_alone():
                return
        kind = type_of(value)
        if kind is None:
            return fail("type", "non e un valore JSON")
        kinds = schema.get("type")
        if kinds is not None:
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if not (kind in kinds or (kind == "integer" and "number" in kinds)
                    or (kind == "null" and schema.get("nullable") is True)):
                return fail("type", f"atteso {'|'.join(kinds)}, trovato {kind}")
        if "enum" in schema:
            key = self._key(value)
            if all(self._key(item) != key for item in schema["enum"]):
                fail("enum", "valore non previsto dall'elenco")
        if "const" in schema and self._key(schema["const"]) != self._key(value):
            fail("const", "valore diverso da quello fisso")
        if kind in ("integer", "number"):
            self._number(value, schema, fail)
        elif kind == "string":
            self._string(value, schema, fail)
        elif kind == "array":
            self._array(value, schema, path, out, absent, fail)
        elif kind == "object":
            self._object(value, schema, path, out, absent, fail, owner)
        for member in schema.get("allOf", ()):
            self._check(value, member, path, out, absent, owner)
        if "anyOf" in schema and not any(self._fits(value, s, absent) for s in schema["anyOf"]):
            fail("anyOf", "non rispetta nessuna delle alternative")
        if "oneOf" in schema:
            fitting = sum(self._fits(value, s, absent) for s in schema["oneOf"])
            if fitting != 1:
                fail("oneOf", f"rispetta {fitting} alternative invece di una")
        if "not" in schema and self._fits(value, schema["not"], absent):
            fail("not", "rispetta uno schema escluso")

    def _number(self, value, schema: dict, fail) -> None:
        for key, beyond in (("minimum", lambda v, x: v < x), ("maximum", lambda v, x: v > x)):
            exclusive = "exclusiveM" + key[1:]
            limit, strict = schema.get(key), schema.get(exclusive)
            if limit is not None and beyond(value, limit):
                fail(key, f"fuori dal limite {key} {clip(limit)}")
            elif strict is True and limit is not None and value == limit:
                fail(exclusive, f"il limite {clip(limit)} e escluso")
            if _number(strict) and (value == strict or beyond(value, strict)):
                fail(exclusive, f"fuori dal limite {exclusive} {clip(strict)}")
        step = schema.get("multipleOf")
        if step is not None and _exact(value) % _exact(step):
            fail("multipleOf", f"non e un multiplo di {clip(step)}")
        bound = INTEGER_FORMATS.get(schema.get("format"))
        if bound and not (type_of(value) == "integer" and -bound <= value < bound):
            fail("format", f"non e un {schema['format']}")

    def _string(self, value: str, schema: dict, fail) -> None:
        self._size(len(value), schema, "Length", "caratteri", fail)
        if "pattern" in schema and not self._pattern(schema["pattern"]).search(value, self._charge):
            fail("pattern", f"non rispetta l'espressione {clip(schema['pattern'])}")
        test = STRING_FORMATS.get(schema.get("format"))
        if test:
            self._charge(1 + len(value) // 100)
            if not test(value):
                fail("format", f"non e un {schema['format']} valido")

    def _size(self, size: int, schema: dict, noun: str, label: str, fail) -> None:
        low, high = schema.get(f"min{noun}"), schema.get(f"max{noun}")
        if low is not None and size < low:
            fail(f"min{noun}", f"{size} {label}, almeno {clip(low)}")
        if high is not None and size > high:
            fail(f"max{noun}", f"{size} {label}, al massimo {clip(high)}")

    def _array(self, value: list, schema: dict, path: str, out, absent, fail) -> None:
        self._size(len(value), schema, "Items", "elementi", fail)
        if schema.get("uniqueItems") is True and \
                len({self._key(item) for item in value}) != len(value):
            fail("uniqueItems", "elementi ripetuti")
        first = schema.get("prefixItems", ())
        rest = schema.get("items", True)
        for index, item in enumerate(value):
            if len(out) >= MAX_VIOLATIONS:
                return
            child = first[index] if index < len(first) else rest
            self._check(item, child, _join(path, f"[{index}]"), out, absent, child)

    def _object(self, value: dict, schema: dict, path: str, out, absent, fail, owner) -> None:
        self._size(len(value), schema, "Properties", "proprieta", fail)
        names = {str(name) for name in value}
        for name in schema.get("required", ()):
            self._charge()
            if name not in names and not (absent and self._flagged(owner, name, absent)):
                fail("required", f"manca la proprieta obbligatoria {clip(name)}")
        known = schema.get("properties", {})
        patterns = schema.get("patternProperties", {})
        for raw, item in value.items():
            if len(out) >= MAX_VIOLATIONS:
                return
            name = str(raw)
            # una chiave non dichiarata puo essere un dato (email, token): nel percorso resta `*`
            here = _join(path, clip(name) if name in known else "*")
            children = [known[name]] if name in known else []
            children += [child for source, child in patterns.items()
                         if self._pattern(source).search(name, self._charge)]
            if not children and schema.get("additionalProperties", True) is not True:
                if schema["additionalProperties"] is False:
                    shown = name if _PLAIN_NAME.fullmatch(name) else "*"
                    out.append(Violation(_join(path, shown), "additionalProperties",
                                         "proprieta non prevista"))
                    continue
                children = [schema["additionalProperties"]]
            for child in children or [True]:
                self._check(item, child, here, out, absent, child)

    def _flagged(self, schema, name: str, flag: str) -> bool:
        """Vero se la proprieta `name`, cercata anche nei rami di `allOf`, ha `flag: true`."""
        stack, seen = [schema], set()
        while stack:
            node = stack.pop()
            if not isinstance(node, dict) or id(node) in seen:
                continue
            seen.add(id(node))
            self._charge()
            stack.append(self._target(node))
            stack.extend(node.get("allOf", ()))
            found, hops = node.get("properties", {}).get(name), set()
            while isinstance(found, dict) and id(found) not in hops:
                hops.add(id(found))
                if found.get(flag) is True:
                    return True
                found = self._target(found)
        return False

    def _target(self, node: dict):
        return _lookup(self.document, node["$ref"])[1] if "$ref" in node else None

    def _key(self, value):
        """Chiave confrontabile di un valore JSON: `1` e `1.0` coincidono, `1` e `true` no."""
        self._charge()
        value = _plain(value)
        if isinstance(value, dict):
            return ("o", frozenset((str(k), self._key(v)) for k, v in value.items()))
        if isinstance(value, list):
            return ("a", tuple(self._key(v) for v in value))
        return (type(value) is bool, value)
