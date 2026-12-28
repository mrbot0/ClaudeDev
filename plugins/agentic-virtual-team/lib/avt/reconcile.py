"""I totali di un modello analitico confrontati con la fonte (piano 2F, S10), e la definizione unica delle metriche.

Metriche, in YAML, in uno o più file:

    metrics:
      - name: ricavi_netti
        definition: imponibile delle righe fatturate, resi esclusi, senza IVA
        unit: EUR
        aggregate: sum                       # sum, count (valori presenti) o count_distinct
        model: {table: fatto_vendite, column: importo_netto}
        source: {table: righe_fattura, column: imponibile}
        dimensions: [mese, {model: area_id, source: cod_area}]
        tolerance: "0.01"                    # facoltativa, per gruppo; vale 0

I numeri non si indovinano. Si leggono solo cifre, un segno meno e un separatore decimale: mai il separatore delle
migliaia, l'esponente, una valuta. Senza dichiarare il separatore, `1.234` e `1,5` sono ambigui e la metrica non si
confronta. Le somme sono in `Decimal`, esatte: un arrotondamento sarebbe un errore, non una differenza piccola.

La tolleranza vale per gruppo. Se ogni gruppo è entro la tolleranza e il totale generale no, si contano gli scarti in più
e in meno: con |più - meno| > 3,3 * √(più + meno) (p < 0,001) gli scarti hanno un verso ed è un errore. Succede anche con
l'arrotondamento per eccesso a metà (`round` di PostgreSQL): lo scarto del totale è vero, la cura è sommare prima di
arrotondare.

Una cella vuota non entra nella somma, come fa SUM in SQL. I valori, i totali e i nomi dei gruppi non si mostrano: un
gruppo di una riga sola è il suo valore. Un gruppo diverso si indica con la prima riga che gli appartiene."""

import os
import re
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from decimal import Context, Decimal, Inexact, InvalidOperation, Overflow
from pathlib import Path

from avt import dataverify, inputs, slo
from avt.datatests import Hits, closed, digest, invalid, null_word, plain, read_columns, table_name, wrong_marker
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_METRICS = 200
MAX_FILES = 50
MAX_DIMENSIONS = 20
MAX_GROUPS = 200_000
MAX_DISTINCT = 3_000_000  # valori diversi tenuti in memoria per una metrica
MAX_SHOWN = 20  # gruppi diversi indicati per metrica
AGGREGATES = ("sum", "count", "count_distinct")
_KEYS = {"name", "definition", "unit", "aggregate", "model", "source", "dimensions"}
_SEPARATORS = re.compile(r"[\s_-]+")
_DIGITS = 40  # cifre prima e dopo il separatore
_WHOLE = re.compile(rb"-?[0-9]{1,%d}" % _DIGITS)
_WITH = {mark: re.compile(rb"-?([0-9]{0,%d})%s([0-9]{1,%d})" % (_DIGITS, re.escape(mark.encode()), _DIGITS)) for mark in ".,"}
_FIGURES = re.compile(rb"-?[0-9.,]*[0-9]")
# basta per sommare 10^30 numeri di 40 cifre prima e 60 dopo la virgola senza arrotondare; se non bastasse, è un errore
_EXACT = Context(prec=140, traps=[Inexact, InvalidOperation, Overflow])
_ZERO = Decimal(0)


# ---------------------------------------------------------------- numeri

def number(cell: bytes, decimal: str | None, sure: bool) -> Decimal | str | None:
    """Il numero di una cella di `dataverify`, None se manca, o il codice del motivo per cui non si legge. `sure`: un
    NULL si distingue da un testo (SQLite, o marcatore dichiarato)."""
    kind, value = cell[:1], cell[1:].strip()
    if kind == b"I":
        return Decimal(int(value)) if len(value) <= _DIGITS else "NUMBER_INVALID"
    if kind == b"F":
        found = Decimal(value.decode())  # `repr`: il testo più corto che ridà lo stesso numero
        return found if found.is_finite() and abs(found.adjusted()) <= _DIGITS else "NUMBER_INVALID"
    if kind == b"N" or kind == b"T" and not value:
        return None
    if kind == b"B":
        return "NUMBER_INVALID"
    if _WHOLE.fullmatch(value):
        return Decimal(value.decode())
    if decimal is not None:
        return Decimal(value.replace(decimal.encode(), b".").decode()) if _WITH[decimal].fullmatch(value) else _no_number(value, sure)
    point = _WITH["."].fullmatch(value)
    # tre decimali dopo una, due o tre cifre: possono essere migliaia, a meno che cominci per zero
    if point and not (len(point[2]) == 3 and 1 <= len(point[1]) <= 3 and point[1][:1] != b"0"):
        return Decimal(value.decode())
    if len(value) <= 2 * _DIGITS and _FIGURES.fullmatch(value) and not value.isdigit():
        return "NUMBER_AMBIGUOUS"
    return _no_number(value, sure)


def _no_number(value: bytes, sure: bool) -> str:
    return "NULL_AMBIGUOUS" if not sure and null_word(value) and value.lower() != b"nan" else "NUMBER_INVALID"


# ---------------------------------------------------------------- definizioni

@dataclass(frozen=True)
class _Metric:
    name: str
    where: str
    definition: str
    unit: str
    aggregate: str
    model: tuple[str, str]  # (tabella, colonna)
    source: tuple[str, str]
    dimensions: tuple[tuple[str, str], ...]  # (colonna del modello, colonna della fonte)
    tolerance: Decimal

    @property
    def key(self) -> str:
        return _SEPARATORS.sub("_", self.name.strip()).casefold()

    def differs(self, other: "_Metric") -> list[str]:
        def table(side: tuple[str, str]) -> tuple[str, str]:
            return side[0].casefold(), side[1]

        return [label for label, a, b in (
            ("definition", self.definition, other.definition), ("unit", self.unit, other.unit),
            ("aggregate", self.aggregate, other.aggregate), ("model", table(self.model), table(other.model)),
            ("source", table(self.source), table(other.source)),
            ("dimensions", sorted(self.dimensions), sorted(other.dimensions)),
            ("tolerance", self.tolerance, other.tolerance)) if a != b]


def _text(item: dict, key: str, where: str) -> str:
    value = item[key]
    if not isinstance(value, str) or not value.strip() or len(value) > 2000:
        raise invalid(f"{where}: {key} è un testo non vuoto")
    return " ".join(value.split())


def _column(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise invalid(f"{where}: nome di colonna non valido")
    return value.strip().casefold()


def _dimensions(value, where: str) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, list) or len(value) > MAX_DIMENSIONS:
        raise invalid(f"{where}: dimensions è un elenco, anche vuoto, di al massimo {MAX_DIMENSIONS} colonne")
    out = []
    for item in value:
        pair = closed(item, f"{where}, dimensions", {"model", "source"}) if isinstance(item, dict) else {"model": item, "source": item}
        out.append((_column(pair["model"], where), _column(pair["source"], where)))
    if any(len({pair[side] for pair in out}) != len(out) for side in (0, 1)):
        raise invalid(f"{where}: una dimensione è ripetuta")
    return tuple(out)


def _tolerance(value, where: str) -> Decimal:
    found = number(b"T" + value.encode("utf-8", "replace"), ".", sure=True) if isinstance(value, str) else None
    if not isinstance(found, Decimal) or found < 0:
        raise invalid(f'{where}: tolerance è un numero da 0 in su tra virgolette, con il punto decimale ("0.01")')
    return found


def _read_metrics(root: Path, args: list[str]) -> list[_Metric]:
    if not 0 < len(args) <= MAX_FILES:
        raise AvtError("ARGS_INVALID", f"--metrics: da 1 a {MAX_FILES} file")
    out = []
    for arg in args:
        _, text = inputs.read_text(root, arg, label="--metrics", missing_code="INPUT_NOT_FOUND", errors="strict")
        items = closed(slo.unique_map(text, "--metrics"), clip(arg), {"metrics"})["metrics"]
        if not isinstance(items, list) or not items:
            raise invalid(f"{clip(arg)}: metrics è un elenco non vuoto")
        for number_, item in enumerate(items, 1):
            where = f"{clip(arg)}[{number_}]"
            closed(item, where, _KEYS, {"tolerance"})
            name = _text(item, "name", where)
            if item["aggregate"] not in AGGREGATES:
                raise invalid(f"{where}: aggregate è uno tra {', '.join(AGGREGATES)}")
            sides = []
            for side in ("model", "source"):
                spec = closed(item[side], f"{where}, {side}", {"table", "column"})
                sides.append((table_name(spec["table"], where), _column(spec["column"], where)))
            out.append(_Metric(name, where, _text(item, "definition", where), _text(item, "unit", where), item["aggregate"], *sides,
                               _dimensions(item["dimensions"], where), _tolerance(item.get("tolerance", "0"), where)))
            if len(out) > MAX_METRICS:
                raise invalid(f"--metrics: oltre {MAX_METRICS} metriche")
    return out


# ---------------------------------------------------------------- confronto

@dataclass
class _Group:
    first: int
    loose: bytes  # impronta del nome senza differenze di maiuscole e spazi
    rows: int = 0
    total: Decimal = _ZERO


@dataclass
class _Side:
    label: str  # "modello" o "fonte"
    where: str
    groups: dict[bytes, _Group] = field(default_factory=dict)
    rows: int = 0
    values: int = 0  # celle entrate nel calcolo
    total: Decimal = _ZERO
    floating: bool = False
    problems: dict[str, Hits] = field(default_factory=dict)  # codice -> righe della colonna della metrica
    vague: Hits = field(default_factory=Hits)  # righe con una dimensione che può essere un NULL

    def hit(self, code: str, row: int) -> None:
        self.problems.setdefault(code, Hits()).add(row)


def _loose(names: list[bytes]) -> bytes:
    return digest([" ".join(name.decode("utf-8", "replace").casefold().split()).encode("utf-8", "replace") for name in names])


_REASONS = {
    "NUMBER_INVALID": ("error", "non sono numeri leggibili (testo, NaN, separatore delle migliaia, o un separatore decimale "
                                "diverso da quello dichiarato)"),
    "NUMBER_AMBIGUOUS": ("warning", "si leggono in due modi (1.234 è mille o uno?): dichiara il separatore con --model-decimal o "
                                    "--source-decimal"),
    "NULL_AMBIGUOUS": ("warning", "sono una parola come NULL: assenza o testo? Dichiara il marcatore con --model-null o "
                                  "--source-null"),
    "NULLS_FOUND": ("warning", "mancano e non entrano nel calcolo"),
}


@dataclass
class _Data:
    source: dataverify.Source
    path: Path
    label: str
    decimal: str | None
    null: str | None
    words: set[bytes] = field(default_factory=set)  # parole come NULL lette come testo

    @property
    def sure(self) -> bool:
        """Un NULL si distingue da un testo."""
        return self.source.kind == "sqlite" or self.null is not None

    def read(self, metric: _Metric, table: str, column: str, dimensions: list[str]) -> _Side:
        if self.source.kind == "sqlite":  # il tempo massimo riparte a ogni lettura: in mezzo si legge l'altra parte
            self.source.allow(self.source.size)
        (at, *places), rows = read_columns(self.source, table, [column, *dimensions])
        side = _Side(self.label, f"{metric.name}, {self.label}: {clip(table)}.{clip(column)}")
        distinct: set[bytes] = set()
        sure = self.sure
        for row, cells in rows:
            side.rows += 1
            names = [plain(cells[i]) for i in places]
            if any(map(null_word, names)):
                if not sure:
                    side.vague.add(row)
                    continue
                self.words.update(name.strip().lower() for name in names if null_word(name))
            key = digest(names)
            group = side.groups.get(key)
            if group is None:
                if len(side.groups) >= MAX_GROUPS:
                    raise AvtError("INPUT_TOO_LARGE", f"oltre {MAX_GROUPS} gruppi: scegli dimensioni meno fini", status="fail")
                group = side.groups[key] = _Group(row, _loose(names))
            group.rows += 1
            value = self.value(metric, cells[at], key, distinct)
            if isinstance(value, Decimal):
                side.values += 1
                group.total = _EXACT.add(group.total, value)
                side.floating |= cells[at][:1] == b"F"
            elif value:
                side.hit(value, row)
        for group in side.groups.values():
            side.total = _EXACT.add(side.total, group.total)
        return side

    def value(self, metric: _Metric, cell: bytes, key: bytes, distinct: set[bytes]) -> Decimal | str:
        """Quanto aggiunge la cella al gruppo, o il codice del motivo per cui non si conta ("" se è già contata)."""
        if metric.aggregate == "sum":
            found = number(cell, self.decimal, self.sure)
            return "NULLS_FOUND" if found is None else found
        text = plain(cell)
        if not text:
            return "NULLS_FOUND"
        if null_word(text):
            if not self.sure:
                return "NULL_AMBIGUOUS"
            self.words.add(text.strip().lower())
        if metric.aggregate == "count_distinct":
            mark = digest([key, text])
            if mark in distinct:
                return ""
            if len(distinct) >= MAX_DISTINCT:
                raise AvtError("INPUT_TOO_LARGE", f"oltre {MAX_DISTINCT} valori diversi: contali con una query", status="fail")
            distinct.add(mark)
        return Decimal(1)


class _Reconcile:
    def __init__(self, model: _Data, source: _Data) -> None:
        self.model, self.source = model, source
        self.details = CappedDetails()
        self.errors, self.partial, self.done = 0, False, []

    def add(self, code: str, severity: str, message: str, where: str) -> None:
        self.errors += severity == "error"
        self.details.add(Detail(code, severity, message, clip(where)))

    def unique(self, metrics: list[_Metric]) -> Iterator[_Metric]:
        """Una metrica per nome; quelle definite in due modi non si confrontano: non si sa quale vale."""
        groups: dict[str, list[_Metric]] = {}
        for metric in metrics:
            groups.setdefault(metric.key, []).append(metric)
        for first, *others in groups.values():
            different = False
            for other in others:
                fields = first.differs(other)
                different |= bool(fields)
                if fields:
                    self.add("METRIC_AMBIGUOUS", "error", f"{clip(first.name)}: due definizioni diverse in {', '.join(fields)} "
                             f"({first.where} e {other.where}). Decidi quale vale, o dai due nomi", other.where)
                else:
                    self.add("METRIC_AMBIGUOUS", "warning", f"{clip(first.name)}: definita due volte allo stesso modo ({first.where} e "
                             f"{other.where}): tienine una, prima che cambino in modo diverso", other.where)
            if not different:
                yield first

    def problems(self, side: _Side) -> bool:
        """Scrive ciò che non si legge; vero se i totali di questa parte valgono."""
        good = True
        for code, hits in side.problems.items():
            severity, reason = _REASONS[code]
            good &= code == "NULLS_FOUND"
            self.partial |= severity == "warning" and code != "NULLS_FOUND"
            self.add(code, severity, f"{hits.count} valori {reason} ({hits})", side.where)
        if side.vague.count:
            good, self.partial = False, True
            self.add("NULL_AMBIGUOUS", "warning", f"{side.vague.count} righe hanno in una dimensione una parola come NULL: assenza o "
                     f"testo? Dichiara il marcatore con --model-null o --source-null ({side.vague})", side.where)
        return good

    def metric(self, metric: _Metric) -> None:
        if (metric.model[0].casefold() == metric.source[0].casefold() and os.path.samefile(self.model.path, self.source.path)):
            raise invalid("modello e fonte sono la stessa tabella: il confronto non dimostrerebbe nulla")
        a = self.model.read(metric, *metric.model, [pair[0] for pair in metric.dimensions])
        b = self.source.read(metric, *metric.source, [pair[1] for pair in metric.dimensions])
        out = {"metric": clip(metric.name), "model_rows": a.rows, "source_rows": b.rows, "groups": None, "different": None,
               "within_tolerance": None, "total_equal": None}
        self.done.append(out)
        if not all([self.problems(a), self.problems(b)]):
            return
        if not a.rows and not b.rows:
            self.partial = True
            self.add("TABLE_EMPTY", "warning", "nessuna riga in entrambe: il confronto non dimostra nulla", metric.name)
            return
        different, more, less = [], 0, 0  # gruppi fuori tolleranza; entro, con qualcosa in più o in meno nel modello
        for key in {**b.groups, **a.groups}:
            mine, theirs = a.groups.get(key), b.groups.get(key)
            gap = _EXACT.subtract(mine.total, theirs.total) if mine and theirs else None
            if gap is None or abs(gap) > metric.tolerance:
                different.append((mine, theirs))
            else:
                more += gap > 0
                less += gap < 0
        if not different and not (a.values and b.values):
            empty = " e ".join(side.label for side in (a, b) if not side.values)
            self.partial = True
            self.add("NOT_ENOUGH_DATA", "warning", f"nessun valore letto ({empty}): zero uguale a zero non dimostra nulla", metric.name)
            return
        # i valori distinti non si sommano tra gruppi: lo stesso cliente può stare in due mesi
        additive = metric.aggregate != "count_distinct" or not metric.dimensions
        equal = abs(_EXACT.subtract(a.total, b.total)) <= metric.tolerance if additive else None
        out |= {"groups": len({*a.groups, *b.groups}), "different": len(different), "within_tolerance": more + less,
                "total_equal": equal}
        if different:
            self.report(metric, a, b, different, out)
        elif equal is False and 100 * (more - less) ** 2 > 1089 * (more + less):  # 3,3 al quadrato è 10,89
            self.add("TOTALS_MISMATCH", "error", "ogni gruppo è entro la tolleranza, il totale generale no: il modello ha di più in "
                     f"{more} gruppi e di meno in {less}. Anche "
                     "l'arrotondamento per eccesso a metà fa così: tieni i decimali nel modello e arrotonda dopo la somma", metric.name)
        elif equal is False:
            self.add("TOTALS_MISMATCH", "warning", "ogni gruppo è entro la tolleranza, il totale generale no: gli scarti piccoli di "
                     f"{more + less} gruppi insieme la superano. Spiega da dove viene l'arrotondamento", metric.name)
        if not metric.dimensions:
            self.add("NOT_COMPARED", "warning", "senza dimensioni si confronta solo il totale generale: errori che si compensano tra "
                     "gruppi non si vedono", metric.name)

    def report(self, metric: _Metric, a: _Side, b: _Side, different: list, out: dict) -> None:
        message = f"{len(different)} gruppi su {out['groups']} diversi"
        alone = {theirs.loose for mine, theirs in different if mine is None}
        alike = sum(theirs is None and mine.loose in alone for mine, theirs in different)
        if alike:
            message += f"; {alike} gruppi del modello sono nella fonte con maiuscole o spazi diversi"
        elif a.groups and b.groups and a.groups.keys().isdisjoint(b.groups):
            message += "; nessun gruppo in comune: le dimensioni sono scritte in modo diverso (date, codici)?"
        elif out["total_equal"]:
            message += "; il totale generale è uguale, quindi gli errori si compensano tra gruppi"
        if a.floating or b.floating:
            sides = " e ".join(side.label for side in (a, b) if side.floating)
            message += (f"; {sides}: la colonna è in virgola mobile, che sbaglia i centesimi. Usa interi in centesimi, o testo "
                        "decimale")
        self.add("TOTALS_MISMATCH", "error", message, metric.name)
        for mine, theirs in different[:MAX_SHOWN]:
            if mine is None:
                text = f"il gruppo della riga {theirs.first} della fonte ({theirs.rows} righe) manca nel modello"
            elif theirs is None:
                text = f"il gruppo della riga {mine.first} del modello ({mine.rows} righe) manca nella fonte"
            else:
                text = (f"gruppo della riga {mine.first} del modello e {theirs.first} della fonte: il modello ha di "
                        f"{'più' if mine.total > theirs.total else 'meno'} ({mine.rows} righe contro {theirs.rows})")
            self.add("TOTALS_MISMATCH", "error", text, metric.name)


def run(root: Path, model: str, source: str, metrics: list[str], *, model_null: str | None, source_null: str | None,
        model_decimal: str | None, source_decimal: str | None) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi) del confronto delle metriche definite nei file `metrics`."""
    wanted = _read_metrics(root, metrics)
    with (closing(dataverify.open_source(root, model, model_null)) as ours,
          closing(dataverify.open_source(root, source, source_null)) as theirs):
        sides = []
        for data, arg, label, decimal, null in ((ours, model, "modello", model_decimal, model_null),
                                                (theirs, source, "fonte", source_decimal, source_null)):
            path = inputs.resolve(root, arg, kind="any", label="Dati", missing_code="INPUT_NOT_FOUND")[1]
            sides.append(_Data(data, path, label, decimal, null))
        job = _Reconcile(*sides)
        for metric in job.unique(wanted):
            try:
                job.metric(metric)
            except AvtError as exc:
                job.partial |= exc.status == "not_run"
                job.add(exc.code, "warning" if exc.status == "not_run" else "error", exc.message, metric.name)
        for side, option in zip(sides, ("--model-null", "--source-null")):
            if reason := wrong_marker(side.source, side.null, side.words):
                job.partial = True
                job.add("NULL_AMBIGUOUS", "warning", reason, option)
    extra = {"metrics": job.done, "errors": job.errors}
    return "fail" if job.errors else "not_run" if job.partial else "pass", extra, job.details.result()
