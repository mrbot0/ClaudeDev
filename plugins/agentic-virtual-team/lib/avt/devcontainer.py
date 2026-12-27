"""`devcontainer-build.py`: costruisce il devcontainer del progetto e ne prova l'avvio (05 §5.7).

Costruire e avviare esegue ciò che il progetto dichiara: il Dockerfile, le `features`, i comandi del
ciclo di vita e, **sulla macchina dell'utente**, `initializeCommand`. `inspect` elenca ciò che tocca la
macchina senza lanciare niente. La prova usa un contenitore (o un progetto Compose) proprio, con
un'etichetta casuale, e alla fine toglie solo quello: il contenitore di lavoro dell'utente non si
tocca."""

import json
import os
import posixpath
import re
import uuid
from pathlib import Path

import yaml

from avt import inputs, jsonc, lockverify, pkgtools, tools
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail, Status
from avt.text import clip

TIMEOUT_S = 1800.0
SHORT_TIMEOUT_S = 60.0
_MAX_CONFIGS = 200
_ID = re.compile(r"[0-9a-f]{6,64}")
# le features comuni e note; ogni altra si mostra
_FEATURE = re.compile(r"ghcr\.io/devcontainers/features/(?:common-utils|git|github-cli|node|python|go|java"
                      r"|rust|dotnet|php|ruby)(?:[:@][A-Za-z0-9.:_-]{1,100})?")
_HOST_VARIABLE = re.compile(r"\$\{(?:localEnv|env):([^}:\n]{1,200})")
_PIECE = 1500  # un valore lungo si mostra a pezzi, mai tagliato
_MAX_PIECES = 50


def find(root: Path) -> str | None:
    """Il file del devcontainer, nell'ordine della specifica. Più file nelle sottocartelle ->
    `INPUT_INVALID`: la scelta è dell'utente."""
    folder = root / ".devcontainer"
    present = os.path.lexists(folder)
    if present:  # prima di guardarci dentro: può essere un collegamento
        inputs.resolve(root, ".devcontainer", kind="dir", label=".devcontainer",
                       missing_code="INPUT_NOT_FOUND")
    for name in (".devcontainer/devcontainer.json", ".devcontainer.json"):
        if os.path.lexists(root / name):
            return name
    if not present:
        return None
    found = []
    with os.scandir(folder) as entries:
        for index, entry in enumerate(entries):
            if index >= _MAX_CONFIGS:
                break
            path = f".devcontainer/{entry.name}/devcontainer.json"
            if not tools.is_link(folder / entry.name) and os.path.lexists(root / path):
                found.append(path)
    if len(found) > 1:
        raise AvtError("INPUT_INVALID", "Più configurazioni in .devcontainer/: lascia quella da usare "
                       f"in .devcontainer/devcontainer.json ({clip(', '.join(sorted(found)))})", "fail")
    return found[0] if found else None


def _load(root: Path, file: str) -> dict:
    text = inputs.read_text(root, file, label="devcontainer.json", missing_code="INPUT_NOT_FOUND")[1]
    try:
        data = jsonc.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise AvtError("INPUT_INVALID", f"{clip(file)} non è un oggetto JSON valido", "fail")
    return data


def _text(value) -> str:
    return redact(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))


def _outside(folder: str, path) -> bool:
    """`path`, relativo a `folder`, esce dalla radice del progetto o non si può dire."""
    if not isinstance(path, str) or "${" in path:
        return True
    return pkgtools.inside(folder, path) is None


def _build(data: dict) -> dict:
    return data["build"] if isinstance(data.get("build"), dict) else {}


def _paths(data: dict) -> list[tuple[str, object]]:
    """(campo, valore) dei file e delle cartelle che la costruzione apre sulla macchina."""
    build, compose = _build(data), data.get("dockerComposeFile")
    found = [("build.context", build.get("context")), ("context", data.get("context")),
             ("build.dockerfile", build.get("dockerfile")), ("dockerFile", data.get("dockerFile"))]
    found += [("dockerComposeFile", c) for c in (compose if isinstance(compose, list) else [compose])]
    return [(name, value) for name, value in found if value is not None]


def _refusal(root: Path, data: dict, file: str) -> str | None:
    """Un percorso di rete o fuori dal progetto che la prova aprirebbe, anche nei file Compose."""
    if pkgtools.names_network(data):
        return f"{clip(file)} nomina un percorso di rete"
    folder = posixpath.dirname(file)
    pending = []
    for name, value in _paths(data):
        if _outside(folder, value):
            return f"{name} esce dal progetto"
        if name == "dockerComposeFile":
            pending.append(pkgtools.inside(folder, value))
    own = set(pending)
    folder = posixpath.dirname(pending[0]) if pending else ""  # Compose parte dal primo file
    seen: set[str] = set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        try:
            text = pkgtools._text(root, path)
            document = yaml.safe_load(text or "")
        except (AvtError, yaml.YAMLError, ValueError, RecursionError):
            return f"{clip(path)} non si legge"
        if text is None and path not in own:
            return f"{clip(path)}, incluso da un file Compose, non si trova"
        if pkgtools.names_network(document):
            return f"{clip(path)} nomina un percorso di rete"
        base = folder if path in own else posixpath.dirname(path)
        for value in _compose_files(document):
            if _outside(base, value):
                return f"{clip(path)} include un file che non si può seguire ({clip(str(value))})"
            pending.append(pkgtools.inside(base, value))
    return None


def _compose_files(document) -> list:
    """I file nominati da `include` ed `extends`; `None` per una forma che non si può seguire."""
    if not isinstance(document, dict):
        return []
    out = []
    include = document.get("include")
    for item in include if isinstance(include, list) else [] if include is None else [None]:
        if isinstance(item, dict):
            item = None if "project_directory" in item else item.get("path")
        out += item if isinstance(item, list) else [item]
    services = document.get("services")
    for service in services.values() if isinstance(services, dict) else ():
        extends = service.get("extends") if isinstance(service, dict) else None
        if isinstance(extends, dict) and "file" in extends:
            out.append(extends["file"])
    return out


def host_access(data: dict, file: str) -> list[Detail]:
    """Ciò che dà al contenitore, o al file stesso, accesso alla macchina dell'utente. Nessun elenco di
    opzioni pericolose: `runArgs`, `build.options` e le features fuori da un piccolo elenco noto si
    mostrano sempre e per intero, e giudica l'utente."""
    found = []

    def add(message: str, value=None) -> None:
        text = "" if value is None else _text(value)
        pieces = [text[i:i + _PIECE] for i in range(0, len(text), _PIECE)] or [""]
        for piece in pieces[:_MAX_PIECES]:
            found.append(Detail("HOST_ACCESS", "warning", message + (f": {piece}" if piece else ""),
                                clip(file)))
        if len(pieces) > _MAX_PIECES:
            found.append(Detail("HOST_ACCESS", "warning", f"{message}: troppo lungo, leggi il file",
                                clip(file)))

    if data.get("initializeCommand"):
        add("initializeCommand gira sulla macchina, fuori dal contenitore", data["initializeCommand"])
    if data.get("privileged"):
        add("privileged: il contenitore ha i permessi della macchina")
    build = _build(data)
    for name, value in (("capAdd", data.get("capAdd")), ("securityOpt", data.get("securityOpt")),
                        ("runArgs", data.get("runArgs")), ("build.options", build.get("options")),
                        ("mounts", data.get("mounts")), ("workspaceMount", data.get("workspaceMount"))):
        if value:
            add(name, value)
    features = data.get("features")
    sources = [(name, data.get(name)) for name in ("image", "dockerFile", "dockerComposeFile")]
    sources += [("build.dockerfile", build.get("dockerfile"))]
    sources += [("features", name) for name in features] if isinstance(features, dict) else []
    for name, value in sources:
        if value:
            add("non verificato: i metadati (devcontainer.metadata) possono chiedere privilegi e cartelle "
                f"della macchina: {name} {_text(value)}")
    if isinstance(features, dict):
        features = {k: v for k, v in features.items() if not _FEATURE.fullmatch(k)}
    if features:
        add("features non note: possono montare Docker o cartelle della macchina", features)
    folder = posixpath.dirname(file)
    for name, value in _paths(data):
        if _outside(folder, value):
            add(f"{name} fuori dal progetto", value)
    variables = sorted(set(_HOST_VARIABLE.findall(json.dumps(data, ensure_ascii=False))))
    if variables:
        add("legge variabili d'ambiente della macchina", ", ".join(variables))
    if data.get("dockerComposeFile"):
        add("dockerComposeFile: volumi, porte e privilegi stanno nei file Compose, da leggere a parte",
            data["dockerComposeFile"])
    return found


def _outcome(stdout: str) -> dict:
    """L'ultima riga JSON con `outcome` scritta dalla devcontainer CLI, `{}` se manca."""
    for line in reversed(stdout.splitlines()[-200:]):
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(data, dict) and "outcome" in data:
                return data
    return {}


def check(root: Path, inspect: bool = False) -> tuple[Status, list[Detail], dict]:
    root = Path(root)
    extra: dict = {"file": None, "steps": []}
    file = find(root)
    if file is None:
        return Status.NOT_RUN, [Detail("DEVCONTAINER_NOT_FOUND", "warning",
                                       "Nessun devcontainer.json nel progetto")], extra
    extra["file"] = clip(file)
    data = _load(root, file)
    details = host_access(data, file)
    if inspect:
        return Status.PASS, details, extra
    if reason := _refusal(root, data, file):
        return Status.NOT_RUN, [*details, Detail("UNSAFE_COMMAND", "warning", f"Prova non eseguita: {reason}",
                                                 clip(file))], extra
    details += _Trial(root, file, "dockerComposeFile" in data, extra["steps"]).run()
    return pkgtools.verdict(details), details, extra


class _Trial:
    """Costruzione e avvio di prova, con la pulizia di ciò che ha creato."""

    def __init__(self, root: Path, file: str, compose: bool, steps: list[str]) -> None:
        self.root = root
        self.compose = compose
        self.steps = steps
        self.project = lockverify.project_config(root)
        self.name = f"avt-{uuid.uuid4().hex[:12]}"
        self.env = {"COMPOSE_PROJECT_NAME": self.name} if compose else {}
        self.where = clip(file)
        self.common = ["--workspace-folder", "."]
        if posixpath.dirname(posixpath.dirname(file)):  # la CLI non cerca nelle sottocartelle
            self.common += ["--config", file]

    def _execute(self, argv: list[str], timeout_s: float):
        return pkgtools.execute(argv, self.root, ".", self.project, timeout_s, self.env)

    def run(self) -> list[Detail]:
        ready = self._execute(["docker", "info", "--format", "{{.ServerVersion}}"], SHORT_TIMEOUT_S)
        problem = None if ready.returncode and not ready.missing and not ready.timed_out else \
            pkgtools.broken(ready, "docker", self.where, SHORT_TIMEOUT_S)
        if problem is not None:
            return [problem]
        if ready.returncode:
            return [Detail("ENV_NOT_READY", "warning", f"Docker non risponde: {pkgtools.tail(ready)}. "
                           "Avvialo e riprova", self.where)]
        problem, _ = self._step("build", [], "BUILD_FAILED", "Costruzione non riuscita")
        if problem is not None:
            return [problem]
        label = [] if self.compose else ["--id-label", f"avt.trial={self.name}"]
        problem, result = self._step("up", label, "START_FAILED", "Avvio non riuscito")
        details = [problem] if problem is not None else []
        if problem is None or problem.code != "TOOL_NOT_INSTALLED":
            details += self._clean(result)
        return details

    def _step(self, step: str, more: list[str], code: str, message: str
              ) -> tuple[Detail | None, dict]:
        self.steps.append(step)
        run = self._execute(["devcontainer", step, *self.common, *more], TIMEOUT_S)
        result = _outcome(run.stdout)
        if run.missing or run.timed_out or run.returncode is None:
            return pkgtools.broken(run, "devcontainer", self.where, TIMEOUT_S), result
        if run.returncode or result.get("outcome") == "error":
            reason = result.get("message")
            reason = clip(redact(reason)) if isinstance(reason, str) else pkgtools.tail(run)
            return Detail(code, "error", f"{message}: {reason}", self.where), result
        if result.get("outcome") != "success":
            return Detail("TOOL_ERROR", "error", f"devcontainer {step}: esito non riconosciuto",
                          self.where), result
        return None, result

    def _clean(self, result: dict) -> list[Detail]:
        """Toglie il contenitore di prova; se non sa quale sia lo dice, non indovina."""
        self.steps.append("cleanup")
        if self.compose:
            argv = ["docker", "compose", "--project-name", self.name, "down", "--volumes"]
        else:
            container = result.get("containerId")
            if not isinstance(container, str) or not _ID.fullmatch(container):
                return [self._left()]
            argv = ["docker", "rm", "--force", "--volumes", container]
        run = self._execute(argv, SHORT_TIMEOUT_S)
        return [] if run.returncode == 0 else [self._left()]

    def _left(self) -> Detail:
        kind = ("com.docker.compose.project" if self.compose else "avt.trial") + f"={self.name}"
        return Detail("CLEANUP_INCOMPLETE", "warning", "Il contenitore di prova può essere rimasto: "
                      f"cercalo con docker ps -a --filter label={kind}", self.where)
