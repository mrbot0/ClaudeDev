"""Compilazione di uno schema SQL (04 §3.2): SQLite in memoria, oppure PostgreSQL in un contenitore
usa e getta, solo se Docker è attivo e un'immagine `postgres` è già sulla macchina.

Lo schema è un dato non fidato e contiene solo definizioni: ogni istruzione fuori dall'elenco chiuso
`_DEFINITION` è un errore e niente viene eseguito. Il testo si divide con le regole lessicali del motore
scelto, perché ciò che per uno è una stringa per l'altro può essere un comando. SQLite gira in un
processo figlio con tempo massimo (`ddlworker.py`); il contenitore di PostgreSQL non ha rete, ha tetti di
memoria e CPU, il disco in sola lettura e vede solo una copia delle istruzioni."""

import json
import re
import secrets
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from avt import ddlworker, inputs, tools
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

ENGINES = ("sqlite", "postgres")
TIMEOUT_S = 20.0
DOCKER_TIMEOUT_S = 120.0

_SQLITE = re.compile(r"(?P<skip>\s+|--[^\n]*|/\*.*?(?:\*/|\Z))"
                     r"""|(?P<text>'[^']*(?:'|\Z)|"[^"]*(?:"|\Z)|`[^`]*(?:`|\Z)|\[[^\]]*(?:\]|\Z))"""
                     r"|(?P<end>;)|(?P<word>[^\W\d][\w$]*)|(?P<other>.)", re.S)
# PostgreSQL: commenti annidati, stringhe E'' con la barra inversa, $tag$, nessun [nome] o `nome`
_ID = r"[A-Za-z_\x80-\U0010ffff]"
_POSTGRES = re.compile(r"(?P<skip>[ \t\r\n\f\v]+|--[^\n\r]*)|(?P<comment>/\*)"
                       r"|(?P<escaped>[eE]'(?:[^'\\]|''|\\(?:.|\Z))*(?P<e_end>'|\Z))"
                       rf"|(?P<dollar>\$(?P<tag>(?:{_ID}(?:{_ID}|[0-9])*)?)\$.*?(?P<d_end>\$(?P=tag)\$|\Z))"
                       r"""|(?P<text>'[^']*(?P<s_end>'|\Z)|"[^"]*(?P<q_end>"|\Z))"""
                       rf"|(?P<end>;)|(?P<word>{_ID}(?:{_ID}|[0-9$])*)|(?P<other>.)", re.S)
_JOINED = re.compile(r"[A-Za-z0-9_$.\x80-\U0010ffff]")
_COMMENT = re.compile(r"/\*|\*/")
_TRIGGER = re.compile(r"CREATE TRIGGER\b")
_TRANSACTION = re.compile(r"(BEGIN|COMMIT)(?: TRANSACTION)?(?: ;)?")
_COPY = " <AS>"  # `CREATE TABLE ... AS`
_DEFINITION = {
    "sqlite": re.compile(r"(?:CREATE (?:TABLE|(?:UNIQUE )?INDEX|VIEW|TRIGGER)|ALTER TABLE"
                         r"|DROP (?:TABLE|INDEX|VIEW|TRIGGER))\b"),
    "postgres": re.compile(r"(?:CREATE (?:TABLE|(?:UNIQUE )?INDEX|(?:OR REPLACE )?(?:VIEW|TRIGGER|FUNCTION)"
                           r"|MATERIALIZED VIEW|POLICY|TYPE|DOMAIN|SEQUENCE|SCHEMA)|ALTER TABLE|COMMENT ON"
                           r"|ALTER TYPE \S+(?: \? \S+)? ADD VALUE|ALTER SEQUENCE \S+(?: \? \S+)? OWNED BY"
                           r"|DROP (?:TABLE|INDEX|(?:MATERIALIZED )?VIEW|TRIGGER|FUNCTION|POLICY|TYPE|DOMAIN|SEQUENCE|SCHEMA))\b"),
}
_IMAGE = re.compile(r"postgres:[\w.-]+")
_SERVER_ERROR = re.compile(r"^ERROR:\s+(.*)(?:\nLINE (\d+):)?", re.M)
# Ogni istruzione arriva a psql con `-c`: va al server com'è, senza che psql cerchi i suoi comandi.
# Dopo ognuna si stampa il segno `$1`: quanti segni, tante istruzioni riuscite.
_SERVER = ("set -e; mark=$1; dir=$2; initdb -D /tmp/avt -U postgres -A trust -E UTF8 --locale=C >/dev/null; "
           "pg_ctl -D /tmp/avt -o \"-c listen_addresses='' -k /tmp\" -l /tmp/avt.log -w start >/dev/null; "
           "set --; for file in \"$dir\"/*.sql; do set -- \"$@\" -c \"$(cat \"$file\")\" -c \"SELECT '$mark'\"; done; "
           "exec psql -X -q -A -t -h /tmp -U postgres -v ON_ERROR_STOP=1 \"$@\"")
# limiti degli argomenti di un processo Linux: 128 KiB l'uno, con un margine sul totale
_MAX_ARGUMENT, _MAX_ARGUMENTS, _MAX_STATEMENTS = 120_000, 500_000, 2_000

_Outcome = tuple[str, dict, list[Detail]]


class _Unreadable(Exception):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(message)
        self.line = line


def _tokens(text: str, engine: str) -> Iterator[tuple[str, str, int, int, int]]:
    """(genere, testo, inizio, fine, riga) di ciò che non è spazio o commento."""
    if "\x00" in text:
        raise _Unreadable(text.count("\n", 0, text.index("\x00")) + 1, "Carattere NUL")
    pattern = _POSTGRES if engine == "postgres" else _SQLITE
    pos, line, last = 0, 1, ""
    while pos < len(text):
        match = pattern.match(text, pos)
        kind, end = match.lastgroup, match.end()
        if engine == "postgres":
            groups = match.groupdict()
            kind = next(k for k in ("skip", "comment", "escaped", "dollar", "text", "end", "word", "other")
                        if groups[k] is not None)
            if kind == "comment":
                end = _comment_end(text, end, line)
                kind = "skip"
            elif "" in (groups["e_end"], groups["d_end"], groups["s_end"], groups["q_end"]):
                raise _Unreadable(line, "Stringa, nome o blocco $$ non chiuso")
            elif kind in ("escaped", "dollar", "text") and _attached(text, pos):
                raise _Unreadable(line, "Stringa attaccata a ciò che la precede: metti uno spazio")
            elif match.group() == "\\":  # \i, \!, \q: li esegue psql, non il database
                raise _Unreadable(line, "Comando di psql (\\): in uno schema va solo SQL")
            elif last == "escaped" and match.group()[0] == "'":  # continua con le regole di E''
                raise _Unreadable(line, "Stringa E'' continuata da un'altra stringa: scrivila in un pezzo solo")
        if kind != "skip":
            yield kind, text[pos:end], pos, end, line
            last = kind
        line += text.count("\n", pos, end)
        pos = end


def _attached(text: str, pos: int) -> bool:
    """La stringa che comincia a `pos` tocca una cifra, un punto o un nome: dopo `1E'` psql può leggere una
    stringa diversa dalla nostra. Restano ammessi i prefissi `B`, `N` e `X` da soli."""
    if text[pos] == "'" and pos and text[pos - 1] in "bBnNxX":
        pos -= 1
    return pos > 0 and bool(_JOINED.match(text[pos - 1]))


def _comment_end(text: str, pos: int, line: int) -> int:
    depth = 1
    for match in _COMMENT.finditer(text, pos):
        depth += 1 if match.group() == "/*" else -1
        if not depth:
            return match.end()
    raise _Unreadable(line, "Commento non chiuso")


def statements(text: str, engine: str) -> list[tuple[int, str, str]]:
    """(riga d'inizio, testo, prime parole) di ogni istruzione. Per SQLite il corpo di un trigger finisce
    con `; END ;`. Un `AS` fuori dalle parentesi entra nelle prime parole: `CREATE TABLE ... AS`."""
    out: list[tuple[int, str, str]] = []
    start, start_line, depth, stop = None, 1, 0, 0
    head: list[str] = []
    before, last, trigger, copies = "", "", False, False
    for kind, token, begin, stop, line in _tokens(text, engine):
        if start is None:
            if kind == "end":
                continue
            start, start_line, head, depth, before, last, copies = begin, line, [], 0, "", "", False
        if len(head) < 8:
            head.append(token.upper() if kind == "word" else ";" if kind == "end" else "?")
            trigger = engine == "sqlite" and bool(_TRIGGER.match(" ".join(head)))
        if kind == "other":
            depth += (token == "(") - (token == ")")
        copies = copies or (kind == "word" and depth == 0 and token.upper() == "AS")
        if kind == "end" and (not trigger or (before == ";" and last == "END")):
            out.append((start_line, text[start:stop], " ".join(head) + _COPY * copies))
            start = None
        before, last = last, token.upper() if kind in ("word", "end") else ""
    if start is not None:
        out.append((start_line, text[start:stop], " ".join(head) + _COPY * copies))
    return out


def _definitions(text: str, engine: str) -> tuple[list[tuple[int, str, str]], list[tuple[int, str]]]:
    """(istruzioni, errori): solo definizioni, e ogni `BEGIN` con il suo `COMMIT`."""
    try:
        found = statements(text, engine)
    except _Unreadable as exc:
        return [], [(exc.line, str(exc))]
    errors: list[tuple[int, str]] = []
    opened = 0
    for line, _, head in found:
        transaction = _TRANSACTION.fullmatch(head)
        if transaction:
            if (transaction.group(1) == "BEGIN") == bool(opened):
                errors.append((line, "BEGIN e COMMIT vanno in coppia, senza annidarli"))
            opened = line if transaction.group(1) == "BEGIN" else 0
        elif not _DEFINITION[engine].match(head) or (head.startswith("CREATE TABLE") and head.endswith(_COPY)):
            errors.append((line, "non è una definizione di schema: qui vanno solo tabelle, indici, viste, trigger "
                                 "e le loro modifiche; i dati iniziali stanno in una migrazione"))
    if opened:
        errors.append((opened, "transazione aperta con BEGIN e mai chiusa con COMMIT"))
    return found, errors


def _failed(where: str, errors, extra: dict, total: int = 0) -> _Outcome:
    details = CappedDetails()
    for line, message in errors:
        details.add(Detail("DDL_ERROR", "error", clip(redact(message)), f"{where}:{line}"))
    if total > len(errors):
        details.add(Detail("DETAILS_TRUNCATED", "error", f"Mostrati {len(errors)} errori su {total}", where))
    return "fail", extra, details.result()


def _sqlite(where: str, found: list[tuple[int, str, str]]) -> _Outcome:
    extra = {"engine": "sqlite", "engine_version": "", "objects": 0}
    with tempfile.TemporaryDirectory(prefix="avt-ddl-", ignore_cleanup_errors=True) as tmp:
        source = Path(tmp) / "istruzioni.json"
        source.write_text(json.dumps([(line, sql) for line, sql, _ in found]), encoding="utf-8")
        run = tools.run([sys.executable, "-I", ddlworker.__file__, str(source)], Path(tmp), TIMEOUT_S)
    if run.timed_out:
        return "error", extra, [Detail("TOOL_TIMEOUT", "error", f"Oltre {TIMEOUT_S:g} secondi: uno schema non "
                                       "esegue calcoli lunghi", where)]
    try:
        data = json.loads(run.stdout) if run.returncode == 0 else None
    except ValueError:
        data = None
    if data is None:
        reason = run.stderr.strip().rpartition("\n")[2] or "il processo di controllo si è interrotto"
        return "error", extra, [Detail("TOOL_ERROR", "error", clip(redact(reason)), where)]
    extra.update(engine_version=data["version"], objects=data["objects"])
    if data["errors"]:
        return _failed(where, data["errors"], extra, data["error_total"])
    if not data["objects"]:
        return "not_run", extra, [Detail("NO_SQL_STATEMENTS", "warning", "Nessun oggetto creato", where)]
    details = [Detail("TYPES_NOT_VERIFIED", "info", "SQLite accetta qualunque nome di tipo: tipi, funzioni e "
                      "corpi dei trigger non sono verificati per PostgreSQL o altri motori", where)]
    if not data["quotes"]:
        details.append(Detail("SQL_UNCHECKED", "warning", "Con Python precedente alla 3.12 un nome sbagliato tra "
                              "virgolette doppie vale come stringa: quei nomi non sono verificati", where))
    return "pass", extra, details


# ---------------------------------------------------------------- PostgreSQL

def _unavailable(reason: str) -> _Outcome:
    return "not_run", {"engine": "postgres"}, [Detail(
        "ENGINE_NOT_AVAILABLE", "warning", f"PostgreSQL non disponibile: {reason}. Lo schema non è stato "
        "verificato per PostgreSQL")]


def _remove(name: str, folder: Path) -> list[Detail]:
    if tools.run(["docker", "rm", "--force", "--volumes", name], folder, 30.0).returncode == 0:
        return []
    # con `--rm` di solito non c'è più: è un problema solo se l'elenco lo mostra o non risponde
    left = tools.run(["docker", "ps", "--all", "--quiet", "--filter", f"name={name}"], folder, 30.0)
    if left.returncode == 0 and not left.stdout.strip():
        return []
    return [Detail("CLEANUP_INCOMPLETE", "warning", "Il contenitore di prova può essere rimasto: cercalo con "
                   f"docker ps -a --filter name={name}")]


def _postgres(where: str, found: list[tuple[int, str, str]]) -> _Outcome:
    sizes = [len(sql.encode("utf-8")) for _, sql, _ in found]
    if max(sizes) > _MAX_ARGUMENT or sum(sizes) > _MAX_ARGUMENTS or len(sizes) > _MAX_STATEMENTS:
        return "not_run", {"engine": "postgres"}, [Detail(
            "INPUT_TOO_LARGE", "warning", f"Per PostgreSQL al massimo {_MAX_STATEMENTS} istruzioni, {_MAX_ARGUMENT} byte "
            f"l'una e {_MAX_ARGUMENTS} in tutto: dividi lo schema", where)]
    with tempfile.TemporaryDirectory(prefix="avt-ddl-") as tmp:
        folder = Path(tmp)
        info = tools.run(["docker", "info", "--format", "{{.ServerVersion}}"], folder, 30.0)
        if info.missing or info.returncode != 0:
            return _unavailable("Docker non è installato" if info.missing else "Docker non risponde")
        listed = tools.run(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}", "postgres"],
                           folder, 30.0)
        image = next((i for i in listed.stdout.split() if _IMAGE.fullmatch(i) and listed.returncode == 0), None)
        if image is None:
            return _unavailable("nessuna immagine «postgres» sulla macchina (lo script non la scarica)")
        for number, (_, sql, _) in enumerate(found):
            copy = folder / f"{number:05d}.sql"
            copy.write_text(sql, encoding="utf-8", newline="")
            copy.chmod(0o644)
        folder.chmod(0o755)  # nel contenitore legge l'utente postgres
        name, mark = f"avt-ddl-{secrets.token_hex(6)}", f"avt-{secrets.token_hex(16)}"
        try:
            run = tools.run(["docker", "run", "--rm", "--name", name, "--pull", "never", "--network", "none",
                             "--memory", "512m", "--memory-swap", "512m", "--cpus", "1", "--pids-limit", "200",
                             "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "postgres",
                             "--read-only", "--tmpfs", "/tmp:rw,size=256m,mode=1777",
                             # i volumi dell'immagine resterebbero scrivibili sul disco, senza tetto
                             "--tmpfs", "/var/lib/postgresql:rw,size=1m",
                             "--tmpfs", "/var/lib/postgresql/data:rw,size=1m",
                             "--volume", f"{folder.as_posix()}:/ddl:ro", "--entrypoint", "sh", image, "-c",
                             _SERVER, "sh", mark, "/ddl"], folder, DOCKER_TIMEOUT_S)
        finally:
            left = _remove(name, folder)
    extra = {"engine": image}
    if run.timed_out:
        return "error", extra, [Detail("TOOL_TIMEOUT", "error", f"Oltre {DOCKER_TIMEOUT_S:g} secondi",
                                       where), *left]
    done = run.stdout.split().count(mark)
    failure = _SERVER_ERROR.search(run.stderr)
    if run.returncode == 1 and failure and done < len(found):
        line = found[done][0] + int(failure.group(2) or 1) - 1
        status, extra, details = _failed(where, [(line, failure.group(1))], extra)
        return status, extra, details + left
    if run.returncode != 0 or done != len(found):
        reason = run.stderr.strip() or "il contenitore non ha eseguito tutte le istruzioni"
        return "error", extra, [Detail("TOOL_ERROR", "error", clip(redact(reason)), where), *left]
    return "pass", extra, left


def check(root: Path, arg: str, engine: str) -> _Outcome:
    _, text = inputs.read_text(root, arg, label="schema SQL", missing_code="INPUT_NOT_FOUND", errors="strict")
    where, text = clip(arg), text.removeprefix("\ufeff")
    found, errors = _definitions(text, engine)
    if errors:
        return _failed(where, errors, {"engine": engine})
    if all(_TRANSACTION.fullmatch(head) for _, _, head in found):
        return "not_run", {"engine": engine}, [Detail("NO_SQL_STATEMENTS", "warning", "Nessuna definizione", where)]
    return _postgres(where, found) if engine == "postgres" else _sqlite(where, found)
