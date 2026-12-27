"""Prove sulle tabelle di un modello analitico (piano 2F, S10), in un file SQLite o in una cartella di CSV.

Prove, in YAML: cinque tipi, nessun altro.

    tables:
      fatto_vendite:
        - not_null: [data, cliente_id]
        - unique: [ordine_id, riga]                # o {columns: [...], allow_null: true}
        - relationship: {columns: [cliente_id], table: dim_cliente, to: [id]}
        - accepted_values: {column: stato, values: ["pagato", "reso"]}
        - row_count: {min: 1}

I dati si leggono con `dataverify`, con i suoi limiti di tempo e di grandezza. Qui valgono queste regole:
- vuoto è un NULL, un testo vuoto o solo spazi: per un report è lo stesso, manca il valore;
- i valori si confrontano come testo, maiuscole comprese; 1 e 1.0 di SQLite sono lo stesso numero;
- in un CSV senza `--null` una parola come NULL o NA può essere un'assenza o un testo: la riga non si giudica;
- se il marcatore dichiarato con `--null` non compare mai e ci sono parole come NULL, può essere quello sbagliato: l'esito
  non è `pass`;
- i valori non si mostrano mai: solo tabella, colonna, numero di riga e quante righe."""

import re
from collections.abc import Iterator
from contextlib import closing
from decimal import Decimal
from hashlib import blake2b
from pathlib import Path

from avt import dataverify, inputs, slo
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_TESTS = 500
MAX_VALUES = 10_000
MAX_KEYS = 3_000_000  # chiavi tenute in memoria per le prove di una tabella
_MAX_ROWS = 5  # righe indicate in un rilievo
_TABLE = re.compile(r"\w[\w $.-]{0,127}")
_NULL_WORDS = {b"null", b"nan", b"none", b"na", b"n/a", b"#n/a", b"n/d", b"#n/d", b"\\n"}  # `#N/D` è di Excel in italiano


def invalid(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", message, status="fail")


# ---------------------------------------------------------------- valori

def plain(cell: bytes) -> bytes:
    """Un valore di `dataverify` come testo, uguale da SQLite e da CSV; vuoto se manca."""
    kind, value = cell[:1], cell[1:]
    if kind == b"F":  # `repr` scrive 1e16 con l'esponente, un intero no
        return format(Decimal(value.decode()), "f").encode() if b"e" in value else value.removesuffix(b".0")
    if kind == b"B":
        return b"\0" + value  # un binario non è mai uguale a un testo
    return b"" if kind == b"N" or not value.strip() else value


def null_word(value: bytes) -> bool:
    return len(value) <= 6 and value.strip().lower() in _NULL_WORDS


def wrong_marker(source: dataverify.Source, null: str | None, words: set[bytes]) -> str | None:
    """Perché il marcatore dichiarato per un CSV già letto non spiega le parole come NULL incontrate, o None. In un file
    con tutto tra virgolette tranne i NULL una parola è di sicuro un testo."""
    if source.kind != "csv" or null is None or not words or not source.bare:
        return None
    if source.nulls and b"\\n" not in words:
        return None
    found = "compare, ma ci sono anche celle \\N" if source.nulls else "non compare mai, e ci sono parole come NULL o NA"
    return (f"il marcatore dichiarato ({clip(null) or 'vuoto'}) {found}: è quello giusto? Nella shell '\\N' va tra virgolette, senza "
            "arriva come N. Se sono testi, esporta tra virgolette tutto tranne i NULL (in PostgreSQL FORCE_QUOTE *)")


def digest(parts: list[bytes]) -> bytes:
    """Impronta di una chiave: la lunghezza davanti impedisce che un pezzo passi da una colonna all'altra."""
    return blake2b(b"".join(len(part).to_bytes(8, "big") + part for part in parts), digest_size=16).digest()


class Hits:
    """Quante righe, e le prime."""

    def __init__(self) -> None:
        self.count, self.rows = 0, []

    def add(self, row: int) -> None:
        self.count += 1
        if len(self.rows) < _MAX_ROWS:
            self.rows.append(row)

    def __str__(self) -> str:
        return f"righe: {', '.join(map(str, self.rows))}{'…' if self.count > len(self.rows) else ''}"


# ---------------------------------------------------------------- lettura delle prove

def names(value, where: str) -> list[str]:
    """Nomi di colonna, senza differenze di maiuscole come in `dataverify`."""
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
        raise invalid(f"{where}: serve un elenco di nomi di colonna")
    out = [name.strip().casefold() for name in value]
    if len(set(out)) != len(out):
        raise invalid(f"{where}: una colonna è ripetuta")
    return out


def table_name(value, where: str) -> str:
    if not isinstance(value, str) or not _TABLE.fullmatch(value):
        raise invalid(f"{where}: nome di tabella non valido")
    return value


def closed(value, where: str, required: set[str], optional: set[str] = frozenset()) -> dict:
    if not isinstance(value, dict) or not required <= set(value) or not set(value) <= required | optional:
        more = f" e, se serve, {', '.join(sorted(optional))}" if optional else ""
        raise invalid(f"{where}: serve una mappa con {', '.join(sorted(required))}{more}, e nient'altro")
    return value


class _Test:
    """Una prova su una tabella. `columns` sono quelle lette; `row` riceve i loro valori, nessuno dubbio."""

    def __init__(self, args, where: str) -> None:
        self.where, self.columns = where, names(args, where)
        self.empty, self.bad = Hits(), Hits()
        self.partial = False  # troppe chiavi per la memoria

    def load(self, run: "_Run") -> None:
        pass

    def row(self, number: int, values: list[bytes], run: "_Run") -> None:
        raise NotImplementedError

    def details(self) -> Iterator[Detail]:
        raise NotImplementedError

    @property
    def label(self) -> str:
        return clip(", ".join(self.columns))


class _NotNull(_Test):
    def __init__(self, args, where: str) -> None:
        super().__init__(args, where)
        self.hits = [Hits() for _ in self.columns]

    def row(self, number, values, run):
        if b"" in values:
            for hits, value in zip(self.hits, values):
                if not value:
                    hits.add(number)

    def details(self):
        for column, hits in zip(self.columns, self.hits):
            if hits.count:
                yield Detail("NULLS_FOUND", "error", f"{clip(column)}: {hits.count} valori mancanti ({hits})", self.where)


class _Unique(_Test):
    def __init__(self, args, where: str) -> None:
        self.allow_null = False
        if isinstance(args, dict):
            closed(args, where, {"columns"}, {"allow_null"})
            args, self.allow_null = args["columns"], args.get("allow_null", False)
            if not isinstance(self.allow_null, bool):
                raise invalid(f"{where}: allow_null è true o false")
        super().__init__(args, where)
        self.keys: set[bytes] = set()

    def row(self, number, values, run):
        if b"" in values:
            self.empty.add(number)
            return
        key = digest(values)
        if key in self.keys:
            self.bad.add(number)
        elif run.keep():
            self.keys.add(key)
        else:
            self.partial = True

    def details(self):
        if self.bad.count:
            yield Detail("DUPLICATE_KEYS", "error", f"chiave {self.label}: {self.bad.count} righe ripetono una chiave già vista "
                         f"({self.bad})", self.where)
        if self.empty.count:
            tail = ("non controllate, come dichiarato" if self.allow_null else
                    "non identifica la riga, e un database non vede i doppioni con un NULL")
            yield Detail("NULLS_FOUND", "warning" if self.allow_null else "error", f"chiave {self.label}: {self.empty.count} righe "
                         f"con una parte mancante: {tail} ({self.empty})", self.where)


class _Relationship(_Test):
    def __init__(self, args, where: str) -> None:
        closed(args, where, {"columns", "table", "to"})
        super().__init__(args["columns"], where)
        self.table, self.to = table_name(args["table"], where), names(args["to"], where)
        if len(self.to) != len(self.columns):
            raise invalid(f"{where}: columns e to devono avere lo stesso numero di colonne")

    def load(self, run):
        self.keys: set[bytes] = set()
        order, rows = run.read(self.table, self.to)
        for _, cells in rows:
            key = digest([plain(cells[i]) for i in order])
            if key not in self.keys:
                if not run.keep():
                    self.partial = True
                    return
                self.keys.add(key)

    def row(self, number, values, run):
        if b"" in values:
            self.empty.add(number)
        elif not self.partial and digest(values) not in self.keys:
            self.bad.add(number)

    def details(self):
        target = f"{clip(self.table)} ({clip(', '.join(self.to))})"
        if self.bad.count:
            yield Detail("RELATIONSHIP_BROKEN", "error", f"{self.label}: {self.bad.count} righe puntano a una chiave che non è in "
                         f"{target}: un join le perde ({self.bad})", self.where)
        if self.empty.count:
            yield Detail("NULLS_FOUND", "warning", f"{self.label}: {self.empty.count} righe senza riferimento a {target}: un join le "
                         f"perde. Se è obbligatorio aggiungi not_null ({self.empty})", self.where)


class _Accepted(_Test):
    def __init__(self, args, where: str) -> None:
        closed(args, where, {"column", "values"})
        super().__init__([args["column"]], where)
        values = args["values"]
        if not isinstance(values, list) or not 0 < len(values) <= MAX_VALUES or not all(isinstance(v, str) and v.strip() for v in values):
            raise invalid(f"{where}: values: da 1 a {MAX_VALUES} testi, tutti tra virgolette (YAML legge NO come falso e 010 come 8)")
        self.values = {value.encode("utf-8", "surrogatepass") for value in values}

    def row(self, number, values, run):
        if not values[0]:
            self.empty.add(number)
        elif values[0] not in self.values:
            self.bad.add(number)

    def details(self):
        if self.bad.count:
            yield Detail("VALUE_NOT_ACCEPTED", "error", f"{self.label}: {self.bad.count} righe con un valore fuori dall'elenco "
                         f"({self.bad})", self.where)
        if self.empty.count:
            yield Detail("NULLS_FOUND", "warning", f"{self.label}: {self.empty.count} valori mancanti, non controllati. Se il campo è "
                         f"obbligatorio aggiungi not_null ({self.empty})", self.where)


class _RowCount(_Test):
    def __init__(self, args, where: str) -> None:
        closed(args, where, set(), {"min", "max"})
        self.low, self.high = args.get("min", 0), args.get("max")
        limits = [value for value in args.values()]
        if not limits or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in limits) or (
                self.high is not None and self.low > self.high):
            raise invalid(f"{where}: serve min, max o entrambi, interi da 0 in su e con min non oltre max")
        self.where, self.columns, self.total, self.partial = where, [], 0, False

    def details(self):
        if self.total < self.low or self.high is not None and self.total > self.high:
            wanted = f"almeno {self.low}" if self.high is None else f"da {self.low} a {self.high}"
            yield Detail("ROW_COUNT_MISMATCH", "error", f"{self.total} righe, attese {wanted}", self.where)


_KINDS = {"not_null": _NotNull, "unique": _Unique, "relationship": _Relationship, "accepted_values": _Accepted,
          "row_count": _RowCount}


def _read_tests(root: Path, arg: str) -> dict[str, list[_Test]]:
    _, text = inputs.read_text(root, arg, label="--tests", missing_code="INPUT_NOT_FOUND", errors="strict")
    tables = closed(slo.unique_map(text, "--tests"), "--tests", {"tables"})["tables"]
    if not isinstance(tables, dict) or not tables:
        raise invalid("--tests: tables è una mappa da nome di tabella a elenco di prove")
    out: dict[str, list[_Test]] = {}
    seen: set[str] = set()
    for table, items in tables.items():
        name = table_name(table, "--tests")
        if name.casefold() in seen:
            raise invalid(f"--tests: la tabella {name} è ripetuta, a meno di maiuscole")
        seen.add(name.casefold())
        if not isinstance(items, list) or not items:
            raise invalid(f"--tests, tabella {name}: serve un elenco di prove")
        out[name] = []
        for number, item in enumerate(items, 1):
            where = f"{name}[{number}]"
            if not isinstance(item, dict) or len(item) != 1 or next(iter(item)) not in _KINDS:
                raise invalid(f"--tests, {where}: una prova sola tra {', '.join(_KINDS)}")
            kind, args = next(iter(item.items()))
            out[name].append(_KINDS[kind](args, f"{where}.{kind}"))
    if sum(map(len, out.values())) > MAX_TESTS:
        raise invalid(f"--tests: oltre {MAX_TESTS} prove")
    return out


# ---------------------------------------------------------------- esecuzione

def read_columns(source: dataverify.Source, table: str, wanted: list[str]) -> tuple[list[int], Iterator[dataverify.Row]]:
    """(posizioni di `wanted`, righe) di una tabella. L'elenco delle colonne del file non si mostra: senza
    intestazione sarebbe la prima riga dei dati."""
    columns, rows = source.read(table)
    absent = [name for name in wanted if name not in columns]
    if absent:
        virtual = set(source.computed(table))
        gone = [name for name in absent if name not in virtual]
        if gone:
            raise AvtError("COLUMN_MISSING", f"tabella {clip(table)}: manca {clip(', '.join(gone))}", status="fail")
        raise AvtError("COLUMN_NOT_COMPARED", f"tabella {clip(table)}: {clip(', '.join(absent))} è calcolata a ogni lettura e non si "
                       "legge. Esporta la tabella in CSV", status="not_run")
    where = {name: i for i, name in enumerate(columns)}
    return [where[name] for name in wanted], rows


class _Run:
    def __init__(self, source: dataverify.Source, sure: bool) -> None:
        self.source, self.sure = source, sure
        self.details = CappedDetails()
        self.errors, self.partial, self.kept = 0, False, 0
        self.words: set[bytes] = set()  # parole come NULL incontrate, senza maiuscole

    def keep(self) -> bool:
        """Vero se c'è posto per un'altra chiave."""
        if self.kept >= MAX_KEYS:
            return False
        self.kept += 1
        return True

    def read(self, table: str, wanted: list[str]) -> tuple[list[int], Iterator[dataverify.Row]]:
        return read_columns(self.source, table, wanted)

    def add(self, detail: Detail) -> None:
        self.errors += detail.severity == "error"
        self.details.add(detail)

    def warn(self, code: str, message: str, where: str, partial: bool = True) -> None:
        self.partial |= partial
        self.add(Detail(code, "warning", message, where))

    def table(self, name: str, tests: list[_Test]) -> int:
        self.kept = 0
        ready = []
        for test in tests:
            try:
                self.read(name, test.columns)
                test.load(self)
                ready.append(test)
            except AvtError as exc:
                if exc.code == "INPUT_NOT_FOUND" and not isinstance(test, _Relationship):
                    raise  # la tabella non c'è: basta dirlo una volta
                if exc.status == "not_run":
                    self.warn(exc.code, exc.message, test.where)
                else:
                    self.add(Detail(exc.code, "error", exc.message, test.where))
        if not ready:
            return 0
        needed = sorted({column for test in ready for column in test.columns})
        order, rows = self.read(name, needed)
        places = [[needed.index(column) for column in test.columns] for test in ready]
        work = [(test, place) for test, place in zip(ready, places) if place]
        words = {column: Hits() for column in needed}
        listed: list[set[bytes]] = [set() for _ in needed]  # valori ammessi per iscritto: non sono dubbi
        for test, place in work:
            if isinstance(test, _Accepted):
                listed[place[0]] |= test.values
        count = 0
        for number, cells in rows:
            count += 1
            values = [plain(cells[i]) for i in order]
            doubt = {i for i, value in enumerate(values) if null_word(value) and value not in listed[i]}
            for i in doubt:
                words[needed[i]].add(number)
                self.words.add(values[i].strip().lower())
            for test, place in work:
                if self.sure or doubt.isdisjoint(place):
                    test.row(number, [values[i] for i in place], self)
        self.report(name, ready, words, count)
        return count

    def report(self, name: str, tests: list[_Test], words: dict[str, Hits], count: int) -> None:
        for column, hits in words.items():
            if not hits.count:
                continue
            if self.sure:
                self.warn("NULL_AS_TEXT", f"{clip(column)}: {hits.count} valori sono una parola come NULL o NA, contati come testo: "
                          f"spesso è un'assenza importata male ({hits})", name, partial=False)
            else:
                self.warn("NULL_AMBIGUOUS", f"{clip(column)}: {hits.count} valori sono una parola come NULL o NA: assenza o testo? "
                          f"Dichiara il marcatore con --null ({hits})", name)
        for test in tests:
            if isinstance(test, _RowCount):
                test.total = count
            for detail in test.details():
                self.add(detail)
            if test.partial:
                self.warn("SAMPLE_INCOMPLETE", f"oltre {MAX_KEYS} chiavi diverse: la prova non è completa", test.where)
        if not count:  # con un `row_count` da solo la tabella vuota può essere ammessa, ma si vede
            self.warn("TABLE_EMPTY", "nessuna riga: le prove sui valori non dimostrano nulla", name,
                      partial=not all(isinstance(test, _RowCount) for test in tests))


def run(root: Path, data: str, tests_arg: str, null: str | None) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi) delle prove indicate."""
    tests = _read_tests(root, tests_arg)
    with closing(dataverify.open_source(root, data, null)) as source:
        sqlite = source.kind == "sqlite"
        if sqlite:  # un solo tempo massimo, per tutte le letture previste
            links = sum(isinstance(test, _Relationship) for items in tests.values() for test in items)
            source.allow(source.size * (len(tests) + links))
        job, done = _Run(source, sure=sqlite or null is not None), []
        for name, items in tests.items():
            try:
                rows = job.table(name, items)
                done.append({"table": clip(name), "rows": rows, "tests": len(items)})
            except AvtError as exc:
                job.add(Detail(exc.code, "error", exc.message, clip(name)))
        if reason := wrong_marker(source, null, job.words):
            job.warn("NULL_AMBIGUOUS", reason, "--null")
        known = {name.casefold() for name in tests}
        untested = [clip(name) for name in source.tables() if name.casefold() not in known][:dataverify.MAX_TABLES]
    extra = {"kind": source.kind, "tables": done, "tests": sum(map(len, tests.values())), "errors": job.errors, "untested": untested}
    return "fail" if job.errors else "not_run" if job.partial else "pass", extra, job.details.result()
