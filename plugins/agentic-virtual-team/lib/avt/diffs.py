"""Lettura di un diff unificato (o di un pacchetto di revisione) in file modificati."""

import re
from dataclasses import dataclass, field

from avt.errors import AvtError

_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
_ESCAPES = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, "\\": 92, '"': 34}
_QUOTED_HEADER = re.compile(r'^(?:"(?:[^"\\]|\\.)*"|a/.*?) ("(?:[^"\\]|\\.)*"|b/.*)$')


@dataclass
class FileChange:
    path: str
    status: str = "modified"  # added | modified | deleted | renamed
    binary: bool = False
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unparsed: bool = False  # percorso illeggibile: chi decide lo tratta come codice


def _diff_block(lines: list[str], strict: bool) -> list[str]:
    """Se c'è una riga `## Diff`, restituisce solo il blocco ```diff che la segue."""
    try:
        start = lines.index("## Diff")
    except ValueError:
        return lines
    out: list[str] = []
    inside = False
    for line in lines[start + 1:]:
        if not inside:
            if line.startswith("```diff"):
                inside = True
            continue
        if line == "```":
            break
        out.append(line)
    if strict and not any(line.strip() for line in out):
        raise AvtError("DIFF_INVALID",
                       "Il pacchetto ha `## Diff` ma nessun blocco diff con contenuto.",
                       status="fail")
    return out


def _unquote(raw: str) -> str | None:
    """Toglie le virgolette C di git (ottali = byte UTF-8); None se illeggibile."""
    body = raw[1:-1]
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out += ch.encode("utf-8")
            i += 1
        elif body[i + 1:i + 2] in _ESCAPES and body[i + 1:i + 2]:
            out.append(_ESCAPES[body[i + 1]])
            i += 2
        elif re.fullmatch(r"[0-7]{3}", body[i + 1:i + 4]):
            value = int(body[i + 1:i + 4], 8)
            if value > 255:
                return None
            out.append(value)
            i += 4
        else:
            return None
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _path(raw: str, prefixed: bool = True) -> str | None:
    """Percorso di una riga di intestazione, senza virgolette né `a/` `b/`; None se illeggibile."""
    raw = raw.strip() if raw.startswith('"') else raw.split("\t")[0].strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        unquoted = _unquote(raw)
        if unquoted is None:
            return None
        raw = unquoted
    elif raw.startswith('"'):
        return None
    if prefixed and raw[:2] in ("a/", "b/"):
        raw = raw[2:]
    return raw or None


def _git_header_path(rest: str) -> str | None:
    """Percorso di `diff --git a/P b/P` (anche con spazi o virgolette); None se illeggibile."""
    if '"' in rest:
        match = _QUOTED_HEADER.match(rest)
        return _path(match.group(1)) if match else None
    n = (len(rest) - 5) // 2
    if len(rest) % 2 == 1 and rest.startswith("a/") and rest[2:2 + n] == rest[n + 5:]:
        return rest[n + 5:]
    match = re.match(r"^a/(.*) b/(.*)$", rest)
    return match.group(2) if match else None


def _set_path(change: FileChange, path: str | None, raw: str) -> None:
    if path is None:
        change.path, change.unparsed = change.path or raw.strip(), True
    else:
        change.path, change.unparsed = path, False


def parse(text: str, strict: bool = True) -> list[FileChange]:
    """Un pacchetto senza blocco diff, o un diff senza file, è DIFF_INVALID (`strict=False` lo accetta)."""
    lines = _diff_block([line.rstrip("\r") for line in text.split("\n")], strict)
    changes: list[FileChange] = []
    cur: FileChange | None = None
    git = False  # il file corrente è nato da una riga `diff --git`
    headers_done = False
    old_left = new_left = 0  # righe ancora attese nel blocco `@@` corrente
    old_path: str | None = None
    for line in lines:
        if old_left > 0 or new_left > 0:
            tag = line[:1]
            if tag == "+" and new_left > 0:
                cur.added.append(line[1:])
                new_left -= 1
                continue
            if tag == "-" and old_left > 0:
                cur.removed.append(line[1:])
                old_left -= 1
                continue
            if tag == " " or line == "":
                old_left -= 1
                new_left -= 1
                continue
            if tag == "\\":
                continue
            old_left = new_left = 0  # blocco troncato: la riga è un'intestazione
        if line.startswith("diff --git "):
            rest = line[len("diff --git "):]
            cur = FileChange("")
            _set_path(cur, _git_header_path(rest), rest)
            changes.append(cur)
            git, headers_done, old_path = True, False, None
        elif line.startswith("--- ") and (cur is None or not git or headers_done):
            cur = FileChange("")
            changes.append(cur)
            git, headers_done = False, False
            old_path = _path(line[4:])
            if old_path is None:
                _set_path(cur, None, line[4:])
            elif old_path == "/dev/null":
                cur.status = "added"
        elif cur is None:
            continue
        elif line.startswith("--- "):
            old_path = _path(line[4:])
        elif line.startswith("+++ "):
            headers_done = True
            new = _path(line[4:])
            if new == "/dev/null":
                cur.status = "deleted"
                if old_path and old_path != "/dev/null":
                    _set_path(cur, old_path, "")
            elif new is not None:
                _set_path(cur, new, "")
            elif not git:
                _set_path(cur, None, line[4:])
        elif line.startswith("new file mode"):
            cur.status = "added"
        elif line.startswith("deleted file mode"):
            cur.status = "deleted"
        elif line.startswith("rename to "):
            cur.status = "renamed"
            _set_path(cur, _path(line[len("rename to "):], prefixed=False), line)
        elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            cur.binary = True
        else:
            match = _HUNK.match(line)
            if match:
                old_left = int(match.group(1)) if match.group(1) is not None else 1
                new_left = int(match.group(2)) if match.group(2) is not None else 1
    changes = [c for c in changes if c.path or c.unparsed]
    if strict and not changes:
        raise AvtError("DIFF_INVALID", "Il diff non contiene nessun file.", status="fail")
    return changes
