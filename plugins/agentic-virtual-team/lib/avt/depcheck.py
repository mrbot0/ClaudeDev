"""`deps-check.py`: manifest e lockfile allineati, dipendenze mancanti, inutilizzate, in conflitto o
ripetute (M2).

Legge soltanto: né comandi né rete, e l'indice del codice non si scrive. Le importazioni vengono dalle
regole di `avt.repoindex` (Python, JavaScript, TypeScript); per Cargo e Go non si leggono e lo si
dichiara (`IMPORTS_NOT_CHECKED`). In Python il nome importato può non essere quello del pacchetto:
valgono una tabella dei casi noti e la somiglianza (`dateutil` in `python-dateutil`).

`MISSING_DEPENDENCY` è un errore solo per un'importazione certa: a livello di modulo, senza condizioni,
fuori dai file di build e di configurazione, con un nome che non è del progetto."""

import ast
import os
import posixpath
import re
import sys
import warnings
from collections import defaultdict
from pathlib import Path

from avt import deps, inputs, jsonc, pkgtools, repoindex, versions
from avt.deps import Declared, Ecosystem, Manifest
from avt.errors import AvtError
from avt.result import Detail, Status
from avt.text import CappedDetails, clip

_LANGUAGES = {"python": "python", "javascript": "npm", "typescript": "npm"}
_JS_MANAGERS = frozenset({"npm", "pnpm", "yarn", "bun"})
_MAX_SPECS = 20       # specifiche diverse dello stesso pacchetto confrontate a coppie
_MAX_SIMILAR = 2000   # nomi non dichiarati per cui si cerca una somiglianza
_NPM_NAME = re.compile(r"(?:@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*")
_NODE = frozenset(
    "assert async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel "
    "dns domain events fs http http2 https inspector module net os path perf_hooks process punycode "
    "querystring readline repl stream string_decoder sys timers tls trace_events tty url util v8 vm "
    "wasi worker_threads zlib".split())
# nome importato -> pacchetti che lo forniscono, quando i due nomi non si somigliano
_PYTHON = {
    "PIL": ("pillow",), "cv2": ("opencv-python", "opencv-python-headless", "opencv-contrib-python"),
    "bs4": ("beautifulsoup4",), "sklearn": ("scikit-learn",), "skimage": ("scikit-image",),
    "Crypto": ("pycryptodome", "pycrypto"), "Cryptodome": ("pycryptodomex",),
    "OpenSSL": ("pyopenssl",), "serial": ("pyserial",), "usb": ("pyusb",), "magic": ("python-magic",),
    "MySQLdb": ("mysqlclient",), "psycopg2": ("psycopg2-binary",), "fitz": ("pymupdf",),
    "docx": ("python-docx",), "pptx": ("python-pptx",), "win32com": ("pywin32",),
    "pythoncom": ("pywin32",), "pywintypes": ("pywin32",), "winerror": ("pywin32",),
    "servicemanager": ("pywin32",), "pkg_resources": ("setuptools",),
    "zmq": ("pyzmq",), "gi": ("pygobject",), "wx": ("wxpython",), "ruamel": ("ruamel-yaml",),
    "past": ("future",), "_pytest": ("pytest",), "mpl_toolkits": ("matplotlib",),
    "pylab": ("matplotlib",), "grpc": ("grpcio",), "slugify": ("python-slugify",),
    "faiss": ("faiss-cpu", "faiss-gpu"), "git": ("gitpython",), "markdown": ("markdown",),
    "google": ("protobuf",), "socks": ("pysocks",), "attr": ("attrs",),
    "ldap": ("python-ldap",), "nacl": ("pynacl",),
}
_MAX_LISTED = 5000    # voci lette in una cartella per riconoscere i moduli del progetto
_MAX_TSCONFIG = 100
# nomi che dà lo strumento, non un pacchetto dichiarato: k6, Next.js, Docusaurus
_PROVIDED = re.compile(r"(?:k6|server-only|client-only)|@(?:site|generated|theme)/.*")
_ALIAS = re.compile(r"\balias\b|\bmoduleNameMapper\b")  # nomi dati da un bundler o da jest
_CODE_SUFFIXES = (".py", ".pyi", ".pyd", ".so", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue")
# file di build o di configurazione: girano con gli strumenti di sviluppo, non con il programma
_TOOLING = re.compile(r"(?:setup|noxfile|conf|fabfile|tasks)\.py|\..*|.*\.config\.[a-z]+"
                      r"|(?:gulpfile|gruntfile|karma\.conf|webpack\..*)\.[a-z]+", re.I)
# commenti e modelli di testo, da togliere; i testi restano (anche non chiusi: una riga)
_JS_NOISE = re.compile(r"""("(?:[^"\\\n]|\\.)*"?|'(?:[^'\\\n]|\\.)*'?)|//[^\n]*"""
                       r"""|/\*(?:[^*]|\*(?!/))*(?:\*/)?|`(?:[^`\\]|\\.)*`?""", re.S)
_JS_FROM = re.compile(r"""(?:^|;)[ \t]*(?:import|export)\b([\w$*{},\s]{0,500}?)\bfrom\s{0,20}"""
                      r"""['"]([^'"\n]{1,300})['"]""", re.M)
_JS_PLAIN = re.compile(r"""(?:^|;)[ \t]*import\s{0,20}['"]([^'"\n]{1,300})['"]"""
                       r"""|^(?:(?:const|let|var)\s[\w${},\s:]{1,300}=\s{0,20})?require\(\s{0,20}"""
                       r"""['"]([^'"\n]{1,300})['"]""", re.M)
_JS_TYPES = re.compile(r"\s*type\b.*|\s*\{(?:\s*type\s[^{},]*,?)+\s*\}\s*", re.S)


def label(eco: Ecosystem) -> str:
    return f"{eco.name} ({clip(eco.directory)})"


def load(root: Path) -> tuple[list[tuple[Ecosystem, Manifest]], list[Detail]]:
    """Ecosistemi letti e avvisi della visita. Nessun manifest -> un solo `NO_PACKAGE_SOURCES`."""
    ecosystems, skipped = deps.scan(root)
    if not ecosystems:
        skipped.append(Detail("NO_PACKAGE_SOURCES", "warning",
                              "Nessun manifest e nessun lockfile nel progetto"))
    return [(eco, deps.read(root, eco)) for eco in ecosystems], skipped


def check(root: Path) -> tuple[Status, list[Detail], dict]:
    root = Path(root)
    found, notes = load(root)
    details = CappedDetails()
    truncated = any(d.code == "WALK_TRUNCATED" for d in notes)
    extra = {"ecosystems": [label(eco) for eco, _ in found], "specs_not_compared": 0}
    for eco, manifest in found:
        details.extend(manifest.problems)
        if eco.supported:
            details.extend(_lock_details(eco, manifest, truncated, extra))
            details.extend(_repeated(eco, manifest.declared))
    if found:
        _Imports(root, found, truncated, details).check()
    extra["imports_not_checked"] = sorted({label(eco) for eco, _ in found if eco.name in ("cargo", "go")})
    details.extend(notes)  # in fondo: possono essere molti
    out = details.result()
    return pkgtools.verdict(out), out, extra


# ---------------------------------------------------------------- lockfile
def _where(declared: Declared) -> str:
    return clip(declared.file) + (f":{declared.line}" if declared.line else "")


def unreadable_lock(eco: Ecosystem, manifest: Manifest) -> bool:
    """Un lockfile c'è ma non si è letto: non si può dire che manchi."""
    shown = {clip(lock) for lock in eco.lockfiles}
    return any((p.where or "").split(":")[0] in shown for p in manifest.problems)


def uncovered(eco: Ecosystem, manifest: Manifest) -> dict[str, list[str]]:
    """Manifest senza lockfile -> dipendenze senza una versione bloccata. Un `pyproject.toml` le cui
    dipendenze sono tutte fissate in un file requirements accanto è coperto."""
    if unreadable_lock(eco, manifest):
        return {}
    pinned = {p.name for p in manifest.locked}
    out = {}
    for file in manifest.unlocked:
        names = {d.name for d in manifest.declared
                 if d.file == file and d.source != "path" and d.name not in pinned}
        if names:
            out[file] = sorted(names)
    return out


def _lock_details(eco: Ecosystem, manifest: Manifest, truncated: bool, extra: dict):
    if eco.lockfiles and not eco.manifests and not truncated:
        yield Detail("LOCK_OUT_OF_SYNC", "error", "Lockfile senza il suo manifest",
                     clip(eco.lockfiles[0]))
        return
    loose = uncovered(eco, manifest)
    for file, names in loose.items():
        yield Detail("LOCK_OUT_OF_SYNC", "error",
                     f"Nessun lockfile copre il manifest: {len(names)} dipendenze senza versione "
                     f"bloccata ({clip(', '.join(names[:5]))})", clip(file))
    unread = unreadable_lock(eco, manifest)
    locked = manifest.versions()
    for d in manifest.declared:
        # un requirements senza `==` non è disallineato: è non riproducibile, lo dice lock-verify
        if (d.source != "registry" or d.indirect or d.file in loose or unread
                or deps._is_requirements(d.file)):
            continue
        name, spec = clip(d.name), clip(d.spec) or "qualsiasi versione"
        found = locked.get(d.name)
        if found is None:
            if eco.name == "npm" and d.scope == "optional":
                continue
            peer = d.group == "peerDependencies"
            yield Detail("LOCK_OUT_OF_SYNC", "warning" if peer else "error",
                         f"{name} ({spec}) è nel manifest ma manca nel lockfile", _where(d))
            continue
        results = [versions.satisfies(eco.name, v, d.spec) for v in found]
        if True in results:
            continue
        if None in results:
            extra["specs_not_compared"] += 1
            continue
        yield Detail("LOCK_OUT_OF_SYNC", "error",
                     f"{name}: il manifest chiede {spec}, il lockfile ha {clip(', '.join(found))}",
                     _where(d))


# ---------------------------------------------------------------- doppioni e conflitti
def _repeated(eco: Ecosystem, declared: list[Declared]):
    groups: dict[tuple, list[Declared]] = defaultdict(list)
    seen: set[tuple] = set()
    for d in declared:
        if d.indirect:
            continue
        groups[(d.name, d.marker)].append(d)
        if eco.name == "npm":
            if d.group == "peerDependencies":  # ripetuta in devDependencies è l'uso normale
                continue
            place = (d.file, d.name)
        else:
            place = (d.file, d.group, d.name, d.marker)
        if place in seen:
            yield Detail("DUPLICATE_DEPENDENCY", "warning",
                         f"{clip(d.name)} è dichiarata più volte", _where(d))
        seen.add(place)
    for (name, _), entries in groups.items():
        specs: dict[str, Declared] = {}
        for d in entries:
            if d.source == "registry" and d.spec and len(specs) < _MAX_SPECS:
                specs.setdefault(d.spec, d)
        listed = list(specs.values())
        for i, first in enumerate(listed):
            other = next((o for o in listed[i + 1:]
                          if versions.disjoint(eco.name, first.spec, o.spec)), None)
            if other is not None:
                # npm e Cargo possono installare due versioni per due pacchetti dello stesso progetto
                legal = eco.name == "cargo" or (eco.name == "npm" and first.file != other.file)
                yield Detail("VERSION_CONFLICT", "warning" if legal else "error",
                             f"{clip(name)}: {clip(first.spec)} ({_where(first)}) e "
                             f"{clip(other.spec)} non hanno versioni in comune", _where(other))
                break


# ---------------------------------------------------------------- importazioni
def _squash(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _package(spec: str) -> str | None:
    """Pacchetto npm di un'importazione, `None` per file, moduli di Node e alias evidenti."""
    if spec.startswith((".", "/", "#", "node:", "~", "@/")) or ":" in spec:
        return None
    name = "/".join(spec.split("/")[:2 if spec.startswith("@") else 1])
    return name if _NPM_NAME.fullmatch(name) and name not in _NODE else None


def _python_imports(text: str) -> tuple[dict[str, bool], str | None]:
    """({nome importato: è certa}, problema). Certa: un'istruzione del modulo, non dentro `try`, `if`,
    funzioni o classi."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, MemoryError, RecursionError) as exc:
        return {}, f"file Python non analizzabile ({type(exc).__name__})"
    certain = {id(node) for node in tree.body}
    found: dict[str, bool] = {}
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names = [node.module]
        for name in names:
            top = name.split(".", 1)[0]
            found[top] = found.get(top, False) or id(node) in certain
    return found, None


def _js_imports(text: str) -> dict[str, bool]:
    """{pacchetto: è certa}. Certa: `import`/`export … from` non di soli tipi, o `require` a inizio
    riga senza rientro; commenti e modelli di testo non contano."""
    plain = _JS_NOISE.sub(lambda m: m[1] or " ", text)
    certain = {spec for clause, spec in _JS_FROM.findall(plain) if not _JS_TYPES.fullmatch(clause)}
    certain |= {a or b for a, b in _JS_PLAIN.findall(plain)}
    found: dict[str, bool] = {}
    for spec in {*repoindex._analyse_js(text)[1], *certain}:
        if name := _package(spec):
            found[name] = found.get(name, False) or spec in certain
    return found


class _Imports:
    """Confronta le importazioni di ogni file con i manifest della sua cartella e di quelle sopra; se
    lì non ce ne sono, con tutti quelli della stessa lingua."""

    def __init__(self, root: Path, found: list[tuple[Ecosystem, Manifest]], truncated: bool,
                 details: CappedDetails) -> None:
        self.root = root
        self.found = found
        self.truncated = truncated
        self.details = details
        self.declared: dict[str, dict[str, dict[str, list[Declared]]]] = {"python": {}, "npm": {}}
        self.used: set[tuple[str, str, str]] = set()
        self.with_code: set[tuple[str, str]] = set()
        self.chains: dict[tuple[str, str], tuple[str, ...]] = {}
        self.squashed: dict[tuple, dict[str, list[tuple[str, str]]]] = {}
        self.answers: dict[tuple, bool] = {}
        self.listed: dict[str, frozenset[str]] = {}
        # (lingua, manifest, nome) -> [file, importazione certa]
        self.missing: dict[tuple[str, tuple, str], list] = {}
        self.similar = 0
        self.aliased: set[str] = set()  # cartelle con alias che non si leggono
        self.unread = {"npm" if eco.name in _JS_MANAGERS else eco.name for eco, m in found
                       if any(p.code in deps.NOT_RUN_CODES for p in m.problems)}
        for eco, manifest in found:
            if eco.name not in self.declared:
                continue
            for file in eco.manifests:
                self.declared[eco.name].setdefault(self._folder(file), {})
            for d in manifest.declared:
                self.declared[eco.name].setdefault(self._folder(d.file), {}).setdefault(
                    d.key if eco.name == "npm" else d.name, []).append(d)

    @staticmethod
    def _folder(file: str) -> str:
        folder = posixpath.dirname(file)
        if deps._is_requirements(file) and posixpath.basename(folder) == "requirements":
            return posixpath.dirname(folder)
        return folder

    def _chain(self, language: str, folder: str) -> tuple[str, ...]:
        """Cartelle con un manifest visibili da `folder`."""
        key = (language, folder)
        if key not in self.chains:
            known = self.declared[language]
            own = (folder,) if folder in known else ()
            above = self._chain(language, posixpath.dirname(folder)) if folder else ()
            self.chains[key] = own + above
        return self.chains[key]

    def check(self) -> None:
        files = self._files()
        # moduli Python lontani dal file: possono contare su `sys.path`, quindi solo un avviso
        far = {part.removesuffix(".py").removesuffix(".pyi") for label, language, _ in files
               if language == "python" for part in label.split("/")}
        exact, prefixes, bases = self._aliases()
        own = self._npm_names()
        for file, language, imports in files:
            eco = _LANGUAGES[language]
            known = self.declared[eco]
            if not known:
                continue
            folder = posixpath.dirname(file)
            chain = self._chain(eco, folder) or tuple(sorted(known))
            self.with_code.update((eco, place) for place in chain)
            places = {p for c in chain for p in (c, posixpath.join(c, "src"))}
            places |= bases if eco == "npm" else set(pkgtools._above(folder or "."))
            tooling = _TOOLING.fullmatch(posixpath.basename(file)) is not None
            for name, certain in imports.items():
                if eco == "python" and name in sys.stdlib_module_names:
                    continue
                if self._declared(eco, chain, name):
                    continue
                if eco == "npm" and (_PROVIDED.fullmatch(name) or name.startswith("@docusaurus/")
                                     and self._declared(eco, chain, "@docusaurus/core")):
                    continue
                if eco == "npm" and (name in own or name in exact or f"{name}/".startswith(prefixes)):
                    continue
                if any(name.split("/")[0] in self._listing(place) for place in places):
                    continue
                entry = self.missing.setdefault((eco, chain, name), [[], False])
                sure = certain and not tooling and not (eco == "python" and name in far)
                if sure and not entry[1]:
                    entry[0].insert(0, file)  # si mostra il file che decide
                else:
                    entry[0].append(file)
                entry[1] = entry[1] or sure
        self._report()

    def _listing(self, folder: str) -> frozenset[str]:
        """Cartelle e file di codice di `folder`, senza suffisso: moduli e alias del progetto."""
        if folder not in self.listed:
            names = set()
            try:
                if pkgtools.inside("", folder) is None:
                    raise AvtError("INPUT_OUTSIDE_ROOT", "fuori dal progetto", "fail")
                inputs.resolve(self.root, folder, kind="dir", label="cartella",
                               missing_code="INPUT_NOT_FOUND")  # nessun collegamento
                with os.scandir(self.root / folder) as entries:
                    for _, entry in zip(range(_MAX_LISTED), entries):
                        stem, suffix = posixpath.splitext(entry.name)
                        if suffix in _CODE_SUFFIXES:
                            names.add(stem.split(".")[0] if suffix in (".so", ".pyd") else stem)
                        elif entry.name not in deps._SKIPPED_DIRS and entry.is_dir(follow_symlinks=False):
                            names.add(entry.name)
            except (AvtError, OSError):
                pass  # la cartella non c'è (spesso `src`)
            self.listed[folder] = frozenset(names)
        return self.listed[folder]

    def _files(self) -> list[tuple[str, str, dict[str, bool]]]:
        problems: list[Detail] = []
        out = []
        for name, path in sorted(repoindex._walk(self.root, None, problems).items()):
            language = repoindex.LANGUAGES[posixpath.splitext(name)[1].lower()]
            if language not in _LANGUAGES or deps._SKIPPED_DIRS.intersection(name.split("/")[:-1]):
                continue
            imports: dict[str, bool] = {}
            try:
                problem = None
                if path.stat().st_size > repoindex.MAX_ANALYSED_BYTES:
                    problem = "file troppo grande"
                else:
                    text = path.read_bytes().decode("utf-8-sig", errors="replace")
                    if language == "python":
                        imports, problem = _python_imports(text)
                    else:
                        imports = _js_imports(text)
                        if _TOOLING.fullmatch(posixpath.basename(name)) and _ALIAS.search(text):
                            self.aliased.update(self._chain("npm", posixpath.dirname(name))[:1])
            except OSError as exc:
                problem = f"file non leggibile ({type(exc).__name__})"
            if problem:
                self.details.add(Detail("PARSE_ERROR", "warning", f"Importazioni non lette: {problem}",
                                        clip(name)))
            out.append((name, language, imports))
        return out

    def _declared(self, eco: str, chain: tuple, name: str) -> bool:
        key = (eco, chain, name)
        if key not in self.answers:
            matches = self._matches(eco, chain, name)
            self.used.update((eco, folder, package) for folder, package in matches)
            self.answers[key] = bool(matches)
        return self.answers[key]

    def _matches(self, eco: str, chain: tuple, name: str) -> list[tuple[str, str]]:
        known = self.declared[eco]
        if eco == "npm":
            types = "@types/" + (name[1:].replace("/", "__") if name[0] == "@" else name)
            wanted = (name, types)
        else:
            table = ("pywin32",) if name.startswith("win32") else _PYTHON.get(name, ())
            wanted = (deps.normalize(name), *table)
        found = [(folder, w) for folder in chain for w in wanted if w in known[folder]]
        if eco == "npm" or (found and name != "google"):
            return found
        short = _squash(name)
        if len(short) < 3 or self.similar >= _MAX_SIMILAR:
            return found
        self.similar += 1
        if chain not in self.squashed:
            names: dict[str, list[tuple[str, str]]] = {}
            for folder in chain:
                for package in known[folder]:
                    names.setdefault(_squash(package), []).append((folder, package))
            self.squashed[chain] = names
        return found + [place for text, places in self.squashed[chain].items() if short in text
                        for place in places]

    def _npm_names(self) -> set[str]:
        """I nomi dei pacchetti del progetto stesso (anche dei workspace)."""
        names = set()
        for eco, _ in self.found:
            for file in eco.manifests if eco.name in _JS_MANAGERS else ():
                data = self._json(file)
                if isinstance(data.get("jest"), dict) and "moduleNameMapper" in data["jest"]:
                    self.aliased.add(posixpath.dirname(file))
                if isinstance(data.get("name"), str):
                    names.add(data["name"])
        return names

    def _json(self, file: str) -> dict:
        try:
            data = jsonc.loads(inputs.read_text(self.root, file, label=clip(file),
                                                missing_code="INPUT_NOT_FOUND")[1])
        except (AvtError, ValueError, RecursionError):
            return {}  # un manifest rotto è già segnalato; un tsconfig rotto non dà alias
        return data if isinstance(data, dict) else {}

    def _aliases(self) -> tuple[set[str], tuple[str, ...], set[str]]:
        """(alias esatti, prefissi, cartelle `baseUrl`) dei tsconfig e jsconfig accanto ai manifest e
        di quelli che nominano con `references` ed `extends`."""
        exact: set[str] = set()
        prefixes: set[str] = set()
        bases: set[str] = set()
        pending = [posixpath.join(folder, name) for folder in self.declared["npm"]
                   for name in ("tsconfig.json", "tsconfig.base.json", "jsconfig.json")]
        seen: set[str] = set()
        while pending and len(seen) < _MAX_TSCONFIG + 3 * len(self.declared["npm"]):
            file = posixpath.normpath(pending.pop(0))
            if file in seen:
                continue
            seen.add(file)
            data, folder = self._json(file), posixpath.dirname(file)
            options = data.get("compilerOptions")
            options = options if isinstance(options, dict) else {}
            base = pkgtools.inside(folder, options.get("baseUrl"))
            if base is not None:
                bases.add(base)
            named = []
            for pattern in options["paths"] if isinstance(options.get("paths"), dict) else ():
                before, star, _ = pattern.partition("*")
                (prefixes if star else exact).add(before)
            extends = data.get("extends")
            for item in extends if isinstance(extends, list) else [extends]:
                if isinstance(item, str) and item.startswith("."):
                    named.append(item if item.endswith(".json") else item + ".json")
            references = data.get("references")
            for item in references if isinstance(references, list) else []:
                path = item.get("path") if isinstance(item, dict) else None
                if isinstance(path, str):
                    named.append(path if path.endswith(".json") else path + "/tsconfig.json")
            # un percorso fuori dal progetto non si apre
            pending += [p for p in (pkgtools.inside(folder, item) for item in named) if p]
        return exact, tuple(sorted(prefixes - {""})), bases

    def _report(self) -> None:
        by_file: list[Detail] = []
        for (eco, chain, name), (files, certain) in self.missing.items():
            doubt = ""
            if eco in self.unread or self.truncated:  # la dichiarazione può essere lì
                doubt = "non tutti i manifest si leggono"
            elif not certain:
                doubt = "importazione facoltativa, di soli tipi, di configurazione o di un modulo lontano"
            elif eco == "npm" and self.aliased.intersection(chain):
                doubt = "può essere un alias della configurazione di un bundler o di jest"
            elif eco == "python" and name not in _PYTHON and any(
                    (eco, folder, package) not in self.used
                    for folder in chain for package in self.declared[eco][folder]):
                doubt = "può essere il nome importato di una dipendenza che non risulta usata"
            more = f" e altri {len(files) - 1} file" if len(files) > 1 else ""
            by_file.append(Detail(
                "MISSING_DEPENDENCY", "warning" if doubt else "error",
                f"{clip(name)} è importato ma nessun manifest letto lo dichiara{more}"
                + (f" ({doubt})" if doubt else ""), clip(files[0])))
        self.details.extend(sorted(by_file, key=lambda d: (d.where or "", d.message)))
        for eco, manifest in self.found:
            direct = [d for d in manifest.declared if not d.indirect]
            if not eco.supported or not direct:
                continue
            if eco.name not in self.declared:
                self.details.add(Detail(
                    "IMPORTS_NOT_CHECKED", "warning", f"Importazioni {eco.name} non lette: dipendenze "
                    "mancanti e inutilizzate non controllate", clip(eco.directory)))
                continue
            idle, reported = set(), set()
            for d in direct:
                folder = self._folder(d.file)
                name = d.key if eco.name == "npm" else d.name
                if (eco.name, folder) not in self.with_code:
                    idle.add(folder)
                elif ((eco.name, folder, name) not in self.used and (folder, name) not in reported
                      and not name.startswith("@types/") and d.group != "peerDependencies"):
                    reported.add((folder, name))
                    self.details.add(Detail(
                        "UNUSED_DEPENDENCY", "warning", f"{clip(name)} non è importata da nessun file "
                        "(può essere un plugin o uno strumento)", _where(d)))
            for folder in sorted(idle):
                self.details.add(Detail(
                    "IMPORTS_NOT_CHECKED", "warning", f"Nessun file di codice {eco.name} sotto il "
                    "manifest: importazioni non controllate", clip(folder) or "."))
