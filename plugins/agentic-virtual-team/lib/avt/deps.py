"""Dipendenze di un progetto (M2): manifest e lockfile di npm, Python, Cargo e Go.

`scan`/`detect` trovano gli ecosistemi, `read` ne legge uno. Nessun comando esterno e nessuna rete:
si leggono solo file dentro la radice, con `avt.inputs`. Un file che non si legge o non ha la forma
attesa e un rilievo di `Manifest.problems`, mai un'eccezione: gli altri file si leggono lo stesso.
Maven, Gradle, NuGet, pnpm, yarn e bun si riconoscono ma non si leggono (`ECOSYSTEM_UNSUPPORTED`).
Lo stesso codice segnala in un progetto Python i file con dipendenze che non si leggono (vedi
`_unread_python`); il resto del progetto si legge comunque.

Il TOML si legge con `tomllib` della libreria standard, che c'e da Python 3.11: su 3.10
`pyproject.toml`, `Cargo.toml` e i lockfile TOML danno `PARSER_MISSING` e il resto si legge. I codici
di `NOT_RUN_CODES` dicono che un controllo non e completo: uno script li traduce in `not_run`.

I testi di `Declared` e `Locked` vengono dai file del progetto: si tagliano prima di mostrarli."""

import json
import os
import posixpath
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    tomllib = None

from avt import inputs
from avt.errors import AvtError
from avt.repoindex import EXCLUDED_DIRS
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

NOT_RUN_CODES = frozenset({"ECOSYSTEM_UNSUPPORTED", "PARSER_MISSING"})
MAX_WALK_ENTRIES = 50_000
_SKIPPED_DIRS = EXCLUDED_DIRS | {"target", "vendor", ".tox", ".nox"}

_MANIFESTS = {
    "package.json": "npm", "pyproject.toml": "python", "Cargo.toml": "cargo", "go.mod": "go",
    "pom.xml": "maven", "build.gradle": "gradle", "build.gradle.kts": "gradle",
    "settings.gradle": "gradle", "settings.gradle.kts": "gradle",
    "packages.config": "nuget", "Directory.Packages.props": "nuget",
    "Pipfile": "python", "setup.py": "python", "setup.cfg": "python",
    "environment.yml": "python", "environment.yaml": "python",
}
_PROJECT_SUFFIXES = (".csproj", ".fsproj", ".vbproj")
_LOCKFILES = {
    "npm-shrinkwrap.json": "npm", "package-lock.json": "npm", "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun", "uv.lock": "python",
    "poetry.lock": "python", "pdm.lock": "python", "Pipfile.lock": "python",
    "Cargo.lock": "cargo", "go.sum": "go",
}
# lockfile che valgono anche per i manifest delle sottocartelle (workspace)
_WORKSPACE_LOCKS = {
    "npm": ("npm-shrinkwrap.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock",
            "bun.lockb"),
    "python": ("uv.lock",), "cargo": ("Cargo.lock",),
}
_OWN_PYTHON_LOCKS = {"poetry.lock", "pdm.lock", "Pipfile.lock"}


@dataclass(frozen=True)
class Ecosystem:
    """Un gestore di pacchetti in una cartella; i percorsi sono relativi alla radice. I manifest di
    un workspace stanno nell'ecosistema della cartella che ha il lockfile."""
    name: str
    directory: str
    manifests: tuple[str, ...]
    lockfiles: tuple[str, ...]

    @property
    def supported(self) -> bool:
        return self.name in _READERS


@dataclass(frozen=True)
class Declared:
    """Una dipendenza dichiarata. `name` e il pacchetto vero, normalizzato (PEP 503 per Python),
    come in `Locked.name`; `key` e il nome scritto nel manifest, diverso con un alias npm, un
    `package` di Cargo o un `replace` di Go. `spec` non ha mai credenziali."""
    name: str
    spec: str
    scope: str  # runtime | dev | optional
    file: str
    line: int | None = None
    key: str = ""
    group: str = ""  # sezione, extra o gruppo del manifest
    source: str = "registry"  # registry | git | url | path
    marker: str = ""  # condizione: due righe con condizioni diverse non sono un doppione
    indirect: bool = False  # `// indirect` di Go


@dataclass(frozen=True)
class Locked:
    """Una versione bloccata; `version` e vuota se il lockfile non la dice (cartelle locali)."""
    name: str
    version: str
    file: str
    source: str = "registry"
    license: str = ""


@dataclass
class Manifest:
    """`unlocked`: manifest con dipendenze che nessun lockfile letto copre; le loro dichiarazioni non
    si confrontano con `locked`. I file requirements non ci sono mai: bloccano da soli, con `==`
    (anche dai vincoli `-c`)."""
    declared: list[Declared] = field(default_factory=list)
    locked: list[Locked] = field(default_factory=list)
    problems: list[Detail] = field(default_factory=list)
    unlocked: tuple[str, ...] = ()

    def versions(self) -> dict[str, list[str]]:
        """Nome -> versioni bloccate, senza doppioni."""
        found: dict[str, set[str]] = {}
        for package in self.locked:
            found.setdefault(package.name, set()).add(package.version)
        return {name: sorted(versions) for name, versions in found.items()}


# ---------------------------------------------------------------- ricerca
def _is_requirements(path: str) -> bool:
    """`requirements*.txt`, `*-requirements.txt` e ogni `.txt` di una cartella `requirements`."""
    folder, name = posixpath.split(path)
    stem = name.removesuffix(".txt")
    return stem != name and (stem.startswith("requirements") or posixpath.basename(folder)
                             == "requirements" or stem.endswith(("-requirements", "_requirements")))


def _manifest_kind(path: str) -> str | None:
    name = posixpath.basename(path)
    if _is_requirements(path):
        return "python"
    return "nuget" if name.endswith(_PROJECT_SUFFIXES) else _MANIFESTS.get(name)


def _known(path: str) -> bool:
    return posixpath.basename(path) in _LOCKFILES or _manifest_kind(path) is not None


def scan(root: Path) -> tuple[list[Ecosystem], list[Detail]]:
    """(ecosistemi, avvisi): cartelle saltate (`FILE_SKIPPED`) e visita interrotta
    (`WALK_TRUNCATED`), da riportare perche li un manifest puo mancare. Le cartelle dei pacchetti
    installati e delle build non si visitano. Un manifest che e un collegamento resta nell'elenco:
    lo segnala `read`."""
    root = Path(os.path.abspath(root))
    skipped = CappedDetails()
    linked: list[str] = []

    class _Skipped:
        @staticmethod
        def append(detail: Detail) -> None:
            where = detail.where or ""
            if _known(where):
                linked.append(where)
            elif not where.endswith(".txt"):  # un testo qualsiasi: visto solo per il suo suffisso
                skipped.add(detail)

    found, truncated = bounded_walk(
        root, root, accept=lambda n: n.endswith(".txt") or _known(n), max_entries=MAX_WALK_ENTRIES,
        skipped=_Skipped(), skip_dir=_SKIPPED_DIRS.__contains__)
    if truncated:
        skipped.add(Detail("WALK_TRUNCATED", "warning",
                           f"Progetto con oltre {MAX_WALK_ENTRIES} voci: visita interrotta, altri "
                           "manifest possono mancare", "."))
    files = {path.relative_to(root).as_posix() for path, _ in found} | set(linked)
    return _group(sorted(filter(_known, files))), skipped.result()


def detect(root: Path) -> list[Ecosystem]:
    """Gli ecosistemi di `scan`, senza gli avvisi."""
    return scan(root)[0]


def _group(files: list[str]) -> list[Ecosystem]:
    locks: dict[str, set[str]] = {}
    units: dict[tuple[str, str], tuple[list[str], list[str]]] = {}
    for file in files:
        directory, name = posixpath.split(file)
        if name in _LOCKFILES:
            locks.setdefault(directory, set()).add(name)
            units.setdefault((directory, _LOCKFILES[name]), ([], []))[1].append(file)
    for file in files:
        directory, name = posixpath.split(file)
        if name not in _LOCKFILES:
            for owner in _owners(file, _manifest_kind(file), locks):
                units.setdefault(owner, ([], []))[0].append(file)
    return [Ecosystem(name, directory or ".", tuple(manifests), tuple(lockfiles))
            for (directory, name), (manifests, lockfiles) in sorted(units.items())]


def _owners(file: str, kind: str, locks: dict[str, set[str]]) -> list[tuple[str, str]]:
    """(cartella, ecosistema) a cui appartiene un manifest: la sua cartella se ha un lockfile, se no
    la piu vicina sopra con un lockfile di workspace, se no di nuovo la sua. I file di una cartella
    `requirements` appartengono a quella che la contiene."""
    directory = posixpath.dirname(file)
    if _is_requirements(file):
        inside = posixpath.basename(directory) == "requirements"
        return [(posixpath.dirname(directory) if inside else directory, kind)]
    if kind == "python" and _OWN_PYTHON_LOCKS & locks.get(directory, set()):
        return [(directory, kind)]
    current = directory
    while True:
        kinds = {_LOCKFILES[n] for n in _WORKSPACE_LOCKS.get(kind, ())
                 if n in locks.get(current, ())}
        if kinds:
            return [(current, k) for k in sorted(kinds)]
        if not current:
            return [(directory, kind)]
        current = posixpath.dirname(current)


# ---------------------------------------------------------------- lettura
class _Reader:
    """Raccoglie dichiarazioni, versioni e problemi mentre si leggono i file di un ecosistema."""

    def __init__(self, root: Path, eco: Ecosystem) -> None:
        self.root = root
        self.eco = eco
        self.declared: list[Declared] = []
        self.locked: dict[Locked, None] = {}  # un insieme che tiene l'ordine
        self.problems = CappedDetails()
        self.covered: set[str] = set()  # manifest coperti da un lockfile letto
        self.bad_sections: set[tuple[str, tuple[str, ...]]] = set()  # gia segnalate

    def invalid(self, message: str, file: str, line: int | None = None) -> None:
        self.problems.add(Detail("INPUT_INVALID", "error", message,
                                 _show(file) if line is None else f"{_show(file)}:{line}"))

    def unsupported(self, message: str, file: str) -> None:
        self.problems.add(Detail("ECOSYSTEM_UNSUPPORTED", "warning", message, _show(file)))

    def text(self, file: str, where: str | None = None) -> str | None:
        try:
            return inputs.read_text(self.root, file, label=_show(file),
                                    missing_code="INPUT_NOT_FOUND", errors="strict")[1]
        except AvtError as exc:
            message = exc.message.replace(clip(file), _show(file))
            self.problems.add(Detail(exc.code, "error", message, where or _show(file)))
            return None

    def json(self, file: str) -> dict | None:
        text = self.text(file)
        if text is None:
            return None
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            self.invalid("JSON non valido o annidato troppo in profondità", file)
            return None
        if not isinstance(data, dict):
            self.invalid("la radice deve essere un oggetto", file)
            return None
        return data

    def toml(self, file: str) -> dict | None:
        if tomllib is None:
            self.problems.add(Detail("PARSER_MISSING", "warning",
                                     "Per leggere il TOML serve Python 3.11 o successivo: file non "
                                     "controllato", _show(file)))
            return None
        text = self.text(file)
        if text is None:
            return None
        if _has_long_key(text):
            self.invalid("chiave TOML con troppi livelli", file)
            return None
        try:
            return tomllib.loads(text)
        except (ValueError, RecursionError):
            self.invalid("TOML non valido o annidato troppo in profondità", file)
            return None

    def section(self, data: dict, path: tuple[str, ...], file: str) -> dict:
        """La mappa in `path`, `{}` se manca; un'altra forma e un problema."""
        current = data
        for i, part in enumerate(path):
            current = current.get(part)
            if current is None:
                return {}
            if not isinstance(current, dict):
                if (file, path[:i + 1]) not in self.bad_sections:
                    self.bad_sections.add((file, path[:i + 1]))
                    self.invalid(f"{_show('.'.join(path[:i + 1]))} deve essere una mappa", file)
                return {}
        return current

    def packages(self, file: str) -> list[dict] | None:
        """Le voci `[[package]]` di un lockfile TOML; `None` se non si legge."""
        data = self.toml(file)
        if data is None:
            return None
        entries = data.get("package", [])
        if not isinstance(entries, list):
            self.invalid("package deve essere una lista di tabelle", file)
            return None
        good = []
        for entry in entries:
            if (isinstance(entry, dict) and isinstance(entry.get("name"), str)
                    and isinstance(entry.get("version", ""), str)):
                good.append(entry)
            else:
                self.invalid("voce package senza nome o con una versione non testuale", file)
        return good

    def lock(self, name: str, version: str, *args) -> None:
        self.locked[Locked(name, _safe(version), *args)] = None

    def result(self) -> Manifest:
        needing = {d.file for d in self.declared if d.source != "path"}
        return Manifest(self.declared, list(self.locked), self.problems.result(), tuple(
            f for f in self.eco.manifests if f in needing and f not in self.covered
            and not _is_requirements(f)))


# `tomllib` e quadratico nel numero di parti di una chiave: `a.a.a...` di 1 MB bloccherebbe tutto
_MAX_KEY_DOTS = 50
# Pezzi di TOML quanto basta per contare i punti di una chiave: testi (anche non chiusi, cosi nessuna
# posizione si rilegge), commenti, parti di chiave, punti. Il resto separa due chiavi.
_TOML_TOKEN = re.compile(
    r'''"""(?:[^"\\]|\\[\s\S]|"(?!""))*"{0,5}|'{3}(?:[^']|'(?!''))*'{0,5}'''
    r'''|"(?:[^"\\\n]|\\.)*"?|'[^'\n]*'?|\#[^\n]*|[\w-]+|[ \t]+|(?P<dot>\.)|(?P<end>[\s\S])''')


def _has_long_key(text: str) -> bool:
    # una chiave sta su una riga: di norma nessuna riga ha tanti punti e non serve altro
    if not any(line.count(".") > _MAX_KEY_DOTS for line in text.split("\n")):
        return False
    dots = 0
    for token in _TOML_TOKEN.finditer(text):
        if token.lastgroup == "dot":
            dots += 1
            if dots > _MAX_KEY_DOTS:
                return True
        elif token.lastgroup == "end":
            dots = 0
    return False


_URL = re.compile(r"(:[/\\]+)(\S*)")
_HOST = re.compile(r"(?:localhost|\[[^\[\]]*\]|[\w-]+(?:\.[\w-]+)+)(?::[0-9]*)?")
_QUERY = re.compile(r"\?[^#\s]*")


def _hide_userinfo(match: re.Match) -> str:
    slashes, rest = match.groups()
    authority = re.split(r"[/\\?#]", rest, maxsplit=1)[0]
    if "@" in authority:
        return slashes + "***" + rest[authority.rindex("@"):]
    if not _HOST.fullmatch(authority):  # una password con `/`, `?` o `#` spezza l'indirizzo
        if "@" in rest:
            return slashes + "***" + rest[rest.rindex("@"):]
        if not re.fullmatch(r"[^:]*(?::[0-9]*)?", authority):
            return slashes + "***"
    return match[0]


def _safe(text: str) -> str:
    """`text` senza le credenziali e la query dei suoi URL: finisce nei messaggi e nei report. Nel
    dubbio nasconde di piu."""
    return _QUERY.sub("?***", _URL.sub(_hide_userinfo, text))


def _show(value) -> str:
    """Un testo del progetto per un messaggio: prima si oscura, poi si taglia."""
    return clip(_safe(value) if isinstance(value, str) else value)


def read(root: Path, eco: Ecosystem) -> Manifest:
    """Dipendenze dichiarate e versioni bloccate di `eco`; non solleva per il contenuto dei file."""
    reader = _Reader(Path(root), eco)
    if not eco.supported:
        where = (*eco.manifests, *eco.lockfiles, eco.directory)[0]
        reader.unsupported(f"{clip(eco.name)}: ecosistema riconosciuto ma non gestito, "
                           "dipendenze non controllate", where)
    else:
        _READERS[eco.name](reader)
    return reader.result()


# ---------------------------------------------------------------- npm
_NPM_SECTIONS = {"dependencies": "runtime", "devDependencies": "dev",
                 "optionalDependencies": "optional", "peerDependencies": "runtime"}
_GITHUB_SHORT = re.compile(r"[\w-]+/[\w.-]+(?:#.*)?")


def _npm_source(spec: str) -> str:
    if spec.startswith(("git+", "git:", "git@", "ssh:", "github:", "gitlab:",
                        "bitbucket:", "gist:")):
        return "git"
    if spec.startswith(("http:", "https:")):
        return "url"
    if spec.startswith(("file:", "link:", "workspace:", "./", "../", "/", "~/")):
        return "path"
    return "git" if _GITHUB_SHORT.fullmatch(spec) else "registry"


def _npm_alias(spec: str) -> tuple[str, str] | None:
    """(pacchetto, versione) di `npm:<pacchetto>@<versione>`."""
    if not spec.startswith("npm:"):
        return None
    body = spec[len("npm:"):]
    at = body.rfind("@")
    return (body[:at], body[at + 1:]) if at > 0 else (body, "")


def _read_npm(r: _Reader) -> None:
    for file in r.eco.manifests:
        data = r.json(file)
        if data is None:
            continue
        meta = r.section(data, ("peerDependenciesMeta",), file)
        for section, scope in _NPM_SECTIONS.items():
            for key, spec in r.section(data, (section,), file).items():
                if not key or not isinstance(spec, str):
                    r.invalid(f"{section}: ogni voce è nome -> versione ({_show(key)})", file)
                    continue
                spec = spec.strip()
                name, spec = _npm_alias(spec) or (key, spec)
                peer = meta.get(key) if section == "peerDependencies" else None
                optional = isinstance(peer, dict) and peer.get("optional") is True
                r.declared.append(Declared(name, _safe(spec), "optional" if optional else scope,
                                           file, key=key, group=section, source=_npm_source(spec)))
    for file in r.eco.lockfiles:
        if (posixpath.basename(file) == "package-lock.json" and posixpath.join(
                posixpath.dirname(file), "npm-shrinkwrap.json") in r.eco.lockfiles):
            continue  # npm lo ignora
        data = r.json(file)
        if data is None:
            continue
        version = data.get("lockfileVersion")
        packages, tree = data.get("packages"), data.get("dependencies", {})
        if version in (2, 3) and isinstance(packages, dict):
            _npm_packages(r, file, packages)
        elif version == 1 and isinstance(tree, dict):
            _npm_tree(r, file, tree)
        else:
            r.invalid("lockfileVersion non gestita (1, 2 o 3) o elenco dei pacchetti assente", file)


def _npm_packages(r: _Reader, file: str, packages: dict) -> None:
    base = posixpath.dirname(file)
    for manifest in r.eco.manifests:
        folder = posixpath.dirname(manifest)
        if folder == base or (posixpath.relpath(folder, base or ".") in packages):
            r.covered.add(manifest)
    for path, entry in packages.items():
        _, marker, name = path.rpartition("node_modules/")
        if not marker:  # il progetto stesso o la cartella di un workspace
            continue
        if isinstance(entry, dict) and entry.get("link") is True:
            target = packages.get(entry.get("resolved")) if isinstance(
                entry.get("resolved"), str) else None
            entry = {**(target if isinstance(target, dict) else {}), "resolved": "file:"}
        if not isinstance(entry, dict) or not isinstance(entry.get("version", ""), str):
            r.invalid(f"voce non valida: {_show(path)}", file)
            continue
        real, resolved, license_ = (entry.get(k) for k in ("name", "resolved", "license"))
        r.lock(real if isinstance(real, str) and real else name, entry.get("version", ""), file,
               _npm_lock_source(resolved), license_ if isinstance(license_, str) else "")


def _npm_lock_source(resolved) -> str:
    """Un tarball http puo venire da un registro privato: resta `registry`."""
    source = _npm_source(resolved) if isinstance(resolved, str) else "registry"
    return source if source in ("git", "path") else "registry"


def _npm_tree(r: _Reader, file: str, tree: dict) -> None:
    base = posixpath.dirname(file)
    folders = {base}
    for entry in tree.values():  # un workspace e una dipendenza `file:` del primo livello
        version = entry.get("version") if isinstance(entry, dict) else None
        if isinstance(version, str) and version.startswith("file:"):
            folders.add(posixpath.normpath(posixpath.join(base, version[len("file:"):])))
    r.covered.update(m for m in r.eco.manifests if posixpath.dirname(m) in folders)
    pending = deque([tree])
    while pending:
        for name, entry in pending.popleft().items():
            version = entry.get("version") if isinstance(entry, dict) else None
            nested = entry.get("dependencies", {}) if isinstance(entry, dict) else None
            if not isinstance(version, str) or not isinstance(nested, dict):
                r.invalid(f"voce non valida: {_show(name)}", file)
                continue
            pending.append(nested)
            source = _npm_source(version)
            name, version = _npm_alias(version) or (name, version)
            r.lock(name, "" if source != "registry" else version, file, source)


# ---------------------------------------------------------------- Python
_REQUIREMENT_NAME = re.compile(
    r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)[ \t]*(?:\[[^\[\]]*\][ \t]*)?")
_SPECIFIER = re.compile(r"(?:===|==|~=|!=|<=|>=|<|>)\s*[^\s<>=!~]+")
_PIN = re.compile(r"={2,3}\s*([^\s,*]+)")
_EGG = re.compile(r"[#&]egg=([A-Za-z0-9._-]+)")
_INCLUDE = re.compile(r"--(requirement|constraint|editable)(?:\s*=\s*|\s+|$)|-([rce])\s*")
_DEV_FILE = re.compile(r"(?:^|[-_.])(?:dev|develop|tests?|testing|lint|docs?|ci|typing)[-_.]")


def normalize(name: str) -> str:
    """Nome di un pacchetto Python secondo PEP 503."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement(text: str) -> tuple[str, str, str, str] | None:
    """(nome scritto, specifica, condizione, origine) di una dipendenza PEP 508; `None` se non lo
    e."""
    text = text.strip()
    match = _REQUIREMENT_NAME.match(text)
    if match is None:
        return None
    rest = text[match.end():]
    if rest.startswith("@"):
        url, _, marker = rest[1:].partition(" ;")
        url = url.strip()
        return (match[1], url, marker.strip(), _python_source(url)) if url else None
    spec, _, marker = rest.partition(";")
    spec = spec.strip()
    if spec.startswith("(") and spec.endswith(")"):
        spec = spec[1:-1].strip()
    if spec and not all(_SPECIFIER.fullmatch(part.strip())
                        for part in spec.removesuffix(",").split(",")):
        return None
    return match[1], spec, marker.strip(), "registry"


def _python_source(target: str) -> str:
    if target.startswith("git+"):
        return "git"
    return "url" if "://" in target and not target.startswith("file:") else "path"


def _add_python(r: _Reader, found: tuple[str, str, str, str], scope: str, file: str,
                line: int | None = None, group: str = "") -> None:
    key, spec, marker, source = found
    r.declared.append(Declared(normalize(key), _safe(spec), scope, file, line, key, group, source,
                               marker))


def _read_python(r: _Reader) -> None:
    complete: set[str] = set()  # cartelle il cui pyproject dice tutte le dipendenze
    others = []
    for file in r.eco.manifests:
        if posixpath.basename(file) == "pyproject.toml":
            data = r.toml(file)
            if data is not None and _pyproject(r, file, data):
                complete.add(posixpath.dirname(file))
        elif not _is_requirements(file):
            others.append(file)
    _requirements(r, [f for f in r.eco.manifests if _is_requirements(f)])
    for file in others:
        _unread_python(r, file, posixpath.dirname(file) in complete)
    for file in r.eco.lockfiles:
        if posixpath.basename(file) in ("uv.lock", "poetry.lock"):
            _python_lock(r, file)
        else:
            r.unsupported("Lockfile non gestito: versioni non controllate", file)


_CFG_REQUIRES = re.compile(r"^(?:(?:install|setup|tests)_requires[ \t]*[=:]"
                           r"|\[options\.extras_require\])", re.M)
_CONDA_DEPENDENCIES = re.compile(r"^dependencies[ \t]*:", re.M)


def _unread_python(r: _Reader, file: str, complete: bool) -> None:
    """`ECOSYSTEM_UNSUPPORTED` per un file che puo avere dipendenze e non si legge. `Pipfile` sempre;
    `environment.yml` se ha `dependencies` (se no non e di conda). `setup.py` e `setup.cfg` no se il
    pyproject della stessa cartella e completo: setuptools e Poetry ignorano le loro dipendenze. Se
    non lo e, `setup.cfg` conta solo con una chiave di dipendenze (spesso configura solo i linter) e
    `setup.py` se nomina `require` o passa argomenti con `**` (non si esegue: nel dubbio conta)."""
    name = posixpath.basename(file)
    if name in ("setup.py", "setup.cfg") and complete:
        return
    if name != "Pipfile":
        text = r.text(file)
        if text is None:
            return
        found = (("require" in text or "**" in text) if name == "setup.py"
                 else (_CFG_REQUIRES if name == "setup.cfg" else _CONDA_DEPENDENCIES).search(text))
        if not found:
            return
    r.unsupported("Dipendenze Python in un formato non gestito: non controllate", file)


def _origin(value) -> str | None:
    """Origine diversa dal registro in una voce di `tool.uv.sources` o di Poetry, anche a lista."""
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict):
            for key, source in (("git", "git"), ("url", "url"), ("path", "path"), ("file", "path"),
                                ("workspace", "path")):
                if key in item:
                    return source
    return None


def _origins(entries: dict) -> dict[str, str]:
    return {normalize(k): source for k, v in entries.items() if (source := _origin(v))}


def _pyproject(r: _Reader, file: str, data: dict) -> bool:
    """Registra le dipendenze di un pyproject; `True` se la tabella `project` o quella di Poetry le
    dice tutte (niente `dynamic`), cioe se `setup.py` e `setup.cfg` non ne aggiungono."""
    project = r.section(data, ("project",), file)
    poetry = r.section(data, ("tool", "poetry"), file)
    own = {normalize(t["name"]) for t in (project, poetry) if isinstance(t.get("name"), str)}
    uv = _origins(r.section(data, ("tool", "uv", "sources"), file))
    main = r.section(data, ("tool", "poetry", "dependencies"), file)
    groups = {g: r.section(data, ("tool", "poetry", "group", g, "dependencies"), file)
              for g in r.section(data, ("tool", "poetry", "group"), file)}

    def add_list(entries, scope: str, where: str, group: str = "",
                 details: dict | None = None) -> set[str]:
        """I nomi registrati; `details`: tabella di Poetry che completa le stesse voci."""
        names: set[str] = set()
        if not isinstance(entries, list):
            r.invalid(f"{where} deve essere una lista", file)
            return names
        origins = {**_origins(details or {}), **uv}
        for entry in entries:
            if group and isinstance(entry, dict) and isinstance(entry.get("include-group"), str):
                continue  # il gruppo incluso si legge gia per conto suo
            found = _requirement(entry) if isinstance(entry, str) else None
            if found is None:
                r.invalid(f"{where}: dipendenza non valida", file)
                continue
            name = normalize(found[0])
            if name in own:  # `app[extra]`: richiama un altro extra dello stesso progetto
                continue
            names.add(name)
            _add_python(r, (*found[:3], origins.get(name, found[3])), scope, file, group=group)
        return names

    standard = add_list(project.get("dependencies", []), "runtime", "project.dependencies",
                        details=main)
    for group, entries in r.section(data, ("project", "optional-dependencies"), file).items():
        standard |= add_list(entries, "optional", f"project.optional-dependencies.{_show(group)}",
                             group, main)
    grouped = {group: add_list(entries, "dev", f"dependency-groups.{_show(group)}", group,
                               groups.get(group, {}))
               for group, entries in r.section(data, ("dependency-groups",), file).items()}
    add_list(r.section(data, ("tool", "uv"), file).get("dev-dependencies", []), "dev",
             "tool.uv.dev-dependencies")

    # le voci di Poetry gia dichiarate in modo standard ne aggiungono solo i dettagli
    _poetry(r, file, {k: v for k, v in main.items() if normalize(k) not in standard}, "runtime", "")
    for group, entries in groups.items():
        known = grouped.get(group, set())
        _poetry(r, file, {k: v for k, v in entries.items() if normalize(k) not in known}, "dev",
                group)
    _poetry(r, file, r.section(data, ("tool", "poetry", "dev-dependencies"), file), "dev", "dev")

    dynamic = project.get("dynamic")
    missing = isinstance(dynamic, list) and not main and any(
        name in dynamic for name in ("dependencies", "optional-dependencies"))
    if missing:
        r.unsupported("Dipendenze calcolate durante la build (project.dynamic): non controllate",
                      file)
    if any(k in r.section(data, ("tool", "pdm"), file) for k in ("dependencies", "dev-dependencies")):
        r.unsupported("Dipendenze in tool.pdm: non controllate", file)
    if any("dependencies" in key or key == "overrides"
           for env in r.section(data, ("tool", "hatch", "envs"), file).values()
           if isinstance(env, dict) for key in env):
        r.unsupported("Dipendenze in tool.hatch.envs: non controllate", file)
    return not missing and bool(project or poetry)


def _poetry(r: _Reader, file: str, entries: dict, scope: str, group: str) -> None:
    for key, value in entries.items():
        if normalize(key) == "python":
            continue
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str):
                item = {"version": item}
            kind = next((k for k in ("git", "url", "path", "file") if isinstance(item, dict)
                         and k in item), "version")
            if not isinstance(item, dict) or not isinstance(item.get(kind, ""), str):
                r.invalid(f"tool.poetry: dipendenza non valida: {_show(key)}", file)
                continue
            source = {"version": "registry", "file": "path"}.get(kind, kind)
            marker = " ; ".join(f"{k} {item[k]}" if k != "markers" else item[k]
                                for k in ("python", "platform", "markers")
                                if isinstance(item.get(k), str))
            _add_python(r, (key, item.get(kind, ""), marker, source),
                        "optional" if item.get("optional") is True else scope, file, group=group)


def _python_lock(r: _Reader, file: str) -> None:
    packages = r.packages(file)
    if packages is None:
        return
    base = posixpath.dirname(file)
    members = {base}
    for entry in packages:
        source = entry.get("source")
        source = source if isinstance(source, dict) else {}
        if "type" in source:  # poetry.lock
            kind = {"git": "git", "url": "url", "directory": "path", "file": "path"}.get(
                source["type"] if isinstance(source["type"], str) else "", "registry")
        else:  # uv.lock
            kind = next((k for k in ("git", "url") if k in source),
                        "path" if source.keys() & {"path", "directory", "editable", "virtual"}
                        else "registry")
            local = source.get("editable", source.get("virtual"))
            if isinstance(local, str):
                members.add(posixpath.normpath(posixpath.join(base, local)))
        r.lock(normalize(entry["name"]), entry.get("version", ""), file, kind)
    r.covered.update(m for m in r.eco.manifests if posixpath.dirname(m) in members)


def _logical_lines(text: str):
    """(numero della prima riga, testo) come li vede pip: `\\` a fine riga continua, i commenti
    iniziano con `#` a inizio riga o dopo uno spazio."""
    parts: list[str] = []
    start = 1
    for number, line in enumerate(text.splitlines(), 1):  # anche `\f` e i separatori Unicode
        comment = line.lstrip().startswith("#")
        if not parts:
            start = number
        if line.endswith("\\") and not comment:
            parts.append(line[:-1])
            continue
        parts.append(" " + line if comment else line)
        yield start, _strip_comment("".join(parts)).strip()
        parts = []
    if parts:
        yield start, _strip_comment("".join(parts)).strip()


def _strip_comment(line: str) -> str:
    at = line.find("#")
    while at > 0 and not line[at - 1].isspace():
        at = line.find("#", at + 1)
    return line if at < 0 else line[:at]


def _requirements(r: _Reader, files: list[str]) -> None:
    """File requirements con i loro `-r` e `-c`, ognuno letto una volta sola: un ciclo finisce da
    se. I file di sviluppo aspettano che quelli di produzione siano finiti: uno incluso da entrambi
    e `runtime`."""
    pending = {"runtime": deque(), "dev": deque()}

    def add(file: str, scope: str, constraint: bool, where: str | None) -> None:
        if _DEV_FILE.search(posixpath.basename(file)):
            scope = "dev"
        pending[scope].append((file, scope, constraint, where))

    for file in files:
        add(file, "runtime", "constraint" in posixpath.basename(file), None)
    seen: set[tuple[str, bool]] = set()
    while pending["runtime"] or pending["dev"]:
        file, scope, constraint, where = (pending["runtime"] or pending["dev"]).popleft()
        if (file, constraint) in seen:
            continue
        seen.add((file, constraint))
        text = r.text(file, where)
        for number, line in _logical_lines(text or ""):
            if line:
                included = _requirement_line(r, file, number, line, scope, constraint)
                if included is not None:
                    add(*included, f"{_show(file)}:{number}")


_REMOTE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]+:[/\\]")  # non `C:\`: un'unita ha una lettera sola
_ARCHIVE = re.compile(r"(.*)\.(?:whl|zip|tar|tgz|tbz|txz|tlz|tar\.(?:gz|bz2|xz|lzma|Z))", re.I)


def _file_name(target: str) -> str:
    """Nome del pacchetto nel nome di un wheel o di un sorgente `nome-versione.tar.gz`, o vuoto."""
    base = re.split(r"[/\\]", re.split(r"[?#]", target, maxsplit=1)[0])[-1]
    archive = _ARCHIVE.fullmatch(base)
    if archive is None:
        return ""
    if base.lower().endswith(".whl"):
        return base.split("-")[0]
    name, _, version = archive[1].rpartition("-")
    return name if version[:1].isdigit() else ""


def _requirement_line(r: _Reader, file: str, number: int, line: str, scope: str,
                      constraint: bool) -> tuple[str, str, bool] | None:
    """Registra una riga; ritorna `(file, ambito, e un vincolo)` se ne include un altro."""
    editable = False
    if line.startswith("-"):
        option = _INCLUDE.match(line)
        if option is None:
            return None  # opzioni di pip: indici, hash, formati
        line = line[option.end():].strip().strip("'\"")
        kind = (option[1] or option[2])[0]
        editable = kind == "e"
        if not line:
            r.invalid("opzione senza valore", file, number)
            return None
        if not editable:
            if _REMOTE.match(line):
                r.problems.add(Detail("FILE_SKIPPED", "warning",
                                      "Inclusione da un indirizzo: non letta",
                                      f"{_show(file)}:{number}"))
                return None
            path = posixpath.normpath(posixpath.join(posixpath.dirname(file), line))
            return path, scope, kind == "c"  # come pip: un `-r` in un vincolo e una dipendenza
    line = re.split(r"\s--", line, maxsplit=1)[0].strip()  # opzioni della riga, come --hash
    token = line.split(None, 1)[0] if line else ""
    archive = "@" not in token and _ARCHIVE.fullmatch(token) is not None
    found = None if archive else _requirement(line)
    if editable and found is not None and found[3] == "registry":
        found = None  # `-e nome` e una cartella
    if found is None:
        if not (editable or archive or token.startswith(".") or "/" in token or "\\" in token):
            r.invalid("riga non riconosciuta", file, number)
            return None
        target, _, marker = line.partition(" ;")
        target = target.strip()
        source = _python_source(target)
        egg = _EGG.search(target)
        name = egg[1] if egg else _file_name(target)
        if not name:
            r.problems.add(Detail(
                "DEPENDENCY_UNNAMED", "info" if source == "path" else "warning",
                "Dipendenza da una cartella o un indirizzo senza nome del pacchetto: non controllata",
                f"{_show(file)}:{number}"))
            return None
        found = name, target, marker.strip(), source
    if not constraint:
        _add_python(r, found, scope, file, number)
    pin = _PIN.fullmatch(found[1]) if found[3] == "registry" else None
    if pin:
        r.lock(normalize(found[0]), pin[1], file)
    return None


# ---------------------------------------------------------------- Cargo
_CARGO_SECTIONS = {"dependencies": "runtime", "dev-dependencies": "dev",
                   "build-dependencies": "dev"}


class _CargoWorkspaces:
    """`workspace.dependencies` del `Cargo.toml` con `[workspace]` piu vicino, salendo da una
    cartella fino alla radice del progetto; ogni file si legge una volta."""

    def __init__(self, r: _Reader, documents: dict[str, dict | None]) -> None:
        self.r = r
        self.documents = documents

    def shared(self, file: str) -> dict:
        folder = posixpath.dirname(file)
        while True:
            path = posixpath.join(folder, "Cargo.toml")
            if path not in self.documents:
                exists = os.path.lexists(self.r.root / path)
                self.documents[path] = self.r.toml(path) if exists else None
            data = self.documents[path]
            if data is not None and "workspace" in data:
                return self.r.section(data, ("workspace", "dependencies"), path)
            if not folder:
                return {}
            folder = posixpath.dirname(folder)


def _read_cargo(r: _Reader) -> None:
    read_files: dict[str, dict | None] = {f: r.toml(f) for f in r.eco.manifests}
    documents = {f: data for f, data in read_files.items() if data is not None}
    workspaces = _CargoWorkspaces(r, read_files)
    for file, data in documents.items():
        tables = [("", data)]
        tables += [(target, table) for target, table in r.section(data, ("target",), file).items()
                   if isinstance(table, dict)]
        for target, table in tables:
            for section, scope in _CARGO_SECTIONS.items():
                entries = {**r.section(table, (section.replace("-", "_"),), file),  # forma vecchia
                           **r.section(table, (section,), file)}
                for key, value in entries.items():
                    _cargo_entry(r, file, key, value, workspaces, scope, section, target)
    for file in r.eco.lockfiles:
        packages = r.packages(file)
        if packages is None:
            continue
        local = set()
        for entry in packages:
            source = entry.get("source")
            if not isinstance(source, str):
                local.add(entry["name"])
            r.lock(entry["name"], entry.get("version", ""), file,
                   "path" if not isinstance(source, str)
                   else "git" if source.startswith("git+") else "registry")
        for manifest, data in documents.items():
            package = data.get("package")
            name = package.get("name") if isinstance(package, dict) else None
            if (posixpath.dirname(manifest) == posixpath.dirname(file)
                    or (isinstance(name, str) and name in local)):
                r.covered.add(manifest)


def _cargo_entry(r: _Reader, file: str, key: str, value, workspaces: _CargoWorkspaces, scope: str,
                 section: str, marker: str) -> None:
    optional = isinstance(value, dict) and value.get("optional") is True
    if isinstance(value, dict) and value.get("workspace") is True:
        shared = workspaces.shared(file)
        if key not in shared:
            r.invalid(f"{section}: {_show(key)} non è in workspace.dependencies", file)
        value = shared.get(key, "")
    if isinstance(value, str):
        value = {"version": value}
    kind = next((k for k in ("git", "path") if isinstance(value, dict) and k in value), "version")
    name = value.get("package", key) if isinstance(value, dict) else None
    if not isinstance(name, str) or not isinstance(value.get(kind, ""), str):
        r.invalid(f"{section}: dipendenza non valida: {_show(key)}", file)
        return
    r.declared.append(Declared(name, _safe(value.get(kind, "")), "optional" if optional else scope,
                               file, None, key, section,
                               "registry" if kind == "version" else kind, marker))


# ---------------------------------------------------------------- Go
_GO_BLOCK = re.compile(r"(\w+)\s*\(")


def _read_go(r: _Reader) -> None:
    for file in r.eco.manifests:
        text = r.text(file)
        if text is not None:
            _go_mod(r, file, text)
    for file in r.eco.lockfiles:
        text = r.text(file)
        if text is None:
            continue
        r.covered.update(r.eco.manifests)
        # go.sum tiene anche versioni non piu scelte: per un modulo di go.mod vale quella di go.mod
        chosen = {d.name: d.spec for d in r.declared}
        for number, line in enumerate(text.split("\n"), 1):
            parts = line.split()
            if not parts:
                continue
            if len(parts) != 3:
                r.invalid("riga non riconosciuta", file, number)
            elif (not parts[1].endswith("/go.mod")
                    and chosen.get(parts[0], parts[1]) == parts[1]):
                r.lock(parts[0], parts[1], file)


def _go_mod(r: _Reader, file: str, text: str) -> None:
    required: list[tuple[str, str, bool, int]] = []
    replaced: dict[tuple[str, str | None], list[str]] = {}
    module = False
    block, opened = "", 0
    for number, line in enumerate(text.split("\n"), 1):
        code, _, comment = line.partition("//")
        code = code.strip()
        start = _GO_BLOCK.fullmatch(code)
        if not code:
            continue
        if not block and start:
            block, opened = start[1], number
            continue
        if block and code == ")":
            block = ""
            continue
        parts = [p.strip('"`') for p in code.split()]
        verb = block or parts.pop(0)
        if verb == "module":
            module = True
        elif verb == "require":
            if len(parts) != 2:
                r.invalid("require: servono modulo e versione", file, number)
                continue
            required.append((parts[0], parts[1], comment.strip().startswith("indirect"), number))
        elif verb == "replace":
            at = parts.index("=>") if "=>" in parts else 0
            old, new = parts[:at], parts[at + 1:]
            if len(old) not in (1, 2) or len(new) not in (1, 2):
                r.invalid("replace: forma non riconosciuta", file, number)
                continue
            replaced[(old[0], old[1] if len(old) == 2 else None)] = new
    if block:
        r.invalid("parentesi non chiusa", file, opened)
    if not module:
        r.invalid("manca la riga module", file)
    for key, version, indirect, number in required:
        new = replaced.get((key, version)) or replaced.get((key, None))
        name, spec, source = key, version, "registry"
        if new is not None and len(new) == 1:  # cartella locale: non sta in go.sum
            spec, source = _safe(new[0]), "path"
            r.lock(key, "", file, "path")
        elif new is not None:
            name, spec = new[0], _safe(new[1])
        r.declared.append(Declared(name, spec, "runtime", file, number, key, "require", source,
                                   indirect=indirect))


_READERS = {"npm": _read_npm, "python": _read_python, "cargo": _read_cargo, "go": _read_go}
