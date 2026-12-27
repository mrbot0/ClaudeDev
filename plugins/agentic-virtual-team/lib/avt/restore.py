"""Prova di ripristino di un backup in staging (piano 2D, P3 e P11).

    checks:
      restore:
        command: [bash, ops/ripristina.sh, "{backup}"]
        verify: [bash, ops/controlla-dati.sh]

Due comandi, come liste di argomenti: il primo ripristina, il secondo controlla i dati ripristinati.
Ricevono `AVT_TARGET`, `AVT_TARGET_URL` e `AVT_BACKUP`; le credenziali le prendono dalla propria
configurazione. Un ripristino che esce con 0 non prova nulla finché il controllo non passa.

L'host della produzione si cerca negli argomenti, nei file del progetto che nominano e nell'ambiente. Non
si cerca nel backup, in un file fuori dal progetto o citato solo da un altro file, né nel DNS."""

import re
from pathlib import Path

from avt import checks_target, config, e2e, inputs, loadtest, pkgtools, releases, sbom, tools
from avt.errors import AvtError
from avt.openapi import check_argv
from avt.result import Detail, Status
from avt.text import clip

TIMEOUT_S = 3600.0  # per ciascun comando
_KEYS = ("command", "verify")
_BACKUP = re.compile(r"(?!//)[A-Za-z0-9._/][A-Za-z0-9._/:@+=-]{0,299}")
_PLACEHOLDER = "{backup}"
_NOT_ADDRESSES = {"PATH", "PATHEXT", "NO_PROXY"}  # NO_PROXY elenca gli host, non ci si collega
_USER = r"(?:[^\s/@]{0,200}@)?"


def commands(project: dict) -> dict[str, list[str]] | None:
    """`checks.restore` di project.yaml, None se non è configurato."""
    checks = project.get("checks")
    raw = checks.get("restore") if isinstance(checks, dict) else None
    if raw is None:
        return None
    if (not isinstance(raw, dict) or set(raw) != set(_KEYS) or not all(
            isinstance(raw[k], list) and raw[k]
            and all(isinstance(a, str) and a and "\x00" not in a for a in raw[k]) for k in _KEYS)
            or not any(_PLACEHOLDER in a for a in raw["command"][1:])
            or any(_PLACEHOLDER in raw[k][0] for k in _KEYS) or raw["command"] == raw["verify"]):
        raise AvtError("CONFIG_INVALID", "checks.restore deve essere {command, verify}: due comandi diversi "
                                         "scritti come liste di testi, con \"{backup}\" tra gli argomenti di command")
    return {k: list(raw[k]) for k in _KEYS}


def drill(root: Path, backup: str, env: str, version: str | None = None) -> sbom.Answer:
    """`restore-drill.py`. Con `version` registra l'esito `restore-drill`, che il piano di rollback
    pretende per le migrazioni irreversibili."""
    root = Path(root)
    if not _BACKUP.fullmatch(backup):
        raise AvtError("ARGS_INVALID", "--backup: serve il percorso o il nome del backup, al massimo 300 "
                                       "caratteri senza spazi né simboli della shell")
    return sbom.recorded(root, releases.RESTORE, "restore-drill", version, backup,
                         lambda: _drill(root, backup, env))


def _in_environment(project: dict, value: str, address: str, root: Path) -> bool:
    """`value` nomina l'host della produzione. Un host senza punti, come `app`, è anche una parola: conta
    solo se il valore è l'host, con o senza porta, o contiene un indirizzo che ce l'ha."""
    envs = project["environments"]
    dotted = {}
    for name in releases.production_names(project):
        host = checks_target.read_endpoint(envs[name])[0][1]
        if "." in host or ":" in host or host == "localhost":
            dotted[name] = envs[name]
        elif re.search(rf"^{_USER}{re.escape(host)}(?::[0-9]+)?$|//{_USER}{re.escape(host)}(?![\w.-])",
                       value.strip(), re.I):
            return True
    return e2e._names_production({"environments": dotted}, ["env", value], address, root)


def _cited(root: Path, argv: list[str]) -> list[tuple[str, str]]:
    """(percorso, testo) dei file del progetto nominati da `argv`, anche come `--opzione=file`.
    `argv` ha ancora il segnaposto: il backup non si legge, i suoi dati possono nominare la produzione."""
    found = []
    for arg in argv:
        for name in dict.fromkeys((arg, arg.partition("=")[2])):
            if not name:
                continue
            try:
                if not (root / name).is_file():
                    continue
                inputs.resolve(root, name, kind="file", label="file", missing_code="INPUT_NOT_FOUND")
            except (OSError, ValueError):  # non è un percorso
                continue
            except AvtError as exc:
                if exc.code != "INPUT_OUTSIDE_ROOT":  # per esempio un collegamento: non si può controllare
                    raise
                continue
            found.append((name, inputs.read_text(root, name, label="checks.restore",
                                                 missing_code="INPUT_NOT_FOUND")[1]))
    return found


def _drill(root: Path, backup: str, env: str) -> sbom.Answer:
    project = config.load_project(root)
    project = loadtest.staging(project, env)
    extra: dict = {"env": env, "backup": backup, "steps": []}

    def stop(status: Status, code: str, severity: str, message: str, where: str | None = None) -> sbom.Answer:
        return status, [Detail(code, severity, message, where)], extra

    declared = commands(project)
    if declared is None:
        return stop(Status.NOT_RUN, "NO_CHECKS_CONFIGURED", "warning",
                    "checks.restore non configurato in project.yaml: prova non eseguita")
    argvs = {k: [a.replace(_PLACEHOLDER, backup) for a in declared[k]] for k in _KEYS}
    url = checks_target.read_endpoint(project["environments"][env])[0]
    address = f"{url[0]}://{f'[{url[1]}]' if ':' in url[1] else url[1]}:{url[2]}"
    # entrambi i comandi si controllano prima: senza il controllo il ripristino non proverebbe nulla
    for key in _KEYS:
        if e2e._names_production(project, argvs[key], address, root):
            raise AvtError("PRODUCTION_TARGET", f"checks.restore.{key} nomina l'host della produzione",
                           status="fail")
        for name, text in _cited(root, declared[key]):
            if e2e._names_production(project, [key, text], address, root):
                raise AvtError("PRODUCTION_TARGET", f"checks.restore.{key}: {clip(name)} nomina l'host della "
                                                    "produzione", status="fail")
        program = tools.resolve(argvs[key][0], root)
        if program is None:
            return stop(Status.NOT_RUN, "TOOL_NOT_INSTALLED", "warning",
                        f"checks.restore.{key}: {clip(argvs[key][0])} non installato: prova non eseguita", key)
        try:
            check_argv([program, *argvs[key][1:]])
        except AvtError:  # il messaggio originale ripete l'argomento, che può essere un segreto
            raise AvtError("ARGS_INVALID", f"checks.restore.{key}: un argomento contiene caratteri non "
                                           "ammessi per un programma .cmd o .bat") from None
    for name, value in tools.child_env().items():
        if name.upper() not in _NOT_ADDRESSES and _in_environment(project, value, address, root):  # il valore può essere un segreto
            raise AvtError("PRODUCTION_TARGET", f"la variabile d'ambiente {clip(name)} nomina l'host della "
                                                "produzione: toglila prima della prova", status="fail")
    file = root / backup
    if file.is_file() and file.stat().st_size == 0:
        return stop(Status.FAIL, "RESTORE_FAILED", "error", "il file del backup è vuoto", "restore")
    variables = {"AVT_TARGET": env, "AVT_TARGET_URL": project["environments"][env], "AVT_BACKUP": backup}
    for key, step, label in (("command", "restore", "ripristino"), ("verify", "verify", "controllo dei dati")):
        run = tools.run(argvs[key], root, TIMEOUT_S, variables)
        extra["steps"].append({"step": step, "returncode": run.returncode, "duration_ms": run.duration_ms})
        if run.missing or run.timed_out or run.returncode is None or run.returncode < 0:
            broken = pkgtools.broken(run, label, step, TIMEOUT_S)
            broken.message += f"; {clip(env)} può essere rimasto a metà"
            return Status.NOT_RUN if run.missing else Status.ERROR, [broken], extra
        if run.returncode:
            return stop(Status.FAIL, "RESTORE_FAILED", "error", f"{label} non riuscito, uscita {run.returncode}: "
                        f"{pkgtools.tail(run) or 'nessun messaggio'}; {clip(env)} può essere rimasto a metà", step)
    return Status.PASS, [], extra
