"""Piano degli eventi di prodotto, ed eventi registrati confrontati con il piano (piano 2F, S8).

Piano, in YAML:

    envelope:                      # facoltativo: ciò che parte con ogni evento, fuori da `properties`
      - {name: id_anonimo, type: string, required: true, personal: true, purpose: "...", consent: statistiche}
    events:
      - name: ordine_completato
        when: risposta positiva del server, una volta per ordine
        question: quanti carrelli diventano ordini?
        properties:
          - {name: valore, type: number, required: true, personal: false}

Ogni proprietà dice se è un dato personale: `personal` non ha un valore predefinito, perché un'omissione passerebbe per
un no. Un dato personale ha la finalità e il consenso sotto cui parte. Un nome come `email` o `id_cliente` con
`personal: false` è un errore, a meno di un motivo scritto in `not_personal_because`: allora resta un avviso. Se il
consenso sia stato dato davvero, prima dell'invio, non si vede da qui: lo prova un test dell'applicazione.

Eventi registrati, in JSONL: un oggetto per riga con `event`, `properties`, `timestamp` facoltativo e i campi di
`envelope`. Tutto ciò che parte e non è nel piano è un errore. Si cercano dati personali anche nei numeri e nei testi
codificati (`%2540`), e anche se inventati: `mario@example.com` nella prova è un indirizzo vero in produzione. I valori
non si mostrano mai, e neppure i nomi che arrivano dagli eventi se non hanno l'aspetto di un nome."""

import ipaddress
import json
import re
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

from avt import inputs, piiscan, slo, tabular
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_EVENTS = 1000
MAX_PROPERTIES = 200
MAX_VALUES = 500
_MAX_NAMES = 20  # nomi elencati in un avviso
_MAX_DECODE = 5  # quante volte si decodifica un testo con `%..`
_TEXT_KEYS = ("purpose", "consent", "not_personal_because", "description")
_PROPERTY_KEYS = {"name", "type", "required", "personal", "values", *_TEXT_KEYS}
_EVENT_KEYS = {"name", "when", "question", "properties", "requirement", "description"}
_RESERVED = {"event", "properties", "timestamp"}
_NAME = re.compile(r"[$_]{0,2}[A-Za-z][A-Za-z0-9_ .:$-]{0,63}")
_SEPARATORS = re.compile(r"[_ .:$-]+")
_KINDS = {**piiscan.KINDS, "ip": "indirizzo IP"}
_IP = re.compile(r"[0-9A-Fa-f:.]{2,45}")
_FIGURES = re.compile(r"[0-9]+|[0-9]{1,3}(?:\.[0-9]{1,3}){3}")
_PARAMETERS = re.compile(r"[?#][^\s?#&=]{1,100}=")
# risposte che non dicono nulla, senza maiuscole e punteggiatura
_FILLERS = {"da definire", "da decidere", "da fare", "da completare", "nessuno", "nessuna", "niente", "no", "non so", "tbd", "todo",
            "none", "n a"}

# Parole intere che in un nome dicono un dato personale. Mancano quelle troppo comuni: `nome` è anche di un prodotto.
_BIRTH = frozenset("nascita birth birthday birthdate dob".split())
_DIRECT = _BIRTH | set(
    "email mail telefono cellulare phone telephone tel ip ipv4 ipv6 ipaddress cognome surname lastname firstname fullname username "
    "nickname indirizzo address iban ssn passaporto passport matricola targa imei latitudine longitudine latitude longitude lat lon lng "
    "gps uid userid deviceid ga gid fbp gclid fbclid".split())
_PAIRS = [set(pair.split()) for pair in ("codice fiscale", "tax code", "tax id", "first name", "last name", "full name", "nome completo",
                                         "numero carta", "card number")]
# il nome intero, non una parte: `indirizzo_pagina_ip` resta personale
_NOT_OF_A_PERSON = [set(pair.split()) for pair in ("indirizzo pagina", "indirizzo sito", "page address", "ip version", "ip versione")]
# `id_utente`, `customerName`: una di queste con una di quelle
_WHO = set("user utente customer cliente client visitor visitatore anonymous anonimo distinct device dispositivo session sessione account "
           "member persona person paziente patient dipendente employee".split())
_WHICH = set("id uid uuid guid hash codice numero nome name".split())
_SECRET = set("password passwd pwd passphrase passcode secret segreto credenziali credentials jwt".split())
_SECRET_PAIRS = [pair.split() for pair in (
    "access token", "refresh token", "auth token", "session token", "bearer token", "reset token", "api key", "private key",
    "secret key", "chiave privata", "chiave api")]


def _timestamp(value) -> bool:
    found = tabular.moment(value) if isinstance(value, str) else None  # come `data-contract.py`, su ogni versione di Python
    return found is not None and found[0] == "aware"


_TYPES = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "timestamp": _timestamp,
}


def _same(name: str) -> str:
    """Il nome senza maiuscole e separatori: `Ordine Completato` e `ordine_completato` sono lo stesso evento."""
    return _SEPARATORS.sub("", name).casefold()


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _answer(value) -> bool:
    """Un testo che dice qualcosa: non `?`, `x` o «da definire»."""
    plain = re.sub(r"[\W_]+", " ", value).strip().casefold() if isinstance(value, str) else ""
    return len(plain) > 1 and plain not in _FILLERS


def _words(name: str) -> set[str]:
    pieces = [piece for piece in _SEPARATORS.split(name) if piece]
    words = {piece.casefold() for piece in pieces}
    for piece in pieces:
        words |= {word.casefold() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", piece)}
    return words


def _hides(name: str) -> bool:
    """Vero se il nome di un testo libero dice un segreto, anche scritto attaccato (`apikey`). È un elenco chiuso: un nome che
    non c'è si riconosce solo dal valore. `token` da solo lo è, `tipo_token` no."""
    words, whole = _words(name), _same(name)
    return (whole == "token" or "password" in whole or {"id", "token"} == words - {whole} or bool(words & _SECRET)
            or any(set(pair) <= words or "".join(pair) in whole for pair in _SECRET_PAIRS))


def _tells(name: str, kind: str) -> bool:
    """Vero se il nome di una proprietà di questo tipo dice un dato personale. `email_inviata: boolean` è onesta."""
    words = _words(name)
    if any(words == pair for pair in _NOT_OF_A_PERSON):
        return False
    if kind == "timestamp":
        return bool(words & _BIRTH)
    return kind in ("string", "integer", "number") and bool(
        words & _DIRECT or words & _WHO and words & _WHICH or any(pair <= words for pair in _PAIRS))


# ---------------------------------------------------------------- il piano

class _Plan:
    def __init__(self, details: CappedDetails) -> None:
        self.details = details
        self.errors = 0
        self.events: dict[str, dict[str, dict]] = {}
        self.envelope: dict[str, dict] = {}

    def error(self, where: str, message: str) -> None:
        self.errors += 1
        self.details.add(Detail("EVENT_INVALID", "error", message, where))

    def name(self, item: dict, where: str, seen: set[str]) -> str | None:
        name = item.get("name")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            self.error(where, "name: una lettera, anche dopo $ o _, poi al massimo 63 tra lettere senza accento, cifre, spazio e _.:$-")
            return None
        if _same(name) in seen:
            self.error(where, f"{name}: nome ripetuto, a meno di maiuscole e separatori")
            return None
        seen.add(_same(name))
        return name

    def unknown(self, item: dict, allowed: set[str], where: str) -> None:
        extra = [clip(redact(key) if isinstance(key, str) else key, 40) for key in item if key not in allowed]
        if extra:
            self.error(where, f"chiavi non previste: {clip(', '.join(extra))}")

    def properties(self, items, where: str) -> dict[str, dict]:
        if not isinstance(items, list) or len(items) > MAX_PROPERTIES:
            self.error(where, f"properties: serve un elenco, anche vuoto, di al massimo {MAX_PROPERTIES} voci")
            return {}
        out: dict[str, dict] = {}
        seen: set[str] = set()
        for number, item in enumerate(items, 1):
            here = f"{where}[{number}]"
            if not isinstance(item, dict):
                self.error(here, "una proprietà è una mappa con name, type, required e personal")
                continue
            name = self.name(item, here, seen)
            self.unknown(item, _PROPERTY_KEYS, here)
            self.property(item, name, f"{where}.{name}" if name else here)
            if name:
                out[name] = dict(item)  # una copia: con &ancora e *ancora YAML dà lo stesso oggetto a due eventi
        return out

    def property(self, item: dict, name: str | None, where: str) -> None:
        kind = item.get("type")
        if not isinstance(kind, str) or kind not in _TYPES:
            self.error(where, f"type: uno tra {', '.join(_TYPES)}; oggetti ed elenchi si dividono in più proprietà")
        for key in ("required", "personal"):
            if not isinstance(item.get(key), bool):
                self.error(where, f"{key}: scrivi true o false, non ha un valore predefinito")
        for key in _TEXT_KEYS:
            if key in item and not (_text if key == "description" else _answer)(item[key]):
                self.error(where, f"{key}: vuoto, o un segnaposto al posto della risposta")
        if name and kind == "string" and "values" not in item and _hides(name):
            self.error(where, "il nome dice un segreto: non va in un evento, nemmeno con un consenso. Togli la proprietà; se è un "
                       "esito, elencalo in values o usa boolean")
        if item.get("personal") is True:
            missing = [key for key in ("purpose", "consent") if key not in item]
            if missing:
                self.error(where, f"dato personale senza {' e '.join(missing)}: togli la proprietà, o scrivi a che cosa serve e "
                           "sotto quale consenso parte")
        elif {"purpose", "consent"} & set(item):
            self.error(where, "purpose e consent valgono solo con personal: true")
        if "not_personal_because" in item:
            if item.get("personal") is not False:
                self.error(where, "not_personal_because vale solo con personal: false")
            else:
                self.details.add(Detail("NOT_PERSONAL_CLAIMED", "warning", "dichiarata non personale con un motivo scritto in "
                                        "not_personal_because: chi approva il piano lo rilegge", where))
        elif item.get("personal") is False and "values" not in item and name and _tells(name, kind):  # un elenco chiuso basta
            self.error(where, "il nome dice un dato personale: togli la proprietà, scrivi personal: true con purpose e consent, o "
                       "spiega in not_personal_because perché non lo è")
        if "values" in item:
            values = item["values"]
            if (item.get("type") != "string" or not isinstance(values, list) or not 0 < len(values) <= MAX_VALUES
                    or not all(_text(value) for value in values)):
                self.error(where, f"values: solo per type string, da 1 a {MAX_VALUES} testi tra virgolette (YAML legge no come falso)")

    def read(self, data: dict) -> None:
        self.unknown(data, {"events", "envelope"}, "piano")
        items = data.get("events")
        if not isinstance(items, list) or not 0 < len(items) <= MAX_EVENTS:
            self.error("piano", f"events: serve un elenco da 1 a {MAX_EVENTS} eventi")
            return
        self.envelope = self.properties(data.get("envelope", []), "envelope")
        for name in _RESERVED & set(self.envelope):
            self.error("envelope", f"{name}: nome riservato")
        seen: set[str] = set()
        for number, item in enumerate(items, 1):
            where = f"events[{number}]"
            if not isinstance(item, dict):
                self.error(where, "un evento è una mappa con name, when, question e properties")
                continue
            name = self.name(item, where, seen)
            where = name or where
            self.unknown(item, _EVENT_KEYS, where)
            if not _answer(item.get("when")):
                self.error(where, "when: il momento esatto in cui l'evento parte, e quante volte")
            if not _answer(item.get("question")):
                self.error(where, "question: la domanda a cui risponde. Senza una domanda l'evento non serve")
            properties = self.properties(item.get("properties"), where)
            if name:
                self.events[name] = properties


# ---------------------------------------------------------------- gli eventi registrati

def _refuse(value: str):
    raise ValueError(value)


def _personal(text: str) -> set[str]:
    """I tipi di dato personale di un testo. Un indirizzo IP conta se è tutto il testo: dentro una frase può essere altro."""
    text = text.strip()
    if text.isdigit() and len(text) == 12 and text.startswith("39"):
        text = "+" + text  # un cellulare con il prefisso, scritto come numero
    kinds = {kind for _, _, kind in piiscan.find(text, reserved=True)}
    if _IP.fullmatch(text):
        try:
            ipaddress.ip_address(text)
            kinds.add("ip")
        except ValueError:
            pass
    return kinds


def _forms(text: str) -> list[str]:
    """Il testo e ciò che diventa togliendo `%..` una volta dopo l'altra, al massimo `_MAX_DECODE` più una."""
    forms = [text]
    while len(forms) <= _MAX_DECODE + 1 and (plain := unquote(forms[-1])) != forms[-1]:
        forms.append(plain)
    return forms


def _shown(name) -> str:
    """Un nome che arriva dagli eventi, solo se ha l'aspetto di un nome: può contenere qualunque cosa."""
    plain = isinstance(name, str) and _NAME.fullmatch(name) and not _personal(name) and redact(name) == name
    return name if plain else "(nome non mostrato)"


def _secrets(texts: list[str]) -> list[bool]:
    """Quali testi somigliano a un segreto. `redact` costa quasi lo stesso su un testo corto o lungo: si chiama su tutti
    insieme, separati da più righe vuote di quante ne attraversi una sua regola."""
    gap = "\n" * 4
    texts = [text.replace("\n", " ") for text in texts]
    clean = redact(gap.join(texts)).split(gap)
    if len(clean) == len(texts):
        return [a != b for a, b in zip(texts, clean)]
    if len(texts) == 1:
        return [True]
    half = len(texts) // 2  # una chiave privata o un tag aperto coprono anche i testi che seguono
    return _secrets(texts[:half]) + _secrets(texts[half:])


def _values(item) -> Iterator[str]:
    """I testi e i numeri interi di un valore, anche annidati: i nomi delle chiavi sono testi come gli altri."""
    pending = [item]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            yield value
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and value == value // 1:
            yield str(int(value))
        elif isinstance(value, dict):
            pending += [*value, *value.values()]
        elif isinstance(value, list):
            pending += value


class _Events:
    """I problemi si contano per evento, proprietà e motivo: mille righe con lo stesso errore sono un rilievo."""

    def __init__(self, plan: _Plan) -> None:
        self.plan = plan
        self.texts: dict[str, dict[str, list[int]]] = {}  # testo -> proprietà -> [quante volte, prima riga]
        self.near = {_same(name): name for name in plan.events}
        self.found: dict[tuple[str, str, str, str], list[int]] = {}
        self.seen: set[str] = set()
        self.given: set[int] = set()  # proprietà del piano registrate almeno una volta, per identità
        self.total = 0

    def add(self, line: int, where: str, message: str, code: str = "EVENT_INVALID", severity: str = "error") -> None:
        entry = self.found.setdefault((code, severity, where, message), [0, line])
        entry[0] += 1

    def fields(self, line: int, where: str, given: dict, planned: dict[str, dict]) -> None:
        for name, item in planned.items():
            if name not in given and item["required"]:
                self.add(line, f"{where}.{name}", "proprietà obbligatoria: manca")
        for name, value in given.items():
            item = planned.get(name)
            here = f"{where}.{name if item else _shown(name)}"
            self.scan(line, here, value if item else {name: value}, item or {})
            if item:
                self.given.add(id(item))
            if item is None:
                self.add(line, here, "proprietà che non è nel piano")
            elif value is None or value == "" and (item["required"] or "values" in item):
                self.add(line, here, "proprietà vuota: se il valore non c'è, non va mandata")
            elif not _TYPES[item["type"]](value):
                self.add(line, here, f"valore che non è {item['type']}")
            elif "values" in item and value not in item["values"]:
                self.add(line, here, "valore fuori da values")

    def scan(self, line: int, where: str, value, item: dict) -> None:
        for text in _values(value):
            forms = _forms(text)
            kinds = set().union(*map(_personal, forms))
            if item.get("personal"):
                for kind in sorted(kinds - {"ip"}):
                    self.add(line, where, f"{_KINDS[kind]} in chiaro: è dichiarato personale, ma per misurare basta un "
                             "identificativo interno", "PII_FOUND", "warning")
            else:
                # una versione a quattro numeri o un codice di sole cifre; un'email resta un'email
                claimed = "not_personal_because" in item and _FIGURES.fullmatch(text)
                for kind in sorted(kinds):
                    if claimed:
                        self.add(line, where, f"sembra {_KINDS[kind]}, ma il piano dice che non lo è (valore non mostrato)", "PII_FOUND",
                                 "warning")
                    else:
                        self.add(line, where, f"{_KINDS[kind]} in una proprietà non dichiarata personale (valore non mostrato)",
                                 "PII_FOUND")
                if any(map(_PARAMETERS.search, forms)):
                    self.add(line, where, "indirizzo con parametri, dove finiscono email, ricerche e codici di accesso: manda il percorso "
                             "senza ciò che segue ? o #")
            if len(forms) > _MAX_DECODE + 1:
                self.add(line, where, f"testo codificato più di {_MAX_DECODE} volte: non si può controllare")
            if text not in item.get("values", ()):  # un valore scritto nel piano non è un segreto
                self.texts.setdefault(forms[-1], {}).setdefault(where, [0, line])[0] += 1

    def line(self, number: int, text: str) -> None:
        self.total += 1
        try:
            event = json.loads(text, object_pairs_hook=slo._unique, parse_constant=_refuse)
            name, properties = event["event"], event["properties"]
            if not isinstance(name, str) or not isinstance(properties, dict):
                raise TypeError
        except (ValueError, RecursionError, KeyError, TypeError):
            self.add(number, "eventi", "riga non leggibile: serve un oggetto JSON con event (testo) e properties (mappa), senza chiavi "
                     "ripetute né NaN")
            return
        self.fields(number, "envelope", {key: value for key, value in event.items() if key not in _RESERVED}, self.plan.envelope)
        if "timestamp" in event and not _timestamp(event["timestamp"]):
            self.add(number, "envelope.timestamp", "valore che non è timestamp (ISO 8601 con il fuso)")
        planned = self.plan.events.get(name)
        if planned is None:
            near = self.near.get(_same(name))
            self.add(number, _shown(name), "evento che non è nel piano" + (f": nel piano si chiama {near}" if near else ""))
            self.scan(number, _shown(name), [name, properties], {})
            return
        self.seen.add(name)
        self.fields(number, name, properties, planned)

    def absent(self) -> tuple[list[str], list[str]]:
        """(eventi, proprietà facoltative) del piano mai registrati. Di un evento mai registrato non si elencano le proprietà."""
        plans = [("envelope", self.plan.envelope), *((name, planned) for name, planned in self.plan.events.items() if name in self.seen)]
        return ([name for name in self.plan.events if name not in self.seen],
                [f"{where}.{name}" for where, planned in plans for name, item in planned.items()
                 if not item["required"] and id(item) not in self.given])

    def report(self, details: CappedDetails) -> str:
        """Scrive i rilievi; `fail` con un errore, `not_run` se c'è un testo che può essere un segreto."""
        for places, secret in zip(self.texts.values(), _secrets(list(self.texts)) if self.texts else ()):
            for where, (count, line) in places.items() if secret else ():
                key = "SECRET_SUSPECT", "warning", where, "testo che somiglia a un segreto (valore non mostrato)"
                entry = self.found.setdefault(key, [0, line])
                entry[:] = entry[0] + count, min(entry[1], line)
        for (code, severity, where, message), (count, line) in self.found.items():
            many = f"{count} eventi, il primo alla riga {line}" if count > 1 else f"riga {line}"
            details.add(Detail(code, severity, f"{message} ({many})", where))
        if any(severity == "error" for _, severity, _, _ in self.found):
            return "fail"
        return "not_run" if any(code == "SECRET_SUSPECT" for code, _, _, _ in self.found) else "pass"


def check(root: Path, plan_arg: str, events_arg: str | None) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi) del piano e, se dati, degli eventi registrati."""
    _, text = inputs.read_text(root, plan_arg, label="--plan", missing_code="INPUT_NOT_FOUND", errors="strict")
    details = CappedDetails()
    plan = _Plan(details)
    plan.read(slo.unique_map(text, "--plan"))
    personal = {text.count("\n", 0, start) + 1 for start, _, _ in piiscan.find(text)[:100]}
    for line in sorted(personal):
        details.add(Detail("PII_FOUND", "error", "dato personale scritto nel piano (valore non mostrato)", f"piano:{line}"))
    extra = {"planned": len(plan.events), "recorded": None, "seen": None}
    if plan.errors or personal or events_arg is None:
        return "fail" if plan.errors or personal else "pass", extra, details.result()

    _, text = inputs.read_text(root, events_arg, label="--events", missing_code="INPUT_NOT_FOUND", errors="strict")
    events = _Events(plan)  # i segreti si cercano nei valori letti: nel testo del file le sequenze di escape o `%3D` li nascondono
    for number, line in enumerate(text.split("\n"), 1):
        if line.strip():
            events.line(number, line)
    status = events.report(details)
    extra |= {"recorded": events.total, "seen": len(events.seen)}
    if not events.total:
        details.add(Detail("NO_SAMPLES", "warning", "Nessun evento registrato: il confronto con il piano non dimostra nulla"))
        return "not_run", extra, details.result()
    for code, label, names in zip(("EVENT_NOT_SEEN", "PROPERTY_NOT_SEEN"), ("eventi del piano mai registrati, quindi non verificati",
                                  "proprietà facoltative mai registrate, quindi non verificate"), events.absent()):
        if names:
            more = f" e altri {len(names) - _MAX_NAMES}" if len(names) > _MAX_NAMES else ""
            details.add(Detail(code, "warning", f"{len(names)} {label}: {', '.join(names[:_MAX_NAMES])}{more}"))
            status = "not_run" if status == "pass" else status
    return status, extra, details.result()
