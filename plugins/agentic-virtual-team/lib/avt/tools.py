"""Unico esecutore degli strumenti esterni (K1 del piano 1C-4).

Ogni processo esterno dei livelli 2-4 e degli script di sviluppo passa da `run`: niente shell,
argomenti dei lanciatori `.cmd`/`.bat` controllati, uscita catturata al massimo `MAX_TOOL_OUTPUT`
byte per flusso (il resto si legge e si scarta, cosi il figlio non resta mai bloccato su una pipe
piena), tempo massimo con chiusura dell'intero albero dei processi. I test sostituiscono `run`
(vedi `tests/fakes.py`), quindi il codice chiamante usa sempre `tools.run(...)` e mai un
riferimento importato.
"""

import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from avt.errors import AvtError
from avt.openapi import check_argv

MAX_TOOL_OUTPUT = 2 * 1024 * 1024
_CHUNK = 64 * 1024
# Dopo la fine del processo (o la sua chiusura) si aspetta al massimo questo per svuotare le pipe.
_DRAIN_GRACE_S = 5.0


@dataclass
class ToolRun:
    name: str
    argv: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    truncated: bool
    missing: bool
    duration_ms: int


def _declared_command(name: str, project: dict | None) -> list[str] | None:
    declared = project.get("tools") if isinstance(project, dict) else None
    command = declared.get(name) if isinstance(declared, dict) else None
    if (isinstance(command, list) and command
            and all(isinstance(a, str) and a for a in command)):
        return command
    return None


def which(name: str, project: dict | None = None) -> str | None:
    """Percorso dell'eseguibile di `name`. Se `project.yaml` dichiara `tools.<name>` come lista
    (per esempio `[python, -m, mypy]`) si cerca il primo elemento di quella lista; altrimenti
    `name` stesso. `None` se non si trova."""
    command = _declared_command(name, project)
    return shutil.which(command[0] if command else name)


def status_of(run: ToolRun) -> str:
    """`not_run` (mancante), `error` (tempo scaduto o avvio fallito), `pass` (uscita 0), `fail`."""
    if run.missing:
        return "not_run"
    if run.timed_out or run.returncode is None:
        return "error"
    return "pass" if run.returncode == 0 else "fail"


class _Drain:
    """Legge una pipe a blocchi fino alla fine: tiene i primi `MAX_TOOL_OUTPUT` byte, scarta il
    resto continuando a leggere."""

    def __init__(self, pipe):
        self.pipe = pipe
        self.chunks: list[bytes] = []
        self.size = 0
        self.truncated = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        try:
            while True:
                chunk = self.pipe.read1(_CHUNK) if hasattr(self.pipe, "read1") \
                    else self.pipe.read(_CHUNK)
                if not chunk:
                    break
                room = MAX_TOOL_OUTPUT - self.size
                if room > 0:
                    kept = chunk[:room]
                    self.chunks.append(kept)
                    self.size += len(kept)
                if len(chunk) > max(room, 0):
                    self.truncated = True
        except (OSError, ValueError):
            pass

    def text(self) -> str:
        return b"".join(self.chunks).decode("utf-8", errors="replace")


def _name_of(argv: list[str]) -> str:
    return Path(str(argv[0])).stem if argv else ""


def run(argv: list[str], cwd: Path, timeout_s: float, env: dict | None = None) -> ToolRun:
    """Esegue `argv` (senza shell) nella cartella `cwd` per al massimo `timeout_s` secondi.
    `env` aggiunge o sostituisce variabili sull'ambiente corrente. Argomenti non ammessi per un
    lanciatore `.cmd`/`.bat` -> `AvtError` `ARGS_INVALID` e nessun processo avviato."""
    argv = [str(a) for a in argv]
    if not argv:
        raise AvtError("ARGS_INVALID", "Comando vuoto.", status="fail")
    check_argv(argv)
    name = _name_of(argv)
    start = time.monotonic()

    def _result(returncode, stdout="", stderr="", timed_out=False, truncated=False,
                missing=False) -> ToolRun:
        return ToolRun(name, argv, returncode, stdout, stderr, timed_out, truncated, missing,
                       int((time.monotonic() - start) * 1000))

    exe = shutil.which(argv[0])
    if exe is None:
        return _result(None, missing=True)
    full = [exe] + argv[1:]
    check_argv(full)  # il nome trovato puo essere un lanciatore .cmd/.bat
    run_env = None
    if env is not None:
        run_env = dict(os.environ)
        run_env.update({str(k): str(v) for k, v in env.items()})
    popen_kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
                      "stderr": subprocess.PIPE, "cwd": str(cwd), "env": run_env,
                      "shell": False}
    if os.name == "nt":
        popen_kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kw["start_new_session"] = True
    try:
        proc = subprocess.Popen(full, **popen_kw)
    except FileNotFoundError:
        return _result(None, missing=True)
    except OSError as exc:
        return _result(None, stderr=f"{type(exc).__name__}: {exc}")

    out, err = _Drain(proc.stdout), _Drain(proc.stderr)
    timed_out = False
    try:
        proc.wait(timeout=max(timeout_s, 0.0))
    except subprocess.TimeoutExpired:
        timed_out = True
        from avt.checks import _kill_tree  # import tardivo: checks importa questo modulo
        _kill_tree(proc)
    # Un nipote staccato puo tenere aperte le pipe: l'attesa e comunque limitata.
    grace_end = time.monotonic() + (_DRAIN_GRACE_S if timed_out else
                                    max(_DRAIN_GRACE_S, start + timeout_s - time.monotonic()))
    for drain in (out, err):
        drain.thread.join(timeout=max(0.0, grace_end - time.monotonic()))
    if out.thread.is_alive() or err.thread.is_alive():
        from avt.checks import _kill_tree
        _kill_tree(proc)
        timed_out = True
    for drain in (out, err):
        if not drain.thread.is_alive():
            drain.pipe.close()
    returncode = None if timed_out else proc.returncode
    return _result(returncode, out.text(), err.text(), timed_out,
                   out.truncated or err.truncated)
