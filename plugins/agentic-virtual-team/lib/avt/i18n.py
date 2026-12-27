"""Confronto tra file di traduzione: chiavi, segnaposto e messaggi ICU (piano 2B, decisione N5).

Una sola regola decide come si leggono i messaggi: se in uno dei file c'e almeno un argomento ICU
con tipo (`{n, plural, ...}`), oppure con `icu=True`, tutti i messaggi sono ICU e quello che non si
legge e un errore. Altrimenti si cercano i segnaposto semplici, e un messaggio con graffe o
percentuali rimaste senza spiegazione e dichiarato non controllato, mai valido.

Segnaposto semplici riconosciuti: `{{x}}`, `{x}`, `{}`, `${x}`, `%{x}`, `%s`, `%1$s`, `%(x)s`,
`%x%`. Quelli senza numero valgono come numerati: `%s %s` e `%1$s %2$s`. Una `%` seguita da
un'altra lettera, come nelle date `%B %Y`, non si confronta e si dichiara. Non riconosciuti: `:x`, `$t(x)`, `@:x`, i tag come `<0>`, i plurali di vue-i18n con `|`."""

import json
import re
from pathlib import Path, PurePosixPath

import yaml

from avt import inputs, options
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_DEPTH = 100
MAX_KEY_CHARS = 1000
_LABEL = "file di traduzione"


class IcuError(ValueError):
    """Messaggio che non rispetta la sintassi ICU MessageFormat."""


# ---------------------------------------------------------------- lettura dei file

class _Pairs(list):
    """Coppie di una mappa JSON, ripetizioni comprese."""


class _Loader(options._Loader):
    """Il caricatore con i tetti di `options`, che ricorda le chiavi ripetute."""

    def __init__(self, stream):
        super().__init__(stream)
        self.repeated: list[tuple[str, int]] = []
        self._visited: set[int] = set()

    def flatten_mapping(self, node):
        if id(node) not in self._visited:  # dopo la fusione di `<<` le ripetizioni sono lecite
            self._visited.add(id(node))
            seen = set()
            for key, _ in node.value:
                if isinstance(key, yaml.ScalarNode) and key.tag != "tag:yaml.org,2002:merge":
                    if (key.tag, key.value) in seen:
                        self.repeated.append((key.value, key.start_mark.line + 1))
                    seen.add((key.tag, key.value))
        super().flatten_mapping(node)


def parse_yaml(text: str, label: str) -> tuple[object, list[tuple[str, int]]]:
    """(valore, chiavi ripetute con la loro riga) di un testo YAML."""
    try:
        loader = _Loader(text)
        try:
            return loader.get_single_data(), loader.repeated
        finally:
            loader.dispose()
    except options.TooManyNodes as exc:
        raise AvtError("INPUT_TOO_LARGE", f"{label}: {exc}", status="fail") from exc
    except options.PARSE_ERRORS as exc:
        raise AvtError("INPUT_INVALID", f"{label}: YAML non valido ({clip(str(exc))})",
                       status="fail") from exc


def _children(node):
    """Coppie (chiave, valore) di un contenitore; `None` se e un valore."""
    if isinstance(node, dict):
        return node.items()
    if isinstance(node, _Pairs):
        return node
    if isinstance(node, list):
        return enumerate(node)
    return None


def _flatten(data, label: str) -> tuple[dict, list[str]]:
    """({"a.b": valore}, chiavi ripetute). Una chiave `a.b` e una `b` dentro `a` sono la stessa.
    Visita con pila e tetto di nodi: gli alias YAML non si espandono all'infinito."""
    flat: dict = {}
    repeated: list[str] = []
    stack = [("", 0, data)]
    nodes = 0
    while stack:
        path, depth, node = stack.pop()
        children = _children(node)
        if children is None:
            if path in flat:
                repeated.append(path)
            flat[path] = node
            continue
        found: dict = {}
        for key, value in children:
            nodes += 1
            if nodes > options.MAX_NODES:
                raise AvtError("INPUT_TOO_LARGE", f"{label} supera {options.MAX_NODES} nodi",
                               status="fail")
            name = key if isinstance(key, str) else clip(key)
            name = f"{path}.{name}" if depth else name
            if depth >= MAX_DEPTH or len(name) > MAX_KEY_CHARS:
                raise AvtError("INPUT_INVALID", f"{label}: chiavi troppo annidate o troppo lunghe "
                               f"({clip(name)})", status="fail")
            if name in found:
                repeated.append(name)
            found[name] = value
        stack.extend((name, depth + 1, value) for name, value in reversed(found.items()))
    return flat, repeated


def _locale(text) -> str:
    return text.replace("_", "-").casefold() if isinstance(text, str) else ""


def _without_locale(data, rel: str):
    """Il contenuto sotto la lingua (`it:` in `it.yml`, `devise.it.yml` o `it/x.yml`), se e
    l'unica chiave della radice."""
    children = _children(data)
    if isinstance(data, list) and not isinstance(data, _Pairs) or len(children) != 1:
        return data
    (key, value), = children
    path = PurePosixPath(rel)
    names = {_locale(path.stem), _locale(path.stem.rpartition(".")[2]), _locale(path.parent.name)}
    return value if _locale(key) in names and isinstance(value, (dict, _Pairs)) else data


def load(root: Path, arg: str) -> tuple[Path, dict, list[Detail]]:
    """(percorso, messaggi `{"a.b": valore}`, rilievi sulle chiavi ripetute) di un file."""
    suffix = PurePosixPath(arg.replace("\\", "/")).suffix.lower()
    if suffix not in (".json", ".yaml", ".yml"):
        raise AvtError("FORMAT_UNSUPPORTED", f"Formato non gestito, solo JSON e YAML: {clip(arg)}",
                       status="not_run")
    # i byte che non sono UTF-8 diventano surrogati U+DC80-U+DCFF: UTF-8 valido non ne produce
    path, text = inputs.read_text(root, arg, label=_LABEL, missing_code="INPUT_NOT_FOUND",
                                  errors="surrogateescape")
    broken = re.search("[\udc80-\udcff]", text)
    if broken:
        line = text.count("\n", 0, broken.start()) + 1
        raise AvtError("ENCODING_INVALID", f"{clip(arg)} non e UTF-8 (riga {line})", status="fail")
    rel = rel_posix(inputs.locate(root, arg, label=_LABEL)[0], path)
    lines: list[tuple[str, int]] = []
    if suffix == ".json":
        try:
            data = json.loads(text, object_pairs_hook=_Pairs)
        except (ValueError, RecursionError) as exc:
            raise AvtError("INPUT_INVALID", f"{clip(arg)}: JSON non valido ({clip(str(exc))})",
                           status="fail") from exc
    else:
        data, lines = parse_yaml(text, clip(arg))
    if not isinstance(data, (dict, _Pairs)):
        raise AvtError("INPUT_INVALID", f"{clip(arg)}: la radice deve essere una mappa",
                       status="fail")
    flat, repeated = _flatten(_without_locale(data, rel), clip(arg))
    details = [Detail("KEY_DUPLICATE", "error", f"Chiave ripetuta: {clip(key)}",
                      f"{clip(rel)}:{line}") for key, line in lines]
    details += [Detail("KEY_DUPLICATE", "error", "Chiave ripetuta: vale solo un valore",
                       f"{clip(rel)}: {clip(key)}") for key in repeated]
    return path, flat, details


# ---------------------------------------------------------------- messaggi ICU

_SIMPLE = {"number", "date", "time"}
_ICU4J = {"spellout", "ordinal", "duration"}  # validi in ICU4J, rifiutati da FormatJS
_PLURAL = {"plural", "selectordinal"}
_CATEGORIES = {"zero", "one", "two", "few", "many", "other"}
_SPECIAL = re.compile(r"['{}]")
_ARGUMENT = re.compile(r"\{\s*(\w+)\s*(?:\}|,\s*(\w+)\s*([,}]))")
_OFFSET = re.compile(r"\s*offset:\s*-?[0-9]+(?=[\s=])")
_SELECTOR = re.compile(r"\s*(?:(\})|(=-?[0-9]+|\w+)\s*\{)")
_TYPED = re.compile(r"(?<!\{)\{\s*\w+\s*,\s*(?:plural|selectordinal|select|number|date|time"
                    r"|spellout|ordinal|duration)\s*[,}]")


class _Open:
    """Un `plural` o `select` aperto. `always`: nomi presenti in ogni ramo chiuso finora;
    `fallback`: nomi del ramo `other`; `outer`: i nomi del testo che lo contiene."""

    def __init__(self, name: str, kind: str, outer: tuple[set[str], set[str]]) -> None:
        self.name, self.kind, self.outer = name, kind, outer
        self.cases: set[str] = set()
        self.case = ""
        self.always: set[str] | None = None
        self.fallback: set[str] = set()


def _union(first: set[str], second: set[str]) -> set[str]:
    """Unione che riusa l'insieme piu grande: cosi i messaggi annidati costano in modo lineare."""
    small, large = sorted((first, second), key=len)
    large |= small
    return large


class _Icu:
    """Un messaggio letto: tipi di ogni argomento, casi di ogni `select`, argomenti senza `other`.
    `always` sono i nomi presenti in ogni ramo, `fallback` quelli che restano con tutti `other`."""

    def __init__(self, text: str) -> None:
        self.kinds: dict[str, set[str]] = {}  # vuoto per un argomento senza tipo
        self.cases: dict[str, set[str]] = {}
        self.without_other: list[str] = []
        self.doubts: list[str] = []  # parti che le librerie leggono in modi diversi
        self.always: set[str] = set()
        self.fallback: set[str] = set()
        self._read(text)

    def _read(self, text: str) -> None:
        stack: list[_Open] = []
        pos = 0
        while True:
            found = _SPECIAL.search(text, pos)
            if not found:
                if stack:
                    raise IcuError(f"manca la graffa che chiude {clip(stack[-1].name)}")
                return
            pos = found.start()
            if found[0] == "'":
                pos = _after_apostrophe(text, pos, bool(stack) and stack[-1].kind in _PLURAL)
                continue
            if found[0] == "{":
                pos, opened = self._argument(text, pos)
                if not opened:
                    continue
                stack.append(opened)
            elif stack:
                pos += 1
                self._end_case(stack[-1])
            else:  # testo per ICU4J e FormatJS, ma di solito e un errore
                pos += 1
                self.doubts = ["graffa chiusa di troppo"]
                continue
            pos = self._selector(text, pos, stack)

    def _end_case(self, opened: _Open) -> None:
        opened.always = self.always if opened.always is None else opened.always & self.always
        if opened.case == "other":
            opened.fallback = self.fallback

    def _argument(self, text: str, pos: int):
        head = _ARGUMENT.match(text, pos)
        if not head:
            raise IcuError("argomento non valido dopo una graffa aperta")
        name, kind, end = head.groups()
        self.always.add(name)
        self.fallback.add(name)
        kinds = self.kinds.setdefault(name, set())
        if kind is None:
            return head.end(), None
        kinds.add(kind)
        if kind in _ICU4J:
            self.doubts = [f"tipo {kind}: valido in ICU4J, rifiutato da FormatJS"]
        if kind in _SIMPLE or kind in _ICU4J:
            return (head.end() if end == "}" else _after_style(text, head.end())), None
        if kind not in _PLURAL and kind != "select":
            raise IcuError(f"tipo di argomento sconosciuto: {clip(kind)}")
        if end == "}":
            raise IcuError(f"{kind} senza casi")
        offset = _OFFSET.match(text, head.end()) if kind in _PLURAL else None
        opened = _Open(name, kind, (self.always, self.fallback))
        return offset.end() if offset else head.end(), opened

    def _selector(self, text: str, pos: int, stack: list[_Open]) -> int:
        """Legge il caso successivo, o la chiusura, dell'argomento in cima alla pila."""
        opened = stack[-1]
        name, kind, cases = opened.name, opened.kind, opened.cases
        found = _SELECTOR.match(text, pos)
        if not found:
            raise IcuError(f"caso non valido in {clip(name)} ({kind})")
        case = found[2]
        if case is None:
            if not cases:
                raise IcuError(f"{kind} senza casi")
            if "other" not in cases:
                self.without_other.append(name)
            if kind == "select":
                self.cases.setdefault(name, set()).update(cases)
            stack.pop()
            self.always = _union(opened.outer[0], opened.always)
            self.fallback = _union(opened.outer[1], opened.fallback)
            return found.end()
        if case in cases:
            raise IcuError(f"caso ripetuto in {clip(name)}: {clip(case)}")
        if case[0] == "=" if kind == "select" else case[0] != "=" and case not in _CATEGORIES:
            raise IcuError(f"caso non ammesso in {clip(name)} ({kind}): {clip(case)}")
        cases.add(case)
        opened.case = case
        self.always, self.fallback = set(), set()
        return found.end()


def _after_apostrophe(text: str, pos: int, plural: bool) -> int:
    """Posizione dopo l'apostrofo in `pos`: `''` e un apostrofo, `'{` apre un testo letterale fino
    all'apostrofo successivo (o alla fine), gli altri sono caratteri normali."""
    following = text[pos + 1:pos + 2]
    if following == "'":
        return pos + 2
    if not following or following not in ("{}#" if plural else "{}"):
        return pos + 1
    pos += 2
    while True:
        end = text.find("'", pos)
        if end < 0:
            return len(text)
        if text[end + 1:end + 2] != "'":
            return end + 1
        pos = end + 2


def _after_style(text: str, pos: int) -> int:
    """Posizione dopo lo stile di un argomento semplice (`, ::yyyy}`), con le graffe bilanciate.
    Qui ogni apostrofo apre un testo letterale."""
    start, depth = pos, 1
    while depth:
        found = _SPECIAL.search(text, pos)
        if not found:
            raise IcuError("manca la graffa che chiude uno stile")
        pos = found.end()
        if found[0] == "'":
            pos = text.find("'", pos) + 1
            if not pos:
                raise IcuError("apostrofo non chiuso in uno stile")
        else:
            depth += 1 if found[0] == "{" else -1
    if not text[start:pos - 1].strip():
        raise IcuError("stile vuoto")
    return pos


def parse_icu(text: str) -> set[str]:
    """I nomi degli argomenti di un messaggio ICU, anche annidati; `IcuError` se non e valido."""
    return set(_Icu(text).kinds)


# ---------------------------------------------------------------- segnaposto semplici

_BRACES = re.compile(r"\{\{([^{}]*)\}\}|([$%]?)\{([^{}]*)\}")
_NAME = re.compile(r"[\w.$@\[\]-]+")
# dopo una cifra e una percentuale (`20%`), salvo che una lettera la segua subito
_PERCENT = re.compile(
    r"%%|(?<![\w%])%[A-Za-z_]\w+%(?!\w)|(?P<unread>(?<=[0-9])%[A-Za-z])|(?<=[0-9])%"
    r"|%\((?P<name>[^()%]*)\)[-+0#]{0,5}[0-9]{0,9}(?:\.[0-9]{1,9})?(?P<kind>[A-Za-z])"
    r"|%(?:(?P<pos>[0-9]{1,9})\$)?[-+0#]{0,5}(?:[0-9]{1,9}|\*)?(?:\.[0-9]{1,9})?"
    r"(?:hh|ll|[hlLqjzt])?(?:(?P<conv>[sdiuf@])|(?P<other>[A-Za-z]))")
_HIDDEN = re.compile(r"'\{(?!\{)")          # senza ICU: segnaposto tra apostrofi o testo?
_ELISION = re.compile(r"\w'\{")            # con ICU: `dell'{x}`, quasi sempre un errore


class _Message:
    """I segnaposto di un messaggio: con le graffe (`braces`) e con la percentuale (`percent`,
    `None` se non si leggono)."""

    def __init__(self, text: str, icu: bool) -> None:
        self.braces: set[str] = set()
        self.percent: set[str] | None = set()
        self.icu: _Icu | None = None
        self.error = ""              # ICU non valido
        self.doubts: list[str] = []  # perche il messaggio non e controllato
        self.elision = icu and bool(_ELISION.search(text))
        self.unnumbered = 0          # `%s` senza numero
        if icu:
            try:
                self.icu = _Icu(text)
                self.braces = {f"{{{name}}}" for name in self.icu.kinds}
                self.doubts += self.icu.doubts
            except IcuError as exc:
                self.error = str(exc)
            if self.elision:
                self.doubts.append("apostrofo davanti a una graffa: ICU rende testo il segnaposto")
            if "'<" in text:
                self.doubts.append("apostrofo davanti a <: FormatJS rende testo cio che segue")
        else:
            self._braces(text)
            if _HIDDEN.search(text):
                self.doubts.append("apostrofo davanti a una graffa: se il progetto usa ICU il "
                                   "segnaposto diventa testo, ripeti con --icu")
        self._percent(text)

    def _braces(self, text: str) -> None:
        end = unnamed = 0
        unread = False
        for found in _BRACES.finditer(text):
            unread = unread or _has_brace(text, end, found.start())
            end = found.end()
            double, prefix, single = found.groups()
            if double is not None:
                name, form = double.partition(",")[0].strip().removeprefix("-").strip(), "{{%s}}"
            else:
                name, form = re.split("[!:]", single, maxsplit=1)[0].strip(), prefix + "{%s}"
                if not name and not prefix:  # `{} {}` di Python vale `{0} {1}`
                    name, unnamed = str(unnamed), unnamed + 1
            if _NAME.fullmatch(name):
                self.braces.add(form.replace("%s", name))
            else:
                unread = True
        if unread or _has_brace(text, end, len(text)):
            self.doubts.append("graffe non riconosciute")

    def _percent(self, text: str) -> None:
        tokens = set()
        for found in _PERCENT.finditer(text):
            if found["unread"] or found["other"]:
                self.percent = None
                self.doubts.append("percentuale seguita da una lettera non riconosciuta")
                return
            if found["conv"]:
                self.unnumbered += found["pos"] is None
                tokens.add(f"%{found['pos'] or self.unnumbered}${found['conv']}")
            elif found["kind"]:
                tokens.add(f"%({found['name']}){found['kind']}")
            elif len(found[0]) > 2:
                tokens.add(found[0])
        self.percent = tokens


def _has_brace(text: str, start: int, end: int) -> bool:
    return text.find("{", start, end) >= 0 or text.find("}", start, end) >= 0


def _some(tokens) -> str:
    tokens = list(tokens)
    return clip(", ".join(clip(t, 60) for t in tokens[:10]) + (", …" if len(tokens) > 10 else ""))


def _placeholders(base: _Message, other: _Message, key: str, plural: bool) -> list[Detail]:
    """Differenze tra i segnaposto. `plural`: `other` e una forma come `one`, che si confronta con
    la forma `other` della base e puo non ripetere il numero."""
    def add(message: str, severity: str = "error") -> None:
        details.append(Detail("PLACEHOLDER_MISMATCH", severity, message, clip(key)))

    details: list[Detail] = []
    first, second = base.braces, other.braces
    if base.percent is not None and other.percent is not None:
        first, second = first | base.percent, second | other.percent
    extra, missing = sorted(second - first), sorted(first - second)
    if extra or missing:
        parts = [f"che la base non ha: {_some(extra)}"] if extra else []
        parts += [f"mancanti: {_some(missing)}"] if missing else []
        hint = ""
        if missing and other.elision:
            hint = ". Un apostrofo davanti a `{` rende testo il segnaposto: si raddoppia"
        elif extra and missing and other.unnumbered > 1:
            hint = ". Se cambia l'ordine si scrive la posizione: %2$s"
        add(f"Segnaposto {'; '.join(parts)}{hint}", "warning" if plural and not extra else "error")
    if base.icu and other.icu:
        _icu_losses(base.icu, other.icu, add)
    return details


def _icu_losses(base: _Icu, other: _Icu, add) -> None:
    """Differenze che i nomi da soli non mostrano: casi di `select`, tipi, rami incompleti."""
    for name in sorted(base.cases.keys() & other.cases.keys()):
        unknown = sorted(other.cases[name] - base.cases[name] - {"other"})
        if unknown:
            add(f"Casi di select che la base non ha in {clip(name)}: {_some(unknown)}")
    changed = [name for name, kinds in base.kinds.items() if name in other.kinds
               and (kinds or other.kinds[name]) and kinds.isdisjoint(other.kinds[name])]
    if changed:
        add(f"Cambia il tipo dell'argomento (plurale o formato perso?): {_some(changed)}", "warning")
    lost = sorted((base.always & other.kinds.keys()) - other.fallback)
    if lost and not other.without_other:
        add(f"Nella base c'e in ogni ramo, qui manca dal ramo other: {_some(lost)}", "warning")


# ---------------------------------------------------------------- confronto

def uses_icu(messages: dict) -> bool:
    """Vero se almeno un messaggio ha un argomento ICU con tipo."""
    return any(isinstance(text, str) and _TYPED.search(text) for text in messages.values())


def inspect(messages: dict, icu: bool) -> list[Detail]:
    """Rilievi su un file da solo: valori non testuali, messaggi ICU non validi o senza `other`,
    messaggi non controllabili."""
    details = []
    for key, text in messages.items():
        if not isinstance(text, str):
            details.append(Detail("VALUE_NOT_TEXT", "warning",
                                  f"Valore non testuale: {clip(text)}", clip(key)))
            continue
        message = _Message(text, icu)
        if message.error:
            details.append(Detail("ICU_INVALID", "error",
                                  f"Messaggio ICU non valido: {message.error}", clip(key)))
        elif message.icu and message.icu.without_other:
            details.append(Detail("PLURAL_FORM_MISSING", "error", "Manca il caso `other` in "
                                  + _some(message.icu.without_other), clip(key)))
        if message.doubts:
            details.append(Detail("MESSAGE_NOT_CHECKED", "warning", "Da controllare a mano: "
                                  + "; ".join(message.doubts), clip(key)))
    return details


def _plural_key(key: str, base: dict) -> str | None:
    """`f_other` per `f_one`, `f_few`... (o `f.other` per `f.one`) se la base ha quella chiave."""
    cut = max(key.rfind("_"), key.rfind(".")) + 1
    if cut and key[cut:] in _CATEGORIES and key[:cut] + "other" in base:
        return key[:cut] + "other"
    return None


def compare(base: dict, other: dict, icu: bool | None = None) -> list[Detail]:
    """Rilievi su `other` rispetto a `base` (messaggi `{"a.b": valore}`), con la chiave in `where`.
    `icu=None`: si decide dai due file. I difetti della sola base li dice `inspect(base)`."""
    if icu is None:
        icu = uses_icu(base) or uses_icu(other)
    details = []
    present = {_plural_key(key, base) for key in other}  # gruppi di plurali con almeno una forma

    for key, text in base.items():
        value = other.get(key)
        if key in other and not (isinstance(value, str) and not value.strip()
                                 and isinstance(text, str) and text.strip()):
            continue
        group = _plural_key(key, base)
        if key in other or group is None or (key == group and group not in present):
            details.append(Detail("KEY_MISSING", "error", "Traduzione vuota" if key in other
                                  else "Chiave senza traduzione", clip(key)))
        elif key == group:
            details.append(Detail("PLURAL_FORM_MISSING", "error",
                                  "Manca la forma plurale `other`, obbligatoria", clip(key)))
        elif group in present:
            details.append(Detail("KEY_MISSING", "warning", "Forma plurale assente: corretto solo "
                                  "se la lingua non la usa (CLDR)", clip(key)))

    for detail in inspect(other, icu):
        if detail.code != "VALUE_NOT_TEXT":
            details.append(detail)
    for key, value in other.items():
        group = _plural_key(key, base)
        if key not in base and group is None:
            details.append(Detail("KEY_EXTRA", "warning", "Chiave che la base non ha", clip(key)))
            continue
        plural = group is not None and key != group
        source = base[group if plural else key]
        if not isinstance(source, str):
            continue
        if not isinstance(value, str):
            details.append(Detail("VALUE_NOT_TEXT", "error",
                                  f"La base ha un testo, qui c'e {clip(value)}", clip(key)))
        elif value.strip():
            first, second = _Message(source, icu), _Message(value, icu)
            if not first.error and not second.error:
                details.extend(_placeholders(first, second, key, plural))
    return details


def check(root: Path, base: str, others: list[str], icu: bool) -> tuple[str, dict, list[Detail]]:
    """(stato, chiavi extra, rilievi) del confronto di ogni file di `others` con `base`."""
    root = Path(root)
    base_path, base_messages, repeated = load(root, base)
    if not base_messages:
        raise AvtError("INPUT_INVALID", f"{clip(base)}: nessuna chiave", status="fail")
    details = CappedDetails()
    failed = False
    unchecked = 0

    def add(name: str, found: list[Detail]) -> None:
        nonlocal failed, unchecked
        for detail in found:
            failed = failed or detail.severity == "error"
            unchecked += detail.code == "MESSAGE_NOT_CHECKED"
            if name:
                detail.where = f"{name}: {detail.where}"
            details.add(detail)

    loaded, not_read, seen = [], 0, set()
    pending = [("", repeated)]
    for arg in others:
        try:
            path, messages, repeated = load(root, arg)
        except AvtError as exc:
            if exc.status == "not_run":
                not_read += 1
            details.add(Detail(exc.code, "warning" if exc.status == "not_run" else "error",
                               exc.message, clip(arg)))
            failed = failed or exc.status != "not_run"
            continue
        if path == base_path or path in seen:
            raise AvtError("ARGS_INVALID", f"File indicato due volte: {clip(arg)}")
        seen.add(path)
        loaded.append((clip(rel_posix(inputs.locate(root, arg, label=_LABEL)[0], path)), messages))
        pending.append(("", repeated))
    icu = icu or uses_icu(base_messages) or any(uses_icu(m) for _, m in loaded)
    for name, found in pending:
        add(name, found)
    base_name = clip(rel_posix(inputs.locate(root, base, label=_LABEL)[0], base_path))
    add(base_name, inspect(base_messages, icu))
    for name, messages in loaded:
        add(name, compare(base_messages, messages, icu))
    status = "fail" if failed else "not_run" if unchecked or not_read else "pass"
    return status, {"icu": icu, "keys": len(base_messages), "unchecked": unchecked,
                    "files": [{"file": name, "keys": len(m)} for name, m in loaded]}, details.result()
