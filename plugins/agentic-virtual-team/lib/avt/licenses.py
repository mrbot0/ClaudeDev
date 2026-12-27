"""`license-check.py`: una dipendenza con la licenza L può stare in un progetto con la licenza P? (M5)

Tabella locale su identificativi SPDX per il caso di una libreria usata senza modifiche e distribuita
con il progetto. Segue la matrice di compatibilità della FSF per le licenze GNU. È un filtro, non un
parere legale: un identificativo, un'eccezione o un'espressione che non si conosce vale `unknown`,
mai compatibile. Nelle espressioni della dipendenza `OR` lascia scegliere e `AND` impone tutto; per il
progetto contano tutte le licenze scritte, perché chi lo riceve può scegliere ognuna."""

import re
from typing import NamedTuple

from avt.text import clip

COMPATIBLE, INCOMPATIBLE, UNKNOWN = "compatible", "incompatible", "unknown"
MAX_CHARS = 1000
MAX_DEPTH = 50
PROPRIETARY = "proprietary"

_PERMISSIVE = {
    "MIT", "MIT-0", "ISC", "0BSD", "BSD-2-Clause", "BSD-3-Clause", "Unlicense", "CC0-1.0", "Zlib",
    "BSL-1.0", "PSF-2.0", "BlueOak-1.0.0", "X11", "NCSA", "PostgreSQL", "WTFPL",
    "Unicode-3.0", "Unicode-DFS-2016", "libpng-2.0", "HPND", "curl", "Libpng"}
# permissive con clausole che la GPL vieta
_ADVERTISING = {"BSD-4-Clause", "OpenSSL", "Apache-1.1", "Apache-1.0", "Python-2.0"}
_LGPL21 = {"LGPL-2.1-only", "LGPL-2.1-or-later"}
_LGPL3 = {"LGPL-3.0-only", "LGPL-3.0-or-later"}
_EPL = {"EPL-1.0", "EPL-2.0", "CDDL-1.0", "CDDL-1.1"}
_WEAK = _LGPL21 | _LGPL3 | _EPL | {"MPL-2.0"}
_GPL2, _GPL2P = "GPL-2.0-only", "GPL-2.0-or-later"
_GPL3 = {"GPL-3.0-only", "GPL-3.0-or-later"}
_AGPL = {"AGPL-3.0-only", "AGPL-3.0-or-later"}
_STRONG = {_GPL2, _GPL2P} | _GPL3 | _AGPL
_RESTRICTED = {"BUSL-1.1", "SSPL-1.0", "Elastic-2.0", "CC-BY-NC-4.0", "CC-BY-NC-SA-4.0"}
_KNOWN = {name.lower(): name for name in (
    _PERMISSIVE | _ADVERTISING | _WEAK | _STRONG | _RESTRICTED | {"Apache-2.0"})}
# nomi SPDX ritirati: senza suffisso vuol dire "solo questa versione", con `+` "o successive"
for _name in ("GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0", "AGPL-3.0"):
    _KNOWN[_name.lower()] = f"{_name}-only"
    _KNOWN[f"{_name.lower()}+"] = f"{_name}-or-later"
# eccezione -> licenze con cui vale: permettono di usare la libreria da codice con qualunque licenza
_EXCEPTIONS = {
    "classpath-exception-2.0": {_GPL2, _GPL2P} | _GPL3,
    "gcc-exception-2.0": {_GPL2, _GPL2P}, "gcc-exception-3.1": _GPL3,
    "llvm-exception": {"Apache-2.0"},
}
_TOKEN = re.compile(r"\s*([()]|[A-Za-z0-9.+-]+)")


class Verdict(NamedTuple):
    verdict: str
    notes: tuple[str, ...] = ()


class _Invalid(Exception):
    pass


def _parse(text: str):
    """Albero `("OR"|"AND", figli)` oppure `(licenza, eccezione)`; `_Invalid` se non è SPDX."""
    text = text.strip()
    if not text or len(text) > MAX_CHARS:
        raise _Invalid
    tokens, at = [], 0
    while at < len(text):
        match = _TOKEN.match(text, at)
        if match is None:
            raise _Invalid
        tokens.append(match[1])
        at = match.end()
    position = 0

    def peek() -> str:
        return tokens[position].upper() if position < len(tokens) else ""

    def chain(word: str, item, depth: int):
        nonlocal position
        parts = [item(depth)]
        while peek() == word:
            position += 1
            parts.append(item(depth))
        return parts[0] if len(parts) == 1 else (word, parts)

    def either(depth: int):
        return chain("OR", both, depth)

    def both(depth: int):
        return chain("AND", atom, depth)

    def atom(depth: int):
        nonlocal position
        if depth > MAX_DEPTH or peek() in ("", ")", "AND", "OR", "WITH"):
            raise _Invalid
        token = tokens[position]
        position += 1
        if token == "(":
            inner = either(depth + 1)
            if peek() != ")":
                raise _Invalid
            position += 1
            return inner
        if peek() != "WITH":
            return token, None
        position += 1
        if peek() in ("", "(", ")", "AND", "OR", "WITH"):
            raise _Invalid
        position += 1
        return token, tokens[position - 1]

    tree = either(0)
    if position != len(tokens):
        raise _Invalid
    return tree


def _leaves(tree) -> list[tuple[str, str | None]]:
    if tree[0] in ("OR", "AND") and isinstance(tree[1], list):
        return [leaf for child in tree[1] for leaf in _leaves(child)]
    return [tree]


def _projects(text: str) -> list[str] | None:
    """Le licenze del progetto, `None` se una non si conosce."""
    if text.strip().lower() in (PROPRIETARY, "unlicensed", "licenseref-proprietary"):
        return [PROPRIETARY]
    try:
        leaves = _leaves(_parse(text))
    except _Invalid:
        return None
    names = []
    for name, exception in leaves:
        known = _KNOWN.get(name.lower())
        if known is None or (exception and known not in _EXCEPTIONS.get(exception.lower(), ())):
            return None
        names.append(known)
    return names


def compare(dependency: str, project: str) -> Verdict:
    """Esito per la licenza `dependency` in un progetto con licenza `project`."""
    projects = _projects(project)
    if projects is None:
        return Verdict(UNKNOWN, (f"licenza del progetto non riconosciuta: {clip(project) or 'vuota'}",))
    try:
        tree = _parse(dependency)
    except _Invalid:
        return Verdict(UNKNOWN, ("non è un'espressione SPDX: cerca l'identificativo su "
                                 "spdx.org/licenses",))
    return _evaluate(tree, projects)


def _evaluate(tree, projects: list[str]) -> Verdict:
    if tree[0] in ("OR", "AND") and isinstance(tree[1], list):
        results = [_evaluate(child, projects) for child in tree[1]]
        order = ((COMPATIBLE, UNKNOWN, INCOMPATIBLE) if tree[0] == "OR"
                 else (INCOMPATIBLE, UNKNOWN, COMPATIBLE))
        verdict = next(v for v in order if any(r.verdict == v for r in results))
        chosen = [r for r in results if r.verdict == verdict]
        if tree[0] == "OR" and verdict == COMPATIBLE:  # basta la scelta con meno condizioni
            chosen = [min(chosen, key=lambda r: len(r.notes))]
        return Verdict(verdict, tuple(dict.fromkeys(n for r in chosen for n in r.notes)))
    name, exception = tree
    known = _KNOWN.get(name.lower())
    if known is None:
        return Verdict(UNKNOWN, (f"licenza sconosciuta: {clip(name)}",))
    if exception:
        if known not in _EXCEPTIONS.get(exception.lower(), ()):
            return Verdict(UNKNOWN, (f"eccezione sconosciuta per {known}: {clip(exception)}",))
        return Verdict(COMPATIBLE, (f"grazie all'eccezione {clip(exception)}: le modifiche alla "
                                    "libreria restano sotto la sua licenza",))
    results = [_pair(known, p) for p in projects]
    bad = [r for r in results if r.verdict == INCOMPATIBLE]
    chosen = bad or results
    return Verdict(chosen[0].verdict, tuple(dict.fromkeys(n for r in chosen for n in r.notes)))


def _no(dependency: str, project: str) -> Verdict:
    return Verdict(INCOMPATIBLE, (f"{dependency} non è ammessa in un progetto {project}",))


def _pair(dep: str, project: str) -> Verdict:
    """Due licenze note."""
    if dep == project or dep in _PERMISSIVE:
        return Verdict(COMPATIBLE)
    if dep in _RESTRICTED:
        return _no(dep, project)
    gnu2 = project == _GPL2 or project in _LGPL21
    gnu = project in _STRONG or project in _LGPL21 | _LGPL3
    if dep in _ADVERTISING:
        return _no(dep, project) if gnu else Verdict(COMPATIBLE)
    later = "l'insieme si distribuisce con la versione 3 della licenza"
    if dep == "Apache-2.0":
        if project == _GPL2P or project == "LGPL-2.1-or-later":
            return Verdict(COMPATIBLE, (later,))
        return _no(dep, project) if gnu2 else Verdict(COMPATIBLE)
    if dep in _WEAK:
        note = (f"{dep}: le modifiche alla libreria restano sotto la sua licenza"
                + (" e l'utente deve poterla sostituire (collegamento dinamico)"
                   if dep.startswith("LGPL") else ""),)
        if gnu and dep in _EPL:
            return _no(dep, project)
        if dep in _LGPL3 and project == _GPL2:
            return _no(dep, project)
        if dep in _LGPL3 and project == _GPL2P:
            return Verdict(COMPATIBLE, (later,))
        return Verdict(COMPATIBLE, note)
    # licenze forti: solo progetti della stessa famiglia
    if dep == _GPL2:
        if project == _GPL2P:
            return Verdict(COMPATIBLE, ("l'insieme si distribuisce solo con la versione 2",))
        return _no(dep, project)
    if dep == _GPL2P:
        return Verdict(COMPATIBLE) if project in _STRONG else _no(dep, project)
    if project == _GPL2P or project in _GPL3 | _AGPL:
        notes = [later] if project == _GPL2P else []
        if dep in _AGPL and project not in _AGPL:
            notes.append("la parte AGPL obbliga a offrire il sorgente anche a chi usa il programma in "
                         "rete")
        return Verdict(COMPATIBLE, tuple(notes))
    return _no(dep, project)
