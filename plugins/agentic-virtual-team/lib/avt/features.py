"""Funzioni presenti nel codice e loro confronto con cio che e stato chiesto (03 §6.1).

`inventory` elenca endpoint, rotte dell'interfaccia, schermate, componenti e comandi con file e
riga: solo le forme di `COVERAGE`. Non e mai un elenco completo: dichiara linguaggi e file non letti e
i punti dove si vede che c'e altro (`certain=False`), e il resto lo cerca chi analizza. `gap`
collega un requisito al codice in due modi soli: l'ID scritto accanto (00 §4.3) o la mappa delle
funzioni, scritta da chi analizza. Nomi simili non sono mai una prova."""

import ast
import bisect
import csv
import io
import itertools
import json
import os
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import apiimpl, commits, i18n, inputs, pkgtools, repoindex, requirements, routes_text, testsrc
from .errors import AvtError
from .redact import redact
from .result import Detail
from .text import CappedDetails, clip
from .walk import bounded_walk

COVERAGE = {
    "endpoint": "rotte HTTP con percorso scritto di FastAPI, Flask, Express, NestJS, Spring, ASP.NET e "
                "router Go",
    "rotta": "`<Route path>` e oggetti `path:` nei file che importano un router di React, Vue, Angular o "
             "simili",
    "schermata": "file nelle cartelle pages, screens e views, page.tsx sotto app, +page.svelte, HTML",
    "componente": "funzioni e classi React con la maiuscola in .jsx e .tsx, file .vue e .svelte",
    "comando": "click, typer, argparse, commander, yargs; bin di package.json; scripts di pyproject.toml",
}
KINDS = tuple(COVERAGE)
MAX_LISTED = 1000
MAX_ITEMS = 50_000
MAX_DOUBTS = 100
MAX_FUNCTIONS = 2000
MAX_CITED = 20  # punti del codice elencati per requisito
_JS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
_MARKUP = {".vue": "vue", ".svelte": "svelte", ".html": "html"}
# interfacce non lette: contano come linguaggi non letti
_TEMPLATES = {".astro", ".cshtml", ".razor", ".jsp", ".erb", ".twig", ".jinja2", ".hbs", ".ejs", ".mdx"}
_MANIFESTS = {"package.json", "pyproject.toml", "setup.cfg"}
# di norma generate: non si leggono, ma se contengono codice si dice
_BUILD_DIRS = {"build", "dist"}
_SKIPPED_DIRS = repoindex.EXCLUDED_DIRS - _BUILD_DIRS
# lette solo per gli endpoint: comandi e schermate in questi linguaggi non si vedono
_PARTIAL = {"java", "kotlin", "csharp", "go"}
# non sono il prodotto: prototipi usa-e-getta
_NOT_PRODUCT = {"prototipi"}
_DOCUMENTS = {".md", ".txt", ".rst"}  # raccontano una funzione, non la contengono
MAX_ROUTER_WORDS = 200
_SCREEN_DIRS = {"pages", "screens", "views"}
_ROUTER = re.compile(r"react-router(?:-dom)?|@remix-run/react|vue-router|@angular/router"
                     r"|@tanstack/react-router|wouter|svelte-routing")
_ROUTE_TAG = re.compile(r"<Route\b")
_ROUTE_STEP = re.compile(r"[{}<>]|(?<![\w$-])path\s*=\s*")
_OTHER_ROUTE_TAG = re.compile(r"(?<![\w$.])<[A-Z]\w{0,60}Route\b")
_ROUTER_CALL = re.compile(
    r"\b(?:create(?:Browser|Hash|Memory|Static)?Router|createRoutesFromElements|useRoutes|provideRouter"
    r"|RouterModule\s{0,9}\.\s{0,9}for(?:Root|Child))\s{0,9}\(")
_ARRAY = re.compile(r"\b(?:const|let|var)[ \t]{1,4}([\w$]{1,100})\b[^=\n]{0,200}=\s{0,9}(?=\[)")
_ANY_WORD = re.compile(r"[\w$]+")
_BY_FILE = re.compile(r"\bcreateFileRoute\s{0,9}\(|\b(?:define\w{0,30}EventHandler|eventHandler)\s{0,9}\(")
_LOADER = re.compile(r"\bexport\s{1,9}(?:async\s{1,9})?(?:const|function)\s{1,9}(?:loader|action)\b")
# pacchetti che dichiarano schermate o comandi in un modo che qui non si legge
_UNREAD_MODULES = re.compile(r"@react-navigation/.+|expo-router(?:/.*)?|@oclif/core|clipanion")
_SERVERS = {"express", "@nestjs/common", "fastapi", "flask"}
_ROUTE_KEY = re.compile(r"(?<=[{,\s])path\s{0,3}:\s{0,3}(?!\s|string\b)")
_COMPONENT = re.compile(
    r"^(?:export[ \t]{1,4}(?:default[ \t]{1,4})?)?(?:(?:async[ \t]{1,4})?function[ \t]{1,4}([A-Z]\w{0,99})"
    r"|class[ \t]{1,4}([A-Z]\w{0,99})[ \t]{1,4}extends\b"
    r"|const[ \t]{1,4}([A-Z]\w{0,99})[^=\n]{0,200}=\s{0,9}(?:async\b\s{0,9})?"
    r"(?:\(|function\b|\w{1,60}\s{0,9}=>|(?:React\.)?(?:memo|forwardRef|lazy)\b))", re.M)
_CLI = re.compile(r"commander|yargs(?:/yargs)?|cac|sade|@caporal/core")
_JS_COMMAND = re.compile(r"\.\s{0,9}command\(")
_JSX = re.compile(r"/>|</[A-Za-z>]")
_COMPUTED = "nome o percorso calcolato"
_REF = re.compile(r"(?<![A-Za-z0-9])(REQ|NFR)[-_]([0-9]{4})(?![A-Za-z0-9])")
_ATTACHED = ("#", "//", "/*", "*", "@", "<!--", "{/*")  # righe che appartengono a quella sotto
_MAX_ATTACHED = 20


@dataclass(frozen=True)
class Item:
    kind: str
    name: str
    file: str
    line: int | None = None

    @property
    def where(self) -> str:
        return self.file if self.line is None else f"{self.file}:{self.line}"


@dataclass
class Inventory:
    items: list[Item] = field(default_factory=list)
    refs: dict[str, dict[str, None]] = field(default_factory=dict)  # requisito -> punti del codice
    linked: dict[Item, set[str]] = field(default_factory=dict)  # requisiti scritti accanto
    details: list[Detail] = field(default_factory=list)
    files: int = 0
    languages: set[str] = field(default_factory=set)
    unread: set[str] = field(default_factory=set)
    certain: bool = True  # nessun dubbio visibile; non vuol dire completo


def _language(suffix: str) -> str | None:
    if suffix in _TEMPLATES:
        return suffix[1:]
    return _MARKUP.get(suffix) or repoindex.LANGUAGES.get(suffix)


def _wanted(name: str) -> bool:
    return name in _MANIFESTS or _language(PurePosixPath(name).suffix.lower()) is not None


def _files(base: Path, folder: Path, details: CappedDetails) -> tuple[list, list[str], bool]:
    """(file con dimensione, cartelle di build che contengono codice, tutto visitato)."""
    skipped: list[Detail] = []
    found, truncated = bounded_walk(base, folder, accept=_wanted, max_entries=apiimpl.MAX_ENTRIES,
                                    skipped=skipped, skip_dir=_SKIPPED_DIRS.__contains__)
    details.extend(skipped)
    if truncated:
        details.add(Detail("WALK_TRUNCATED", "warning", f"Visita interrotta dopo {apiimpl.MAX_ENTRIES} "
                           "voci: indica una cartella più piccola con --src"))
    files, built = [], {}
    for path, info in found:
        parts = path.relative_to(folder).parts[:-1]
        at = next((i for i, part in enumerate(parts) if part in _BUILD_DIRS), None)
        if at is None:
            files.append((path, info.st_size))
        elif path.name not in _MANIFESTS:
            built[folder.joinpath(*parts[:at + 1]).relative_to(base).as_posix()] = None
    return files, [name for name in built if not _ignored(base, name)], not (skipped or truncated)


def _ignored(base: Path, name: str) -> bool:
    """Git ignora tutta la cartella: e generata. Un file tracciato, o git che non risponde: no."""
    try:
        seen = commits.git(base, "--literal-pathspecs", "ls-files", "-z", "--cached", "--others",
                           "--exclude-standard", "--", name)
    except AvtError:
        return False
    return seen.returncode == 0 and not seen.stdout


def inventory(root: Path, src: str) -> Inventory:
    """Le funzioni del codice sotto `src`, test esclusi."""
    base, folder = inputs.resolve(root, src, kind="dir", label="La cartella dei sorgenti",
                                  missing_code="PATH_NOT_FOUND")
    out = Inventory()
    details = CappedDetails()
    collector = routes_text.Collector()
    seen: dict[Item, None] = {}
    texts: dict[str, list[str]] = {}
    doubts: list[tuple[str, str]] = []
    routers = _Routers(collector.js)
    expected: dict[str, tuple[str, str]] = {}  # tipo atteso -> (dove, pacchetto importato)
    files, built, out.certain = _files(base, folder, details)
    doubts += [(where, "cartella di build con codice, non letta e non ignorata da git")
               for where in built]
    for path, size in files:
        label = path.relative_to(base).as_posix()
        short = PurePosixPath(path.relative_to(folder).as_posix())
        if apiimpl._is_test(short) or label.split("/")[0] in _NOT_PRODUCT:
            continue
        suffix = short.suffix.lower()
        manifest = short.name in _MANIFESTS
        text = apiimpl._read(base, path, size, details)
        if text is None:
            out.certain = False
            continue
        if short.name in ("setup.py", "setup.cfg") and "console_scripts" in text:
            doubts.append((label, "comandi installati con console_scripts"))
        if manifest:
            for item in _manifest(base, label, text, details, out):
                seen[item] = None
            continue
        out.files += 1
        language = _language(suffix)
        out.languages.add(language)
        lines = text.split("\n")
        if _REF.search(text):
            texts[label] = lines
        if suffix in routes_text.SUFFIXES:
            collector.read(label, text, str(short))
        elif suffix not in _MARKUP:
            out.unread.add(language)
        for item in _items(label, short, suffix, text, doubts, expected, routers):
            if len(seen) < MAX_ITEMS:
                seen[item] = None
    doubts += routers.doubts()
    for route in collector.finish():
        if not route.known:
            doubts.append((route.where, route.reason))
            continue
        file, _, line = route.where.rpartition(":")
        for method in route.methods or ("ANY",):
            if len(seen) < MAX_ITEMS:
                seen[Item("endpoint", f"{method} {route.path}", file, int(line))] = None
    for kind, (where, package) in expected.items():
        if not doubts and not any(item.kind == kind for item in seen):
            doubts.append((where, f"il codice importa {package}, ma nessun elemento di tipo {kind} è "
                           "stato riconosciuto"))
    for where, reason in doubts[:MAX_DOUBTS]:
        details.add(Detail("OPERATION_NOT_VERIFIED", "warning", "Qui possono esserci funzioni non "
                           f"elencate: {clip(reason)}", clip(where)))
    if len(doubts) > MAX_DOUBTS:
        details.add(Detail("DETAILS_TRUNCATED", "warning",
                           f"Mostrati {MAX_DOUBTS} punti incerti su {len(doubts)}"))
    if out.unread:
        details.add(Detail("PARSER_MISSING", "warning", "Funzioni non lette in: "
                           + ", ".join(sorted(out.unread))))
    if len(seen) >= MAX_ITEMS:
        details.add(Detail("DETAILS_TRUNCATED", "warning", f"Oltre {MAX_ITEMS} elementi: indica "
                           "una cartella più piccola con --src"))
        out.certain = False
    if not out.files and not seen:
        details.add(Detail("NO_FILES", "warning", "Nessun file di codice da leggere", clip(src)))
        out.certain = False
    out.certain = out.certain and not doubts and not out.unread
    out.items = sorted(seen, key=lambda i: (KINDS.index(i.kind), i.file, i.line or 0, i.name))
    for label, lines in texts.items():
        for number, line in enumerate(lines, 1):
            for kind, digits in _REF.findall(line):
                out.refs.setdefault(f"{kind}-{digits}", {})[f"{label}:{number}"] = None
    for item in out.items:
        if item.line and item.file in texts and (ids := _attached(texts[item.file], item.line)):
            out.linked[item] = ids
    out.details = details.result()
    return out


def _attached(lines: list[str], number: int) -> set[str]:
    """ID scritti sulla riga `number` o nei commenti e decoratori attaccati sopra."""
    found = set()
    for at in range(number, max(0, number - _MAX_ATTACHED), -1):
        line = lines[at - 1] if at <= len(lines) else ""
        if at != number and not line.lstrip().startswith(_ATTACHED):
            break
        found.update(f"{kind}-{digits}" for kind, digits in _REF.findall(line))
    return found


# ---------------------------------------------------------------- elementi di un file

def _items(label: str, short: PurePosixPath, suffix: str, text: str, doubts: list, expected: dict,
           routers: "_Routers") -> list[Item]:
    if suffix == ".py":
        return _python_commands(label, text, doubts, expected)
    out = []
    source = routes_text.Source(label, text) if suffix in _JS else None
    parents = [part.lower() for part in label.split("/")[:-1]]
    folders = set(parents)
    stem = short.name.partition(".")[0]
    jsx = suffix in (".jsx", ".tsx") or (suffix == ".js" and _JSX.search(source.code) is not None)
    if source and ({"pages", "api"} <= folders or stem == "+server"
                   or (stem == "route" and "app" in folders)):
        doubts.append((label, "endpoint definito dal nome del file"))
    if source and ("app", "routes") in zip(parents, parents[1:]) and (jsx or _LOADER.search(source.code)):
        doubts.append((label, "rotta definita dal nome del file"))
    if suffix in _MARKUP or jsx:
        page = suffix == ".html" or short.name == "+page.svelte" or (
            stem == "page" and "app" in folders) or (
            bool(folders & _SCREEN_DIRS) and not folders & {"api", "components"}
            and not stem.startswith(("_", "+")))
        if page:
            out.append(Item("schermata", label, label))
        elif suffix in (".vue", ".svelte") and not stem.startswith("+"):
            out.append(Item("componente", stem, label))
    if source:
        out += _javascript(source, jsx, doubts, expected, routers)
    return out


def _route_path(source: routes_text.Source, at: int) -> tuple[bool, str | None]:
    """(ha un `path`, il suo testo) dell'elemento `<Route` che finisce in `at`. Testo `None`:
    calcolato, o l'elemento non si legge. Le graffe si saltano: costo lineare."""
    code, spread = source.code, False
    while (step := _ROUTE_STEP.search(code, at)) is not None:
        if step[0][0] == "p":
            end = step.end()
            return True, (source.value(end + 1) if code[end:end + 1] == "{" else source.string(end)[0])
        if step[0] == ">":  # senza `path` e un contenitore o la pagina predefinita
            return spread, None
        closed = source.closing.get(step.start()) if step[0] == "{" else None
        if closed is None:
            break
        spread |= code.startswith("...", source.skip(step.end()))
        at = closed + 1
    return True, None


class _Routers:
    """Le chiamate che creano un router. Le rotte devono essere scritte nella chiamata, in un elenco
    dello stesso file o in uno importato da un file letto; altrimenti e un dubbio."""

    def __init__(self, js: routes_text.JsFiles) -> None:
        self.js = js  # importazioni ed esportazioni dei file gia letti
        self.lists: dict[str, set[str]] = {}  # file -> elenchi con rotte e senza parti da altrove
        self.waiting: list[tuple[str, str, list[str]]] = []  # (dove, file, nomi nella chiamata)

    def read(self, source: routes_text.Source, routes: list[int]) -> None:
        code, closing = source.code, source.closing
        spreads = [match.start() for match in re.finditer(r"\.\.\.", code)]

        def inside(places: list[int], start: int, end: int) -> bool:
            at = bisect.bisect(places, start)
            return at < len(places) and places[at] < end

        lists = self.lists[source.label] = set()
        for match in _ARRAY.finditer(code):
            end = closing.get(match.end(), -1)
            if inside(routes, match.end(), end) and not inside(spreads, match.end(), end):
                lists.add(match[1])
        cited = [m.start() for m in _ANY_WORD.finditer(code) if m[0] in lists] if lists else []
        for match in _ROUTER_CALL.finditer(code):
            start = match.end() - 1
            end = closing.get(start, -1)
            spread = inside(spreads, start, end)
            if not spread and (inside(routes, start, end) or inside(cited, start, end)):
                continue
            words = [] if spread or end < 0 else [m[0] for m in itertools.islice(
                _ANY_WORD.finditer(code, start, end), MAX_ROUTER_WORDS + 1)]
            self.waiting.append((source.where(match.start()), source.label,
                                 words if len(words) <= MAX_ROUTER_WORDS else []))

    def doubts(self) -> list[tuple[str, str]]:
        """Da chiamare quando tutti i file sono letti."""
        files = {label: {"language": "typescript"} for label in self.js.imports}
        return [(where, "le rotte di questo router sono in una variabile o in un altro file")
                for where, label, words in self.waiting if not self._known(label, words, files)]

    def _known(self, label: str, words: list[str], files: dict) -> bool:
        """Ogni nome importato, a parte quelli del router, e un elenco di rotte gia trovato."""
        imports = self.js.imports.get(label, {})
        found = [imports[word] for word in dict.fromkeys(words) if word in imports
                 and not _ROUTER.fullmatch(imports[word][0])]
        for spec, name in found:
            target = repoindex.resolve_js(spec, label, files)
            if target is None or (self.js.exports.get(target, {}).get(name, name)
                                  not in self.lists.get(target, ())):
                return False
        return bool(found)


def _javascript(source: routes_text.Source, jsx: bool, doubts: list, expected: dict,
                routers: _Routers) -> list[Item]:
    out = []

    def add(kind: str, name: str | None, at: int) -> None:
        if name is None:
            doubts.append((source.where(at), _COMPUTED))
        else:
            out.append(Item(kind, clip(name), source.label, source.lines.number(at)))

    if jsx:
        for match in _COMPONENT.finditer(source.code):
            add("componente", match[1] or match[2] or match[3], match.start())
    modules = {token[1:-1] for token in source.literals.values() if len(token) < 60}
    router = next((name for name in sorted(modules) if _ROUTER.fullmatch(name)), None)
    if router:
        expected.setdefault("rotta", (source.label, router))
        routes = []
        for match in _ROUTE_TAG.finditer(source.code):
            found, path = _route_path(source, match.end())
            if found:
                routes.append(match.start())
                add("rotta", path, match.start())
        for match in _ROUTE_KEY.finditer(source.code):
            routes.append(match.start())
            add("rotta", source.value(match.end()), match.start())
        routers.read(source, sorted(routes))
        doubts.extend((source.where(match.start()), "una rotta in un componente proprio")
                      for match in _OTHER_ROUTE_TAG.finditer(source.code))
    match = _BY_FILE.search(source.code)
    if match:
        doubts.append((source.where(match.start()), "rotta definita dal nome del file"))
    if "use server" in modules:
        doubts.append((source.label, "funzioni del server chiamate dall'interfaccia (`use server`)"))
    for name in sorted(modules):
        if _UNREAD_MODULES.fullmatch(name):
            doubts.append((source.label, f"schermate o comandi di {name} non si leggono"))
        elif name in _SERVERS:
            expected.setdefault("endpoint", (source.label, name))
    package = next((name for name in sorted(modules) if _CLI.fullmatch(name)), None)
    if package:
        expected.setdefault("comando", (source.label, package))
        for match in _JS_COMMAND.finditer(source.code):
            words = (source.value(match.end()) or "").split()
            add("comando", words[0] if words else None, match.start())
    return out


def _python_commands(label: str, text: str, doubts: list, expected: dict) -> list[Item]:
    """Comandi di click e typer (`@x.command`) e di argparse (`add_parser`). Un file che non si
    analizza lo segnala gia chi legge le rotte."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    out = []

    def add(call: ast.Call | None, default: str | None, line: int) -> None:
        node = None
        if call is not None:
            node = call.args[0] if call.args else next(
                (k.value for k in call.keywords if k.arg in ("name", None)), None)
        name = default if node is None else getattr(node, "value", None)
        if isinstance(name, str) and name:
            out.append(Item("comando", clip(name), label, line))
        else:
            doubts.append((f"{label}:{line}", _COMPUTED))

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for deco in node.decorator_list:
                call = deco if isinstance(deco, ast.Call) else None
                func = call.func if call else deco
                if isinstance(func, ast.Attribute) and func.attr == "command":
                    add(call, node.name.replace("_", "-"), deco.lineno)
                elif isinstance(func, ast.Attribute) and func.attr in ("websocket", "websocket_route"):
                    doubts.append((f"{label}:{deco.lineno}", "un WebSocket"))
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "add_parser"):
            add(node, None, node.lineno)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = ([node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level
                       else [a.name for a in node.names] if isinstance(node, ast.Import) else [])
            for name in modules:
                if name.partition(".")[0] in _SERVERS:
                    expected.setdefault("endpoint", (f"{label}:{node.lineno}", name))
    return out


def _manifest(root: Path, label: str, text: str, details: CappedDetails, out: Inventory
              ) -> list[Item]:
    """I comandi che il pacchetto installa: `bin` di `package.json`, `scripts` di `pyproject.toml`
    (anche di Poetry)."""
    if label.endswith("setup.cfg"):
        return []
    if label.endswith("package.json"):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            data = None
        found = data.get("bin") if isinstance(data, dict) else None
        if isinstance(found, str) and isinstance(data.get("name"), str):
            found = {data["name"].rpartition("/")[2]: found}
    else:
        data = pkgtools._toml(root, label)
        found = {}
        for table in (("project",), ("tool", "poetry")):
            node = data
            for key in (*table, "scripts"):
                node = node.get(key) if isinstance(node, dict) else None
            found.update(node if isinstance(node, dict) else {})
    if not isinstance(data, dict):
        out.certain = False
        details.add(Detail("FILE_SKIPPED", "warning", "Non si legge: i comandi installati non sono "
                           "elencati", clip(label)))
        return []
    return [Item("comando", clip(str(name)), label) for name in found] if isinstance(found, dict) else []


def inventory_result(found: Inventory) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, dati) di `feature-inventory.py`."""
    details = list(found.details)
    if len(found.items) > MAX_LISTED:
        details.append(Detail("DETAILS_TRUNCATED", "warning", f"Mostrati {MAX_LISTED} elementi su "
                              f"{len(found.items)}: indica una cartella con --src"))
    extra = {
        "items": [{"kind": i.kind, "name": redact(clip(i.name)), "where": clip(i.where)}
                  for i in found.items[:MAX_LISTED]],
        "items_total": len(found.items),
        "counts": {kind: sum(i.kind == kind for i in found.items) for kind in KINDS},
        "coverage": COVERAGE,
        "files_read": found.files, "languages": sorted(found.languages),
        "unread_languages": sorted(found.unread),
        "partial_languages": sorted(found.languages & _PARTIAL)}
    return "pass" if found.certain else "not_run", details, extra


# ---------------------------------------------------------------- mappa e matrice

@dataclass
class Function:
    name: str
    requirements: list[str]
    items: list[str]


def _key(text: str) -> str:
    return " ".join(text.casefold().split())


def load_map(root: Path, arg: str) -> list[Function]:
    """La mappa delle funzioni: lista YAML di `{name, requirements, items}`."""
    _, text = inputs.read_text(root, arg, label="mappa delle funzioni",
                               missing_code="INPUT_NOT_FOUND", errors="strict")
    data, repeated = i18n.parse_yaml(text, clip(arg))

    def invalid(message: str) -> AvtError:
        return AvtError("INPUT_INVALID", f"{clip(arg)}: {message}", status="fail")

    if repeated:
        raise invalid(f"chiave ripetuta alla riga {repeated[0][1]}: {clip(repeated[0][0])}")
    if not isinstance(data, list) or not 0 < len(data) <= MAX_FUNCTIONS:
        raise invalid(f"serve una lista da 1 a {MAX_FUNCTIONS} funzioni")
    out: dict[str, Function] = {}
    for i, entry in enumerate(data):
        if not isinstance(entry, dict) or set(entry) != {"name", "requirements", "items"}:
            raise invalid(f"[{i}]: servono le chiavi name, requirements e items, e solo quelle")
        name, reqs, items = entry["name"], entry["requirements"], entry["items"]
        if not isinstance(name, str) or not name.strip():
            raise invalid(f"[{i}]: name deve essere un testo")
        for key, value in (("requirements", reqs), ("items", items)):
            if (not isinstance(value, list) or len(value) > MAX_LISTED
                    or not all(isinstance(v, str) and v.strip() for v in value)):
                raise invalid(f"[{i}]: {key} deve essere una lista di testi")
        if not items:
            raise invalid(f"[{i}]: items è vuoto: una funzione che non sta nel codice non va qui")
        if _key(name) in out:
            raise invalid(f"[{i}]: funzione ripetuta: {clip(name)}")
        out[_key(name)] = Function(name.strip(), reqs, [v.strip() for v in items])
    return list(out.values())


_CELLS = {"sì": True, "si": True, "no": False, "parziale": False}


def load_matrix(root: Path, arg: str, product: str) -> list[str]:
    """Le funzionalita che tutti i concorrenti hanno: CSV con una riga per funzionalita e una
    colonna per prodotto, celle `sì`, `no` o `parziale`."""
    _, text = inputs.read_text(root, arg, label="matrice dei concorrenti",
                               missing_code="INPUT_NOT_FOUND", errors="strict")

    def invalid(message: str) -> AvtError:
        return AvtError("MATRIX_INVALID", f"{clip(arg)}: {message}", status="fail")

    head = text.partition("\n")[0]
    try:
        rows = [row for row in csv.reader(io.StringIO(text), strict=True,
                                          delimiter=";" if head.count(";") > head.count(",") else ",")
                if any(cell.strip() for cell in row)]
    except csv.Error as exc:
        raise invalid(f"CSV non valido ({exc})") from exc
    if len(rows) < 2:
        raise invalid("servono un'intestazione e almeno una funzionalità")
    columns = [_key(cell) for cell in rows[0]]
    if len(set(columns)) != len(columns) or "" in columns[1:]:
        raise invalid("colonne ripetute o senza nome")
    if _key(product) not in columns[1:]:
        raise invalid(f"nessuna colonna per il prodotto {clip(product)}")
    if len(columns) < 3:
        raise invalid("nessun concorrente")
    own = columns.index(_key(product))
    common: dict[str, str] = {}
    seen = set()
    for number, row in enumerate(rows[1:], 2):
        name = row[0].strip()
        if len(row) != len(columns) or not name or _key(name) in seen:
            raise invalid(f"riga {number}: celle mancanti o in più, nome vuoto o ripetuto")
        seen.add(_key(name))
        cells = [_key(cell) for cell in row[1:]]
        wrong = next((c for c in cells if c not in _CELLS), None)
        if wrong is not None:
            raise invalid(f"riga {number}: {clip(wrong) or 'cella vuota'}: valgono sì, no e parziale")
        if all(_CELLS[c] for i, c in enumerate(cells, 1) if i != own):
            common[_key(name)] = name
    return list(common.values())


# ---------------------------------------------------------------- feature-gap.py

class _FileItems:
    """Gli elementi di un file citato nella mappa come `file` o `file:riga`."""

    def __init__(self, root: Path, items: list[Item], inputs_read: tuple[str | None, ...]) -> None:
        self.root = root
        # mappa, matrice e requisiti: non provano se stessi
        self.inputs = [inputs.locate(root, arg, label="File")[1] for arg in inputs_read if arg]
        self.lines: dict[str, int] = {}  # file -> numero di righe, 0 se non vale come prova
        self.items: dict[str, list[Item]] = {}
        for item in items:
            self.items.setdefault(item.file, []).append(item)

    def get(self, name: str) -> list[Item] | None:
        """`None` se `name` non e un file di testo del prodotto o la riga non esiste."""
        name = name.replace("\\", "/")
        match = re.fullmatch(r"([^:]+)(?::([0-9]{1,9}))?", name)
        if match is None:
            return None
        file = PurePosixPath(match[1]).as_posix()
        if file not in self.lines:
            self.lines[file] = self._count(file)
        line = None if match[2] is None else int(match[2])
        if not (0 < (1 if line is None else line) <= self.lines[file]):
            return None
        return [i for i in self.items.get(file, ()) if line in (None, i.line)]

    def _count(self, file: str) -> int:
        short = PurePosixPath(file)
        parts = [part.lower() for part in short.parts]
        if (short.suffix.lower() in _DOCUMENTS or apiimpl._is_test(short)
                or parts[0] in _NOT_PRODUCT or not _SKIPPED_DIRS.isdisjoint(parts)):
            return 0
        try:
            path, text = inputs.read_text(self.root, file, label="File", missing_code="PATH_NOT_FOUND",
                                          errors="strict")
            if "\0" in text or any(os.path.samefile(path, other) for other in self.inputs):
                return 0
        except (AvtError, OSError):
            return 0
        return text.count("\n") + (not text.endswith("\n"))


def gap(root: Path, req_arg: str, src: str, map_arg: str | None, matrix_arg: str | None,
        product: str | None) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, dati) del confronto tra codice, requisiti e matrice."""
    if matrix_arg is not None and (map_arg is None or not (product or "").strip()):
        raise AvtError("ARGS_INVALID", "--matrix richiede --map (i nomi delle funzioni) e --product")
    doc = requirements.load(root, req_arg)
    functions = load_map(root, map_arg) if map_arg is not None else []
    common = load_matrix(root, matrix_arg, product) if matrix_arg is not None else []
    found = inventory(root, src)
    details = CappedDetails()
    details.extend(doc.problems)
    active = {r.id: r for r in doc.requirements if r.active}
    defined = requirements.defined_ids(doc)
    evidence: dict[str, list[str]] = {name: list(places) for name, places in found.refs.items()}
    for name, places in found.refs.items():
        if name not in defined:
            details.add(Detail("REQ_NOT_FOUND", "error", f"{name} è citato nel codice ma non è nel "
                               "documento dei requisiti", clip(next(iter(places)))))
        elif name not in active:
            details.add(Detail("FEATURE_NOT_REQUESTED", "warning",
                               f"{name} è rimosso ma il codice lo cita ancora",
                               clip(next(iter(places)))))
    by_name: dict[str, list[Item]] = {}
    for item in found.items:
        by_name.setdefault(item.name, []).append(item)
    claimed: set[Item] = set()
    by_file = _FileItems(root, found.items, (req_arg, map_arg, matrix_arg))
    for function in functions:
        label = clip(function.name)
        real = False
        for name in function.items:
            items = by_file.get(name)
            if items is None and name not in by_name:
                details.add(Detail("FEATURE_NOT_FOUND", "error", f"{label}: {redact(clip(name))} non è "
                                   "un elemento dell'inventario né un file di testo (o una riga) del "
                                   "prodotto", clip(map_arg)))
                continue
            claimed.update(items or (), by_name.get(name, ()))
            real = True
        for name in function.requirements:
            if name not in active:
                details.add(Detail("REQ_NOT_FOUND", "error", f"{label}: {clip(name)} non è definito, è "
                                   "rimosso o è scritto male", clip(map_arg)))
            elif real:
                evidence.setdefault(name, []).append(label)
        if not function.requirements:
            details.add(Detail("FEATURE_NOT_REQUESTED", "warning",
                               f"{label}: presente, nessun requisito la chiede", clip(map_arg)))
    for req in active.values():
        if req.kind == "REQ" and req.id not in evidence and not re.match(
                r"won['’]?t", req.field("Priorità").strip(), re.I):
            code, severity, end = ("FEATURE_MISSING", "error", "") if found.certain else (
                "FEATURE_NOT_VERIFIED", "warning", ". L'inventario ha dei dubbi: cercalo nel codice")
            details.add(Detail(code, severity, f"{req.id} ({clip(req.title, 80)}): nessun punto del "
                               f"codice e nessuna funzione della mappa lo cita{end}",
                               f"{clip(req_arg)}:{req.line}"))
    for item in found.items:
        if item.kind != "componente" and item not in claimed and not found.linked.get(item):
            details.add(Detail("FEATURE_NOT_REQUESTED", "warning", f"{item.kind} "
                               f"{redact(clip(item.name))}: nessun requisito collegato",
                               clip(item.where)))
    declared = {_key(function.name) for function in functions}
    for name in common:
        if _key(name) not in declared:
            details.add(Detail("MARKET_FEATURE_MISSING", "warning", f"{clip(name)}: la hanno tutti i "
                               "concorrenti, nessuna funzione della mappa ha questo nome",
                               clip(matrix_arg)))
    details.extend(found.details)
    status = "fail" if details.error_total else "pass" if found.certain else "not_run"
    extra = {"requirements": [{"id": r.id, "found": [clip(p) for p in evidence.get(r.id, ())][:MAX_CITED]}
                              for r in active.values() if r.kind == "REQ"][:MAX_LISTED],
             "functions": len(functions), "items_total": len(found.items),
             "market_common": len(common)}
    return status, details.result(), extra
