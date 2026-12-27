"""Terraform e OpenTofu in sola lettura: `validate`, `plan` e deriva (P9 del piano 2D).

Nessun `apply`. Del piano si legge il flusso `-json`, che per ogni risorsa dice indirizzo e azione e non
i valori: attributi, uscite e identificativi non entrano mai nel risultato. Delle diagnosi si riporta il
titolo ripulito con la posizione, non il dettaglio, che può citare valori.

`plan` esegue il codice dei provider e delle fonti dati e legge lo stato: per la produzione, o quando
non si può escludere, serve prima un'`action` approvata con la riga esatta."""

import hashlib
import inspect
import itertools
import json
import os
import posixpath
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from avt import approvals, checks, config, ignored, inputs, mailbox, tools
from avt.checks_target import looks_like_production, read_endpoint
from avt.errors import AvtError
from avt.migrations import check_target, production_envs
from avt.paths import area_path, rel_posix
from avt.redact import redact
from avt.result import Detail
from avt.text import MAX_DETAILS, CappedDetails, cap_details, clip

TIMEOUT_S = 900.0  # per ciascun comando
_SUFFIXES = (".tf", ".tf.json", ".tofu", ".tofu.json")
_CHANGES = ("create", "update", "replace", "delete", "remove", "move", "import", "read", "noop")
_DESTRUCTIVE = {"delete": "distrutta", "replace": "sostituita: distrutta e ricreata"}
_EVENTS = {"version", "log", "diagnostic", "planned_change", "resource_drift", "change_summary", "outputs"}
_PROGRESS = ("refresh_", "apply_", "ephemeral_op_")  # avanzamento di letture, senza modifiche
_REASON = re.compile(r"[a-z_]{1,60}")
# Titoli di errore di Terraform e OpenTofu: manca ciò che `init` scarica o prepara.
_UNAVAILABLE = re.compile(
    r"failed to (?:query available provider packages|install provider|download module|resolve provider)"
    r"|error accessing remote module registry|module not (?:installed|found)"
    r"|(?:required plugins are|provider) not installed|missing required provider"
    r"|inconsistent dependency lock file|provider dependency changes detected"
    r"|initialization required", re.I)
_NO_STATE = re.compile(r"^\s*no state file was found", re.I | re.M)
_MODULES = r'(?:module\.[^.\[\s]+(?:\[(?:"(?:[^"\\]|\\.)*"|\d+)\])?\.)*'
_DATA = re.compile(_MODULES + r"data\.")
_BACKEND_FILE = Path(".terraform", "terraform.tfstate")
# I campi che dicono dov'è lo stato. Un tipo che manca, o un campo che `init` non ha salvato perché arriva
# da una variabile d'ambiente, non si indovina: lo stato non è identificabile.
_IDENTITY = {"s3": ("bucket", "key"), "gcs": ("bucket", "prefix"), "http": ("address",),
             "azurerm": ("storage_account_name", "container_name", "key")}
# Titoli di errore che citano indirizzo, contenitore o chiave dello stato.
_STATE_ERROR = re.compile(r"\b(?:state|backend)\b.*[:\"']|\b(?:load|refresh|read|get)\w*\s+(?:the\s+)?state\b", re.I)
# I caratteri ammessi da Terraform (quelli che un URL non codifica). `..` uscirebbe dalla cartella dei workspace.
_WORKSPACE = re.compile(r"(?!\.{1,2}\Z)[A-Za-z0-9._~$&+=:@-]+")
_NO_WORKSPACE = "(illeggibile)"  # non può essere il nome di un workspace
_MAX_WORKSPACE = 1024
_STATE_UNREAD = "stato non letto: backend irraggiungibile o inesistente, oppure credenziali o permessi mancanti"
_URL = re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.I)
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
# Senza --allow-download: i trasporti remoti di git spenti e un proxy che non risponde.
_OFFLINE = {"GIT_ALLOW_PROTOCOL": "file", "HTTPS_PROXY": "http://127.0.0.1:9",
            "HTTP_PROXY": "http://127.0.0.1:9", "NO_PROXY": None, "no_proxy": None}


class _Unavailable(Exception):
    """Il comando si ferma qui: stato e rilievi già decisi."""

    def __init__(self, status: str, details: list[Detail]):
        super().__init__(status)
        self.status, self.details = status, details


# ---------------------------------------------------------------- ambiente

class _Target:
    """La cartella dichiarata per un ambiente in `checks.terraform`."""

    def __init__(self, root: Path, env: str):
        self.env, self.folder = env, None
        project = config.load_project(root)
        self.notes: list[Detail] = []
        self.reasons: list[str] = []  # perché può essere la produzione; vuoto se si può escludere
        if _maybe_production(project, env):
            self.reasons.append("l'ambiente è di produzione, ne ha l'indirizzo o non se ne distingue")
        section = project.get("checks")
        folders = section.get("terraform") if isinstance(section, dict) else None
        if folders is not None and not (isinstance(folders, dict) and all(
                isinstance(v, str) and v for v in folders.values())):
            raise AvtError("CONFIG_INVALID", "checks.terraform deve associare ogni ambiente alla sua "
                           "cartella, per esempio {staging: infra/ambienti/staging}")
        self.root = root
        if not folders or env not in folders:
            return
        self.root, self.folder = inputs.resolve(root, folders[env], kind="dir", label="checks.terraform",
                                                missing_code="PATH_NOT_FOUND")
        others = {name: inputs.locate(self.root, raw, label="checks.terraform")[1]
                  for name, raw in folders.items() if name != env}
        for name, folder in others.items():
            if _same_folder(self.folder, folder):
                raise _shared(env, name, "la stessa cartella, quindi lo stesso stato")
        self.path = rel_posix(self.root, self.folder)
        self.workspace = _checked_name(os.environ.get("TF_WORKSPACE") or "") or _workspace(self.folder)
        if any(map(looks_like_production, self.path.split("/"))):
            self.reasons.append("la cartella ha un nome da produzione")
        # ogni workspace ha il suo stato: solo quello predefinito o dell'ambiente si dà per buono
        if self.workspace == _NO_WORKSPACE:
            self.reasons.append("il workspace non è leggibile, va scelto di nuovo con `terraform workspace select`")
        elif self.workspace not in ("default", env):
            self.reasons.append("il workspace non è quello predefinito né quello dell'ambiente")
        self.production = set(production_envs(project))
        self.unknown = {name: True for name in production_envs(project) if name not in others}
        self.reasons += self._backend_reasons(others)
        if self.workspace != _NO_WORKSPACE and env not in self.production and not any(
                map(looks_like_production, self.path.split("/"))):
            self.notes = [Detail("BACKEND_NOT_COMPARED", "warning", f"Lo stato di {clip(name)} non è confrontabile: "
                                 "verifica a mano che non sia lo stesso prima di applicare") for name in self.unknown]
        self.command = tools.plain_command("terraform", project, root)
        self.timeout = checks.timeout_from_env(os.environ, TIMEOUT_S)

    def _backend_reasons(self, others: dict[str, Path]) -> list[str]:
        """Perché lo stato può essere della produzione o di un altro ambiente, senza citare valori. Lo stesso
        stato di un altro ambiente è `CONFIG_INVALID`. In `unknown` restano le produzioni non confrontate."""
        production = {name for name, folder in others.items() if name in self.production or looks_like_production(name)
                      or any(map(looks_like_production, folder.relative_to(self.root).parts))}
        try:
            own = _saved_state(self.root, self.folder, self.workspace)
        except ValueError:
            self.unknown.update(dict.fromkeys(sorted(production), True))
            return [] if self.workspace == _NO_WORKSPACE else ["il backend non è identificabile"]
        for name, folder in others.items():
            try:
                if not os.path.lexists(folder / _BACKEND_FILE):  # mai inizializzato: il suo backend non si sa
                    raise ValueError("backend")
                same = _saved_state(self.root, folder, _workspace(folder)).identity == own.identity
            except ValueError:  # non identificabile: mai uguale
                same = False
                if name in production:
                    self.unknown[name] = True
            if same:
                raise _shared(self.env, name, "lo stesso backend, quindi lo stesso stato")
        if own.places:  # la cartella basta a distinguerlo
            self.unknown.clear()
        else:
            named = any(looks_like_production(part) for text in own.names for part in text.split("/"))
            return ["il nome nel backend è da produzione"] if named else []
        # stato locale: deve stare nella cartella dell'ambiente, collegamenti risolti, e non in quella di un altro
        folders = [os.path.normcase(os.path.realpath(f)) for f in (self.folder, *others.values())]
        for place in map(Path, own.places):
            holders = [f for f in folders if place.is_relative_to(f)]
            if not holders or max(holders, key=len) != folders[0]:
                return ["lo stato è fuori dalla cartella dell'ambiente"]
            if any(map(looks_like_production, place.relative_to(folders[0]).parts)):
                return ["il nome nel backend è da produzione"]
        return []

    def line(self, action: str) -> str:
        """La riga da approvare: ambiente, cartella e, se non è quello predefinito, workspace."""
        space = "" if self.workspace == "default" else f" workspace {self.workspace}"
        return f"terraform {action}: {self.env} {self.path}{space}"

    def extra(self) -> dict:
        found = self.folder is not None
        return {"env": clip(self.env), "path": clip(self.path) if found else None,
                "workspace": clip(self.workspace) if found else None}

    def missing(self) -> list[Detail]:
        """Perché non c'è niente da esaminare; lista vuota se si può procedere."""
        if self.folder is None:
            return [Detail("NO_CHECKS_CONFIGURED", "warning", f"checks.terraform non indica la cartella di "
                           f"{clip(self.env)} in project.yaml")]
        with os.scandir(self.folder) as entries:
            if any(e.name.lower().endswith(_SUFFIXES) and e.is_file() for e in entries):
                return []
        return [Detail("NO_FILES", "warning", "Nessun file Terraform nella cartella dell'ambiente", clip(self.path))]

    def allow_reading(self, approval: str | None) -> None:
        """Per la produzione, o se non si può escludere, pretende la riga approvata."""
        if not self.reasons:
            return
        line = self.line("plan")
        if approval is not None and not approvals.missing_lines(self.root, approval, [line]):
            return
        raise AvtError("PLAN_NEEDS_APPROVAL", "È la produzione, o non si può escludere. Motivo: "
                       f"{'; '.join(self.reasons)}. `plan` esegue il codice dei provider e legge lo stato: serve un'"
                       "`action` approvata con, da sola su una riga: "
                       f"`{redact(line)}`", status="fail")

    def run(self, args: list[str], env: dict | None = None, state: bool = True) -> tools.ToolRun:
        """Con `state` il comando legge lo stato del workspace controllato, anche se il file che lo sceglie
        cambia nel frattempo; `init -backend=false` e `validate` non leggono lo stato e non lo ricevono."""
        if state and self.workspace == _NO_WORKSPACE:
            raise _Unavailable("error", [_tool_error("workspace non leggibile, comando non avviato: sceglilo di nuovo "
                                                     "con `terraform workspace select`")])
        # opzioni nascoste (`-destroy`, `-target`) e tracce con i valori non passano dall'ambiente
        hidden = {k: None for k in os.environ if k.upper().startswith(("TF_CLI_ARGS", "TF_LOG", "TF_DATA_DIR"))}
        full = {**hidden, "CHECKPOINT_DISABLE": "1", "TF_IN_AUTOMATION": "1", "TF_INPUT": "0",
                "TF_WORKSPACE": self.workspace if state else None, **(env or {})}
        run = tools.run([*self.command, *args], self.folder, self.timeout, full)
        if run.missing:
            raise _Unavailable("not_run", [Detail(
                "TOOL_NOT_INSTALLED", "warning", "terraform non installato; con OpenTofu dichiara "
                "`tools.terraform: [tofu]` in project.yaml")])
        if run.timed_out:
            raise _Unavailable("error", [Detail("TOOL_TIMEOUT", "error", f"terraform {args[0]} oltre "
                                                f"{self.timeout:g} s")])
        if run.returncode is None or run.truncated:
            raise _Unavailable("error", [_tool_error(
                "uscita oltre 2 MiB o incompleta" if run.truncated else "avvio non riuscito")])
        return run


def _shared(env: str, other: str, what: str) -> AvtError:
    return AvtError("CONFIG_INVALID", f"checks.terraform: {clip(env)} e {clip(other)} usano {what}")


def _same_folder(one: Path, two: Path) -> bool:
    """Lo stesso posto sul disco, comunque sia scritto. `one` esiste: se `two` non c'è, è un'altra."""
    try:
        return os.path.samefile(one, two)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False
    except OSError:  # non si può escludere
        return True


def _checked_name(name: str) -> str:
    """Il nome se Terraform lo accetta, altrimenti `_NO_WORKSPACE`; vuoto se è vuoto."""
    return name if not name or _WORKSPACE.fullmatch(name) else _NO_WORKSPACE


def _workspace(folder: Path) -> str:
    """Il workspace scelto in una cartella, letto come fa Terraform: tutto il file, senza gli spazi ai lati."""
    try:
        with open(folder / ".terraform" / "environment", "rb") as handle:
            raw = handle.read(_MAX_WORKSPACE + 1)
    except FileNotFoundError:
        return "default"
    except OSError:
        return _NO_WORKSPACE
    if len(raw) > _MAX_WORKSPACE:
        return _NO_WORKSPACE
    return _checked_name(raw.decode("latin-1").strip(" \t\n\v\f\r")) or "default"


class _State(NamedTuple):
    """Dov'è lo stato di una cartella."""
    identity: tuple
    names: tuple[str, ...] = ()   # backend remoto: i campi in cui cercare un nome da produzione
    places: tuple[str, ...] = ()  # backend locale: file e cartelle, collegamenti risolti


def _saved_state(root: Path, folder: Path, workspace: str) -> _State:
    """Lo stato indicato dal backend che `init` ha salvato, o da quello locale predefinito se non ce n'è.
    `ValueError` se non è identificabile con certezza."""
    if workspace == _NO_WORKSPACE:
        raise ValueError("workspace")
    data: object = {}
    if os.path.lexists(folder / _BACKEND_FILE):
        try:
            data = json.loads(inputs.read_text(root, str(folder / _BACKEND_FILE), label="backend",
                                               missing_code="PATH_NOT_FOUND")[1])
        except (AvtError, RecursionError):
            raise ValueError("backend") from None
    if not isinstance(data, dict) or data.get("state_store"):
        raise ValueError("backend")
    backend = data.get("backend")
    if backend is None:
        backend = {"type": "local", "config": {}}
    kind, settings = (backend.get("type"), backend.get("config")) if isinstance(backend, dict) else (None, None)
    if not isinstance(settings, dict) or kind != "local" and kind not in list(_IDENTITY):
        raise ValueError("backend")
    if kind == "local":
        return _local_state(folder, workspace, settings.get("path"), settings.get("workspace_dir"))
    values = [settings.get(name) for name in _IDENTITY[kind]]
    if kind == "gcs" and isinstance(values[1], str) and values[1]:
        values[1] = posixpath.normpath(values[1]).rstrip("/")  # `a/b/` e `a/b` sono lo stesso percorso
    if not all(isinstance(value, str) and value for value in values):
        raise ValueError("backend")
    names = tuple(values)
    if kind == "http":
        values, names = _address(values[0])
    return _State((kind, *values, workspace), names)


def _address(url: str) -> tuple[tuple, tuple[str, ...]]:
    """(identità, testi in cui cercare un nome) di un indirizzo, senza le credenziali che può contenere."""
    parts = urlsplit(url)
    endpoint, _ = read_endpoint(parts._replace(netloc=parts.netloc.rpartition("@")[2]).geturl())
    if endpoint is None:
        raise ValueError("backend")
    return (endpoint, parts.path or "/", parts.query), (endpoint[1], parts.path, parts.query)


def _local_state(folder: Path, workspace: str, path, workspace_dir) -> _State:
    places = []
    for raw in (path or "terraform.tfstate", workspace_dir or "terraform.tfstate.d"):
        full = os.path.normpath(os.path.join(folder, raw)) if isinstance(raw, str) else ""
        if not full or full.startswith(("\\\\", "//")):  # un percorso di rete non si tocca
            raise ValueError("backend")
        places.append(os.path.normcase(os.path.realpath(full)))
    if workspace != "default":
        places.append(os.path.normcase(os.path.realpath(
            os.path.join(places[1], workspace, "terraform.tfstate"))))
    return _State(("local", places[0] if workspace == "default" else places[2]), places=tuple(places))


def _maybe_production(project: dict, env: str) -> bool:
    try:
        check_target(project, env)
    except AvtError as exc:
        if exc.code not in ("PRODUCTION_TARGET", "TARGET_NOT_ALLOWED"):
            raise
        return True
    return False


# ---------------------------------------------------------------- lettura dell'uscita

def _tool_error(reason: str, where: str | None = None) -> Detail:
    return Detail("TOOL_ERROR", "error", f"terraform: {reason}", where)


def _title(text) -> str:
    """Il titolo di una diagnosi, su una riga, senza credenziali né indirizzi. Quelli sulla lettura dello
    stato citano dove si trova: diventano un messaggio fisso."""
    if not isinstance(text, str) or not text.strip():
        return "errore senza titolo"
    text = " ".join(text.split())
    if _STATE_ERROR.search(text) and not _UNAVAILABLE.search(text):
        return _STATE_UNREAD
    return clip(redact(_URL.sub("<indirizzo>", text)))


def _place(target: _Target, diagnostic: dict) -> str | None:
    span = diagnostic.get("range")
    name = span.get("filename") if isinstance(span, dict) else None
    if not isinstance(name, str) or not name or "\x00" in name:
        address = diagnostic.get("address")
        return clip(redact(address)) if isinstance(address, str) else None
    path = os.path.relpath(os.path.normpath(target.folder / name), target.root).replace(os.sep, "/") \
        if os.path.splitdrive(name)[0] in ("", target.folder.drive) else name
    start = span.get("start")
    line = start.get("line") if isinstance(start, dict) else None
    return clip(path) + (f":{line}" if isinstance(line, int) else "")


def _plain(run: tools.ToolRun) -> str:
    return _ANSI.sub("", f"{run.stderr}\n{run.stdout}")


def _human_error(run: tools.ToolRun) -> str:
    """Il titolo del primo `Error: ...` di un'uscita non JSON: fino alla riga vuota, perché dopo vengono
    le righe di sorgente con i loro valori. Vuoto se non c'è."""
    rows = [row.replace("│", " ").strip() for row in _plain(run).splitlines()]
    start = next((n for n, row in enumerate(rows) if row.startswith("Error: ")), len(rows))
    title = itertools.takewhile(bool, rows[start:])
    return " ".join(title).removeprefix("Error: ")


def _unavailable(title: str) -> _Unavailable:
    return _Unavailable("not_run", [Detail(
        "PROVIDER_UNAVAILABLE", "warning", "Provider, moduli o backend non disponibili: serve "
        f"`terraform init`, che scarica dalla rete ({title})")])


def _diagnostics(target: _Target, found: list, code: str) -> list[Detail]:
    out = CappedDetails()
    for item in found:
        if isinstance(item, dict):
            error = item.get("severity") == "error"
            out.add(Detail(code if error else "TOOL_WARNINGS", "error" if error else "warning",
                           _title(item.get("summary")), _place(target, item)))
    return out.result()


class _Plan:
    """Il flusso di `plan -json`: modifiche, deriva, conteggi e diagnosi."""

    def __init__(self, target: _Target, run: tools.ToolRun):
        self.changes: list[tuple[str, str, str]] = []  # (indirizzo, azione, motivo)
        self.drift: list[tuple[str, str, str]] = []
        self.unread: list[str] = []
        summaries, diagnostics = [], []
        for row in run.stdout.splitlines():
            if not row.strip():
                continue
            try:
                event = json.loads(row)
            except (ValueError, RecursionError):
                event = None
            if not isinstance(event, dict):
                raise _Unavailable("error", [_tool_error("uscita che non è JSON")])
            kind = event.get("type")
            if kind in ("planned_change", "resource_drift"):
                self._change(self.changes if kind == "planned_change" else self.drift, event.get("change"))
            elif kind == "change_summary":
                summaries.append(event.get("changes"))
            elif kind == "diagnostic":
                diagnostics.append(event.get("diagnostic"))
            elif kind not in _EVENTS and not str(kind).startswith(_PROGRESS):
                self.unread.append(f"evento {clip(redact(str(kind)), 60)}")
        errors = [d for d in diagnostics if isinstance(d, dict) and d.get("severity") == "error"]
        if run.returncode not in (0, 2) or errors:
            for item in errors:
                if _UNAVAILABLE.search(str(item.get("summary"))):
                    raise _unavailable(_title(item.get("summary")))
            raise _Unavailable("error", _diagnostics(target, errors, "TOOL_ERROR") or [
                _tool_error(f"uscita {run.returncode} senza diagnosi")])
        self.warnings = _diagnostics(target, diagnostics, "TOOL_ERROR")
        self.count = Counter(action for _, action, _ in self.changes)
        self._compare(summaries)

    def _change(self, rows: list, change) -> None:
        change = change if isinstance(change, dict) else {}
        resource = change.get("resource")
        address = resource.get("addr") if isinstance(resource, dict) else None
        action, reason = change.get("action"), change.get("reason")
        if not isinstance(address, str) or not address or action not in _CHANGES:
            self.unread.append("modifica con risorsa o azione non riconosciuta")
            return
        shown = f" ({reason})" if isinstance(reason, str) and _REASON.fullmatch(reason) else ""
        rows.append((clip(redact(address)), action, shown))

    def _compare(self, summaries: list) -> None:
        """I conteggi dichiarati da Terraform devono coincidere con le modifiche lette."""
        replaced = self.count["replace"]
        expected = {"add": self.count["create"] + replaced, "change": self.count["update"],
                    "remove": self.count["delete"] + replaced}
        if len(summaries) != 1 or not isinstance(summaries[0], dict):
            self.unread.append("manca il riepilogo delle modifiche")
        elif any(summaries[0].get(key) != value for key, value in expected.items()):
            self.unread.append("i conteggi del riepilogo non coincidono con le modifiche elencate")

    def unread_details(self) -> list[Detail]:
        return [Detail("PLAN_NOT_READ", "warning", "Piano non letto per intero, controllalo a mano: "
                       + "; ".join(sorted(set(self.unread))[:10]))] if self.unread else []


# ---------------------------------------------------------------- comandi

def _guarded(work):
    """(stato, extra, rilievi) di un comando; `work` riceve l'extra da riempire. Gli avvisi sullo stato
    valgono per i comandi che lo leggono, cioè quelli con `approval`."""
    reads_state = "approval" in inspect.signature(work).parameters
    def call(root: Path, env: str, **options) -> tuple[str, dict, list[Detail]]:
        target = _Target(Path(root), env)
        extra, missing = target.extra(), target.missing()
        if missing:
            return "not_run", extra, missing
        try:
            status, details = work(target, extra, **options)
        except _Unavailable as stop:
            status, details = stop.status, stop.details
        return status, extra, cap_details([*(target.notes if reads_state else []), *details])
    call.__doc__ = work.__doc__
    return call


_PLAN = ["plan", "-json", "-input=false", "-lock=false", "-detailed-exitcode"]


def _keep(target: _Target, source: Path) -> dict:
    """Il piano salvato, con l'impronta nel nome. Contiene segreti in chiaro: solo in una cartella che
    git ignora."""
    folder = area_path(target.root, "stato") / "terraform"
    refused = ignored.ignored_folder(target.root, folder)
    if refused:
        raise AvtError(refused[0].code, "Piano non salvato, contiene segreti in chiaro: "
                       + refused[0].message, status="fail")
    data = source.read_bytes()
    if not data:
        raise _Unavailable("error", [_tool_error("il file del piano è vuoto")])
    digest = hashlib.sha256(data).hexdigest()
    kept = folder / f"{digest}.tfplan"
    mailbox.private_dir(folder)
    partial = mailbox.temporary(kept)
    try:
        with mailbox.open_private(partial) as handle:
            handle.write(data)
        mailbox.replace(partial, kept)
    finally:
        partial.unlink(missing_ok=True)
    saved = {"path": rel_posix(target.root, kept), "sha256": digest}
    return {**saved, "apply_line": f"{target.line('apply')} {digest}"} if target.reasons else saved


@_guarded
def plan(target: _Target, extra: dict, approval: str | None = None, save: bool = False):
    """Il piano delle modifiche di un ambiente. Distruzioni e sostituzioni sono avvisi, uno per risorsa."""
    extra.update(changes=None, plan=None)
    target.allow_reading(approval)
    with tempfile.TemporaryDirectory(prefix="avt-tf-") as folder:
        out = Path(folder) / "piano"
        if save:  # Terraform riscrive il file che trova e ne conserva i permessi
            mailbox.open_private(out).close()
        run = target.run([*_PLAN, *([f"-out={out}"] if save else [])])
        read = _Plan(target, run)
        if run.returncode == 0 and set(read.count) - {"noop", "read"}:
            read.unread.append("modifiche elencate con uscita 0")
        details = [Detail("PLAN_DESTROYS_RESOURCES", "warning", f"Risorsa {_DESTRUCTIVE[action]}{reason}", address)
                   for address, action, reason in read.changes if action in _DESTRUCTIVE]
        if len(details) > MAX_DETAILS - len(target.notes):
            read.unread.append(f"{len(details)} risorse distrutte, più di quante l'elenco ne mostri")
        extra["changes"] = dict(sorted(read.count.items()))
        if save and run.returncode == 2 and not read.unread:
            extra["plan"] = _keep(target, out)
    details = [*read.unread_details(), *details, *read.warnings]
    return "not_run" if read.unread else "pass", details


@_guarded
def drift(target: _Target, extra: dict, approval: str | None = None):
    """Differenze tra lo stato e le risorse reali. Uno stato vuoto non è assenza di deriva."""
    extra["resources"] = None
    target.allow_reading(approval)
    listed = target.run(["state", "list", "-no-color"])
    if listed.returncode != 0 and not _NO_STATE.search(_plain(listed)):
        title = _human_error(listed)
        if _UNAVAILABLE.search(title):
            raise _unavailable(_title(title))
        raise _Unavailable("error", [_tool_error(_title(title) if title else _STATE_UNREAD)])
    rows = [row for row in listed.stdout.splitlines() if row.strip()] if listed.returncode == 0 else []
    extra["resources"] = sum(not _DATA.match(row) for row in rows)
    if not extra["resources"]:
        return "not_run", [Detail("STATE_EMPTY", "warning", "Lo stato non contiene risorse: non c'è niente da "
                                  "confrontare. Se l'ambiente esiste, il backend o il workspace è un altro")]
    run = target.run([*_PLAN, "-refresh-only"])
    read = _Plan(target, run)
    # un `move` è un cambio di indirizzo nel codice, non una modifica fatta fuori
    found = [Detail("DRIFT_DETECTED", "error", {"delete": "Risorsa eliminata fuori dal codice"}.get(
        action, f"Risorsa modificata fuori dal codice ({action})"), address)
        for address, action, _ in read.drift if action not in ("move", "noop")]
    if run.returncode == 2 and not found:
        found = [Detail("DRIFT_DETECTED", "error", "Terraform segnala una differenza (uscita 2) senza dire su quale "
                        "risorsa: leggila con `terraform plan -refresh-only`")]
    status = "fail" if found else "not_run" if read.unread else "pass"
    return status, [*found, *read.unread_details(), *read.warnings]


@_guarded
def validate(target: _Target, extra: dict, allow_download: bool = False):
    """`init -backend=false` in una cartella dati temporanea e poi `validate`. Non legge lo stato. Senza
    `allow_download` usa solo i provider già in `.terraform/` dell'ambiente."""
    with tempfile.TemporaryDirectory(prefix="avt-tf-", ignore_cleanup_errors=True) as folder:
        env, options = {"TF_DATA_DIR": str(Path(folder) / "dati")}, []
        if not allow_download:
            env.update(_OFFLINE)
            local = target.folder / ".terraform" / "providers"
            empty = Path(folder) / "vuota"
            empty.mkdir()
            options = [f"-plugin-dir={local if local.is_dir() else empty}"]
        init = target.run(["init", "-backend=false", "-input=false", "-no-color", "-lockfile=readonly", *options],
                          env, state=False)
        title = _human_error(init)
        if init.returncode != 0 and _UNAVAILABLE.search(title):
            raise _unavailable(_title(title))
        run = target.run(["validate", "-json"], env, state=False)
    try:
        data = json.loads(run.stdout)
    except (ValueError, RecursionError):
        data = None
    found = data.get("diagnostics") if isinstance(data, dict) else None
    details = _diagnostics(target, found if isinstance(found, list) else [], "VALIDATE_ERROR")
    errors = any(d.severity == "error" for d in details)
    valid = data.get("valid") if isinstance(data, dict) else None
    if valid is True and run.returncode == 0 and init.returncode == 0 and not errors:
        return "pass", details
    if valid is False and run.returncode == 1 and errors:
        return "fail", details
    return "error", [_tool_error(f"init non riuscito: {_title(title)}" if init.returncode else
                                 "esito di validate illeggibile o incoerente")]


# ---------------------------------------------------------------- riepiloghi

_STOPPED = {"error": "Terraform non ha dato un esito", "not_run": "Controllo non eseguito o incompleto"}


def plan_summary(status: str, extra: dict) -> str:
    changes = extra.get("changes")
    if changes is None:
        return _STOPPED.get(status, "Nessun piano")
    text = ", ".join(f"{n} {name}" for name, n in changes.items()) or "nessuna modifica alle risorse"
    lost = changes.get("delete", 0) + changes.get("replace", 0)
    return ((f"ATTENZIONE, il piano DISTRUGGE {lost} risorse: " if lost else "Piano: ") + text
            + ("" if status == "pass" else " (piano non letto per intero)"))


def drift_summary(status: str, extra: dict, details: list[Detail]) -> str:
    if status == "fail":
        return f"Deriva rilevata ({sum(d.code == 'DRIFT_DETECTED' for d in details)} rilievi)"
    return (f"Nessuna deriva sulle {extra['resources']} risorse dello stato" if status == "pass"
            else _STOPPED[status])


def validate_summary(status: str) -> str:
    return {"pass": "Configurazione valida", "fail": "Configurazione non valida"}.get(status) or _STOPPED[status]
