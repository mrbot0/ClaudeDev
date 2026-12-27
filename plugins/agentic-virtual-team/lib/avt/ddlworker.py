"""Processo figlio di `ddl.py`: crea le istruzioni di uno schema in SQLite in memoria.

    python -I ddlworker.py <istruzioni.json>

Sta in un processo a parte perché un'espressione costosa in un vincolo o in un indice non si può
interrompere dall'interno: il padre lo chiude allo scadere del tempo. Solo libreria standard: con `-I`
la cartella `lib` non è importabile. Un *authorizer* nega file, impostazioni ed estensioni anche se una
di quelle istruzioni superasse l'elenco chiuso di `ddl.py`."""

import json
import re
import sqlite3
import sys

MAX_ERRORS = 1000
_MAX_PAGES = 16_384  # 64 MiB: uno schema non contiene dati
_MAX_HEAP = 256 * 1024 * 1024
_MAX_VALUE = 10_000_000
_RENAME = re.compile(r'RENAME\s+TO\s+(?:"([^"]+)"|\[([^\]]+)\]|`([^`]+)`|(\w+))\s*;?\s*\Z', re.I)
_ALLOWED = {getattr(sqlite3, "SQLITE_" + name) for name in (
    "CREATE_INDEX", "CREATE_TABLE", "CREATE_TRIGGER", "CREATE_VIEW", "DROP_INDEX", "DROP_TABLE",
    "DROP_TRIGGER", "DROP_VIEW", "ALTER_TABLE", "TRANSACTION", "INSERT", "UPDATE", "DELETE", "READ",
    "SELECT", "FUNCTION", "RECURSIVE", "REINDEX")}  # le scritture servono a SQLite per il catalogo
_NAMED = {sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_VIEW}
_FORBIDDEN_FUNCTIONS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}


def _lower(name) -> str:
    """Come SQLite: solo le lettere ASCII."""
    return str(name).encode("utf-8", "replace").lower().decode("utf-8")


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class _Schema:
    def __init__(self) -> None:
        self.errors: list[list] = []
        self.error_total = 0
        self.lines: dict[str, int] = {}
        self.line = 1
        self.guarded = False
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.quotes = hasattr(sqlite3, "SQLITE_DBCONFIG_DQS_DDL")  # Python 3.12
        if self.quotes:  # un nome tra virgolette sbagliato non diventa una stringa
            self.db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DDL, False)
            self.db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
        for pragma in ("temp_store = MEMORY", "trusted_schema = OFF", f"max_page_count = {_MAX_PAGES}",
                       f"hard_heap_limit = {_MAX_HEAP}"):
            self.rows(f"PRAGMA {pragma}")
        if hasattr(self.db, "setlimit"):  # Python 3.11
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_VALUE)
        self.db.set_authorizer(self._authorize)

    def rows(self, sql: str) -> list[tuple]:
        return self.db.execute(sql).fetchall()

    def _authorize(self, action, first, second, *_):
        if not self.guarded:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_PRAGMA and first == "quick_check":
            return sqlite3.SQLITE_OK  # lo lancia SQLite da sé: `ADD COLUMN ... CHECK`, tabelle STRICT
        if action not in _ALLOWED or (action == sqlite3.SQLITE_FUNCTION
                                      and _lower(second) in _FORBIDDEN_FUNCTIONS):
            return sqlite3.SQLITE_DENY
        if action in _NAMED:
            self.lines[_lower(first)] = self.line
        return sqlite3.SQLITE_OK

    def error(self, line: int, message: str) -> None:
        self.error_total += 1
        if len(self.errors) < MAX_ERRORS:
            self.errors.append([line, message[:1000]])

    def execute(self, line: int, sql: str) -> None:
        self.line, self.guarded = line, True
        try:
            self.db.execute(sql).close()
        except MemoryError:
            self.error(line, "troppa memoria: uno schema non esegue calcoli")
        except (sqlite3.Error, sqlite3.Warning, ValueError) as exc:  # ValueError: carattere NUL
            message = str(exc)
            if "not authorized" in message or "prohibited" in message:
                message += ": istruzione non ammessa in uno schema (file, estensioni, impostazioni)"
            self.error(line, message)
        else:
            renamed = _RENAME.search(sql, max(0, len(sql) - 1000)) if re.match(r"\s*ALTER\b", sql, re.I) else None
            if renamed:
                self.lines[_lower(next(g for g in renamed.groups() if g))] = line
        finally:
            self.guarded = False

    def references(self, objects: list[tuple[str, str]]) -> None:
        """SQLite accetta una chiave esterna o una vista verso ciò che non esiste: si controlla qui."""
        tables = {_lower(name) for kind, name in objects if kind == "table"}
        keys: dict[str, list[set[str]]] = {}
        for kind, name in objects:
            line = self.lines.get(_lower(name), 1)
            if kind == "view":
                try:
                    self.rows(f"EXPLAIN SELECT * FROM {_quoted(name)}")
                except (sqlite3.Error, MemoryError) as exc:
                    self.error(line, f"vista {name}: {exc or 'troppa memoria'}")
            if kind != "table":
                continue
            foreign: dict[int, tuple[str, list]] = {}
            for number, _, target, _, column, *_ in self.rows(f"PRAGMA foreign_key_list({_quoted(name)})"):
                foreign.setdefault(number, (target, []))[1].append(column)
            for target, columns in foreign.values():
                key = _lower(target)
                if key not in tables:
                    self.error(line, f"{name}: chiave esterna verso una tabella inesistente: {target}")
                    continue
                if key not in keys:
                    keys[key] = self._keys(target)
                wanted = {_lower(c) for c in columns}
                if (len(keys[key][0]) != len(columns) if None in columns else wanted not in keys[key]):
                    self.error(line, f"{name}: la chiave esterna verso {target} non punta alla chiave "
                                     "primaria né a colonne UNIQUE")

    def _keys(self, table: str) -> list[set[str]]:
        """Le colonne della chiave primaria, poi quelle di ogni indice unico non parziale."""
        found = [{_lower(row[1]) for row in self.rows(f"PRAGMA table_info({_quoted(table)})") if row[5]}]
        for _, index, unique, _, partial in self.rows(f"PRAGMA index_list({_quoted(table)})"):
            if unique and not partial:
                found.append({_lower(row[2]) for row in self.rows(f"PRAGMA index_info({_quoted(index)})")})
        return found


def compile_schema(statements: list) -> dict:
    schema = _Schema()
    try:
        for line, sql in statements:
            schema.execute(line, sql)
        objects = schema.rows("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite!_%' ESCAPE '!'")
        schema.references(objects)
    finally:
        schema.db.close()
    return {"version": sqlite3.sqlite_version, "quotes": schema.quotes, "objects": len(objects),
            "errors": schema.errors, "error_total": schema.error_total}


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as source:
        print(json.dumps(compile_schema(json.load(source))))
