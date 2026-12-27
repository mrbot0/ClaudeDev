"""Tabella di routing dei revisori: carica `config/routing.yaml` e la applica a un diff."""

import re
from pathlib import Path, PurePosixPath

from avt import agents, config, globs, paths
from avt.diffs import FileChange
from avt.errors import AvtError

PRIORITY_2: frozenset[str] = agents.SECURITY | {
    "TestingRegression", "ResourceConcurrency", "InductionAlgorithmic",
    "IntegrationDependencies", "DataEncodingFormat", "ComplianceRegulatory", "E2EQuality",
}
MODULE_MARKERS = ("__init__.py", "index.ts", "index.js", "mod.rs", "go.mod", "package.json",
                  "pyproject.toml", "Cargo.toml")
TEST_GLOBS = ("**/test_*", "**/*_test.*", "**/*.test.*", "**/*.spec.*", "**/tests/**",
              "**/__tests__/**")
API_FILE_GLOBS = ("**/openapi*", ".team-memory/progetto/contratti/**")
# Estensioni che non sono codice (R8): ogni altro file non cancellato e non binario è codice.
NON_CODE_EXTENSIONS = frozenset({".md", ".markdown", ".txt", ".rst", ".adoc", ".png", ".jpg",
                                 ".jpeg", ".gif", ".svg", ".ico", ".webp", ".pdf", ".csv"})
_API_LINE = re.compile(r"^(?:def [A-Za-z]|class [A-Z]|export |public )")

# File di dati: contano come codice per gli altri revisori, ma non contengono algoritmi.
DATA_EXTENSIONS = frozenset({".json", ".yaml", ".yml", ".toml", ".lock", ".xml", ".ini", ".cfg",
                             ".css", ".scss", ".po", ".pot", ".arb", ".properties"})
MAX_LINE = 2000  # oltre, la riga (minificata o generata) non si legge: nel dubbio scatta
_COMMENT = ("#", "//", "/*", "* ", "*/", "<!--")
_ENDLESS = re.compile(r"\W*(?:\w+:\s*)?(?:while|until|loop)\b")
_LOOP = re.compile(r"\W*(?:\w+:\s*)?(?:async\s+)?(?:for|foreach)\b"
                   r"|.*?\.(?:forEach|map|filter|flatMap|reduce|some|every)\(")
_SCAN = re.compile(r"\.(?:includes|indexOf|index|count|contains|find|findIndex|pop|insert|shift"
                   r"|unshift|splice|remove|sort)\(|\bsorted\(|\[1:\]")
_STRUCTURE = re.compile(r"\b(?:heapq|bisect|deque|lru_cache|PriorityQueue)\b|recurs")
_FOR = re.compile(r"\bfor\b")
_IN = re.compile(r"\bin\b")
_CALL = re.compile(r"\b(\w+)\(")
_DEF = re.compile(r"\b(?:def|function|func|fn|fun)\s+(?:\([^)]{0,80}\)\s*)?(\w+)")
_NOT_NAMES = frozenset({"if", "for", "foreach", "while", "switch", "catch", "function", "return",
                        "using", "lock", "synchronized", "match", "super"})

_BOOL_KEYS = ("any_code", "new_modules", "public_api_changed", "deprecated_apis",
              "algorithmic_change")
_LIST_KEYS = ("content_patterns", "globs", "tags", "requirements_category")
_RULE_KEYS = ("match", "reviewers", "before", "optional_reviewers")


def _invalid(message: str) -> AvtError:
    return AvtError("ROUTING_INVALID", message)


def _check_agents(rule: dict, key: str, where: str) -> None:
    names = rule.get(key, [])
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise _invalid(f"{where}: `{key}` deve essere una lista di agenti.")
    for name in names:
        if name not in agents.AGENTS:
            raise _invalid(f"{where}: agente sconosciuto `{name}` in `{key}`.")


def _check_match(match, where: str) -> None:
    if not isinstance(match, dict) or not match:
        raise _invalid(f"{where}: `match` deve essere una mappa non vuota.")
    for key, value in match.items():
        if key in _BOOL_KEYS:
            if not isinstance(value, bool):
                raise _invalid(f"{where}: `match.{key}` deve essere true o false.")
        elif key in _LIST_KEYS:
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise _invalid(f"{where}: `match.{key}` deve essere una lista di testi.")
        else:
            raise _invalid(f"{where}: chiave di match sconosciuta `{key}`.")


def load_rules(root: Path) -> list[dict]:
    path = paths.area_path(root, "config") / "routing.yaml"
    if not path.is_file():
        raise AvtError("CONFIG_MISSING", f"File di configurazione mancante: {path}",
                       status="not_run")
    try:
        data = config.load_yaml(path)
    except AvtError as exc:
        raise _invalid(exc.message) from exc
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise _invalid("`rules` deve essere una lista.")
    for index, rule in enumerate(rules):
        where = f"regola {index}"
        if not isinstance(rule, dict):
            raise _invalid(f"{where}: deve essere una mappa.")
        for key in rule:
            if key not in _RULE_KEYS:
                raise _invalid(f"{where}: chiave sconosciuta `{key}`.")
        _check_match(rule.get("match"), where)
        for key in ("reviewers", "before", "optional_reviewers"):
            _check_agents(rule, key, where)
    return rules


def _is_test(path: str) -> bool:
    return globs.match_any(TEST_GLOBS, path)


def _definition(line: str, previous: str) -> str | None:
    """Nome della funzione definita dalla riga: parola chiave, oppure `nome(...) {` (anche con la
    graffa a capo, come in C#)."""
    if match := _DEF.search(line):
        return match[1]
    head = previous if line == "{" else line if line.endswith("{") else ""
    match = _CALL.search(head)
    if match is None or match[1] in _NOT_NAMES or head[match.start() - 1:match.start()] == ".":
        return None
    return match[1]


def _algorithmic(lines: list[str]) -> bool:
    loops: list[int] = []  # rientri dei cicli aperti
    functions: list[tuple[int, str]] = []  # rientro e nome delle funzioni aperte
    names: dict[str, int] = {}  # gli stessi nomi, contati
    previous, after_loop = "", False
    for raw in lines:
        if len(raw) > MAX_LINE:
            return True
        line = raw.strip()
        if not line or line.startswith(_COMMENT):
            continue
        indent = len(raw) - len(raw.lstrip())
        if line[0] not in "{})]":  # una parentesi di chiusura non chiude il blocco prima di sé
            while loops and loops[-1] >= indent:
                loops.pop()
            while functions and functions[-1][0] >= indent:
                name = functions.pop()[1]
                names[name] -= 1
        if _ENDLESS.match(line) or _STRUCTURE.search(line):
            return True
        fors, ins = len(_FOR.findall(line)), len(_IN.findall(line))
        loop = _LOOP.match(line) is not None
        # `.map(...)` a capo dopo `xs.filter(...)`: cicli in fila, non uno dentro l'altro
        chained = line[0] == "." and after_loop and previous[-1] not in "{(>"
        if fors >= 2 or (fors and ins > fors) or (loop and loops and not chained):
            return True  # due cicli, o un ciclo con una ricerca `in`, sulla stessa riga o annidati
        if (loop or loops) and (_SCAN.search(line) or (ins and not fors)):
            return True  # scansione, ordinamento o ricerca `in` a ogni giro
        if loop:
            loops.append(indent)
        calls = _CALL.findall(line)
        if "super" not in line and any(names.get(c) for c in calls):
            return True
        name = _definition(line, previous)
        if name is not None:
            if line != "{" and calls.count(name) > 1:
                return True  # definizione e chiamata a sé stessa sulla stessa riga
            functions.append((indent, name))
            names[name] = names.get(name, 0) + 1
        previous, after_loop = line, loop
    return False


def algorithmic_change(changes: list[FileChange]) -> bool:
    """Vero se le righe aggiunte sembrano contenere un algoritmo: cicli annidati, cicli senza
    limite noto, una ricerca o un ordinamento dentro un ciclo, ricorsione, code e memoizzazione.
    È un'euristica sul testo, lineare nella dimensione del diff; nel dubbio scatta.

    Non vede, e per questi casi serve il tag `algorithm`:
    - una riga aggiunta o cambiata dentro un ciclo già presente: il diff porta qui solo le righe
      aggiunte, non il contesto;
    - un ciclo semplice sbagliato (valore iniziale, confine, ultimo elemento);
    - un ciclo che chiama una funzione costosa, la ricorsione tra due funzioni e quella di una
      funzione senza graffa né parola chiave sulla riga (funzioni freccia, firme su più righe);
    - una riga tolta: un controllo o una condizione di uscita eliminati;
    - il codice nei file di test, di documentazione e di dati.
    """
    for change in changes:
        if change.unparsed:
            return True
        suffix = PurePosixPath(change.path).suffix.lower()
        if (change.status == "deleted" or change.binary or _is_test(change.path)
                or suffix in NON_CODE_EXTENSIONS or suffix in DATA_EXTENSIONS):
            continue
        if _algorithmic(change.added):
            return True
    return False


class _Facts:
    """Fatti sul diff, calcolati una volta sola e solo se una regola li chiede."""

    def __init__(self, changes: list[FileChange], tags: set[str], req_categories: set[str]):
        self.changes = changes
        self.tags = tags
        self.req_categories = req_categories
        self._cache: dict[str, bool] = {}

    def any_code(self) -> bool:
        # percorso illeggibile: si tratta come codice (chi rivede non deve essere eluso)
        return any(c.status != "deleted" and not c.binary
                   and (c.unparsed
                        or PurePosixPath(c.path).suffix.lower() not in NON_CODE_EXTENSIONS)
                   for c in self.changes)

    def new_modules(self) -> bool:
        return any(c.unparsed or (c.status == "added"
                                  and c.path.rsplit("/", 1)[-1] in MODULE_MARKERS)
                   for c in self.changes)

    def public_api_changed(self) -> bool:
        for change in self.changes:
            if change.unparsed or globs.match_any(API_FILE_GLOBS, change.path):
                return True
            if _is_test(change.path):
                continue
            if any(_API_LINE.match(line.lstrip()) for line in (*change.added, *change.removed)):
                return True
        return False

    def deprecated_apis(self) -> bool:
        # la documentazione che parla di deprecazioni non usa API deprecate
        return any("deprecat" in line.lower() for c in self.changes
                   if c.unparsed
                   or PurePosixPath(c.path).suffix.lower() not in NON_CODE_EXTENSIONS
                   for line in c.added)

    def algorithmic_change(self) -> bool:
        return algorithmic_change(self.changes)

    def flag(self, key: str) -> bool:
        if key not in self._cache:
            self._cache[key] = getattr(self, key)()
        return self._cache[key]

    def content(self, patterns: list[str]) -> bool:
        # la documentazione può citare un'API senza usarla
        return any(p in line for c in self.changes
                   if c.unparsed or PurePosixPath(c.path).suffix.lower() not in NON_CODE_EXTENSIONS
                   for line in c.added for p in patterns)

    def globs(self, patterns: list[str]) -> bool:
        # percorso illeggibile: corrisponde a ogni glob (fail closed)
        return any(c.unparsed or globs.match_any(patterns, c.path) for c in self.changes)


def _matches(match: dict, facts: _Facts) -> bool:
    """Le chiavi di `match` sono alternative: basta una."""
    for key, value in match.items():
        if key in _BOOL_KEYS:
            hit = value and facts.flag(key)
        elif key == "content_patterns":
            hit = facts.content(value)
        elif key == "globs":
            hit = facts.globs(value)
        elif key == "tags":
            hit = bool(facts.tags & set(value))
        else:  # requirements_category
            hit = bool(facts.req_categories & set(value))
        if hit:
            return True
    return False


def route(rules: list[dict], changes: list[FileChange], tags: set[str],
          req_categories: set[str], browser_tests: bool) -> dict:
    facts = _Facts(changes, set(tags), set(req_categories))
    active: dict[str, dict] = {}  # agente -> {"first": (regola, posizione), "rules": [...]}
    before: list[str] = []
    optional: list[str] = []
    for index, rule in enumerate(rules):
        if not _matches(rule["match"], facts):
            continue
        names = list(rule.get("reviewers", []))
        extra = list(rule.get("optional_reviewers", []))
        if browser_tests:
            names += extra
        else:
            optional += [a for a in extra if a not in optional]
        for position, agent in enumerate(names):
            entry = active.setdefault(agent, {"first": (index, position), "rules": []})
            if index not in entry["rules"]:
                entry["rules"].append(index)
        before += [a for a in rule.get("before", []) if a not in before]
    ordered = sorted(active.items(),
                     key=lambda item: (2 if item[0] in PRIORITY_2 else 3, item[1]["first"]))
    reviewers = [{"agent": agent, "priority": 2 if agent in PRIORITY_2 else 3,
                  "rules": entry["rules"]} for agent, entry in ordered]
    return {"reviewers": reviewers, "before": before,
            "optional": [a for a in optional if a not in active]}
