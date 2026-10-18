"""Lettura di un diff unificato (o di un pacchetto di revisione) in file modificati."""

import re
from dataclasses import dataclass, field

_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


@dataclass
class FileChange:
    path: str
    status: str = "modified"  # added | modified | deleted | renamed
    binary: bool = False
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def _diff_block(lines: list[str]) -> list[str]:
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
    return out


def _clean(raw: str) -> str:
    raw = raw.split("\t")[0].strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        raw = raw[1:-1]
    return raw


def _strip_prefix(raw: str) -> str:
    raw = _clean(raw)
    return raw[2:] if raw[:2] in ("a/", "b/") else raw


def _git_header_path(rest: str) -> str:
    """Percorso di una riga `diff --git a/P b/P` (anche con spazi nel nome)."""
    n = (len(rest) - 5) // 2
    if len(rest) % 2 == 1 and rest.startswith("a/") and rest[2:2 + n] == rest[n + 5:]:
        return rest[n + 5:]
    match = re.match(r"^a/(.*) b/(.*)$", rest)
    return match.group(2) if match else rest


def parse(text: str) -> list[FileChange]:
    lines = _diff_block([line.rstrip("\r") for line in text.split("\n")])
    changes: list[FileChange] = []
    cur: FileChange | None = None
    git = False  # il file corrente è nato da una riga `diff --git`
    headers_done = False
    old_left = new_left = 0  # righe ancora attese nel blocco `@@` corrente
    old_path = ""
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
            cur = FileChange(_git_header_path(line[len("diff --git "):]))
            changes.append(cur)
            git, headers_done = True, False
        elif line.startswith("--- ") and (cur is None or not git or headers_done):
            cur = FileChange("")
            changes.append(cur)
            git, headers_done = False, False
            old_path = _strip_prefix(line[4:])
            cur.status = "added" if _clean(line[4:]) == "/dev/null" else "modified"
        elif cur is None or line.startswith("--- "):
            continue
        elif line.startswith("+++ "):
            headers_done = True
            if not git:
                new = _clean(line[4:])
                if new == "/dev/null":
                    cur.status, cur.path = "deleted", old_path
                else:
                    cur.path = _strip_prefix(new)
        elif line.startswith("new file mode"):
            cur.status = "added"
        elif line.startswith("deleted file mode"):
            cur.status = "deleted"
        elif line.startswith("rename to "):
            cur.status, cur.path = "renamed", _clean(line[len("rename to "):])
        elif line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            cur.binary = True
        else:
            match = _HUNK.match(line)
            if match:
                old_left = int(match.group(1)) if match.group(1) is not None else 1
                new_left = int(match.group(2)) if match.group(2) is not None else 1
    return [c for c in changes if c.path]
