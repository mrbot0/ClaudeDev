"""Controlli deterministici, parti comuni: linguaggi, voci degli strumenti in project.yaml,
codici di uscita, esecuzione di un comando e suo esito; livello 1 e risposta del hook PostToolUse.
I livelli 2 e 3 sono in `avt.checks_wave`, il livello 4 in `avt.checks_target`: importano questo
modulo, mai il contrario. Dal livello 2 ogni processo passa da `avt.tools`."""

import json
import math
import os
import re
import signal
import subprocess
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path

from avt import config, paths, tools
from avt.errors import AvtError
from avt.result import Detail, Status
from avt.text import clip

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
LEVEL2_TOOLS = ("pytest-module", "mypy", "tsc", "vitest-module")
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
_ENTRY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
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
    exe = tools.resolve(command[0], os.getcwd())
    if exe is None:
        return {"tool": name, "status": "not_run", "output": f"{command[0]} non installato"}
    argv = [exe] + [a.replace("{file}", str(file)) for a in command[1:]]
    # Output su file temporaneo (non su pipe): un nipote rimasto vivo non blocca la lettura.
    with tempfile.TemporaryFile() as out:
        popen_kw: dict = {"stdin": subprocess.DEVNULL, "stdout": out, "stderr": subprocess.STDOUT,
                          "env": tools.child_env()}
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
                or paths.is_reserved_name(name)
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


# Un comando del livello 2: (prefisso, elementi da dividere in gruppi, suffisso, file coinvolti).
_Command = tuple[list[str], list[str], list[str], list[str]]


def exit_entry(exit_map: dict | None, run: "tools.ToolRun | None"
               ) -> tuple[str, str | None] | None:
    """(stato, dettaglio) di `exit_map` (da `EXIT_CODES`) per l'uscita di `run`; `None` se non
    si applica (nessuna mappa, processo mancante, scaduto o non avviato, codice non elencato). Un
    codice negativo (POSIX: processo ucciso da un segnale) e sempre un guasto dello strumento."""
    if not exit_map or run is None or run.missing or run.timed_out or run.returncode is None:
        return None
    code = run.returncode
    if code < 0:
        return _TOOL_ERROR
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


def _known_argv(project: dict, argv: list[str], name: str) -> list[str]:
    """argv di uno strumento noto, con `tools.<nome>` di project.yaml al posto del programma."""
    return (tools.declared_command(name, project) or [argv[0]]) + list(argv[1:])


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
