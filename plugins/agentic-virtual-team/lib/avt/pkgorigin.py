"""Un nome di pacchetto può uscire verso il registro pubblico? (P3, `registry-check.py`)

La configurazione dell'utente (`~/.npmrc`, `pip.conf`, `settings.xml`) contiene credenziali e non si
legge: che nel progetto non ci sia nulla di privato non prova che un nome sia pubblico. Quindi esce
solo un nome che un lockfile mostra preso da un host pubblico, o che chi chiama dichiara pubblico.
La dichiarazione non supera la prova contraria: il nome del progetto o di un suo pacchetto, una voce
di lockfile o una dipendenza presa altrove, un ambito o un indice non pubblico scelto per quel nome."""

import json
import os
import re
import xml.etree.ElementTree as ElementTree
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import unquote

from avt import deps, inputs, options
from avt.errors import AvtError
from avt.repoindex import EXCLUDED_DIRS
from avt.result import Detail
from avt.text import clip
from avt.walk import bounded_walk

MAX_WALK_ENTRIES = 50_000
MAX_YAML_BYTES = 256 * 1024
MAX_HEADER_NAMES = 1000  # nomi in una intestazione di yarn.lock
_SKIPPED_DIRS = EXCLUDED_DIRS | {"target", "vendor", ".tox", ".nox"}
_FILES = {
    "pypi": {"uv.lock", "poetry.lock", "pdm.lock", "pylock.toml", "pipfile.lock", "pyproject.toml",
             "uv.toml", "pipfile", "setup.py", "setup.cfg"},
    "npm": {".npmrc", ".yarnrc", ".yarnrc.yml", "bunfig.toml", "pnpm-workspace.yaml", "package.json",
            "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock",
            "bun.lockb"},
    "crates": {"cargo.lock", "cargo.toml", "config.toml", "config"},
    "go": {"go.mod"},
    "nuget": {"nuget.config"},
    "maven": {"pom.xml"},
}
_SUFFIXES = {"nuget": (".csproj", ".fsproj", ".vbproj"), "maven": (".gradle", ".gradle.kts")}
_DEPS = {"pypi": {"python"}, "npm": {"npm", "pnpm", "yarn", "bun"}, "crates": {"cargo"}, "go": {"go"}}
# indirizzi pubblici, senza schema
_PUBLIC = {
    "pypi": ("pypi.org", "pypi.python.org", "files.pythonhosted.org"),
    "npm": ("registry.npmjs.org", "registry.yarnpkg.com"),
    "crates": ("index.crates.io", "crates.io", "static.crates.io",
               "github.com/rust-lang/crates.io-index"),
    "go": (),
    "nuget": ("api.nuget.org", "www.nuget.org", "nuget.org"),
    "maven": ("repo.maven.apache.org", "repo1.maven.org", "maven.google.com", "dl.google.com",
              "plugins.gradle.org"),
}
_ADDRESS = re.compile(r"[A-Za-z][A-Za-z0-9+.-]{0,30}://([^\s\"'<>,;)]*)")
_VALUE = re.compile(r"=\s*[\"']?([^\"'\s,#]+)")
_NPM_PATH = re.compile(r"/((?:@[^/\s]+/)?[^/\s@]+)/-/")
_SOURCE_KEYS = ("index", "source", "registry", "registry-index")
_SCOPE_LINE = re.compile(r"[\"']?(?:npm_config_)?(@[\w.~-]+):registry\b[\"']?[\s=]*(.*)", re.I)
_GRADLE_REPOSITORY = re.compile(r"\b(maven|google|mavenCentral|gradlePluginPortal|ivy|mavenLocal)\b"
                                r"\s?(?=[({])")
_GRADLE_GROUP = re.compile(r"\binclude(Group\w*|Module\w*)\s?\(?\s?[\"']([^\"']+)[\"']")


class _Unreadable(Exception):
    pass


def refusal(root: Path, ecosystem: str, package: str, public: bool = False
            ) -> tuple[str | None, list[Detail]]:
    """(perché `package` non va cercato sul registro pubblico o `None`, file non letti)."""
    project = _Project(Path(os.path.abspath(root)), ecosystem)
    unread = [Detail("FILE_SKIPPED", "warning", "Non letto: può contenere la prova che il pacchetto "
                     "è privato", file) for file in project.unread]
    proof = project.contrary(package)
    if proof:
        return (f"{proof}. Il nome può essere riservato e --public non cambia l'esito: chiedi la "
                "versione all'utente"), unread
    if public or _key(ecosystem, package) in project.public:
        return None, unread
    return ("Non risulta pubblico: nessun lockfile del progetto lo mostra preso dal registro "
            "pubblico. Se lo hai trovato in una documentazione pubblica ripeti con --public; "
            "altrimenti chiedi la versione all'utente"), unread


def _key(ecosystem: str, name: str) -> str:
    return deps.normalize(name) if ecosystem == "pypi" else name if ecosystem == "go" else name.lower()


class _Project:
    """Che cosa dicono del nome i file del progetto e l'ambiente."""

    def __init__(self, root: Path, ecosystem: str) -> None:
        self.root, self.eco = root, ecosystem
        self.own: set[str] = set()  # il progetto e i pacchetti del workspace
        self.groups: set[str] = set()  # Gradle: gruppo e moduli stanno in file diversi
        self.modules: set[str] = set()
        self.private: dict[str, str] = {}  # pacchetto -> file che lo mostra preso altrove
        self.patterns: list[tuple[str, str]] = []  # (modello, chi lo dichiara) per più pacchetti
        self.public: set[str] = set()
        self._shown: set[str] = set()  # come `public`, dal file che si sta leggendo
        self._mirror = False  # Cargo: il registro pubblico è sostituito, il lockfile non lo dice
        self.unread: list[str] = []
        self._environment()
        for file in self._files():
            self._shown = set()
            try:
                self._file(file, file.split("/")[-1].lower(), self._read(file))
                self.public |= self._shown  # un file letto a metà non prova nulla
            except (_Unreadable, ElementTree.ParseError, *options.PARSE_ERRORS):
                self.unread.append(file)
                self._mirror = self._mirror or "/.cargo/" in f"/{file}"
        if self._mirror:
            self.public.clear()
        self._declared()
        self.unread = list(dict.fromkeys(self.unread))[:20]

    def contrary(self, package: str) -> str | None:
        key = _key(self.eco, package)
        group, _, module = key.partition(":")
        if (key in self.own or (module in self.modules and group in self.groups)
                or (self.eco == "go" and any(key.startswith(f"{own}/") for own in self.own))):
            return "È il nome del progetto o di un suo pacchetto"
        if key in self.private:
            return f"{clip(self.private[key])} lo prende da un'origine diversa dal registro pubblico"
        for pattern, where in self.patterns:
            # in Go un modello vale per i primi pezzi del nome
            name = "/".join(key.split("/")[:pattern.count("/") + 1]) if self.eco == "go" else key
            if fnmatchcase(name, pattern):
                return f"{clip(where)} prende {clip(pattern)} da un'origine non pubblica"
        return None

    # ---------------------------------------------------------- raccolta
    def _foreign(self, text: str) -> bool:
        """Un indirizzo di `text` non è pubblico."""
        return any(not self._is_public(m[1]) for m in _ADDRESS.finditer(text))

    def _is_public(self, address: str) -> bool:
        authority, slash, path = address.partition("/")
        host = authority.rsplit("@", 1)[-1].lower().removesuffix(":443")
        address = re.split(r"[?#]", host + slash + path, maxsplit=1)[0]
        return any(address == p or address.startswith(f"{p}/") for p in _PUBLIC[self.eco])

    def _elsewhere(self, value: str) -> bool:
        """Un registro scelto per un pacchetto: se l'indirizzo non si vede, non è pubblico."""
        return self._foreign(value) or not _ADDRESS.search(value)

    def _environment(self) -> None:
        for name, value in os.environ.items():
            if self.eco == "npm":
                self._scope(f"{name}={value}", f"La variabile {name}")
            elif self.eco == "go" and name.upper() in ("GOPRIVATE", "GONOPROXY", "GONOSUMDB"):
                self.patterns += [(p.strip().rstrip("/"), name) for p in value.split(",")
                                  if p.strip().rstrip("/")]

    def _files(self) -> list[str]:
        names, suffixes = _FILES[self.eco], _SUFFIXES.get(self.eco, ())
        skipped: list[Detail] = []
        found, truncated = bounded_walk(
            self.root, self.root,
            accept=lambda n: n.lower() in names or n.lower().endswith(tuple(suffixes)),
            max_entries=MAX_WALK_ENTRIES, skipped=skipped, skip_dir=_SKIPPED_DIRS.__contains__)
        self.unread += [d.where for d in skipped if d.where] + (["."] if truncated else [])
        files = [path.relative_to(self.root).as_posix() for path, _ in found]
        return [f for f in files if not re.search(r"(?:^|/)config(?:\.toml)?$", f, re.I)
                or "/.cargo/" in f"/{f}"]

    def _read(self, file: str) -> str:
        try:
            text = inputs.read_text(self.root, file, label="file", missing_code="INPUT_NOT_FOUND")[1]
        except AvtError:
            raise _Unreadable from None
        if "\0" in text:
            raise _Unreadable
        return text

    def _file(self, file: str, name: str, text: str) -> None:
        if name in ("package-lock.json", "npm-shrinkwrap.json"):
            self._npm_lock(file, _table(json.loads(text)))
        elif name == "pipfile.lock":
            self._pipfile_lock(file, _table(json.loads(text)))
        elif name in ("yarn.lock", "pnpm-lock.yaml", "bun.lock"):
            self._npm_blocks(file, name, text)
        elif name.endswith(".lock") or name == "pylock.toml":
            self._toml_lock(file, _toml(text))
        elif name == "package.json":
            self._add_own(_table(json.loads(text)).get("name"))
        elif name in (".npmrc", ".yarnrc"):
            for line in text.split("\n"):
                self._scope(line.strip(), file)
        elif name.endswith((".yml", ".yaml")):
            self._npm_yaml(file, text)
        elif name == "go.mod":
            found = re.search(r"^[ \t]*module[ \t]+[\"`]?([^\s\"`]+)", text, re.M)
            self._add_own(found[1] if found else None)
        elif name == "setup.py":
            for found in re.finditer(r"\bname\s{0,9}=\s{0,9}[\"']([^\"']+)", text):
                self._add_own(found[1])
        elif name == "setup.cfg":
            section = re.search(r"^\[metadata\][^\[]*", text, re.M)
            found = re.search(r"^name[ \t]*=[ \t]*(\S+)", section[0], re.M) if section else None
            self._add_own(found[1] if found else None)
        elif self.eco == "nuget":
            self._nuget(file, name, text)
        elif name == "pom.xml":
            project = _xml(text)
            group = project.findtext("groupId") or project.findtext("parent/groupId") or ""
            self._add_own(f"{group.strip()}:{(project.findtext('artifactId') or '').strip()}")
        elif self.eco == "maven":
            self._gradle(file, text)
        else:
            self._toml(file, name, _toml(text))

    # ---------------------------------------------------------- manifest e configurazione
    def _add_own(self, name) -> None:
        if isinstance(name, str) and name.strip():
            self.own.add(_key(self.eco, name.strip()))

    def _scope(self, line: str, where: str) -> None:
        found = _SCOPE_LINE.match(line)
        if found and self._elsewhere(found[2]):
            self.patterns.append((f"{found[1].lower()}/*", where))

    def _npm_yaml(self, file: str, text: str) -> None:
        if len(text) > MAX_YAML_BYTES:
            raise _Unreadable
        data = options.parse(text)
        data = data if isinstance(data, dict) else {}
        unknown = False
        for section in ("npmScopes", "registries"):
            scopes = data.get(section)
            for scope, value in scopes.items() if isinstance(scopes, dict) else ():
                server = value.get("npmRegistryServer") if isinstance(value, dict) else value
                if not isinstance(scope, str):  # `12:` o una data: non si sa quale ambito è, valgono tutti
                    unknown = True
                    if self._elsewhere(_text(server)):
                        self.patterns.append(("@*/*", file))
                elif section == "npmScopes" or scope.startswith("@"):
                    self._scope(f"@{scope.lstrip('@')}:registry={_text(server)}", file)
        if unknown:
            raise _Unreadable

    def _toml(self, file: str, name: str, data: dict) -> None:
        for path in (("project",), ("tool", "poetry"), ("package",)):
            self._add_own(_inside(data, *path).get("name"))
        for scope, value in _inside(data, "install", "scopes").items():
            url = value.get("url") if isinstance(value, dict) else value
            self._scope(f"@{scope.lstrip('@')}:registry={_text(url)}", file)
        if self.eco == "crates":
            sources = _inside(data, "source")
            for source in sources.values():
                if isinstance(source, dict) and "replace-with" in source:
                    target = _inside(sources, _text(source["replace-with"]))
                    self._mirror = self._mirror or self._elsewhere(_text(target.get("registry")))
        tool = _inside(data, "tool")
        indexes: dict[str, str] = {}
        for where, key in ((data, "source"), (data, "index"), (_inside(tool, "uv"), "index"),
                           (_inside(tool, "poetry"), "source"), (_inside(tool, "pdm"), "source")):
            for index in where[key] if isinstance(where.get(key), list) else ():
                if isinstance(index, dict):
                    label = _text(index.get("name"))
                    indexes[label] = f"{indexes.get(label, '')} {_text(index.get('url'))}"
        for package, index in _chosen(data, name == "pipfile"):
            if index != "crates-io" and (index.lower() != "pypi" or index in indexes) and (
                    self._elsewhere(indexes.get(index, index))):
                self.private.setdefault(_key(self.eco, package), file)

    def _nuget(self, file: str, name: str, text: str) -> None:
        if name != "nuget.config":
            self._add_own(file.split("/")[-1].rpartition(".")[0])
            for found in re.finditer(r"<(?:PackageId|AssemblyName)>([^<]*)<", text):
                self._add_own(found[1])
            return
        config = _xml(text)
        sources = {a.get("key"): a.get("value") or "" for a in config.iterfind("packageSources/add")}
        for source in config.iterfind("packageSourceMapping/packageSource"):
            if self._elsewhere(sources.get(source.get("key"), "")):
                self.patterns += [(p.get("pattern", "").lower(), file) for p in source.iter("package")
                                  if p.get("pattern", "").strip("*")]

    def _gradle(self, file: str, text: str) -> None:
        groups: list[str] = []
        public = seen = False

        def close() -> None:
            if not public:
                self.patterns.extend((group, file) for group in groups)

        for line in text.split("\n"):
            line = line.strip()
            if line.startswith("//"):
                continue
            if re.match(r"group\b", line) and (found := _VALUE.search(line)):
                self.groups.add(found[1].lower())
            elif re.match(r"rootProject\.name\b", line) and (found := _VALUE.search(line)):
                self.modules.add(found[1].lower())
            elif re.match(r"include\b", line):
                self.modules.update(m.split(":")[-1].lower()
                                    for m in re.findall(r"[\"']([^\"']+)[\"']", line))
            # i gruppi riservati a un repository stanno nel suo blocco
            opened = _GRADLE_REPOSITORY.search(line)
            if opened:
                close()
                groups, seen = [], False
                public = opened[1] in ("google", "mavenCentral", "gradlePluginPortal")
            if _ADDRESS.search(line) and not seen:
                public, seen = not self._foreign(line), True
            for kind, value in _GRADLE_GROUP.findall(line):
                if "Regex" in kind:  # non si esegue: vale la parte fissa iniziale
                    value = re.split(r"[*+?(\[{|^$]|(?<!\\)\.", value.replace("\\\\", "\\"))[0]
                    value = f"{value.replace(chr(92), '')}*"
                elif kind.startswith("Module"):
                    value = f"{value}:*"
                else:
                    value = f"{value}*" if "Subgroups" in kind else f"{value}:*"
                groups.append(value.lower())
        close()

    def _declared(self) -> None:
        """Dipendenze prese da git, da un indirizzo o da una cartella."""
        names = _DEPS.get(self.eco)
        for unit in deps.scan(self.root)[0] if names else ():
            if unit.name in names:
                kind = "npm" if self.eco == "npm" else unit.name
                read = deps.read(self.root, deps.Ecosystem(kind, unit.directory, unit.manifests, ()))
                for d in read.declared:
                    if d.source != "registry":
                        for name in filter(None, (d.name, d.key)):
                            self.private.setdefault(_key(self.eco, name), d.file)

    # ---------------------------------------------------------- lockfile
    def _resolved(self, file: str, name, origin: str, local: bool = False) -> None:
        """Una voce di lockfile: `origin` contiene gli indirizzi da cui il pacchetto è preso."""
        if not isinstance(name, str) or not name:
            return
        key = _key(self.eco, name)
        if local or self._foreign(origin):
            self.private.setdefault(key, file)
        elif self.eco != "npm":
            if _ADDRESS.search(origin):
                self._shown.add(key)
        elif key in _npm_shown(origin):
            self._shown.add(key)

    def _npm_lock(self, file: str, data: dict) -> None:
        pending = [data[k] for k in ("packages", "dependencies") if isinstance(data.get(k), dict)]
        while pending:
            for path, entry in pending.pop().items():
                if not isinstance(entry, dict):
                    continue
                _, inside, last = path.rpartition("node_modules/")
                real = entry.get("name") if isinstance(entry.get("name"), str) else None
                if not inside and ("/" in path or not path) and path[:1] != "@":
                    self._add_own(real)  # il progetto o la cartella di un workspace
                    continue
                version, resolved = (v if isinstance(v, str) else "" for v in (
                    entry.get("version"), entry.get("resolved")))
                self._resolved(file, real or last, f"{resolved} {version}",
                               entry.get("link") is True or resolved.startswith("file:")
                               or version.startswith("file:"))
                if isinstance(entry.get("dependencies"), dict) and not inside:
                    pending.append(entry["dependencies"])

    def _pipfile_lock(self, file: str, data: dict) -> None:
        """Dice l'indice scelto, non l'host usato: vale solo come prova contraria."""
        sources = _table(data.get("_meta") or {}).get("sources")
        urls = {_text(s.get("name")): _text(s.get("url")) for s in _list(sources) if isinstance(s, dict)}
        for section, entries in data.items():
            for name, entry in entries.items() if section != "_meta" and isinstance(entries, dict) else ():
                if isinstance(entry, dict) and (
                        entry.keys() & {"git", "file", "path"}
                        or ("index" in entry and self._elsewhere(urls.get(_text(entry["index"]), "")))):
                    self.private.setdefault(_key(self.eco, name), file)

    def _npm_blocks(self, file: str, name: str, text: str) -> None:
        """yarn.lock, pnpm-lock.yaml e bun.lock: un'intestazione col nome, poi le sue righe."""
        current: set[str] = set()
        origin: list[str] = []

        def close() -> None:
            # gli indirizzi si guardano una volta per blocco, non una per nome
            text = " ".join(origin)
            if self._foreign(text) or re.search(
                    r"@workspace:|\bdirectory:|@file:|@link:|@portal:", text):
                for package in current:
                    self.private.setdefault(package, file)
            else:
                self._shown.update(current & _npm_shown(text))

        for raw in text.split("\n"):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if name == "bun.lock":
                found = re.match(r"\"[^\"]*\"\s?:\s?\[\s?\"(@?[^\"@]+)@([^\"]*)\"", line)
                if found:
                    self._resolved(file, found[1], line,
                                   found[2].startswith(("workspace:", "file:", "link:")))
                continue
            indent = len(raw) - len(raw.lstrip())
            if line.endswith(":") and indent <= 2 and not re.match(r"\w+:$", line):
                close()
                if line.count(",") >= MAX_HEADER_NAMES:
                    raise _Unreadable
                current = {n.lower() for part in line[:-1].split(",") if (n := _npm_name(part))}
                origin = []
            elif re.match(r"\"?(?:resolved|resolution|tarball|repo)\b", line):
                # solo le righe dell'origine: `deprecated` è un testo libero, con indirizzi qualsiasi
                origin.append(unquote(line))
        close()

    def _toml_lock(self, file: str, data: dict) -> None:
        for key in ("package", "packages"):
            for entry in _list(data.get(key)):
                entry = _table(entry)
                source = entry.get("source")
                keys = set(entry) | (set(source) if isinstance(source, dict) else set())
                table = source if isinstance(source, dict) else {}
                registry = table.get("registry")
                local = (keys & {"path", "git", "editable", "directory", "virtual", "vcs", "archive"}
                         or table.get("type") in ("directory", "file", "git", "url")
                         or (isinstance(registry, str) and not _ADDRESS.search(registry))
                         or (self.eco == "crates" and source is None))  # pacchetto del workspace
                origin = " ".join(_strings([entry.get(k) for k in (
                    "source", "url", "sdist", "wheels", "files", "index")]))
                self._resolved(file, entry.get("name"), origin, bool(local))


def _toml(text: str) -> dict:
    """Il TOML letto con i limiti di `deps`; senza `tomllib` (Python 3.10) il file non è letto."""
    if deps.tomllib is None or deps._has_long_key(text):
        raise _Unreadable
    return deps.tomllib.loads(text)


def _inside(data: dict, *path: str) -> dict:
    for part in path:
        data = data.get(part)
        if not isinstance(data, dict):
            return {}
    return data


def _chosen(data: dict, everywhere: bool):
    """(pacchetto, indice) di ogni dipendenza che sceglie un indice, a qualsiasi livello."""
    pending = [(data, everywhere)]
    while pending:
        table, wanted = pending.pop()
        for key, value in table.items():
            for item in value if isinstance(value, list) else (value,):
                if not isinstance(item, dict):
                    continue
                for source in _SOURCE_KEYS if wanted else ():
                    if isinstance(item.get(source), str):
                        yield key, item[source]
                        if isinstance(item.get("package"), str):  # Cargo: `key` è un alias
                            yield item["package"], item[source]
                pending.append((item, wanted or re.search(r"depend|packages|sources", key)
                                is not None))


def _npm_shown(text: str) -> set[str]:
    """I pacchetti nominati dagli indirizzi: un alias non prova nulla sul proprio nome."""
    return {name.lower() for address in _ADDRESS.findall(text)
            for name in _NPM_PATH.findall(unquote(address))}


def _strings(value) -> list[str]:
    out, pending = [], [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, (dict, list)):
            pending += item.values() if isinstance(item, dict) else item
    return out


def _text(value) -> str:
    """Il valore se è testo, altrimenti vuoto: una struttura con alias non si converte mai."""
    return value if isinstance(value, str) else ""


def _table(data) -> dict:
    if not isinstance(data, dict):
        raise ValueError
    return data


def _list(data) -> list:
    if data is not None and not isinstance(data, list):
        raise ValueError
    return data or []


def _xml(text: str) -> ElementTree.Element:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError
    tree = ElementTree.fromstring(text)
    for element in tree.iter():
        if isinstance(element.tag, str):
            element.tag = element.tag.rsplit("}", 1)[-1]
    return tree


def _npm_name(text: str) -> str | None:
    """Il pacchetto di `"@a/b@^1"`, `x@npm:y@1`, `/@a/b@1.0.0(z@2)` o `/@a/b/1.0.0`."""
    text = text.strip().strip("\"'").lstrip("/")
    real = re.search(r"@npm:(@?[^@\s]+)@", text)
    if real:
        return real[1]
    found = re.match(r"(@[^/@\s]+/[^/@\s]+|[^/@\s]+)[@/]", text)
    return found[1] if found else None
