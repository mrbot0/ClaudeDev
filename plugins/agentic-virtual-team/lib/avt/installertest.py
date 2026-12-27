r"""Prova di un installer vero: installa, verifica, aggiorna, disinstalla, cerca ciò che resta (piano 2F, S13).

    desktop:
      installer:
        windows:
          install: [msiexec, /i, dist\ordini-1.4.0.msi, /qn, /norestart]
          verify: [powershell, -NoProfile, -ExecutionPolicy, Bypass, -File, ci\verifica.ps1, "1.4.0"]
          update: [msiexec, /i, dist\ordini-1.5.0.msi, /qn, /norestart]
          verify_update: [powershell, -NoProfile, -ExecutionPolicy, Bypass, -File, ci\verifica.ps1, "1.5.0"]
          uninstall: [msiexec, /x, dist\ordini-1.5.0.msi, /qn, /norestart]
          paths: ['%ProgramFiles%\Ordini', '%ProgramData%\Ordini']

Installa programmi sul sistema in cui gira. Per questo parte solo se l'ambiente si dichiara usa e getta
con la variabile `AVT_DISPOSABLE=1`: la imposta chi crea l'ambiente (CI, macchina virtuale, Windows
Sandbox), mai chi lancia il comando. Senza, non si avvia nessun processo. Non c'è un'opzione che la
sostituisce, e un file del progetto non conta.

Un agente non la lancia mai: Claude Code mette `CLAUDECODE` nell'ambiente dei suoi comandi e, se c'è,
`AVT_DISPOSABLE` non conta. È un freno contro un errore, non una barriera: chi toglie `CLAUDECODE` apposta
passa comunque.

`verify` e `verify_update` si provano anche al contrario, prima di `install` e di `update`: là devono
fallire. Una verifica che riesce sempre farebbe passare un aggiornamento che non fa nulla.

`paths` sono i posti in cui il programma scrive: assenti prima, anche dopo la prima `verify`, presenti dopo l'installazione, assenti
alla fine. Lo script li guarda soltanto, non cancella mai nulla. Chiavi di registro, servizi e attività
pianificate non si vedono."""

import os
import re
import time
from pathlib import Path

from avt import codesign, pkgtools, tools, walk
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import clip

VARIABLE = "AVT_DISPOSABLE"
AGENT = "CLAUDECODE"
SYSTEMS = ("windows", "macos", "linux")
TIMEOUT_S = 900.0  # per ciascun comando
GRACE_S = 30.0  # un programma di disinstallazione può finire in un altro processo
MAX_PATHS = 50
_RESTART = 3010  # ERROR_SUCCESS_REBOOT_REQUIRED: per Windows è riuscito, da completare con un riavvio
_UPDATE = ("update", "verify_update")
_COMMANDS = ("install", "verify", *_UPDATE, "uninstall")
_LABELS = {"install": "installazione", "verify": "verifica dopo l'installazione", "update": "aggiornamento",
           "verify_update": "verifica dopo l'aggiornamento", "uninstall": "disinstallazione"}
_PROVES = {"install": "verify", "update": "verify_update"}
_VARIABLE = re.compile(r"%([^%\s]{1,100})%|\$\{(\w{1,100})\}|\$(\w{1,100})")
_HOME = re.compile(r"~(?=[\\/]|$)")
_REMOTE = re.compile(r"[\\/]{2}")
_NOT_CHECKED = "chiavi di registro, servizi, attività pianificate e file fuori da paths"
Answer = tuple[str, list[Detail], dict]


def _bad(system: str, message: str) -> AvtError:
    return AvtError("CONFIG_INVALID", f"desktop.installer.{system}: {message}")


def _expand(text: str, system: str, key: str) -> str:
    """`%NOME%`, `$NOME`, `${NOME}` e `~` in testa. Una variabile vuota vale come assente: `%X%\\Ordini`
    diventerebbe un percorso dalla radice del disco."""
    def value(match: re.Match) -> str:
        found = os.environ.get(match[match.lastindex], "")
        if not found.strip():
            raise _bad(system, f"{key}: variabile d'ambiente non definita o vuota: {clip(text)}")
        return found
    home = "%USERPROFILE%" if os.name == "nt" else "%HOME%"
    return _VARIABLE.sub(value, home + text[1:] if _HOME.match(text) else text)


def _command(raw: dict, system: str, key: str) -> list[str]:
    """Il comando di un passo. Le variabili d'ambiente si sostituiscono solo nel nome del programma."""
    try:
        command = tools.declared_command(key, {"tools": raw}) if isinstance(raw[key], list) else None
    except AvtError:
        command = None
    if command is None:
        raise _bad(system, f"{key} deve essere un comando scritto come lista di testi, per esempio "
                           "[msiexec, /i, dist/app.msi, /qn]")
    return [_expand(command[0], system, key), *command[1:]]


def _paths(raw, system: str) -> list[Path]:
    if (not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PATHS
            or not all(isinstance(p, str) and p and "\x00" not in p for p in raw)):
        raise _bad(system, f"paths deve elencare da 1 a {MAX_PATHS} cartelle o file che il programma crea")
    out = []
    for text in raw:
        found = _expand(text, system, "paths")
        # un percorso di rete farebbe contattare il server; su Windows `\x` è assoluto ma dipende dal disco in uso
        if _REMOTE.match(found) or not os.path.isabs(found) or (os.name == "nt" and not os.path.splitdrive(found)[0]):
            raise _bad(system, f"paths: serve un percorso assoluto e locale: {clip(text)}")
        out.append(Path(os.path.normpath(found)))
    return out


def _declared(raw, system: str) -> tuple[dict[str, list[str]], list[Path]]:
    if not isinstance(raw, dict) or not {"install", "verify", "uninstall", "paths"} <= set(raw) <= {*_COMMANDS, "paths"}:
        raise _bad(system, f"servono install, verify, uninstall e paths; {' e '.join(_UPDATE)} per l'aggiornamento")
    if len(set(_UPDATE) & set(raw)) == 1:
        raise _bad(system, "update e verify_update vanno insieme: un aggiornamento senza verifica non prova nulla")
    commands = {key: _command(raw, system, key) for key in _COMMANDS if key in raw}
    if commands.get("update") == commands["install"] or commands.get("verify_update") == commands["verify"]:
        raise _bad(system, "update e verify_update devono essere diversi da install e verify: la verifica deve "
                           "riconoscere la versione nuova")
    return commands, _paths(raw["paths"], system)


def _show(path: Path) -> str:
    return clip(redact(str(path)))


def _left(paths: list[Path]) -> list[Path]:
    return [p for p in paths if os.path.lexists(p)]


def _content(path: Path) -> str:
    """Il percorso e, per una cartella, qualche file che contiene."""
    if path.is_symlink() or not path.is_dir():
        return _show(path)
    files, more = walk.bounded_walk(path, path, accept=lambda name: True, max_entries=1000, skipped=[])
    names = ", ".join(clip(redact(f.relative_to(path).as_posix()), 60) for f, _ in files[:3])
    return f"{_show(path)} ({'oltre ' if more else ''}{len(files)} file{f': {names}' if names else ''})"


def check(root: Path) -> Answer:
    """`installer-test.py`: prova l'installer dichiarato per il sistema in uso."""
    root, system = Path(root), codesign.current_system()
    installers = codesign.desktop_section(root, "installer", SYSTEMS)
    extra: dict = {"system": system, "other_systems": [s for s in SYSTEMS if s in installers and s != system],
                   "steps": [], "not_checked": _NOT_CHECKED}
    if system not in installers:
        return "not_run", [Detail("NO_CHECKS_CONFIGURED", "warning", f"desktop.installer.{system} non dichiarato in "
                                                                     "project.yaml: prova non eseguita")], extra
    commands, paths = _declared(installers[system], system)
    if os.environ.get(AGENT):
        return "not_run", [Detail(
            "ENVIRONMENT_NOT_DISPOSABLE", "warning", f"il comando viene da un agente ({AGENT} è impostata): nulla è stato "
            f"avviato, qualunque sia {VARIABLE}. La configurazione è valida; la prova la lancia la CI, o l'utente dal "
            "proprio terminale in un ambiente usa e getta")], extra
    if os.environ.get(VARIABLE) != "1":
        return "not_run", [Detail(
            "ENVIRONMENT_NOT_DISPOSABLE", "warning", "questo ambiente non si dichiara usa e getta: nulla è stato avviato. "
            f"La prova va fatta in CI, in una macchina virtuale o in Windows Sandbox, che impostano {VARIABLE}; "
            "non impostarla a mano su un computer in uso")], extra
    present = _left(paths)
    if present:
        return "not_run", [Detail("ENVIRONMENT_NOT_CLEAN", "warning", f"{_show(present[0])} esiste già: non si saprebbe "
                                  "che cosa lascia l'installer. Riparti da un ambiente nuovo", "paths")], extra
    return _cycle(root, commands, paths, extra)


def _cycle(root: Path, commands: dict[str, list[str]], paths: list[Path], extra: dict) -> Answer:
    details = [] if "update" in commands else [
        Detail("UPDATE_NOT_TESTED", "warning", "update non dichiarato: l'aggiornamento non è provato", "update")]
    for step, argv in commands.items():
        failed = _before(root, step, commands[_PROVES[step]], extra) if step in _PROVES else None
        created = _left(paths) if step == "install" and failed is None else []
        if created:
            failed = Detail("ENVIRONMENT_NOT_CLEAN", "warning", f"{_show(created[0])} non c'era ed esiste dopo la prima "
                            "verify, prima di install: l'ha creato la verifica, che deve soltanto leggere. Non si saprebbe "
                            "che cosa crea l'installer; correggi la verifica e riparti da un ambiente nuovo", "verify")
        failed = failed or _run(root, step, argv, extra, details)
        if failed is None and step == "verify":
            absent = [p for p in paths if not os.path.lexists(p)]
            if absent:
                failed = Detail("INSTALL_FAILED", "error", f"dopo l'installazione manca {_show(absent[0])}: "
                                "l'installer non l'ha creato, o paths è sbagliato", "paths")
        if failed is not None:
            status = {"TOOL_NOT_INSTALLED": "not_run", "ENVIRONMENT_NOT_CLEAN": "not_run", "INSTALL_FAILED": "fail",
                      "VERIFY_PROVES_NOTHING": "fail"}.get(failed.code, "error")
            return status, [failed, *details], extra
    deadline = time.monotonic() + GRACE_S
    while _left(paths) and time.monotonic() < deadline:
        time.sleep(1.0)
    left = _left(paths)
    if left:
        details.insert(0, Detail("INSTALL_LEFTOVERS", "error", "dopo la disinstallazione resta "
                                 + "; ".join(_content(p) for p in left[:3])
                                 + (f" e altri {len(left) - 3} percorsi" if len(left) > 3 else ""), "uninstall"))
        return "fail", details, extra
    return "pass" if "update" in commands else "not_run", details, extra


def _launch(root: Path, step: str, argv: list[str], extra: dict) -> tools.ToolRun:
    try:
        run = tools.run(argv, root, TIMEOUT_S)
    except AvtError:  # il messaggio ripete l'argomento, che può essere un segreto
        raise AvtError("ARGS_INVALID", f"desktop.installer, {step}: un argomento contiene caratteri non ammessi per un "
                                       "programma .cmd o .bat") from None
    extra["steps"].append({"step": step, "returncode": run.returncode, "duration_ms": run.duration_ms})
    return run


def _interrupted(run: tools.ToolRun, step: str) -> Detail | None:
    """Il comando manca, è scaduto o non ha dato un codice d'uscita."""
    if not (run.missing or run.timed_out or run.returncode is None or run.returncode < 0):
        return None
    broken = pkgtools.broken(run, _LABELS[step], step, TIMEOUT_S)
    if run.timed_out:
        broken.message += ": forse una finestra attende una risposta, usa l'opzione silenziosa"
    return broken


def _before(root: Path, step: str, argv: list[str], extra: dict) -> Detail | None:
    """La prova al contrario: prima di `step` la sua verifica deve fallire. Un rilievo se non è così."""
    check_step = _PROVES[step]
    run = _launch(root, f"before_{step}", argv, extra)
    if run.missing or (run.returncode or 0) > 0:  # il programma da verificare di solito non c'è ancora
        return None
    return _interrupted(run, check_step) or Detail(
        "VERIFY_PROVES_NOTHING", "error", f"{check_step} riesce anche prima di {step}: la verifica non distingue. Deve "
        "avviare il programma installato, controllare la versione e uscire con un codice diverso da 0 se non torna",
        check_step)


def _run(root: Path, step: str, argv: list[str], extra: dict, details: list[Detail]) -> Detail | None:
    """Esegue un passo; un rilievo se non è riuscito. In `details` finiscono solo gli avvisi."""
    run, label = _launch(root, step, argv, extra), _LABELS[step]
    if run.missing and step != "install":
        return Detail("INSTALL_FAILED", "error", f"{label}: {clip(redact(argv[0]))} non trovato", step)
    broken = _interrupted(run, step)
    if broken is not None:
        return broken
    if run.returncode == _RESTART and extra["system"] == "windows" and not step.startswith("verify"):
        details.append(Detail("RESTART_REQUIRED", "warning", f"{label}: Windows chiede un riavvio per finire (uscita "
                              f"{_RESTART}); il riavvio non è provato", step))
        return None
    if run.returncode:
        return Detail("INSTALL_FAILED", "error", f"{label} non riuscita, uscita {run.returncode}: "
                                                 f"{pkgtools.tail(run) or 'nessun messaggio'}", step)
    return None
