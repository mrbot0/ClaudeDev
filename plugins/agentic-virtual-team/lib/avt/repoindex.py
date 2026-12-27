"""Indice del codice del repository (decisione F10).

Python si legge con `ast` (nessun codice viene eseguito), JavaScript e TypeScript con espressioni
regolari; gli altri linguaggi sono solo elencati. Le espressioni regolari usano quantificatori
limitati e classi senza ambiguità, così restano lineari anche su righe lunghissime.
"""
import ast
import json
import os
import posixpath
import re
import subprocess
import warnings
from pathlib import Path

from avt import clock, sources, tools
from avt.errors import AvtError
from avt.links import is_link
from avt.locking import atomic_write_text, file_lock
from avt.paths import team_memory
from avt.result import Detail

EXCLUDED_DIRS = frozenset({".git", "node_modules", ".team-memory", ".venv", "venv", "dist",
                           "build", "__pycache__"})
INDEX_PATH = "contesto/indice-codice.json"
SCHEMA_VERSION = 1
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
JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx")

_JS_SYMBOL = re.compile(
    r"^[ \t]*export[ \t]+(?:default[ \t]+)?(?:declare[ \t]+)?(?:abstract[ \t]+)?"
    r"(?:async[ \t]+)?(?:function\*?|class|const|let|var|interface|type|enum)[ \t]+"
    r"([A-Za-z_$][\w$]*)", re.MULTILINE)
_JS_IMPORT_FROM = re.compile(
    r"\b(?:import|export)\b[\w$*{},\s]{0,500}?\bfrom\s*['\"]([^'\"\n]{1,300})['\"]")
_JS_IMPORT_BARE = re.compile(r"\bimport\s*['\"]([^'\"\n]{1,300})['\"]")
_JS_CALL = re.compile(r"\b(?:require|import)\s*\(\s*['\"]([^'\"\n]{1,300})['\"]\s*\)")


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
    found = _walk(root, scopes, details)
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
        language = LANGUAGES[os.path.splitext(label)[1].lower()]
        old_entry = previous.get(label)
        if old_entry and old_entry.get("sha256") == digest:
            files[label] = old_entry
        elif size > MAX_ANALYSED_BYTES:
            files[label] = {"sha256": digest, "language": language, "symbols": [], "imports": []}
        else:
            symbols, imports, problem = _analyse(path, label, language)
            if problem:
                details.append(Detail("PARSE_ERROR", "warning", problem, label))
            files[label] = {"sha256": digest, "language": language, "symbols": symbols,
                            "imports": imports}
    files = {k: files[k] for k in sorted(files)}
    missing = sorted({e["language"] for e in files.values()} - PARSED_LANGUAGES)
    if missing:
        details.append(Detail("PARSER_MISSING", "warning",
                              "Nessuna analisi dei simboli per: " + ", ".join(missing)
                              + " (solo elenco dei file)"))
    index = {"schema_version": SCHEMA_VERSION, "built": clock.iso(clock.now()),
             "commit": _git_head(root), "files": files, "graph": _graph(files)}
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


def _walk(root: Path, scopes: list[str] | None, details: list[Detail]) -> dict[str, Path]:
    """File di codice da indicizzare (etichetta -> percorso); i collegamenti non si seguono."""
    found: dict[str, Path] = {}

    def skip_link(path: Path) -> None:
        details.append(Detail("SYMLINK_SKIPPED", "warning", "Collegamento simbolico non seguito",
                              _label(root, path)))

    def accept(path: Path) -> None:
        if os.path.splitext(path.name)[1].lower() not in LANGUAGES:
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


def _analyse(path: Path, label: str, language: str) -> tuple[list[str], list[str], str | None]:
    """(simboli, import, problema); un problema lascia l'elenco dei simboli vuoto."""
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError as e:
        return [], [], f"File non leggibile: {e.strerror or type(e).__name__}"
    if language == "python":
        return _analyse_python(text)
    if language in JS_LANGUAGES:
        return _analyse_js(text)
    return [], [], None


def _analyse_python(text: str) -> tuple[list[str], list[str], str | None]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except SyntaxError as e:
        return [], [], f"Errore di sintassi alla riga {e.lineno}: {e.msg}"
    except (ValueError, MemoryError, RecursionError) as e:
        return [], [], f"File Python non analizzabile: {type(e).__name__}"
    symbols = [n.name for n in tree.body
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level + (node.module or "")
            for alias in node.names:
                if alias.name == "*":
                    imports.append(prefix)
                elif node.module:
                    imports.append(f"{prefix}.{alias.name}")
                else:
                    imports.append(prefix + alias.name)
    return symbols, list(dict.fromkeys(imports)), None


def _analyse_js(text: str) -> tuple[list[str], list[str], str | None]:
    symbols = list(dict.fromkeys(_JS_SYMBOL.findall(text)))
    imports: list[str] = []
    for pattern in (_JS_IMPORT_FROM, _JS_IMPORT_BARE, _JS_CALL):
        imports.extend(pattern.findall(text))
    return symbols, list(dict.fromkeys(imports)), None


def _graph(files: dict[str, dict]) -> dict[str, list[str]]:
    """Archi dei soli import che puntano a file presenti nel repository."""
    modules = _python_modules(files)
    graph: dict[str, list[str]] = {}
    for label, entry in files.items():
        targets = set()
        for spec in entry.get("imports") or []:
            if entry["language"] == "python":
                found = _resolve_python(spec, label, modules, files)
            elif entry["language"] in JS_LANGUAGES:
                found = _resolve_js(spec, label, files)
            else:
                found = None
            if found and found != label:
                targets.add(found)
        if targets:
            graph[label] = sorted(targets)
    return graph


def _python_modules(files: dict[str, dict]) -> dict[str, str]:
    """Nome puntato -> file, dalla radice del repository e dalla radice del pacchetto."""
    modules: dict[str, str] = {}
    for label, entry in files.items():
        if entry["language"] != "python":
            continue
        parts = label[:-3].split("/")
        is_package = parts[-1] == "__init__"
        if is_package:
            parts = parts[:-1]
        if not parts:
            continue
        modules.setdefault(".".join(parts), label)
        folders = label.split("/")[:-1]
        start = len(folders)
        while start > 0 and "/".join(folders[:start]) + "/__init__.py" in files:
            start -= 1
        modules.setdefault(".".join(parts[start:]), label)
    return modules


def _resolve_python(spec: str, origin: str, modules: dict[str, str], files: dict) -> str | None:
    if not spec.startswith("."):
        return modules.get(spec) or (modules.get(spec.rpartition(".")[0]) if "." in spec else None)
    dots = len(spec) - len(spec.lstrip("."))
    parts = [p for p in spec[dots:].split(".") if p]
    base = posixpath.dirname(origin)
    for _ in range(dots - 1):
        base = posixpath.dirname(base)
    for chunk in (parts, parts[:-1]) if parts else (parts,):
        target = posixpath.join(base, *chunk) if chunk else base
        for candidate in ((target + ".py") if chunk else None, posixpath.join(target, "__init__.py")):
            if candidate and candidate in files:
                return candidate
    return None


def _resolve_js(spec: str, origin: str, files: dict) -> str | None:
    if not spec.startswith("."):
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(origin), spec))
    if target.startswith(".."):
        return None
    candidates = [target]
    stem, ext = posixpath.splitext(target)
    if ext in (".js", ".jsx"):
        candidates += [stem + ".ts", stem + ".tsx"]
    candidates += [target + e for e in JS_EXTENSIONS]
    candidates += [posixpath.join(target, "index" + e) for e in JS_EXTENSIONS]
    for candidate in candidates:
        entry = files.get(candidate)
        if entry and entry["language"] in JS_LANGUAGES:
            return candidate
    return None
