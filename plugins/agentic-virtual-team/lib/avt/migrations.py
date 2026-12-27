"""Migrazioni di database (M7): prova su un ambiente che non e la produzione e analisi dell'SQL.

`dry_run` esegue i due comandi di `checks.migrations` (applicazione, poi ritorno indietro) senza
shell, con il nome dell'ambiente in `AVT_TARGET`. `scan_sql` legge l'SQL con una sola passata per
dialetto e segnala le istruzioni che perdono dati, rompono il codice in uso o bloccano le tabelle.
Senza un dialetto noto il testo si legge in tutti i dialetti e i rilievi si sommano: una stringa
che finisce prima o dopo secondo il dialetto non puo nascondere un'istruzione. Meglio un falso
allarme spiegato che un'istruzione distruttiva non vista."""

import ipaddress
import os
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

from avt import config, inputs, releases, tools
from avt.checks import timeout_from_env
from avt.checks_target import looks_like_production, read_endpoint, same_service
from avt.errors import AvtError
from avt.openapi import check_argv
from avt.paths import rel_posix
from avt.redact import redact
from avt.result import Detail, Status
from avt.text import CappedDetails, clip

# ---------------------------------------------------------------- ambiente di prova

COMMAND_TIMEOUT_S = 900.0  # per ciascun comando: il ritorno indietro ha sempre il suo tempo


def _is_local(host: str) -> bool:
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def production_envs(project: dict) -> list:
    """Le chiavi di `environments` che sono la produzione, o che per nome non se ne distinguono. Un nome
    ambiguo ancora senza indirizzo non impedisce di lavorare sugli altri."""
    envs, names = project.get("environments"), releases.production_names(project)
    return [key for key, value in envs.items() if str(key) in names
            and (value not in (None, "") or looks_like_production(key))] if isinstance(envs, dict) else []


def check_target(project: dict, target: str) -> None:
    """Solleva se `target` non e una voce di `environments` (`ARGS_INVALID`), se e la produzione
    o ne condivide host e porta (`fail` `PRODUCTION_TARGET`), o se la produzione non si puo
    escludere (`fail` `TARGET_NOT_ALLOWED`). Che cosa e la produzione lo dice
    `releases.production_names`: nel dubbio lo e. Senza `production` dichiarata passa solo un indirizzo
    locale. Gli indirizzi non si ripetono nei messaggi: possono contenere credenziali."""
    envs = project.get("environments")
    if not isinstance(envs, dict) or target not in envs:
        known = ", ".join(map(str, envs)) if isinstance(envs, dict) else "nessuno"
        raise AvtError("ARGS_INVALID",
                       f"Ambiente sconosciuto: {clip(target)} (environments: {clip(known)})")
    name = clip(target)
    production = production_envs(project)
    if target in production:
        raise AvtError("PRODUCTION_TARGET", f"{name} è un ambiente di produzione, o il nome non dice che "
                       "è di prova: se lo è, aggiungilo a release.non_production", status="fail")
    endpoint, reason = read_endpoint(envs[target])
    if endpoint is None:
        raise AvtError("TARGET_NOT_ALLOWED", f"l'URL di {name} non è leggibile, impossibile "
                       f"escludere la produzione: {reason}", status="fail")
    for key in production:
        other, reason = read_endpoint(envs[key])
        if other is None:
            raise AvtError("TARGET_NOT_ALLOWED", f"l'URL di {clip(key)} non è leggibile, "
                           f"impossibile escludere la produzione: {reason}", status="fail")
        if same_service(endpoint, other):
            raise AvtError("PRODUCTION_TARGET", f"{name} punta allo stesso host e porta di "
                           f"{clip(key)}", status="fail")
    if not any(k.strip().lower() == "production" for k in production) and not _is_local(endpoint[1]):
        raise AvtError("TARGET_NOT_ALLOWED",
                       f"environments.production non è dichiarato: {name} non è locale e la "
                       "produzione non si può escludere", status="fail")


# ---------------------------------------------------------------- uscita senza credenziali

_MAX_OUTPUT_LINES = 20
_MAX_OUTPUT_CHARS = 2000


def _output(run: "tools.ToolRun") -> str:
    """La coda dell'uscita (gli errori stanno in fondo). Prima si tolgono le credenziali, poi si
    taglia: un taglio a meta le renderebbe irriconoscibili."""
    text = "\n".join(part for part in (redact(run.stdout).strip(), redact(run.stderr).strip())
                     if part)
    if run.truncated:  # si conserva l'inizio: la coda vera non c'e, e l'errore puo mancare
        text += "\n[uscita oltre 2 MiB o incompleta: la parte finale manca]"
    tail = "\n".join(text.splitlines()[-_MAX_OUTPUT_LINES:])
    return tail if len(tail) <= _MAX_OUTPUT_CHARS else "…" + tail[1 - _MAX_OUTPUT_CHARS:]


# ---------------------------------------------------------------- prova

_STEPS = (("apply", "MIGRATION_FAILED", "applicazione"),
          ("rollback", "ROLLBACK_FAILED", "ritorno indietro"))


def _left_behind(step: str, target: str) -> str:
    state = "può essere migrato a metà" if step == "apply" else "è rimasto migrato"
    return f"{clip(target)} {state}: ripristinalo prima di riprovare"


def dry_run(root: Path, target: str) -> tuple[Status, list[Detail], list[dict]]:
    """Applica e annulla la migrazione su `target`. Un passo non riuscito ferma la prova: dopo
    un'applicazione fallita il ritorno indietro potrebbe annullare una migrazione precedente.
    Ogni comando ha al massimo `COMMAND_TIMEOUT_S` secondi (`AVT_CHECK_TIMEOUT_S` lo cambia)."""
    root = Path(root)
    project = config.load_project(root)
    commands = config.migration_commands(project)
    if commands is None:
        return Status.NOT_RUN, [Detail(
            "NO_CHECKS_CONFIGURED", "warning",
            "checks.migrations non configurato in project.yaml: prova non eseguita")], []
    check_target(project, target)
    timeout_s = timeout_from_env(os.environ, COMMAND_TIMEOUT_S)
    # entrambi i comandi si controllano prima: senza ritorno indietro non si applica nulla
    for step, _, _ in _STEPS:
        argv = commands[step]
        program = tools.resolve(argv[0], root)
        if program is None:
            return Status.NOT_RUN, [Detail(
                "TOOL_NOT_INSTALLED", "warning",
                f"checks.migrations.{step}: {clip(argv[0])} non installato: prova non "
                "eseguita")], []
        try:
            check_argv([program, *argv[1:]])
        except AvtError:  # il messaggio originale ripete l'argomento, che puo essere un segreto
            raise AvtError("ARGS_INVALID", f"checks.migrations.{step}: un argomento contiene "
                           "caratteri non ammessi per un programma .cmd o .bat") from None
    steps: list[dict] = []
    for step, failed, label in _STEPS:
        run = tools.run(commands[step], root, timeout_s, {"AVT_TARGET": target})
        output = _output(run)
        result = {"step": step, "status": "pass", "returncode": run.returncode,
                  "duration_ms": run.duration_ms, "output": output}
        if run.truncated:
            result["truncated"] = True
        steps.append(result)
        if run.returncode == 0 and not run.timed_out:
            continue
        left = _left_behind(step, target)
        last = clip(output.rsplit("\n", 1)[-1]) or "nessun messaggio"
        if run.timed_out:
            code, message = "TOOL_TIMEOUT", f"{label} oltre {timeout_s:g} secondi: interrotta"
        elif run.returncode is None or run.returncode < 0:
            code, message = "TOOL_ERROR", f"{label}: comando non avviato o interrotto ({last})"
        else:
            result["status"] = "fail"
            return Status.FAIL, [Detail(failed, "error", f"{label} non riuscita, uscita "
                                        f"{run.returncode} ({last}); {left}", step)], steps
        result["status"] = "error"
        return Status.ERROR, [Detail(code, "error", f"{message}; {left}", step)], steps
    return Status.PASS, [], steps


# ---------------------------------------------------------------- lettura dell'SQL

DIALECTS = ("postgres", "mysql", "sqlserver")
_DATABASES = {"postgres": "postgres", "postgresql": "postgres", "mysql": "mysql",
              "mariadb": "mysql", "sqlserver": "sqlserver", "mssql": "sqlserver"}
_LEX = re.compile(r"(?P<space>\s+)|(?P<word>[^\W\d][\w$]*)|(?P<number>\d+(?:\.\d*)?)"
                  r"|(?P<variable>@+[\w$#]*)")
_DOLLAR = re.compile(r"\$(?:[^\W\d]\w*)?\$")
_COMMENT_EDGE = re.compile(r"/\*|\*/")
# commenti che MySQL e MariaDB eseguono secondo la propria versione
_EXEC_COMMENT = re.compile(r"/\*(M?)!(\d{5,6})?")
_OLDEST = 50699  # i server precedenti a 5.7 non si considerano: fin qui si esegue sempre
_MAX_SERVERS = 12
_LINE_END, _NEWLINE = re.compile(r"[\r\n]|\Z"), re.compile(r"\n|\Z")
_GO_REST = re.compile(r"[ \t]*\d*[ \t]*(?:--[^\n]*)?(?:\n|\Z)")
# comandi del programma che legge il file: leggono o eseguono altro, tranne quelli innocui
_PSQL = re.compile(r"\\(?:[A-Za-z]\w*|[!?])")
_PSQL_HARMLESS = {"\\set", "\\unset", "\\echo", "\\timing", "\\pset", "\\restrict", "\\unrestrict",
                  "\\encoding"}
# argomenti di un comando di psql: finiscono a fine riga o alla barra di un altro comando
_PSQL_ARGS = re.compile(r"""(?:'(?:\\.|[^'\\\n])*'|"[^"\n]*"|`[^`\n]*`|[^\\\n'"`])*""")
_PSQL_LINE = re.compile(r"\\(?:!|(?:copy|[es][fv]|h|help)\b)")  # l'argomento e la riga intera
# il nome dato da `\set`: scritto altrimenti (`:1`, `'x'`) l'uso non si riconoscerebbe
_PSQL_NAME = re.compile(r"\s*(?:\Z|[^\W\d]\w*(?:\s|\Z))")
_PSQL_USE = re.compile(r""":(?=[^\W\d]|['"])""")  # `:nome`: psql ci mette il testo della variabile
_SQLCMD = re.compile(r"(?i):(?:r|connect)\b|:?!!")
_MYSQL_SOURCE = re.compile(r"\\\.[ \t]+\S")
_CLIENT = {"postgres": _PSQL, "sqlserver": _SQLCMD, "mysql": _MYSQL_SOURCE}
_ESCAPED = {q: re.compile(rf"[\\{q}]") for q in "'\"`"}
_END = "<fine>"
_WORD, _NAME, _TEXT, _ESCAPED_TEXT, _BODY, _VARIABLE, _OTHER = range(7)
_CLIENT_SQL = ("DYNAMIC_SQL",
               "comando del client che legge o esegue altro SQL, contenuto non analizzato")
_LITERALS = (_TEXT, _ESCAPED_TEXT, _BODY)

# Un elemento: (chiave, tipo, testo, posizione). La chiave e la parola in maiuscolo o il simbolo;
# e vuota per nomi tra virgolette e stringhe, che cosi non sono mai scambiati per parole chiave.
_Token = tuple[str, int, str, int]


def _servers(seen: set[tuple[bool, int]]) -> list[tuple[str, int]]:
    """I server (nome, versione) che leggono in modo diverso i commenti condizionali `seen` (di
    MariaDB, soglia): uno per soglia. MariaDB salta le soglie di MySQL da 5.7 in poi."""
    plain = {v for only_maria, v in seen if not only_maria}
    maria = {v for only_maria, v in seen if only_maria}
    servers = [("mysql", v) for v in sorted({_OLDEST} | plain)]
    if maria or len(servers) > 1:
        servers += [("mariadb", v) for v in sorted({_OLDEST} | maria
                                                   | {v for v in plain if v >= 100000})]
    return servers


def _closing(text: str, start: int, quote: str, backslash: bool) -> int:
    """Posizione della virgoletta che chiude, `-1` se manca; raddoppiata vale come carattere."""
    pos = start
    while True:
        if backslash:
            m = _ESCAPED[quote].search(text, pos)
            if m is None:
                return -1
            end = m.start()
            if text[end] == "\\":
                pos = end + 2
                continue
        else:
            end = text.find(quote, pos)
            if end < 0:
                return -1
        if not text.startswith(quote, end + 1):
            return end
        pos = end + 2


class _Lexer:
    """Istruzioni di `text` in un dialetto, una lista di elementi alla volta. `broken` e la
    posizione di un commento o di un testo mai chiuso: da li in poi non si legge."""

    def __init__(self, text: str, dialect: str, server: tuple[str, int]) -> None:
        self.text, self.dialect = text, dialect
        self.server = server  # chi esegue i commenti condizionali di MySQL
        self.seen: set[tuple[bool, int]] = set()  # commenti condizionali: (di MariaDB, soglia)
        self.broken: int | None = None
        self.notes: list[tuple[int, str, str]] = []  # rilievi (posizione, codice, messaggio)
        self.copy_ends = True  # c'e ancora un `\.` che chiude i dati di COPY

    def _conditional_end(self, comment: re.Match) -> int:
        """Dopo l'apertura se il server esegue il commento, altrimenti dopo la sua fine: chi lo
        salta salta anche i commenti che contiene."""
        name, version = self.server
        needed = max(int(comment.group(2) or 0), _OLDEST)
        self.seen.add((bool(comment.group(1)), needed))
        if comment.group(1):
            if name == "mysql":  # un commento qualunque: finisce al primo `*/`
                return self._comment_end(comment.start())
            runs = True
        else:
            runs = name == "mysql" or not _OLDEST < needed < 100000
        if runs and needed <= version:
            return comment.end()
        inside = False
        for edge in _COMMENT_EDGE.finditer(self.text, comment.end()):
            if edge.group() == "/*":
                inside = True
            elif not inside:
                return edge.end()
            else:
                inside = False
        return -1

    def _comment_end(self, pos: int) -> int:
        if self.dialect == "mysql":
            end = self.text.find("*/", pos + 2)
            return end + 2 if end >= 0 else -1
        depth = 0  # PostgreSQL e SQL Server annidano i commenti
        for m in _COMMENT_EDGE.finditer(self.text, pos):
            depth += 1 if m.group() == "/*" else -1
            if depth == 0:
                return m.end()
        return -1

    def _after_copy_data(self, tokens: list[_Token], pos: int) -> int:
        """Dopo `COPY ... FROM stdin;` le righe fino a `\\.` sono dati."""
        if (self.dialect != "postgres" or tokens[0][0] != "COPY" or not self.copy_ends
                or not any(a[0] == "FROM" and b[0] == "STDIN"
                           for a, b in zip(tokens, tokens[1:]))):
            return pos
        end = self.text.find("\n\\.", pos)
        self.copy_ends = end >= 0
        return end + 3 if end >= 0 else pos

    def _line_start(self, last: int, start: int) -> bool:
        return last == 0 or self.text.find("\n", last, start) >= 0

    def _is_go(self, last: int, start: int, end: int) -> bool:
        """`GO` da solo sulla riga: separa i blocchi di SQL Server."""
        return (self._line_start(last, start)
                and _GO_REST.match(self.text, end) is not None)

    def _special(self, pos: int) -> tuple[int, _Token | None]:
        """(fine, elemento o `None` per un commento) del simbolo in `pos`; fine `-1`: mai chiuso."""
        text, dialect, c = self.text, self.dialect, self.text[pos]
        if c == "-" and text.startswith("--", pos) and (
                dialect != "mysql" or text[pos + 2:pos + 3] <= " "):
            # in PostgreSQL anche un ritorno a capo da solo chiude il commento
            edge = _LINE_END if dialect == "postgres" else _NEWLINE
            return edge.search(text, pos).start(), None
        if c == "#" and dialect == "mysql":
            end = text.find("\n", pos)
            return (end if end >= 0 else len(text)), None
        if c == "/" and text.startswith("/*", pos):
            run = _EXEC_COMMENT.match(text, pos) if dialect == "mysql" else None
            return (self._conditional_end(run) if run else self._comment_end(pos)), None
        if c == "*" and dialect == "mysql" and text.startswith("*/", pos):
            return pos + 2, None  # fine di un commento eseguito
        if c == "'" or (c == '"' and dialect == "mysql"):
            backslash = dialect == "mysql"
            end = _closing(text, pos + 1, c, backslash)
            kind = _ESCAPED_TEXT if backslash else _TEXT
            return (end + 1 if end >= 0 else -1), ("", kind, text[pos + 1:end], pos)
        if c == '"' or (c == "`" and dialect == "mysql"):
            end = _closing(text, pos + 1, c, False)
            return (end + 1 if end >= 0 else -1), ("", _NAME, text[pos + 1:end], pos)
        if c == "[" and dialect == "sqlserver":
            end = _closing(text, pos + 1, "]", False)
            return (end + 1 if end >= 0 else -1), ("", _NAME, text[pos + 1:end], pos)
        if c == "$" and dialect == "postgres":
            tag = _DOLLAR.match(text, pos)
            if tag is not None:
                end = text.find(tag.group(), tag.end())
                return (end + len(tag.group()) if end >= 0 else -1,
                        ("", _BODY, text[tag.end():end], tag.end()))
        if c == ":" and dialect == "postgres":
            if text.startswith("::", pos):
                return pos + 2, ("::", _OTHER, "::", pos)
            if _PSQL_USE.match(text, pos):
                self.notes.append((pos, "DYNAMIC_SQL", "variabile (`:nome`) sostituita prima "
                                   "dell'esecuzione, valore non analizzato"))
        return pos + 1, (c, _OTHER, c, pos)

    def _after_psql(self, command: re.Match) -> int:
        """Fine di un comando di psql; cio che porta o nasconde altro SQL finisce in `notes`."""
        text, start = self.text, command.start()
        if _PSQL_LINE.match(text, start):
            self.notes.append((start, *_CLIENT_SQL))
            return _NEWLINE.search(text, start).start()
        end = _PSQL_ARGS.match(text, command.end()).end()
        if end < len(text) and text[end] not in "\\\n":
            self.notes.append((start, "SQL_UNREADABLE",
                               "virgolette mai chiuse in un comando di psql, riga non analizzata"))
            return _NEWLINE.search(text, end).start()
        harmless = command.group() in _PSQL_HARMLESS and (
            command.group() != "\\set" or _PSQL_NAME.match(text[command.end():end]))
        if not harmless and end < len(text) and text[end] == "\\" and (
                text.find("|", command.end(), end) >= 0):
            self.notes.append((start, "SQL_UNREADABLE", "programma dopo `|` in un comando di "
                               "psql: il resto della riga non è analizzato"))
            return _NEWLINE.search(text, end).start()
        if not harmless or text.find("`", command.end(), end) >= 0:
            self.notes.append((start, *_CLIENT_SQL))
        return end

    def statements(self):
        text, size = self.text, len(self.text)
        tokens: list[_Token] = []
        pos = last = 0  # `last`: fine dell'ultimo elemento, commenti esclusi
        while pos < size:
            m = _LEX.match(text, pos)
            if m is None:
                command = _CLIENT[self.dialect].match(text, pos) if text[pos] in "\\:!" else None
                if command and (self.dialect == "postgres" or self._line_start(last, pos)):
                    if self.dialect == "postgres":
                        pos = self._after_psql(command)
                    else:
                        self.notes.append((pos, *_CLIENT_SQL))
                        pos = _NEWLINE.search(text, command.end()).start()
                    continue
                end, token = self._special(pos)
                if end < 0:
                    self.broken = pos
                    break
                pos = end
                if token is None:
                    continue
                last = pos
                if token[0] != ";":
                    tokens.append(token)
                elif tokens:
                    pos = self._after_copy_data(tokens, pos)
                    yield tokens
                    tokens = []
                continue
            pos = m.end()
            if m.lastgroup == "space":
                continue
            raw = m.group()
            if m.lastgroup == "word":
                key = raw.upper()
                if key == "GO" and self.dialect == "sqlserver" and self._is_go(last, m.start(),
                                                                               pos):
                    last = pos
                    pos = _GO_REST.match(text, pos).end()  # anche il numero di ripetizioni
                    if tokens:
                        yield tokens
                        tokens = []
                    continue
                if key == "E" and self.dialect == "postgres" and text.startswith("'", pos):
                    end = _closing(text, pos + 1, "'", True)
                    if end < 0:
                        self.broken = pos
                        break
                    tokens.append(("", _ESCAPED_TEXT, text[pos + 1:end], pos))
                    pos = last = end + 1
                    continue
                tokens.append((key, _WORD, raw, m.start()))
            else:
                kind = _VARIABLE if m.lastgroup == "variable" else _OTHER
                tokens.append((raw, kind, raw, m.start()))
            last = pos
        if tokens:
            yield tokens


# ---------------------------------------------------------------- regole sulle istruzioni

_MAX_NESTING = 4  # SQL dentro SQL: ogni livello rilegge il testo che contiene
_OBJECT_WORDS = {"TABLE", "INDEX", "COLUMN", "CONSTRAINT", "VIEW", "PROCEDURE", "FUNCTION",
                 "SCHEMA", "SEQUENCE", "TYPE", "TRIGGER", "CONCURRENTLY", "ADD", "DATABASE",
                 "PARTITION", "POLICY", "EXTENSION", "DOMAIN", "ROLE", "USER"}
_FK_ACTIONS = {"CASCADE", "SET", "NO", "RESTRICT", "TO"}
_NOW = {"CURRENT_TIMESTAMP", "NOW", "LOCALTIME", "LOCALTIMESTAMP"}
_EVENT_BEFORE = {"BEFORE", "AFTER", "FOR", "OF", "OR", ","}
_EVENT_AFTER = {"ON", "OR", ",", "TO"}
_CREATE_MODIFIERS = {"OR", "REPLACE", "UNIQUE", "CLUSTERED", "NONCLUSTERED", "COLUMNSTORE",
                     "FULLTEXT", "SPATIAL", "PRIMARY", "XML", "TEMP", "TEMPORARY", "UNLOGGED",
                     "GLOBAL", "LOCAL", "ONLINE", "OFFLINE", "BITMAP"}
_FILLED = {"DEFAULT", "GENERATED", "IDENTITY", "AUTO_INCREMENT", "SERIAL", "BIGSERIAL",
           "SMALLSERIAL", "AS"}
_REWRITES = {"SERIAL", "BIGSERIAL", "SMALLSERIAL", "SERIAL2", "SERIAL4", "SERIAL8", "IDENTITY",
             "AUTO_INCREMENT", "STORED", "PERSISTED"}
# valori uguali per tutte le righe del comando: il default sta nei metadati
_STABLE = {"NOW", "CURRENT_TIMESTAMP", "CURRENT_DATE", "CURRENT_TIME", "LOCALTIME",
           "LOCALTIMESTAMP", "TRANSACTION_TIMESTAMP", "STATEMENT_TIMESTAMP", "GETDATE",
           "GETUTCDATE", "SYSDATETIME", "SYSUTCDATETIME", "SYSDATETIMEOFFSET"}
_DEFAULT_ENDS = {_END, "NOT", "NULL", "CONSTRAINT", "CHECK", "REFERENCES", "UNIQUE", "PRIMARY",
                 "COLLATE", "ADD", "COMMENT", "AFTER"}
# prima parola di un'istruzione: quelle innocue o gia coperte da una regola. Le altre danno
# SQL_UNCHECKED: cio che non si sa giudicare non passa in silenzio
_KNOWN = {
    "SELECT", "WITH", "INSERT", "VALUES", "TABLE", "CREATE", "COMMENT", "GRANT", "SET",
    "RESET", "SHOW", "EXPLAIN", "ANALYZE", "COPY", "DO", "USE", "GO", "DELIMITER",
    "BEGIN", "START", "COMMIT", "ROLLBACK", "ABORT", "SAVEPOINT", "RELEASE", "SAVE", "UNLOCK",
    "DELETE", "UPDATE", "DROP", "TRUNCATE", "ALTER", "RENAME", "REPLACE", "REINDEX", "VACUUM",
    "CLUSTER", "EXEC", "EXECUTE", "PREPARE", "DEALLOCATE", "CALL", "SOURCE", "SP_RENAME",
    "SP_EXECUTESQL",
    # controllo di flusso dentro procedure e blocchi
    "DECLARE", "IF", "ELSE", "ELSEIF", "ELSIF", "END", "WHILE", "LOOP", "REPEAT", "UNTIL", "FOR",
    "CASE", "WHEN", "RETURN", "LEAVE", "ITERATE", "BREAK", "CONTINUE", "OPEN", "FETCH", "CLOSE",
    "SIGNAL", "RESIGNAL", "THROW", "RAISERROR", "PRINT"}
_ALTER_ACTIONS = {_END, "ADD", "ALTER", "DROP", "MODIFY", "CHANGE", "RENAME", "TRUNCATE", "CONVERT",
                  "REBUILD", "VALIDATE", "OWNER", "ENABLE", "ALGORITHM", "LOCK", "COMMENT",
                  "AUTO_INCREMENT", "WITH", "CHECK"}
_ALTER_OBJECTS = {"SEQUENCE", "DEFAULT", "ROLE", "USER", "LOGIN", "EXTENSION", "FUNCTION",
                  "PROCEDURE", "PROC", "VIEW", "TRIGGER", "POLICY", "EVENT", "AUTHORIZATION"}
_CONDITION_ENDS = {_END, "RETURNING", "LIMIT", "ORDER", "OPTION", "SELECT", "INSERT", "DELETE",
                   "UPDATE", "MERGE", "DROP", "CREATE", "ALTER", "TRUNCATE", "EXEC", "EXECUTE"}
_WORD_OPERATORS = {"IS", "IN", "LIKE", "ILIKE", "BETWEEN", "COLLATE", "DIV", "MOD", "SIMILAR",
                   "REGEXP", "RLIKE", "NOT", "XOR", "AT"}
_COLUMN_CLAUSES = {"SET", "DROP", "ADD", "RESTART", "RESET", _END}
_COLUMN_NAME_AFTER = {"ADD", "COLUMN", "EXISTS", ",", "("}
_NAME_FOLLOWS = {"ADD", "COLUMN", "DROP", "EXISTS", "TO"}


@dataclass
class _Clause:
    """Una voce di `ALTER TABLE ... ADD`."""
    start: int
    not_null: bool = False
    filled: bool = False
    index: bool = False
    rewrite: bool = False
    check: bool = False  # vincolo da verificare sulle righe esistenti


def _plain(token: _Token) -> str:
    """Il contenuto di un testo, come lo legge chi lo esegue."""
    _, kind, text, _ = token
    if kind == _ESCAPED_TEXT:
        text = re.sub(r"\\(.)", r"\1", text, flags=re.S)
    return text if kind == _BODY else text.replace("''", "'")


def _constant(part: list[_Token]) -> tuple[bool, bool]:
    """(la parte e una costante vera o `x = x`, dopo comincia un'altra istruzione senza `;`)."""
    negated = False
    while part and part[0][0] == "NOT":
        negated, part = not negated, part[1:]
    split = next((n for n, t in enumerate(part[:12]) if t[0] in ("=", "<", ">", "!")), None)
    if split is None:
        size, value = 1, _truth(part[0]) if part else None
    else:
        right = split
        while right < len(part) and part[right][0] in ("=", "<", ">", "!"):
            right += 1
        operator = "".join(t[0] for t in part[split:right])
        a, b = part[:split], part[right:right + split]
        size = right + split
        same = [t[:1] + (t[2].lower(),) for t in a] == [t[:1] + (t[2].lower(),) for t in b]
        value = None
        if a and same and not any(t[1] == _VARIABLE for t in a):
            value = operator in ("=", "<=", ">=", "<=>")
        elif len(a) == len(b) == 1 and _truth(a[0]) is not None and _truth(b[0]) is not None:
            value = operator != "="  # costanti diverse: `1 < 2` non limita, `1 = 2` esclude tutto
    rest = part[size:size + 1]
    if value is None or (rest and rest[0][0] not in ("/", "$") and (
            rest[0][1] != _WORD or rest[0][0] in _WORD_OPERATORS)):
        return False, False
    return value != negated, bool(rest)


def _truth(token: _Token) -> bool | None:
    key, kind, text, _ = token
    if kind in _LITERALS:
        return True
    if key in ("TRUE", "FALSE"):
        return key == "TRUE"
    return float(text) != 0 if key[:1].isdigit() and key.isascii() else None


class _Statement:
    """Una passata sugli elementi di un'istruzione (o di piu istruzioni di SQL Server senza `;`).

    `pending` contiene i `DELETE` e `UPDATE` ancora senza `WHERE`, con la loro profondita di
    parentesi: un `WHERE` chiude quello della stessa profondita, una nuova istruzione o la
    parentesi che si chiude lo dichiarano senza condizione."""

    def __init__(self, tokens: list[_Token], scan: "_Scan") -> None:
        self.tokens, self.scan = tokens, scan
        self.keys = [t[0] for t in tokens] + [_END] * 16
        self.depth = 0
        self.pending: list[tuple[int, int]] = []
        self.alter = False
        self.alter_new = False  # la tabella e stata creata nello stesso file
        self.add: int | None = None
        self.clause = _Clause(0)
        self.builds: list[tuple[int, bool, str]] = []  # (elemento, e un indice, motivo)
        self.online = self.lock_free = False
        self.dynamic: list[int] = []
        self.assigned = False
        self.conditional = False  # dopo IF, ELSE o WHILE
        self.copying = False  # dopo COPY
        self.renames = self.rebuilds = self.nocheck = False

    # ------------------------------------------------ servizi
    def report(self, i: int, code: str, reason: str) -> None:
        self.scan.report(self.tokens[i][3], code, f"{reason}: {self._snippet(i)}")

    def _snippet(self, i: int) -> str:
        """Le prime parole dell'istruzione, fino al primo valore assegnato: un valore puo essere
        un segreto, e tra virgolette doppie una lettura lo prende per un nome."""
        stop = next((j for j in range(i, i + 9) if self.keys[j] in ("=", "BY")), i + 9)
        shown = ["'…'" if kind in _LITERALS else f'"{clip(text, 40)}"' if kind == _NAME
                 else clip(text, 40) for _, kind, text, _ in self.tokens[i:stop]]
        return clip(" ".join(shown).replace(" . ", "."), 160)

    def name(self, i: int) -> tuple[str, int]:
        """(nome di oggetto che parte da `i`, elemento successivo)."""
        parts = []
        while i < len(self.tokens) and self.tokens[i][1] in (_WORD, _NAME):
            key, kind, text, _ = self.tokens[i]
            parts.append(text.lower() if kind == _WORD else text)
            i += 1
            if self.keys[i] != ".":
                break
            i += 1
        if len(parts) == 2 and parts[0] in ("public", "dbo"):  # schema predefinito
            parts = parts[1:]
        return ".".join(parts), i

    def is_new(self, i: int) -> bool:
        """La tabella il cui nome comincia in `i` e stata creata, vuota, in questo file."""
        return self.name(i)[0] in self.scan.created

    def skip(self, i: int, *words: str) -> int:
        """Salta la sequenza `words` se comincia in `i`."""
        return i + len(words) if tuple(self.keys[i:i + len(words)]) == words else i

    def close_pending(self) -> None:
        while self.pending and self.pending[-1][0] >= self.depth:
            i = self.pending.pop()[1]
            self.report(i, "DESTRUCTIVE_OPERATION", f"{self.keys[i]} senza WHERE, tocca tutte le "
                        "righe")

    def end_clause(self, i: int) -> None:
        clause, self.clause = self.clause, _Clause(i)
        if self.alter_new:
            return
        if clause.index:
            self.builds.append((clause.start, True, "costruisce un indice bloccando le scritture"))
        if clause.rewrite:
            self.builds.append((clause.start, False, "colonna con un valore diverso per riga, "
                                "riscrive la tabella con un blocco"))
        if clause.check and not self.nocheck:
            self.report(clause.start, "SQL_UNCHECKED", "vincolo verificato su tutte le righe "
                        "esistenti, può bloccare le scritture")
        if clause.not_null and not clause.filled:
            self.builds.append((clause.start, False, "colonna NOT NULL senza DEFAULT, fallisce o "
                                "blocca su una tabella con righe"))

    def close_add(self, i: int) -> None:
        if self.add is not None and self.add >= self.depth:
            self.end_clause(i)
            self.add = None

    def close_builds(self) -> None:
        for i, is_index, reason in self.builds:
            if not self.lock_free and not (is_index and self.online):
                self.report(i, "LOCKING_OPERATION", reason)
        self.builds = []
        self.online = self.lock_free = False

    def new_operation(self, i: int) -> None:
        self.close_pending()
        self.close_add(i)

    # ------------------------------------------------ parole chiave
    def on_select(self, i: int) -> None:
        self.new_operation(i)

    def on_dml(self, i: int) -> None:
        verb, before, after = self.keys[i], self.keys[i - 1], self.keys[i + 1]
        if after in _EVENT_AFTER or (before in _EVENT_BEFORE and after != "FROM"):
            return  # evento di un trigger, privilegio, FOR UPDATE
        if before == "ON" and (after in _FK_ACTIONS or (verb == "UPDATE" and after in _NOW)):
            return
        if verb == "UPDATE" and (after in ("SET", "STATISTICS", "(") or before == "KEY"):
            return  # MERGE, ON CONFLICT, ON DUPLICATE KEY, UPDATE(colonna) nei trigger
        self.new_operation(i)
        self.alter = False
        self.pending.append((self.depth, i))

    def on_where(self, i: int) -> None:
        if not self.pending or self.pending[-1][0] != self.depth:
            return
        start = self.pending.pop()[1]
        if self._always_true(i + 1):
            self.report(start, "DESTRUCTIVE_OPERATION",
                        f"{self.keys[start]} con un WHERE sempre vero, tocca tutte le righe")

    def _always_true(self, i: int) -> bool:
        """La condizione che parte da `i` non limita le righe: solo confronti tra costanti, o uno
        di questi unito da `OR`. Le parentesi si ignorano: l'errore possibile e un falso allarme."""
        parts: list[tuple[bool, str]] = []  # (e costante e vera, connettivo che la segue)
        part: list[_Token] = []
        depth = 0
        while True:
            key = self.keys[i]
            if key == "(":
                if part and part[-1][0] not in ("NOT", "=", "<", ">"):  # funzione, IN (...)
                    part.append(self.tokens[i])
                depth += 1
            elif key == ")":
                depth -= 1
            ended = (depth < 0 or key in ("DELETE", "UPDATE") or (key in _CONDITION_ENDS and not
                                                                 (key == "SELECT" and depth)))
            if ended or key in ("AND", "OR"):
                truth, more = _constant(part)
                ended = ended or more
                parts.append((truth, "" if ended else key))
                part = []
                if ended:
                    break
            elif key not in ("(", ")"):
                part.append(self.tokens[i])
            i += 1
        return all(truth for truth, _ in parts) or any(
            truth and "OR" in (after, parts[n - 1][1] if n else "")
            for n, (truth, after) in enumerate(parts))

    def on_drop(self, i: int) -> None:
        keys, after = self.keys, self.keys[i + 1]
        if after in ("ON", ",", "TO") or (keys[i - 1] == "COMMIT" and keys[i - 2] == "ON"):
            return  # privilegio, ON COMMIT DROP
        self.new_operation(i)
        altering_column = i >= 2 and (keys[i - 2] == "ALTER" or (
            i >= 3 and keys[i - 2] == "COLUMN" and keys[i - 3] == "ALTER"))
        if after in ("NOT", "DEFAULT") or (altering_column and after in ("EXPRESSION",
                                                                        "IDENTITY")):
            return
        reason = ("toglie un vincolo, i dati non sono più garantiti" if after == "CONSTRAINT"
                  else "elimina un oggetto o una colonna")
        self.report(i, "DESTRUCTIVE_OPERATION", reason)

    def on_truncate(self, i: int) -> None:
        if self.keys[i + 1] in _EVENT_AFTER | {"("}:
            return  # privilegio, evento di un trigger, funzione TRUNCATE(x, n)
        self.new_operation(i)
        self.report(i, "DESTRUCTIVE_OPERATION", "svuota la tabella")

    def on_alter(self, i: int) -> None:
        self.new_operation(i)
        keys = self.keys
        table = next((j for j in (i + 1, i + 2) if keys[j] == "TABLE"), None)
        if table is not None:
            self.close_builds()
            self.alter, self.renames, self.nocheck = True, True, False
            start = self.skip(self.skip(table + 1, "IF", "EXISTS"), "ONLY")
            self.alter_new = self.is_new(start)
            self.check_action(self.name(start)[1])
            return
        column = keys[i + 1] == "COLUMN"
        if not self.alter and not column:
            self.alter_object(i)
            return
        after = i + 3 if column else i + 2  # dopo il nome della colonna
        if (keys[after] == "TYPE" or (keys[after] == "SET" and keys[after + 1] == "DATA")
                or (column and keys[after] not in _COLUMN_CLAUSES)):
            self.report(i, "DESTRUCTIVE_OPERATION", "cambia il tipo di una colonna, può perdere "
                        "dati e riscrivere la tabella")
        elif keys[after:after + 3] == ["SET", "NOT", "NULL"] and not self.alter_new:
            self.builds.append((i, False, "NOT NULL su una colonna esistente, legge tutta la "
                                "tabella con un blocco"))

    def check_action(self, i: int) -> None:
        """L'azione di ALTER TABLE che comincia in `i` e tra quelle con una regola o innocue."""
        key = self.keys[i]
        if (key not in _ALTER_ACTIONS and i < len(self.tokens) and self.tokens[i][1] == _WORD
                and not (key == "SET" and self.keys[i + 1] == "(")):
            self.report(i, "SQL_UNCHECKED", "azione di ALTER TABLE senza una regola, valutala tu")

    def alter_object(self, i: int) -> None:
        """ALTER di cio che non e una tabella."""
        kind = self.keys[i + 1]
        if kind in _EVENT_AFTER | {"ANY"}:
            return  # privilegio
        self.close_builds()
        action = self.keys[self.name(self.skip(i + 2, "IF", "EXISTS"))[1]]
        self.renames = kind not in ("INDEX", "TRIGGER", "POLICY")
        self.rebuilds = kind == "INDEX"
        if kind in _ALTER_OBJECTS or action in ("RENAME", "OWNER", "DROP") or (
                kind == "TYPE" and action == "ADD") or (
                kind == "INDEX" and "REBUILD" in self.keys[i + 3:i + 12]) or (
                kind == "INDEX" and "REORGANIZE" in self.keys[i + 3:i + 12]):
            return
        self.report(i, "SQL_UNCHECKED", "istruzione senza una regola, valutala tu")

    def on_rebuild(self, i: int) -> None:
        if self.alter or self.rebuilds:
            self.builds.append((i, True, "ricostruisce l'indice o la tabella con un blocco"))

    def on_convert(self, i: int) -> None:
        if self.alter and self.keys[i + 1] == "TO":
            self.close_add(i)
            self.report(i, "DESTRUCTIVE_OPERATION", "cambia la codifica dei testi, può perdere "
                        "caratteri e ferma le scritture")

    def on_replace(self, i: int) -> None:
        if self.keys[i + 1] == "INTO" or (i == 0 and self.keys[1] != "("):
            self.new_operation(i)
            self.report(i, "DESTRUCTIVE_OPERATION", "elimina e reinserisce le righe con la stessa "
                        "chiave")

    def on_maintenance(self, i: int) -> None:
        """REINDEX, VACUUM FULL e CLUSTER di PostgreSQL."""
        if i:
            return
        options = self.keys[1:8]
        if (self.keys[0] == "REINDEX" and "CONCURRENTLY" not in options
                or self.keys[0] == "VACUUM" and "FULL" in options or self.keys[0] == "CLUSTER"):
            self.report(0, "LOCKING_OPERATION", "riscrive tabella o indici con un blocco")

    def on_insert(self, i: int) -> None:
        if self.keys[i + 1] not in _EVENT_AFTER | {"("}:
            self.new_operation(i)

    def on_condition(self, i: int) -> None:
        if self.keys[i + 1] != "EXISTS" and self.keys[i + 1:i + 3] != ["NOT", "EXISTS"]:
            self.conditional = True
        elif i == 0 or self.keys[i - 1] not in _OBJECT_WORDS:
            self.conditional = True

    def on_nocheck(self, i: int) -> None:
        self.nocheck = self.nocheck or self.keys[i + 1] == "ADD"

    def on_change(self, i: int) -> None:
        if self.alter and self.keys[i - 1] not in _NAME_FOLLOWS:
            self.close_add(i)
            self.report(i, "DESTRUCTIVE_OPERATION", "ridefinisce una colonna, può perdere dati e "
                        "riscrivere la tabella")

    def on_rename(self, i: int) -> None:
        after = self.keys[i + 1]
        if after == "TABLE" or (self.renames and self.keys[i - 1] not in _NAME_FOLLOWS
                                and after not in ("CONSTRAINT", "INDEX", "KEY")):
            self.close_add(i)
            self.report(i, "DESTRUCTIVE_OPERATION", "rinomina incompatibile con il codice in uso")

    def on_sp_rename(self, i: int) -> None:
        if self.keys[i - 1] in ("EXEC", "EXECUTE"):
            return  # gia visto da on_execute
        self.report(i, "DESTRUCTIVE_OPERATION", "rinomina incompatibile con il codice in uso")

    def on_create(self, i: int) -> None:
        self.new_operation(i)
        self.close_builds()
        self.alter = self.renames = self.rebuilds = False
        keys, j = self.keys, i + 1
        while keys[j] in _CREATE_MODIFIERS:
            j += 1
        if keys[j] == "TABLE":
            if "REPLACE" in keys[i + 1:j]:
                self.report(i, "DESTRUCTIVE_OPERATION", "sostituisce la tabella e i suoi dati")
            elif keys[j + 1] != "IF" and self.scan.certain and not self.conditional:
                name = self.name(j + 1)[0]
                if name:  # `#temp` di SQL Server non ha un nome leggibile qui
                    self.scan.created.add(name)
        elif keys[j] == "INDEX" and keys[j + 1] != "CONCURRENTLY":
            on = next((k for k in range(j + 1, min(j + 12, len(self.tokens)))
                       if keys[k] == "ON"), None)
            if on is None or not self.is_new(self.skip(on + 1, "ONLY")):
                self.builds.append((i, True, "crea un indice bloccando le scritture"))

    def on_add(self, i: int) -> None:
        if (self.alter and self.keys[i - 1] not in _NAME_FOLLOWS
                and self.keys[i + 1] != "GENERATED"):  # ALTER COLUMN c ADD GENERATED: non riscrive
            self.close_add(i)
            self.add = self.depth + 1 if self.keys[i + 1] == "(" else self.depth
            self.clause = _Clause(i)

    def on_clause_word(self, i: int) -> None:
        """Una parola dentro la voce di ADD, alla sua stessa profondita."""
        key, before, after = self.keys[i], self.keys[i - 1], self.keys[i + 1]
        if self.add != self.depth:
            return
        clause = self.clause
        named = before in _COLUMN_NAME_AFTER  # potrebbe essere il nome della colonna
        if key == "NOT":
            clause.not_null = clause.not_null or after == "NULL"
            clause.check = clause.check and after != "VALID"
        elif key == "USING":
            clause.index = clause.index and after != "INDEX"
        elif key in ("INDEX", "KEY", "FULLTEXT", "SPATIAL"):
            if named and self.scan.dialect != "postgres":  # PostgreSQL non ha ADD INDEX
                clause.index = True
        elif key in ("UNIQUE", "PRIMARY"):
            clause.index = True
        elif key == "EXCLUDE":
            clause.index = clause.index or after in ("USING", "(")
        elif key in ("FOREIGN", "CHECK", "REFERENCES"):
            clause.check = clause.check or not named or after in ("KEY", "(")
        elif not named:
            clause.rewrite = clause.rewrite or key in _REWRITES or (
                key == "DEFAULT" and self._differs_by_row(i + 1))
            if key in _FILLED and not (key == "DEFAULT" and after == "NULL"):
                clause.filled = True

    def _differs_by_row(self, i: int) -> bool:
        """Il default che parte da `i` chiama una funzione che non e nota come uguale per tutte
        le righe (`gen_random_uuid()`, `NEWID()`)."""
        for j in range(i, i + 12):
            key = self.keys[j]
            if key in _DEFAULT_ENDS or key == ",":
                return False
            cast = self.keys[j - 1] in (":", "::")  # `::varchar(9)`
            if (self.keys[j + 1] == "(" and self.tokens[j][1] in (_WORD, _NAME)
                    and key not in _STABLE and not cast):
                return True
        return False

    def on_option(self, i: int) -> None:
        value = self.keys[i + 2] if self.keys[i + 1] == "=" else self.keys[i + 1]
        if self.keys[i] == "ONLINE":
            self.online = self.online or value == "ON"
        elif self.keys[i] == "ALGORITHM":  # INSTANT fallisce se servirebbe un blocco
            self.lock_free = self.lock_free or value == "INSTANT"
        else:
            self.lock_free = self.lock_free or value == "NONE"

    def on_begin(self, i: int) -> None:
        if self.keys[i + 1] not in (_END, "TRAN", "TRANSACTION", "WORK", "TRY"):
            self.scan.certain = False  # un blocco puo dipendere da una condizione

    def on_declare(self, i: int) -> None:
        self.new_operation(i)
        self.assigned = True

    def on_execute(self, i: int) -> None:
        keys = self.keys
        if (keys[i - 1] in ("GRANT", "REVOKE", "DENY", "DEALLOCATE", ",")
                or keys[i + 1] in ("ON", ",", "TO", "FUNCTION", "PROCEDURE", "AS")
                or (keys[i] == "PREPARE" and keys[i + 2] in ("AS", "("))
                or (keys[i] == "SP_EXECUTESQL" and keys[i - 1] in ("EXEC", "EXECUTE", "="))):
            return
        self.new_operation(i)
        called = i + 3 if self.keys[i + 2] == "=" else i + 1  # EXEC @esito = procedura
        if self.name(called)[0].lower().rsplit(".", 1)[-1] == "sp_rename":
            self.report(i, "DESTRUCTIVE_OPERATION", "rinomina incompatibile con il codice in uso")
            return
        self.dynamic.append(i)

    # ------------------------------------------------ passata
    def run(self) -> None:
        keys, tokens = self.keys, self.tokens
        self._first_word()
        for i in range(len(tokens)):
            key = keys[i]
            if key == "(":
                self.depth += 1
            elif key == ")":
                self.new_operation(i)
                self.depth = max(0, self.depth - 1)
            elif key == ",":
                if self.add == self.depth:
                    self.end_clause(i + 1)
                if self.alter and not self.depth and self.scan.dialect != "sqlserver":
                    self.check_action(i + 1)  # SQL Server: puo essere un'altra colonna di ADD
            elif key == "=":
                if i and (tokens[i - 1][1] == _VARIABLE or keys[i - 1] == ":"
                          or (i > 1 and tokens[i - 2][1] == _VARIABLE)):
                    self.assigned = True
            elif self.copying and key in ("FROM", "TO"):
                self.on_copy_target(i)
            elif key in _HANDLERS and (i == 0 or keys[i - 1] != "."):
                _HANDLERS[key](self, i)
        self.depth = 0
        self.new_operation(len(tokens))
        self.close_builds()
        self._nested()

    def on_copy(self, i: int) -> None:
        self.copying = True

    def on_copy_target(self, i: int) -> None:
        if self.keys[i + 1] == "PROGRAM":
            self.report(i, "DYNAMIC_SQL", "COPY esegue un programma sul server, non analizzato")
        elif i + 1 < len(self.tokens) and self.tokens[i + 1][1] in _LITERALS:
            self.report(i, "SQL_UNCHECKED", "COPY legge o scrive un file del server, valutalo tu")

    def _first_word(self) -> None:
        key, kind = self.tokens[0][:2]
        if self.scan.level or key == "(":
            return
        if key == "SOURCE":
            self.report(0, "DYNAMIC_SQL", "legge un altro file, contenuto non analizzato")
        elif key.rstrip("$") not in _KNOWN or (key == "DELIMITER" and len(self.tokens) > 1
                                   and self.tokens[1][1] in (*_LITERALS, _NAME)):
            self.report(0, "SQL_UNCHECKED", "istruzione senza una regola, valutala tu")

    def _command(self, i: int) -> list[_Token] | None:
        """I testi che compongono per intero il comando di `EXECUTE` in `i`; `None` se vi entra
        una variabile, una funzione o il nome di una procedura."""
        keys, texts = self.keys, []
        complete = False  # l'ultimo elemento chiude un testo: puo finire qui
        j = i + 1
        if keys[i] == "PREPARE" and keys[j + 1] == "FROM":
            j += 2
        while True:
            key = keys[j]
            token = self.tokens[j] if j < len(self.tokens) else None
            if token is not None and token[1] in _LITERALS:
                texts.append(token)
                complete = True
            elif key in ("+", "|"):
                complete = False
            elif (key in ("(", "IMMEDIATE", "SP_EXECUTESQL")
                  or (key == "=" and keys[j - 1][:1] == "@")
                  or (key[:1] == "@" and keys[j + 1] == "=")
                  or (key == "N" and self.tokens[j + 1:j + 2]
                      and self.tokens[j + 1][1] in _LITERALS)):
                if complete and key != "N":
                    return texts
            elif key != ")":
                return texts if complete else None
            j += 1

    def _nested(self) -> None:
        """SQL dentro testi: corpi di DO, funzioni e procedure, comandi dinamici e assegnati."""
        keys = self.keys
        routine = keys[0] == "DO" or (keys[0] == "CREATE" and not
                                      {"FUNCTION", "PROCEDURE"}.isdisjoint(keys[1:5]))
        for i in self.dynamic:
            texts = self._command(i)
            if texts is None:
                self.report(i, "DYNAMIC_SQL", "comando composto altrove, contenuto non analizzato")
            elif len(texts) > 1:  # 'DR' + 'OP TABLE t'
                self.scan.nested("".join(_plain(t) for t in texts), texts[0][3], False)
        if not (routine or self.dynamic or self.assigned):
            return
        for token in self.tokens:
            if token[1] in _LITERALS:
                offset = token[3]
                broken = self.scan.nested(_plain(token), offset, token[1] == _BODY)
                if broken and (routine or self.dynamic):
                    self.scan.report(offset, "DYNAMIC_SQL",
                                     "SQL dentro un testo leggibile solo in parte")


_HANDLERS = {
    "SELECT": _Statement.on_select, "MERGE": _Statement.on_select,
    "DELETE": _Statement.on_dml, "UPDATE": _Statement.on_dml, "WHERE": _Statement.on_where,
    "DROP": _Statement.on_drop, "TRUNCATE": _Statement.on_truncate,
    "ALTER": _Statement.on_alter, "MODIFY": _Statement.on_change, "CHANGE": _Statement.on_change,
    "RENAME": _Statement.on_rename, "SP_RENAME": _Statement.on_sp_rename,
    "COPY": _Statement.on_copy, "CREATE": _Statement.on_create, "ADD": _Statement.on_add,
    "LOCK": _Statement.on_option, "ONLINE": _Statement.on_option,
    "ALGORITHM": _Statement.on_option, "REBUILD": _Statement.on_rebuild,
    "CONVERT": _Statement.on_convert, "REPLACE": _Statement.on_replace,
    "REINDEX": _Statement.on_maintenance, "VACUUM": _Statement.on_maintenance,
    "CLUSTER": _Statement.on_maintenance, "INSERT": _Statement.on_insert,
    "IF": _Statement.on_condition, "ELSE": _Statement.on_condition,
    "WHILE": _Statement.on_condition, "NOCHECK": _Statement.on_nocheck,
    "BEGIN": _Statement.on_begin, "DECLARE": _Statement.on_declare,
    **dict.fromkeys(("EXEC", "EXECUTE", "PREPARE", "SP_EXECUTESQL", "CALL"), _Statement.on_execute),
    **dict.fromkeys(("NOT", "USING", "UNIQUE", "PRIMARY", "INDEX", "KEY", "FULLTEXT", "SPATIAL",
                     "EXCLUDE", "FOREIGN", "CHECK", "REFERENCES", *_FILLED, *_REWRITES),
                    _Statement.on_clause_word),
}


class _Scan:
    """Lettura di un testo in un dialetto; `found`: (posizione, codice) -> messaggio."""

    def __init__(self, dialect: str, server: tuple[str, int]) -> None:
        self.dialect, self.server = dialect, server
        self.seen: set[tuple[bool, int]] = set()  # commenti condizionali, anche nei testi interni
        self.found: dict[tuple[int, str], str] = {}
        self.created: set[str] = set()  # tabelle create di sicuro in questo file: vuote
        self.certain = True
        self.level = 0
        self.base = 0
        self.fixed = False  # le posizioni interne non corrispondono al file

    def report(self, offset: int, code: str, message: str) -> None:
        self.found.setdefault((self.base if self.fixed else self.base + offset, code), message)

    def read(self, text: str) -> tuple[int, int | None]:
        """(istruzioni lette, posizione del testo mai chiuso o `None`)."""
        lexer = _Lexer(text, self.dialect, self.server)
        count = 0
        for tokens in lexer.statements():
            count += 1
            _Statement(tokens, self).run()
        self.seen |= lexer.seen
        if not self.level:  # dentro un corpo o una stringa il client non tocca nulla
            for note in lexer.notes:
                self.report(*note)
        return count, lexer.broken

    def nested(self, text: str, offset: int, exact: bool) -> bool:
        """Legge l'SQL contenuto in un testo; `True` se resta aperto un commento o una stringa.
        `exact`: le posizioni del testo corrispondono a quelle del file."""
        if self.level >= _MAX_NESTING:
            self.report(offset, "SQL_UNREADABLE",
                        f"SQL annidato oltre {_MAX_NESTING} livelli, non analizzato")
            return False
        saved = self.level, self.base, self.fixed, self.certain
        self.base = self.base if self.fixed else self.base + offset
        self.fixed = self.fixed or not exact
        self.level += 1
        self.certain = False
        broken = self.read(text)[1]
        self.level, self.base, self.fixed, self.certain = saved
        return broken is not None


@dataclass
class Finding:
    code: str
    line: int
    message: str


@dataclass
class SqlScan:
    statements: int
    findings: list[Finding] = field(default_factory=list)


def scan_sql(text: str, dialect: str | tuple[str, ...] | None) -> SqlScan:
    """Rilievi di un file SQL, in ordine di posizione. `dialect`: uno, piu d'uno o `None` (tutti):
    i rilievi delle letture si sommano, e chi viene solo da alcune lo dice. In MySQL un commento
    `/*!` si esegue o si salta secondo la versione del server: si legge come ognuno di loro. Il
    testo e `SQL_UNREADABLE` se nessun dialetto arriva in fondo."""
    dialects = DIALECTS if dialect is None else (dialect,) if isinstance(dialect, str) else dialect
    merged: dict[tuple[int, str], tuple[str, list[str]]] = {}
    statements = 0
    broken: list[int] = []
    for name in dialects:
        stops = []
        todo, done, seen_comments = [("mysql", _OLDEST)], set(), set()
        while todo:
            if len(done) == _MAX_SERVERS:
                merged[(0, "SQL_UNREADABLE")] = (
                    "commenti condizionali per troppe versioni diverse di MySQL: ne sono state "
                    f"lette {_MAX_SERVERS}, dividi il file", [name])
                break
            scan = _Scan(name, todo[0])
            done.add(todo[0])
            count, stopped = scan.read(text)
            # una soglia puo comparire solo in un testo che un altro server esegue
            seen_comments |= scan.seen
            todo = [s for s in _servers(seen_comments) if s not in done]
            statements = max(statements, count)
            if stopped is not None:
                stops.append(stopped)
            for key, message in scan.found.items():
                seen = merged.setdefault(key, (message, []))[1]
                if name not in seen:
                    seen.append(name)
        if stops:
            broken.append(min(stops))
    if len(broken) == len(dialects):
        merged[(max(broken), "SQL_UNREADABLE")] = (
            "commento, stringa o nome mai chiuso: da qui in poi il file non è analizzato",
            list(dialects))
    newlines = [m.start() for m in re.finditer("\n", text)]
    findings = []
    for offset, code in sorted(merged):
        message, seen = merged[(offset, code)]
        if len(seen) < len(dialects):
            message += f" (letto come {', '.join(seen)}; indica --dialect se è un altro)"
        findings.append(Finding(code, bisect_right(newlines, offset - 1) + 1, message))
    return SqlScan(statements, findings)


_WARNINGS = ("DYNAMIC_SQL", "SQL_UNCHECKED")  # da leggere, non da soli un fallimento


def project_dialects(root: Path) -> tuple[str, ...]:
    """I dialetti di `stack.databases` di project.yaml; tutti se manca o contiene altro."""
    try:
        project = config.load_project(root)
    except AvtError as exc:
        if exc.code == "CONFIG_MISSING":
            return DIALECTS
        raise
    stack = project.get("stack")
    names = stack.get("databases") if isinstance(stack, dict) else None
    if not isinstance(names, list) or not names:
        return DIALECTS
    known = {_DATABASES.get(n.strip().lower()) if isinstance(n, str) else None for n in names}
    return DIALECTS if None in known else tuple(d for d in DIALECTS if d in known)


def check_files(root: Path, files: list[str], dialect: str | None
                ) -> tuple[dict, list[Detail]]:
    """Analisi dei file indicati. Uscita `{"dialects", "files": [{"path", "statements"}]}`; un
    file senza istruzioni -> `NO_SQL_STATEMENTS`."""
    root = Path(root)
    dialects = (dialect,) if dialect else project_dialects(root)
    details = CappedDetails()
    listed = []
    for arg in files:
        path, text = inputs.read_text(root, arg, label="File SQL", missing_code="INPUT_NOT_FOUND",
                                      errors="strict", raw_newlines=True)
        text = text.replace("\r\n", "\n")
        if "\r" in text:  # secondo il server chiude o no un commento: la lettura sarebbe incerta
            raise AvtError("INPUT_UNREADABLE", "File SQL con ritorni a capo isolati (CR senza LF), "
                           f"salvalo con LF o CRLF: {clip(arg)}", status="fail")
        if "\x00" in text:  # UTF-16 senza BOM: le parole chiave non si riconoscerebbero
            raise AvtError("INPUT_UNREADABLE", f"File SQL non e testo UTF-8: {clip(arg)}",
                           status="fail")
        where = clip(rel_posix(inputs.locate(root, arg, label="File SQL")[0], path))
        scan = scan_sql(text, dialects)
        listed.append({"path": where, "statements": scan.statements})
        if not scan.statements and not scan.findings:
            details.add(Detail("NO_SQL_STATEMENTS", "warning",
                               "Nessuna istruzione SQL da analizzare", where))
        for f in scan.findings:
            details.add(Detail(f.code, "warning" if f.code in _WARNINGS else "error",
                               f.message, f"{where}:{f.line}"))
    return {"dialects": list(dialects), "files": listed}, details.result()
