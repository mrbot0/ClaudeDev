"""Rotte dei linguaggi con le parentesi graffe: Express, NestJS, Spring, ASP.NET, Go.

Il codice non si analizza davvero: si tolgono stringhe e commenti (`testsrc`), si trovano le
dichiarazioni con espressioni regolari e si seguono i nomi con le regole di visibilita dei blocchi.
Ogni passaggio e lineare: gli eventi di un file si leggono in ordine di posizione e un blocco gia
chiuso non si rivisita. Cio che non si riconosce con certezza diventa un dubbio."""
import re
from collections.abc import Iterator
from pathlib import PurePosixPath

from . import repoindex, testsrc
from .routes import MAX_IMPORT_HOPS, METHODS, Owner, Routes, join

MAX_ARGS = 50
_LEAD_CHARS = 2000
_BLANK = re.compile(r"\s*")
_DELIMITER = re.compile(r"[,()\[\]{}]")
_WORD = re.compile(r"[A-Za-z_$][\w$]*")
_CONST = re.compile(r"\b(?:const|val|final)\s+(?:(?:string|String)\s+)?([\w$]+)\s*"
                    r"(?::\s*\w+\s*)?=\s*(?=[\"'`])")
_CHAIN = re.compile(r"\s*\.\s*(\w+)\s*(?:<[^()<>]{0,80}>\s*)?\(")
_CLASS = {suffix: re.compile(rf"(?<![\w.@])({words})\s+(\w+)") for suffix, words in {
    ".java": "class|interface|record|enum", ".kt": "class|interface|object",
    ".cs": "class|interface|record|struct"}.items()}
_BODY_OR_END = re.compile(r"[({;]")


class Source:
    """Un file: `code` senza stringhe e commenti, con le stringhe per posizione."""

    def __init__(self, label: str, text: str) -> None:
        self.label, self.text = label, text
        self.lines = testsrc._Source(text, testsrc._C_TOKENS)
        self.code, self.literals = self.lines.code, self.lines.literals
        self.closing, _ = testsrc._structure(self.code, True)
        self.opening = {end: start for start, end in self.closing.items()}
        self._args: dict[int, list[int] | None] = {}
        self.kotlin = label.endswith((".kt", ".kts"))
        self.constants: dict[str, str | None] = {}
        for match in _CONST.finditer(self.code):
            known = match[1] in self.constants
            self.constants[match[1]] = None if known else self.string(match.end())[0]

    def broken(self) -> bool:
        """Una stringa su piu righe mai chiusa ha nascosto il resto del file."""
        if not self.literals:
            return False
        start, token = next(reversed(self.literals.items()))
        return (start + len(token) == len(self.text) and token[0] == "`"
                and (len(token) < 2 or token[-1] != "`"))

    def where(self, at: int) -> str:
        return f"{self.label}:{self.lines.number(at)}"

    def skip(self, at: int) -> int:
        return _BLANK.match(self.code, at).end()

    def string(self, at: int) -> tuple[str | None, int]:
        """(testo, posizione dopo) della stringa in `at`; testo `None` se contiene valori
        calcolati, posizione -1 se in `at` non c'e una stringa."""
        start = at
        while self.code[at:at + 1] in ("$", "@") and at - start < 2:  # C#: $"..." e @"..."
            at += 1
        token = self.literals.get(at)
        if token is None:
            return None, -1
        whole = len(token) > 1 and token[-1] == token[0] and not token.startswith('"""')
        value = token[1:-1] if whole else None
        if value is not None and ("${" in value or "$" in self.code[start:at]
                                  or (self.kotlin and "$" in value)):
            value = None
        return value, at + len(token)

    def value(self, at: int) -> str | None:
        """Il testo dell'argomento che comincia in `at`, se e una stringa o una costante del file;
        `None` se e calcolato."""
        at = self.skip(at)
        value, end = self.string(at)
        if end < 0:
            match = _WORD.match(self.code, at)
            if match is None or match[0] not in self.constants:
                return None
            value, end = self.constants[match[0]], match.end()
        after = self.skip(end)  # `[after:][:1]` copierebbe tutto il resto del testo
        return value if self.code[after:after + 1] in (",", ")", "]", "}", "") else None

    def args(self, opened: int) -> list[int] | None:
        """Le posizioni degli argomenti della parentesi `opened`, `None` se non si chiude. Le
        parentesi interne si saltano: il costo e quello del solo primo livello."""
        if opened not in self._args:
            self._args[opened] = self._split(opened)
        return self._args[opened]

    def _split(self, opened: int) -> list[int] | None:
        end = self.closing.get(opened)
        if end is None:
            return None
        first = self.skip(opened + 1)
        if first >= end:
            return []
        out, at = [first], first
        while len(out) < MAX_ARGS:
            match = _DELIMITER.search(self.code, at, end)
            if match is None:
                return out
            if match[0] == ",":
                at = self.skip(match.end())
                if at < end:
                    out.append(at)
            else:
                closed = self.closing.get(match.start())
                if closed is None:
                    return out
                at = closed + 1
        return out

    def texts(self, at: int) -> list[str | None]:
        """Il valore in `at` come elenco: una stringa, o le stringhe tra parentesi."""
        at = self.skip(at)
        if self.code[at:at + 1] in ("{", "["):
            return [self.value(item) for item in self.args(at) or ()] or [None]
        return [self.value(at)]


class _Scopes:
    """Nomi visibili mentre il file si legge in avanti: vince la dichiarazione piu interna."""

    def __init__(self, source: Source) -> None:
        self.names: dict[str, list[tuple[int, object]]] = {}
        self.top: dict[str, object] = {}
        self.size = len(source.code)
        self._braces = sorted((start, end) for start, end in source.closing.items()
                              if source.code[start] == "{")
        self._next, self._open = 0, []

    def block_end(self, at: int) -> int:
        """Fine del blocco che contiene `at`; le chiamate vanno in ordine di posizione."""
        while self._next < len(self._braces) and self._braces[self._next][0] < at:
            self._open.append(self._braces[self._next][1])
            self._next += 1
        while self._open and self._open[-1] < at:
            self._open.pop()
        return self._open[-1] if self._open else self.size

    def bind(self, name: str, key, end: int) -> None:
        self.names.setdefault(name, []).append((end, key))
        if end == self.size:
            self.top[name] = key

    def get(self, name: str, at: int):
        """(trovato, proprietario)."""
        known = self.names.get(name)
        while known and known[-1][0] < at:
            known.pop()
        return (True, known[-1][1]) if known else (False, None)


def _events(code: str, patterns: dict[str, re.Pattern]) -> list[tuple[int, str, re.Match]]:
    found = [(m.start(), name, m) for name, pattern in patterns.items()
             for m in pattern.finditer(code)]
    return sorted(found, key=lambda e: e[:2])


# ---------------------------------------------------------------- Express

_JS_VERBS = {"get", "post", "put", "patch", "delete", "options", "head"}
_JS_NAMES = {"app", "router", "server", "api", "routes", "route", "express", "r"}
_CONTROL = {"if", "for", "while", "switch", "catch", "with", "return"}
_JS = {
    "bind": re.compile(
        r"(?<![\w$.])(?:(?:const|let|var)\s+)?((?:this\.)?[\w$]+)\s*(?::[^=;\n]{0,80})?=\s*"
        r"(?:new\s+)?(?:(?:express|require\s*\(\s*['\"`]\s*\))\s*\.\s*)?(express\s*\(|Router\s*(?:<[^()]{0,80}>)?\()"),
    "params": re.compile(r"(?<![\w$])([\w$]{0,100})\s{0,20}\(([^()]{0,300})\)"
                         r"\s{0,20}(?::[^{}=\n]{0,80})?(?:=>\s{0,20})?\{"),
    "param": re.compile(r"(?<![\w$.])([\w$]+)\s*=>\s*\{"),
    "call": re.compile(r"(?<![\w$.)\]])((?:this\.)?[\w$]+)\s*\.\s*"
                       r"(get|post|put|patch|delete|options|head|all|use|route)\s*"
                       r"(?:<[^()<>]{0,80}>\s*)?\("),
}
_IMPORT = re.compile(r"\bimport\s+(?:type\s+)?([^'\"`;()]{1,500}?)\s*\bfrom\s*(?=['\"`])")
_REQUIRE = re.compile(r"\b(?:const|let|var)\s+([\w$]+|\{[^{}]{0,500}\})\s*=\s*require\s*\(\s*(?=['\"`])")
_HARMLESS = re.compile(r"express\s*\.\s*static\b|swaggerUi\b")
_REQUIRE_CALL = re.compile(r"require\s*\(\s*(?=['\"`])")
_EXPORT_DEFAULT = re.compile(r"(?:\bexport\s+default\s|\bmodule\.exports\s*=)\s*([\w$]+)\s*(?=;|\n|\Z)")
_EXPORT_LIST = re.compile(r"(?:\bexport|\bmodule\.exports\s*=)\s*\{([^{}]{0,2000})\}")
_EXPORT_NAME = re.compile(r"(?<![\w$])exports\.([\w$]+)\s*=\s*([\w$]+)")


# pacchetti che servono rotte in un modo che questo modulo non legge
_JS_SPEC = re.compile(r"\b(?:from|import)\s*(?=['\"])|\brequire\s*\(\s*(?=['\"])")
_JS_UNREAD = re.compile(
    r"(?:fastify|@?koa|@?hapi|restify|@?hono|polka|nuxt|h3|elysia|sails|@adonisjs|@trpc|tsoa"
    r"|@loopback|routing-controllers|express-openapi|express-ws|apollo-server\w*|@apollo|json-server"
    r"|graphql-yoga|express-graphql|@?feathers(?:js)?)(?:[/-].*)?|next(?:/server)?|.*proxy.*")


def _pairs(text: str, separator: str) -> Iterator[tuple[str, str]]:
    """`a, b as c` o `a, b: c` -> (nome fuori dal separatore, nome dopo)."""
    for item in text.split(","):
        first, _, second = item.partition(separator)
        first, second = first.strip(), second.strip()
        if _WORD.fullmatch(first):
            yield first, second if _WORD.fullmatch(second) else first


class JsFiles:
    """I file JavaScript e TypeScript del progetto, con importazioni ed esportazioni."""

    def __init__(self, routes: Routes) -> None:
        self.routes = routes
        self.top: dict[str, dict[str, object]] = {}
        self.imports: dict[str, dict[str, tuple[str, str]]] = {}
        self.exports: dict[str, dict[str, str]] = {}
        self.links: list[tuple] = []  # (file, proprietario o nome, figlio, prefisso)
        self.uses: list[tuple] = []
        self.nest: list[tuple] = []
        self.nest_prefixes: set[str | None] = set()
        self.nest_app, self.nest_reason = False, ""

    def read(self, source: Source) -> None:
        self._modules(source)
        for match in _JS_SPEC.finditer(source.code):
            name = source.string(match.end())[0] or ""
            if _JS_UNREAD.fullmatch(name):
                self.routes.unknown(source.where(match.start()),
                                    f"le rotte di {name[:60]} non si leggono")
        self._nest(source)
        scopes = _Scopes(source)
        for at, kind, match in _events(source.code, _JS):
            end = scopes.block_end(at)
            if kind == "bind":
                key = (source.label, at)
                self.routes.owners[key] = Owner(root=match[2].startswith("express"))
                scopes.bind(match[1], key, scopes.size if match[1].startswith("this.") else end)
            elif kind in ("param", "params"):
                if kind == "params" and match[1] in _CONTROL:
                    continue
                names = match[2] if kind == "params" else match[1]
                body = source.closing.get(match.end() - 1, end)
                for item in names.split(","):
                    name = item.partition(":")[0].strip()
                    if name in _JS_NAMES:
                        scopes.bind(name, None, body)
            else:
                self._call(source, scopes, at, match)
        self.top[source.label] = scopes.top

    def _modules(self, source: Source) -> None:
        imports: dict[str, tuple[str, str]] = {}
        for match in _IMPORT.finditer(source.code):
            spec = source.string(match.end())[0]
            if spec is None:
                continue
            default, brace, listed = match[1].partition("{")
            for name in default.replace("* as", "").split(","):
                if name.strip():
                    imports[name.strip()] = (spec, "*" if "*" in default else "default")
            for name, local in _pairs(listed.partition("}")[0], " as ") if brace else ():
                imports[local] = (spec, name)
        for match in _REQUIRE.finditer(source.code):
            spec = source.string(match.end())[0]
            if spec is None:
                continue
            if match[1].startswith("{"):
                imports.update((local, (spec, name)) for name, local in _pairs(match[1][1:-1], ":"))
            else:
                imports[match[1]] = (spec, "default")
        exports: dict[str, str] = {}
        for match in _EXPORT_LIST.finditer(source.code):
            separator = ":" if match[0].startswith("module") else " as "
            for name, other in _pairs(match[1], separator):
                exports.update([(name, other)] if separator == ":" else [(other, name)])
        exports.update((m[1], m[2]) for m in _EXPORT_NAME.finditer(source.code))
        exports.update(("default", m[1]) for m in _EXPORT_DEFAULT.finditer(source.code))
        self.imports[source.label], self.exports[source.label] = imports, exports

    def _call(self, source: Source, scopes: _Scopes, at: int, match: re.Match) -> None:
        name, verb, opened = match[1], match[2], match.end() - 1
        args = source.args(opened)
        bound, owner = scopes.get(name, at)
        imported = not bound and name in self.imports[source.label]
        if imported:
            owner = name
        if verb == "use":
            if args and (bound or imported):
                self._use(source, scopes, owner, args, source.where(at))
            return
        value = source.value(args[0]) if args else None
        known = (bound and owner is not None) or imported
        # senza un proprietario noto `x.get("chiave")` puo essere qualunque cosa
        if not args or not (known or (value or "").startswith("/")):
            return
        if verb == "route":
            end = source.closing[opened]
            while (link := _CHAIN.match(source.code, end + 1)) is not None:
                if link[1] in _JS_VERBS:
                    self.uses.append(((link[1].upper(),), value, source.label, owner,
                                      source.where(link.end())))
                end = source.closing.get(link.end() - 1)
                if end is None:
                    break
        elif len(args) > 1 and (value is None or value.startswith("/") or value == "*"):
            self.uses.append((() if verb == "all" else (verb.upper(),), value, source.label, owner,
                              source.where(at)))

    def _use(self, source: Source, scopes: _Scopes, parent, args: list[int],
             where: str) -> None:
        """`X.use([percorso], ..., figlio)`: i nomi e i `require` tra gli argomenti sono figli."""
        code, prefix, children, found = source.code, "", args, []
        word = _WORD.match(code, args[0])
        if source.string(args[0])[1] >= 0 or (word and word[0] in source.constants):
            prefix, children = source.value(args[0]), args[1:]
        for index, at in enumerate(children):
            call = _REQUIRE_CALL.match(code, at)
            word = _WORD.match(code, at)
            if call:
                child = (source.string(call.end())[0], "default")
            elif word and code.startswith((",", ")"), source.skip(word.end())):
                bound, child = scopes.get(word[0], at)
                child = child if bound else word[0]
                if index == 0 and len(children) > 1 and prefix == "":
                    prefix = None  # potrebbe essere un percorso in una variabile
            else:
                continue
            found.append(child)
        if not (children and _HARMLESS.match(code, children[0])):
            self.links.append((source.label, parent, found, prefix, where))

    # -------------------------------------------------------- NestJS

    _NEST = {
        "controller": re.compile(r"@Controller\s*\("),
        "route": re.compile(r"@(Get|Post|Put|Patch|Delete|Options|Head|All)\s*\("),
    }
    _NEST_CLASS = re.compile(r"\bclass\s+[\w$]+[^{}]{0,500}\{")

    def _nest(self, source: Source) -> None:
        code = source.code
        self.nest_app = self.nest_app or "NestFactory.create" in code
        for match in re.finditer(r"\.setGlobalPrefix\s*\(", code):
            args = source.args(match.end() - 1) or []
            self.nest_prefixes.add(source.value(args[0]) if len(args) == 1 else None)
        if re.search(r"\.enableVersioning\s*\(", code):
            self.nest_reason = "il versionamento può aggiungere un prefisso"
        if re.search(r"\bRouterModule\s*\.\s*(?:register|forRoutes)\s*\(", code):
            self.nest_reason = "RouterModule può aggiungere un prefisso"
        end, prefixes = -1, [""]
        for at, kind, match in _events(code, self._NEST):
            args = source.args(match.end() - 1)
            if args is None:
                continue
            if kind == "controller":
                closed = source.closing[match.end() - 1]
                body = self._NEST_CLASS.search(code, closed, closed + _LEAD_CHARS)
                end = source.closing.get(body.end() - 1, -1) if body else -1
                prefixes = self._nest_paths(source, args)
            elif at < end:
                verb = match[1].upper()
                for prefix in prefixes:
                    for path in source.texts(args[0]) if args else [""]:
                        full = None if prefix is None or path is None else join(
                            _slashed(prefix), _slashed(path))
                        self.nest.append((() if verb == "ALL" else (verb,), full,
                                          source.where(at)))

    @staticmethod
    def _nest_paths(source: Source, args: list[int]) -> list[str | None]:
        if not args:
            return [""]
        if source.code[args[0]] != "{":
            return source.texts(args[0])
        path: list[str | None] = [""]
        for at in source.args(args[0]) or ():
            match = re.compile(r"(\w+)\s*:").match(source.code, at)
            if match is None or match[1] in ("version", "host"):
                return [None]
            if match[1] == "path":
                path = source.texts(match.end())
        return path

    # -------------------------------------------------------- collegamento tra file

    def finish(self) -> None:
        files = {label: {"language": "typescript"} for label in self.top}
        for label, parent, children, prefix, where in self.links:
            keys = [k for child in children if (k := self._owner(label, child, files)) is not None]
            for key in keys:
                self.routes.owners[key].mounts.append(
                    (self._owner(label, parent, files), prefix and _slashed(prefix)))
            if not keys and prefix != "":
                self.routes.unknown(where, "sotto un prefisso risponde codice che non si riconosce")
        for methods, path, label, owner, where in self.uses:
            self.routes.add(methods, path and _slashed(path), self._owner(label, owner, files),
                            where, colon=True)
        if not self.nest:
            return
        owner = ("nest",)
        prefix = next(iter(self.nest_prefixes)) if len(self.nest_prefixes) == 1 else None
        known = self.nest_app and not self.nest_reason and (prefix is not None
                                                            or not self.nest_prefixes)
        self.routes.owners[owner] = Owner(prefix=_slashed(prefix or ""), root=known)
        for methods, path, where in self.nest:
            self.routes.add(methods, path, owner, where, colon=True)

    def _owner(self, label: str, name, files):
        """Chiave di un proprietario dato come chiave, nome importato o `(modulo, nome)`."""
        if name is None or (isinstance(name, tuple) and isinstance(name[1], int)):
            return name
        target = self.imports[label].get(name) if isinstance(name, str) else name
        for _ in range(MAX_IMPORT_HOPS):
            if target is None or target[0] is None:
                return None
            label = repoindex.resolve_js(target[0], label, files)
            if label is None or label not in self.top:
                return None
            local = self.exports[label].get(target[1], target[1])
            if local in self.top[label]:
                return self.top[label][local]
            target = self.imports[label].get(local)
        return None


def _slashed(path: str) -> str:
    """`/a/b` senza barra finale; vuoto per la radice."""
    path = path.strip("/")
    return f"/{path}" if path else ""


# ---------------------------------------------------------------- classi con annotazioni

class _Classes:
    """Le classi di un file, da leggere in ordine di posizione."""

    def __init__(self, source: Source) -> None:
        self.source = source
        self.items: list[dict] = []
        found = list(_CLASS[PurePosixPath(source.label).suffix.lower()].finditer(source.code))
        for match, after in zip(found, [*found[1:], None]):
            opened = self._body(match.end(), after.start() if after else len(source.code))
            self.items.append({"name": match[2], "kind": match[1], "at": match.start(),
                               "lead": self._lead(match.start()), "open": opened,
                               "head": source.code[match.end():opened] if opened >= 0 else "",
                               "end": source.closing.get(opened, -1)})

    def _body(self, at: int, limit: int) -> int:
        """La graffa che apre il corpo, -1 se la dichiarazione non ne ha (`record A(int B);`)."""
        while (match := _BODY_OR_END.search(self.source.code, at, limit)) is not None:
            if match[0] != "(":
                return match.start() if match[0] == "{" else -1
            at = self.source.closing.get(match.start(), limit)
        return -1

    def _lead(self, at: int) -> int:
        """Inizio delle annotazioni e dei modificatori prima della classe."""
        code, limit = self.source.code, max(0, at - _LEAD_CHARS)
        at -= 1
        while at >= limit and code[at] not in ";{}":
            at = self.source.opening.get(at, at) - 1 if code[at] in ")]" else at - 1
        return at + 1

    def owners(self, positions: list[int]) -> Iterator[tuple[dict | None, bool]]:
        """Per ogni posizione crescente: (classe, vero se l'annotazione e della classe stessa)."""
        index, active = 0, []
        for at in positions:
            while index < len(self.items) and self.items[index]["open"] < at:
                active.append(self.items[index])
                index += 1
            while active and active[-1]["end"] < at:
                active.pop()
            ahead = next((c for c in self.items[index:index + 1] if c["lead"] <= at < c["at"]), None)
            yield (ahead, True) if ahead else (active[-1] if active else None, False)


# ---------------------------------------------------------------- Spring

_JAVA = re.compile(r"@((?:Get|Post|Put|Patch|Delete|Request)Mapping|RestController|Controller"
                   r"|FeignClient)\b\s*(\()?")
_JAVA_UNREAD = re.compile(
    r"@(?:Path|WebServlet|RepositoryRestResource|QueryMapping|MutationMapping)\b|\bHttpServlet\b"
    r"|\bRouterFunctions?\b|\bcoRouter\b|\brouting\s*\{|\bspark\.Spark\b"
    r"|\bio\.(?:javalin|micronaut|vertx|ktor|grpc)\b|\bSimpleUrlHandlerMapping\b"
    r"|\bregisterMapping\s*\(")
_JAVA_NAMED = re.compile(r"(\w+)\s*=(?!=)\s*")
_JAVA_METHOD = re.compile(r"\b(GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS|TRACE)\b")
CONTEXT_PATH = re.compile(r"context-path|contextPath|spring\.mvc\.servlet\.path|servlet:\s+path:"
                          r"|webflux[.\s:]+base-path")


def _mapping(source: Source, opened: int | None) -> tuple[list[str | None], tuple[str, ...]]:
    """(percorsi, metodi) degli argomenti di `@RequestMapping` e simili."""
    paths: list[str | None] = [""]
    methods: tuple[str, ...] = ()
    if opened is None:
        return paths, methods
    args = source.args(opened)
    if args is None:
        return [None], methods
    for index, at in enumerate(args):
        named = _JAVA_NAMED.match(source.code, at)
        if named is None or named[1] in ("value", "path"):
            paths = source.texts(named.end() if named else at)
        elif named[1] == "method":
            stop = args[index + 1] if index + 1 < len(args) else source.closing[opened]
            methods = tuple(dict.fromkeys(_JAVA_METHOD.findall(source.code, named.end(), stop)))
    return paths, methods


def read_java(source: Source, routes: Routes, spring: list[str]) -> None:
    """Rotte dei controller Spring; il proprietario comune e `("spring",)`."""
    if re.search(r"\.addPathPrefix\s*\(", source.code):
        spring.append(source.label)
    _unread(source, routes, _JAVA_UNREAD)
    found = list(_JAVA.finditer(source.code))
    classes = _Classes(source)
    methods_of: list[tuple] = []
    for match, (cls, own) in zip(found, classes.owners([m.start() for m in found])):
        opened = match.end() - 1 if match[2] else None
        if cls is None:
            continue
        if not own:
            if match[1].endswith("Mapping"):
                methods_of.append((match, cls, opened))
        elif match[1] == "RequestMapping":
            cls["paths"] = _mapping(source, opened)[0]
        elif not match[1].endswith("Mapping"):
            cls[match[1]] = True
    for match, cls, opened in methods_of:
        if "FeignClient" in cls:  # un client: chiama la rotta, non la espone
            continue
        paths, methods = _mapping(source, opened)
        if match[1] != "RequestMapping":
            methods = (match[1][:-len("Mapping")].upper(),)
        exposed = "RestController" in cls or "Controller" in cls
        if len(cls.get("paths", [""])) * len(paths) > MAX_ARGS:
            routes.unknown(source.where(match.start()), "troppi percorsi in una sola mappatura")
            continue
        for base in cls.get("paths", [""]):
            for path in paths:
                full = None if base is None or path is None else join(base, path)
                if full:
                    full = join("/", full)
                routes.add(methods, full, ("spring",) if exposed else None,
                           source.where(match.start()))
    for cls in classes.items:
        if ("RestController" in cls or "Controller" in cls) and re.search(
                r"\b(?:implements|extends)\b|:", cls["head"]):
            routes.unknown(source.where(cls["at"]), "altre mappature possono stare nell'interfaccia "
                                                    "o nella classe base")


def _unread(source: Source, routes: Routes, pattern: re.Pattern) -> None:
    """Un dubbio se il file usa una forma di rotta che questo modulo non legge."""
    match = pattern.search(source.code)
    if match is not None:
        routes.unknown(source.where(match.start()), "rotte in una forma non gestita "
                                                    f"({match[0].strip()[:60]})")


# ---------------------------------------------------------------- ASP.NET

_CS_ATTRIBUTE = re.compile(r"\[\s{0,20}(?=[A-Z])")
_CS_NAME = re.compile(r"(Http(Get|Post|Put|Patch|Delete|Head|Options)|Route)(?:Attribute)?\b\s*(\()?")
_CS_UNREAD = re.compile(
    r"\bAcceptVerbs\b|\bMap(?:\w*ControllerRoute|When|GrpcService|Fallback\w*|ReverseProxy|GraphQL"
    r"|Hub|OData\w*)\s*[<(]|\bapp\s*\.\s*Map\s*\(|\bUsePathBase\s*\(|\bI?CarterModule\b"
    r"|\bFastEndpoints\b|\bODataController\b|\bI\w+ModelConvention\b|\bServiceContract\b")
_CS_NEXT = re.compile(r"[^;{}()=]{0,500}")
_CS = {
    "root": re.compile(r"(?<![\w.])(\w+)\s*=\s*(?:\w+\s*\.\s*Build\s*\(\s*\)"
                       r"|WebApplication\s*\.\s*Create\s*\()"),
    "endpoints": re.compile(r"\.UseEndpoints\s*(\()\s*(\w+)\s*=>"),
    "params": re.compile(r"\(([^()]{0,300})\)\s{0,20}(?:where[^{}]{0,100})?\{"),
    "call": re.compile(r"(?<![\w.)])(?:(\w+)\s*=\s*)?(\w+)\s*\.\s*"
                       r"(Map(?:Get|Post|Put|Patch|Delete|Group|Methods))\s*\("),
}
_CS_PARAM = re.compile(r"\b(WebApplication|IEndpointRouteBuilder|RouteGroupBuilder)\s+(\w+)")


def read_csharp(source: Source, routes: Routes) -> None:
    _controllers(source, routes)
    _unread(source, routes, _CS_UNREAD)
    scopes = _Scopes(source)
    for at, kind, match in _events(source.code, _CS):
        end = scopes.block_end(at)
        if kind == "root":
            key = (source.label, at)
            routes.owners[key] = Owner(root=True)
            scopes.bind(match[1], key, end)
        elif kind == "endpoints":
            key = (source.label, at)
            routes.owners[key] = Owner(root=True)
            scopes.bind(match[2], key, source.closing.get(match.start(1), end))
        elif kind == "params":
            for param in _CS_PARAM.finditer(match[1]):
                key = (source.label, match.start(1) + param.start())
                # un gruppo non e mai un WebApplication: il prefisso e vuoto
                routes.owners[key] = Owner(root=param[1] == "WebApplication")
                scopes.bind(param[2], key, source.closing.get(match.end() - 1, end))
        else:
            _, owner = scopes.get(match[2], at)
            owner = _minimal(source, routes, owner, match[3], match.end() - 1)
            if match[1] and owner is not None:
                scopes.bind(match[1], owner, end)


def _minimal(source: Source, routes: Routes, owner, name: str, opened: int):
    """Una catena `x.MapGroup("/a").MapGet("/b", ...)`; ritorna l'ultimo gruppo."""
    while True:
        args = source.args(opened)
        path = source.value(args[0]) if args else None
        path = path if path is None else _slashed(path)
        if name == "MapGroup":
            key = (source.label, opened)
            routes.owners[key] = Owner(mounts=[(owner, path)])
            owner = key
        elif name.startswith("Map") and args:
            verb = name[3:].upper()
            methods = (verb,) if verb in METHODS else ()
            if name == "MapMethods" or methods:
                routes.add(methods, path, owner, source.where(opened))
        closed = source.closing.get(opened)
        link = _CHAIN.match(source.code, closed + 1) if closed is not None else None
        if link is None:
            return owner
        name, opened = link[1], link.end() - 1


def _controllers(source: Source, routes: Routes) -> None:
    code = source.code
    groups: list[dict] = []  # attributi consecutivi, della stessa dichiarazione
    end = -1
    for match in _CS_ATTRIBUTE.finditer(code):
        closed = source.closing.get(match.start())
        if closed is None:
            continue
        if not groups or source.skip(end + 1) != match.start():
            groups.append({"at": match.start(), "routes": [], "verbs": []})
        end = groups[-1]["end"] = closed
        for at in source.args(match.start()) or ():
            named = _CS_NAME.match(code, at)
            if named is None:
                continue
            args = (source.args(named.end() - 1) or []) if named[3] else []
            first = args[0] if args else None
            text = [] if first is None or re.compile(r"(?!template)\w+\s*[=:]").match(code, first) \
                else [source.value(source.skip(code.index(":", first) + 1)
                                   if code.startswith("template", first) else first)]
            if named[2]:
                groups[-1]["verbs"].append((named[2].upper(), text))
            else:
                groups[-1]["routes"] += text
    groups = [g for g in groups if g["routes"] or g["verbs"]]
    classes = _Classes(source)
    for group, (cls, own) in zip(groups, classes.owners([g["at"] for g in groups])):
        if cls is None:
            continue
        if own:
            cls["paths"] = group["routes"]
            continue
        words = _WORD.findall(_CS_NEXT.match(code, group["end"] + 1)[0])
        action = re.sub(r"Async$", "", words[-1]) if words else ""
        name = re.sub(r"Controller$", "", cls["name"])
        base = re.search(r":\s*(\w+)", cls["head"])
        plain = base is None or base[1] in ("ControllerBase", "Controller")
        for verb, own_path in group["verbs"]:
            for path in own_path or group["routes"] or [""]:
                for head in cls.get("paths") or [""]:
                    where, owner = source.where(group["at"]), ("aspnet",)
                    if path is None or head is None:
                        full = None
                    elif path.startswith(("/", "~/")):
                        full = path.removeprefix("~")
                    elif not cls.get("paths") and not plain:
                        full, owner = path, None  # [Route] puo stare nella classe base
                    elif not cls.get("paths") and not path:
                        full = None  # instradamento per convenzione
                    else:
                        full = join(_slashed(head), _slashed(path))
                    if full is not None:
                        full = _slashed(full.replace("[controller]", name.lower())
                                        .replace("[action]", action.lower()))
                    routes.add((verb,), full, owner, where)


# ---------------------------------------------------------------- Go

_GO = {
    "root": re.compile(r"(?<![\w.])((?:\w+\.)?\w+)\s*(?::=|=)\s*(gin\.(?:Default|New)|echo\.New"
                       r"|fiber\.New|chi\.New(?:Router|Mux)|http\.NewServeMux|mux\.NewRouter)\s*\("),
    "func": re.compile(r"\bfunc\s{0,20}(?:\([^()]{0,100}\)\s{0,20})?\w{0,100}\(([^()]{0,300})\)"
                       r"[^{}\n]{0,120}\{"),
    "return": re.compile(r"\breturn\s+(\w+)\s*(?=[\n;}])"),
    "call": re.compile(
        r"(?<![\w.)])(?:(\w+)\s*(?::=|=)\s*)?((?:\w+\.)?\w+)\s*\.\s*(GET|POST|PUT|PATCH|DELETE"
        r"|OPTIONS|HEAD|Any|Get|Post|Put|Patch|Delete|Options|Head|HandleFunc|Handle|Method"
        r"|MethodFunc|Group|Route|Mount|PathPrefix|With|Methods|Path|Host|NewRoute|Match|Add|All"
        r"|Headers|Queries|Schemes)\s*\("),
}
_GO_PARAM = re.compile(r"(\w+)\s+\*?(?:\w+\.)?(\w*(?:Router|Routes|Engine|Mux|Group|Echo|App))\b")
_GO_CLOSURE = re.compile(r"func\s*\(\s*(\w+)[^()]{0,100}\)\s*\{")
_GO_PATTERN = re.compile(r"(?:([A-Z]+)[ \t]+)?([^/\s]*)(/.*)?")
_GO_UNREAD = re.compile(
    r"[\"`][\w.]+/(?:beego|kataras/iris|valyala/fasthttp|julienschmidt/httprouter|emicklei/go-restful"
    r"|danielgtaylor/huma|gofiber/adaptor|go-kit|cloudwego|gobuffalo|revel|goji|uptrace/bunrouter"
    r"|grpc-ecosystem/grpc-gateway|dimfeld/httptreemux|99designs/gqlgen|connect\b)")
_GO_OTHER = {"Methods", "Path", "Host", "NewRoute", "Match", "Add", "All", "Headers", "Queries",
             "Schemes"}  # rotta composta a pezzi: non si legge
_GO_METHOD = re.compile(r"\s*http\.Method(\w+)")


def read_go(source: Source, routes: Routes, handed: list) -> bool:
    """Rotte di net/http, gin, echo, fiber, chi e gorilla/mux. `handed` riceve i router che una
    funzione restituisce, e tutti quelli di un file con `StripPrefix`, che ne cambia i percorsi;
    vero se nel file un router costruito altrove viene montato."""
    scopes, loose, mounted = _Scopes(source), "chi." in source.code, False
    taken: set[int] = set()  # funzioni il cui router e gia legato al chiamante
    strip = re.search(r"\bStripPrefix\s*\(", source.code) is not None
    foreign = next((at for at, t in source.literals.items() if _GO_UNREAD.match(t)), None)
    if foreign is not None:
        routes.unknown(source.where(foreign), "framework web non gestito")
    package = ("go-http",)
    routes.owners.setdefault(package, Owner(root=True))
    for at, kind, match in _events(source.code, _GO):
        end = scopes.block_end(at)
        if kind == "root":
            key = (source.label, at)
            routes.owners[key] = Owner(root=True,
                                       returnable=match[2].startswith(("chi", "http", "mux")))
            scopes.bind(match[1], key, scopes.size if "." in match[1] else end)
            if strip:
                handed.append(key)
        elif kind == "func":
            if match.end() - 1 not in taken:
                for param in _GO_PARAM.finditer(match[1]):
                    key = (source.label, match.start(1) + param.start())
                    routes.owners[key] = Owner(root=param[2] in ("Engine", "Echo", "App"))
                    scopes.bind(param[1], key, source.closing.get(match.end() - 1, end))
        elif kind == "return":
            _, key = scopes.get(match[1], at)
            if key is not None and routes.owners[key].returnable:
                handed.append(key)
        else:
            bound, owner = scopes.get(match[2], at)
            if match[2] == "http" and not bound:
                if not match[3].startswith("Handle"):  # `http.Get(...)` e un client
                    continue
                bound, owner = True, package
            result, other = _go_chain(source, routes, scopes, (bound, owner), match[3],
                                      match.end() - 1, taken, loose)
            mounted = mounted or other
            if match[1] and result is not None:
                scopes.bind(match[1], result, end)
    return mounted or strip


def _go_chain(source, routes, scopes, holder, name, opened, taken, loose):
    """Una catena di chiamate su un router: (gruppo creato, vero se monta un router ignoto)."""
    bound, owner = holder
    created, mounted, first = None, False, True
    while True:
        args = source.args(opened)
        path = source.value(args[0]) if args else None
        where = source.where(opened)
        closed = source.closing.get(opened)
        link = _CHAIN.match(source.code, closed + 1) if closed is not None else None
        closure = None
        if args and name in ("Group", "Route"):
            closure = _GO_CLOSURE.match(source.code, args[-1])
            if closure and len(args) == 1:
                path = ""
        if not args or not (bound or (path or "").startswith("/")):
            pass
        elif bound and (name in _GO_OTHER and first
                        or name == "PathPrefix" and (link is None or link[1] != "Subrouter")):
            routes.unknown(where, "rotta composta a pezzi: forma non gestita")
            return created, mounted
        elif name in ("Group", "Route", "PathPrefix"):
            created = (source.label, opened)
            routes.owners[created] = Owner(mounts=[(owner, path)])
            if closure:
                taken.add(closure.end() - 1)
                scopes.bind(closure[1], created,
                            source.closing.get(closure.end() - 1, closure.end()))
            bound, owner = True, created
        elif name == "Mount" and len(args) > 1:
            word = _WORD.match(source.code, args[1])
            known, child = scopes.get(word[0], opened) if word else (False, None)
            if known and child in routes.owners:
                routes.owners[child].mounts.append((owner, path))
            else:
                mounted = True
                routes.unknown(where, "monta un router che non si riconosce")
        elif name in ("HandleFunc", "Handle"):
            word = _WORD.match(source.code, args[1]) if len(args) > 1 else None
            inner = word is not None and scopes.get(word[0], opened)[1] is not None
            _go_pattern(source, routes, owner, path, link, where, inner)
        elif name in ("Method", "MethodFunc"):
            verb = source.value(args[0]) or (_GO_METHOD.match(source.code, args[0]) or ("", ""))[1]
            if len(args) > 1:
                routes.add((verb.upper(),) if verb else (), source.value(args[1]), owner, where)
        elif name != "With" and name not in _GO_OTHER:
            if name.upper() in METHODS or name == "Any":
                colon = path is not None and "{" not in path
                # chi: la radice di un gruppo risponde con e senza la barra finale
                for text in ("/", "") if loose and path == "/" else (path,):
                    routes.add(() if name == "Any" else (name.upper(),), text, owner, where,
                               colon=colon)
        if link is None:
            return created, mounted
        name, opened, first = link[1], link.end() - 1, False


def _go_pattern(source, routes, owner, path, link, where, inner: bool) -> None:
    """`"[METODO ][host]/percorso"` di ServeMux, o il percorso di gorilla con `.Methods(...)`.
    `inner`: dietro c'e un altro router del file, gia letto."""
    match = _GO_PATTERN.fullmatch(path) if path is not None else None
    if match is None or match[2] or not match[3]:
        routes.add((match[1],) if match and match[1] else (), None, owner, where)
        return
    if path.endswith("/") and not inner:
        routes.unknown(where, "la rotta risponde a un intero sottoalbero")
    methods = (match[1],) if match[1] else ()
    if not methods and link is not None and link[1] == "Methods":
        texts = []
        for at in source.args(link.end() - 1) or ():
            named = _GO_METHOD.match(source.code, at)
            texts.append(named[1] if named else source.value(at))
        methods = tuple(t.upper() for t in texts) if texts and None not in texts else ()
    routes.add(methods, match[3], owner, where)


# ---------------------------------------------------------------- tutti i file

SUFFIXES = {".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".java", ".kt",
            ".cs", ".go"}


class Collector:
    """Raccoglie le rotte dei file dati con `read`; `finish` le compone."""

    def __init__(self) -> None:
        self.routes = Routes()
        self.routes.owners[("aspnet",)] = Owner(root=True)
        self.js = JsFiles(self.routes)
        self.spring: list[str] = []  # dove si aggiunge un prefisso a tutti i controller
        self.has_java = self.go_mounts = False
        self.go_handed: list = []

    def read(self, label: str, text: str, short: str) -> None:
        """Un file; `short` e il nome relativo alla cartella dei sorgenti."""
        suffix = PurePosixPath(label).suffix.lower()
        if suffix == ".py":
            self.routes.python.read(label, text, short)
            return
        source = Source(label, text)
        if source.broken():
            self.routes.unknown(label, "il file ha una stringa che sembra non chiudersi")
        if suffix in (".java", ".kt"):
            self.has_java = True
            read_java(source, self.routes, self.spring)
        elif suffix == ".cs":
            read_csharp(source, self.routes)
        elif suffix == ".go":
            self.go_mounts |= read_go(source, self.routes, self.go_handed)
        else:
            self.js.read(source)

    def finish(self) -> list:
        self.js.finish()
        self.routes.owners[("spring",)] = Owner(root=not self.spring)
        if self.go_mounts:  # un router restituito puo essere montato sotto un prefisso
            for key in self.go_handed:
                self.routes.owners[key].root = False
        return self.routes.resolved()
