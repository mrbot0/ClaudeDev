"""Indice del codice del repository (decisione F10).

Python si legge con `ast` (nessun codice viene eseguito), JavaScript e TypeScript con espressioni
regolari dopo aver tolto stringhe e commenti; gli altri linguaggi sono solo elencati. Ogni passaggio
è lineare anche su righe lunghissime. `link` collega gli import ai file e restituisce a parte quelli
che sembrano locali ma non si risolvono con certezza.
"""
import ast
import json
import os
import posixpath
import re
import subprocess
import sys
import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from avt import clock, jsonc, sources, testsrc, tools
from avt.errors import AvtError
from avt.links import is_link
from avt.locking import atomic_write_text, file_lock
from avt.paths import team_memory
from avt.result import Detail
from avt.text import clip

EXCLUDED_DIRS = frozenset({".git", "node_modules", ".team-memory", ".venv", "venv", "dist",
                           "build", "__pycache__", ".next", ".nuxt", ".svelte-kit"})
INDEX_PATH = "contesto/indice-codice.json"
SCHEMA_VERSION = 2
MAX_ANALYSED_BYTES = 2 * 1024 * 1024

LANGUAGES = {
    ".py": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".go": "go", ".java": "java", ".rs": "rust", ".c": "c", ".h": "c", ".cpp": "cpp",
    ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".cs": "csharp", ".rb": "ruby", ".php": "php",
    ".kt": "kotlin", ".swift": "swift", ".scala": "scala", ".dart": "dart",
}
PARSED_LANGUAGES = frozenset({"python", "javascript", "typescript"})
JS_LANGUAGES = frozenset({"javascript", "typescript"})
JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".d.ts")
_JS_SOURCES = {".js": (".ts", ".tsx", ".d.ts"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}

_JS_SYMBOL = re.compile(
    r"^[ \t]*export[ \t]+(?:default[ \t]+)?(?:declare[ \t]+)?(?:abstract[ \t]+)?"
    r"(?:async[ \t]+)?(?:function\*?|class|const|let|var|interface|type|enum)[ \t]+"
    r"([A-Za-z_$][\w$]*)", re.MULTILINE)
# `import type x from` riguarda solo i tipi; `import type from` importa un nome qualsiasi
_JS_START = r"(?:(?<=\.\.\.)|(?<![\w.$]))"  # non `x.require`, ma `...require` si
_JS_WORD = re.compile(_JS_START + r"(?:(import|export)\b(\s+type\b(?!\s*(?:from\b|,|=)))?|from\b|require\b)")
_JS_OPEN = re.compile(r"\s*(\(?)\s*")
_MAX_SPEC_CHARS = 300
# le stesse forme cercate nel testo grezzo, per trovare quelle che l'analisi non vede
_JS_RAW = re.compile(
    _JS_START + r"(?:(?:import|require)\s*\(|import\b|from\b)\s*(?:/\*[^\n]{0,300}?\*/\s*)?"
    r"(?:'([^'\n]{1,300})'|\"([^\"\n]{1,300})\"|`([^`\n]{1,300})`)")
_JS_DEAD_LINE = re.compile(r"^[^\S\n]*//", re.MULTILINE)
_PROSE = re.compile(r"[\s(),]")  # `'preso from ' + a + ', '`: testo, non un modulo
_NEAR = 200  # caratteri guardati prima di una stringa o di un commento
_JS_CONFIG = re.compile(r"(?:package|[tj]sconfig[\w.-]*)\.json")


def load(root: Path) -> dict | None:
    """Indice scritto da `build`; None se manca o non è leggibile."""
    path = team_memory(root) / INDEX_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        return None
    return data


def neighbours(index: dict, files: list[str]) -> list[str]:
    """I file indicati, quelli che importano e quelli importati da loro (un livello)."""
    graph = index.get("graph") or {}
    wanted = set(files)
    found = set(files)
    for name in files:
        found.update(graph.get(name) or [])
    for name, targets in graph.items():
        if wanted.intersection(targets):
            found.add(name)
    return sorted(found)


def build(root: Path, paths: list[str] | None, incremental: bool) -> tuple[dict, list[Detail]]:
    """Costruisce e scrive l'indice; `paths` limita la scansione, `incremental` riusa i file invariati."""
    root = Path(root)
    details: list[Detail] = []
    scopes = _scopes(root, paths)
    found = walk(root, scopes, details)
    previous: dict = {}
    if incremental:
        old = load(root)
        if old and old.get("schema_version") == SCHEMA_VERSION:
            previous = old["files"]
    files: dict[str, dict] = {}
    if incremental and paths:  # il resto dell'indice resta com'è
        files.update({k: v for k, v in previous.items() if not _in_scope(k, scopes)})
    for label in sorted(found):
        path = found[label]
        try:
            size = path.stat().st_size
            digest = sources.sha256_file(path)
        except OSError as e:
            details.append(Detail("FILE_UNREADABLE", "warning",
                                  f"File non leggibile, escluso dall'indice: {e.strerror or type(e).__name__}",
                                  label))
            continue
        if size > MAX_ANALYSED_BYTES:
            details.append(Detail("FILE_TOO_LARGE", "warning",
                                  f"File oltre {MAX_ANALYSED_BYTES // (1024 * 1024)} MB: solo elencato, "
                                  "senza analisi", label))
        old_entry = previous.get(label)
        if old_entry and old_entry.get("sha256") == digest:
            files[label] = old_entry
        else:
            files[label] = read_entry(path, label, digest)
            problem = files[label].get("problem")
            if problem and size <= MAX_ANALYSED_BYTES:
                details.append(Detail("PARSE_ERROR", "warning", problem, label))
    files = {k: files[k] for k in sorted(files)}
    missing = sorted({e["language"] for e in files.values()} - PARSED_LANGUAGES)
    if missing:
        details.append(Detail("PARSER_MISSING", "warning",
                              "Nessuna analisi dei simboli per: " + ", ".join(missing)
                              + " (solo elenco dei file)"))
    index = {"schema_version": SCHEMA_VERSION, "built": clock.iso(clock.now()),
             "commit": _git_head(root), "files": files, "graph": link(files).graph}
    target = team_memory(root) / INDEX_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(target):
        atomic_write_text(target, json.dumps(index, ensure_ascii=False, indent=1) + "\n")
    return index, details


def _scopes(root: Path, paths: list[str] | None) -> list[str] | None:
    """Percorsi da scandire come etichette relative alla radice ('' = tutta la radice)."""
    if not paths:
        return None
    base = root.resolve()
    out = []
    for raw in paths:
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        try:
            rel = path.resolve().relative_to(base)
        except ValueError:
            raise AvtError("PATH_OUTSIDE_ROOT",
                           f"Il percorso è fuori dalla radice del progetto: {raw}", "fail") from None
        if not path.exists():
            raise AvtError("PATH_NOT_FOUND", f"Il percorso non esiste: {raw}", "fail")
        out.append("" if rel == Path(".") else rel.as_posix())
    return out


def _in_scope(label: str, scopes: list[str] | None) -> bool:
    if scopes is None:
        return True
    return any(not s or label == s or label.startswith(s + "/") for s in scopes)


def is_code(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in LANGUAGES


def walk(root: Path, scopes: list[str] | None, details: list[Detail],
         wanted: Callable[[str], object] = is_code) -> dict[str, Path]:
    """File il cui nome passa `wanted`, di norma il codice (etichetta -> percorso); i collegamenti
    non si seguono."""
    found: dict[str, Path] = {}

    def skip_link(path: Path) -> None:
        details.append(Detail("SYMLINK_SKIPPED", "warning", "Collegamento simbolico non seguito",
                              _label(root, path)))

    def accept(path: Path) -> None:
        if not wanted(path.name):
            return
        label = _label(root, path)
        if EXCLUDED_DIRS.intersection(label.split("/")[:-1]):
            return
        if is_link(path):
            skip_link(path)
        elif path.is_file():
            found[label] = path

    starts = [root] if scopes is None else [root / s if s else root for s in scopes]
    for start in starts:
        if is_link(start) and start != root:
            skip_link(start)
        elif start.is_file():
            accept(start)
        else:
            for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
                here = Path(dirpath)
                keep = []
                for name in sorted(dirnames):
                    if name in EXCLUDED_DIRS:
                        continue
                    if is_link(here / name):
                        skip_link(here / name)
                    else:
                        keep.append(name)
                dirnames[:] = keep
                for name in filenames:
                    accept(here / name)
    return found


def _label(root: Path, path: Path) -> str:
    return Path(os.path.relpath(path, root)).as_posix()


def _git_head(root: Path) -> str | None:
    git = tools.which("git")
    if git is None:
        return None
    try:
        proc = subprocess.run([git, "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                              text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    sha = proc.stdout.strip()
    return sha if proc.returncode == 0 and re.fullmatch(r"[0-9a-f]{40,64}", sha) else None


Analysis = tuple[list[str], list[str], list[str], str | None]


def read_entry(path: Path, label: str, digest: str) -> dict:
    """La voce dell'indice di un file, letta dal file stesso."""
    language = LANGUAGES[os.path.splitext(label)[1].lower()]
    try:
        too_large = path.stat().st_size > MAX_ANALYSED_BYTES
    except OSError:
        too_large = False  # lo dice `analyse`
    symbols, imports, type_imports, problem = (
        ([], [], [], "File troppo grande, non analizzato") if too_large
        else analyse(path, label, language))
    out = {"sha256": digest, "language": language, "symbols": symbols, "imports": imports}
    if type_imports:
        out["type_imports"] = type_imports
    if problem:
        out["problem"] = problem
    return out


def analyse(path: Path, label: str, language: str) -> Analysis:
    """(simboli, import, import di soli tipi, problema). Con un problema gli elenchi sono parziali:
    vuoti, o con i soli import certi."""
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError as e:
        return [], [], [], f"File non leggibile: {e.strerror or type(e).__name__}"
    if language == "python":
        return _analyse_python(text)
    if language in JS_LANGUAGES:
        symbols, imports, _, problem = _read_js(text)
        return symbols, list(imports), _only_types(imports), problem
    return [], [], [], None


def _only_types(imports: dict[str, bool]) -> list[str]:
    return [spec for spec, typed in imports.items() if typed]


def _analyse_python(text: str) -> Analysis:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except SyntaxError as e:
        return [], [], [], f"Errore di sintassi alla riga {e.lineno}: {e.msg}"
    except (ValueError, MemoryError, RecursionError) as e:
        return [], [], [], f"File Python non analizzabile: {type(e).__name__}"
    symbols = [n.name for n in tree.body
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    typed = {id(stmt) for node in ast.walk(tree)
             if isinstance(node, ast.If) and "TYPE_CHECKING" in (
                 getattr(node.test, "id", None), getattr(node.test, "attr", None))
             for stmt in node.body}
    imports: dict[str, bool] = {}
    for node in ast.walk(tree):
        found = []
        if isinstance(node, ast.Import):
            found = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level + (node.module or "")
            found = [prefix if alias.name == "*" else prefix + ("." if node.module else "") + alias.name
                     for alias in node.names]
        for spec in found:
            imports[spec] = imports.get(spec, True) and id(node) in typed
    return symbols, list(imports), _only_types(imports), None


def analyse_js(text: str) -> Analysis:
    """Come `analyse`, ma fra gli import ci sono anche quelli incerti: con un problema l'elenco
    dice che cosa il file puo importare, non che cosa importa."""
    symbols, imports, doubtful, problem = _read_js(text)
    imports.update(dict.fromkeys(doubtful, False))
    return symbols, list(imports), _only_types(imports), problem


def _read_js(text: str) -> tuple[list[str], dict[str, bool], list[str], str | None]:
    """(simboli, {import certo: e di soli tipi}, import incerti, problema). Conta solo ciò che è
    codice: il testo di commenti, stringhe e modelli non è un import. JSX ed espressioni regolari
    possono pero ingannare la divisione del testo: vedi `_doubtful`."""
    source = testsrc._Source(text, testsrc._C_TOKENS)
    found: list[tuple[int, str, bool]] = []
    typed = False
    for match in _JS_WORD.finditer(source.code):
        if match[1]:
            typed = bool(match[2])
        opened = _JS_OPEN.match(source.code, match.end())
        literal = source.literals.get(opened.end(), "")
        if match[0] == "require" or match[0].startswith("import"):
            valid = opened[1] or match[1]
        else:
            valid = match[0] == "from" and not opened[1]
        spec = literal[1:-1]
        if (not valid or literal[-1:] != literal[:1] or not 0 < len(spec) <= _MAX_SPEC_CHARS
                or "\n" in spec or "${" in spec):
            continue
        found.append((match.start(), spec, typed and match[0] == "from"))
    symbols = list(dict.fromkeys(_JS_SYMBOL.findall(source.code)))
    doubtful, limit = _doubtful(source, {spec for _, spec, only_types in found if not only_types})
    imports: dict[str, bool] = {}
    for start, spec, only_types in found:
        if doubtful and start > limit:
            doubtful.append(spec)
        else:
            imports[spec] = imports.get(spec, True) and only_types
    if not doubtful:
        return symbols, imports, [], None
    doubtful = list(dict.fromkeys(doubtful))
    return symbols, imports, doubtful, (
        "Import non letti con certezza (dentro un modello, o nascosti da testo JSX, da "
        f"un'espressione regolare o da un commento a meta riga): {clip(', '.join(doubtful))}")


def _doubtful(source: testsrc._Source, known: set[str]) -> tuple[list[str], int]:
    """Gli import che il testo grezzo mostra e l'analisi no, e la posizione del primo modello fuori
    posto (dopo, codice e modelli possono essere scambiati). Non e in dubbio cio che sta per intero:
    in una riga che comincia con `//`; in un commento `/*` a inizio riga o dopo `{`, o `//` dopo uno
    spazio e senza `</`; in una stringa o in un modello senza `${`, chiusi e aperti dove il codice
    vuole un valore."""
    text, code = source.text, source.code
    dead = {source.number(match.start()) for match in _JS_DEAD_LINE.finditer(text)}
    hidden = []
    for match in _JS_RAW.finditer(text):
        spec = match[1] or match[2] or match[3]
        if match[0].startswith("from") and _PROSE.search(spec):
            continue
        if (code[match.start()] != text[match.start()] and spec not in known and "${" not in spec
                and source.number(match.start()) not in dead):
            hidden.append((match.start(), match.end(), spec))
    if not hidden:
        return [], len(text)
    out: list[str] = []
    limit = len(text)
    line_end = at = 0  # fino a `line_end` una stringa fuori posto rende incerta la riga
    for start, token in sorted({**source.literals, **source.notes}.items()):
        while at < len(hidden) and hidden[at][0] < start:  # in un'espressione regolare
            out.append(hidden[at][2])
            at += 1
        if at == len(hidden):
            break
        end = start + len(token)
        if start in source.notes:
            lead = text[max(0, start - _NEAR):start].rpartition("\n")[2]
            if token.startswith("//"):
                sure = lead[-1:].isspace() and "</" not in token and line_end <= start < limit
            else:
                sure = lead.rstrip()[-1:] in ("", "{") and token.endswith("*/") and start < limit
        else:
            value = testsrc._BEFORE_REGEX.search(code[max(0, start - _NEAR):start].rstrip()[-20:])
            sure = (value is not None and line_end <= start < limit and len(token) > 1
                    and token[-1] == token[0] and not (token[0] == "`" and "${" in token))
            if value is None and token[0] == "`":
                limit = min(limit, start)
            elif value is None and start >= line_end:
                line_end = text.find("\n", start) + 1 or len(text)
        while at < len(hidden) and hidden[at][0] < end:
            if not sure or hidden[at][1] > end:
                out.append(hidden[at][2])
            at += 1
    return out + [spec for _, _, spec in hidden[at:]], limit


@dataclass
class Links:
    graph: dict[str, list[str]] = field(default_factory=dict)
    type_only: set[tuple[str, str]] = field(default_factory=set)  # archi che servono solo ai tipi
    lost: list[tuple[str, str]] = field(default_factory=list)  # (file, import locale non risolto)


def link(files: dict[str, dict], aliases: tuple[str, ...] = ()) -> Links:
    """Collega gli import ai file del repository. `aliases`: nomi non relativi che in JavaScript
    portano dentro il progetto (vedi `js_aliases`)."""
    modules = python_modules(files)
    exact = {a for a in aliases if not a.endswith("*")}
    prefixes = tuple(a[:-1] for a in aliases if a.endswith("*")) + ("@/", "~/", "#")
    out = Links()
    for label, entry in files.items():
        python = entry["language"] == "python"
        if not python and entry["language"] not in JS_LANGUAGES:
            continue
        only_types = set(entry.get("type_imports") or ())
        targets: dict[str, bool] = {}
        for spec in entry.get("imports") or []:
            if python:
                found = resolve_python(spec, label, modules, files)
                local = spec.startswith(".") or _python_local(spec, modules)
            else:
                found = resolve_js(spec, label, files)
                parts = spec.split("/")
                local = spec.startswith((".", *prefixes)) or any(
                    "/".join(parts[:i]) in exact for i in (1, 2, len(parts)))
            if found is None:
                if local:
                    out.lost.append((label, spec))
            elif found != label:
                targets[found] = targets.get(found, True) and spec in only_types
        if targets:
            out.graph[label] = sorted(targets)
            out.type_only.update((label, t) for t, typed in targets.items() if typed)
    return out


def js_aliases(root: Path, files: dict[str, dict], details: list[Detail]) -> tuple[str, ...]:
    """Nomi non relativi che portano dentro il repository: `name` dei `package.json`, `paths` e
    cartelle sotto `baseUrl` di `tsconfig*.json` e `jsconfig*.json` (`*` in coda: ogni seguito). Una
    configurazione illeggibile finisce in `details`: i suoi nomi non si conoscono."""
    labels = [name for name, e in files.items() if e["language"] in JS_LANGUAGES]
    names: set[str] = set()
    if not labels:
        return ()
    links: list[Detail] = []
    for label, path in walk(root, None, links, _JS_CONFIG.fullmatch).items():
        try:
            with open(path, "rb") as handle:
                raw = handle.read(MAX_ANALYSED_BYTES + 1)
            if len(raw) > MAX_ANALYSED_BYTES:
                raise ValueError
            names.update(_config_names(label, jsonc.loads(raw.decode("utf-8-sig")), labels))
        except (OSError, ValueError, TypeError, RecursionError):
            details.append(Detail("FILE_SKIPPED", "warning",
                                  "Configurazione non leggibile: i suoi alias non si conoscono", clip(label)))
    details += [d for d in links if _JS_CONFIG.fullmatch(posixpath.basename(d.where or ""))]
    return tuple(sorted(names))


def _config_names(label: str, data, labels: list[str]) -> set[str]:
    """I nomi dichiarati da una configurazione; `TypeError` se non ha la forma attesa."""
    if not isinstance(data, dict):
        raise TypeError
    if posixpath.basename(label) == "package.json":
        name = data.get("name")
        return {name} if isinstance(name, str) and name else set()
    options = data.get("compilerOptions") or {}
    if not isinstance(options, dict):
        raise TypeError
    aliases, base = options.get("paths") or {}, options.get("baseUrl")
    if not isinstance(aliases, dict) or not isinstance(base, (str, type(None))):
        raise TypeError
    names = {key.partition("*")[0] + "*" if "*" in key else key for key in aliases}
    if base is not None:
        folder = posixpath.normpath(posixpath.join(posixpath.dirname(label), base))
        start = "" if folder == "." else folder + "/"
        for name in labels:
            if name.startswith(start):
                first, slash, _ = name[len(start):].partition("/")
                names.add(first if slash else first.partition(".")[0])
    return names


class Modules(dict[str, frozenset[str]]):
    """Nome di primo livello -> cartelle da cui si importa. `far` ricorda le ricerche fatte in tutte
    le cartelle, che non dipendono da chi importa."""

    def __init__(self, places: dict[str, frozenset[str]]) -> None:
        super().__init__(places)
        self.far: dict[str, str | None] = {}


def python_modules(files: dict[str, dict], roots: tuple[str, ...] = ()) -> Modules:
    """Nome di primo livello -> cartelle da cui si può importare: la radice del repository, `roots` e
    ogni cartella che non è un pacchetto (senza `__init__.py`)."""
    labels = [name for name, e in files.items() if e["language"] == "python"]
    packages = {posixpath.dirname(n) for n in labels if posixpath.basename(n) == "__init__.py"}
    packages -= {"", *roots}
    found: dict[str, set[str]] = {}
    for label in labels:
        *folders, name = label.split("/")
        place = ""
        for part in (*folders, *([] if name == "__init__.py" else [name[:-3]])):
            if place not in packages:
                found.setdefault(part, set()).add(place)
            place = posixpath.join(place, part)
    return Modules({name: frozenset(places) for name, places in found.items()})


def _python_local(spec: str, modules: Modules) -> bool:
    first = spec.partition(".")[0]
    return first in modules and (first not in sys.stdlib_module_names or "" in modules[first])


def resolve_python(spec: str, origin: str, modules: Modules, files: dict) -> str | None:
    """Il file di un import, `None` se è esterno o se non è uno solo. Un import assoluto si cerca
    nelle cartelle importabili sopra chi importa, altrimenti in tutte. Un nome della libreria
    standard è locale solo alla radice, o se indica un sottomodulo che esiste."""
    if spec.startswith("."):
        dots = len(spec) - len(spec.lstrip("."))
        parts = [p for p in spec[dots:].split(".") if p]
        base = posixpath.dirname(origin)
        for _ in range(dots - 1):
            base = posixpath.dirname(base)
        return _in_places((base,), (parts, parts[:-1]) if parts else (parts,), files, False)
    parts = spec.split(".")
    places = modules.get(parts[0], frozenset())
    standard = parts[0] in sys.stdlib_module_names
    chunks = (parts, parts[:-1]) if len(parts) > 1 else (parts,)
    near = []
    folder = origin
    while folder:
        folder = posixpath.dirname(folder)
        if folder in places:
            near.append(folder)
    if near:
        return _in_places(near, chunks, files, standard)
    if spec not in modules.far:
        modules.far[spec] = _in_places(places, chunks, files, standard)
    return modules.far[spec]


def _in_places(places: Iterable[str], chunks: tuple[list[str], ...], files: dict,
               standard: bool) -> str | None:
    """Il file del primo di `chunks` che si trova nelle cartelle date, `None` se sono piu di uno."""
    for chunk in chunks:
        hits = set()
        for place in places:
            if standard and place and len(chunk) < 2:
                continue
            target = posixpath.join(place, *chunk)
            for candidate in ((target + ".py") if chunk else None,
                              posixpath.join(target, "__init__.py")):
                if candidate and candidate in files:
                    hits.add(candidate)
                    break
            if len(hits) > 1:
                return None
        if hits:
            return hits.pop()
    return None


def resolve_js(spec: str, origin: str, files: dict) -> str | None:
    """Il file di un import relativo, `None` se non si trova."""
    if not spec.startswith("."):
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(origin), spec.partition("?")[0]))
    if target.startswith(".."):
        return None
    target = "" if target == "." else target
    stem, ext = posixpath.splitext(target)
    candidates = [target, *(stem + e for e in _JS_SOURCES.get(ext, ()))]
    candidates += [target + e for e in JS_EXTENSIONS]
    candidates += [posixpath.join(target, "index" + e) for e in JS_EXTENSIONS]
    for candidate in candidates:
        entry = files.get(candidate)
        if entry and entry["language"] in JS_LANGUAGES:
            return candidate
    return None
