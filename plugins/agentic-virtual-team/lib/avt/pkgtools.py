"""Gestori di pacchetti: come si lanciano senza eseguire codice di terzi (M3, Review Focus 1).

- npm: `--ignore-scripts` in ogni comando che può installare, ripetuto nell'ambiente perché valga
  anche per i processi npm avviati da npm (dipendenze git).
- uv: `--no-build` vieta la compilazione dei sorgenti di terzi, ma uv compila lo stesso il progetto e
  le cartelle locali quando i loro metadati non sono scritti in `pyproject.toml`: in quel caso
  (`uv_refusal`) non si lancia. Nessuna versione di Python si scarica.
- poetry: `check` legge soltanto, senza plugin. Per risolvere le versioni poetry può compilare dei
  sorgenti e non c'è un modo di vietarlo: gli aggiornamenti non si fanno.
- cargo: `metadata` e `update` non compilano, quindi nessun `build.rs`; lanciano però `rustc`.
- go: i comandi `go mod`, `go list -m` e `go get -d` non compilano; `GOTOOLCHAIN=local` evita di
  scaricare e lanciare un'altra versione di Go.

Un file di configurazione del progetto (`.npmrc`, `.cargo/config.toml`, `.python-version`...) può
indicare un programma da lanciare o un'altra cartella di lavoro: `refusal` lo rifiuta. Rifiuta anche i
percorsi che escono dal progetto: su Windows aprirne uno di rete manda le credenziali a quel server. Le variabili
d'ambiente che spostano il lavoro altrove si tolgono (`moved_variables`)."""

import json
import os
import posixpath
import re
import shutil
import stat
import tempfile
from pathlib import Path
from urllib.parse import unquote

from avt import deps, inputs, tools
from avt.errors import AvtError
from avt.links import is_link
from avt.redact import redact
from avt.result import Detail, Status
from avt.text import clip

TIMEOUT_S = 600.0
_SHARED_TEMP = os.name != "nt"  # la cartella temporanea di sistema è di tutti gli utenti
_stat = os.lstat
ENV = {"npm_config_ignore_scripts": "true", "npm_config_update_notifier": "false",
       "UV_NO_BUILD": "1", "UV_PYTHON_DOWNLOADS": "never", "GOTOOLCHAIN": "local", "NO_COLOR": "1",
       "CARGO_TERM_COLOR": "never", "POETRY_NO_INTERACTION": "1", "RUSTUP_AUTO_INSTALL": "0",
       "GOWORK": "off", "POETRY_VIRTUALENVS_IN_PROJECT": "false"}
# variabili che cambiano progetto, cartella o significato dei comandi lanciati qui
_MOVING = frozenset({
    "UV_PROJECT", "UV_PROJECT_ENVIRONMENT", "UV_WORKING_DIR", "UV_WORKING_DIRECTORY", "UV_FROZEN",
    "UV_LOCKED", "UV_NO_SYNC", "GOFLAGS", "GOWORK", "GO111MODULE",
    "VIRTUAL_ENV", "CONDA_PREFIX"})
_NPM_MOVING = frozenset({
    "prefix", "local_prefix", "location", "global", "workspace", "workspaces", "include_workspace_root",
    "dry_run", "package_lock", "package_lock_only", "omit", "only", "production", "save"})
# chiavi di `.npmrc` che lanciano un programma, caricano codice o spostano il lavoro
_NPMRC_REFUSED = frozenset({
    "git", "script-shell", "shell", "node-options", "editor", "viewer", "browser", "init-module",
    "init.module", "onload-script", "node-gyp", "python", "prefix", "local-prefix", "global", "location",
    "globalconfig", "userconfig"})
_PYTHON_REQUEST = re.compile(r"[A-Za-z0-9._+@<>=,~!* -]{1,100}")
_TAIL_WINDOW = 65536
# un percorso di rete: due barre, anche miste, seguite da un nome; `**//x` è un glob, `\??\` è di Windows
_NET_PATH = re.compile(r"(?<![*\\/])[\\/]{2,}(?=[^\s\\/*,|)\]}\"'])|[\\/]\?\?[\\/]")
# lo stesso all'inizio di un percorso, dopo aver tolto ciò che può valere un testo vuoto
_NET_START = re.compile(r"(?:^|[\s=,:;@|({\"'])[\\/]{2,}(?=[^\s\\/*,|)\]}\"'])")
_EMPTY = re.compile(r"\$\{[^{}]*\}|\$\w+|\{,+\}")
# un indirizzo con uno schema noto; `file:` non c'è: su Windows apre anche percorsi di rete
_URL = re.compile(
    r"(?<![a-z0-9+.-])(?:[a-z0-9.]+\+)*(?:https?|ssh|git|npm|docker(?:-image)?|oci|wss?|ftps?|s3|gs|tcp|udp"
    r"|unix|npipe|(?:postgres(?:ql)?|mysql|mariadb|mongodb|sqlite|mssql|redis|rediss|amqps?)(?:\+[a-z0-9]+)?"
    r"|nats|kafka|smtps?|ldaps?)://(?:[^\s,{}$]|\$\{\w+\})*", re.I)
_INTEGRITY = re.compile(r"sha[0-9]+-[A-Za-z0-9+/]+={0,2}")
# campi descrittivi di un manifest: nessun gestore li apre come percorsi
_PROSE = frozenset({"scripts", "description", "homepage", "repository", "documentation", "author", "authors",
                    "funding", "bugs", "keywords", "urls", "deprecated", "//"})
_LOCAL_PREFIX = re.compile(r"(?:file|link):", re.I)
_NPMRC_HOST = re.compile(r"//[^\s\\]*(?=:[\w-]+$)")  # `//registro/:_authToken`: un indirizzo, non un percorso
_NPMRC_SECRET = re.compile(r"(?:^|:)(?:_auth|_authtoken|_password|username|email)$")
_DRIVE = re.compile(r"[A-Za-z]:")
_GO_TARGET = re.compile(r"=>\s*(\S+)")
_NETWORK = re.compile(
    r"ENOTFOUND|ECONNREFUSED|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENETUNREACH|ENOTCACHED"
    r"|no such host|could not resolve host|name or service not known|temporary failure in name"
    r"|dns error|failed to lookup address|connection refused|network is unreachable|i/o timeout"
    r"|error sending request|spurious network error|failed to connect to|connection timed out"
    r"|all attempts to connect|getaddrinfo failed", re.I)
_BUILD = re.compile(r"building source distributions is disabled|marked as `?--no-build`?"
                    r"|no-build|requires building", re.I)
_SPACES = re.compile(r"\s+")


def text_of(run: tools.ToolRun) -> str:
    return f"{run.stderr}\n{run.stdout}"


def tail(run: tools.ToolRun, limit: int = 180) -> str:
    """Le ultime parole dello strumento su una riga: un dato, solo per capire il guasto."""
    text = redact((run.stderr.strip() or run.stdout.strip())[-_TAIL_WINDOW:])
    return deps._show(_SPACES.sub(" ", text[-limit:]).strip())


def broken(run: tools.ToolRun, name: str, where: str | None = None,
           timeout_s: float = TIMEOUT_S) -> Detail | None:
    """Il comando non ha dato una risposta: assente, scaduto, non avviato, interrotto o senza rete."""
    if run.missing:
        return Detail("TOOL_NOT_INSTALLED", "warning",
                      f"{name} non installato: controllo non eseguito", where)
    if run.timed_out:
        return Detail("TOOL_TIMEOUT", "error", f"{name} oltre {timeout_s:g} secondi", where)
    if run.returncode is None or run.returncode < 0:
        return Detail("TOOL_ERROR", "error",
                      f"{name} non avviato o interrotto: {tail(run) or 'motivo ignoto'}", where)
    if run.returncode and _NETWORK.search(text_of(run)):
        return Detail("REGISTRY_UNREACHABLE", "warning",
                      f"{name}: registro dei pacchetti non raggiungibile, controllo non eseguito",
                      where)
    return None


def needs_build(run: tools.ToolRun) -> bool:
    """uv si è fermato perché avrebbe dovuto compilare un sorgente."""
    return bool(run.returncode) and _BUILD.search(text_of(run)) is not None


def execute(argv: list[str], root: Path, directory: str, project: dict | None = None,
            timeout_s: float = TIMEOUT_S, env: dict | None = None,
            cwd: Path | None = None) -> tools.ToolRun:
    """Lancia un gestore nella cartella `directory` del progetto; `tools.<nome>` di project.yaml
    sostituisce il programma, `env` aggiunge variabili, `cwd` è un'altra cartella di lavoro."""
    name = argv[0]
    command = tools.declared_command(name, project) or [name]
    if ("/" in command[0] or "\\" in command[0]) and not os.path.isabs(command[0]):
        command[0] = tools.resolve(command[0], root) or str(Path(root) / command[0])
    cwd = cwd or (Path(root) / directory if directory != "." else Path(root))
    own = env or {}
    env = {**moved_variables(), **ENV, **own}
    if name != "uv" or "UV_PROJECT_ENVIRONMENT" in own:
        return tools.run(command + argv[1:], cwd, timeout_s, env)
    # uv lancia l'interprete di `.venv`, che può venire dal repository: gli si dà una cartella vuota
    temp = private_temp(root, "avt-uv-")
    try:
        env["UV_PROJECT_ENVIRONMENT"] = str(temp / "env")
        return tools.run(command + argv[1:], cwd, timeout_s, env)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def private_temp(root: Path, prefix: str) -> Path:
    """Una cartella temporanea nuova, fuori dal progetto `root`, che nessun altro utente può preparare.
    cargo, uv, npm e git cercano la configurazione anche nelle cartelle sopra: sotto `/tmp`, dove tutti
    scrivono, chiunque può farne trovare una. Su Windows quella di sistema è già dell'utente; altrove si
    usa `avt` nella cache dell'utente. Chi chiama la toglie."""
    if not _SHARED_TEMP:
        return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix)))
    cache = os.environ.get("XDG_CACHE_HOME", "")
    folder = Path(os.path.realpath(cache if os.path.isabs(cache) else Path.home() / ".cache")) / "avt"

    def unsafe(path: Path, reason: str) -> AvtError:
        return AvtError("ENV_NOT_READY", f"Cartella temporanea non sicura: {clip(str(path))} {reason}. "
                        "Correggila o imposta XDG_CACHE_HOME", "not_run")

    base = Path(os.path.realpath(root))
    if base == folder or base in folder.parents:
        raise unsafe(folder, "è dentro il progetto")
    try:
        for path in (*reversed(folder.parents), folder):
            if not os.path.lexists(path):
                path.mkdir(mode=0o700, exist_ok=True)
            if is_link(path):
                raise unsafe(path, "è un collegamento")
            info = _stat(path)
            if info.st_uid != _uid() and (path == folder or info.st_uid != 0):
                raise unsafe(path, "è di un altro utente")
            if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                raise unsafe(path, "è scrivibile da altri utenti")
        return Path(tempfile.mkdtemp(prefix=prefix, dir=folder))
    except OSError as exc:
        raise unsafe(folder, f"non si può usare ({type(exc).__name__})") from None


def _uid() -> int:
    return os.getuid()


def moved_variables() -> dict[str, None]:
    """Le variabili presenti che porterebbero i gestori a lavorare altrove, da togliere."""
    return {name: None for name in os.environ if name.upper() in _MOVING or (
        name.lower().startswith("npm_config_")
        and name.lower().removeprefix("npm_config_").replace("-", "_") in _NPM_MOVING)}


# codici che da soli decidono l'esito; ogni altro errore è un `fail`
_ERROR_CODES = frozenset({"TOOL_ERROR", "TOOL_TIMEOUT"})
NOT_RUN = deps.NOT_RUN_CODES | {"TOOL_NOT_INSTALLED", "REGISTRY_UNREACHABLE", "UNSAFE_COMMAND",
                                "WALK_TRUNCATED", "NO_PACKAGE_SOURCES", "UPDATE_UNSUPPORTED",
                                "ENV_NOT_READY", "PARSE_ERROR", "ADVISORY_EXCEPTIONS"}


def verdict(details: list[Detail]) -> Status:
    """`fail` se c'è un problema trovato, `error` se uno strumento si è guastato, `not_run` se
    qualcosa non si è potuto controllare, `pass` altrimenti."""
    errors = [d.code for d in details if d.severity == "error"]
    if any(code not in _ERROR_CODES for code in errors):
        return Status.FAIL
    if errors:
        return Status.ERROR
    return Status.NOT_RUN if any(d.code in NOT_RUN for d in details) else Status.PASS


# ---------------------------------------------------------------- configurazioni che lanciano programmi
def refusal(root: Path, eco: deps.Ecosystem, tool: str) -> str | None:
    """Perché `tool` non si lancia in questo progetto: un suo file farebbe partire un programma del
    progetto o un sistema di build. `None` se si può."""
    check = {"npm": _npm_refusal, "uv": uv_refusal, "poetry": _poetry_refusal,
             "cargo": _cargo_refusal}.get(tool)
    root = Path(root)
    return (check(root, eco) if check else None) or _stray(root, eco, tool)


# ---------------------------------------------------------------- percorsi scritti nei file del progetto
def inside(folder: str, path) -> str | None:
    """`path`, scritto in un file della cartella `folder`, relativo alla radice (`""` la radice); `None`
    se non è un percorso relativo semplice dentro il progetto. Guarda solo il testo: aprire un percorso
    di rete, anche solo per sapere se esiste, contatterebbe quel server."""
    if not isinstance(path, str) or path.startswith(("/", "~")) or any(c in path for c in "\\:\0"):
        return None
    if any(part.endswith((" ", ".")) and part not in (".", "..") for part in path.split("/")):
        return None  # Windows toglie punti e spazi finali: `.. ` è `..`
    joined = posixpath.normpath(posixpath.join(folder, path))
    if joined.split("/")[0] == ".." or joined.startswith("/"):
        return None
    return "" if joined == "." else joined


def names_network(data) -> bool:
    """Un testo o una chiave di `data`, a qualunque profondità, contiene un percorso di rete. È l'unica
    regola: non dipende dal campo, perché ogni gestore ne apre di diversi."""
    return any(_network(text) for _, text in _strings(data))


def _network(text: str) -> bool:
    if not re.search(r"[\\/%]", text) or all(_INTEGRITY.fullmatch(part) for part in text.split()):
        return False
    for plain in {text, unquote(text)}:
        if (_NET_PATH.search(_URL.sub(" ", plain))
                or _NET_START.search(_URL.sub(" ", _EMPTY.sub("", plain)))):
            return True
    return False


def _without_prose(base: str, data: dict) -> dict:
    """Il documento senza i campi descrittivi, tolti solo dove descrivono il pacchetto: più a fondo lo
    stesso nome può essere quello di una dipendenza."""
    def trim(table):
        return {k: v for k, v in table.items() if k not in _PROSE} if isinstance(table, dict) else table

    data = trim(data) if base == "package.json" else dict(data)
    if isinstance(data.get("packages"), dict):  # lockfile di npm
        data["packages"] = {k: trim(v) for k, v in data["packages"].items()}
    for key in ("package", "project"):
        data[key] = trim(data.get(key))
    for outer, inner in (("workspace", "package"), ("tool", "poetry")):
        if isinstance(data.get(outer), dict):
            data[outer] = {**data[outer], inner: trim(data[outer].get(inner))}
    return data


def _strings(data):
    """(chiave, testo) di ogni testo di un documento, anche in lista; le chiavi come `("", chiave)`.
    Ogni contenitore si visita una volta: gli alias YAML possono ripeterlo."""
    pending, seen = [("", data)], set()
    while pending:
        key, value = pending.pop()
        if isinstance(value, str):
            yield key, value
        elif isinstance(value, (dict, list)) and id(value) not in seen:
            seen.add(id(value))
            if isinstance(value, dict):
                yield from (("", k) for k in value if isinstance(k, str))
                pending += [(k, v) for k, v in value.items()]
            else:
                pending += [(key, v) for v in value]


_NPM_LOCAL = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "overrides")


def _npm_paths(name: str, data: dict):
    """I percorsi locali di un `package.json` o del lockfile."""
    if name == "package.json":
        yield from (v.removeprefix("!") for _, v in _strings(data.get("workspaces")))
        values = [v for section in _NPM_LOCAL for _, v in _strings(data.get(section))]
    else:
        packages = data.get("packages") if isinstance(data.get("packages"), dict) else {}
        yield from packages
        yield from (e["resolved"] for e in packages.values()
                    if isinstance(e, dict) and e.get("link") and isinstance(e.get("resolved"), str))
        values = []
    for value in values:
        value = value.strip()
        path = _LOCAL_PREFIX.sub("", value, count=1) if _LOCAL_PREFIX.match(value) else value
        if path != value or path.startswith((".", "/", "\\", "~/")) or _DRIVE.match(path):
            yield path if "%" not in path else None  # npm decodifica `%5C`


def _toml_paths(name: str, data: dict):
    """I percorsi locali di un `Cargo.toml` o delle dipendenze di un `pyproject.toml`."""
    if name == "Cargo.toml":
        keys = {"path", "members", "default-members", "workspace"}
    else:
        tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
        data, keys = {k: tool.get(k) for k in ("poetry", "uv")}, {"path", "file", "members"}
    yield from (value for key, value in _strings(data) if key in keys)


def _go_paths(text: str):
    for line in text.split("\n"):
        for target in _GO_TARGET.findall(line):
            if "\\" in target:
                yield None  # rete, o una sequenza come `\x5c` tra virgolette
            elif (target := target.strip("\"`")).startswith((".", "/")) or _DRIVE.match(target):
                yield target


def _stray(root: Path, eco: deps.Ecosystem, tool: str) -> str | None:
    """Un percorso fuori dal progetto che il gestore aprirebbe. Segue le cartelle locali nominate,
    anche quelle che la scansione salta (`vendor`)."""
    name = {"npm": "package.json", "cargo": "Cargo.toml", "uv": "pyproject.toml",
            "poetry": "pyproject.toml", "go": "go.mod"}.get(tool)
    if name is None:
        return None
    pending = [m for e in deps.scan(root)[0] if e.name == eco.name for m in e.manifests
               if posixpath.basename(m) == name]
    pending += eco.lockfiles if tool != "go" else []
    pending += [posixpath.join(folder, extra) for folder in _above(eco.directory)
                for extra in {"uv": ("uv.toml",), "poetry": ("poetry.toml",)}.get(tool, ())]
    seen: set[str] = set()
    while pending:
        file = posixpath.normpath(pending.pop())
        if file in seen:
            continue
        seen.add(file)
        try:
            text = _text(root, file)
            if text is None:
                continue
            data = _parsed(file, text)
        except AvtError:
            return f"{clip(file)} non si legge"
        base = posixpath.basename(file)
        if names_network(_without_prose(base, data)):
            return f"{clip(file)} nomina un percorso di rete"
        paths = (_go_paths(text) if tool == "go" else _npm_paths(base, data) if tool == "npm"
                 else _toml_paths(base, data) if base == name else ())
        for path in paths:
            local = inside(posixpath.dirname(file), path)
            if local is None:
                return f"{clip(file)} nomina un percorso fuori dal progetto ({clip(str(path))})"
            if tool != "go" and "*" not in local:
                pending.append(posixpath.join(local, name))
    return None


def _parsed(file: str, text: str) -> dict:
    """Il documento, `{}` per go.mod; `AvtError` se non è un oggetto leggibile."""
    if file.endswith("go.mod"):
        return {}
    try:
        if file.endswith(".json"):
            data = json.loads(text)
        else:
            data = None if deps.tomllib is None or deps._has_long_key(text) else deps.tomllib.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise AvtError("INPUT_INVALID", f"{clip(file)} non si legge", "fail")
    return data


def _above(directory: str) -> list[str]:
    """`directory` e le cartelle sopra, fino alla radice del progetto (`""`)."""
    folder = "" if directory == "." else directory
    out = [folder]
    while folder:
        folder = posixpath.dirname(folder)
        out.append(folder)
    return out


def _text(root: Path, file: str) -> str | None:
    """Il testo di un file, `None` se non c'è; solleva `AvtError` se c'è ma non si legge."""
    try:
        return inputs.read_text(root, file, label=clip(file), missing_code="INPUT_NOT_FOUND")[1]
    except AvtError as exc:
        if exc.code == "INPUT_NOT_FOUND":
            return None
        raise


def _npm_refusal(root: Path, eco: deps.Ecosystem) -> str | None:
    """npm legge il `.npmrc` della radice del workspace, che può stare in una cartella sopra."""
    return next((r for folder in _above(eco.directory)
                 if (r := _npmrc_refusal(root, posixpath.join(folder, ".npmrc")))), None)


def _npmrc_refusal(root: Path, file: str) -> str | None:
    try:
        text = _text(root, file) or ""
    except AvtError:
        return f"{clip(file)} non si legge"
    for line in text.split("\n"):
        if line.strip()[:1] in ("", ";", "#"):
            continue
        key, value = (_ini(part) for part in line.partition("=")[::2])
        key = key.removesuffix("[]").lower()
        if names_network(_NPMRC_HOST.sub("", key)) or (not _NPMRC_SECRET.search(key) and names_network(value)):
            return f"{clip(file)} nomina un percorso di rete"
        # `${X}` in una chiave la rende imprevedibile; nelle chiavi `//registro/:` non lancia nulla
        if key in _NPMRC_REFUSED or ("${" in key and key[:1] != "/"):
            return f"{clip(file)} imposta {clip(key)}, che lancia un programma o cambia cartella"
    return None


def _ini(text: str) -> str:
    """Una chiave o un valore come li legge npm: tra virgolette doppie valgono gli escape di JSON."""
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] == '"':
        try:
            return str(json.loads(text))
        except (ValueError, RecursionError):
            pass
    return text.strip("\"'").strip()


def _cargo_refusal(root: Path, eco: deps.Ecosystem) -> str | None:
    for folder in _above(eco.directory):
        for name in (".cargo/config.toml", ".cargo/config", "rust-toolchain.toml", "rust-toolchain"):
            file = posixpath.join(folder, name)
            try:
                if _text(root, file) is None:
                    continue
            except AvtError:
                return f"{clip(file)} non si legge"
            data = _toml(root, file)
            if data is None:
                if name == "rust-toolchain" and _plain_toolchain(root, file):
                    continue
                return f"{clip(file)} non si legge"
            if name.startswith("rust-toolchain"):
                toolchain = data.get("toolchain")
                if not isinstance(toolchain, dict) or "path" in toolchain:
                    return f"{clip(file)} indica un compilatore del progetto"
            elif names_network(data):
                return f"{clip(file)} nomina un percorso di rete"
            elif key := _starting_key(data):
                return f"{clip(file)} imposta {clip(key)}, che lancia un programma"
    return None


def _plain_toolchain(root: Path, file: str) -> bool:
    try:
        return re.fullmatch(r"\s*[A-Za-z0-9._-]{1,100}\s*", _text(root, file) or "") is not None
    except AvtError:
        return False


def _starting_key(data: dict) -> str | None:
    """Una chiave di `.cargo/config.toml` che sceglie il compilatore, chi dà le credenziali o altri
    file di configurazione."""
    pending = [data]
    while pending:
        for key, value in pending.pop().items():
            if key.startswith("rustc") or "credential" in key or key == "include":
                return key
            if isinstance(value, dict):
                pending.append(value)
    return None


def _poetry_refusal(root: Path, eco: deps.Ecosystem) -> str | None:
    for file in eco.manifests:
        if posixpath.basename(file) == "pyproject.toml":
            tool = (_toml(root, file) or {}).get("tool")
            poetry = tool.get("poetry") if isinstance(tool, dict) else None
            if isinstance(poetry, dict) and poetry.get("requires-plugins"):
                return f"{clip(file)} chiede dei plugin di poetry"
    return None


# ---------------------------------------------------------------- uv
def uv_refusal(root: Path, eco: deps.Ecosystem) -> str | None:
    """Perché uv eseguirebbe codice locale anche con `--no-build`: un progetto locale con metadati
    calcolati, una sorgente locale da compilare, un interprete indicato con un percorso. `None` se
    tutti i `pyproject.toml` locali, anche quelli non ancora nel lockfile, sono scritti per intero."""
    for folder in _above(eco.directory):
        for name in (".python-version", ".python-versions"):
            file = posixpath.join(folder, name)
            try:
                lines = [x for x in (_text(root, file) or "").split("\n") if x.strip()[:1] not in ("", "#")]
            except AvtError:
                return f"{clip(file)} non si legge"
            if not all(_PYTHON_REQUEST.fullmatch(x.strip()) for x in lines):
                return f"{clip(file)} indica un interprete con un percorso"
    pending = [posixpath.dirname(m) for m in eco.manifests if m.endswith("pyproject.toml")]
    for lock in eco.lockfiles:
        if posixpath.basename(lock) != "uv.lock":
            continue
        data = _toml(root, lock)
        if data is None:
            return f"{clip(lock)} non si legge"
        base = posixpath.dirname(lock)
        for entry in data.get("package", []) if isinstance(data.get("package"), list) else []:
            source = entry.get("source") if isinstance(entry, dict) else None
            for key in ("editable", "directory", "virtual"):
                local = source.get(key) if isinstance(source, dict) else None
                if isinstance(local, str):
                    if inside(base, local) is None:
                        return f"{clip(lock)} nomina un percorso fuori dal progetto"
                    pending.append(posixpath.join(base, local))
    seen: set[str] = set()
    while pending:
        folder = posixpath.normpath(pending.pop() or ".")
        if folder in seen:
            continue
        seen.add(folder)
        path = posixpath.normpath(posixpath.join(folder, "pyproject.toml"))
        data = _toml(root, path)
        reason, sources = _built(data)
        if reason:
            return f"{clip(path)} {reason}"
        for local in sources:
            if inside(folder if folder != "." else "", local) is None:
                return f"{clip(path)} nomina un percorso fuori dal progetto ({clip(local)})"
            if not local.endswith(".whl"):  # un altro archivio si compilerebbe: non ha pyproject
                pending.append(posixpath.join(folder, local))
    return None


def _built(data: dict | None) -> tuple[str | None, list[str]]:
    """(perché leggere i metadati di questo `pyproject.toml` richiede una build, percorsi locali che
    nomina)."""
    data = data or {}
    tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
    uv = tool.get("uv") if isinstance(tool.get("uv"), dict) else {}
    project = data.get("project")
    if project is None and isinstance(uv.get("workspace"), dict):
        project = {"dependencies": []}  # radice virtuale: non è un pacchetto, non si compila
    if not isinstance(project, dict):
        return "non ha una tabella project leggibile", []
    if project.get("dynamic"):
        return "ha metadati calcolati durante la build (project.dynamic)", []
    if "poetry" in tool and "dependencies" not in project:
        return "ha le dipendenze solo in tool.poetry: uv le chiede al sistema di build", []
    listed = [project.get("dependencies"), uv.get("dev-dependencies")]
    for table in (project.get("optional-dependencies"), data.get("dependency-groups")):
        listed += table.values() if isinstance(table, dict) else []
    if any(isinstance(d, str) and re.search(r"@\s*file:", d)
           for group in listed if isinstance(group, list) for d in group):
        return "ha una dipendenza file: che uv compilerebbe", []
    sources = uv.get("sources") if isinstance(uv.get("sources"), dict) else {}
    paths = []
    for value in sources.values():
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, dict) and "path" in item:
                paths.append(str(item["path"]))
    return None, paths


def _toml(root: Path, file: str) -> dict | None:
    if deps.tomllib is None:
        return None
    try:
        text = inputs.read_text(root, file, label=clip(file), missing_code="INPUT_NOT_FOUND",
                                errors="strict")[1]
        return None if deps._has_long_key(text) else deps.tomllib.loads(text)
    except (AvtError, ValueError, RecursionError):
        return None
