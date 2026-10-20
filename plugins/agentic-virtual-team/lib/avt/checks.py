"""Controlli deterministici sui file cambiati: livello 1 (e risposta del hook PostToolUse) e
livello 2 (tipi e test collegati, tramite `avt.tools`)."""

import json
import math
import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path

from avt import config, tools
from avt.errors import AvtError
from avt.links import is_link
from avt.result import Detail, Status
from avt.text import cap_details, clip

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
            details.append(Detail("FILE_SKIPPED", "info", f"File fuori dal progetto: {raw}", raw))
            continue
        if not p.is_file():
            details.append(Detail("FILE_SKIPPED", "info", f"File inesistente: {raw}", raw))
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
    statuses = {r["status"] for r in results}
    for st, out in (("fail", Status.FAIL), ("error", Status.ERROR), ("not_run", Status.NOT_RUN)):
        if st in statuses:
            return out, details, results
    return Status.PASS, details, results


def level2_specs(project: dict, language: str) -> list[tuple[str, list[str] | None]]:
    """Voci di `checks.level2.<linguaggio>`: `(nome noto, None)` oppure `(nome, cmd)`."""
    checks = project.get("checks")
    level2 = checks.get("level2") if isinstance(checks, dict) else None
    entries = level2.get(language) if isinstance(level2, dict) else None
    if not entries:
        return []
    if not isinstance(entries, list):
        raise AvtError("CONFIG_INVALID", f"checks.level2.{language} deve essere una lista.")
    specs: list[tuple[str, list[str] | None]] = []
    for entry in entries:
        if isinstance(entry, str):
            if entry not in LEVEL2_TOOLS:
                raise AvtError("TOOL_UNKNOWN",
                               f"Strumento di livello 2 sconosciuto: {clip(entry)}")
            specs.append((entry, None))
            continue
        name = entry.get("name") if isinstance(entry, dict) else None
        cmd = entry.get("cmd") if isinstance(entry, dict) else None
        if (not isinstance(name, str) or not name or not isinstance(cmd, list) or not cmd
                or not all(isinstance(a, str) and a for a in cmd)):
            raise AvtError(
                "CONFIG_INVALID",
                f"checks.level2.{language}: una voce deve essere un nome noto "
                f"({', '.join(LEVEL2_TOOLS)}) oppure {{name, cmd}} con cmd lista di testi.")
        specs.append((name, list(cmd)))
    return specs


def _base_command(project: dict, name: str) -> list[str]:
    """Il comando di uno strumento noto: `tools.<name>` di project.yaml se dichiarato come lista
    (per esempio `[python, -m, pytest]`), altrimenti il nome."""
    declared = project.get("tools")
    command = declared.get(name) if isinstance(declared, dict) else None
    if isinstance(command, list) and command and all(isinstance(a, str) and a for a in command):
        return list(command)
    return [name]


def _test_index(root: Path, names: set[str]) -> dict[str, list[str]]:
    """File `test_<stem>.py` sotto `tests/` (una sola visita, senza collegamenti)."""
    found: dict[str, list[str]] = {}
    tests_dir = root / "tests"
    if not names or not tests_dir.is_dir() or is_link(tests_dir):
        return found
    for current, dirs, filenames in os.walk(tests_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not is_link(Path(current) / d))
        for filename in sorted(filenames):
            if filename in names:
                path = Path(current) / filename
                if not is_link(path):
                    found.setdefault(filename, []).append(path.relative_to(root).as_posix())
    return found


def _related_tests(root: Path, rels: list[str]) -> tuple[list[str], list[str]]:
    """Test collegati ai file Python cambiati e i file che non ne hanno."""
    names = {f"test_{Path(rel).stem}.py" for rel in rels}
    index = _test_index(root, names)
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
    return tests, orphans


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


def _level2_commands(root: Path, project: dict, name: str, cmd: list[str] | None,
                     rels: list[str], details: list[Detail]) -> list[tuple[list[str], list[str]]]:
    """Comandi `(argv, file coinvolti)` di una voce del livello 2."""
    if cmd is not None:
        argv: list[str] = []
        for arg in cmd:
            argv.extend(rels if arg == "{files}" else [arg])
        return [(argv, rels)]
    if name == "pytest-module":
        tests, orphans = _related_tests(root, rels)
        for rel in orphans:
            details.append(Detail("NO_RELATED_TESTS", "warning",
                                  f"Nessun test collegato a {clip(rel)}", clip(rel)))
        covered = [r for r in rels if r not in orphans]
        return [(_base_command(project, "pytest") + tests, covered)] if tests else []
    if name == "mypy":
        return [(_base_command(project, "mypy") + rels, rels)]
    if name == "vitest-module":
        return [(_base_command(project, "vitest") + ["related", "--run"] + rels, rels)]
    groups: dict[str, list[str]] = {}  # tsc: un comando per tsconfig.json più vicino
    for rel in rels:
        tsconfig = _nearest_tsconfig(root, rel)
        if tsconfig is None:
            details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                                  f"tsc: nessun tsconfig.json per {clip(rel)}", clip(rel)))
            continue
        groups.setdefault(tsconfig, []).append(rel)
    return [(_base_command(project, "tsc") + ["--noEmit", "-p", tsconfig], group)
            for tsconfig, group in groups.items()]


def _level2_result(name: str, run: "tools.ToolRun | None", files: list[str]) -> dict:
    res: dict = {"tool": name, "files": files[:_MAX_RESULT_FILES]}
    if len(files) > _MAX_RESULT_FILES:
        res["files_total"] = len(files)
    if run is None:
        res.update(status="error", output="TOOL_TIMEOUT")
        return res
    status = tools.status_of(run)
    res["status"] = status
    if status == "pass":
        res["output"] = ""
    elif status == "not_run":
        res["output"] = f"{clip(run.argv[0])} non installato"
    elif run.timed_out:
        res["output"] = "TOOL_TIMEOUT"
    else:
        res["output"] = _trim(run.stdout.strip() or run.stderr.strip()) or (
            f"uscita {run.returncode}" if run.returncode is not None else "avvio non riuscito")
    if run.truncated:
        res["truncated"] = True
    return res


def run_level2(root: Path, files: list[str], timeout_s: float = LEVEL2_TIMEOUT_S
               ) -> tuple[Status, list[Detail], list[dict]]:
    """Livello 2 (K2): per linguaggio, gli strumenti di `checks.level2.<linguaggio>` sui file
    cambiati, con una sola scadenza per tutti; ogni processo passa da `tools.run`."""
    root = Path(root)
    project = config.load_project(root)
    details: list[Detail] = []
    results: list[dict] = []
    by_language: dict[str, list[str]] = {}
    base = root.resolve()
    for raw in files:
        p = Path(raw)
        p = p if p.is_absolute() else root / p
        if not is_inside(p, root):
            details.append(Detail("FILE_SKIPPED", "info",
                                  f"File fuori dal progetto: {clip(raw)}", clip(raw)))
            continue
        if not p.is_file():
            details.append(Detail("FILE_SKIPPED", "info",
                                  f"File inesistente: {clip(raw)}", clip(raw)))
            continue
        language = language_of(str(p))
        if language is None:
            continue
        rel = p.resolve().relative_to(base).as_posix()
        bucket = by_language.setdefault(language, [])
        if rel not in bucket:
            bucket.append(rel)
    configured = False
    deadline = time.monotonic() + timeout_s
    for language, rels in by_language.items():
        for name, cmd in level2_specs(project, language):
            configured = True
            for argv, involved in _level2_commands(root, project, name, cmd, rels, details):
                remaining = deadline - time.monotonic()
                run = tools.run(argv, root, remaining) if remaining > 0 else None
                res = _level2_result(name, run, involved)
                results.append(res)
                where = clip(", ".join(involved)) or None
                if res["status"] == "fail":
                    details.append(Detail("CHECK_FAILED", "error",
                                          f"{name} ha trovato problemi: {res['output']}", where))
                elif res["status"] == "not_run":
                    details.append(Detail("TOOL_NOT_INSTALLED", "warning",
                                          f"{name} non installato: controllo non eseguito", where))
                elif res["status"] == "error" and res["output"] == "TOOL_TIMEOUT":
                    details.append(Detail("TOOL_TIMEOUT", "error",
                                          f"{name} oltre il tempo totale di {timeout_s:g} secondi",
                                          where))
                elif res["status"] == "error":
                    details.append(Detail("TOOL_ERROR", "error",
                                          f"{name} in errore: {res['output']}", where))
    if not configured:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                              "Nessuno strumento di livello 2 configurato per questi file."))
    details = cap_details(details)
    if not results:
        return Status.NOT_RUN, details, results
    statuses = {r["status"] for r in results}
    for st, out in (("fail", Status.FAIL), ("error", Status.ERROR), ("not_run", Status.NOT_RUN)):
        if st in statuses:
            return out, details, results
    return Status.PASS, details, results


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
