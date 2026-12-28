"""Fughe di dati tra addestramento, validazione e prova, cercate nei file (S6 del piano 2F).

È un errore ciò che i file dimostrano: chiavi o gruppi presenti in due parti, molti più esempi in comune di quanti se ne
ripetono da soli, righe di addestramento successive all'inizio della prova, una colonna che da sola dà il risultato
senza eccezioni. È un avviso ciò che ci somiglia. Una trasformazione calcolata su tutti i dati prima della divisione
(medie, codifiche, selezione delle colonne) nei file non si vede: lo si dichiara sempre.

Costo quasi lineare: una passata per file e una in più sull'addestramento, insiemi di impronte, un tetto ai valori
distinti tenuti per colonna. Una colonna si lascia prima della fine solo quando le eccezioni già viste sono troppe
qualunque cosa contengano le altre righe. Come prova contano le ripetizioni di un valore, non la prima riga che lo porta:
una colonna proprio al limite può dare errore o avviso secondo l'ordine delle righe."""
import math
import re
import unicodedata
from array import array
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field
from hashlib import blake2b
from operator import itemgetter
from pathlib import Path

from avt import tabular
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_VALUES = 2_000_000  # valori distinti tenuti in memoria per tutte le colonne insieme
MAX_CLASSES = 20  # oltre, il risultato è un numero: niente confronto per soglie
_CHANCE = math.log(1e-6)  # sotto questa probabilità una coincidenza non è un caso
_DOUBT, _EVEN = math.log(0.05), math.log(0.5)  # sotto queste, con poche prove, lo si dice lo stesso
_ALWAYS, _NEVER = 1.0, -math.inf
_ODD = 0.01  # eccezioni ammesse perché una colonna resti sospetta
_OFTEN = 0.25  # quota di righe con un valore ripetuto perché la regola valore -> risultato sia dimostrata
_STRAIGHT = 0.999  # correlazione lineare quasi perfetta
_FIRST_LOOK, _NEXT_LOOK = 1000, 4  # quando si cerca che cosa lasciare: dopo 1000 righe, 4000…
_VARIES, _SPENT = -1, -2  # in `_Tracker.groups`: il gruppo ha più risultati; il suo unico risultato è già contato
_ONE = 1 << 32  # in `_Column.values`: quante volte, sopra; quale risultato, sotto
_SHOWN = 5
_FLOATED = re.compile(r"(-?[0-9]+)\.0+")


@dataclass
class _Seen:
    """Quante righe di una parte sono anche in un'altra, e le prime."""
    count: int = 0
    lines: list[int] = field(default_factory=list)

    def add(self, line: int) -> None:
        self.count += 1
        if len(self.lines) < _SHOWN:
            self.lines.append(line)

    def where(self) -> str:
        return f"righe {', '.join(map(str, self.lines))}{'…' if self.count > len(self.lines) else ''}"


class _Part:
    """Una parte già letta: impronte delle righe e delle chiavi, e prima data."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.rows: Counter = Counter()
        self.examples: Counter = Counter()
        self.values: dict[str, set[bytes]] = {}  # chiavi e gruppi
        self.alike: dict[str, set[bytes]] = {}  # gli stessi, senza maiuscole né spazi
        self.first: object = None
        self.count = 0


def _digest(text: str) -> bytes:
    return blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest()


def _identity(text: str) -> tuple[str, str] | None:
    """Una chiave senza differenze di forma (spazi intorno o doppi, accenti composti, `7.0`), e la stessa senza maiuscole né
    spazi; `None` se manca. Solo la prima dice che due chiavi sono uguali: ci sono id che distinguono le maiuscole."""
    text = " ".join(unicodedata.normalize("NFC", text).split())
    if not text or tabular.null_like(text):
        return None
    match = _FLOATED.fullmatch(text)
    text = match[1] if match else text
    return text, "".join(text.casefold().split())


def _way_out(column: str, tracker: "_Tracker | None", repeated: bool) -> str:
    """Che cosa fare di un valore che sta in due parti. Per un gruppo dipende da come varia il suo risultato
    nell'addestramento; una chiave che si ripete (`repeated`) dentro la stessa parte non è la chiave di un esempio."""
    if repeated:
        return (". Si ripete anche dentro la stessa parte: da sola non identifica l'esempio. Passa a --key una colonna diversa per ogni "
                "riga (se servono negozio e giorno, aggiungine una che li unisce), oppure togli --key e scrivi il motivo nel report")
    if tracker is None or column not in tracker.fixed:
        return ""
    if tracker.fixed[column]:
        return (". Nell'addestramento il risultato non cambia mai dentro lo stesso gruppo: basta riconoscerlo per indovinare. Tieni alcuni "
                "gruppi fuori dall'addestramento e metti solo quelli nella prova")
    return (". Se in produzione prevedi il futuro di questi stessi gruppi, basta la divisione per data: togli --group e scrivi il motivo nel "
            "report. Se arrivano gruppi nuovi, quelli della prova vanno tolti dall'addestramento")


def _natural(repeated: int, size: int, against: int, slack: int) -> float:
    """La quota di `size` righe che è normale ritrovare tra altre `against` della stessa origine, sapendo che `repeated` si
    ripetono tra loro. Con pochi valori possibili è quasi tutto; con esempi tutti diversi, quasi niente."""
    own = min(1.0, (repeated + 4 * math.sqrt(repeated) + slack) / size)
    return 1 - (1 - own) ** max(1.0, against / size)


def _close(wrong: int, total: int, common: float) -> bool:
    """Quasi senza eccezioni, e molto meglio di chi risponde sempre la classe più frequente."""
    return wrong <= total * _ODD and wrong <= total * (1 - common) / 10


def _ways(total: int, some: int) -> float:
    """Logaritmo del numero di modi di scegliere `some` tra `total`."""
    return math.lgamma(total + 1) - math.lgamma(some + 1) - math.lgamma(total - some + 1)


def _luck(seen: int, wrong: int, total: int, usual: float) -> float:
    """Logaritmo della probabilità che `seen` prove concordino per caso, tranne la quota `wrong` / `total`. `usual` è il
    logaritmo della probabilità che una concordi."""
    some = math.ceil(wrong * seen / total)
    return (seen - some) * usual + _ways(seen, some)


class _Column:
    """Una colonna che potrebbe dare il risultato da sola: uguale a lui, con un risultato per ogni valore, o con una soglia
    (una retta, se il risultato è un numero). `room` è quanti valori diversi può ricordare."""

    def __init__(self, name: str, index: int, room: int, numbers: bool) -> None:
        self.name, self.index, self.room = name, index, room
        self.copy, self.differs = True, 0
        self.values: dict[str, int] | None = {}  # valore -> quante volte (per _ONE) col primo risultato visto
        self.clashes: dict[str, Counter] = {}  # valore -> gli altri risultati
        self.repeated = self.evidence = 0  # righe con un valore già visto, e quante di queste sono una prova
        self.crowded = False
        self.numbers = array("d") if numbers else None  # nan se la cella non è un numero
        self.blank = 0

    @property
    def active(self) -> bool:
        return self.copy or self.values is not None or self.numbers is not None

    def add(self, text: str, code: int, target: str, target_number: float, counts: bool) -> None:
        number = None
        if self.numbers is not None:
            number = tabular.number(text)
            self.blank += number is None
            self.numbers.append(math.nan if number is None else number)
        if self.copy and text != target and (number is None or number != target_number):
            self.differs += 1
        if self.values is None:
            return
        known = self.values.get(text)
        if known is not None:
            self.repeated += 1
            self.evidence += counts
            if known % _ONE == code:
                self.values[text] = known + _ONE
            else:
                self.clashes.setdefault(text, Counter())[code] += 1
        elif len(self.values) < self.room:
            self.values[text] = _ONE + code
        else:
            self.values, self.clashes, self.crowded = None, {}, True

    def _clashing(self) -> int:
        """Righe da togliere perché ogni valore abbia un solo risultato."""
        out = 0
        for text, others in self.clashes.items():
            first = self.values[text] // _ONE
            out += first + sum(others.values()) - max(first, *others.values())
        return out

    def _split(self, results: "_Tracker") -> int | None:
        """Righe senza numero o dal lato sbagliato della soglia migliore; `None` se i risultati si mescolano. Con più di due
        risultati si chiede solo se occupano tratti separati."""
        by_code: dict[int, list[float]] = {}
        for value, code in zip(self.numbers, results.codes):
            if value == value:
                by_code.setdefault(code, []).append(value)
        if len(by_code) < 2:
            return self.blank
        if len(by_code) > 2:
            spans = sorted((min(v), max(v)) for v in by_code.values())
            return self.blank if all(one[1] < two[0] for one, two in zip(spans, spans[1:])) else None
        few, many = sorted((sorted(v) for v in by_code.values()), key=len)
        wrong = [(bisect_left(few, v) + len(many) - bisect_left(many, v),  # i pochi stanno sopra la soglia
                  len(few) - bisect_right(few, v) + bisect_right(many, v)) for v in dict.fromkeys(few)]  # o sotto
        return self.blank + min(map(min, wrong))

    def _straight(self, results: "_Tracker") -> tuple[float, float]:
        """(quanto colonna e risultato stanno su una retta, da 0 a 1; scarti quadratici dalla retta migliore, come quota di
        quelli di tutto il risultato)."""
        pairs = [(x, y / results.top) for x, y in zip(self.numbers, results.numbers) if x == x and y == y]
        if len(pairs) < 10:
            return 0.0, 0.0
        top = max(abs(x) for x, _ in pairs) or 1.0
        mean_x, mean_y = math.fsum(x / top for x, _ in pairs) / len(pairs), math.fsum(y for _, y in pairs) / len(pairs)
        pairs = [(x / top - mean_x, y - mean_y) for x, y in pairs]
        square_x, square_y = math.fsum(x * x for x, _ in pairs), math.fsum(y * y for _, y in pairs)
        spread = math.sqrt(square_x) * math.sqrt(square_y)
        found = abs(math.fsum(x * y for x, y in pairs)) / spread if spread else 0.0
        return found, square_y * (1 - found * found) / results.spread

    def look(self, results: "_Tracker") -> None:
        """Lascia ciò che non può più dare una fuga: aggiungendo righe le eccezioni non diminuiscono mai."""
        rows, common = results.rows, results.common
        if self.copy and not _close(self.differs, rows, common):
            self.copy = False
        if self.values is not None and not _close(self._clashing(), rows, common):
            self.values, self.clashes = None, {}
        if self.numbers is None:
            return
        if results.numeric:
            hopeless = self.blank > rows * _ODD or self._straight(results)[1] > 1 - _STRAIGHT ** 2
        else:
            wrong = self._split(results)
            hopeless = wrong is None or not _close(wrong, rows, common)
        if hopeless:
            self.numbers = None

    def verdict(self, results: "_Tracker") -> tuple[str, str] | None:
        """(gravità, come la colonna dà il risultato). Una coincidenza ha al più la probabilità della classe più frequente, una
        volta per ogni riga che è una prova e concorda (o cade dal lato giusto). Con poche prove non si dimostra nulla, ma una
        copia del risultato, anche con altre etichette, si dice sempre."""
        proofs, rows = results.proofs, results.rows
        seen = sum(proofs.values())
        # ogni voce: eccezioni, righe, logaritmo della probabilità che sia un caso, se basta a dimostrarlo, sotto quale
        # probabilità dirlo anche con poche prove, frase
        usual, common, found = math.log(max(proofs.values()) / seen), results.common, []
        if self.copy:
            found.append((self.differs, rows, _luck(seen, self.differs, rows, usual), True, _ALWAYS, "è uguale al risultato in"))
        if self.values is not None and self.repeated:
            wrong, often = self._clashing(), self.evidence >= seen * _OFTEN
            twin = (len(self.values) == len(results.classes) and self.repeated * 2 >= rows  # un valore per ogni risultato
                    and (self.evidence > 0 or len(results.classes) == 2))
            if twin or self.evidence >= seen * _ODD:
                found.append((wrong, self.repeated, _luck(self.evidence, wrong, self.repeated, usual), often,
                              _ALWAYS if twin else _DOUBT if often else _NEVER,
                              "ogni suo valore ripetuto corrisponde a un solo risultato in"))
        if self.numbers is not None and not results.numeric:
            wrong = self._split(results)
            if wrong is not None:
                some = math.ceil(wrong * seen / rows)
                found.append((wrong, rows, _separable_chance(proofs, seen) + 2 * _ways(seen, some), True,
                              _DOUBT if wrong else _EVEN, "una soglia sul suo valore separa i risultati in"))
        found = sorted((f for f in found if _close(f[0], f[1], common)), key=lambda f: (f[0] > 0, not f[3]))
        for wrong, total, luck, enough, _, how in found:
            if luck < _CHANCE:
                return "warning" if wrong or not enough else "error", f"{how} {total - wrong} righe su {total}"
        for wrong, total, luck, _, limit, how in found:
            if luck < limit:
                return "warning", (f"{how} {total - wrong} righe su {total}, ma le prove indipendenti sono {seen} (una riga copiata non "
                                   "conta, le righe di un gruppo con un risultato solo contano per una): troppo poche per escludere un caso")
        if results.numeric and self.numbers is not None and self.blank <= rows * _ODD:
            straight = self._straight(results)[0]
            if straight >= _STRAIGHT:
                return "warning", f"sta quasi su una retta col risultato (correlazione {straight:.5f})"
        return None


def _separable_chance(classes: Counter, rows: int) -> float:
    """Logaritmo della probabilità che un ordine a caso metta ogni classe in un blocco unico: k! · ∏ nᵢ! / n!"""
    return (math.lgamma(len(classes) + 1) + sum(math.lgamma(n + 1) for n in classes.values()) - math.lgamma(rows + 1))


@dataclass
class _Names:
    target: str
    keys: list[str]
    groups: list[str]
    time: str | None
    ignored: list[str]

    def check(self, columns: list[str]) -> None:
        roles = [self.target, *self.keys, *self.groups, *([self.time] if self.time else []), *self.ignored]
        for name, times in Counter(roles).items():
            if times > 1:
                raise AvtError("ARGS_INVALID", f"La colonna {clip(name, 60)} ha due ruoli: scegline uno")
            if name not in columns:
                raise AvtError("INPUT_INVALID", f"La colonna {clip(name, 60)} non c'è nel file di addestramento", status="fail")


class _Check:
    def __init__(self, names: _Names, columns: list[str]) -> None:
        self.names, self.columns = names, columns
        self.details = CappedDetails()
        self.done: list[_Part] = []
        self.shared: dict[str, int] = {}  # parti -> righe intere in comune
        self.alike: dict[str, int] = {}  # parti -> esempi in comune con un'altra chiave
        self.unread = Counter()  # colonna -> celle di chiave o gruppo vuote
        self.dates: set[str] = set()
        self.bad_dates = _Seen()

    def read(self, name: str, file_columns: list[str], rows, tracker: "_Tracker | None" = None) -> _Part:
        """Legge una parte e la confronta con quelle già lette, che vengono dopo di lei nel tempo. L'ultima è l'addestramento,
        con il suo `tracker`."""
        names, part = self.names, _Part(name)
        order = None if file_columns == self.columns else [file_columns.index(c) for c in self.columns]
        marked = [(c, self.columns.index(c)) for c in (*names.keys, *names.groups)]
        used = [i for i, c in enumerate(self.columns) if c not in names.ignored]
        example = [i for i in used if self.columns[i] not in (names.target, *names.keys)] if names.keys else []
        pick_row = itemgetter(*used) if names.ignored and len(used) > 1 else tuple
        pick = itemgetter(*example) if len(example) > 1 else None  # una sola colonna uguale non dice nulla
        time_at = self.columns.index(names.time) if names.time else None
        part.values = {column: set() for column, _ in marked}
        part.alike = {column: set() for column, _ in marked}
        found = {(p.name, c): _Seen() for p in self.done for c in ("rows", "examples", "after", "same", *part.values)}
        found |= {(p.name, ("alike", c)): _Seen() for p in self.done for c in part.values}
        common = {(p.name, c): set() for p in self.done for c in ("rows", "examples")}
        for line, values in rows:
            part.count += 1
            if order:
                values = [values[i] for i in order]
            whole = _digest(repr(pick_row(values)))
            sample = _digest(repr(pick(values))) if pick else None
            marks = []
            for column, i in marked:
                identity = _identity(values[i])
                if identity is None:
                    self.unread[column] += 1
                else:
                    mark = _digest(identity[0])
                    marks.append((column, mark, mark if identity[1] == identity[0] else _digest(identity[1])))
            moment = self._moment(values[time_at], line) if time_at is not None else None
            for other in self.done:
                if whole in other.rows:
                    found[other.name, "rows"].add(line)
                    common[other.name, "rows"].add(whole)
                elif sample is not None and sample in other.examples:
                    found[other.name, "examples"].add(line)
                    common[other.name, "examples"].add(sample)
                for column, mark, loose in marks:
                    if mark in other.values[column]:
                        found[other.name, column].add(line)
                    elif loose in other.alike[column]:
                        found[other.name, ("alike", column)].add(line)
                if moment is not None and other.first is not None and len(self.dates) == 1:
                    if moment > other.first:
                        found[other.name, "after"].add(line)
                    elif moment == other.first:
                        found[other.name, "same"].add(line)
            if moment is not None and len(self.dates) == 1 and (part.first is None or moment < part.first):
                part.first = moment
            if tracker:
                tracker.add(values, sample if names.keys else whole, dict((column, mark) for column, mark, _ in marks))
            else:  # la parte letta per ultima non si confronta con nessuna: non serve ricordarla
                part.rows[whole] += 1
                if sample is not None:
                    part.examples[sample] += 1
                for column, mark, loose in marks:
                    part.values[column].add(mark)
                    part.alike[column].add(loose)
        for other in self.done:
            self._overlaps(part, other, {what: seen for (p, what), seen in found.items() if p == other.name},
                           {what: digests for (p, what), digests in common.items() if p == other.name}, tracker)
        self.done.append(part)
        if tracker:
            self._determined(tracker)
        return part

    def _moment(self, text: str, line: int):
        found = tabular.moment(text)
        if found is None:
            self.bad_dates.add(line)
            return None
        self.dates.add(found[0])
        return found[1]

    def _overlaps(self, part: _Part, other: _Part, found: dict, common: dict[str, set[bytes]], tracker: "_Tracker | None") -> None:
        pair, names = f"{part.name} e {other.name}", self.names

        def suspect(severity: str, message: str) -> None:
            self.details.add(Detail("LEAKAGE_SUSPECTED", severity, message, part.name))

        for what, counts, slack, shared, text in (
                ("rows", other.rows, 0, self.shared, "identiche" + (
                    "" if names.keys else ", e senza --key non si sa se sono esempi diversi con gli stessi valori")),
                ("examples", other.examples, 10, self.alike, "uguali in tutto tranne chiave e risultato")):
            if not found[what].count:
                continue
            count = shared[f"{part.name}/{other.name}"] = sum(counts[digest] for digest in common[what])
            repeated = sum(n for n in counts.values() if n > 1)
            usual = _natural(repeated, other.count, part.count, slack)
            suspect("error" if count > usual * other.count else "warning",
                    f"{pair}: {count} righe di {other.name} su {other.count} si ritrovano in {part.name}, {text} "
                    f"({found[what].where()} di {part.name}); dentro {other.name} se ne ripetono {repeated}")
        for column in part.values:
            kind = "chiave" if column in names.keys else "gruppo"
            again = kind == "chiave" and 2 * len(other.values[column]) <= other.count
            if found[column].count:
                suspect("error", f"{pair}: {found[column].count} righe hanno un valore di `{clip(column, 60)}` ({kind}) presente in "
                        f"tutte e due ({found[column].where()} di {part.name}){_way_out(column, tracker, again)}")
            alike = found["alike", column]
            if alike.count:
                suspect("warning", f"{pair}: {alike.count} righe hanno un valore di `{clip(column, 60)}` ({kind}) che nell'altra parte "
                        f"cambia solo per maiuscole o spazi ({alike.where()} di {part.name}): sono la stessa cosa?")
        if found["after"].count:
            suspect("error", f"{pair}: {found['after'].count} righe di {part.name} hanno `{clip(names.time or '', 60)}` successivo alla "
                    f"prima di {other.name} ({found['after'].where()})")
        if found["same"].count:
            suspect("warning", f"{pair}: {found['same'].count} righe di {part.name} hanno la stessa data della prima di "
                    f"{other.name}: l'ordine tra loro non si vede")

    def _determined(self, tracker: "_Tracker") -> None:
        rows = tracker.rows
        if rows and len(tracker.classes) < 2:
            self.details.add(Detail("NOT_ENOUGH_DATA", "warning", "Nell'addestramento c'è un solo risultato: non si può vedere se "
                                    "una colonna lo determina", "train"))
            return
        group = "" if self.names.groups else (
            ". Se più righe sono della stessa persona o dello stesso oggetto, la colonna può solo riconoscerlo: indica la sua colonna con "
            "--group e, se il risultato non cambia da una riga all'altra, dividi anche per lui, non solo per data")
        for column in tracker.active if rows else []:
            how = column.verdict(tracker)
            if how:
                self.details.add(Detail("LEAKAGE_SUSPECTED", how[0], f"`{clip(column.name, 60)}` da sola dà il risultato: {how[1]}. "
                                        f"È nota prima dell'evento da prevedere? Se il modello non la usa: --ignore{group}", "train"))
        crowded = [clip(c.name, 60) for c in tracker.columns if c.crowded]
        if crowded:
            self.details.add(Detail("COLUMN_NOT_COMPARED", "info", f"{len(crowded)} colonne con troppi valori diversi: provata solo "
                                    f"la separazione con una soglia ({', '.join(crowded[:5])})", "train"))


class _Tracker:
    """Le colonne dell'addestramento contro il risultato. Una riga è una prova se non è la copia di una già vista (un
    esempio registrato due volte, una classe rara ricampionata) e se non ripete il risultato fisso del suo gruppo: cinque
    esami di una persona malata dicono una cosa sola sulla sua data di nascita."""

    def __init__(self, names: _Names, columns: list[str], first_pass) -> None:
        self.target = columns.index(names.target)
        self.known: dict[str, int] = {}  # risultato -> numero d'ordine
        self.classes: Counter = Counter()  # numero d'ordine -> righe
        self.groups: dict[str, dict[bytes, int]] = {name: {} for name in names.groups}  # gruppo -> risultato, o _VARIES
        self._survey(first_pass, [(groups, columns.index(name)) for name, groups in self.groups.items()])
        self.fixed = {name: _VARIES not in groups.values() for name, groups in self.groups.items()}
        self.rows = sum(self.classes.values())
        self.common = max(self.classes.values(), default=0) / max(1, self.rows)
        self.proofs: Counter = Counter()  # solo le righe che sono una prova
        self.codes, self.numbers = array("q"), array("d")  # il risultato di ogni riga: numero d'ordine e valore
        self.seen: set[int] = set()
        self.next_look = _FIRST_LOOK
        out = {names.target, *names.keys, *names.groups, *names.ignored}
        kept = [(name, i) for i, name in enumerate(columns) if name not in out]
        room = max(1, MAX_VALUES // max(1, len(kept)))
        self.columns = [_Column(name, i, room, self.numeric or len(self.classes) <= MAX_CLASSES) for name, i in kept]
        self.active = list(self.columns)

    def _survey(self, first_pass, grouped: list[tuple[dict[bytes, int], int]]) -> None:
        """Prima passata: risultati, quanto variano e quali gruppi ne hanno uno solo."""
        for _, values in first_pass:
            code = self.known.setdefault(values[self.target], len(self.known))
            self.classes[code] += 1
            for groups, i in grouped:
                identity = _identity(values[i])
                if identity is not None:
                    mark = _digest(identity[0])
                    if groups.setdefault(mark, code) != code:
                        groups[mark] = _VARIES
        numbers = [(value, self.classes[code]) for text, code in self.known.items() if (value := tabular.number(text)) is not None]
        count, rows = sum(n for _, n in numbers), sum(self.classes.values())
        self.numeric = len(self.classes) > MAX_CLASSES and count >= rows * (1 - _ODD)
        self.top = max((abs(value) for value, _ in numbers), default=0) or 1.0
        mean = math.fsum(value / self.top * n for value, n in numbers) / max(1, count)
        self.spread = math.fsum((value / self.top - mean) ** 2 * n for value, n in numbers) or 1.0

    def _proof(self, code: int, example: bytes | None, marks: dict[str, bytes]) -> bool:
        if example is not None:
            row = hash((example, code))
            if row in self.seen:
                return False
            self.seen.add(row)
        fixed = [(groups, mark) for name, groups in self.groups.items()
                 if (mark := marks.get(name)) is not None and groups.get(mark) != _VARIES]
        fresh = all(groups.get(mark) != _SPENT for groups, mark in fixed)
        for groups, mark in fixed:
            groups[mark] = _SPENT
        return fresh

    def add(self, values: list[str], example: bytes | None, marks: dict[str, bytes]) -> None:
        text = values[self.target]
        code = self.known.setdefault(text, len(self.known))
        number = tabular.number(text)
        number = math.nan if number is None else number
        self.codes.append(code)
        self.numbers.append(number)
        counts = self._proof(code, example, marks)
        if counts:
            self.proofs[code] += 1
        for column in self.active:
            column.add(values[column.index], code, text, number, counts)
        if len(self.codes) == self.next_look:
            self.next_look *= _NEXT_LOOK
            for column in self.active:
                column.look(self)
            self.active = [column for column in self.active if column.active]


def check(root: Path, *, train: str, test: str, target: str, validation: str | None = None, keys: list[str],
          groups: list[str], times: str | None, ignore: list[str] | None = None) -> tuple[str, dict, list[Detail]]:
    """(stato, conteggi, rilievi). Le parti si leggono dalla prova all'addestramento: ognuna si confronta con
    quelle che nel tempo vengono dopo."""
    parts = [("test", test), *([("validation", validation)] if validation else []), ("train", train)]
    opened = [(name, *tabular.rows(root, arg, label=f"File {name}")) for name, arg in parts]
    columns = opened[-1][1]
    names = _Names(target, keys, groups, times, ignore or [])
    names.check(columns)
    for name, own, _ in opened:
        if set(own) != set(columns):
            # i nomi di train sono un'intestazione, perché ci sono le colonne chieste; gli altri potrebbero essere valori
            lost = [clip(c, 60) for c in columns if c not in own]
            extra = [str(i) for i, c in enumerate(own, 1) if c not in columns]
            raise AvtError("INPUT_INVALID", f"train e {name} hanno colonne diverse. "
                           + (f"In {name} mancano: {', '.join(lost[:5])}. " if lost else "")
                           + (f"In {name} sono in più quelle in posizione {', '.join(extra[:5])}. " if extra else "")
                           + "La prima riga dev'essere l'intestazione", status="fail")
    run = _Check(names, columns)
    tracker = _Tracker(names, columns, tabular.rows(root, train, label="File train")[1])
    counts = {name: run.read(name, own, rows, tracker if name == "train" else None).count for name, own, rows in opened}
    details = run.details
    unsure = False
    for name, count in counts.items():
        if not count:
            unsure = True
            details.add(Detail("TABLE_EMPTY", "warning", "Nessuna riga: non c'è nulla da confrontare", name))
    if run.bad_dates.count or len(run.dates) > 1:
        unsure = True
        reason = (f"{run.bad_dates.count} valori non sono date ISO 8601 ({run.bad_dates.where()})" if run.bad_dates.count else
                  "date con e senza ora, o con e senza fuso, mescolate")
        details.add(Detail("DATE_UNCLEAR", "warning", f"`{clip(times or '', 60)}`: {reason}: l'ordine nel tempo non è verificato"))
    for column, count in run.unread.items():
        unsure = True
        details.add(Detail("NOT_COMPARED", "warning", f"`{clip(column, 60)}`: {count} righe senza valore, non confrontate"))
    for given, what in (
            (keys, "--key: lo stesso esempio con valori aggiornati non si riconosce. Se una chiave non c'è, scrivilo nel report"),
            (groups, "--group: più righe della stessa persona o dello stesso oggetto in due parti non si vedono. È giusto solo se in "
             "produzione il modello lavora sui gruppi che ha già visto: scrivi il motivo nel report"),
            (times, "--time: righe successive alla prova non si vedono. È giusto solo se la divisione non è per data: scrivi il "
             "motivo nel report")):
        if not given:
            details.add(Detail("NOT_COMPARED", "warning", f"Manca {what}"))
    details.add(Detail("PREPROCESSING_NOT_CHECKED", "warning", "Medie, codifiche, riempimento dei vuoti e scelta delle colonne "
                       "calcolati su tutti i dati prima della divisione non si vedono dai file: controlla il codice che li calcola"))
    found = details.result()
    unsure = unsure or any(d.code == "NOT_ENOUGH_DATA" for d in found)
    status = "fail" if details.error_total else "not_run" if unsure else "pass"
    return status, {"rows": {name: counts[name] for name in ("train", "validation", "test") if name in counts},
                    "shared_rows": run.shared, "shared_examples": run.alike, "ignored": [clip(c, 60) for c in names.ignored]}, found
