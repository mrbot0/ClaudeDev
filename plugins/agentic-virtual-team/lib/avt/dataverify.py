"""Verifica dei dati migrati (07 §3.3, decisione Q8): due file SQLite, o due cartelle di esportazioni CSV
con intestazione, una per tabella.

Nessun collegamento a un database: l'esportazione la fa chi usa lo script. SQLite si apre in sola lettura e
come file immutabile, quindi non nasce nessun file accanto. Per ogni tabella si confrontano il numero di
righe e un'impronta che non dipende dall'ordine: la somma delle impronte delle righe, che distingue anche
una riga ripetuta al posto di un'altra. Se l'impronta è diversa e la chiave è nota, si cercano le righe
diverse. I valori non si mostrano mai: possono essere dati personali.

Un file SQLite piccolo può chiedere molto. Viste, tabelle virtuali e colonne calcolate a ogni lettura (`VIRTUAL`)
non si leggono: una sola espressione può produrre valori enormi, o durare ore senza che SQLite si possa fermare.
Per il resto ci sono un limite alla lunghezza di un valore e un tempo massimo. Prima di Python 3.11 la lunghezza
non si può limitare: lì un valore salvato può essere grande quanto il file.

I CSV si leggono qui, e non con il modulo `csv`, perché conta se un campo è tra virgolette: come in COPY, tra
virgolette è sempre testo e senza virgolette è NULL se è uguale al marcatore."""

import os
import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from hashlib import blake2b
from pathlib import Path

from avt import inputs
from avt.errors import AvtError
from avt.links import is_link
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_FILE_BYTES = 2 * 1024 ** 3
MAX_RECORD_CHARS = 64 * 1024 * 1024
MAX_VALUE_BYTES = 64 * 1024 * 1024  # un valore di SQLite
_SECONDS, _SECONDS_PER_MIB = 30, 5  # tempo massimo di lettura; un confronto normale usa meno di 1 s per MiB
MAX_SAMPLE = 1000
MAX_TABLES = 1000
_MAX_CELLS = 2_000_000  # impronte di valori tenute in memoria, per parte, per cercare le righe diverse
_MAX_NAMES = 20  # colonne elencate in un avviso
_CELL = 16  # byte dell'impronta di un valore
_BUCKETS = 1024
_MODULUS = 1 << 256
_TABLE = re.compile(r"\w[\w $.-]{0,127}")
_FIELD = re.compile(r'(?:"([^"]*(?:""[^"]*)*)"|([^",]*))(,|\Z)')
_PLAIN_KEY = re.compile(r"-?[0-9]{1,9}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_NULL = b"N"

Row = tuple[int, list[bytes]]  # (numero della riga, valori con davanti la lettera del tipo)


def _invalid(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", message, status="fail")


def _columns(names: list[str], where: str) -> list[str]:
    """I nomi delle colonne senza differenze di maiuscole: ogni motore le esporta a modo suo."""
    plain = [name.strip().casefold() for name in names]
    if not all(plain):
        raise _invalid(f"{where}: una colonna senza nome")
    if len(set(plain)) != len(plain):
        raise _invalid(f"{where}: colonne con lo stesso nome, a meno di maiuscole")
    return plain


Record = tuple[int, list[str], list[bool] | None]  # (riga, campi, quali tra virgolette: None se nessuno)


def _fields(text: str, number: int, where: str) -> Record:
    values, quoted, at = [], [], 0
    while True:
        match = _FIELD.match(text, at)
        if match is None:
            raise _invalid(f"{where}:{number}: virgolette fuori posto (un campo le ha tutte attorno e dentro raddoppiate, "
                           "o non le ha)")
        inside = match[1] is not None
        values.append(match[1].replace('""', '"') if inside else match[2])
        quoted.append(inside)
        if not match[3]:
            return number, values, quoted
        at = match.end()


def _records(path: Path, where: str) -> Iterator[Record]:
    """I record, uno alla volta. Un record finisce alla prima fine di riga con un numero pari di virgolette."""
    try:
        with open(path, encoding="utf-8-sig", errors="strict", newline="") as handle:
            number = 0
            while line := handle.readline(MAX_RECORD_CHARS):
                number += 1
                first, parts, marks, size = number, [line], line.count('"'), len(line)
                while marks % 2 and size < MAX_RECORD_CHARS and (line := handle.readline(MAX_RECORD_CHARS - size)):
                    number += 1
                    parts.append(line)
                    marks += line.count('"')
                    size += len(line)
                if size >= MAX_RECORD_CHARS:
                    raise _invalid(f"{where}:{first}: record più lungo di {MAX_RECORD_CHARS} caratteri, o virgolette non chiuse")
                if marks % 2:
                    raise _invalid(f"{where}:{first}: virgolette non chiuse")
                text = "".join(parts)
                text = text[:-2] if text.endswith("\r\n") else text[:-1] if text[-1] in "\r\n" else text
                yield _fields(text, first, where) if marks else (first, text.split(","), None)
    except UnicodeDecodeError as exc:
        raise AvtError("INPUT_UNREADABLE", f"{where}: non è testo UTF-8", status="fail") from exc
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"{where}: illeggibile", status="fail") from exc


class _Csv:
    kind = "csv"

    def __init__(self, root: Path, arg: str, null: str | None) -> None:
        self.root, self.arg, self.null = root, arg.rstrip("/\\"), null
        self.folder = inputs.resolve(root, arg, kind="dir", label="Cartella", missing_code="INPUT_NOT_FOUND")[1]
        self.start()

    def start(self) -> None:
        self.nulls = self.empties = False
        self.quoted = self.bare = False  # campi non vuoti con e senza virgolette
        self.blank: set[int] = set()  # colonne con un testo vuoto

    @property
    def ambiguous(self) -> bool:
        """Un campo vuoto è NULL o testo? Lo dice un file in cui si vedono sia il marcatore sia il testo vuoto, o in cui
        ogni campo non vuoto è tra virgolette: lì chi esporta le toglie solo ai NULL (FORCE_QUOTE *)."""
        if self.null == "":
            return self.nulls != self.empties and (self.bare or not self.quoted)
        return self.empties and not self.nulls

    @property
    def unproven(self) -> str | None:
        """Tutto è tra virgolette, con `""` e nessun NULL: chi scrive `""` anche per i NULL dà lo stesso file."""
        if self.null != "" or self.bare or not self.quoted or self.nulls or not self.blank:
            return None
        names = [self.names[i] for i in sorted(self.blank)]
        more = f" e altre {len(names) - _MAX_NAMES}" if len(names) > _MAX_NAMES else ""
        return (f"{self.where}: ci sono \"\" e nessun NULL. Il risultato vale solo se chi esporta lascia i NULL senza virgolette "
                "(PostgreSQL sì, csv.QUOTE_ALL di Python no): conta sul database di partenza i NULL di "
                f"{clip(', '.join(names[:_MAX_NAMES]))}{more}")

    def tables(self) -> list[str]:
        return sorted(path.stem for path in self.folder.glob("*.csv") if not is_link(path))

    def key(self, table: str) -> list[str]:
        return []

    def computed(self, table: str) -> list[str]:
        return []

    def close(self) -> None:
        pass

    def read(self, table: str) -> tuple[list[str], Iterator[Row]]:
        where = clip(f"{self.arg}/{table}.csv")
        path = inputs.resolve(self.root, str(self.folder / f"{table}.csv"), kind="file", label="Esportazione",
                              missing_code="INPUT_NOT_FOUND")[1]
        if path.stat().st_size > MAX_FILE_BYTES:
            raise AvtError("INPUT_TOO_LARGE", f"{where} supera {MAX_FILE_BYTES} byte", status="fail")
        records = _records(path, where)
        header = next(records, None)
        if header is None or header[1] == [""]:
            raise _invalid(f"{where}: manca la riga d'intestazione")
        names = header[1]
        if len(names) == 1 and re.search(r"[;\t|]", names[0]):
            raise _invalid(f"{where}: il separatore deve essere la virgola")
        self.where, self.names = where, _columns(names, where)
        return self.names, self._rows(records, len(names), where)

    def _rows(self, records: Iterator[Record], width: int, where: str) -> Iterator[Row]:
        null = self.null
        for number, row, quoted in records:
            if len(row) != width:
                raise _invalid(f"{where}:{number}: {len(row)} campi invece di {width}")
            if not self.bare:
                if quoted is None:
                    self.bare = any(row)
                else:
                    self.bare = any(value and not inside for value, inside in zip(row, quoted))
                    self.quoted = self.quoted or any(value and inside for value, inside in zip(row, quoted))
            out = [b"T" + value.encode("utf-8", "surrogatepass") for value in row]
            if null is not None and null in row:
                for i, value in enumerate(row):
                    if value == null and not (quoted and quoted[i]):
                        out[i] = _NULL
                        self.nulls = True
            if b"T" in out:
                self.empties = True
                if len(self.blank) < width:
                    self.blank.update(i for i, value in enumerate(out) if value == b"T")
            yield number, out


def _encoded(value) -> bytes:
    if value is None:
        return _NULL
    if isinstance(value, tuple):  # testo, dal `text_factory`
        return b"T" + value[0]
    if isinstance(value, bytes):
        return b"B" + value
    return (b"I" if isinstance(value, int) else b"F") + repr(value).encode()


def _zeroed(journal: Path) -> bool:
    try:
        with open(journal, "rb") as handle:
            return not any(handle.read(28))
    except OSError:
        return False


class _Sqlite:
    kind = "sqlite"
    ambiguous = False
    unproven = None

    def start(self) -> None:
        pass

    def __init__(self, root: Path, arg: str) -> None:
        self.arg = clip(arg)
        path = inputs.resolve(root, arg, kind="file", label="File SQLite", missing_code="INPUT_NOT_FOUND")[1]
        if path.stat().st_size > MAX_FILE_BYTES:
            raise AvtError("INPUT_TOO_LARGE", f"{self.arg} supera {MAX_FILE_BYTES} byte", status="fail")
        with open(path, "rb") as handle:
            if handle.read(16) != b"SQLite format 3\x00":
                raise _invalid(f"{self.arg}: non è un file SQLite")
        for suffix in ("-wal", "-journal"):
            extra = path.with_name(path.name + suffix)
            # con journal_mode=PERSIST una transazione chiusa lascia il file, con l'intestazione azzerata
            if extra.exists() and extra.stat().st_size and (suffix == "-wal" or not _zeroed(extra)):
                raise _invalid(f"{self.arg}{suffix} contiene modifiche non ancora nel file: chiudi il programma che lo usa, "
                               "o fai una copia con .backup")
        try:
            self.connection = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
        except sqlite3.Error as exc:
            raise _invalid(f"{self.arg}: file SQLite non leggibile") from exc
        self.size = path.stat().st_size
        self.allow(self.size)
        try:
            if hasattr(self.connection, "setlimit"):  # Python 3.11
                self.connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
            self.connection.set_progress_handler(self._expired, 1000)
            self.connection.execute("PRAGMA trusted_schema=OFF")
            # le viste e le tabelle virtuali calcolano i dati: non sono dati migrati
            self.names = {name.casefold(): name for name, sql in self.connection.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'table'")
                if not name.startswith("sqlite_") and not str(sql).upper().startswith("CREATE VIRTUAL")}
        except (sqlite3.Error, UnicodeError, MemoryError) as exc:
            self.connection.close()
            raise self._refused(exc, self.arg, "file SQLite danneggiato") from exc
        self.connection.text_factory = lambda data: (data,)

    def allow(self, size: int) -> None:
        """Da qui parte il tempo massimo, per leggere `size` byte."""
        self.seconds = _SECONDS + _SECONDS_PER_MIB * size / 1024 ** 2
        self.deadline = time.monotonic() + self.seconds

    def _expired(self) -> bool:
        return time.monotonic() > self.deadline

    def _refused(self, exc: Exception, where: str, otherwise: str) -> AvtError:
        """L'errore da dare: quale limite è stato superato, o `otherwise`."""
        if self._expired():
            reason = (f"lettura fermata dopo {self.seconds:.0f} secondi, il massimo per file di questa grandezza. Verifica "
                      "l'integrità del file, o esporta le tabelle in CSV")
        elif isinstance(exc, sqlite3.DataError):  # SQLITE_TOOBIG
            reason = f"un valore supera {MAX_VALUE_BYTES} byte: va confrontato a parte"
        elif isinstance(exc, MemoryError):
            reason = "la memoria non basta per leggere una riga"
        else:
            return _invalid(f"{where}: {otherwise}")
        return AvtError("INPUT_TOO_LARGE", f"{where}: {reason}", status="fail")

    def close(self) -> None:
        self.connection.close()

    def tables(self) -> list[str]:
        return sorted(self.names.values())

    def _quoted(self, table: str) -> str:
        if table.casefold() not in self.names:
            raise AvtError("INPUT_NOT_FOUND", f"{self.arg}: tabella {clip(table)} assente (viste e tabelle virtuali non "
                           "valgono)", status="fail")
        return '"' + self.names[table.casefold()].replace('"', '""') + '"'

    def _info(self, table: str) -> list[tuple[str, int, bool]]:
        """(nome, posizione nella chiave primaria, calcolata a ogni lettura) di ogni colonna."""
        name = self._quoted(table)
        try:
            # 2 è VIRTUAL; una colonna STORED (3) sta nel file come le altre
            return [(row[1][0].decode("utf-8"), row[5], row[6] == 2)
                    for row in self.connection.execute(f"PRAGMA table_xinfo({name})")]
        except (sqlite3.Error, UnicodeError, MemoryError) as exc:
            raise self._refused(exc, f"{self.arg}, tabella {clip(table)}", "non leggibile") from exc

    def key(self, table: str) -> list[str]:
        return [name.casefold() for name, place, _ in sorted(self._info(table), key=lambda column: column[1]) if place]

    def computed(self, table: str) -> list[str]:
        return [name.strip().casefold() for name, _, virtual in self._info(table) if virtual]

    def read(self, table: str) -> tuple[list[str], Iterator[Row]]:
        where = f"{self.arg}, tabella {clip(table)}"
        # con il prefisso, un nome sbagliato è un errore e non un testo
        columns = ", ".join('t."' + name.replace('"', '""') + '"' for name, _, virtual in self._info(table) if not virtual)
        try:
            cursor = self.connection.execute(f"SELECT {columns} FROM {self._quoted(table)} AS t")
        except (sqlite3.Error, MemoryError) as exc:
            raise self._refused(exc, where, "non leggibile") from exc
        return _columns([item[0] for item in cursor.description], where), self._rows(cursor, where)

    def _rows(self, cursor: sqlite3.Cursor, where: str) -> Iterator[Row]:
        try:
            for number, row in enumerate(cursor, 1):
                if self._expired():  # poche righe molto grandi: SQLite fa pochi passi
                    raise sqlite3.OperationalError("interrupted")
                yield number, [_encoded(value) for value in row]
        except (sqlite3.Error, MemoryError) as exc:
            raise self._refused(exc, where, "dati danneggiati") from exc


Source = _Csv | _Sqlite

# ------------------------------------------------------------------ confronto


def _digest(values: list[bytes]) -> bytes:
    """Impronta di una riga: la lunghezza davanti a ogni valore impedisce che passi da una colonna all'altra."""
    out = blake2b(digest_size=32)
    for value in values:
        out.update(len(value).to_bytes(8, "big"))
        out.update(value)
    return out.digest()


@dataclass
class _Sum:
    rows: int
    total: int
    buckets: list[int]


def _picked(source: Source, table: str, columns: list[str], key: list[str]) -> Iterator[tuple[int, list[bytes], bytes]]:
    """(numero, valori nell'ordine di `columns`, impronta della chiave)."""
    names, rows = source.read(table)
    where = {name: i for i, name in enumerate(names)}
    order, keys = [where[name] for name in columns], [where[name] for name in key]
    for number, values in rows:
        yield number, [values[i] for i in order], _digest([values[i] for i in keys]) if keys else b"\0\0"


def _bucket(key: bytes) -> int:
    return int.from_bytes(key[:2], "big") % _BUCKETS


def _sum(source: Source, table: str, columns: list[str], key: list[str]) -> _Sum:
    count, buckets = 0, [0] * _BUCKETS
    for _, values, mark in _picked(source, table, columns, key):
        count += 1
        buckets[_bucket(mark)] += int.from_bytes(_digest(values), "big")
    return _Sum(count, sum(buckets) % _MODULUS, [value % _MODULUS for value in buckets])


def _collect(source: Source, table: str, columns: list[str], key: list[str], wanted: set[int]
             ) -> tuple[dict[bytes, tuple[int, str, bytes]], bool, bool]:
    """({impronta della chiave: (numero, chiave da mostrare, impronte dei valori)}, chiavi ripetute, fermata)."""
    found: dict[bytes, tuple[int, str, bytes]] = {}
    repeated = False
    at = [columns.index(name) for name in key]
    for number, values, mark in _picked(source, table, columns, key):
        if _bucket(mark) not in wanted:
            continue
        if mark in found:
            repeated = True
            continue
        if len(found) * len(columns) >= _MAX_CELLS:
            return found, repeated, True
        parts = [values[i][1:].decode("utf-8", "replace") for i in at]
        shown = f"chiave {', '.join(parts)}" if all(map(_PLAIN_KEY.fullmatch, parts)) else "chiave non mostrata"
        found[mark] = number, shown, b"".join(blake2b(v, digest_size=_CELL).digest() for v in values)
    return found, repeated, False


class _Verify:
    def __init__(self, source: Source, target: Source, sample: int) -> None:
        self.source, self.target, self.sample = source, target, sample
        self.details = CappedDetails()
        self.errors = 0
        self.partial = False

    def error(self, code: str, message: str, table: str) -> None:
        self.errors += 1
        self.details.add(Detail(code, "error", message, clip(table)))

    def warn(self, code: str, message: str, table: str | None) -> None:
        self.details.add(Detail(code, "warning", message, table and clip(table)))

    def table(self, name: str, key: list[str]) -> dict:
        old, new = self.source.read(name)[0], self.target.read(name)[0]
        key = key or self.source.key(name)
        for column in key:
            if column not in old:
                raise _invalid(f"--key: la tabella {clip(name)} non ha la colonna {clip(column)}, o la calcola")
        virtual, other = self.source.computed(name), self.target.computed(name)
        before, after = {*old, *virtual}, {*new, *other}
        missing = [column for column in [*old, *virtual] if column not in after]
        extra = [column for column in [*new, *other] if column not in before]
        skipped = sorted({*virtual, *other} & before & after)
        if missing:
            self.error("COLUMN_MISSING", f"Colonne assenti nella destinazione: {clip(', '.join(missing))}", name)
        if extra:
            self.warn("SCHEMA_EXTRA", f"Colonne non confrontate, la partenza non le ha: {clip(', '.join(extra))}", name)
        if skipped:
            self.partial = True
            self.warn("COLUMN_NOT_COMPARED", f"Colonne calcolate a ogni lettura, non confrontate: {clip(', '.join(skipped))}. "
                      "Controlla che l'espressione sia la stessa, o esporta le tabelle in CSV", name)
        stored = set(new)
        columns = [column for column in old if column in stored]
        key = [] if missing or not stored.issuperset(key) else key
        self.source.start()
        self.target.start()
        a, b = _sum(self.source, name, columns, key), _sum(self.target, name, columns, key)
        same = None if missing else (a.rows, a.total) == (b.rows, b.total) and (None if skipped else True)
        if a.rows != b.rows:
            self.error("ROW_COUNT_MISMATCH", f"{a.rows} righe nella partenza, {b.rows} nella destinazione", name)
        if not missing and (self.source.ambiguous or self.target.ambiguous):
            self.partial = True
            self.warn("NULL_AMBIGUOUS", "Un campo vuoto può essere NULL o testo vuoto: nel file non si vedono sia NULL sia testo "
                      "vuoto. Riesporta con tutti i valori tra virgolette tranne i NULL (in PostgreSQL FORCE_QUOTE *) e usa "
                      "--null ''", name)
            same = same and None
        for message in filter(None, (self.source.unproven, self.target.unproven)):
            self.warn("NULL_NOT_PROVEN", message, name)
        if same is False:
            if a.rows == b.rows:
                self.error("CHECKSUM_MISMATCH", "Stesso numero di righe, contenuto diverso" + (
                    "" if key else ": indica --key per sapere quali"), name)
            if key and self.sample:
                self.rows(name, columns, key, [i for i in range(_BUCKETS) if a.buckets[i] != b.buckets[i]],
                          max(a.rows, b.rows))
        elif same and not a.rows:
            self.warn("TABLE_EMPTY", "Nessuna riga in entrambe: il confronto non dimostra nulla", name)
        return {"table": clip(name), "source_rows": a.rows, "target_rows": b.rows, "same": same}

    def rows(self, name: str, columns: list[str], key: list[str], different: list[int], rows: int) -> None:
        # in ogni gruppo diverso c'è almeno una riga diversa: bastano tanti gruppi quante righe da mostrare, e non più di
        # quanti ne stanno in metà della memoria concessa
        fit = max(1, _MAX_CELLS * _BUCKETS // (2 * max(1, rows * len(columns))))
        wanted = set(different[:min(self.sample, fit)])
        old, twice, cut = _collect(self.source, name, columns, key, wanted)
        new, again, stopped = _collect(self.target, name, columns, key, wanted)
        if twice or again:
            self.warn("KEY_DUPLICATE", f"La chiave ({clip(', '.join(key))}) non è unica: le righe diverse non si possono "
                      "abbinare", name)
            return
        if cut or stopped:
            self.warn("SAMPLE_INCOMPLETE", f"Oltre {_MAX_CELLS} valori nei gruppi diversi: righe non abbinate", name)
            return
        if len(wanted) < min(self.sample, len(different)):
            self.warn("SAMPLE_INCOMPLETE", f"Tabella troppo grande per --sample {self.sample}: righe diverse cercate in "
                      f"{len(wanted)} gruppi su {len(different)}", name)
        shown = 0
        for mark in [*old, *(m for m in new if m not in old)]:
            a, b = old.get(mark), new.get(mark)
            if a and b and a[2] == b[2]:
                continue
            if shown == self.sample:
                break
            shown += 1
            if a and b:
                changed = [column for i, column in enumerate(columns)
                           if a[2][i * _CELL:(i + 1) * _CELL] != b[2][i * _CELL:(i + 1) * _CELL]]
                message = f"righe {a[0]} e {b[0]}: valori diversi in {clip(', '.join(changed))}"
            else:
                message = f"riga {a[0]} assente nella destinazione" if a else f"riga {b[0]} in più nella destinazione"
            self.error("SAMPLE_MISMATCH", f"{(a or b)[1]}, {message}", name)


def _names(value: str) -> list[str]:
    names = [name.strip() for name in value.split(",")]
    if not all(map(_TABLE.fullmatch, names)) or len({n.casefold() for n in names}) != len(names) or len(names) > MAX_TABLES:
        raise AvtError("ARGS_INVALID", "--tables: nomi di tabella senza ripetizioni, separati da virgole")
    return names


def _keys(values: list[str], tables: list[str]) -> dict[str, list[str]]:
    keys: dict[str, list[str]] = {}
    known = {name.casefold() for name in tables}
    for value in values:
        table, equal, columns = value.partition("=")
        table = table.strip().casefold()
        names = [name.strip().casefold() for name in columns.split(",")]
        if not equal or table not in known or table in keys or not all(names) or len(set(names)) != len(names):
            raise AvtError("ARGS_INVALID", f"--key: una volta per tabella, nella forma tabella=colonna[,colonna]: {clip(value)}")
        keys[table] = names
    return keys


def _path(root: Path, arg: str) -> Path:
    return inputs.resolve(root, arg, kind="any", label="Dati", missing_code="INPUT_NOT_FOUND")[1]


def open_source(root: Path, arg: str, null: str | None) -> Source:
    """Un file SQLite o una cartella di CSV, da chiudere con `close`. Lo usano anche `datatests` e `reconcile`."""
    path = _path(root, arg)
    return _Csv(root, arg, null) if path.is_dir() else _Sqlite(root, arg)


def verify(root: Path, source: str, target: str, tables: str, sample: int, null: str | None, keys: list[str]
           ) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi) del confronto delle tabelle indicate."""
    names = _names(tables)
    wanted = _keys(keys, names)
    if not 0 <= sample <= MAX_SAMPLE:
        raise AvtError("ARGS_INVALID", f"--sample: da 0 a {MAX_SAMPLE}")
    if os.path.samefile(_path(root, source), _path(root, target)):
        raise AvtError("ARGS_INVALID", "--source e --target sono gli stessi dati: il confronto non dimostrerebbe nulla")
    with closing(open_source(root, source, null)) as old, closing(open_source(root, target, null)) as new:
        if old.kind != new.kind:
            raise _invalid("Partenza e destinazione devono essere due file SQLite o due cartelle di file CSV")
        if isinstance(old, _Sqlite) and isinstance(new, _Sqlite):
            for side in (old, new):  # un solo tempo massimo, per tutte le tabelle di entrambi
                side.allow(old.size + new.size)
        run, done = _Verify(old, new, sample), []
        for name in names:
            try:
                done.append(run.table(name, wanted.get(name.casefold(), [])))
            except AvtError as exc:
                run.error(exc.code, exc.message, name)
        chosen = {name.casefold() for name in names}
        had = old.tables()
        left = [name for name in had if name.casefold() not in chosen]
        chosen.update(name.casefold() for name in had)
        added = [name for name in new.tables() if name.casefold() not in chosen]
    if left:
        run.warn("TABLES_NOT_COMPARED", f"{len(left)} tabelle della partenza non confrontate: {clip(', '.join(left))}", None)
    if added:
        run.warn("SCHEMA_EXTRA", f"{len(added)} tabelle solo nella destinazione: {clip(', '.join(added))}", None)
    extra = {"kind": old.kind, "tables": done, "errors": run.errors}
    nothing = not any(item["source_rows"] or item["target_rows"] for item in done)
    return "fail" if run.errors else "not_run" if run.partial or nothing else "pass", extra, run.details.result()
