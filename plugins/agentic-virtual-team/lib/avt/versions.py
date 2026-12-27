"""Versioni e intervalli dei gestori di pacchetti: confronto, distanza e incompatibilità.

Due notazioni: `semver` (npm, Cargo, Go) e PEP 440 (Python). Una versione diventa una chiave
ordinabile, una specifica un elenco di intervalli `(minimo, compreso, massimo, compreso)` con `None`
per un estremo aperto. Ciò che non si sa leggere vale `None`, mai "va bene": chi chiama lo dichiara.
Le parti ripetute delle espressioni regolari hanno un tetto, quindi il costo resta lineare."""

import re

KINDS = ("patch", "minor", "major")
MAX_SPEC_CHARS = 1000
_NUM = r"[0-9]{1,18}"
_SEMVER = re.compile(rf"v?({_NUM})\.({_NUM})\.({_NUM})(?:-([0-9A-Za-z.-]{{1,200}}))?"
                     r"(?:\+[0-9A-Za-z.-]{1,200})?")
_PARTIAL = re.compile(rf"[v=]?\s*({_NUM}|[xX*])(?:\.({_NUM}|[xX*]))?(?:\.({_NUM}|[xX*]))?")
_COMPARATOR = re.compile(r"\s*(\^|~>?|>=|<=|>|<|=)?\s*([^\s<>=^~,|]+)")
_PEP440 = re.compile(
    rf"v?(?:({_NUM})!)?({_NUM}(?:\.{_NUM}){{0,20}})"
    rf"(?:[-_.]?(alpha|beta|preview|pre|rc|a|b|c)[-_.]?({_NUM})?)?"
    rf"(?:-({_NUM})|[-_.]?(?:post|rev|r)[-_.]?({_NUM})?(?<=[0-9tvr]))?"
    rf"(?:[-_.]?(dev)[-_.]?({_NUM})?)?(\+[a-z0-9._-]{{1,200}})?", re.I)
_PEP_CLAUSE = re.compile(r"\s*(===|==|~=|!=|<=|>=|<|>)\s*(\S+)\s*")
_PRE_RANK = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "c": 2, "rc": 2, "pre": 2, "preview": 2}
_FINAL = (1,)
_ALL = (None, False, None, False)


# ---------------------------------------------------------------- versioni
def parse(ecosystem: str, text: str):
    """Chiave ordinabile di una versione completa, `None` se non si legge."""
    if not isinstance(text, str) or len(text) > MAX_SPEC_CHARS:
        return None
    return _pep_key(text.strip()) if ecosystem == "python" else _semver_key(text.strip())


def _semver_key(text: str):
    match = _SEMVER.fullmatch(text)
    if match is None:
        return None
    pre = _FINAL
    if match[4]:
        pre = (0, tuple((0, int(p), "") if p.isdigit() and len(p) < 19 else (1, 0, p)
                        for p in match[4].split(".")))
    return int(match[1]), int(match[2]), int(match[3]), pre


def _pep_key(text: str):
    match = _PEP440.fullmatch(text)
    if match is None:
        return None
    epoch, release, pre, pre_n, post_dash, post_n, dev, dev_n, _ = match.groups()
    numbers = [int(n) for n in release.split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    has_post = post_dash is not None or re.search(r"(?:post|rev|r(?!c))", text, re.I) is not None
    post = int(post_dash or post_n or 0) if has_post else -1
    if pre:
        rank = (_PRE_RANK[pre.lower()], int(pre_n or 0))
    else:
        rank = (-1, 0) if dev and not has_post else (9, 0)
    return int(epoch or 0), tuple(numbers), rank, post, int(dev_n or 0) if dev else 10 ** 18


def is_prerelease(ecosystem: str, text: str) -> bool:
    key = parse(ecosystem, text)
    if key is None:
        return False
    if ecosystem == "python":
        return key[2] != (9, 0) or key[4] != 10 ** 18
    return key[3] != _FINAL


def _triple(ecosystem: str, key) -> tuple[int, int, int]:
    if ecosystem != "python":
        return key[:3]
    return (tuple(key[1]) + (0, 0, 0))[:3]


def step(ecosystem: str, old: str, new: str) -> str | None:
    """`patch`, `minor` o `major` per il passaggio da `old` a `new`; `None` se `new` non è più
    recente o una delle due non si legge. Prima della 1.0 vale la regola di npm e Cargo: cambia
    l'API la prima cifra diversa da zero, quindi 0.2 -> 0.3 è `major`."""
    a, b = parse(ecosystem, old), parse(ecosystem, new)
    if a is None or b is None or b <= a:
        return None
    if ecosystem == "python" and a[0] != b[0]:
        return "major"
    x, y = _triple(ecosystem, a), _triple(ecosystem, b)
    if x[0] != y[0]:
        return "major"
    if x[1] != y[1]:
        return "minor" if x[0] else "major"
    if x[2] != y[2] and not x[0] and not x[1]:
        return "major"
    return "patch"


# ---------------------------------------------------------------- intervalli
def ranges(ecosystem: str, spec: str):
    """Gli intervalli ammessi da `spec`, `None` se non si legge. `!=` non restringe: chi verifica una
    versione usa `satisfies`, che ne tiene conto."""
    if not isinstance(spec, str) or len(spec) > MAX_SPEC_CHARS:
        return None
    spec = spec.strip()
    if ecosystem == "python":
        found = _pep_ranges(spec)
        return None if found is None else found[0]
    if ecosystem == "go":
        key = _semver_key(spec)
        return None if key is None else [(key, True, None, False)]
    if ecosystem == "cargo":
        return _all_of(spec.split(","), "^") if spec else None
    out = []
    for part in spec.split("||"):
        low, dash, high = part.partition(" - ")
        if dash:
            found = _all_of([f">={low.strip()}", f"<={high.strip()}"], "=")
        else:
            found = _all_of([part], "=")
        if found is None:
            return None
        out += found
    return out


def _all_of(parts: list[str], default: str):
    """Intersezione dei confronti di `parts` (separati anche da spazi)."""
    current = [_ALL]
    for part in parts:
        part = part.strip()
        at = 0
        while at < len(part):
            match = _COMPARATOR.match(part, at)
            if match is None:
                return None
            one = _comparator(match[1] or default, match[2])
            if one is None:
                return None
            current = _intersect(current, [one])
            at = match.end()
            while at < len(part) and part[at].isspace():
                at += 1
    return current


def _comparator(op: str, text: str):
    exact = _semver_key(text.lstrip("v="))
    if exact is not None:
        low, given = exact, 3
    else:
        match = _PARTIAL.fullmatch(text)
        if match is None:
            return None
        numbers = []
        for part in match.groups():
            if part is None or part in "xX*":
                break
            numbers.append(int(part))
        given = len(numbers)
        low = (*(numbers + [0, 0, 0])[:3], _FINAL)
        if not given:
            return _ALL if op not in ("<", ">") else None
    a, b, c = low[:3]
    after = {1: (a + 1, 0, 0), 2: (a, b + 1, 0), 3: (a, b, c + 1)}[given] + (_FINAL,)
    if op == "=":
        return (low, True, low, True) if given == 3 else (low, True, after, False)
    if op == ">=":
        return low, True, None, False
    if op == ">":
        return (low, False, None, False) if given == 3 else (after, True, None, False)
    if op == "<":
        return None, False, low, False
    if op == "<=":
        return (None, False, low, True) if given == 3 else (None, False, after, False)
    if op[0] == "~":
        top = (a + 1, 0, 0) if given == 1 else (a, b + 1, 0)
    elif a or given == 1:  # `^`: si ferma alla prima cifra diversa da zero
        top = (a + 1, 0, 0)
    elif b or given == 2:
        top = (0, b + 1, 0)
    else:
        top = (0, 0, c + 1)
    return low, True, (*top, _FINAL), False


def _pep_ranges(spec: str):
    """(intervalli, esclusioni) di una specifica PEP 440; le esclusioni sono intervalli."""
    current, excluded = [_ALL], []
    for clause in spec.split(",") if spec else []:
        if not clause.strip():
            continue
        match = _PEP_CLAUSE.fullmatch(clause)
        if match is None:
            return None
        op, text = match.groups()
        wildcard = text.endswith(".*")
        key = _pep_key(text.removesuffix(".*"))
        if key is None or (wildcard and op not in ("==", "!=")):
            return None
        numbers = [int(n) for n in re.split(r"[^0-9.]", text.split("!")[-1].lstrip("vV"))[0]
                   .strip(".").split(".")]
        one = (key, True, key, True)
        if wildcard:
            one = (_pep_floor(key[0], numbers), True, _pep_floor(key[0], _bump(numbers)), False)
        if op == "!=":
            excluded.append(one)
            continue
        if op == "~=":
            if len(numbers) < 2:
                return None
            one = (key, True, _pep_floor(key[0], _bump(numbers[:-1])), False)
        elif op in (">=", ">"):
            one = (key, op == ">=", None, False)
        elif op in ("<=", "<"):
            one = (None, False, key, op == "<=")
        current = _intersect(current, [one])
    return current, excluded


def _bump(numbers: list[int]) -> list[int]:
    return numbers[:-1] + [numbers[-1] + 1]


def _pep_floor(epoch: int, numbers: list[int]):
    """La più piccola versione di quel ramo: la sua `.dev0`."""
    return _pep_key(f"{epoch}!{'.'.join(map(str, numbers))}.dev0")


def _intersect(left: list, right: list) -> list:
    out = []
    for lo1, li1, hi1, ri1 in left:
        for lo2, li2, hi2, ri2 in right:
            if lo1 is None or (lo2 is not None and (lo2 > lo1 or (lo2 == lo1 and not li2))):
                lo, li = lo2, li2
            else:
                lo, li = lo1, li1
            if hi1 is None or (hi2 is not None and (hi2 < hi1 or (hi2 == hi1 and not ri2))):
                hi, ri = hi2, ri2
            else:
                hi, ri = hi1, ri1
            if lo is None or hi is None or lo < hi or (lo == hi and li and ri):
                out.append((lo, li, hi, ri))
    return out


def _inside(key, interval) -> bool:
    lo, li, hi, ri = interval
    return ((lo is None or key > lo or (li and key == lo))
            and (hi is None or key < hi or (ri and key == hi)))


def satisfies(ecosystem: str, version: str, spec: str) -> bool | None:
    """`version` rispetta `spec`? `None` se una delle due non si legge, o se è una versione di prova
    che la specifica non nomina (ogni gestore ha la sua regola)."""
    key = parse(ecosystem, version)
    found = ranges(ecosystem, spec)
    if key is None or found is None:
        return None
    if is_prerelease(ecosystem, version):
        return True if any(i[0] == i[2] == key for i in found) else None
    if ecosystem == "python":
        excluded = _pep_ranges(spec.strip())[1]
        if any(_inside(key, i) for i in excluded):
            return False
    return any(_inside(key, i) for i in found)


def disjoint(ecosystem: str, first: str, second: str) -> bool:
    """`True` solo se è certo che nessuna versione rispetta entrambe le specifiche."""
    if ecosystem == "go":
        return False
    a, b = ranges(ecosystem, first), ranges(ecosystem, second)
    return a is not None and b is not None and bool(a) and bool(b) and not _intersect(a, b)


def is_exact(ecosystem: str, spec: str) -> bool:
    """La specifica ammette una sola versione."""
    found = ranges(ecosystem, spec)
    return bool(found) and all(i[0] is not None and i[0] == i[2] for i in found)
