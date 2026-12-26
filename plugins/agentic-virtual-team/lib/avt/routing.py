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

_BOOL_KEYS = ("any_code", "new_modules", "public_api_changed", "deprecated_apis")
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
        return any("deprecat" in line.lower() for c in self.changes for line in c.added)

    def flag(self, key: str) -> bool:
        if key not in self._cache:
            self._cache[key] = getattr(self, key)()
        return self._cache[key]

    def content(self, patterns: list[str]) -> bool:
        return any(p in line for c in self.changes for line in c.added for p in patterns)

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
