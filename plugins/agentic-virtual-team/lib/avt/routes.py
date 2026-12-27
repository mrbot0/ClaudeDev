"""Rotte HTTP dichiarate nel codice (`api-impl-check.py`, piano 2A Task 3): modello comune e FastAPI.

Una rotta nasce da un metodo, un percorso e un proprietario (applicazione, router, gruppo). Il
percorso completo dipende da dove il proprietario e montato, spesso in un altro file: `Routes`
raccoglie proprietari e montaggi di tutto il progetto e solo alla fine compone i percorsi. Cio che
non si riconosce per intero (percorso calcolato, prefisso sconosciuto, sottoalbero, framework non
gestito) diventa un dubbio (`known=False`) con il motivo: finche ce n'e uno, nessuna operazione si
puo dire assente."""
import ast
import re
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field

from . import repoindex

METHODS = ("GET", "PUT", "POST", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE")
MAX_PREFIXES = 50  # montaggi diversi dello stesso router
MAX_PATH_CHARS = 1000
MAX_IMPORT_HOPS = 10
MAX_ROUTES = 100_000
_CATCH_ALL = re.compile(r"/?(?:\*\*?|\(\.\*\)|\*splat)")  # la pagina di un'applicazione web
_ODD = re.compile(r"[*+?()\[\]\\\s<>]")
_COLON_PARAM = re.compile(r":\w+")
_FLASK_PARAM = re.compile(r"<(?:(\w+)(?:\([^()]*\))?:)?(\w+)>")
# vincolo di un parametro che non puo accettare una `/`
_CONSTRAINT = re.compile(r"(?!path$|apiVersion$)[\w\\()\[\]+{},:$^-]*")
# framework che questo modulo non legge: con uno di questi le rotte possono stare altrove
_PY_UNREAD = re.compile(
    r"(?:django|rest_framework|ninja|tornado|sanic|falcon|bottle|litestar|quart|pyramid|connexion"
    r"|robyn|blacksheep|cherrypy|flask_rest\w*|flask_smorest|flask_classful|flask_openapi3"
    r"|strawberry|graphene|ariadne|aiohttp\.web|starlette\.(?:routing|applications|endpoints))"
    r"(?:\.|\Z)")
_PY_KINDS = {"FastAPI": True, "Flask": True, "APIRouter": False, "Blueprint": False}  # radice
_PY_COMPUTED = {"add_url_rule", "add_route", "add_resource", "add_view", "as_view"}


@dataclass(frozen=True)
class Found:
    """Una rotta composta. `known=False`: un dubbio, `path` e solo la parte finale."""
    methods: tuple[str, ...]  # vuoto: la rotta non dice quali
    path: str
    known: bool
    where: str
    reason: str = ""


@dataclass
class Owner:
    prefix: str | None = ""  # `None`: calcolato
    root: bool = False  # vale da solo se nessuno lo monta
    returnable: bool = False  # Go: un tipo di router che si puo montare sotto un altro
    mounts: list = field(default_factory=list)  # (proprietario o riferimento, prefisso o None)


def join(head: str, tail: str) -> str:
    if head and tail and not tail.startswith("/"):
        tail = "/" + tail
    return head[:-1] + tail if head.endswith("/") and tail else head + tail


def templates(path: str, colon: bool) -> list[str] | None:
    """Il percorso con ogni parametro ridotto a `{}`: uno, o due se l'ultimo e facoltativo. `[]`
    per un percorso che accoglie tutto, `None` se vale per un sottoalbero, se un segmento e
    variabile solo in parte o se la forma non e gestita. `colon`: parametri `:id`, non `{id}`."""
    if _CATCH_ALL.fullmatch(path):
        return []
    out, at, optional = [], 0, None
    while at < len(path):
        char = path[at]
        if colon and char == ":":
            match = _COLON_PARAM.match(path, at)
            if match is None:
                return None
            at = match.end()
            if path[at:at + 1] == "(":
                at = _closed(path, at, "()")
                if at < 0 or not _CONSTRAINT.fullmatch(path[match.end() + 1:at - 1]):
                    return None
            maybe = path[at:at + 1] == "?"
            at += maybe
        elif char == "{" and not colon:
            end = _closed(path, at, "{}")
            if end < 0:
                return None
            inner, at = path[at + 1:end - 1], end
            if inner == "$":  # Go: solo la fine del percorso
                continue
            maybe = inner.endswith("?")
            if inner.startswith("*") or "..." in inner or not _CONSTRAINT.fullmatch(
                    inner.removesuffix("?").partition(":")[2]):
                return None
        elif char in "{}" or _ODD.match(char):
            return None
        else:
            out.append(char)
            at += 1
            continue
        if maybe:
            if at != len(path):
                return None
            optional = "".join(out).rstrip("/")
        out.append("{}")
    full = "".join(out)
    if any("{}" in part and part != "{}" for part in full.split("/")):
        return None
    return [full] if optional is None else [full, optional]


def _closed(text: str, start: int, pair: str) -> int:
    """Posizione dopo la parentesi che chiude quella in `start`, -1 se manca."""
    depth = 0
    for at in range(start, len(text)):
        depth += (text[at] == pair[0]) - (text[at] == pair[1])
        if not depth:
            return at + 1
    return -1


class Routes:
    """Rotte, proprietari e montaggi raccolti da tutti i file."""

    def __init__(self) -> None:
        self.owners: dict[object, Owner] = {}
        self.pending: list[tuple] = []
        self.found: list[Found] = []
        self.full = False
        self.python = PythonFiles(self)

    def add(self, methods, path: str | None, owner, where: str, *, colon: bool = False) -> None:
        """Una rotta di `owner` (`None`: sconosciuto); `path=None` se e calcolato."""
        if len(self.pending) < MAX_ROUTES:
            self.pending.append((tuple(methods), path, owner, where, colon))
        elif not self.full:
            self.full = True
            self.unknown(where, f"oltre {MAX_ROUTES} rotte: da qui non si leggono")

    def unknown(self, where: str, reason: str, path: str = "") -> None:
        """Un dubbio: il codice in `where` potrebbe implementare un'operazione qualunque."""
        self.found.append(Found((), path, False, where, reason))

    def resolved(self) -> list[Found]:
        """Tutte le rotte con il percorso completo."""
        self.python.finish()
        prefixes = self._prefixes()
        for methods, path, owner, where, colon in self.pending:
            if path is None:
                self.unknown(where, "il percorso è calcolato")
                continue
            for prefix, known in prefixes.get(owner, {("", False)}):
                full = join(prefix, path) or "/"
                shapes = templates(full, colon) if len(full) <= MAX_PATH_CHARS else None
                if shapes is None:
                    self.unknown(where, "il percorso ha una parte variabile che può valere per "
                                        "più rotte")
                    continue
                if not shapes and not methods:
                    self.unknown(where, "la rotta risponde a qualunque percorso")
                for shape in shapes:
                    if known:
                        self.found.append(Found(methods, shape, True, where))
                    else:
                        self.unknown(where, "il prefisso con cui è montata non è noto", shape)
        return self.found

    def _prefixes(self) -> dict[object, set[tuple[str, bool]]]:
        """Per ogni proprietario i prefissi possibili `(testo, noto)`. Visita iterativa; un ciclo
        o troppi montaggi danno un prefisso sconosciuto."""
        done: dict[object, set[tuple[str, bool]]] = {}
        lost = {("", False)}
        for start in self.owners:
            stack = [(start, False)]
            active = set()
            while stack:
                key, ready = stack.pop()
                if key in done:
                    continue
                owner = self.owners.get(key)
                if owner is None:
                    done[key] = lost
                    continue
                if not ready:
                    if key in active:
                        done[key] = lost
                        continue
                    active.add(key)
                    stack.append((key, True))
                    stack.extend((parent, False) for parent, _ in owner.mounts
                                 if parent not in done)
                    continue
                heads = {("", True)} if owner.root and not owner.mounts else set(lost)
                if owner.mounts:
                    heads = {_extend(head, prefix) for parent, prefix in owner.mounts
                             for head in done.get(parent, lost)}
                out = {_extend(head, owner.prefix) for head in heads}
                done[key] = out if len(out) <= MAX_PREFIXES else lost
        return done


def _extend(head: tuple[str, bool], tail: str | None) -> tuple[str, bool]:
    if tail is None or len(head[0]) + len(tail) > MAX_PATH_CHARS:
        return "", False
    return join(head[0], tail), head[1]


# ---------------------------------------------------------------- FastAPI e Flask

_VERBS = {m.lower() for m in METHODS}


def _dotted(node) -> str | None:
    """`a.b.c` di un'espressione fatta di soli nomi."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else None


class PythonFiles:
    """I file Python del progetto: FastAPI con `APIRouter`, Flask con `Blueprint`, tra file."""

    def __init__(self, routes: Routes) -> None:
        self.routes = routes
        self.names: dict[str, dict[tuple[str, str], object]] = {}  # file -> (funzione, nome)
        self.imports: dict[str, dict[str, str]] = {}
        self.labels: dict[str, str] = {}  # file -> nome relativo alla cartella dei sorgenti
        self.mounts: list[tuple] = []
        self.uses: list[tuple] = []
        self.known: dict[tuple, object] = {}

    def read(self, label: str, text: str, short: str) -> None:
        self.labels[label] = short
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
            self.routes.unknown(label, f"il file non si può analizzare ({type(exc).__name__})")
            return
        names: dict[tuple[str, str], object] = {}
        imports: dict[str, str] = {}
        self.names[label], self.imports[label] = names, imports
        constants: dict[str, str | None] = {}
        nodes = list(self._scoped(tree))
        for scope, node in nodes:
            self._declare(label, scope, node, names, imports, constants)
        for scope, node in nodes:
            self._collect(label, scope, node, constants)

    @staticmethod
    def _scoped(tree) -> Iterator[tuple[str, ast.AST]]:
        """`(funzioni che contengono il nodo, nodo)`, senza ricorsione."""
        stack: list[tuple[str, ast.AST]] = [("", tree)]
        while stack:
            scope, node = stack.pop()
            yield scope, node
            inner = scope
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner = f"{scope}/{node.name}:{node.lineno}"[-500:]
            stack.extend((inner, child) for child in ast.iter_child_nodes(node))

    def _declare(self, label, scope, node, names, imports, constants) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports[alias.asname or alias.name] = alias.name
                self._unread(label, node, alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            for alias in node.names:
                imports[alias.asname or alias.name] = (
                    base + ("" if base.endswith(".") else ".") + alias.name)
                self._unread(label, node, f"{base}.{alias.name}")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                name = _dotted(target)
                if name is None:
                    continue
                if not scope and isinstance(node.value, ast.Constant) \
                        and isinstance(node.value.value, str):
                    constants[name] = None if name in constants else node.value.value
                made = self._made(node.value, constants)
                if made is not None:
                    place = ("" if name.startswith("self.") else scope, name)
                    if place in names:  # due valori per lo stesso nome: non si sa quale vale
                        self.routes.owners[names[place]].mounts.append((None, None))
                        continue
                    names[place] = (label, *place)
                    self.routes.owners[names[place]] = made
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner = f"{scope}/{node.name}:{node.lineno}"[-500:]
            for arg in (*node.args.args, *node.args.kwonlyargs):
                kind = (_dotted(arg.annotation) or "").rpartition(".")[2]
                if kind in _PY_KINDS or arg.arg in ("app", "router"):
                    key = names[(inner, arg.arg)] = (label, inner, arg.arg)
                    self.routes.owners[key] = Owner(root=_PY_KINDS.get(kind, False))

    def _unread(self, label: str, node, module: str) -> None:
        if _PY_UNREAD.match(module):
            self.routes.unknown(f"{label}:{node.lineno}", "framework web non gestito "
                                                          f"({module.partition('.')[0]})")

    def _made(self, value, constants) -> Owner | None:
        """Il proprietario creato da `FastAPI(...)`, `APIRouter(...)`, `Flask(...)`..."""
        if not isinstance(value, ast.Call):
            return None
        kind = (_dotted(value.func) or "").rpartition(".")[2]
        if kind not in _PY_KINDS:
            return None
        prefix = "" if _PY_KINDS[kind] else self._argument(
            value, "prefix" if kind == "APIRouter" else "url_prefix", None, constants)
        return Owner(prefix=prefix, root=_PY_KINDS[kind])

    def _argument(self, call: ast.Call, name: str, index: int | None, constants) -> str | None:
        """Testo di un argomento; `""` se manca, `None` se e calcolato."""
        node = next((k.value for k in call.keywords if k.arg == name), None)
        if node is None and index is not None and len(call.args) > index:
            node = call.args[index]
        if node is None:
            unpacked = any(k.arg is None for k in call.keywords)
            return None if unpacked or any(isinstance(a, ast.Starred) for a in call.args) else ""
        return self._text(node, constants)

    def _text(self, node, constants) -> str | None:
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.JoinedStr):
            parts = [self._text(n.value if isinstance(n, ast.FormattedValue) else n, constants)
                     for n in node.values]
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts, left = [], node
            while isinstance(left, ast.BinOp) and isinstance(left.op, ast.Add):
                parts.insert(0, self._leaf(left.right, constants))
                left = left.left
                if len(parts) > 20:
                    return None
            parts.insert(0, self._leaf(left, constants))
        else:
            return constants.get(_dotted(node) or "")
        return None if None in parts else "".join(parts)

    def _leaf(self, node, constants) -> str | None:
        return None if isinstance(node, ast.BinOp) else self._text(node, constants)

    def _collect(self, label, scope, node, constants) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for call in node.decorator_list:
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                    self._route(label, scope, call, constants,
                                call.func.attr in ("route", "api_route"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            name = node.func.attr
            if name == "add_api_route":
                self._route(label, scope, node, constants, True)
            elif name in _PY_COMPUTED:
                self.routes.unknown(f"{label}:{node.lineno}", f"{name}: forma non gestita")
            elif name in ("include_router", "register_blueprint", "mount"):
                parent = _dotted(node.func.value)
                child = node.args[-1] if node.args else next(
                    (k.value for k in node.keywords if k.arg in ("router", "app", "blueprint")),
                    None)
                if name == "mount" and len(node.args) > 1:
                    child = node.args[1]
                elif name != "mount" and node.args:
                    child = node.args[0]
                if isinstance(child, ast.Call) and _dotted(child.func) == "StaticFiles":
                    return
                keyword = {"mount": "path", "include_router": "prefix"}.get(name, "url_prefix")
                prefix = self._argument(node, keyword, 0 if name == "mount" else None, constants)
                # Flask: il prefisso dato qui sostituisce quello del blueprint
                instead = keyword == "url_prefix" and prefix != ""
                self.mounts.append((label, scope, parent, _dotted(child) or "", prefix, instead,
                                    f"{label}:{node.lineno}"))

    def _route(self, label, scope, call, constants, listed: bool) -> None:
        owner, verb = _dotted(call.func.value), call.func.attr
        if owner is None or not (listed or verb in _VERBS):
            return
        methods: tuple[str, ...] = (verb.upper(),)
        if listed:
            value = next((k.value for k in call.keywords if k.arg == "methods"), None)
            texts = [self._text(e, constants) for e in value.elts] \
                if isinstance(value, (ast.List, ast.Set, ast.Tuple)) else []
            methods = tuple(t.upper() for t in texts if t) if None not in texts else ()
            if value is None:
                methods = ("GET",)
        path = self._argument(call, "rule" if verb == "route" else "path", 0, constants)
        if path is not None:
            path = _FLASK_PARAM.sub(lambda m: f"{{{m[2]}:{m[1] or ''}}}", path)
        self.uses.append((methods, path, label, scope, owner, f"{label}:{call.lineno}"))

    # -------------------------------------------------------- collegamento tra file

    def finish(self) -> None:
        """Trova i proprietari citati per nome, anche importati, e registra rotte e montaggi."""
        files = {label: {"language": "python"} for label in self.labels}
        short = {name: {"language": "python"} for name in self.labels.values()}
        modules = repoindex._python_modules(files)
        back = {name: label for label, name in self.labels.items()}
        for name, target in repoindex._python_modules(short).items():
            modules.setdefault(name, back[target])
        for label, scope, parent, child, prefix, instead, where in self.mounts:
            key = self._owner(label, scope, child, modules, files)
            if key is None:
                self.routes.unknown(where, "monta un router che non si riconosce")
                continue
            owner = self.routes.owners[key]
            if instead and owner.prefix:
                owner.prefix = None if owner.mounts else ""
            above = self._owner(label, scope, parent, modules, files) if parent else None
            owner.mounts.append((above, prefix))
        for methods, path, label, scope, owner, where in self.uses:
            self.routes.add(methods, path, self._owner(label, scope, owner, modules, files), where)

    def _owner(self, label, scope, name, modules, files):
        """La chiave del proprietario `name` visto da `scope`, `None` se non si trova."""
        asked = (label, scope, name)
        if asked not in self.known:
            self.known[asked] = self._search(label, scope, name, modules, files)
        return self.known[asked]

    def _search(self, label, scope, name, modules, files):
        while True:
            key = self.names.get(label, {}).get((scope, name))
            if key is not None:
                return key
            if not scope:
                break
            scope = scope.rpartition("/")[0]
        for _ in range(MAX_IMPORT_HOPS):
            imports = self.imports.get(label, {})
            parts, cut = name.split("."), name.count(".") + 1
            while cut and ".".join(parts[:cut]) not in imports:
                cut -= 1
            if not cut:
                return None
            spec = ".".join([imports[".".join(parts[:cut])], *parts[cut:]])
            label, name = self._module(spec, label, modules, files)
            if label is None:
                return None
            key = self.names.get(label, {}).get(("", name))
            if key is not None:
                return key
        return None

    @staticmethod
    def _module(spec: str, origin: str, modules, files) -> tuple[str | None, str]:
        """`(file, nome dentro il file)` di `pacchetto.modulo.nome`."""
        dots = len(spec) - len(spec.lstrip("."))
        parts = spec[dots:].split(".")
        for cut in range(len(parts) - 1, -1, -1):
            head = spec[:dots] + ".".join(parts[:cut])
            if not head:
                break
            probe = head + ("" if head.endswith(".") else ".") + "__nessuno__"
            target = repoindex._resolve_python(probe, origin, modules, files)
            if target is not None:
                return target, ".".join(parts[cut:])
        return None, ""
