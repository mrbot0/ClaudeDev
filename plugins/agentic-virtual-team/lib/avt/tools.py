"""Unico esecutore degli strumenti esterni (K1 del piano 1C-4).

Ogni processo esterno dei livelli 2-4 e degli script di sviluppo passa da `run`: niente shell,
argomenti dei lanciatori `.cmd`/`.bat` controllati, uscita catturata al massimo `MAX_TOOL_OUTPUT`
byte per flusso (il resto si legge e si scarta, cosi il figlio non resta mai bloccato su una pipe
piena), tempo massimo con chiusura dell'intero albero dei processi. I test sostituiscono `run`
(vedi `tests/fakes.py`), quindi il codice chiamante usa sempre `tools.run(...)` e mai un
riferimento importato. `batches` divide un elenco di file in piu comandi entro i limiti della
riga di comando (8191 caratteri per cmd.exe, circa 32K per CreateProcess).
"""

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from avt.errors import AvtError
from avt.links import is_link
from avt.openapi import check_argv
from avt.redact import redact

MAX_TOOL_OUTPUT = 2 * 1024 * 1024
# Lanciatori .cmd/.bat (cmd.exe: 8191). Margine per gli shim di npm, che ripetono nella riga
# il percorso del programma (_prog): righe di circa 7990 caratteri escono con codice 255.
CMD_LINE_LIMIT = 7000
LINE_LIMIT = 30000          # altri eseguibili (CreateProcess: 32767)
_CHUNK = 64 * 1024
_REMOTE = re.compile(r"[\\/]{2}|[\\/]\?\?[\\/]")  # `//host/x`, `\\?\`, `\\.\`, `\??\`, anche con barre miste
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


def declared_command(name: str, project: dict | None) -> list[str] | None:
    """`tools.<name>` di project.yaml: una lista di testi non vuoti (per esempio `[python, -m, mypy]`) o
    un testo solo, che è il programma intero, spazi compresi. `None` se non è dichiarato; ogni altra
    forma, o un carattere NUL, è `CONFIG_INVALID`: ignorarla farebbe partire un altro programma."""
    declared = project.get("tools") if isinstance(project, dict) else None
    command = declared.get(name) if isinstance(declared, dict) else None
    if command is None:
        return None
    if isinstance(command, str):
        command = [command]
    if not (isinstance(command, list) and command and all(isinstance(a, str) and a for a in command)):
        raise AvtError("CONFIG_INVALID", f"tools.{name}: serve il programma, o la lista di programma e argomenti")
    if any("\x00" in a for a in command):
        raise AvtError("CONFIG_INVALID", f"tools.{name}: carattere NUL non ammesso.")
    return list(command)


def plain_command(name: str, project: dict | None, root: Path | str) -> list[str]:
    """`tools.<name>` di project.yaml (o il nome) per uno strumento che gira in una cartella
    temporanea con regole scelte da noi (Semgrep, gitleaks). Ammessi solo il programma o la
    forma `[<interprete>, -m, <modulo>]`: opzioni proprie (`--config p/python`, un
    `.gitleaks.toml` del diff) cambierebbero le regole -> `CONFIG_INVALID`. Un programma con
    percorso relativo si risolve rispetto alla radice, non alla cartella temporanea."""
    command = declared_command(name, project) or [name]
    plain = len(command) == 1 or (len(command) == 3 and command[1] == "-m"
                                  and not command[2].startswith("-"))
    if not plain or command[0].startswith("-"):
        shown = redact(" ".join(command))
        raise AvtError("CONFIG_INVALID",
                       f"tools.{name}: ammessi solo il programma o la forma "
                       f"[<interprete>, -m, <modulo>], senza opzioni proprie: "
                       f"{shown[:200] + '…' if len(shown) > 200 else shown}")
    first = command[0]
    if _has_separator(first) and not os.path.isabs(first):
        command[0] = resolve(first, root) or str(Path(root) / first)
    return command


def which(name: str, project: dict | None = None) -> str | None:
    """Percorso dell'eseguibile di `name`: il primo elemento di `tools.<name>` se dichiarato,
    altrimenti `name` stesso. `None` se non si trova."""
    command = declared_command(name, project)
    return resolve(command[0] if command else name, os.getcwd())


def _has_separator(text: str) -> bool:
    return "/" in text or "\\" in text


def _on_path(name: str) -> str | None:
    """`name` nelle sole voci assolute del PATH. `shutil.which` su Windows guarda prima nella
    cartella corrente: un `npm.cmd` del progetto partirebbe al posto di quello installato."""
    names = [name]
    if os.name == "nt":
        if os.path.splitdrive(name)[0]:  # `C:npm`: relativo alla cartella corrente del disco
            return None
        extensions = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        known = name.lower().endswith(tuple(e.lower() for e in extensions))
        names = [name] * known + [name + e for e in extensions]
    for folder in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if os.path.isabs(folder):
            for candidate in (os.path.join(folder, n) for n in names):
                if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                    return candidate
    return None


def resolve(program: str, cwd: Path | str) -> str | None:
    """Eseguibile da lanciare. Un percorso relativo (con separatore) si risolve rispetto a `cwd`
    e deve restare dentro `cwd`, senza collegamenti; un nome semplice si cerca nel PATH, mai
    nella cartella corrente. Un percorso di rete o di dispositivo non si guarda nemmeno: su Windows
    basta cercarlo per mandare le credenziali a quel server."""
    if "\x00" in program or _REMOTE.match(program):
        return None
    if _has_separator(program) and not os.path.isabs(program):
        base = Path(cwd)
        candidate = base / program
        from avt.checks import is_inside  # import tardivo: checks importa questo modulo
        if not is_inside(candidate, base) or is_link(candidate):
            return None
        return shutil.which(str(candidate))
    return shutil.which(program) if os.path.isabs(program) else _on_path(program)


def child_env() -> dict[str, str]:
    """L'ambiente di ogni programma lanciato. Su Windows cmd.exe non deve cercare nella cartella
    corrente i programmi che un lanciatore `.cmd` nomina (`node`)."""
    env = dict(os.environ)
    if os.name == "nt":
        env["NoDefaultCurrentDirectoryInExePath"] = "1"
    return env


def is_cmd_launcher(program: str) -> bool:
    return str(program).lower().endswith((".cmd", ".bat"))


def batches(argv_prefix: list[str], items: list[str], launcher: str | None = None,
            suffix: list[str] | tuple = (), cwd: Path | str | None = None) -> list[list[str]]:
    """Divide `items` in comandi `prefix + gruppo + suffix` che restano sotto il limite della
    riga di comando: `CMD_LINE_LIMIT` per un lanciatore `.cmd`/`.bat` (`launcher`, predefinito
    l'eseguibile che `resolve` trova per `argv_prefix[0]` rispetto a `cwd`, la cartella corrente
    se assente), `LINE_LIMIT` altrimenti. Senza elementi: un solo comando. Un elemento che da
    solo supera il limite -> `AvtError` `ARGS_INVALID` (`error`)."""
    prefix, tail = [str(a) for a in argv_prefix], [str(a) for a in suffix]
    if launcher is None:
        launcher = resolve(prefix[0], cwd if cwd is not None else os.getcwd()) or prefix[0]
    limit = CMD_LINE_LIMIT if is_cmd_launcher(launcher) else LINE_LIMIT
    fixed = len(subprocess.list2cmdline([launcher] + prefix[1:] + tail))
    if not items:
        return [prefix + tail]
    out: list[list[str]] = []
    group: list[str] = []
    size = fixed
    for item in items:
        cost = len(subprocess.list2cmdline([str(item)])) + 1
        if fixed + cost > limit:
            raise AvtError("ARGS_INVALID",
                           f"Argomento troppo lungo per la riga di comando: {str(item)[:80]}…")
        if group and size + cost > limit:
            out.append(prefix + group + tail)
            group, size = [], fixed
        group.append(str(item))
        size += cost
    out.append(prefix + group + tail)
    return out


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
    `env` aggiunge o sostituisce variabili sull'ambiente corrente (`None` ne toglie una).
    Argomenti non ammessi per un lanciatore `.cmd`/`.bat` -> `AvtError` `ARGS_INVALID`
    (`error`) e nessun processo avviato.
    Mancante (`missing`) solo se l'eseguibile non si trova; ogni altro errore di avvio (riga
    troppo lunga, carattere NUL, permessi) -> `returncode=None` con il motivo in `stderr`."""
    argv = [str(a) for a in argv]
    if not argv:
        raise AvtError("ARGS_INVALID", "Comando vuoto.")
    check_argv(argv)
    name = _name_of(argv)
    start = time.monotonic()

    def _result(returncode, stdout="", stderr="", timed_out=False, truncated=False,
                missing=False) -> ToolRun:
        return ToolRun(name, argv, returncode, stdout, stderr, timed_out, truncated, missing,
                       int((time.monotonic() - start) * 1000))

    if "\x00" in argv[0]:  # un nome con NUL non e "mancante": e un avvio non riuscito
        return _result(None, stderr="Avvio non riuscito: carattere NUL nel nome del programma")
    exe = resolve(argv[0], cwd)
    if exe is None:
        return _result(None, missing=True)
    full = [exe] + argv[1:]
    check_argv(full)  # il nome trovato puo essere un lanciatore .cmd/.bat
    run_env = child_env()
    if env is not None:
        for key, value in env.items():
            if value is None:
                run_env.pop(str(key), None)
                if os.name == "nt":  # nomi senza distinzione di maiuscole
                    for other in [k for k in run_env if k.upper() == str(key).upper()]:
                        run_env.pop(other, None)
            else:
                run_env[str(key)] = str(value)
    popen_kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
                      "stderr": subprocess.PIPE, "cwd": str(cwd), "env": run_env,
                      "shell": False}
    if os.name == "nt":
        popen_kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kw["start_new_session"] = True
    try:
        proc = subprocess.Popen(full, **popen_kw)
    except (OSError, ValueError) as exc:
        return _result(None, stderr=f"Avvio non riuscito: {type(exc).__name__}: {exc}"[:2000])

    out, err = _Drain(proc.stdout), _Drain(proc.stderr)
    timed_out = False
    try:
        proc.wait(timeout=max(timeout_s, 0.0))
    except subprocess.TimeoutExpired:
        timed_out = True
        from avt.checks import _kill_tree  # import tardivo: checks importa questo modulo
        _kill_tree(proc)
    # Processo finito (o chiuso): si svuotano le pipe per un tempo breve e fisso. Un nipote
    # staccato che le tiene aperte non allunga l'attesa: l'uscita si segna come incompleta.
    grace_end = time.monotonic() + _DRAIN_GRACE_S
    for drain in (out, err):
        drain.thread.join(timeout=max(0.0, grace_end - time.monotonic()))
    incomplete = out.thread.is_alive() or err.thread.is_alive()
    for drain in (out, err):
        if not drain.thread.is_alive():
            drain.pipe.close()
    returncode = None if timed_out else proc.returncode
    return _result(returncode, out.text(), err.text(), timed_out,
                   out.truncated or err.truncated or incomplete)
