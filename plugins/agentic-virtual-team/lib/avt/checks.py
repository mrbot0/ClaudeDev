"""Controlli deterministici: livello 1 (e risposta del hook PostToolUse), livello 2 (tipi e test
collegati), livello 3 (suite intera e scansioni, con i risultati per il gate della wave) e
livello 4 (DAST, carico, SBOM e firme verso un ambiente ammesso). Dal livello 2 ogni processo
passa da `avt.tools`."""

import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from avt import clock, config, locking, openapi, paths, tools, waves
from avt.errors import AvtError
from avt.links import is_link
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail, Result, Status
from avt.text import cap_details, clip
from avt.walk import bounded_walk

LANGUAGES = {
    "python": (".py", ".pyi"),
    "typescript": (".ts", ".tsx", ".mts", ".cts"),
    "javascript": (".js", ".jsx", ".mjs", ".cjs"),
}

LEVEL1_TOOLS = {
    "ruff-format": ["ruff", "format", "--check", "--quiet", "{file}"],
    "ruff": ["ruff", "check", "--quiet", "{file}"],
    "prettier": ["prettier", "--check", "{file}"],
    "eslint": ["eslint", "{file}"],
}

HOOK_TOOLS = {"Write", "Edit"}
# Budget totale per una chiamata (tutti gli strumenti): il hook scade a 30 s in Claude Code.
DEFAULT_TOTAL_TIMEOUT_S = 25.0
LEVEL2_TIMEOUT_S = 300.0
LEVEL2_TOOLS = ("pytest-module", "mypy", "tsc", "vitest-module")
LEVEL3_TIMEOUT_S = 1800.0
LEVEL4_TIMEOUT_S = 1800.0
# Livello 3 (K3): nome noto -> argv (il primo elemento si sostituisce con `tools.<nome>` di
# project.yaml se dichiarato). `None`: non e un processo lanciato da qui. `semgrep` e `gitleaks`
# passano dagli adattatori di `avt.sast` (K11) sui file di --files. `openapi-lint` usa
# nel processo le regole interne dello script del piano 1C-3 su ogni contratto OpenAPI.
LEVEL3_TOOLS: dict[str, list[str] | None] = {
    "pytest": ["pytest"],
    "vitest": ["vitest", "run"],
    "semgrep": None,
    "gitleaks": None,
    "osv-scanner": ["osv-scanner", "--format", "json", "-r", "."],
    "openapi-lint": None,
}
# Livello 4 (K4): `{url}` e l'URL ammesso di --target, `{out}` una cartella temporanea,
# `{script}` `checks.k6_script`, `{key}`/`{signature}`/`{artifact}` una voce di `checks.cosign`.
LEVEL4_TOOLS: dict[str, list[str]] = {
    "zap-baseline": ["zap-baseline.py", "-t", "{url}", "-J", "report.json"],
    "k6": ["k6", "run", "--out", "json={out}", "{script}"],
    "syft": ["syft", "dir:.", "-o", "json"],
    "cosign": ["cosign", "verify-blob", "--key", "{key}", "--signature", "{signature}",
               "{artifact}"],
}
# Codici di uscita propri di uno strumento noto (R16): chiave -> (stato, codice del dettaglio o
# None). La chiave e un codice, un `range` di codici o `NONZERO` (ogni codice diverso da 0); vale
# la prima che corrisponde, in quest'ordine. Gli altri codici seguono `tools.status_of`
# (0 -> pass, altro -> fail).
NONZERO = "nonzero"
_ABOVE_128 = range(129, 2 ** 63)  # crash e segnali (Windows: codici NTSTATUS come 0xC0000005)
_TOOL_ERROR = ("error", "TOOL_ERROR")
EXIT_CODES: dict[str, dict[int | range | str, tuple[str, str | None]]] = {
    # zap-baseline: 1 avvisi di livello FAIL, 2 solo WARN, 3 altro errore (bersaglio, docker)
    "zap-baseline": {1: ("fail", None), 2: ("pass", "WARNINGS_FOUND"), 3: _TOOL_ERROR},
    # osv-scanner: 1 vulnerabilita trovate, 128 nessun file di dipendenze da analizzare, 127 e
    # oltre 128 errori dello strumento
    "osv-scanner": {1: ("fail", None), 128: ("not_run", "NO_PACKAGE_SOURCES"), 127: _TOOL_ERROR,
                    _ABOVE_128: _TOOL_ERROR},
    # pytest: 1 test falliti, 2 interrotto (resta fail), 3 errore interno, 4 uso sbagliato,
    # 5 nessun test raccolto
    "pytest": {3: _TOOL_ERROR, 4: _TOOL_ERROR, 5: ("not_run", "NO_TESTS_COLLECTED")},
    # mypy: 1 errori di tipo, 2 errore grave (opzioni, file illeggibili)
    "mypy": {2: _TOOL_ERROR},
    # syft: produce la SBOM, non cerca problemi; ogni uscita diversa da 0 e un guasto
    "syft": {NONZERO: _TOOL_ERROR},
}
RESULTS_VERSION = "1.0.0"
_ADAPTERS = ("semgrep", "gitleaks")
_ENTRY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# nomi di dispositivo di Windows: non possono essere nomi di file dei risultati
_RESERVED_NAMES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)),
                   *(f"lpt{i}" for i in range(10))}
# voci (file e cartelle) visitate: sotto tests/ oltre il tetto un avviso, sotto contratti/ un errore
MAX_WALK_ENTRIES = 10_000
_MAX_CONTRACTS = 1000
_CONTRACT_SUFFIXES = (".yaml", ".yml", ".json")
_MAX_COSIGN = 100
# chiave `openapi` di primo livello in YAML: a inizio riga, senza rientro
_OPENAPI_KEY = re.compile(r"""^["']?openapi["']?[ \t]*:""", re.M)
_DEFAULT_PORTS = {"http": 80, "https": 443}
_MAX_RESULT_FILES = 20
_MAX_LINES = 20
_MAX_CHARS = 2000


def timeout_from_env(env: Mapping[str, str], default: float = DEFAULT_TOTAL_TIMEOUT_S) -> float:
    """Budget totale in secondi da AVT_CHECK_TIMEOUT_S (predefinito `default`: 25 s al livello 1,
    `LEVEL2_TIMEOUT_S` al livello 2); valori non validi rifiutati."""
    raw = env.get("AVT_CHECK_TIMEOUT_S")
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        value = float("nan")
    if not math.isfinite(value) or value <= 0:
        raise AvtError("CONFIG_INVALID",
                       f"AVT_CHECK_TIMEOUT_S deve essere un numero positivo: {raw!r}")
    return value


def language_of(path: str) -> str | None:
    ext = os.path.splitext(path)[1].lower()
    for language, extensions in LANGUAGES.items():
        if ext in extensions:
            return language
    return None


def tool_specs(project: dict, language: str) -> list[tuple[str, list[str]]]:
    checks = project.get("checks")
    level1 = checks.get("level1") if isinstance(checks, dict) else None
    entries = level1.get(language) if isinstance(level1, dict) else None
    if not entries:
        return []
    if not isinstance(entries, list):
        raise AvtError("CONFIG_INVALID", f"checks.level1.{language} deve essere una lista.")
    specs: list[tuple[str, list[str]]] = []
    for entry in entries:
        if isinstance(entry, str):
            if entry not in LEVEL1_TOOLS:
                raise AvtError("TOOL_UNKNOWN", f"Strumento di livello 1 sconosciuto: {entry}")
            specs.append((entry, list(LEVEL1_TOOLS[entry])))
            continue
        command = entry.get("command") if isinstance(entry, dict) else None
        name = entry.get("name") if isinstance(entry, dict) else None
        if (not isinstance(name, str) or not name or not isinstance(command, list) or not command
                or not all(isinstance(a, str) for a in command) or "{file}" not in command):
            raise AvtError(
                "CONFIG_INVALID",
                f"checks.level1.{language}: una voce deve essere un nome noto oppure "
                "{name, command} con command lista di testi che contiene \"{file}\".")
        specs.append((name, list(command)))
    return specs


def _trim(text: str) -> str:
    return "\n".join(text.splitlines()[:_MAX_LINES])[:_MAX_CHARS]


def run_tool(name: str, command: list[str], file: Path, timeout_s: float) -> dict:
    exe = shutil.which(command[0])
    if exe is None:
        return {"tool": name, "status": "not_run", "output": f"{command[0]} non installato"}
    argv = [exe] + [a.replace("{file}", str(file)) for a in command[1:]]
    # Output su file temporaneo (non su pipe): un nipote rimasto vivo non blocca la lettura.
    with tempfile.TemporaryFile() as out:
        popen_kw: dict = {"stdin": subprocess.DEVNULL, "stdout": out, "stderr": subprocess.STDOUT}
        if os.name == "nt":
            popen_kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kw["start_new_session"] = True
        try:
            proc = subprocess.Popen(argv, **popen_kw)
        except OSError as exc:
            return {"tool": name, "status": "error", "output": f"{type(exc).__name__}: {exc}"}
        try:
            code = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            return {"tool": name, "status": "error", "output": "TOOL_TIMEOUT"}
        out.seek(0)
        text = out.read().decode("utf-8", errors="replace")
    if code == 0:
        return {"tool": name, "status": "pass", "output": ""}
    return {"tool": name, "status": "fail", "output": _trim(text)}


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
        proc.wait(timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def _norm(path: Path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


def is_inside(path: Path, root: Path) -> bool:
    base, target = _norm(root), _norm(path)
    return target == base or target.startswith(base.rstrip("\\/") + os.sep)


def run_level1(root: Path, files: list[str], timeout_s: float = DEFAULT_TOTAL_TIMEOUT_S
               ) -> tuple[Status, list[Detail], list[dict]]:
    root = Path(root)
    project = config.load_project(root)
    details: list[Detail] = []
    results: list[dict] = []
    deadline = time.monotonic() + timeout_s  # una sola scadenza per tutti gli strumenti
    for raw in files:
        p = Path(raw)
        p = p if p.is_absolute() else root / p
        if not is_inside(p, root):
            details.append(Detail("FILE_SKIPPED", "warning",
                                  f"File non controllato (fuori dalla radice): {clip(raw)}",
                                  clip(raw)))
            continue
        if not p.is_file():
            details.append(Detail("FILE_SKIPPED", "warning",
                                  f"File non controllato (non trovato): {clip(raw)}", clip(raw)))
            continue
        language = language_of(str(p))
        if language is None:
            continue
        for name, command in tool_specs(project, language):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                res = {"tool": name, "status": "error", "output": "TOOL_TIMEOUT"}
            else:
                res = run_tool(name, command, p.resolve(), remaining)
            res["file"] = raw
            results.append(res)
            if res["status"] == "fail":
                details.append(Detail("CHECK_FAILED", "error",
                                      f"{name} ha trovato problemi: {res['output']}", raw))
            elif res["status"] == "not_run":
                details.append(Detail("TOOL_NOT_INSTALLED", "warning",
                                      f"{name} non installato: controllo non eseguito", raw))
            elif res["status"] == "pass":
                continue
            elif res["output"] == "TOOL_TIMEOUT":
                details.append(Detail("TOOL_TIMEOUT", "error",
                                      f"{name} oltre il tempo totale di {timeout_s:g} secondi", raw))
            else:
                details.append(Detail("TOOL_ERROR", "error",
                                      f"{name} in errore: {res['output']}", raw))
    if not results:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                              "Nessuno strumento di livello 1 configurato per questi file."))
        return Status.NOT_RUN, details, results
    return _overall(results), details, results


def _checks_section(project: dict) -> dict:
    checks = project.get("checks")
    return checks if isinstance(checks, dict) else {}


def entry_specs(entries, where: str, known, placeholder: str, level: int,
                 unique: bool = False) -> list[tuple[str, list[str] | None]]:
    """Voci di una lista di strumenti (livelli 2-4): `(nome noto, None)` oppure
    `(nome, command)`. Una voce propria usa la chiave `command` del livello 1, `cmd` e un
    sinonimo (entrambe -> `CONFIG_INVALID`); il nome e una parola semplice (diventa un nome di
    file al livello 3); `placeholder` compare al massimo una volta e mai come primo elemento.
    Con `unique` due voci con lo stesso nome (senza distinguere maiuscole) -> `CONFIG_INVALID`."""
    if entries is None or entries == []:
        return []
    if not isinstance(entries, list):
        raise AvtError("CONFIG_INVALID", f"{where} deve essere una lista.")
    specs: list[tuple[str, list[str] | None]] = []
    for entry in entries:
        if isinstance(entry, str):
            if entry not in known:
                raise AvtError("TOOL_UNKNOWN",
                               f"Strumento di livello {level} sconosciuto: {clip(entry)}")
            specs.append((entry, None))
            continue
        invalid = AvtError(
            "CONFIG_INVALID",
            f"{where}: una voce deve essere un nome noto ({', '.join(known)}) oppure "
            f"{{name, command}} con name di lettere, cifre, '.', '_' o '-' e command lista di "
            f"testi senza NUL, con al massimo un \"{placeholder}\" e mai come primo elemento "
            "(`cmd` è un sinonimo di `command`; non usarli insieme).")
        if not isinstance(entry, dict) or ("command" in entry and "cmd" in entry):
            raise invalid
        name = entry.get("name")
        command = entry.get("command", entry.get("cmd"))
        if (not isinstance(name, str) or not _ENTRY_NAME.fullmatch(name)
                or name.split(".")[0].lower() in _RESERVED_NAMES
                or not isinstance(command, list) or not command
                or not all(isinstance(a, str) and a and "\x00" not in a for a in command)
                or command.count(placeholder) > 1 or command[0] == placeholder):
            raise invalid
        specs.append((name, list(command)))
    if unique:
        seen: set[str] = set()
        for name, _ in specs:
            if name.lower() in seen:
                raise AvtError("CONFIG_INVALID", f"{where}: strumento ripetuto: {name}")
            seen.add(name.lower())
    return specs


def level2_specs(project: dict, language: str) -> list[tuple[str, list[str] | None]]:
    """Voci di `checks.level2.<linguaggio>`: `(nome noto, None)` oppure `(nome, command)`."""
    level2 = _checks_section(project).get("level2")
    entries = level2.get(language) if isinstance(level2, dict) else None
    return entry_specs(entries or [], f"checks.level2.{language}", LEVEL2_TOOLS, "{files}", 2)


def _base_command(project: dict, name: str) -> list[str]:
    return tools.declared_command(name, project) or [name]


def _test_index(root: Path, names: set[str], skipped: list[Detail]
                ) -> tuple[dict[str, list[str]], bool]:
    """File `test_<stem>.py` sotto `tests/` (una sola visita, senza collegamenti) e `True` se
    la visita si e fermata oltre `MAX_WALK_ENTRIES` voci."""
    index: dict[str, list[str]] = {}
    tests_dir = root / "tests"
    if not names or not tests_dir.is_dir() or is_link(tests_dir):
        return index, False
    found, truncated = bounded_walk(root, tests_dir, accept=names.__contains__,
                                    max_entries=MAX_WALK_ENTRIES, skipped=skipped)
    for path, _ in found:
        index.setdefault(path.name, []).append(path.relative_to(root).as_posix())
    return index, truncated


def _related_tests(root: Path, rels: list[str], skipped: list[Detail]
                   ) -> tuple[list[str], list[str], bool]:
    """Test collegati ai file Python cambiati, i file che non ne hanno e `True` se la visita di
    `tests/` si e interrotta."""
    names = {f"test_{Path(rel).stem}.py" for rel in rels}
    index, truncated = _test_index(root, names, skipped)
    tests: list[str] = []
    orphans: list[str] = []
    for rel in rels:
        path = Path(rel)
        target = f"test_{path.stem}.py"
        own = [rel] if path.name.startswith("test_") else []
        sibling = root / path.parent / target
        near = ([(path.parent / target).as_posix()]
                if sibling.is_file() and not is_link(sibling) else [])
        related = own + near + index.get(target, [])
        if not related:
            orphans.append(rel)
        for test in related:
            if test not in tests:
                tests.append(test)
    return tests, orphans, truncated


def _nearest_tsconfig(root: Path, rel: str) -> str | None:
    folder = (root / rel).parent
    base = root.resolve()
    while True:
        candidate = folder / "tsconfig.json"
        if candidate.is_file() and not is_link(candidate):
            return candidate.relative_to(root).as_posix()
        if folder.resolve() == base or folder == folder.parent:
            return None
        folder = folder.parent


# Un comando del livello 2: (prefisso, elementi da dividere in gruppi, suffisso, file coinvolti).
_Command = tuple[list[str], list[str], list[str], list[str]]


def _custom_command(command: list[str], rels: list[str]) -> _Command:
    """Una voce `{name, command}`: `"{files}"` diventa l'elenco dei file (diviso in gruppi);
    senza file l'elemento si toglie."""
    if "{files}" not in command:
        return (list(command), [], [], rels)
    at = command.index("{files}")
    return (command[:at], rels, command[at + 1:], rels)


def _level2_commands(root: Path, project: dict, name: str, command: list[str] | None,
                     rels: list[str], details: list[Detail], skipped: list[Detail]
                     ) -> list[_Command]:
    """Comandi di una voce del livello 2; l'elenco dei file si divide poi con `tools.batches`.
    Le voci saltate nella visita di `tests/` vanno in `skipped`, gli altri avvisi in `details`."""
    if command is not None:
        return [_custom_command(command, rels)]
    if name == "pytest-module":
        tests, orphans, truncated = _related_tests(root, rels, skipped)
        if truncated:
            details.append(Detail("WALK_TRUNCATED", "warning",
                                  f"tests: oltre {MAX_WALK_ENTRIES} voci: visita interrotta",
                                  "tests"))
        scope = " nella parte visitata di tests/" if truncated else ""
        for rel in orphans:
            details.append(Detail("NO_RELATED_TESTS", "warning",
                                  f"Nessun test collegato a {clip(rel)}{scope}", clip(rel)))
        covered = [r for r in rels if r not in orphans]
        return [(_base_command(project, "pytest"), tests, [], covered)] if tests else []
    if name == "mypy":
        return [(_base_command(project, "mypy"), rels, [], rels)]
    if name == "vitest-module":
        return [(_base_command(project, "vitest") + ["related", "--run"], rels, [], rels)]
    groups: dict[str, list[str]] = {}  # tsc: un comando per tsconfig.json più vicino
    for rel in rels:
        tsconfig = _nearest_tsconfig(root, rel)
        if tsconfig is None:
            details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                                  f"tsc: nessun tsconfig.json per {clip(rel)}", clip(rel)))
            continue
        groups.setdefault(tsconfig, []).append(rel)
    return [(_base_command(project, "tsc") + ["--noEmit", "-p", tsconfig], [], [], group)
            for tsconfig, group in groups.items()]


def exit_entry(exit_map: dict | None, run: "tools.ToolRun | None"
               ) -> tuple[str, str | None] | None:
    """(stato, dettaglio) di `exit_map` (da `EXIT_CODES`) per l'uscita di `run`; `None` se non
    si applica (nessuna mappa, processo mancante, scaduto o non avviato, codice non elencato)."""
    if not exit_map or run is None or run.missing or run.timed_out or run.returncode is None:
        return None
    code = run.returncode
    if code in exit_map:
        return exit_map[code]
    for key, value in exit_map.items():
        if isinstance(key, range) and code in key:
            return value
    return exit_map.get(NONZERO) if code != 0 else None


def _run_status(run: "tools.ToolRun | None", exit_map: dict | None = None) -> str:
    if run is None:
        return "error"
    entry = exit_entry(exit_map, run)
    return entry[0] if entry else tools.status_of(run)


def _run_command(name: str, cmd: _Command, root: Path, deadline: float,
                 cwd: Path | None = None, env: dict | None = None,
                 exit_map: dict | None = None) -> dict:
    """Esegue un comando in uno o piu gruppi di file e ne aggrega l'esito: un gruppo fallito ->
    `fail`, altrimenti uno in errore -> `error`, uno mancante -> `not_run`. Argomenti non
    ammessi (`ARGS_INVALID`) -> `error` per questo solo strumento. Un fallimento seguito dal
    tempo scaduto resta `fail` con `timed_out: true` (file rimasti senza controllo).
    `exit_map` (da `EXIT_CODES`) da a certi codici di uscita uno stato e un dettaglio propri
    (`note`). Un programma con percorso relativo si risolve sempre rispetto alla radice, anche
    quando lo strumento gira in un'altra cartella."""
    prefix, items, suffix, involved = cmd
    cwd = root if cwd is None else cwd
    first = str(prefix[0])
    if cwd != root and ("/" in first or "\\" in first) and not os.path.isabs(first):
        prefix = [tools.resolve(first, root) or str(Path(root) / first)] + list(prefix[1:])
    res: dict = {"tool": name, "files": involved[:_MAX_RESULT_FILES]}
    if len(involved) > _MAX_RESULT_FILES:
        res["files_total"] = len(involved)
    runs: list = []
    try:
        launcher = tools.resolve(prefix[0], cwd) or prefix[0]
        for argv in tools.batches(prefix, items, launcher, suffix):
            remaining = deadline - time.monotonic()
            run = tools.run(argv, cwd, remaining, env) if remaining > 0 else None
            runs.append(run)
            if run is None or run.missing or run.timed_out:
                break
    except AvtError as exc:
        if exc.code != "ARGS_INVALID":
            raise
        res.update(status="error", output=clip(exc.message, _MAX_CHARS))
        return res
    statuses = [_run_status(r, exit_map) for r in runs]
    status = next((s for s in ("fail", "error", "not_run") if s in statuses), "pass")
    run = runs[statuses.index(status)]
    res["status"] = status
    noted = [e[1] for e in (exit_entry(exit_map, r) for r in runs) if e and e[1]]
    if noted:
        res["note"] = noted[0]
    if len(runs) > 1:
        res["batches"] = len(runs)
    if run is None or run.timed_out:
        res["output"] = "TOOL_TIMEOUT"
    elif status == "pass" and not noted:
        res["output"] = ""
    elif status == "not_run" and not noted:
        res["output"] = f"{clip(run.argv[0])} non installato"
    else:
        res["output"] = _trim(run.stdout.strip() or run.stderr.strip()) or (
            f"uscita {run.returncode}" if run.returncode is not None else "avvio non riuscito")
    if any(r is not None and r.truncated for r in runs):
        res["truncated"] = True
    if res["output"] != "TOOL_TIMEOUT" and any(r is None or r.timed_out for r in runs):
        res["timed_out"] = True
    return res


def _result_details(name: str, res: dict, where: str | None, timeout_s: float) -> list[Detail]:
    """Dettagli di un risultato di strumento (livelli 2-4)."""
    status, output, note = res["status"], res.get("output", ""), res.get("note")
    over = f"{name} oltre il tempo totale di {timeout_s:g} secondi"
    out: list[Detail] = []
    if status == "fail":
        out.append(Detail("CHECK_FAILED", "error", f"{name} ha trovato problemi: {output}", where))
    elif status == "not_run" and note == "NO_PACKAGE_SOURCES":
        out.append(Detail(note, "warning",
                          f"{name}: nessun file di dipendenze da analizzare: controllo non "
                          "eseguito", where))
    elif status == "not_run" and note == "NO_TESTS_COLLECTED":
        out.append(Detail(note, "warning",
                          f"{name}: nessun test raccolto: controllo non eseguito", where))
    elif status == "not_run":
        out.append(Detail("TOOL_NOT_INSTALLED", "warning",
                          f"{name} non installato: controllo non eseguito", where))
    elif status == "error" and output == "TOOL_TIMEOUT":
        out.append(Detail("TOOL_TIMEOUT", "error", over, where))
    elif status == "error":
        out.append(Detail("TOOL_ERROR", "error", f"{name} in errore: {output}", where))
    elif status == "pass" and note == "WARNINGS_FOUND":
        out.append(Detail(note, "warning", f"{name} ha trovato solo avvisi: {output}", where))
    if res.get("timed_out"):  # dopo un gruppo fallito o in errore e scaduto il tempo
        out.append(Detail("TOOL_TIMEOUT", "error",
                          f"{over}: alcuni file sono rimasti non controllati", where))
    return out


def _overall(results: list[dict]) -> Status:
    statuses = {r["status"] for r in results}
    for st, out in (("fail", Status.FAIL), ("error", Status.ERROR), ("not_run", Status.NOT_RUN)):
        if st in statuses:
            return out
    return Status.PASS if results else Status.NOT_RUN


def _project_rels(root: Path, files: list[str], details: list[Detail]) -> list[str]:
    """Percorsi relativi (senza doppioni) dei file esistenti dentro la radice; gli altri ->
    `FILE_SKIPPED`."""
    base = root.resolve()
    rels: list[str] = []
    seen: set[str] = set()
    for raw in files:
        p = Path(raw)
        p = p if p.is_absolute() else root / p
        if not is_inside(p, root):
            details.append(Detail("FILE_SKIPPED", "warning",
                                  f"File non controllato (fuori dalla radice): {clip(raw)}",
                                  clip(raw)))
            continue
        if not p.is_file():
            details.append(Detail("FILE_SKIPPED", "warning",
                                  f"File non controllato (non trovato): {clip(raw)}", clip(raw)))
            continue
        rel = p.resolve().relative_to(base).as_posix()
        if rel not in seen:
            seen.add(rel)
            rels.append(rel)
    return rels


def run_level2(root: Path, files: list[str], timeout_s: float = LEVEL2_TIMEOUT_S
               ) -> tuple[Status, list[Detail], list[dict]]:
    """Livello 2 (K2): per linguaggio, gli strumenti di `checks.level2.<linguaggio>` sui file
    cambiati, con una sola scadenza per tutti; ogni processo passa da `tools.run`."""
    root = Path(root)
    project = config.load_project(root)
    details: list[Detail] = []
    results: list[dict] = []
    by_language: dict[str, list[str]] = {}
    for rel in _project_rels(root, files, details):
        language = language_of(rel)
        if language is not None:
            by_language.setdefault(language, []).append(rel)
    configured = False
    unchecked: list[Detail] = []
    walk_skips: list[Detail] = []  # in fondo: possono essere migliaia, oltre il tetto
    deadline = time.monotonic() + timeout_s
    for language, rels in by_language.items():
        specs = level2_specs(project, language)
        if not specs:  # file cambiati di un linguaggio senza strumenti: mai in silenzio
            unchecked.append(Detail(
                "NO_CHECKS_CONFIGURED", "warning",
                f"Nessuno strumento di livello 2 per {language} (checks.level2.{language}): "
                f"{len(rels)} file non controllati", clip(", ".join(rels))))
        for name, command in specs:
            configured = True
            # strumenti noti: i codici di uscita propri di pytest e mypy (R16)
            exit_map = None if command is not None else EXIT_CODES.get(
                {"pytest-module": "pytest"}.get(name, name))
            for cmd in _level2_commands(root, project, name, command, rels, details,
                                        walk_skips):
                res = _run_command(name, cmd, root, deadline, exit_map=exit_map)
                results.append(res)
                details.extend(_result_details(name, res, clip(", ".join(cmd[3])) or None,
                                               timeout_s))
    if not configured:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                              "Nessuno strumento di livello 2 configurato per questi file."))
    else:
        details.extend(unchecked)
    details.extend(walk_skips)
    return _overall(results), cap_details(details), results


def _known_argv(project: dict, argv: list[str], name: str) -> list[str]:
    """argv di uno strumento noto, con `tools.<nome>` di project.yaml al posto del programma."""
    return (tools.declared_command(name, project) or [argv[0]]) + list(argv[1:])


def _results_dir(root: Path, wave: str) -> Path:
    """`stato/wave/<W>.tools` (la legge `wavegate`); nessun tratto puo essere un collegamento."""
    target = paths.area_path(root, "wave") / f"{wave}.tools"
    current = Path(root)
    for part in target.relative_to(root).parts:
        current = current / part
        if is_link(current):
            raise AvtError("CONFIG_INVALID",
                           f"Collegamento non ammesso nel percorso dei risultati: {clip(current)}")
    return target


def _write_result(out_dir: Path, wave: str, res: dict, own: list[Detail],
                  duration_ms: int, run_at: str) -> None:
    """Un JSON del contratto degli script (7.1) per strumento, scritto sotto lock. `run_at` e
    l'ora d'avvio dell'esecuzione del livello 3: il gate la confronta con l'ultimo `complete`."""
    name = res["tool"]
    summaries = {"pass": f"{name}: controlli superati", "fail": f"{name}: controlli falliti",
                 "error": f"{name}: strumento in errore o oltre il tempo",
                 "not_run": f"{name}: controlli non eseguiti"}
    extra = {k: v for k, v in res.items() if k not in ("tool", "status")}
    extra.update(level=3, wave=wave, run_at=run_at)
    data = Result(name, RESULTS_VERSION, Status(res["status"]), summaries[res["status"]],
                  cap_details(own), duration_ms, extra).to_dict()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.json"
    if is_link(path):
        raise AvtError("CONFIG_INVALID", f"Collegamento non ammesso: {clip(path)}")
    with locking.file_lock(path):
        locking.atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _contracts(root: Path, skipped: list[Detail]) -> list[str]:
    """Contratti OpenAPI (YAML o JSON con la chiave `openapi`) in `progetto/contratti/`,
    senza collegamenti; oltre `MAX_WALK_ENTRIES` voci o `_MAX_CONTRACTS` contratti ->
    `CONFIG_INVALID` (un contratto non controllato non passa il gate). Le voci saltate ->
    `FILE_SKIPPED` in `skipped`."""
    base = paths.area_path(root, "contratti")
    if not base.is_dir() or is_link(base):
        return []
    visited, truncated = bounded_walk(
        root, base, accept=lambda name: Path(name).suffix.lower() in _CONTRACT_SUFFIXES,
        max_entries=MAX_WALK_ENTRIES, skipped=skipped)
    if truncated:
        raise AvtError("CONFIG_INVALID",
                       f"Oltre {MAX_WALK_ENTRIES} voci in progetto/contratti/")
    found: list[str] = []
    for path, _ in visited:
        if len(found) >= _MAX_CONTRACTS:
            raise AvtError("CONFIG_INVALID",
                           f"Oltre {_MAX_CONTRACTS} contratti in progetto/contratti/")
        if _is_openapi(path):
            found.append(path.relative_to(root).as_posix())
    return found


def _is_openapi(path: Path) -> bool:
    """Contratto OpenAPI: `openapi` come chiave di primo livello (JSON: della radice letta;
    YAML: a inizio riga, senza rientro). Un `.yaml` il cui testo comincia con `{` e JSON
    (un sottoinsieme di YAML) e si legge come tale."""
    try:
        if path.stat().st_size > MAX_INPUT_BYTES:
            return True  # openapi.load lo rifiuta con INPUT_TOO_LARGE
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True  # openapi.load segnala il file illeggibile
    if path.suffix.lower() == ".json" or text.lstrip("\ufeff \t\r\n").startswith("{"):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            return True  # openapi.load segnala il JSON non valido
        return isinstance(data, dict) and "openapi" in data
    return _OPENAPI_KEY.search(text) is not None


def _openapi_lint(root: Path, deadline: float, skipped: list[Detail]) -> dict:
    """Regole interne di `openapi-lint.py` (piano 1C-3) su ogni contratto: un contratto con
    errori -> `fail`; nessun contratto -> `not_run`; tempo finito prima di un contratto ->
    `TOOL_TIMEOUT` (come per gli strumenti esterni). Una voce saltata (aggiunta a `skipped`) ->
    sempre `error`: il gate legge solo lo stato, e un contratto non letto non deve passare."""
    contracts = _contracts(root, skipped)
    res: dict = {"tool": "openapi-lint", "files": contracts[:_MAX_RESULT_FILES]}
    if len(contracts) > _MAX_RESULT_FILES:
        res["files_total"] = len(contracts)
    if not contracts and not skipped:
        res.update(status="not_run", output="nessun contratto OpenAPI in progetto/contratti/")
        return res
    statuses: list[str] = []
    problems: list[str] = []
    timed_out = False

    def note(line: str) -> None:
        if len(problems) < _MAX_LINES:  # mai oltre il tetto dell'uscita; una riga ciascuno
            problems.append(" ".join(line.split()))
    if skipped:
        note(f"{len(skipped)} voci di progetto/contratti/ non controllate (FILE_SKIPPED)")
    for rel in contracts:
        if time.monotonic() >= deadline:
            timed_out = True
            break
        try:
            doc = openapi.load(root, rel)
        except AvtError as exc:
            statuses.append(exc.status if exc.status in ("fail", "not_run") else "error")
            note(f"{clip(rel)}: {exc.code} {clip(exc.message)}")
            continue
        blocking = [d for d in openapi.lint_internal(doc) if d.severity == "error"]
        statuses.append("fail" if blocking else "pass")
        for d in blocking[:_MAX_LINES]:
            note(f"{clip(rel)}: {d.code} {clip(d.message)}")
    status = "error" if skipped else next(
        (s for s in ("fail", "error", "not_run") if s in statuses), "pass")
    if timed_out and status in ("pass", "not_run"):
        res.update(status="error", output="TOOL_TIMEOUT")
        return res
    res["status"] = status
    res["output"] = "" if status == "pass" else _trim("\n".join(problems))
    if timed_out:
        res["timed_out"] = True
    return res


def _adapter(root: Path, name: str, rels: list[str], upstream: int, deadline: float
             ) -> tuple[dict, list[Detail]]:
    """`semgrep`/`gitleaks` del livello 3 con gli adattatori (K11) sui file di --files.
    `upstream` sono i file di --files gia saltati (fuori dalla radice o non trovati: il livello
    3 non sa delle cancellazioni, sentenza S15): contano tra i non controllati."""
    from avt import sast  # import tardivo: sast importa practices, che importa questo modulo
    counts: dict = {"scanned": 0, "skipped": 0, "findings": 0}
    try:
        status, own, findings = sast.scan_files(root, name, rels, deadline - time.monotonic(),
                                                counts=counts, upstream_skips=upstream)
    except AvtError as exc:
        status = exc.status if exc.status in ("fail", "not_run") else "error"
        own, findings = [Detail(exc.code, "error", clip(exc.message))], []
    skipped = counts["skipped"] + upstream
    res: dict = {"tool": name, "status": status, "files": rels[:_MAX_RESULT_FILES]}
    if len(rels) > _MAX_RESULT_FILES:
        res["files_total"] = len(rels)
    res.update(scanned=counts["scanned"], skipped=skipped, findings=findings,
               findings_total=counts["findings"])
    first = next((d for d in own if d.code != "FILE_SKIPPED"), None)
    output = "" if status == "pass" or first is None else clip(first.message)
    if skipped:
        note = f"{skipped} file non controllati"
        output = f"{output} ({note})" if output else note
    res["output"] = output
    return res, own


def run_level3(root: Path, files: list[str] | None, wave: str | None,
               timeout_s: float = LEVEL3_TIMEOUT_S) -> tuple[Status, list[Detail], list[dict]]:
    """Livello 3 (K3): gli strumenti di `checks.level3` sull'intero progetto, con una sola
    scadenza. Con `wave` ogni risultato si scrive in `stato/wave/<W>.tools/<nome>.json` per il
    gate della wave; `files` vale per le voci `{files}` e per gli adattatori `semgrep` e
    `gitleaks` (K11)."""
    root = Path(root)
    if wave is not None and (not isinstance(wave, str) or not waves.WAVE_ID.fullmatch(wave)):
        raise AvtError("ARGS_INVALID", f"Wave non valida: {clip(wave)} (forma Wnn)")
    project = config.load_project(root)
    specs = entry_specs(_checks_section(project).get("level3"), "checks.level3",
                         tuple(LEVEL3_TOOLS), "{files}", 3, unique=True)
    details: list[Detail] = []
    results: list[dict] = []
    if not specs:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                              "Nessuno strumento di livello 3 configurato (checks.level3)."))
        return Status.NOT_RUN, details, results
    out_dir = _results_dir(root, wave) if wave is not None else None
    run_at = clock.iso(clock.now())  # una sola ora per tutti i risultati di questa esecuzione
    if out_dir is not None:
        # Prima dei controlli ogni strumento riceve `not_run`: un'esecuzione interrotta non
        # lascia al gate un `pass` di un'esecuzione precedente.
        for name, _ in specs:
            pending = {"tool": name, "status": "not_run",
                       "output": "esecuzione del livello 3 in corso o interrotta"}
            _write_result(out_dir, wave, pending,
                          [Detail("RUN_INCOMPLETE", "warning",
                                  f"{name}: esecuzione del livello 3 non conclusa")], 0, run_at)
    before = len(details)
    rels = _project_rels(root, files or [], details)
    upstream = len(details) - before  # file di --files saltati: fuori dalla radice o non trovati
    deadline = time.monotonic() + timeout_s
    for name, command in specs:
        started = time.monotonic()
        if command is not None:
            cmd = _custom_command(command, rels)
            res = _run_command(name, cmd, root, deadline)
            own = _result_details(name, res, clip(", ".join(cmd[3])) or None, timeout_s)
        elif name in _ADAPTERS:
            res, own = _adapter(root, name, rels, upstream, deadline)
        elif name == "openapi-lint":
            skipped: list[Detail] = []
            res = _openapi_lint(root, deadline, skipped)
            if res["status"] == "not_run":  # nessun contratto, o nessuno controllabile
                own = [Detail("NO_CHECKS_CONFIGURED", "warning", f"openapi-lint: {res['output']}")]
            else:
                own = _result_details(name, res, None, timeout_s)
            own = skipped + own
        else:
            argv = _known_argv(project, LEVEL3_TOOLS[name] or [name], name)
            res = _run_command(name, (argv, [], [], []), root, deadline,
                               exit_map=EXIT_CODES.get(name))
            res.pop("files", None)  # suite intera: nessun elenco di file
            own = _result_details(name, res, None, timeout_s)
        results.append(res)
        details.extend(own)
        if out_dir is not None:
            _write_result(out_dir, wave, res, own, int((time.monotonic() - started) * 1000),
                          run_at)
    return _overall(results), cap_details(details), results


def _endpoint(url) -> tuple[str, str, int] | None:
    """(schema, host, porta effettiva) di un URL http/https: host in IDNA, minuscolo, senza punto
    finale; porta predefinita 80/443. `None` se non e un testo, non si legge, ha credenziali
    (`user@`), una barra rovesciata, spazi o caratteri di controllo."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    if not url or "\\" in url or any(ord(c) < 33 or ord(c) == 127 for c in url):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or "@" in parts.netloc or not host:
        return None
    host = host.rstrip(".")
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    if not host:
        return None
    return scheme, host, _DEFAULT_PORTS[scheme] if port is None else port


def _same_service(a: tuple[str, str, int], b: tuple[str, str, int]) -> bool:
    """Stesso host e stessa porta; le porte web predefinite (80 e 443) contano come una sola,
    perche http e https dello stesso host sono di norma lo stesso servizio."""
    if a[1] != b[1]:
        return False
    return a[2] == b[2] or {a[2], b[2]} <= set(_DEFAULT_PORTS.values())


def target_url(project: dict, target: str) -> tuple[str | None, str | None]:
    """(URL ammesso, None) oppure (None, motivo del rifiuto). Ambiente sconosciuto ->
    `ARGS_INVALID`. Rifiutati: un ambiente che si chiama `production` (senza distinguere le
    maiuscole) o che punta allo stesso host e porta di uno di questi; una `production` che non
    e un URL leggibile (non si potrebbe escluderla); un URL non http/https, con credenziali,
    barra rovesciata o illeggibile; un URL il cui schema, host e porta non sono in
    `dast_allowlist`."""
    envs = project.get("environments")
    if not isinstance(target, str) or not isinstance(envs, dict) or target not in envs:
        known = ", ".join(map(str, envs)) if isinstance(envs, dict) else "nessuno"
        raise AvtError("ARGS_INVALID",
                       f"Ambiente sconosciuto: {clip(target)} (environments: {clip(known)})")
    name = clip(target)
    prod_names = [k for k in envs if isinstance(k, str) and k.strip().lower() == "production"]
    if target in prod_names:
        return None, f"{name} è l'ambiente di produzione: mai controlli di livello 4"
    production = []
    for key in prod_names:
        endpoint = _endpoint(envs[key])
        if endpoint is None:
            return None, (f"l'URL di {clip(key)} non è un indirizzo http/https leggibile: "
                          "impossibile escludere la produzione")
        production.append(endpoint)
    url = envs[target]
    endpoint = _endpoint(url)
    if endpoint is None:
        return None, (f"l'URL di {name} non è un indirizzo http o https leggibile senza "
                      "credenziali né barre rovesciate")
    if any(_same_service(endpoint, p) for p in production):
        return None, f"{name} punta allo stesso host e porta della produzione"
    allow = project.get("dast_allowlist")
    allowed = {e for e in map(_endpoint, allow) if e is not None} if isinstance(allow, list) \
        else set()
    if endpoint not in allowed:
        return None, f"l'URL di {name} non è in dast_allowlist di project.yaml"
    return url.strip(), None


def _project_file(root: Path, raw, key: str) -> str:
    """Percorso relativo di un file dichiarato in project.yaml: dentro la radice, esistente,
    non collegamento e non scambiabile per un'opzione; altrimenti `CONFIG_INVALID`."""
    bad = AvtError("CONFIG_INVALID", f"{key}: serve il percorso relativo di un file del progetto "
                                     f"(non collegamento): {clip(raw)}")
    if not isinstance(raw, str) or not raw or "\x00" in raw or Path(raw).is_absolute():
        raise bad
    path = root / raw
    if not is_inside(path, root) or is_link(path) or not path.is_file():
        raise bad
    rel = path.resolve().relative_to(root.resolve()).as_posix()
    if rel.startswith("-"):
        raise bad
    return rel


def _level4_commands(root: Path, project: dict, name: str, command: list[str] | None,
                     url: str, out_dir: str) -> list[tuple[list[str], Path | None, dict | None]]:
    """Comandi `(argv, cwd, env)` di una voce del livello 4; `[]` se manca la configurazione."""
    checks_cfg = _checks_section(project)
    if command is not None:
        return [([url if a == "{url}" else a for a in command], None, None)]
    argv = _known_argv(project, LEVEL4_TOOLS[name], name)
    if name == "zap-baseline":  # report.json nella cartella temporanea, non nel progetto
        return [([url if a == "{url}" else a for a in argv], Path(out_dir), None)]
    if name == "syft":
        return [(argv, None, None)]
    if name == "k6":
        raw = checks_cfg.get("k6_script")
        if raw is None or raw == "":
            return []
        script = _project_file(root, raw, "checks.k6_script")
        out = os.path.join(out_dir, "k6.json")
        return [([{"json={out}": f"json={out}", "{script}": script}.get(a, a) for a in argv],
                 None, {"AVT_TARGET_URL": url})]
    entries = checks_cfg.get("cosign")  # cosign
    if entries is None or entries == []:
        return []
    if not isinstance(entries, list) or len(entries) > _MAX_COSIGN:
        raise AvtError("CONFIG_INVALID", f"checks.cosign deve essere una lista di al massimo "
                                         f"{_MAX_COSIGN} voci {{artifact, signature, key}}.")
    commands = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise AvtError("CONFIG_INVALID",
                           "checks.cosign: ogni voce è {artifact, signature, key}.")
        values = {f"{{{k}}}": _project_file(root, entry.get(k), f"checks.cosign.{k}")
                  for k in ("artifact", "signature", "key")}
        commands.append(([values.get(a, a) for a in argv], None, None))
    return commands


def run_level4(root: Path, target: str, timeout_s: float = LEVEL4_TIMEOUT_S
               ) -> tuple[Status, list[Detail], list[dict]]:
    """Livello 4 (K4): prima si controlla `target` (mai produzione, URL in `dast_allowlist`:
    altrimenti `fail` `TARGET_NOT_ALLOWED` e nessuno strumento parte), poi si preparano tutti i
    comandi (configurazione non valida -> `CONFIG_INVALID` prima di avviare qualcosa) e si
    eseguono con una sola scadenza."""
    root = Path(root)
    project = config.load_project(root)
    url, refused = target_url(project, target)
    if refused is not None:
        return Status.FAIL, [Detail("TARGET_NOT_ALLOWED", "error",
                                    f"Destinazione non ammessa: {refused}", clip(target))], []
    specs = entry_specs(_checks_section(project).get("level4"), "checks.level4",
                         tuple(LEVEL4_TOOLS), "{url}", 4)
    details: list[Detail] = []
    results: list[dict] = []
    if not specs:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                              "Nessuno strumento di livello 4 configurato (checks.level4)."))
        return Status.NOT_RUN, details, results
    # un processo rimasto vivo puo tenere aperto un report: la pulizia non deve fallire
    with tempfile.TemporaryDirectory(prefix="avt-l4-", ignore_cleanup_errors=True) as out_dir:
        planned = [(name, command, _level4_commands(root, project, name, command, url, out_dir))
                   for name, command in specs]
        deadline = time.monotonic() + timeout_s
        for name, command, commands in planned:
            exit_map = EXIT_CODES.get(name) if command is None else None
            if not commands:
                key = "checks.k6_script" if name == "k6" else "checks.cosign"
                results.append({"tool": name, "status": "not_run",
                                "output": f"{key} non configurato"})
                details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                                      f"{name}: manca {key} in project.yaml: controllo non "
                                      "eseguito"))
                continue
            for argv, cwd, env in commands:
                res = _run_command(name, (argv, [], [], []), root, deadline, cwd, env, exit_map)
                res.pop("files", None)
                results.append(res)
                details.extend(_result_details(name, res, None, timeout_s))
    return _overall(results), cap_details(details), results


def _context(text: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}


def hook_response(stdin_text: str, env: Mapping[str, str]) -> dict:
    try:
        payload = json.loads(stdin_text)
    except ValueError:
        return {}
    if not isinstance(payload, dict) or payload.get("tool_name") not in HOOK_TOOLS:
        return {}
    tool_input = payload.get("tool_input")
    file_path = tool_input.get("file_path") if isinstance(tool_input, dict) else None
    if not isinstance(file_path, str) or not file_path:
        return {}
    raw_root = env.get("AVT_PROJECT_ROOT") or env.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
    if not isinstance(raw_root, str) or not raw_root:
        return {}
    root = Path(raw_root)
    if not (root / ".team-memory" / "config" / "project.yaml").is_file():
        return {}
    target = Path(file_path)
    if not target.is_absolute():
        target = root / target
    if not is_inside(target, root) or not target.is_file():
        return {}
    try:
        timeout_s = timeout_from_env(env)
        status, details, results = run_level1(root, [str(target)], timeout_s)
    except (AvtError, ValueError) as exc:
        code = exc.code if isinstance(exc, AvtError) else "TOOL_ERROR"
        return _context(f"Controlli di livello 1 non eseguibili ({code}): {exc}")
    if status == Status.FAIL:
        lines = [f"- {r['tool']}: {r['output']}" for r in results if r["status"] == "fail"]
        return {"decision": "block",
                "reason": "\n".join([f"Controlli di livello 1 falliti su {target.name}:"] + lines)}
    if status == Status.ERROR:
        errs = [d for d in details if d.severity == "error"]
        codes = ", ".join(d.code for d in errs)
        msgs = "; ".join(d.message for d in errs)
        return _context(f"Controlli di livello 1 in errore su {target.name} ({codes}): {msgs}")
    return {}
