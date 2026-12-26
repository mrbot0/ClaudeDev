"""Glob con `**`: separatore `/`, confronto sensibile alle maiuscole."""

import re
from functools import lru_cache


@lru_cache(maxsize=256)
def _compile(pattern: str) -> "re.Pattern[str]":
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")  # zero o più cartelle
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")  # `**` alla fine (o a metà nome) vale tutto
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out), re.DOTALL)


def match(pattern: str, path: str) -> bool:
    """Vero se `path` corrisponde a `pattern` (i `\\` del percorso diventano `/`)."""
    return _compile(pattern).fullmatch(path.replace("\\", "/")) is not None


def match_any(patterns, path: str) -> bool:
    """Vero se `path` corrisponde ad almeno uno dei pattern."""
    return any(match(p, path) for p in patterns)
