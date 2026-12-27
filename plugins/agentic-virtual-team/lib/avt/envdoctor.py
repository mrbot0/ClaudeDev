"""`env-doctor.py`: strumenti, versioni e server MCP richiesti da `project.yaml` (05 §3.7).

Gli strumenti di `checks` si cercano come li cercano i controlli, senza lanciarli; un programma parte
solo per dire la sua versione, o per sapere se c'è un modulo Python (`tools.<nome>: [python, -m, x]`).
I server MCP si controllano nella configurazione: la connessione la prova la prima chiamata."""

import importlib.util
import os
import re
from pathlib import Path

from avt import checks, checks_target, checks_wave, config, e2e, mcp, pkgtools, tools, versions
from avt.errors import AvtError
from avt.result import Detail, Status
from avt.text import cap_details, clip

VERSION_TIMEOUT_S = 30.0
_LEVEL2 = {"pytest-module": "pytest", "vitest-module": "vitest"}
_MANAGERS = {"maven": "mvn", "nuget": "dotnet"}
_VERSION_ARGS = {"go": ["version"], "java": ["-version"]}
_NUMBER = re.compile(r"([0-9]{1,9}(?:\.[0-9]{1,9}){0,5})"
                     r"([-.]?(?:alpha|beta|nightly|canary|preview|pre|rc|dev|ea|a|b)[0-9.]{0,20})?"
                     r"(?![A-Za-z])", re.I)
_PREFIX = re.compile(r"v?[0-9]{1,9}(?:\.[0-9]{1,9}){0,5}")
# riferimento a una variabile senza valore predefinito; `${X:-y}` ne ha uno
_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]{0,200})\}")
_STATES = {"MCP_CONFIGURED": "configured", "MCP_NOT_VERIFIED": "not_verified",
           "MCP_UNAVAILABLE": "unavailable"}


def _names(section: dict, key: str, where: str) -> list[str]:
    value = section.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise AvtError("CONFIG_INVALID", f"{where}.{key} deve essere una lista di testi.")
    return list(dict.fromkeys(v.strip() for v in value))


def _section(project: dict, name: str) -> dict:
    value = project.get(name)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise AvtError("CONFIG_INVALID", f"{name} deve essere una mappa.")
    return value


def required(project: dict) -> dict[tuple[str, ...], list[str]]:
    """Comando di avvio di ogni strumento richiesto -> le voci di project.yaml che lo chiedono."""
    found: dict[tuple[str, ...], list[str]] = {}

    def add(command: list[str], where: str) -> None:
        places = found.setdefault(tuple(command), [])
        if where not in places:
            places.append(where)

    def known(name: str) -> list[str]:
        return tools.declared_command(name, project) or [name]

    section = _section(project, "checks")
    for level in ("level1", "level2"):
        languages = section.get(level)
        if languages is not None and not isinstance(languages, dict):
            raise AvtError("CONFIG_INVALID", f"checks.{level} deve essere una mappa.")
        for language in languages or {}:
            where = f"checks.{level}.{clip(language)}"
            if level == "level1":
                for _, command in checks.tool_specs(project, language):
                    add(command[:1], where)
                continue
            for name, command in checks.level2_specs(project, language):
                add(command[:1] if command else known(_LEVEL2.get(name, name)), where)
    for level, table, placeholder in (("level3", checks_wave.LEVEL3_TOOLS, "{files}"),
                                      ("level4", checks_target.LEVEL4_TOOLS, "{url}")):
        for name, command in checks.entry_specs(section.get(level), f"checks.{level}", tuple(table),
                                                placeholder, int(level[-1]), unique=True):
            if command:
                add(command[:1], f"checks.{level}")
            elif name != "openapi-lint":  # regole interne, nessun programma
                default = table[name][:1] if table[name] else [name]
                add(tools.declared_command(name, project) or default, f"checks.{level}")
    for name, command in e2e.suites(project).items():
        add(command[:1], f"checks.e2e.{name}")
    for step, command in (config.migration_commands(project) or {}).items():
        add(command[:1], f"checks.migrations.{step}")
    for name in _names(_section(project, "stack"), "package_managers", "stack"):
        add(known(_MANAGERS.get(name, name)), "stack.package_managers")
    return found


def _present(command: list[str], root: Path) -> Detail | None:
    """Il problema di un comando che non si può lanciare, senza `where`."""
    program = command[0]
    if tools.resolve(program, root) is None:
        return Detail("TOOL_MISSING", "error", f"{clip(program)} non trovato")
    if command[1:2] != ["-m"] or len(command) < 3:
        return None
    run = tools.run([*command[:3], "--version"], root, VERSION_TIMEOUT_S)
    if run.missing or f"No module named {command[2]}" in run.stderr:
        return Detail("TOOL_MISSING", "error", f"{clip(program)} non ha il modulo {clip(command[2])}")
    return pkgtools.broken(run, clip(program), None, VERSION_TIMEOUT_S)


def _version(name: str, expected: str, project: dict, root: Path) -> tuple[Detail | None, str]:
    """(problema, versione installata) di uno strumento di `environment.versions`."""
    where = f"environment.versions.{name}"
    expected = expected.removesuffix(".x").removesuffix(".*")
    wanted = expected.removeprefix("v")
    prefix = _PREFIX.fullmatch(expected) is not None
    if not prefix and versions.ranges("python", expected) is None:
        raise AvtError("CONFIG_INVALID", f"{where}: serve una versione (\"3.12\") o un intervallo "
                                         f"(\">=20,<23\"), non {clip(expected)}")
    command = tools.declared_command(name, project) or [_MANAGERS.get(name, name)]
    if name == "python" and len(command) == 1 and tools.resolve(command[0], root) is None:
        command = ["python3"]
    if tools.resolve(command[0], root) is None:
        return Detail("TOOL_MISSING", "error", f"{clip(command[0])} non trovato (serve "
                      f"{expected})", where), ""
    run = tools.run([*command, *_VERSION_ARGS.get(name, ["--version"])], root, VERSION_TIMEOUT_S)
    problem = pkgtools.broken(run, clip(command[0]), where, VERSION_TIMEOUT_S)
    if problem is not None:
        return problem, ""
    text = (run.stdout.strip() or run.stderr.strip())[:2000]
    installed = _installed(name, text)
    if name == "java":  # fino a Java 8 la versione si scriveva 1.8
        installed, wanted = installed.removeprefix("1."), wanted.removeprefix("1.")
    if run.returncode or not installed:
        return Detail("TOOL_ERROR", "error", f"{clip(command[0])}: versione non leggibile "
                      f"({pkgtools.tail(run) or 'nessuna uscita'})", where), ""
    if prefix:
        final = _PREFIX.fullmatch(installed) is not None  # non una versione di prova
        ok = installed == wanted or (final and (installed + ".").startswith(wanted + "."))
    else:
        ok = versions.satisfies("python", installed, expected) is True
    return (None if ok else Detail("VERSION_MISMATCH", "error",
                                   f"{name}: installata {installed}, richiesta {expected}", where)), installed


def _installed(name: str, text: str) -> str:
    """Il primo numero dopo il nome dello strumento, o il primo in assoluto; con il suffisso di una
    versione di prova, che non vale come la versione definitiva."""
    named = re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", text, re.I)
    match = (_NUMBER.search(text, named.end()) if named else None) or _NUMBER.search(text)
    return (match[1] + (match[2] or "")) if match else ""


def _unset_variables(server: dict) -> list[str]:
    """Variabili d'ambiente citate dalla configurazione di un server e non definite."""
    texts: list[str] = []
    for key in ("command", "url"):
        if isinstance(server.get(key), str):
            texts.append(server[key])
    if isinstance(server.get("args"), list):
        texts += [a for a in server["args"] if isinstance(a, str)]
    for key in ("env", "headers"):
        if isinstance(server.get(key), dict):
            texts += [v for v in server[key].values() if isinstance(v, str)]
    names = {name for text in texts for name in _VARIABLE.findall(text)}
    return sorted(n for n in names if not n.startswith("CLAUDE_") and not os.environ.get(n))


def _mcp(project: dict, root: Path, home: Path) -> tuple[list[Detail], dict[str, str]]:
    section = _section(project, "mcp")
    needed = _names(section, "required", "mcp")
    optional = [n for n in _names(section, "optional", "mcp") if n not in needed]
    if not needed and not optional:
        return [], {}
    servers = mcp.load_servers(root, home)
    details, states = [], {}
    for found in mcp.check(root, home, needed + optional):
        states[found.where] = _STATES[found.code]
        blocking = "error" if found.where in needed else "warning"
        if found.code != "MCP_UNAVAILABLE":
            unset = _unset_variables(servers[found.where])
            if unset:
                states[found.where] = "auth_required"
                details.append(Detail("MCP_AUTH_REQUIRED", blocking,
                                      f"Server {clip(found.where)}: mancano le variabili d'ambiente "
                                      f"{clip(', '.join(unset))}, le fornisce l'utente", found.where))
                continue
        severity = blocking if found.code == "MCP_UNAVAILABLE" else found.severity
        details.append(Detail(found.code, severity, clip(found.message, 400), found.where))
    return sorted(details, key=lambda d: d.severity != "error"), states


def _libraries() -> list[Detail]:
    """Librerie facoltative degli script delle skill assenti nel Python che esegue questo script."""
    missing = [package for package, module in (
        ("pypdf", "pypdf"), ("xlrd", "xlrd"), ("extract-msg", "extract_msg"))
        if importlib.util.find_spec(module) is None]
    return [Detail("TOOL_MISSING", "warning", f"Librerie facoltative assenti: {', '.join(missing)}. "
                   "Senza, alcuni documenti non si leggono", "document-ingestion")] if missing else []


def check(root: Path, home: Path) -> tuple[Status, list[Detail], dict]:
    root = Path(root)
    project = config.load_project(root)
    commands = required(project)
    expected = config.tool_versions(project)
    servers, states = _mcp(project, root, home)
    listed: list[dict] = []
    details: list[Detail] = []
    for command, places in commands.items():
        where = clip(", ".join(places))
        problem = _present(list(command), root)
        listed.append({"program": clip(" ".join(command)), "required_by": where,
                       "status": "ok" if problem is None else problem.code})
        if problem is not None:
            details.append(Detail(problem.code, problem.severity, problem.message, where))
    for name, version in expected.items():
        problem, installed = _version(name, version, project, root)
        listed.append({"program": name, "required_by": "environment.versions", "expected": version,
                       "installed": installed, "status": "ok" if problem is None else problem.code})
        if problem is not None:
            details.append(problem)
    details += servers
    if not commands and not expected and not servers:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning", "project.yaml non richiede nessuno "
                              "strumento, versione o server MCP"))
        return Status.NOT_RUN, details, {"tools": [], "mcp": {}}
    details += _libraries()
    return pkgtools.verdict(details), cap_details(details), {"tools": listed[:1000], "mcp": states}
