"""Controlli deterministici di livello 1 sui file cambiati e risposta del hook PostToolUse."""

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

from avt import config
from avt.errors import AvtError
from avt.result import Detail, Status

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
_MAX_LINES = 20
_MAX_CHARS = 2000


def timeout_from_env(env: Mapping[str, str]) -> float:
    """Budget totale in secondi da AVT_CHECK_TIMEOUT_S (predefinito 25); valori non validi rifiutati."""
    raw = env.get("AVT_CHECK_TIMEOUT_S")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_TOTAL_TIMEOUT_S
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
