"""Costrutti del dialetto di partenza rimasti in file `.sql`, con la conversione per PostgreSQL (07 §3.3,
decisione Q7), e lettura dell'SQL in elementi per `schemadiff`.

Il testo si divide con il lettore di `migrations`, esteso a Oracle, Db2 e SQLite. Un costrutto che in
PostgreSQL non esiste è un errore; uno che si scrive uguale ma significa altro è un avviso, perché dopo la
conversione può essere giusto. L'SQL già convertito (`converted`) si legge con le regole di PostgreSQL, corpi
`$$` compresi: ciò che lì è valido diventa un avviso, il resto è rimasto indietro. Commenti e testi
tra apici non contano. L'SQL dentro il codice, quello
composto durante l'esecuzione e i file non leggibili si dichiarano, e l'esito è `not_run`."""

import os
import re
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from avt import inputs, migrations
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.repoindex import EXCLUDED_DIRS, LANGUAGES
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

DIALECTS = ("oracle", "mssql", "mysql", "db2")
LEXERS = (*DIALECTS, "postgres", "sqlite")
MAX_ENTRIES = 10_000
_MAX_LISTED = 200
WORD, NAME, TEXT, VARIABLE = migrations._WORD, migrations._NAME, migrations._TEXT, migrations._VARIABLE
LITERALS = migrations._LITERALS
_NO_NAME = "#"  # chiave di confronto per ciò che non è una parola né un simbolo

Token = tuple[str, int, str, int]  # (parola in maiuscolo o simbolo, tipo, testo, posizione)

# ------------------------------------------------------------------ lettura


class _Reader(migrations._Lexer):
    """Il lettore di SQL Server con le regole di Oracle, Db2 e SQLite."""

    def __init__(self, text: str, dialect: str) -> None:
        super().__init__(text, "sqlserver", ("", 0))
        self.rules = dialect

    def _is_go(self, last: int, start: int, end: int) -> bool:
        return False

    def _comment_end(self, pos: int) -> int:
        if self.rules == "db2":
            return super()._comment_end(pos)
        end = self.text.find("*/", pos + 2)  # Oracle e SQLite non annidano i commenti
        return end + 2 if end >= 0 else -1

    def _special(self, pos: int) -> tuple[int, Token | None]:
        text, c = self.text, self.text[pos]
        if c == "'" and self.rules == "oracle" and re.search(r"(?<![\w$#])[nN]?[qQ]\Z", text[max(0, pos - 3):pos]):
            mark = text[pos + 1:pos + 2]  # q'[l'ora]'
            end = text.find({"[": "]", "(": ")", "{": "}", "<": ">"}.get(mark, mark) + "'", pos + 2) if mark else -1
            return (end + 2 if end >= 0 else -1), ("", TEXT, text[pos + 2:end], pos)
        if c == "`" and self.rules == "sqlite":
            end = migrations._closing(text, pos + 1, "`", False)
            return (end + 1 if end >= 0 else -1), ("", NAME, text[pos + 1:end], pos)
        if c == "[" and self.rules != "sqlite":
            return pos + 1, (c, migrations._OTHER, c, pos)
        return super()._special(pos)


@dataclass
class Reading:
    statements: list[list[Token]]
    broken: int | None  # posizione di ciò che non si chiude
    notes: list[tuple[int, str, str]]  # (posizione, codice, messaggio)
    conditional: bool  # commenti `/*! ... */` di MySQL, letti come codice


def read(text: str, dialect: str) -> Reading:
    """Le istruzioni di `text`, ognuna una lista di elementi. I commenti condizionali di MySQL si leggono come
    li esegue MySQL, qualunque sia la versione."""
    if dialect in ("oracle", "db2", "sqlite"):
        lexer = _Reader(text, dialect)
    else:
        lexer = migrations._Lexer(text, "sqlserver" if dialect == "mssql" else dialect, ("mysql", 99_999))
    found = list(lexer.statements())
    return Reading(found, lexer.broken, lexer.notes, bool(lexer.seen))


class Lines:
    def __init__(self, text: str) -> None:
        self.starts = [m.start() for m in re.finditer("\n", text)]

    def at(self, position: int) -> int:
        return bisect_right(self.starts, position - 1) + 1


def read_file(root: Path, arg: str) -> tuple[str, str]:
    """(etichetta, testo) di un file SQL in UTF-8, con le fini riga ridotte a `\\n`."""
    path, text = inputs.read_text(root, arg, label="File SQL", missing_code="INPUT_NOT_FOUND", errors="strict",
                                  raw_newlines=True)
    text = text.replace("\r\n", "\n")
    if "\r" in text or "\x00" in text:
        raise AvtError("INPUT_UNREADABLE", f"File SQL con ritorni a capo isolati o caratteri NUL: salvalo in UTF-8 con "
                       f"LF: {clip(arg)}", status="fail")
    return clip(rel_posix(inputs.locate(root, arg, label="File SQL")[0], path)), text


# ------------------------------------------------------------------ regole


@dataclass(frozen=True)
class _Rule:
    keys: tuple[str, ...]
    label: str
    hint: str
    severity: str = "error"
    kind: str = "sequence"  # `function`: chiamata; `type`: solo dove sta un tipo
    after: frozenset = frozenset()  # se non vuoto, l'elemento prima deve essere uno di questi
    never_after: frozenset = frozenset({"."})
    not_next: tuple[str, ...] = ()
    args: tuple[int, int] = (0, 1 << 30)
    valid: bool = False  # in PostgreSQL si può scrivere: nell'SQL convertito è solo un avviso


_NOT_A_CALL = frozenset({".", "FUNCTION", "PROCEDURE", "INTO", "TABLE", "INDEX", "VIEW", "TRIGGER"})


def _functions(rows: dict[str, str], **kw) -> list[_Rule]:
    kw.setdefault("never_after", _NOT_A_CALL)
    return [_Rule((name, "("), f"{name}(", hint, kind="function", **kw)
            for names, hint in rows.items() for name in names.split()]


def _types(rows: dict[str, str], **kw) -> list[_Rule]:
    return [_Rule((name,), name, hint, kind="type", **kw) for names, hint in rows.items() for name in names.split()]


def _sequences(rows: dict[str, str], **kw) -> list[_Rule]:
    return [_Rule(tuple(keys.split()), keys, hint, **kw) for keys, hint in rows.items()]


_MORE = {
    "REGEXP_REPLACE": "in PostgreSQL sostituisce solo la prima occorrenza: per tutte serve l'opzione 'g'",
    "GREATEST LEAST": "in PostgreSQL un NULL si salta, qui rende NULL il risultato"}
_REMOVE = "togli: in PostgreSQL non serve"
_RULES: dict[str, list[_Rule]] = {
    "oracle": [
        *_functions({
            "NVL": "COALESCE(a, b)", "NVL2": "CASE WHEN a IS NOT NULL THEN b ELSE c END",
            "INSTR": "strpos(testo, parte); con la posizione di partenza serve una funzione",
            "LISTAGG WM_CONCAT": "string_agg(x, ',' ORDER BY ...)", "ADD_MONTHS": "d + make_interval(months => n), "
            "ma l'ultimo giorno del mese non resta l'ultimo", "MONTHS_BETWEEN": "extract su age(a, b)",
            "LAST_DAY": "date_trunc('month', d) + interval '1 month - 1 day'", "SYS_GUID": "gen_random_uuid()",
            "SYS_CONTEXT USERENV": "current_setting(...) o current_user", "EMPTY_CLOB EMPTY_BLOB":
            "testo o bytea vuoti", "RAWTOHEX": "encode(x, 'hex')",
            "HEXTORAW": "decode(x, 'hex')"}),
        *_functions({"REGEXP_LIKE": "x ~ 'modello', o regexp_like da PostgreSQL 15: opzioni e classi di caratteri cambiano"},
                    valid=True),
        *_functions(_MORE, severity="warning", valid=True),
        *_functions({"REPLACE": "replace(testo, parte, ''): in PostgreSQL il terzo argomento è obbligatorio"}, args=(2, 2)),
        *_functions({"DECODE": "CASE WHEN a IS NOT DISTINCT FROM b ... END (DECODE considera uguali due NULL)"}, args=(3, 1 << 30)),
        *_functions({"TO_NUMBER": "x::numeric, o to_number(x, formato)"}, args=(1, 1)),
        *_functions({"TRUNC": "su una data date_trunc('day', d); su un numero resta trunc",
                     "TO_DATE": "in PostgreSQL perde l'ora: to_timestamp(x, formato)",
                     "SUBSTR": "con posizione zero o negativa il risultato cambia"}, severity="warning"),
        *_types({"VARCHAR2 NVARCHAR2": "varchar(n): in Oracle n può essere in byte", "NUMBER": "numeric(p,s), oppure "
                 "integer o bigint se la scala è 0", "BINARY_FLOAT": "real", "BINARY_DOUBLE": "double precision",
                 "CLOB NCLOB": "text", "BLOB": "bytea", "RAW": "bytea", "LONG": "text o bytea", "BFILE": "percorso in text",
                 "PLS_INTEGER BINARY_INTEGER": "integer", "UROWID": "nessun equivalente stabile: usa la chiave"}),
        *_types({"DATE": "in Oracle contiene l'ora: timestamp(0), salvo prova contraria"}, severity="warning"),
        *_sequences({
            "SYSDATE": "date_trunc('second', LOCALTIMESTAMP), o clock_timestamp() se conta l'ora reale: LOCALTIMESTAMP(0) "
            "arrotonda", "SYSTIMESTAMP": "clock_timestamp()",
            "ROWNUM": "LIMIT, o row_number() OVER (...)", "MINUS": "EXCEPT", "CONNECT BY": "WITH RECURSIVE",
            "CONNECT_BY_ROOT": "WITH RECURSIVE", "SYS_CONNECT_BY_PATH": "WITH RECURSIVE",
            "( + )": "LEFT o RIGHT JOIN", ". NEXTVAL": "nextval('sequenza')", ". CURRVAL": "currval('sequenza')",
            "FROM DUAL": "togli FROM DUAL", "EXECUTE IMMEDIATE": "EXECUTE", "BULK COLLECT": "array_agg, o un ciclo FOR",
            "FORALL": "una sola INSERT o UPDATE su insiemi", "PACKAGE BODY": "uno schema con funzioni",
            "CREATE PACKAGE": "uno schema con funzioni", "REPLACE PACKAGE": "uno schema con funzioni",
            "SYNONYM": "una vista, o search_path", "NOCACHE": _REMOVE, "NOCYCLE": "NO CYCLE", "NOLOGGING": _REMOVE,
            "PCTFREE": _REMOVE, "INITRANS": _REMOVE, "STORAGE (": _REMOVE, "PRAGMA": "nessun equivalente diretto",
            "DBMS_OUTPUT": "RAISE NOTICE"}),
        _Rule(("ROWID",), "ROWID", "nessun equivalente stabile: usa la chiave", never_after=frozenset(), valid=True),
        _Rule(("LEVEL",), "LEVEL", "un contatore nella WITH RECURSIVE", never_after=frozenset({".", "ISOLATION"}), valid=True),
        _Rule((":", "NEW"), "due punti NEW", "NEW, in una funzione di trigger"),
        _Rule((":", "OLD"), "due punti OLD", "OLD, in una funzione di trigger"),
    ],
    "mssql": [
        *(_Rule((*before, "TOP"), "TOP", "LIMIT n in fondo; WITH TIES diventa FETCH FIRST n ROWS WITH TIES")
          for before in (("SELECT",), ("DISTINCT",), ("ALL",), ("DELETE",), ("UPDATE",), ("INSERT",),
                         ("MERGE",))),
        *_functions({
            "ISNULL": "COALESCE(a, b), ma ISNULL tronca al tipo del primo argomento", "LEN": "length(rtrim(x)): LEN non "
            "conta gli spazi finali", "DATALENGTH": "octet_length(x)", "CHARINDEX": "strpos(testo, parte): argomenti "
            "invertiti", "PATINDEX": "strpos per un testo fisso; altrimenti regexp_instr, da PostgreSQL 15, con "
            "il modello riscritto: PATINDEX usa i caratteri jolly di LIKE", "DATEADD": "d + interval '...'",
            "DATEDIFF": "differenza calcolata a mano: DATEDIFF conta i confini attraversati", "DATEPART DATENAME":
            "extract(campo FROM d) o to_char; il giorno della settimana dipende da DATEFIRST", "GETDATE": "LOCALTIMESTAMP(3)",
            "SYSDATETIME": "LOCALTIMESTAMP", "GETUTCDATE SYSUTCDATETIME": "now() AT TIME ZONE 'UTC'", "CONVERT TRY_CONVERT":
            "CAST, o to_char con il formato dello stile", "TRY_CAST": "una funzione che gestisce l'errore", "IIF": "CASE",
            "STUFF": "overlay(...)", "NEWID NEWSEQUENTIALID": "gen_random_uuid()", "SCOPE_IDENTITY": "RETURNING",
            "OBJECT_ID": "to_regclass('nome')", "PIVOT": "aggregati con FILTER", "UNPIVOT": "CROSS JOIN LATERAL (VALUES ...)",
            "OPTION": "togli i suggerimenti", "EOMONTH": "date_trunc('month', d) + interval '1 month - 1 day'", "CHOOSE": "CASE",
            "ISNUMERIC ISDATE": "una funzione che prova la conversione"}),
        *_functions({"FORMAT": "to_char(x, formato): il format di PostgreSQL compone testi"}, valid=True),
        _Rule(("IDENTITY",), "IDENTITY", "GENERATED BY DEFAULT AS IDENTITY (START WITH ... INCREMENT BY ...)",
              never_after=frozenset({"AS", "."})),
        *_types({"NVARCHAR": "varchar(n); MAX diventa text", "NTEXT": "text", "DATETIME": "timestamp(3): DATETIME "
                 "arrotonda a 3,33 ms", "DATETIME2 SMALLDATETIME": "timestamp(p), al massimo 6 decimali", "DATETIMEOFFSET":
                 "timestamptz: lo scarto originale si perde", "TINYINT": "smallint con CHECK (x BETWEEN 0 AND 255)",
                 "UNIQUEIDENTIFIER": "uuid: l'ordinamento cambia", "VARBINARY IMAGE": "bytea", "ROWVERSION": "xmin, o un "
                 "contatore con trigger", "SMALLMONEY": "numeric(10,4)", "SQL_VARIANT": "nessun equivalente: jsonb o text",
                 "HIERARCHYID": "ltree o un percorso in text"}),
        *_types({"BIT": "boolean: 0 e 1 diventano false e true", "MONEY": "numeric(19,4): il money di PostgreSQL dipende "
                 "dalle impostazioni locali", "FLOAT": "double precision", "TIMESTAMP": "in SQL Server è un contatore, non "
                 "una data"}, severity="warning"),
        *_sequences({"NOLOCK": "togli: in PostgreSQL le letture non bloccano", "READUNCOMMITTED": _REMOVE,
                     "READPAST": "FOR UPDATE SKIP LOCKED", "UPDLOCK": "FOR UPDATE", "XLOCK": "FOR UPDATE", "HOLDLOCK":
                     "livello SERIALIZABLE", "ROWLOCK": _REMOVE, "TABLOCK": "LOCK TABLE", "TABLOCKX": "LOCK TABLE",
                     "WITH ( INDEX": "togli: PostgreSQL non ha suggerimenti", "BEGIN TRAN": "BEGIN", "COMMIT TRAN": "COMMIT",
                     "ROLLBACK TRAN": "ROLLBACK", "CROSS APPLY": "CROSS JOIN LATERAL",
                     "OUTER APPLY": "LEFT JOIN LATERAL ... ON true", "RAISERROR": "RAISE EXCEPTION", "BEGIN TRY": "blocco "
                     "BEGIN ... EXCEPTION", "BEGIN CATCH": "EXCEPTION WHEN OTHERS THEN", "SET NOCOUNT": _REMOVE,
                     "SET QUOTED_IDENTIFIER": _REMOVE, "SET ANSI_NULLS": _REMOVE, "NONCLUSTERED": _REMOVE, "CLUSTERED": "togli, "
                     "o CLUSTER dopo la creazione", "OUTPUT INSERTED": "RETURNING", "OUTPUT DELETED": "RETURNING", "FOR XML":
                     "string_agg o le funzioni XML", "NEXT VALUE FOR": "nextval('sequenza')", "EXEC": "CALL procedura(...), o "
                     "SELECT funzione(...)", "SP_EXECUTESQL": "EXECUTE ... USING", "SP_RENAME": "ALTER ... RENAME",
                     "WAITFOR": "pg_sleep(...)"}),
        _Rule(("PRINT",), "PRINT", "RAISE NOTICE", after=frozenset({"", "BEGIN", "ELSE"})),
        _Rule(("#",), "tabella #", "CREATE TEMP TABLE, senza # nel nome"),
    ],
    "mysql": [
        *_functions({
            "IFNULL": "COALESCE(a, b)", "GROUP_CONCAT": "string_agg(x, ',' ORDER BY ...): GROUP_CONCAT tronca a "
            "group_concat_max_len", "DATE_FORMAT": "to_char(d, formato)", "STR_TO_DATE": "to_timestamp(x, formato)",
            "DATE_ADD ADDDATE": "d + interval '...'", "DATE_SUB SUBDATE": "d - interval '...'", "DATEDIFF": "a::date - b::date",
            "TIMESTAMPDIFF": "extract su a - b", "UNIX_TIMESTAMP": "extract(epoch FROM d)", "FROM_UNIXTIME": "to_timestamp(n)",
            "CURDATE": "current_date", "CURTIME": "localtime", "SYSDATE": "clock_timestamp()", "UTC_TIMESTAMP":
            "now() AT TIME ZONE 'UTC'", "YEAR MONTH DAY HOUR MINUTE SECOND DAYOFWEEK WEEK": "extract(campo FROM d): i giorni "
            "della settimana partono da 0", "LAST_INSERT_ID": "RETURNING", "UUID": "gen_random_uuid()", "RAND": "random()",
            "FIND_IN_SET": "array_position(string_to_array(...), x)", "FOUND_ROWS": "count(*) OVER ()", "JSON_EXTRACT":
            "x #> '{...}'", "INSTR LOCATE": "strpos(testo, parte)", "SUBSTRING_INDEX": "split_part(...)", "ISNULL":
            "a IS NULL"}),
        *_functions({"TRUNCATE": "trunc(x, n)"}, args=(2, 2)),
        *_functions(_MORE, severity="warning", valid=True),
        _Rule(("IF", "("), "IF(", "CASE WHEN ... END", kind="function", after=frozenset(
            {"SELECT", ",", "(", "=", "+", "-", "*", "/", "<", ">", "AND", "OR", "WHERE", "BY", "THEN", "ELSE", "SET", "ON"})),
        _Rule(("ENUM", "("), "ENUM(", "CREATE TYPE ... AS ENUM, o text con CHECK", never_after=frozenset({"AS", "."})),
        *_functions({"CONCAT": "in MySQL un NULL rende NULL tutto il testo, in PostgreSQL si salta"}, severity="warning"),
        *_types({"TINYINT": "smallint; TINYINT(1) di solito boolean", "MEDIUMINT": "integer con CHECK", "DATETIME":
                 "timestamp(p)", "MEDIUMTEXT LONGTEXT TINYTEXT": "text", "BLOB TINYBLOB MEDIUMBLOB LONGBLOB VARBINARY BINARY":
                 "bytea", "YEAR": "smallint con CHECK"}),
        _Rule(("DOUBLE",), "DOUBLE", "double precision", kind="type", not_next=("PRECISION",)),
        *_types({"TIMESTAMP": "in MySQL è salvato in UTC e convertito nel fuso della sessione: timestamptz",
                 "FLOAT": "in MySQL ha 4 byte: real", "BIT": "bit(n), o boolean"}, severity="warning"),
        *_sequences({
            "AS SIGNED": "AS bigint", "AS UNSIGNED": "AS numeric(20)", "AUTO_INCREMENT": "GENERATED BY DEFAULT AS IDENTITY", "ENGINE =": _REMOVE, "UNSIGNED": "tipo più grande con "
            "CHECK (x >= 0)", "ZEROFILL": "lpad in lettura", "ON DUPLICATE KEY": "ON CONFLICT (chiave) DO UPDATE",
            "INSERT IGNORE": "ON CONFLICT DO NOTHING, che non nasconde gli altri errori", "REPLACE INTO": "ON CONFLICT DO "
            "UPDATE, senza cancellare la riga", "ON UPDATE CURRENT_TIMESTAMP": "un trigger", "CHARACTER SET": "togli: la "
            "codifica è del database", "CHARSET": "togli: la codifica è del database", "STRAIGHT_JOIN": "JOIN",
            "FORCE INDEX": _REMOVE, "USE INDEX": _REMOVE, "IGNORE INDEX": _REMOVE, "REGEXP": "~*", "RLIKE": "~*",
            "DIV": "div(a, b)", "XOR": "(a) <> (b) tra booleani", "< = >": "IS NOT DISTINCT FROM", "SQL_CALC_FOUND_ROWS":
            "count(*) OVER ()", "LOCK IN SHARE MODE": "FOR SHARE", "DELIMITER": "togli: il corpo sta tra $$", "FULLTEXT":
            "indice GIN su to_tsvector(...)"}),
        _Rule(("|", "|"), "| |", "in MySQL è OR, salvo PIPES_AS_CONCAT: in PostgreSQL unisce testi", "warning"),
        _Rule(("&", "&"), "& &", "AND: in PostgreSQL && confronta intervalli e array", valid=True),
    ],
    "db2": [
        *_functions({
            "VALUE": "COALESCE(a, b)", "LOCATE POSSTR": "strpos(testo, parte): LOCATE ha gli argomenti invertiti",
            "VARCHAR_FORMAT": "to_char(d, formato)", "TIMESTAMP_FORMAT": "to_timestamp(x, formato)", "DAYS": "differenza tra "
            "date", "DIGITS": "lpad(abs(x)::text, n, '0')", "HEX": "encode(x, 'hex')", "LISTAGG": "string_agg(x, ',' ORDER "
            "BY ...)", "GENERATE_UNIQUE": "gen_random_uuid()", "TIMESTAMPDIFF": "extract su a - b", "DAYOFWEEK":
            "extract(dow FROM d) + 1", "RRN": "nessun equivalente stabile: usa la chiave", "STRIP": "trim(...)"}),
        *_types({"CLOB DBCLOB": "text", "BLOB": "bytea", "GRAPHIC VARGRAPHIC": "char o varchar", "DECFLOAT": "numeric"}),
        *_types({"TIMESTAMP": "in Db2 ha fino a 12 decimali, in PostgreSQL 6"}, severity="warning"),
        *_sequences({
            "CURRENT TIMESTAMP": "CURRENT_TIMESTAMP", "CURRENT DATE": "CURRENT_DATE", "CURRENT TIME": "LOCALTIME",
            "CURRENT TIMEZONE": "in Db2 è uno scarto DECIMAL(6,0) in ore, minuti e secondi: si ricava da extract(timezone "
            "FROM now()), che è in secondi", "CURRENT SCHEMA": "current_schema", "CURRENT USER":
            "current_user", "FOR BIT DATA": "bytea", "NEXT VALUE FOR": "nextval('sequenza')",
            "PREVIOUS VALUE FOR": "currval('sequenza')", "FINAL TABLE (": "RETURNING", "OPTIMIZE FOR": _REMOVE,
            "ORGANIZE BY": _REMOVE, "COMPRESS YES": _REMOVE, "SIGNAL SQLSTATE": "RAISE ... USING ERRCODE",
            "DECLARE GLOBAL TEMPORARY": "CREATE TEMP TABLE", "SYSIBM . SYSDUMMY1": "togli la clausola FROM",
            "FOR FETCH ONLY": _REMOVE, "FOR READ ONLY": _REMOVE}),
        *_functions({"GREATEST LEAST": _MORE["GREATEST LEAST"]}, severity="warning", valid=True),
        # `WITH rs AS (` e `WITH rs (a) AS (` sono una tabella con quel nome
        *_sequences({"WITH UR": "togli: PostgreSQL non legge dati non confermati", "WITH CS": _REMOVE, "WITH RS":
                     "REPEATABLE READ", "WITH RR": "SERIALIZABLE"}, not_next=("AS", "(")),
    ],
}
_PREFIXES = {
    "oracle": (re.compile(r"(?:DBMS|UTL)_(?!OUTPUT\Z)\w+"), "pacchetto di Oracle, nessun equivalente diretto"),
    "db2": (re.compile(r"SYS(?:CAT|PROC|STAT)"), "catalogo di Db2: usa information_schema o pg_catalog"),
}
_BY_FIRST = {dialect: {} for dialect in _RULES}
for _dialect, _rules in _RULES.items():
    for _rule in _rules:
        _BY_FIRST[_dialect].setdefault(_rule.keys[0], []).append(_rule)

_QUERY = {"SELECT", "INSERT", "UPDATE", "DELETE", "WITH", "MERGE", "REPLACE", "VALUES"}
_NOT_BEFORE_TYPE = {"SELECT", "DISTINCT", "BY", "WHERE", "AND", "OR", "ON", "SET", "FROM", "NOT", "KEY", "COLUMN", "ADD",
                    "THEN", "ELSE", "WHEN", "CASE", "INTO", "JOIN", "DROP", "UNIQUE", "TABLE", "INDEX"}
_UNITS = {unit + end for unit in ("YEAR", "MONTH", "DAY", "HOUR", "MINUTE", "SECOND", "MICROSECOND") for end in ("", "S")}
_DYNAMIC = {
    "oracle": {"EXECUTE IMMEDIATE", "DBMS_SQL"}, "db2": {"EXECUTE IMMEDIATE", "PREPARE"}, "mysql": {"PREPARE"},
    "mssql": {"EXEC (", "EXECUTE (", "SP_EXECUTESQL"},
}


_BEFORE_TABLE = {"TABLE", "FROM", "JOIN", "INTO", "UPDATE", "EXISTS"}
_BEFORE_VALUE = {"SELECT", "SET", "IF", "WHILE", "RETURN", "WHERE", "AND", "OR", "=", "<", ">", "(", ",", "DECLARE",
                 "LIKE", "BETWEEN", "THEN", "ELSE"}


def _calls(tokens: list[Token]) -> dict[int, int]:
    """Numero di argomenti per posizione della parentesi aperta."""
    counts: dict[int, int] = {}
    opened: list[int] = []
    for i, (key, *_rest) in enumerate(tokens):
        if key == ")":
            if opened:
                opened.pop()
            continue
        if opened:
            counts[opened[-1]] = max(1, counts[opened[-1]]) + (key == ",")
        if key == "(":
            opened.append(i)
            counts[i] = 0
    return counts


def _is_type(keys: list[str], tokens: list[Token], i: int) -> bool:
    """L'elemento `i` sta dove si scrive un tipo: dopo il nome di una colonna o di una variabile, o in un
    `CAST(x AS tipo)`."""
    if not i:
        return False
    before, kind = keys[i - 1], tokens[i - 1][1]
    if before == "AS":
        return i + 1 < len(keys) and keys[i + 1] in (")", "(")
    if before == "::":
        return True
    return keys[0] not in _QUERY and kind in (WORD, NAME, VARIABLE) and before not in _NOT_BEFORE_TYPE


class _File:
    """I costrutti trovati in un file; i segni ripetuti (virgolette, testi) contano una volta con il numero."""

    def __init__(self, dialect: str, converted: bool) -> None:
        self.dialect, self.converted = dialect, converted
        self.found: list[tuple[int, str, str, str]] = []  # (posizione, severità, etichetta, suggerimento)
        self.dynamic: list[int] = []
        self.marks: dict[tuple[str, str, str], list[int]] = {}

    def mark(self, position: int, severity: str, label: str, hint: str) -> None:
        self.marks.setdefault((severity, label, hint), []).append(position)

    def statement(self, tokens: list[Token], text: str) -> None:
        keys = [t[0] if t[1] not in (VARIABLE, NAME) else t[2].upper() if t[1] == VARIABLE else _NO_NAME * 2
                for t in tokens]
        rules, prefix = _BY_FIRST[self.dialect], _PREFIXES.get(self.dialect)
        counts = _calls(tokens)
        for i, token in enumerate(tokens):
            key, position = keys[i], token[3]
            before, after = keys[i - 1] if i else "", keys[i + 1] if i + 1 < len(keys) else ""
            for rule in rules.get(key, ()) if key else ():
                size = len(rule.keys)
                if tuple(keys[i:i + size]) != rule.keys or before in rule.never_after or (
                        rule.after and before not in rule.after) or "".join(keys[i + size:i + size + 1]) in rule.not_next:
                    continue
                if rule.kind == "type" and not _is_type(keys, tokens, i):
                    continue
                if rule.kind == "function" and not rule.args[0] <= counts.get(i + 1, 0) <= rule.args[1]:
                    continue
                if self.converted and (key == "|" or (key == "#" and before not in _BEFORE_TABLE)):
                    continue  # `a || b`, `x #> '{a}'` e `a # b` sono operatori
                self.found.append((position, "warning" if self.converted and rule.valid else rule.severity, rule.label, rule.hint))
            if prefix and token[1] == WORD and prefix[0].fullmatch(key):
                self.found.append((position, "error", clip(key, 60), prefix[1]))
            pair = f"{key} {after}"
            if key in _DYNAMIC[self.dialect] or pair in _DYNAMIC[self.dialect] or (key == "EXECUTE" and (
                    after == "FORMAT" or (i + 1 < len(tokens) and tokens[i + 1][1] in LITERALS))):
                self.dynamic.append(position)
            self._signs(tokens, keys, i, text)

    def _signs(self, tokens: list[Token], keys: list[str], i: int, text: str) -> None:
        key, (_, kind, raw, position), dialect = keys[i], tokens[i], self.dialect
        before = keys[i - 1] if i else ""
        if kind == NAME and text[position] == "[":
            # `a[1]`, `int[]` e `ARRAY[1, 2]` sono PostgreSQL
            if before != "ARRAY" and not re.match(r"[\w\])]", text[position - 1:position] if position else ""):
                self.mark(position, "error", "nomi tra [ ]", "virgolette doppie, o nessuna: i nomi diventano minuscoli")
        elif self.converted and key == "[" and before != "ARRAY" and not re.match(r'[\w\])"]', text[position - 1:position]):
            self.mark(position, "error", "nomi tra [ ]", "virgolette doppie, o nessuna: i nomi diventano minuscoli")
        elif (kind == NAME and text[position] == "`") or (self.converted and key == "`" and keys[i + 2:i + 3] == ["`"]):
            self.mark(position, "error", "nomi tra ` `", "virgolette doppie, o nessuna: i nomi diventano minuscoli")
        elif kind == VARIABLE and dialect in ("mssql", "mysql"):
            if self.converted and (not raw.strip("@") or before not in _BEFORE_VALUE):
                pass  # `@@`, `@>` e `@` sono operatori
            elif raw.startswith("@@"):
                self.found.append((position, "error", clip(raw, 60).upper(), "variabile di sistema: GET DIAGNOSTICS, "
                                   "RETURNING o current_setting(...)"))
            elif self.converted and before not in ("DECLARE", "SET", "SELECT", "LIKE"):
                self.mark(position, "warning", "variabile @", "parametro o variabile di PL/pgSQL, senza @")
            elif before in ("DECLARE", "SET", "SELECT") or self.converted:
                valid = self.converted and before == "SELECT"  # `@x` può essere il valore assoluto di una colonna
                self.found.append((position, "warning" if valid else "error", "variabile @", "variabile di PL/pgSQL, senza @"))
        elif kind in LITERALS:
            if dialect == "oracle" and not raw:
                self.mark(position, "warning", "testo vuoto", "in Oracle '' è NULL, in PostgreSQL no")
            if dialect == "mysql" and text[position] == '"':
                self.mark(position, "warning", 'testo tra " "', "in MySQL è un testo, in PostgreSQL il nome di una colonna")
            elif dialect == "mysql" and "\\" in raw and not (self.converted and kind != TEXT):
                self.mark(position, "warning", "barra inversa in un testo", "in PostgreSQL vale solo in E'...'")
            if dialect == "mssql" and "+" in (before, keys[i + 1] if i + 1 < len(keys) else "") and (
                    before not in ("DATE", "TIMESTAMP", "TIME", "INTERVAL")):  # DATE '2024-01-01' + 1
                self.found.append((position, "error", "+ con un testo", "|| tra testi; con un NULL il risultato resta NULL"))
        elif dialect == "db2" and key in _UNITS and i and tokens[i - 1][1] not in LITERALS and (
                tokens[i - 1][2][:1].isdigit()):
            self.found.append((position, "error", "durata con unità", "+ interval '1 day'"))
        elif dialect == "mysql" and key == "LIMIT" and keys[i + 2:i + 3] == [","]:
            self.found.append((position, "error", "LIMIT n, m", "LIMIT m OFFSET n"))

    def result(self) -> list[tuple[int, str, str, str]]:
        repeated = [(places[0], severity, label, hint + (f" ({len(places)} volte in questo file)" if len(places) > 1 else ""))
                    for (severity, label, hint), places in self.marks.items()]
        return sorted(self.found + repeated)


def _body(tokens: list[Token]) -> tuple[int, str] | str | None:
    """Il corpo di una funzione di PostgreSQL o di un `DO`: (posizione, testo), o perché non si legge."""
    if tokens[0][0] not in ("DO", "CREATE") or not {"DO", "FUNCTION", "PROCEDURE"} & {t[0] for t in tokens[:4]}:
        return None
    language = next((tokens[i + 1][2].lower() for i in range(len(tokens) - 1) if tokens[i][0] == "LANGUAGE"), "plpgsql")
    at = next((i for i, token in enumerate(tokens) if token[1] in LITERALS and (tokens[i - 1][0] in ("AS", "DO") or (
        tokens[0][0] == "DO" and token[1] == migrations._BODY))), None)
    if at is None:
        return None
    if language not in ("sql", "plpgsql") or tokens[at][1] != migrations._BODY:
        return f"Corpo di una funzione non letto (linguaggio {clip(language, 40)}): si leggono sql e plpgsql tra $$"
    return tokens[at][3], tokens[at][2]


def _read_converted(text: str) -> Reading:
    """Come `read`, con le istruzioni dentro i corpi `$$`: le posizioni sono sempre quelle di `text`."""
    reading = read(text, "postgres")
    for tokens in list(reading.statements):
        body = _body(tokens)
        if isinstance(body, str):
            reading.notes.append((tokens[0][3], "SQL_UNCHECKED", body))
        elif body:
            start, inner = body[0], read(body[1], "postgres")
            reading.statements += [[(key, kind, raw, at + start) for key, kind, raw, at in part] for part in inner.statements]
            reading.notes += [(at + start, code, message) for at, code, message in inner.notes]
            if inner.broken is not None and reading.broken is None:
                reading.broken = inner.broken + start
    return reading


# ------------------------------------------------------------------ file

_SQL_NAMES = {".ddl", ".pls", ".plsql", ".pks", ".pkb", ".pck", ".prc", ".fnc", ".trg", ".vw", ".tsql", ".db2", ".hql",
              ".xml", ".vb", ".cbl", ".cob", ".ipynb"}


def scan(root: Path, arg: str, dialect: str, converted: bool = False) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi) dei file `.sql` in `arg`, file o cartella, letti nel dialetto `dialect`, o in
    PostgreSQL se sono già convertiti da `dialect`."""
    root, base = inputs.resolve(root, arg, kind="any", label="Percorso", missing_code="INPUT_NOT_FOUND")
    skipped: list[Detail] = []
    cut, unread = False, []
    if base.is_dir():
        found, cut = bounded_walk(root, base, accept=lambda name: True, max_entries=MAX_ENTRIES, skipped=skipped,
                                  skip_dir=EXCLUDED_DIRS.__contains__)
        paths = []
        for path, _ in found:
            suffix = os.path.splitext(path.name)[1].lower()
            if suffix == ".sql":
                paths.append(path)
            elif suffix in LANGUAGES or suffix in _SQL_NAMES:
                unread.append(clip(rel_posix(root, path)))
    else:
        paths = [base]
    details, constructs = CappedDetails(), Counter()
    errors = warnings = files = statements = dynamic = 0
    for path in paths:
        try:
            where, text = read_file(root, str(path))
        except AvtError as exc:
            if not base.is_dir():
                raise
            skipped.append(Detail("FILE_SKIPPED", "warning", f"File non letto: {exc.message}", clip(rel_posix(root, path))))
            continue
        files += 1
        lines, result = Lines(text), _File(dialect, converted)
        reading = _read_converted(text) if converted else read(text, dialect)
        for tokens in reading.statements:
            result.statement(tokens, text)
        statements += len(reading.statements)
        if reading.conditional:
            result.found.append((0, "error", "commenti /*! */", "per PostgreSQL sono commenti: scrivi il contenuto come SQL"))
        for position, severity, label, hint in result.result():
            constructs[label] += 1
            errors += severity == "error"
            warnings += severity == "warning"
            details.add(Detail("DIALECT_CONSTRUCT", severity, f"{label}: {hint}", f"{where}:{lines.at(position)}"))
        for position, code, message in [*((p, "DYNAMIC_SQL", "SQL composto durante l'esecuzione: il contenuto non è letto")
                                          for p in result.dynamic), *reading.notes]:
            dynamic += 1
            details.add(Detail(code, "warning", message, f"{where}:{lines.at(position)}"))
        if reading.broken is not None:
            errors += 1
            details.add(Detail("SQL_UNREADABLE", "error", "Commento, testo o nome mai chiuso: da qui in poi il file non è "
                               "letto", f"{where}:{lines.at(reading.broken)}"))
    details.extend(skipped)
    if unread:
        details.add(Detail("SQL_UNCHECKED", "warning", f"{len(unread)} file non .sql non letti: l'SQL che contengono va "
                           "controllato a mano, o indica la cartella dei soli file .sql"))
    if cut:
        details.add(Detail("WALK_TRUNCATED", "warning", f"Visita interrotta dopo {MAX_ENTRIES} voci"))
    if not statements:
        details.add(Detail("NO_SQL_STATEMENTS", "warning", "Nessuna istruzione SQL letta"))
    extra = {"dialect": dialect, "converted": converted, "files": files, "statements": statements, "errors": errors, "warnings": warnings,
             "constructs": dict(constructs.most_common()), "not_read": sorted(unread)[:_MAX_LISTED],
             "not_read_total": len(unread)}
    partial = skipped or unread or cut or dynamic or not statements
    return "fail" if errors else "not_run" if partial else "pass", extra, details.result()
