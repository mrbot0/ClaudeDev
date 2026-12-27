"""Normalizzazione e confronto delle uscite di vecchio e nuovo (Q11 del piano 2E).

Regole chiuse, senza espressioni regolari dell'utente. Il rischio è nascondere una differenza vera,
quindi ogni regola toglie il minimo: un orario perde le cifre e conserva forma e fuso, un UUID diventa il
numero d'ordine della sua prima comparsa (così un riferimento rotto si vede), la tolleranza vale solo tra
due numeri scritti con la virgola. Ciò che non si può confrontare con certezza è `NotComparable`."""
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import MAX_EMAX, MIN_EMIN, Context, Decimal, InvalidOperation
from pathlib import Path

from avt import inputs
from avt.errors import AvtError
from avt.options import parse_yaml_map
from avt.text import clip

MAX_PATHS = 50
MAX_SEGMENTS = 20
MAX_DEPTH = 100
MAX_PLACES = 5  # posti elencati di un caso, oltre al primo
ABSENT = object()  # da questo lato non c'è
MAX_LOOSE_ITEMS = 300  # elementi senza ordine da abbinare con la tolleranza: il costo è quadratico
MAX_WORK = 2_000_000  # confronti per coppia di uscite: le liste senza ordine annidate li moltiplicano
MAX_TOLERANCE = Decimal("0.001")
MIN_TOLERANCE = Decimal("1e-30")
_MAX_DIGITS = 400
_CONTEXT = Context(prec=_MAX_DIGITS + 50, Emax=MAX_EMAX, Emin=MIN_EMIN, traps=[InvalidOperation])
_TIME = re.compile(
    r"(?<!\d)([0-9]{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])[T ](?:[01][0-9]|2[0-3]):[0-5][0-9]"
    r"(?::[0-6][0-9](?:[.,][0-9]{1,9})?)?)(Z|[+-][0-9]{2}:?[0-9]{2})?(?!\d)")
_UUID = re.compile(r"(?<![0-9A-Za-z-])[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}(?![0-9A-Za-z-])")
_NIL = "00000000-0000-0000-0000-000000000000"
_EPOCH = re.compile(r"[0-9]{10}(?:[0-9]{3})?")
_KEYS = ("timestamps", "uuids", "unordered", "float_tolerance", "whitespace")


class NotComparable(Exception):
    """Le due uscite non si possono confrontare con certezza."""


class Number:
    """Un numero JSON com'è scritto: `1.10`, `-0.0` e `1e400` non passano mai dalla virgola mobile."""

    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text


class Bag(list):
    """Una lista il cui ordine non conta."""


class _Unreadable(Exception):
    """Non è JSON, o non in una forma che si legge senza perdere nulla."""


@dataclass(frozen=True)
class Rules:
    timestamps: bool | tuple = False
    uuids: bool | tuple = False
    unordered: tuple = ()
    float_tolerance: Decimal | None = None
    whitespace: bool = False

    @property
    def structural(self) -> bool:
        """Serve leggere l'uscita come JSON."""
        return bool(self.whitespace or self.unordered or self.float_tolerance is not None
                    or isinstance(self.timestamps, tuple) or isinstance(self.uuids, tuple))

    def used(self) -> list[str]:
        return [key for key in _KEYS if getattr(self, key) not in (False, None, ())]

    def text(self) -> str:
        """Le regole come testo stabile, per l'impronta dei risultati."""
        return repr([(key, str(getattr(self, key))) for key in _KEYS])


# ---------------------------------------------------------------- regole

def _bad(label: str, message: str) -> AvtError:
    return AvtError("INPUT_INVALID", f"{label}: {message}", status="fail")


def _paths(label: str, key: str, value) -> tuple:
    if not isinstance(value, list) or not value:
        raise _bad(label, f"{key}: serve una lista di percorsi JSON, per esempio [/righe]")
    out = []
    for path in value:
        if not isinstance(path, str) or not path.startswith("/"):
            raise _bad(label, f"{key}: un percorso comincia con /, non {clip(path)}")
        segments = tuple(s.replace("~1", "/").replace("~0", "~") for s in path[1:].split("/")) if path != "/" else ()
        if len(segments) > MAX_SEGMENTS:
            raise _bad(label, f"{key}: percorso oltre {MAX_SEGMENTS} livelli: {clip(path)}")
        out.append(segments)
    return tuple(out)


def _tolerance(label: str, value, default: float) -> Decimal | None:
    if value is False or value is None:
        return None
    try:
        # YAML 1.1 legge `1e-9`, senza punto, come testo
        found = Decimal(str(default if value is True else value))
        if MIN_TOLERANCE <= found <= MAX_TOLERANCE:
            return found
    except InvalidOperation:  # testo che non è un numero, o NaN nel confronto
        pass
    raise _bad(label, f"float_tolerance: serve true o un numero tra {MIN_TOLERANCE} e {MAX_TOLERANCE}, "
                      f"non {clip(value)}")


def parse_rules(data: dict, default_tolerance: float, label: str) -> Rules:
    """Le regole di `data`; una chiave sconosciuta o una forma diversa è `INPUT_INVALID`."""
    unknown = [clip(key) for key in data if key not in _KEYS]
    if unknown:
        raise _bad(label, f"regole sconosciute: {', '.join(unknown[:5])}; ammesse: {', '.join(_KEYS)}")
    values: dict = {}
    for key in ("timestamps", "uuids"):
        value = data.get(key, False)
        values[key] = value if isinstance(value, bool) else _paths(label, key, value)
    if data.get("unordered") is not None:
        values["unordered"] = _paths(label, "unordered", data["unordered"])
    values["whitespace"] = data.get("whitespace", False)
    if not isinstance(values["whitespace"], bool):
        raise _bad(label, "whitespace: serve true o false")
    values["float_tolerance"] = _tolerance(label, data.get("float_tolerance"), default_tolerance)
    if sum(len(v) for v in values.values() if isinstance(v, tuple)) > MAX_PATHS:
        raise _bad(label, f"al massimo {MAX_PATHS} percorsi in tutto")
    return Rules(**values)


def load_rules(root: Path, arg: str | None, default_tolerance: float) -> Rules:
    if arg is None:
        return Rules()
    _, text = inputs.read_text(root, arg, label="Regole di normalizzazione", missing_code="INPUT_NOT_FOUND",
                               errors="strict")
    return parse_rules(parse_yaml_map(text, clip(arg)), default_tolerance, clip(arg))


# ---------------------------------------------------------------- JSON senza perdite

def _pairs(pairs: list) -> dict:
    out = dict(pairs)
    if len(out) != len(pairs):  # una delle due sparirebbe
        raise _Unreadable("chiave ripetuta")
    return out


def parse_json(text: str):
    """Il JSON di `text` con i numeri come `Number`; `None` come `null`. Solleva `ValueError` se non è
    JSON, ripete una chiave o è annidato oltre la ricorsione."""
    try:
        return json.loads(text, parse_int=Number, parse_float=Number, parse_constant=Number,
                          object_pairs_hook=_pairs)
    except (ValueError, RecursionError, _Unreadable) as exc:
        raise ValueError(str(exc) or type(exc).__name__) from None


def dump(node, *, canonical: bool = False) -> str:
    """JSON di `node`, numeri come erano scritti. `canonical` ordina le chiavi e le liste senza ordine."""
    if isinstance(node, Number):
        return node.text
    if isinstance(node, dict):
        keys = sorted(node) if canonical else node
        return "{" + ",".join(f"{json.dumps(k, ensure_ascii=False)}:{dump(node[k], canonical=canonical)}"
                              for k in keys) + "}"
    if isinstance(node, list):
        items = [dump(item, canonical=canonical) for item in node]
        return "[" + ",".join(sorted(items) if canonical and isinstance(node, Bag) else items) + "]"
    return json.dumps(node, ensure_ascii=False)


# ---------------------------------------------------------------- normalizzazione

@dataclass
class Prepared:
    raw: bytes
    text: str
    tree: object = None
    is_json: bool = False
    counts: Counter = field(default_factory=Counter)
    values: list = field(default_factory=list)  # (posto, valore vero) tolti da timestamps e uuids
    variable_keys: int = 0  # chiavi JSON con la forma di un UUID o di un orario: non si toccano

    def canonical(self) -> str:
        """Testo normalizzato, uguale per uscite uguali (senza contare la tolleranza)."""
        return dump(self.tree, canonical=True) if self.is_json else self.text


class _Replacer:
    """Le sostituzioni in una sola uscita: gli UUID si numerano nell'ordine in cui compaiono."""

    def __init__(self, rules: Rules, counts: Counter) -> None:
        self.rules, self.counts = rules, counts
        self.values: list[tuple[tuple, str]] = []
        self.variable_keys = 0
        self.seen: dict[str, int] = {}
        self.path: list = []  # dove si trova il testo in esame; `None` è un elemento di una lista senza ordine
        self.nth = 0

    def _keep(self, rule: str, value: str) -> None:
        """Il valore tolto e il suo posto: percorso, regola, numero d'ordine nel testo."""
        self.counts[rule] += 1
        self.values.append(((*self.path, rule, self.nth), value))
        self.nth += 1

    def _time(self, match: re.Match) -> str:
        self._keep("timestamps", match.group())
        return f"<orario {re.sub('[0-9]', '0', match.group(1))}{match.group(2) or ''}>"

    def _uuid(self, match: re.Match) -> str:
        value = match.group()
        if value == _NIL:  # un identificativo mai generato è un difetto, non un valore variabile
            return value
        self._keep("uuids", value)
        # senza ordine garantito non c'è una "prima comparsa" su cui numerare
        number = "" if self.rules.unordered else f" {self.seen.setdefault(value.lower(), len(self.seen) + 1)}"
        return f"<{'uuid' if value == value.lower() else 'UUID'}{number}>"

    def everywhere(self, text: str) -> str:
        if self.rules.timestamps is True:
            text = _TIME.sub(self._time, text)
        if self.rules.uuids is True:
            text = _UUID.sub(self._uuid, text)
        return text

    def at_path(self, node, ended: set):
        """Il valore a un percorso dichiarato; se non ha la forma attesa resta com'è, e si confronta."""
        self.nth = 0
        if "timestamps" in ended:
            if isinstance(node, Number) and _EPOCH.fullmatch(node.text):
                self._keep("timestamps", node.text)
                return Number(f"<istante di {len(node.text)} cifre>")
            match = _TIME.fullmatch(node) if isinstance(node, str) else None
            if match:
                return self._time(match)
        if "uuids" in ended and isinstance(node, str):
            match = _UUID.fullmatch(node)
            if match:
                return self._uuid(match)
        return self.everywhere(node) if isinstance(node, str) else node

    def tree(self, node, active: list, depth: int = 0):
        if depth > MAX_DEPTH:
            raise _Unreadable("troppo annidato")
        ended = {rule for rule, rest in active if not rest}
        if isinstance(node, dict):
            self.variable_keys += sum(bool(self.rules.uuids is True and _UUID.search(key)
                                           or self.rules.timestamps is True and _TIME.search(key)) for key in node)
            return {key: self._child(node[key], key, key, active, depth) for key in sorted(node)}
        if isinstance(node, list):
            loose = "unordered" in ended
            items = [self._child(item, None if loose else i, str(i), active, depth) for i, item in enumerate(node)]
            if loose:
                self.counts["unordered"] += 1
                return Bag(items)
            return items
        return self.at_path(node, ended)

    def _child(self, node, place, key: str, active: list, depth: int):
        self.path.append(place)
        out = self.tree(node, self._below(active, key), depth + 1)
        self.path.pop()
        return out

    @staticmethod
    def _below(active: list, key: str) -> list:
        return [(rule, rest[1:]) for rule, rest in active if rest and rest[0] in (key, "*")]


def prepare(raw: bytes, rules: Rules) -> Prepared:
    """L'uscita normalizzata: come JSON se una regola lo richiede e lo è, altrimenti come testo."""
    text = raw.decode("utf-8", "surrogateescape")  # nessun byte si perde
    out = Prepared(raw, text)
    if rules.structural:
        try:
            tree = parse_json(raw.decode("utf-8"))  # un byte non valido non è un carattere: resta testo
            active = [(rule, path) for rule in ("timestamps", "uuids", "unordered")
                      for path in (getattr(rules, rule) if isinstance(getattr(rules, rule), tuple) else ())]
            if not isinstance(tree, (dict, list)) and text.rstrip("\r\n") != text.strip():
                raise _Unreadable("un numero allineato con spazi è testo")
            replacer = _Replacer(rules, out.counts)
            out.tree = replacer.tree(tree, active)
            out.is_json, out.values, out.variable_keys = True, replacer.values, replacer.variable_keys
        except (ValueError, _Unreadable, RecursionError):
            out.counts.clear()
    if not out.is_json:
        replacer = _Replacer(rules, out.counts)
        text, out.values = replacer.everywhere(text), replacer.values
        if rules.whitespace:
            lines = text.split("\n")
            clean = [line.rstrip(" \t\r") for line in lines]
            while len(clean) > 1 and not clean[-1]:
                clean.pop()
            out.counts["whitespace"] += (sum(a != b for a, b in zip(lines, clean)) + len(lines) - len(clean))
            text = "\n".join(clean)
        out.text = text
    out.counts = +out.counts
    return out


def seconds(value: str) -> float | None:
    """L'orario tolto dal confronto, in secondi, senza contare il fuso (che resta nel confronto); `None` se non
    è un istante che esiste, come il 30 febbraio."""
    if _EPOCH.fullmatch(value):
        return int(value) / (1000 if len(value) == 13 else 1)
    try:
        day = date(int(value[:4]), int(value[5:7]), int(value[8:10])).toordinal()
    except ValueError:
        return None
    clock = re.match(r"([0-9.,:]+)", _TIME.fullmatch(value).group(1)[11:]).group().replace(",", ".").split(":")
    return day * 86400 + sum(float(part) * unit for part, unit in zip(clock, (3600, 60, 1)))


# ---------------------------------------------------------------- confronto

@dataclass
class Comparison:
    where: str | None = None  # il posto della prima differenza; None: uguali
    tolerated: int = 0  # numeri diversi accettati dalla tolleranza


class _Trees:
    def __init__(self, tolerance: Decimal | None) -> None:
        self.tolerance = tolerance
        self.tolerated = 0
        self.work = 0

    def _spend(self, amount: int) -> None:
        self.work += amount
        if self.work > MAX_WORK:
            raise NotComparable(f"oltre {MAX_WORK} confronti: troppe liste senza ordine da abbinare con la tolleranza")

    def number(self, a: str, b: str) -> bool:
        if a == b:
            return True
        point = all(t[-1].isdigit() and len(t) <= _MAX_DIGITS and any(c in t for c in ".eE") for t in (a, b))
        if self.tolerance is None or not point:
            return False
        try:
            x, y = _CONTEXT.create_decimal(a), _CONTEXT.create_decimal(b)
            if x.is_zero() and y.is_zero():
                return x.is_signed() == y.is_signed()  # -0.0 non è 0.0
            limit = _CONTEXT.multiply(self.tolerance, max(x.copy_abs(), y.copy_abs()))
            if _CONTEXT.subtract(x, y).copy_abs() > limit:
                return False
        except InvalidOperation:  # esponente fuori scala: conta solo com'è scritto
            return False
        self.tolerated += 1
        return True

    def diff(self, a, b, path: str = "") -> str | None:
        """Il posto della prima differenza."""
        self._spend(1)
        here = path or "/"
        if type(a) is not type(b):
            return here
        if isinstance(a, Number):
            return None if self.number(a.text, b.text) else here
        if isinstance(a, Bag):
            return here if len(a) != len(b) else f"{path}/*" if self.unmatched(a, b, stop=True)[0] else None
        if isinstance(a, dict):
            missing = next((key for x, y in ((a, b), (b, a)) for key in x if key not in y), None)
            if missing is not None:
                return f"{path}/{missing}"
            pairs = ((key, a[key], b[key]) for key in a)
        elif isinstance(a, list):
            if len(a) != len(b):
                return here
            pairs = ((i, x, y) for i, (x, y) in enumerate(zip(a, b)))
        else:
            return None if a == b else here
        return next((found for key, x, y in pairs if (found := self.diff(x, y, f"{path}/{key}"))), None)

    def unmatched(self, a: Bag, b: Bag, stop: bool = False) -> tuple[list, list]:
        """Gli elementi, con il loro indice, che non hanno un compagno nell'altra lista. Prima si tolgono le coppie
        identiche; con la tolleranza ogni elemento rimasto ne vuole uno suo. `stop`: basta il primo."""
        one = [(dump(x, canonical=True), (i, x)) for i, x in enumerate(a)]
        two = [(dump(y, canonical=True), (i, y)) for i, y in enumerate(b)]
        self._spend(sum(len(t) for t, _ in one + two) // 10)
        common = Counter(t for t, _ in one) & Counter(t for t, _ in two)
        left_a, left_b = self._without(one, common), self._without(two, common)
        if self.tolerance is None or not left_a or not left_b:
            return left_a, left_b
        if max(len(left_a), len(left_b)) > MAX_LOOSE_ITEMS:
            raise NotComparable(f"oltre {MAX_LOOSE_ITEMS} elementi senza ordine da abbinare con la tolleranza")
        alone = []
        for item in left_a:
            for k, other in enumerate(left_b):
                before = self.tolerated
                if self.diff(item[1], other[1]) is None:
                    del left_b[k]
                    break
                self.tolerated = before
            else:
                alone.append(item)
                if stop:
                    break
        return alone, left_b

    @staticmethod
    def _without(items: list, common: Counter) -> list:
        rest, out = Counter(common), []
        for text, item in items:
            if rest[text]:
                rest[text] -= 1
            else:
                out.append(item)
        return out


def compare(old: Prepared, new: Prepared, rules: Rules) -> Comparison:
    """Il posto della prima differenza tra due uscite normalizzate; `NotComparable` se non si può dire."""
    if old.raw == new.raw:
        return Comparison()
    if old.is_json and new.is_json:
        trees = _Trees(rules.float_tolerance)
        return Comparison(trees.diff(old.tree, new.tree), trees.tolerated)
    if old.is_json != new.is_json:
        return Comparison("formato")
    if old.text == new.text:
        return Comparison()
    one, two = old.text.split("\n"), new.text.split("\n")
    return Comparison(_line(one, two, _same_ends(one, two, str.__eq__)[0]))


# ---------------------------------------------------------------- tutte le differenze

@dataclass
class Survey:
    """Quante differenze ci sono tra due uscite, dove stanno le prime, e i due valori della prima."""
    count: int = 0
    places: list = field(default_factory=list)  # il primo e altri MAX_PLACES, poi "…"
    old: object = None
    new: object = None
    kind: str = ""  # della prima: "fixed" (parole nostre), "tree" (valori JSON), "text" (righe)
    context: tuple = ()  # "tree": (contenitore, chiave o indice) fino al valore; "text": le due uscite intere

    def add(self, place: str, old, new, kind: str, context: tuple = (), times: int = 1) -> None:
        if not self.count:
            self.old, self.new, self.kind, self.context = old, new, kind, context
        self.count += times
        if len(self.places) <= MAX_PLACES:
            self.places.append(place)
        elif self.places[-1] != "…":
            self.places.append("…")


def survey(old: Prepared, new: Prepared, rules: Rules, found: Survey | None = None, prefix: str = "") -> Survey:
    """Aggiunge a `found` le differenze tra due uscite, in tempo lineare. Se l'uscita è JSON si contano i valori, anche
    quando il verdetto è sul testo; altrimenti le righe, tolte quelle uguali all'inizio e alla fine: non è un `diff`,
    in mezzo una riga in più ne sposta altre."""
    found = found or Survey()
    if _identical(old, new):
        return found
    before = found.count
    if old.is_json and new.is_json:
        _Walk(rules.float_tolerance, found, prefix).start(old.tree, new.tree)
        return found
    if old.is_json != new.is_json:
        found.add(f"{prefix}formato", *("JSON" if side.is_json else "testo" for side in (old, new)), "fixed")
    else:
        one, two = _container(old.text), _container(new.text)
        if one is not None and two is not None:
            _Walk(None, found, prefix).start(one, two)
            if found.count == before:
                _lines(old.text, new.text, found, prefix, " (stesso contenuto JSON, scritto in modo diverso)")
            return found
    _lines(old.text, new.text, found, prefix)
    return found


def _identical(old: Prepared, new: Prepared) -> bool:
    return old.raw == new.raw or (not old.is_json and not new.is_json and old.text == new.text)


def _container(text: str):
    """L'oggetto o la lista JSON che `text` è per intero, `None` se non lo è."""
    try:
        tree = parse_json(text)
    except ValueError:
        return None
    level, depth = [tree], 0
    while level and depth <= MAX_DEPTH:
        level = [child for node in level if isinstance(node, (dict, list))
                 for child in (node.values() if isinstance(node, dict) else node)]
        depth += 1
    return tree if isinstance(tree, (dict, list)) and not level else None


def _same_ends(a: list, b: list, same) -> tuple[int, int]:
    """Quanti elementi sono uguali all'inizio e, dei rimanenti, alla fine."""
    short = min(len(a), len(b))
    head = next((i for i in range(short) if not same(a[i], b[i])), short)
    tail = next((i for i in range(short - head) if not same(a[-1 - i], b[-1 - i])), short - head)
    return head, tail


def _line(one: list, two: list, at: int) -> str:
    if at >= min(len(one), len(two)):
        return f"riga {at + 1}"
    a, b = one[at], two[at]
    column = next((n for n, (x, y) in enumerate(zip(a, b), 1) if x != y), min(len(a), len(b)) + 1)
    return f"riga {at + 1}, colonna {column}"


def _lines(old: str, new: str, found: Survey, prefix: str, only_first: str = "") -> None:
    one, two = old.split("\n"), new.split("\n")
    head, tail = _same_ends(one, two, str.__eq__)
    ends = len(one) - tail, len(two) - tail
    here = [side[head] if head < end else ABSENT for side, end in zip((one, two), ends)]
    found.add(prefix + (_line(one, two, head) if ABSENT not in here else f"riga {head + 1}") + only_first,
              *here, "text", (old, new))
    if only_first:
        return
    start = None
    for i in range(head + 1, max(ends) + 1):
        if i < max(ends) and (i >= min(ends) or one[i] != two[i]):
            start = i if start is None else start
        elif start is not None:
            found.add(f"{prefix}riga {i}" if start == i - 1 else f"{prefix}righe {start + 1}-{i}", ABSENT, ABSENT, "text",
                      times=i - start)
            start = None


class _Walk(_Trees):
    """Tutte le differenze tra due alberi."""

    def __init__(self, tolerance: Decimal | None, found: Survey, prefix: str) -> None:
        super().__init__(tolerance)
        self.found, self.prefix = found, prefix
        self.above: list[tuple] = []

    def start(self, a, b) -> None:
        try:
            self.walk(a, b, "")
        except NotComparable:
            self._put("(il resto non è contato: troppe liste senza ordine)", ABSENT, ABSENT)

    def _put(self, place: str, old, new, *sides: tuple, times: int = 1) -> None:
        self.found.add(f"{self.prefix}{place}", old, new, "tree", () if self.found.count else (*self.above, *sides), times)

    def walk(self, a, b, path: str) -> None:
        self._spend(1)
        if type(a) is not type(b):
            self._put(path or "/", a, b)
        elif isinstance(a, Bag):
            self._loose(a, b, path)
        elif isinstance(a, dict):
            for key in a:
                if key not in b:
                    self._put(f"{path}/{key}", a[key], ABSENT, (a, key))
            for key in b:
                if key not in a:
                    self._put(f"{path}/{key}", ABSENT, b[key], (b, key))
            for key in a:
                if key in b:
                    self._down(a, b, key, path)
        elif isinstance(a, list):
            head, tail = _same_ends(a, b, lambda x, y: self.diff(x, y) is None) if len(a) != len(b) else (0, 0)
            end_a, end_b = len(a) - tail, len(b) - tail
            for i in range(head, max(end_a, end_b)):
                if i >= end_b:
                    self._put(f"{path}/{i}", a[i], ABSENT, (a, i))
                elif i >= end_a:
                    self._put(f"{path}/{i}", ABSENT, b[i], (b, i))
                else:
                    self._down(a, b, i, path)
        elif not (self.number(a.text, b.text) if isinstance(a, Number) else a == b):
            self._put(path or "/", a, b)

    def _down(self, a, b, key, path: str) -> None:
        self.above += [(a, key), (b, key)]
        self.walk(a[key], b[key], f"{path}/{key}")
        del self.above[-2:]

    def _loose(self, a: Bag, b: Bag, path: str) -> None:
        left = self.unmatched(a, b)
        times = max(map(len, left))
        if times:
            first = [items[0] if items else (None, ABSENT) for items in left]
            self._put(f"{path}/*", first[0][1], first[1][1], (a, first[0][0]), (b, first[1][0]))
        if times > 1:
            self._put(f"{path}/* (altri {times - 1})", ABSENT, ABSENT, times=times - 1)
