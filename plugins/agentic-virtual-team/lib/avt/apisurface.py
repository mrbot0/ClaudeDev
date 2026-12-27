"""Interfaccia pubblica prima e dopo un porting (decisione Q5): due contratti OpenAPI, o le firme di due
cartelle Python.

Regola comune: si giudica cio che si riconosce, il resto si confronta per uguaglianza. Uguale va bene;
diverso e `SIGNATURE_NOT_CHECKED` e l'esito e `not_run`, mai `pass`. Il testo di un'espressione e uguale
solo se lo sono anche le definizioni della cartella che cita.
Python si legge con `ast`, senza eseguirlo. Pubblico e cio che sta in `__all__` o, senza, i nomi che non
cominciano con `_`; un import conta solo in un `__init__.py`, e si segue fino alla definizione dentro la
cartella. I membri di una classe comprendono quelli delle basi che si trovano.
Dei contratti si usa il confronto di `openapi.breaking_internal`, piu cio che un porting non deve perdere
anche se per chi chiama e compatibile: parametri e campi della richiesta tolti."""

import ast
import builtins
import hashlib
import posixpath
import re
import sys
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from avt import importrules, openapi, portorder, repoindex
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

PYTHON = frozenset({"python"})
HINT = ("Le firme si confrontano solo tra due cartelle Python. Tra linguaggi diversi usa port-map.py per "
        "i nomi e i test di contratto per il comportamento")
_FUNCTIONS = ("funzione", "funzione async", "metodo statico", "metodo di classe", "proprieta")
_BLOCKS = ("body", "orelse", "finalbody")
_ANY, _POS, _KW, _STAR, _KWARGS = "any", "pos", "kw", "*", "**"
# decoratori di cui si conosce l'effetto sulla firma; ogni altro si confronta per uguaglianza
_COMPLETES = frozenset({"setter", "deleter", "getter"})
_KNOWN_MARKS = frozenset({"overload", "staticmethod", "classmethod", "property", "cached_property",
                          "abstractmethod", "final", "override", *_COMPLETES})
_KNOWN_CLASS_MARKS = frozenset({"dataclass", "final", "runtime_checkable"})
_ENUMS = frozenset({"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"})
_PLAIN_BASES = frozenset({"object", "ABC", "Generic", "Protocol", "NamedTuple", *_ENUMS})
_MAKERS = frozenset({"partial", "partialmethod", "namedtuple", "NamedTuple", "TypedDict", "NewType"})
_DYNAMIC = frozenset({"globals", "vars", "locals", "exec", "setattr"})
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_TYPE_ALIAS = getattr(ast, "TypeAlias", ())  # `type X = ...`, da Python 3.12
# i metodi speciali: quelli dei tipi di Python, e quelli che nessun tipo di Python ha
_SPECIAL = frozenset(n for t in vars(builtins).values() if isinstance(t, type) for n in dir(t)
                     if n.startswith("__") and callable(getattr(t, n, None))) - {"__class__", "__new__"} | frozenset(
    f"__{n}__" for n in ("await aiter anext aenter aexit enter exit getattr get set delete set_name missing copy "
                         "deepcopy bytes complex matmul rmatmul imatmul isub ifloordiv itruediv imod ipow ilshift "
                         "irshift fspath index length_hint post_init").split())
_LITERAL = (ast.Constant, ast.Tuple, ast.List, ast.Set, ast.Dict, ast.UnaryOp, ast.unaryop, ast.expr_context)
MAX_HOPS = 30          # import e alias seguiti in fila
MAX_ANCESTORS = 200    # oltre, la classe conta come non letta
MAX_MEMBERS = 1_000_000  # membri ereditati copiati in un confronto
MAX_STARRED = 200_000  # nomi di `import *` copiati in una cartella
MAX_CITED = 200_000    # coppie di definizioni citate confrontate
_NOTHING: list = []    # un oggetto solo: le impronte si ricordano per `id`


# --- lettura del codice Python -------------------------------------------------------------

@dataclass(frozen=True)
class Branch:
    """Il ramo in cui sta un'istruzione: `node` e `if`, `try`, un `except`..., `above` il ramo che lo contiene."""
    above: "Branch | None"
    node: ast.AST
    part: str


Source = tuple[Branch | None, ast.AST]   # un'istruzione, o un'espressione, e il ramo in cui sta


@dataclass
class Param:
    name: str
    kind: str
    required: bool = True
    default: str = ""
    annotation: str = ""


@dataclass
class Entry:
    kind: str                       # uno di `_FUNCTIONS`, "classe", "variabile", "import"
    line: int
    params: list[Param] = field(default_factory=list)
    unsure: bool = False            # definito piu volte, o riassegnato: non si sa quale vale
    members: dict[str, "Entry"] = field(default_factory=dict)
    bases: tuple[tuple[str, str], ...] = ()  # (nome con i punti, o vuoto; testo dell'espressione)
    open: bool = False              # puo avere nomi che qui non si vedono
    marks: tuple[str, ...] = ()     # decoratori di cui non si conosce l'effetto
    returns: str = ""
    abstract: bool = False
    writable: bool = False          # proprieta che si puo assegnare
    fields: list[Param] | None = None  # campi di una dataclass o di una NamedTuple
    value: str = ""                 # impronta dell'espressione assegnata a una variabile
    literal: bool = False           # l'espressione e una costante scritta per esteso
    maker: bool = False             # il valore e una funzione o una classe costruita (`partial`, ...)
    link: tuple[str | None, str] | None = None  # import: (modulo, nome); alias: (None, nome con i punti)
    starred: bool = False           # viene da `import *`
    origin: "Module | None" = None  # con `starred`: il modulo in cui e scritto l'import
    sources: list[Source] = field(default_factory=list)  # le istruzioni che lo definiscono
    cited: list[Source] = field(default_factory=list)    # espressioni che contano per chi chiama

    def same(self, other: "Entry") -> bool:
        return self.kind != "classe" and (
            (self.kind, self.params, self.marks, self.value, self.link)
            == (other.kind, other.params, other.marks, other.value, other.link))


@dataclass
class Module:
    label: str
    names: dict[str, Entry]
    exported: list[str] | None      # `__all__`
    open: bool                      # ha nomi che qui non si vedono
    stars: list[tuple[str, Source]] = field(default_factory=list)   # `from <spec> import *`
    hidden: list[Source] = field(default_factory=list)              # le istruzioni che creano quei nomi
    replaced: bool = False          # `sys.modules[...] = ...`
    key: str = ""                   # come lo si importa, vedi `_key`
    lost: bool = False              # `import *` da un file della cartella che non si legge
    through: list["Module"] = field(default_factory=list)  # moduli aperti da cui viene un `import *`

    @property
    def package(self) -> bool:
        return posixpath.basename(self.label) == "__init__.py"

    def public(self) -> list[str]:
        if self.exported is not None:
            return self.exported
        return [n for n, e in self.names.items()
                if not n.startswith("_") and (e.kind != "import" or self.package or e.starred)]


def _last(node: ast.AST) -> str:
    """L'ultimo nome di `a.b.c`, `c`, `c(...)` o `c[...]`; vuoto per il resto."""
    while isinstance(node, (ast.Call, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _dotted(node: ast.AST) -> str:
    """`a.b.c` scritto per esteso, anche seguito da `[...]`; vuoto per il resto."""
    parts = []
    node = node.value if isinstance(node, ast.Subscript) else node
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _is_main(node: ast.AST) -> bool:
    return isinstance(node, ast.If) and any(isinstance(n, ast.Name) and n.id == "__name__"
                                            for n in ast.walk(node.test))


def _statements(body: list[ast.stmt]) -> Iterator[tuple[ast.stmt, Branch | None]]:
    """(istruzione, ramo) di un modulo o di una classe, senza entrare in funzioni e classi."""
    stack: list[tuple[ast.stmt, Branch | None]] = [(stmt, None) for stmt in reversed(body)]
    while stack:
        stmt, branch = stack.pop()
        yield stmt, branch
        if isinstance(stmt, _DEFINITIONS) or _is_main(stmt):
            continue
        inner = [(s, Branch(branch, stmt, name)) for name in _BLOCKS for s in getattr(stmt, name, None) or ()]
        for part in (*getattr(stmt, "handlers", ()), *getattr(stmt, "cases", ())):
            here = Branch(Branch(branch, stmt, ""), part, "")
            inner += [(s, here) for s in part.body]
        stack += reversed(inner)


def _dump(node: ast.AST | None) -> str:
    return "" if node is None else ast.dump(node)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _is_text(node: ast.AST) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _shape(sources: list[Source], bodies: bool) -> tuple[str, tuple[str, ...]]:
    """(impronta, nomi citati e non definiti li dentro) di alcune istruzioni, senza docstring; `bodies`:
    anche con il corpo delle funzioni. Dei rami conta la condizione, non il resto del loro contenuto."""
    out = hashlib.sha256()
    names: dict[str, None] = {}
    bound: set[str] = set()
    stack: list[object] = []
    for branch, node in reversed(sources):
        stack.append(node)
        while branch is not None:
            stack += [branch, branch.part]
            branch = branch.above
    while stack:
        item = stack.pop()
        skip: tuple[str, ...] = ("ctx", "type_comment", "kind")
        if isinstance(item, Branch):
            item, skip = item.node, (*skip, *_BLOCKS, "handlers", "cases")
        if isinstance(item, list):
            out.update(b"[%d" % len(item))
            stack += reversed(item)
            continue
        if not isinstance(item, ast.AST):
            out.update(f"={item!r};".encode("utf-8", "surrogatepass"))
            continue
        out.update(f"({type(item).__name__}".encode())
        if isinstance(item, (ast.Name, ast.Attribute)) and (dotted := _dotted(item)):
            (bound.add if isinstance(item.ctx, ast.Store) and isinstance(item, ast.Name) else
             names.setdefault)(dotted)
            out.update(f"={dotted};".encode("utf-8", "surrogatepass"))
            continue
        if isinstance(item, ast.arg):
            bound.add(item.arg)
        for name in reversed(item._fields):
            if name in skip:
                continue
            value = getattr(item, name, None)
            if name == "body" and isinstance(item, _DEFINITIONS):
                value = ([s for s in value if not _is_text(s)] if bodies or isinstance(item, ast.ClassDef) else [])
            stack.append(value)
    return out.hexdigest(), tuple(n for n in names if n.partition(".")[0] not in bound)


def _params(args: ast.arguments, bound: bool) -> list[Param]:
    """I parametri; `bound`: il primo (`self`, `cls`) lo passa Python."""
    out = [Param(a.arg, _POS, annotation=_dump(a.annotation)) for a in args.posonlyargs]
    out += [Param(a.arg, _ANY, annotation=_dump(a.annotation)) for a in args.args]
    for param, default in zip(reversed(out), reversed(args.defaults)):
        param.required, param.default = False, _dump(default)
    if bound:
        del out[:1]
    if args.vararg:
        out.append(Param(args.vararg.arg, _STAR, False))
    for a, default in zip(args.kwonlyargs, args.kw_defaults):
        out.append(Param(a.arg, _KW, default is None, _dump(default), _dump(a.annotation)))
    if args.kwarg:
        out.append(Param(args.kwarg.arg, _KWARGS, False))
    return out


def _marks(node, known: frozenset[str]) -> tuple[set[str], list[ast.expr]]:
    """(nomi dei decoratori, quelli non in `known`)."""
    names = [_last(d) for d in node.decorator_list]
    return set(names), [d for d, name in zip(node.decorator_list, names) if name not in known]


def _cited(*nodes: ast.AST | None) -> list[Source]:
    return [(None, node) for node in nodes if node is not None]


def _defaults(args: ast.arguments) -> list[ast.expr | None]:
    return [*args.defaults, *args.kw_defaults]


def _function(node: ast.FunctionDef | ast.AsyncFunctionDef, in_class: bool) -> Entry | None:
    """`None` per le varianti `@overload`."""
    marks, unknown = _marks(node, _KNOWN_MARKS)
    if "overload" in marks:
        return None
    kind = "funzione async" if isinstance(node, ast.AsyncFunctionDef) else "funzione"
    if in_class:
        kind = ("metodo statico" if "staticmethod" in marks else "metodo di classe" if "classmethod" in marks
                else "proprieta" if marks & {"property", "cached_property"} else kind)
    bound = in_class and kind != "metodo statico"
    return Entry(kind, node.lineno, _params(node.args, bound), marks=tuple(map(_dump, unknown)),
                 returns=_dump(node.returns), abstract="abstractmethod" in marks,
                 writable="cached_property" in marks, cited=_cited(*unknown, *_defaults(node.args)))


def _options(node: ast.Call | ast.AST) -> dict[str | None, ast.expr]:
    return {k.arg: k.value for k in node.keywords} if isinstance(node, ast.Call) else {}


def _is_false(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def _fields(node: ast.ClassDef, only_named: bool) -> list[Param]:
    """I campi annotati di una dataclass o di una NamedTuple, in ordine."""
    out = []
    kind = _KW if only_named else _ANY
    for stmt in node.body:
        if (not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name)
                or _last(stmt.annotation) == "ClassVar"):
            continue
        if _last(stmt.annotation) == "KW_ONLY":
            kind = _KW
            continue
        value, required, here = stmt.value, stmt.value is None, kind
        if isinstance(value, ast.Call) and _last(value) == "field":
            given = _options(value)
            if _is_false(given.get("init")):
                continue
            if "kw_only" in given:
                here = _ANY if _is_false(given["kw_only"]) else _KW
            required = not {"default", "default_factory"} & given.keys()
        out.append(Param(stmt.target.id, here, required, _dump(value), _dump(stmt.annotation)))
    return out


def _class(node: ast.ClassDef) -> Entry:
    marks, unknown = _marks(node, _KNOWN_CLASS_MARKS)
    inner = _Reader(True)
    inner.read(node.body)
    bases = tuple(("" if isinstance(b, ast.Call) else _dotted(b), _dump(b)) for b in node.bases)
    out = Entry("classe", node.lineno, members=inner.names, bases=bases, marks=tuple(map(_dump, unknown)),
                cited=_cited(*unknown, *(b for b in node.bases if isinstance(b, ast.Call)),
                             *(k.value for k in node.keywords)))
    out.marks += tuple(sorted(f"{k.arg}={_dump(k.value)}" for k in node.keywords
                              if not (k.arg == "metaclass" and _last(k.value) == "ABCMeta")))
    out.open = bool(inner.hidden or inner.stars) or "__getattr__" in inner.names
    if "dataclass" in marks:
        given = _options(next(d for d in node.decorator_list if _last(d) == "dataclass"))
        kw_only = "kw_only" in given and not _is_false(given.pop("kw_only"))
        if not _is_false(given.get("init")):
            out.fields = _fields(node, kw_only)
        out.marks += tuple(sorted(f"dataclass {name}={_dump(value)}" for name, value in given.items()))
        out.cited += _cited(*given.values())
    elif any(name.rpartition(".")[2] == "NamedTuple" for name, _ in bases):
        out.fields = _fields(node, False)
    return out


def _value(stmt: ast.Assign | ast.AnnAssign | ast.AugAssign | None, line: int, in_class: bool) -> Entry:
    """Una variabile, o la funzione che le si assegna con `lambda`."""
    value = getattr(stmt, "value", None)
    if isinstance(value, ast.Lambda):
        return Entry("funzione", line, _params(value.args, in_class), cited=_cited(*_defaults(value.args)))
    plain = isinstance(stmt, (ast.Assign, ast.AnnAssign))
    out = Entry("variabile", line, value=_digest(_dump(value)) if stmt is not None else "", cited=_cited(value))
    out.literal = plain and (value is None or all(isinstance(n, _LITERAL) for n in ast.walk(value)))
    out.maker = isinstance(value, ast.Call) and _last(value) in _MAKERS
    if isinstance(stmt, ast.AnnAssign):
        out.returns = _dump(stmt.annotation)
    if plain and not isinstance(value, ast.Subscript) and (alias := _dotted(value)):
        out.link = (None, alias)
    return out


def _targets(node: ast.AST | None) -> Iterator[ast.AST]:
    stack = [node]
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Tuple, ast.List)):
            stack += reversed(node.elts)
        elif isinstance(node, ast.Starred):
            stack.append(node.value)
        elif node is not None:
            yield node


def _replaces(stmt: ast.stmt) -> bool:
    """`sys.modules[...] = ...`: chi importa il modulo riceve un altro oggetto."""
    return isinstance(stmt, ast.Assign) and any(
        isinstance(t, ast.Subscript) and _dotted(t.value) in ("sys.modules", "modules")
        for target in stmt.targets for t in _targets(target))


def _is_dynamic(stmt: ast.stmt) -> bool:
    """L'istruzione puo creare nomi che non si vedono (`globals()[...] = ...`)."""
    return isinstance(stmt, (ast.Expr, ast.Assign, ast.AugAssign)) and (_replaces(stmt) or any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _DYNAMIC
        for n in ast.walk(stmt)))


class _Reader:
    """I nomi definiti in un modulo o in una classe."""

    def __init__(self, in_class: bool) -> None:
        self.in_class = in_class
        self.names: dict[str, Entry] = {}
        self.exported: dict[str, None] | None = None
        self.here: Source | None = None                     # l'istruzione che si legge
        self.hidden: list[Source] = []                      # quelle che creano nomi che non si leggono
        self.stars: list[tuple[str, Source]] = []

    def hide(self) -> None:
        if not self.hidden or self.hidden[-1] is not self.here:
            self.hidden.append(self.here)

    def add(self, name: str, entry: Entry, branch: Branch | bool | None) -> None:
        old = self.names.get(name)
        entry.sources = entry.sources or [self.here]
        plain = ("variabile", "import")
        if old is None or not branch and (entry.kind not in plain or old.kind in plain):
            self.names[name] = entry  # nella stessa sequenza vale l'ultima definizione
            return
        if not old.same(entry):
            kinds = {old.kind, entry.kind}
            if kinds == {"variabile"}:
                old.value, old.literal = _digest(old.value + entry.value), old.literal and entry.literal
                old.link = None
            elif kinds == {"variabile", "import"}:  # `except ImportError: x = None`
                self.names[name] = old if old.kind == "import" else entry
            else:
                self.names[name] = entry if old.kind in plain and entry.kind not in plain else old
                self.names[name].unsure = True
        kept = self.names[name]
        old.sources += entry.sources
        old.cited += entry.cited
        kept.sources, kept.cited = old.sources, old.cited

    def export(self, value: ast.AST | None) -> None:
        """Nomi aggiunti a `__all__`; un elenco calcolato non si legge."""
        self.exported = {} if self.exported is None else self.exported
        if not isinstance(value, (ast.List, ast.Tuple)):
            self.hide()
            return
        for item in value.elts:
            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                self.exported[item.value] = None
            else:
                self.hide()

    def assign(self, stmt: ast.Assign | ast.AnnAssign | ast.AugAssign, branch: Branch | None) -> None:
        single = isinstance(stmt, (ast.AnnAssign, ast.AugAssign))
        for target in [stmt.target] if single else stmt.targets:
            entry = None if isinstance(target, (ast.Tuple, ast.List)) else _value(stmt, stmt.lineno, self.in_class)
            for name in _targets(target):
                if isinstance(name, ast.Attribute) and isinstance(name.value, ast.Name):
                    owner = self.names.get(name.value.id)
                    if owner is not None and owner.kind == "classe":
                        owner.open = True  # `Classe.metodo = ...`
                elif not isinstance(name, ast.Name):
                    continue
                elif name.id != "__all__" or self.in_class:
                    given = entry or Entry("variabile", stmt.lineno, value=_digest(_dump(stmt.value)),
                                           cited=_cited(stmt.value))
                    self.add(name.id, given, branch or isinstance(stmt, ast.AugAssign))
                elif not isinstance(stmt, ast.AnnAssign) or stmt.value is not None:
                    if isinstance(stmt, ast.Assign) and not branch:
                        self.exported = None
                    self.export(stmt.value)

    def call(self, stmt: ast.Expr) -> None:
        """`__all__.append(...)` e `__all__.extend(...)`; ogni altro uso di `__all__` non si legge."""
        func = stmt.value.func if isinstance(stmt.value, ast.Call) else None
        if (not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name)
                or func.value.id != "__all__"):
            return
        args = stmt.value.args
        if func.attr == "append" and len(args) == 1:
            self.export(ast.List(elts=args))
        else:
            self.export(args[0] if func.attr == "extend" and len(args) == 1 else None)

    def imports(self, stmt: ast.Import | ast.ImportFrom, branch: Branch | None) -> None:
        if isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__":
            return
        for alias in stmt.names:
            if alias.name == "*":
                self.stars.append(("." * stmt.level + (stmt.module or ""), self.here))
            elif isinstance(stmt, ast.ImportFrom):
                link = ("." * stmt.level + (stmt.module or ""), alias.name)
                self.add(alias.asname or alias.name, Entry("import", stmt.lineno, link=link), branch)
            else:
                first = alias.name.partition(".")[0]
                self.add(alias.asname or first,
                         Entry("import", stmt.lineno, link=(alias.name if alias.asname else first, "")), branch)

    def function(self, stmt: ast.FunctionDef | ast.AsyncFunctionDef, branch: Branch | None) -> None:
        completes = {_last(d) for d in stmt.decorator_list} & _COMPLETES if self.in_class else set()
        if not completes:
            entry = _function(stmt, self.in_class)
            if entry:
                self.add(stmt.name, entry, branch)
            return
        old = self.names.get(stmt.name)
        if old is None or old.kind != "proprieta":  # completa una proprieta di un'altra classe
            self.names[stmt.name] = Entry("proprieta", stmt.lineno, unsure=True, sources=[self.here])
        elif "setter" in completes:
            old.writable = True

    def read(self, body: list[ast.stmt]) -> None:
        for stmt, branch in _statements(body):
            self.here = (branch, stmt)
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.function(stmt, branch)
            elif isinstance(stmt, ast.ClassDef):
                self.add(stmt.name, _class(stmt), branch)
            elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
                self.imports(stmt, branch)
            elif isinstance(stmt, _TYPE_ALIAS):
                self.add(stmt.name.id, Entry("variabile", stmt.lineno, value=_digest(_dump(stmt))), branch)
            elif isinstance(stmt, ast.Delete):
                for name in _targets(ast.Tuple(elts=stmt.targets)):
                    if isinstance(name, ast.Name) and name.id in self.names:
                        if branch:
                            self.names[name.id].unsure = True
                            self.names[name.id].sources.append(self.here)
                        else:
                            del self.names[name.id]
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.With, ast.AsyncWith)):
                bound = [stmt.target] if hasattr(stmt, "target") else [i.optional_vars for i in stmt.items]
                for name in (n for target in bound for n in _targets(target)):
                    if isinstance(name, ast.Name):
                        self.add(name.id, Entry("variabile", stmt.lineno), True)
            else:
                if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    self.assign(stmt, branch)
                elif isinstance(stmt, ast.Expr):
                    self.call(stmt)
                if _is_dynamic(stmt):
                    self.hide()


def read_module(path: Path, label: str) -> Module:
    """Il modulo in `path`; `ValueError` se non si analizza, con il motivo."""
    try:
        if path.stat().st_size > repoindex.MAX_ANALYSED_BYTES:
            raise ValueError("File troppo grande, non analizzato")
        raw = path.read_bytes()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            reader = _Reader(False)
            reader.read(ast.parse(raw).body)
    except SyntaxError as exc:
        raise ValueError(f"Errore di sintassi alla riga {exc.lineno}: {clip(exc.msg)}") from exc
    except OSError as exc:
        raise ValueError(f"File non leggibile: {exc.strerror or type(exc).__name__}") from exc
    except (MemoryError, RecursionError) as exc:
        raise ValueError(f"File Python non analizzabile: {type(exc).__name__}") from exc
    if "__getattr__" in reader.names:
        reader.hidden += reader.names["__getattr__"].sources
    return Module(label, reader.names, None if reader.exported is None else list(reader.exported),
                  bool(reader.hidden), reader.stars, reader.hidden,
                  any(_replaces(node) for _, node in reader.hidden))


# --- definizioni dietro import, alias ed ereditarieta --------------------------------------

@dataclass
class Klass:
    """Una classe con i membri delle basi che si trovano."""
    members: dict[str, Entry]
    ancestors: set[str]             # nomi, senza quelli privati che si sono letti
    unread: tuple[str, ...]         # basi non trovate, come sono scritte
    open: bool                      # puo avere membri che non si vedono
    fields: frozenset[str] = frozenset()
    homes: dict[str, tuple[Module, Entry]] = field(default_factory=dict)  # membro -> modulo e classe che lo definisce

    def variables(self) -> list[tuple[str, str, str]]:
        return [(n, e.value, e.returns) for n, e in self.members.items() if e.kind == "variabile"]


@dataclass(frozen=True)
class Beyond:
    """Un nome che sta fuori da cio che si legge: `text` dice dove; `module`, se e un modulo della cartella
    con nomi che non si vedono."""
    text: str
    module: Module | None = field(default=None, compare=False)


class Package:
    """I moduli Python di una cartella: segue import e alias fino alla definizione."""

    def __init__(self, label: str, modules: list[Module]) -> None:
        self.name = posixpath.basename(label)
        self.modules: dict[str, Module] = {}
        for module in modules:
            module.key = _key(label, module.label)
            self.modules.setdefault(module.key, module)
        self._found: dict[int, object] = {}
        self._cut: set[tuple[int, int]] = set()   # (import, passaggi) in cui il limite e finito
        self._limited = False
        self._classes: dict[int, Klass] = {}
        self._copied = self._starred = 0
        self._stars()

    def _stars(self) -> None:
        """I nomi di `from <modulo della cartella> import *`; quelli di un altro pacchetto non si vedono."""
        users: dict[int, list[Module]] = {}
        for module in self.modules.values():
            for spec, source in module.stars:
                target = self.module(module, spec)
                if target is None:
                    module.open = True
                    module.hidden.append(source)
                    module.lost = module.lost or self._is_inside(spec)
                elif target is not module:
                    users.setdefault(id(target), []).append(module)
        # prima chi viene importato, poi chi importa; in un giro si ripassa finche qualcosa cambia
        waiting = dict.fromkeys(self._bottom_up())
        while waiting:
            module = next(iter(waiting))
            del waiting[module]
            if self._expand(self.modules[module]):
                waiting.update(dict.fromkeys(user.key for user in users.get(id(self.modules[module]), ())))

    def _bottom_up(self) -> list[str]:
        out: dict[str, None] = {}
        entered: set[str] = set()
        for start in self.modules:
            stack = [(start, False)]
            while stack:
                key, done = stack.pop()
                if done:
                    out[key] = None
                elif key not in entered:
                    entered.add(key)
                    stack.append((key, True))
                    module = self.modules[key]
                    stack += [(t.key, False) for spec, _ in module.stars if (t := self.module(module, spec))]
        return list(out)

    def _expand(self, module: Module) -> bool:
        """Aggiunge a `module` i nomi dei suoi `import *`; vero se qualcosa e cambiato."""
        changed = False
        for spec, source in reversed(module.stars):  # tra due `import *` vale l'ultimo
            target = self.module(module, spec)
            if target is None or target is module:
                continue
            if target.open and not any(m is target for m in module.through):
                module.through.append(target)
                module.open, module.lost, changed = True, module.lost or target.lost, True
            names = target.public()
            self._starred += len(names)
            if self._starred > MAX_STARRED:
                changed = changed or not module.lost
                module.open = module.lost = True
                return changed
            for name in names:
                old = module.names.get(name)
                known = name in target.names or self.submodule(target, name) is not None
                if not known or old is not None and (old.starred or old.line > source[1].lineno):
                    continue
                entry = target.names.get(name)
                if entry is None or not entry.starred or entry.unsure:  # se no, lo stesso import vale anche qui
                    entry = Entry("import", source[1].lineno, link=(spec, name), starred=True, origin=module,
                                  sources=[source])
                if old is not None and source[0] is not None:  # in un ramo: non si sa quale vale
                    entry = old
                    entry.unsure, entry.starred = True, True
                    entry.sources.append(source)
                module.names[name], changed = entry, True
        return changed

    def _is_inside(self, spec: str) -> bool:
        return spec.startswith(".") or spec.partition(".")[0] == self.name

    def is_cut(self, entry: Entry) -> bool:
        """`follow` si e fermato al limite dei passaggi."""
        return (id(entry), MAX_HOPS) in self._cut

    def follow(self, module: Module, entry: Entry, hops: int = MAX_HOPS):
        """`(modulo, definizione)`, un `Module`, `Beyond` se sta fuori da cio che si legge, o `None` se
        l'import non porta a nulla."""
        if entry.link is None:
            return module, entry
        module, key = entry.origin or module, id(entry)
        if key in self._found:
            return self._found[key]
        if not hops or (key, hops) in self._cut:
            self._limited = True
            return None
        before, self._limited = self._limited, False
        self._found[key] = None  # un giro di import non porta a nulla
        found = self._follow(module, entry, hops - 1)
        if found is None and self._limited:
            del self._found[key]
            self._cut.add((key, hops))
        else:
            self._found[key] = found
        self._limited = self._limited or before
        return found

    def _follow(self, module: Module, entry: Entry, hops: int):
        spec, name = entry.link
        if spec is None:
            found = self.look(module, name, hops)
            first = module.names.get(name.partition(".")[0])
            lost = first is not None and first.kind == "import" and not _is_standard(first)
            if found and (lost or not isinstance(found, Beyond)):
                return found
            return None if lost else (module, entry)
        holder = self.module(module, spec)
        if holder is None:
            return None if self._is_inside(spec) else Beyond(f"{spec}:{name}")
        if holder is module:  # `from . import sub` dentro il pacchetto stesso
            return self.submodule(module, name)
        return self._name(holder, name, hops) if name else holder

    def look(self, module: Module, dotted: str, hops: int = MAX_HOPS):
        """Come `follow`, per `a.b.c` scritto in `module`."""
        found: object = module
        for part in dotted.split("."):
            if isinstance(found, Beyond):
                found = Beyond(f"{found.text}.{part}", found.module)
            elif isinstance(found, Module):
                found = self._name(found, part, hops)
            else:
                return None
        return found

    def _name(self, module: Module, name: str, hops: int):
        entry = module.names.get(name)
        if entry is not None:
            return self.follow(module, entry, hops)
        hidden = Beyond(f"{module.key}:{name}", module) if module.open and not module.lost else None
        return self.submodule(module, name) or hidden

    def cited(self, module: Module, scope: Entry | None, dotted: str) -> object:
        """Cio che indica un nome citato in un'espressione di `module`, o della classe `scope`: come
        `follow`, o un testo se nella cartella non e definito."""
        first, *rest = dotted.split(".")
        entry = scope.members.get(first) if scope else None
        entry = entry or module.names.get(first)
        if entry is None:
            return repr(module.exported) if first == "__all__" else ""
        found = self.follow(module, entry) if entry.kind == "import" else (module, entry)
        for part in rest:
            if isinstance(found, Module):
                found = repr(found.exported) if part == "__all__" else self._name(found, part, MAX_HOPS)
            elif isinstance(found, Beyond):
                found = Beyond(f"{found.text}.{part}", found.module)
            elif isinstance(found, tuple) and part in found[1].members:
                found = found[0], found[1].members[part]
            else:
                break
        return found

    def submodule(self, module: Module, name: str) -> Module | None:
        return self.modules.get(posixpath.join(module.key, name)) if module.package else None

    def module(self, origin: Module, spec: str) -> Module | None:
        """Il modulo di `from <spec> import` scritto in `origin`."""
        dots = len(spec) - len(spec.lstrip("."))
        parts = [p for p in spec[dots:].split(".") if p]
        folder = origin.key if origin.package else posixpath.dirname(origin.key)
        if dots:
            for _ in range(dots - 1):
                if not folder:
                    return None
                folder = posixpath.dirname(folder)
            return self.modules.get("/".join([*filter(None, [folder]), *parts]))
        places = ["/".join(parts)]
        if parts[0] == self.name:  # la cartella e essa stessa il pacchetto
            places.append("/".join(parts[1:]))
        while folder:
            if folder not in self.modules:  # da dentro un pacchetto un import assoluto non lo vede
                places.insert(0, "/".join([folder, *parts]))
            folder = posixpath.dirname(folder)
        return next((self.modules[p] for p in places if p in self.modules), None)

    def klass(self, module: Module, entry: Entry) -> Klass:
        if id(entry) not in self._classes:
            self._classes[id(entry)] = self._klass(module, entry)
        return self._classes[id(entry)]

    def _lineage(self, module: Module, entry: Entry) -> list[tuple[str, tuple[Module, Entry] | None]]:
        """(nome, classe letta) dalla classe alle basi. Una base ripetuta vale all'ultimo posto, come
        nell'ordine di Python per i casi semplici."""
        out: dict[object, tuple[str, tuple[Module, Entry] | None]] = {}
        stack: list = [("", (module, entry), 0)]
        steps = 0
        while stack:
            name, found, depth = stack.pop()
            steps += 1
            if steps > MAX_ANCESTORS:
                return [*out.values(), ("", None)]
            key = id(found[1]) if found else name
            out.pop(key, None)
            out[key] = (name, found)
            if found is None or depth > MAX_ANCESTORS:
                continue
            for dotted, text in reversed(found[1].bases):
                base = self.look(found[0], dotted) if dotted else None
                known = isinstance(base, tuple) and base[1].kind == "classe"
                stack.append((dotted or text, base if known else None, depth + 1))
        return list(out.values())

    def _klass(self, module: Module, entry: Entry) -> Klass:
        line = self._lineage(module, entry)
        last = [(name.rpartition(".")[2], found) for name, found in line]
        read = [found[1] for _, found in line if found]
        homes = {id(found[1]): found for _, found in line if found}
        unread = tuple(name for (name, found), (short, _) in zip(line, last)
                       if not found and short not in _PLAIN_BASES)
        members: dict[str, Entry] = {}
        out = Klass(members, {short for short, found in last[1:] if short not in _PLAIN_BASES
                              and not (found and short.startswith("_"))},
                    unread, bool(unread) or any(e.open or e.unsure or e.marks for e in read))
        for one in read:
            self._copied += len(one.members)
            if self._copied > MAX_MEMBERS:
                out.open, out.unread = True, (*unread, "")
                break
            for name, member in one.members.items():
                if name not in members:
                    members[name], out.homes[name] = member, homes[id(one)]
        if not any(short in _ENUMS for short, _ in last):  # di un'enumerazione il costruttore non si chiama
            maker = self._constructor(entry, last)
            members.pop("__init__", None)
            if maker is not None:
                members["__init__"] = maker
                out.homes["__init__"] = out.homes.get("__init__") or out.homes.get("__new__") or (module, entry)
                if maker.kind == "campi":
                    maker.kind, out.fields = "funzione", frozenset(p.name for p in maker.params)
        else:
            members.pop("__init__", None)
        return out

    @staticmethod
    def _constructor(entry: Entry, line: list[tuple[str, tuple[Module, Entry] | None]]) -> Entry | None:
        """I parametri per creare un oggetto; `None` se dipendono da una base non letta."""
        for i, (short, found) in enumerate(line):
            if found is None:
                if short in _PLAIN_BASES:
                    continue
                return None
            one = found[1]
            made = one.members.get("__init__") or one.members.get("__new__")
            if made is not None:
                return made
            if one.fields is None:
                continue
            params: dict[str, Param] = {}
            for name, base in reversed(line[i:]):
                if base is None and name not in _PLAIN_BASES:
                    return None
                for param in base[1].fields or () if base else ():
                    params[param.name] = param  # un campo ridefinito resta al suo posto
            return Entry("campi", entry.line, list(params.values()))
        return Entry("funzione", entry.line)


# --- confronto delle firme -----------------------------------------------------------------

def _compare_params(old: list[Param], new: list[Param]) -> tuple[list[str], list[str]]:
    """(differenze che rompono chi chiama o cambiano il comportamento, altre differenze)."""
    errors: list[str] = []
    notes: list[str] = []
    old_names = {p.name for p in old if p.kind not in (_STAR, _KWARGS)}
    old_pos = [p for p in old if p.kind in (_POS, _ANY)]
    new_pos = [p for p in new if p.kind in (_POS, _ANY)]
    place = {p.name: i for i, p in enumerate(new_pos)}
    named = {p.name: p for p in new if p.kind not in (_STAR, _KWARGS)}
    used = set()

    def pair(before: Param, after: Param) -> None:
        used.add(after.name)
        if not before.required and after.required:
            errors.append(f"{before.name} reso obbligatorio")
        elif not before.required and before.default != after.default:
            errors.append(f"{before.name}: valore predefinito cambiato")
        if before.annotation and after.annotation and before.annotation != after.annotation:
            notes.append(f"{before.name}: annotazione cambiata")

    for i, param in enumerate(old_pos):
        here = new_pos[i] if i < len(new_pos) else None
        found = here if param.kind == _POS else named.get(param.name)
        if found is None:
            if here is not None and here.name not in old_names:
                errors.append(f"{param.name} ora si chiama {here.name}")
                used.add(here.name)
            else:
                errors.append(f"{param.name} tolto")
            continue
        if found.kind == _KW:
            errors.append(f"{param.name} ora solo per nome")
        elif param.kind == _ANY and place[found.name] != i:
            errors.append(f"{param.name} cambiato di posto")
        elif param.kind == _ANY and found.kind == _POS:
            errors.append(f"{param.name} ora solo per posizione")
        pair(param, found)
    for param in (p for p in old if p.kind == _KW):
        found = named.get(param.name)
        if found is None:
            errors.append(f"{param.name} tolto")
            continue
        if found.kind == _POS:
            errors.append(f"{param.name} ora solo per posizione")
        pair(param, found)
    kinds = {p.kind for p in new}
    errors += [f"{p.kind}{p.name} tolto" for p in old if p.kind in (_STAR, _KWARGS) and p.kind not in kinds]
    if len(new_pos) > len(old_pos) and any(p.kind == _STAR for p in old):
        errors.append("parametro per posizione aggiunto prima di *args")
    for param in named.values():
        if param.name not in used and param.name not in old_names:
            if param.required:
                errors.append(f"{param.name} nuovo e obbligatorio")
            else:
                notes.append(f"{param.name} nuovo e facoltativo")
    return errors, notes


def _is_member(name: str, entry: Entry) -> bool:
    return not name.startswith("_") or (name.startswith("__") and name.endswith("__") and name != "__new__"
                                        and (entry.kind in _FUNCTIONS or name in _SPECIAL))


def _aliased(members: dict[str, Entry], entry: Entry) -> Entry:
    """Il membro della stessa classe dietro `__call__ = _run`."""
    for _ in range(MAX_HOPS):
        found = members.get(entry.link[1]) if entry.kind == "variabile" and entry.link else None
        if found is None:
            break
        entry = found
    return entry


def _is_standard(entry: Entry) -> bool:
    spec = entry.link[0] if entry.link else None
    return bool(spec) and not spec.startswith(".") and spec.partition(".")[0] in sys.stdlib_module_names


class _Diff:
    """Rilievi di un confronto; `sure`: il nuovo e stato letto tutto."""

    def __init__(self, sure: bool) -> None:
        self.sure = sure
        self.details = CappedDetails()
        self.compared = 0
        self.doubts = 0

    def add(self, code: str, message: str, where: str, severity: str = "error") -> None:
        self.details.add(Detail(code, severity, clip(message, 600), clip(where)))

    def doubt(self, message: str, where: str) -> None:
        self.doubts += 1
        self.add("SIGNATURE_NOT_CHECKED", message, where, "warning")

    def gone(self, what: str, where: str, may_exist: bool) -> None:
        if self.sure and not may_exist:
            self.add("API_REMOVED", f"{what} non esiste piu", where)
        else:
            self.doubt(f"{what} non si trova, ma il nuovo codice puo averlo dove non si legge", where)

    def added(self, names: list[str], where: str) -> None:
        if names:
            self.add("API_ADDED", f"Solo nel nuovo: {importrules._examples(names)}", where, "warning")


class _Signatures(_Diff):
    """Confronto di due cartelle Python."""

    def __init__(self, sure: bool, old: Package, new: Package) -> None:
        super().__init__(sure)
        self.old, self.new = old, new
        self.classes_seen = False
        self._done: set[tuple] = set()
        self._shapes: dict[tuple[int, bool], tuple[str, tuple[str, ...]]] = {}
        self._alike: dict[tuple, str] = {}  # coppia di istruzioni -> il nome che cambia, vuoto se nessuno
        self._steps = 0

    def _first(self, *mark) -> bool:
        """Una definizione raggiunta da piu nomi si giudica una volta."""
        if mark in self._done:
            return False
        self._done.add(mark)
        return True

    # -- uguaglianza delle definizioni citate

    def _shape(self, sources: list[Source], bodies: bool) -> tuple[str, tuple[str, ...]]:
        key = id(sources), bodies  # le liste stanno nelle definizioni: il loro `id` non cambia
        if key not in self._shapes:
            self._shapes[key] = _shape(sources, bodies)
        return self._shapes[key]

    def changed(self, name: str, old: tuple[Module, Entry | None, list[Source]],
                new: tuple[Module, Entry | None, list[Source]]) -> str:
        """Il nome della prima definizione diversa tra due gruppi di istruzioni e cio che citano nella
        cartella, seguito fino in fondo; vuoto se non cambia nulla. Un lato e (modulo, classe, istruzioni)."""
        stack = [(name, old, new, None)]
        above: dict[tuple, tuple | None] = {}
        while stack:
            name, old, new, parent = stack.pop()
            mark = id(old[2]), id(new[2]), id(old[1]), id(new[1])
            if mark in above or self._alike.get(mark) == "":
                continue
            above[mark] = parent
            self._steps += 1
            left, right = self._shape(old[2], True), self._shape(new[2], True)
            wrong = self._alike.get(mark) or (name if left[0] != right[0] or self._steps > MAX_CITED else "")
            for cited in () if wrong else left[1]:
                a, b = (side.cited(one[0], one[1], cited) for side, one in ((self.old, old), (self.new, new)))
                if isinstance(a, tuple) and isinstance(b, tuple):
                    stack.append((cited, (a[0], None, a[1].sources), (b[0], None, b[1].sources), mark))
                elif isinstance(a, Beyond) and a == b and a.module and b.module:
                    stack += [(cited, x, y, mark) for x, y in self._hidden(a.module, b.module)]
                elif (a.key != b.key if isinstance(a, Module) and isinstance(b, Module) else a != b):
                    wrong = cited
                    break
            if wrong:
                here: tuple | None = mark
                while here is not None:
                    self._alike[here] = wrong
                    here = above[here]
                return wrong
        self._alike.update(dict.fromkeys(above, ""))
        return ""

    @staticmethod
    def _hidden(old: Module, new: Module) -> list[tuple[tuple, tuple]]:
        """Le istruzioni che creano nomi non visibili, dei due moduli e di quelli di cui fanno `import *`."""
        sides = []
        for start in (old, new):
            seen, stack = {}, [start]
            while stack:
                module = stack.pop()
                if module.key not in seen:
                    seen[module.key] = (module, None, module.hidden)
                    stack += module.through
            sides.append(seen)
        none = (old, None, _NOTHING)
        return [(sides[0].get(key, none), sides[1].get(key, none)) for key in {**sides[0], **sides[1]}]

    def _same_hidden(self, old: Module, new: Module) -> bool:
        return not (old.lost or new.lost
                    or any(self.changed("modulo", *pair) for pair in self._hidden(old, new)))

    def _same_branches(self, old: Entry, new: Entry) -> bool:
        """Definizioni in piu rami: uguali, senza guardare il corpo delle funzioni."""
        return self._shape(old.sources, False)[0] == self._shape(new.sources, False)[0]

    # -- confronto

    def modules(self, old: Module, new: Module) -> None:
        if not self._first(old.label, new.label):
            return
        offered = set(new.public())
        for name in old.public():
            entry, found = old.names.get(name), new.names.get(name)
            where = f"{old.label}:{entry.line if entry else 1}"
            if entry is None:
                sub = self.old.submodule(old, name)
                if sub is None:
                    if not old.open and (found is not None or name not in offered
                                         or self.new.submodule(new, name)):
                        self.doubt(f"{clip(name)} e in __all__ ma non si trova", where)
                elif found is None and self.new.submodule(new, name) is None:
                    self.gone(clip(name), where, new.open)
            elif found is not None:
                self.entry(clip(name), (old, entry), (new, found), where)
                if None not in (old.exported, new.exported) and name not in offered and not new.open:
                    self.add("API_REMOVED", f"{clip(name)} non e piu in __all__, ma e ancora definito", where,
                             "warning")
            elif entry.kind == "variabile" and old.exported is None:
                self.add("API_REMOVED", f"La variabile {clip(name)} non esiste piu", where, "warning")
            elif not (entry.kind == "import" and isinstance(self.old.follow(old, entry), Module)
                      and self.new.submodule(new, name)):
                self.gone(clip(name), where, new.open)
        if (old.open or new.replaced) and not self._same_hidden(old, new):
            self.doubt("Il modulo ha nomi pubblici che non si leggono (import *, __getattr__, "
                       "__all__ calcolato o nomi creati a esecuzione), e non sono uguali dalle due parti", old.label)
        self.added(self.fresh(new, old.names), new.label)

    @staticmethod
    def fresh(module: Module, known=()) -> list[str]:
        return [n for n in module.public() if n not in known and n in module.names
                and module.names[n].kind not in ("variabile", "import")]

    def entry(self, name: str, old: tuple[Module, Entry], new: tuple[Module, Entry], where: str) -> None:
        links = old[1], new[1]
        old, new = self.old.follow(*old), self.new.follow(*new)
        if self.old.is_cut(links[0]) or self.new.is_cut(links[1]):
            self.doubt(f"{name}: superato il limite di {MAX_HOPS} import in fila, firma non confrontata", where)
            return
        if not all(isinstance(side, (tuple, Module)) for side in (old, new)):
            same = isinstance(old, Beyond) and old == new and (
                not any(link.unsure for link in links) or self._same_branches(*links))
            if not same or old.module and new.module and not self._same_hidden(old.module, new.module):
                self.doubt(f"{name}: la definizione importata non e nella cartella, firma non confrontata", where)
            return
        if isinstance(old, Module) or isinstance(new, Module):
            if isinstance(old, Module) and isinstance(new, Module):
                if _is_private(old.key):  # gli altri moduli si confrontano comunque
                    self.modules(old, new)
            else:
                self.doubt(f"{name}: e un modulo solo da una parte", where)
            return
        if old[1] is not links[0]:
            where = f"{old[0].label}:{old[1].line}"
        if self._first(id(old[1]), id(new[1])):
            self.definition(name, old, new, where)

    def definition(self, name: str, origin: tuple[Module, Entry], target: tuple[Module, Entry],
                   where: str, scopes: tuple[Entry | None, Entry | None] = (None, None)) -> None:
        old, new = origin[1], target[1]
        plain = [e.kind in ("variabile", "import") for e in (old, new)]
        if (old.unsure or new.unsure) and not self._same_branches(old, new) or any(plain) and not all(plain):
            self.doubt(f"{name}: firma non confrontata (definizioni diverse, riassegnata o calcolata)", where)
            return
        if all(plain):
            if old.value != new.value:
                if old.literal and new.literal:
                    self.add("API_SIGNATURE_CHANGED", f"{name}: valore cambiato", where, "warning")
                else:
                    self.doubt(f"{name}: assegnata con un'espressione diversa, che non si valuta", where)
            else:
                self.behind(name, origin, target, where, scopes)
            return
        self.compared += 1
        if old.kind != new.kind:
            self.add("API_SIGNATURE_CHANGED", f"{name}: da {old.kind} a {new.kind}", where)
            return
        if old.marks != new.marks:
            self.doubt(f"{name}: decoratori o opzioni diversi, il loro effetto non si conosce", where)
        else:
            self.behind(name, origin, target, where, scopes)
        if old.kind == "classe":
            self.classes(name, origin, target, where)
            return
        errors, notes = _compare_params(old.params, new.params)
        if old.writable and not new.writable:
            errors.append("non si puo piu assegnare")
        if old.returns and new.returns and old.returns != new.returns:
            notes.append("tipo di ritorno cambiato")
        if errors:
            self.add("API_SIGNATURE_CHANGED", f"{name}: {importrules._examples(errors)}", where)
        elif notes:
            self.add("API_SIGNATURE_CHANGED", f"{name}: {importrules._examples(notes)}", where, "warning")

    def behind(self, name: str, origin: tuple[Module, Entry], target: tuple[Module, Entry], where: str,
               scopes: tuple[Entry | None, Entry | None]) -> None:
        """Un'espressione uguale vale solo se e uguale anche cio che cita nella cartella."""
        sides = [(module, scope, entry.cited) for (module, entry), scope in zip((origin, target), scopes)]
        if self._shape(sides[0][2], True)[0] != self._shape(sides[1][2], True)[0]:
            return  # l'espressione stessa e cambiata: gia detto, o non conta
        if cited := self.changed("una definizione", *sides):
            self.doubt(f"{name}: {clip(cited)}, da cui dipende (decoratore, valore predefinito o espressione), e "
                       "cambiato: firma non confrontata", where)

    def classes(self, name: str, origin: tuple[Module, Entry], target: tuple[Module, Entry],
                where: str) -> None:
        self.classes_seen = True
        old, new = self.old.klass(*origin), self.new.klass(*target)
        lost = sorted(old.ancestors - new.ancestors)
        if set(new.unread) - set(old.unread) - set(dir(builtins)) and lost:
            self.doubt(f"{name}: basi diverse, quelle nuove non si leggono", where)
        elif lost:
            self.add("API_SIGNATURE_CHANGED", f"{name}: non eredita piu da {importrules._examples(lost)}", where)
        elif old.unread != new.unread:
            self.doubt(f"{name}: basi non lette diverse", where)
        base = where.rpartition(":")[0]
        for member, entry in old.members.items():
            if not _is_member(member, entry):
                continue
            found = new.members.get(member)
            place = f"{base}:{entry.line}"
            if found is not None:
                homes = old.homes[member], new.homes[member]
                entry, found = _aliased(old.members, entry), _aliased(new.members, found)
                sides = (homes[0][0], entry), (homes[1][0], found)
                scopes = homes[0][1], homes[1][1]
                skip = (member in old.fields and member in new.fields and entry.kind == found.kind == "variabile")
                if not self._first(id(entry), id(found)):
                    continue
                if skip:
                    self.behind(f"{name}.{clip(member)}", *sides, place, scopes)
                else:
                    self.definition(f"{name}.{clip(member)}", *sides, place, scopes)
            elif self._first(id(entry), None):
                self.gone(f"{name}.{clip(member)}", place, new.open)
        if "__init__" in new.members and "__init__" not in old.members:
            self.doubt(f"{name}: prima il costruttore veniva da una base non letta", where)
        abstract = [m for m, e in new.members.items()
                    if e.abstract and not (m in old.members and old.members[m].abstract)]
        if abstract:
            self.add("API_SIGNATURE_CHANGED", f"{name}: metodi ora astratti, chi crea o estende la classe si "
                     f"rompe: {importrules._examples(abstract)}", where)
        unknown = [set(k.unread) - set(dir(builtins)) or e.marks for k, e in ((old, origin[1]), (new, target[1]))]
        if any(unknown) and old.variables() != new.variables():
            self.doubt(f"{name}: attributi diversi in una classe con basi o decoratori non letti, che possono "
                       "farne parametri", where)
        fresh = [m for m, e in new.members.items() if m not in old.members and m != "__init__" and _is_member(m, e)]
        self.added([f"{name}.{m}" for m in fresh if new.members[m].kind != "variabile"
                    and self._first(id(new.members[m]), "nuovo")], where)


def _key(label: str, name: str) -> str:
    """Il modulo come lo importa chi lo usa: `a/__init__.py` e `a.py` sono lo stesso."""
    if name == label:
        return ""
    stem = (name[len(label) + 1:] if label else name)[:-3]
    return posixpath.dirname(stem) if posixpath.basename(stem) == "__init__" else stem


def _is_private(key: str) -> bool:
    return any(part.startswith("_") for part in key.split("/"))


def _load(root: Path, label: str) -> tuple[portorder.Scope, Package]:
    unseen: list[Detail] = []
    found = repoindex.walk(root, [label], unseen)
    entries = {name: {"language": repoindex.LANGUAGES[posixpath.splitext(name)[1].lower()]} for name in found}
    here = portorder.scope(root, label, entries, unseen, PYTHON)
    modules = []
    for name in sorted(here.files):
        try:
            modules.append(read_module(found[name], name))
        except ValueError as exc:
            here.unread.append(name)
            here.details.append(Detail("FILE_SKIPPED", "warning", str(exc), clip(name)))
    return here, Package(label, modules)


def _python(root: Path, old_label: str, new_label: str) -> tuple[str, dict, list[Detail]]:
    old, before = _load(root, old_label)
    new, after = _load(root, new_label)
    diff = _Signatures(new.complete, before, after)
    for here in (old, new):
        diff.details.extend(here.details)
        if not here.files:
            diff.add("NO_FILES", "Nessun file Python nella cartella", here.label or ".", "warning")
    ready = bool(before.modules and after.modules)
    if ready:
        for key, module in before.modules.items():
            names = module.public()
            if _is_private(key):
                continue
            if key in after.modules:
                diff.modules(module, after.modules[key])
            elif names:
                diff.gone(f"Il modulo, con {len(names)} nomi pubblici ({importrules._examples(names)}),",
                          module.label, False)
        for key, module in after.modules.items():
            if key not in before.modules and not _is_private(key):
                diff.added(diff.fresh(module), module.label)
        if not diff.compared:
            diff.add("NO_SYMBOLS", "Nessuna funzione o classe pubblica confrontata", old_label or ".", "warning")
        if diff.classes_seen:
            diff.add("SIGNATURE_NOT_CHECKED", "Gli attributi di istanza (self.x assegnato nei metodi) non si "
                     "leggono: controllali a mano", old_label or ".", "info")
    complete = ready and old.complete and new.complete and not diff.doubts and diff.compared
    extra = {"engine": "python", "compared": diff.compared, "not_checked": diff.doubts,
             "unread": sorted({*old.unread, *new.unread})}
    if extra["unread"]:
        extra["hint"] = HINT
    return _status(diff.details, bool(complete)), extra, diff.details.result()


def _status(details: CappedDetails, complete: bool) -> str:
    return "fail" if details.error_total else "pass" if complete else "not_run"


# --- OpenAPI -------------------------------------------------------------------------------

_REMOVED = ("PATH_REMOVED", "OPERATION_REMOVED")
_ADDITIONS = (*_REMOVED, "RESPONSE_REMOVED", "RESPONSE_MEDIA_REMOVED", "RESPONSE_PROPERTY_REMOVED")
# chiavi che descrivono soltanto: una differenza non cambia il contratto
_DESCRIPTIVE = frozenset({"title", "description", "summary", "example", "examples", "externalDocs",
                          "deprecated", "$comment", "tags", "operationId"})
# chiavi di uno schema giudicate da `openapi.breaking_internal` o da `_Contracts`; ogni altra: uguaglianza
_JUDGED = frozenset({"type", "nullable", "properties", "required", "items", "allOf", "enum"})
_NAMED = frozenset({"properties", "patternProperties", "$defs", "definitions", "dependentSchemas", "headers",
                    "content", "responses", "callbacks", "variables", "encoding", "links", "securitySchemes",
                    "webhooks", "schemas", "parameters", "requestBodies", "pathItems", "paths"})  # nome -> valore
# valori, non schemi: si confrontano per intero
_VALUES = frozenset({"default", "const", "enum", "mapping", "dependentRequired", "scopes", "security"})
_UNORDERED = frozenset({"required", "enum", "type"})
_RESPONSE = re.compile(r"^(la risposta |)(2\d\d)\b")   # come comincia un rilievo su una risposta
_NO_SERVERS = [{"url": "/"}]
_ABSENT = {"nullable": False, "required": False, "readOnly": False, "writeOnly": False, "uniqueItems": False,
           "exclusiveMinimum": False, "exclusiveMaximum": False, "additionalProperties": True,
           "allowReserved": False, "allowEmptyValue": False}  # scritte cosi valgono come assenti


def _unresolved(doc: dict) -> int:
    return sum(not isinstance(ref, str) or not openapi._lookup(doc, ref)[0]
               for ref, _, _ in openapi._walk_refs(doc, strict=True))


def _is_absent(key: str, value: object) -> bool:
    return (key in _DESCRIPTIVE or key.startswith("x-") or key in _ABSENT and value is _ABSENT[key]
            or key == "additionalProperties" and value == {})


def _keys(node: dict) -> dict[str, object]:
    return {str(k): v for k, v in node.items() if not _is_absent(str(k), v)}


class _Contracts(_Diff):
    """Cio che `breaking_internal` non dice di due contratti."""

    def __init__(self, old: dict, new: dict, errors: frozenset[str]) -> None:
        super().__init__(True)
        self.old, self.new = old, new
        self.errors = errors        # le risposte di errore che `breaking_internal` giudica
        self.budget = {"steps": 0}
        self._flat: tuple[dict, dict] = ({}, {})
        self._equal: dict[tuple, bool] = {}   # coppie di nodi gia giudicate
        self._pairs: set[tuple] = set()
        self._told: set[tuple] = set()

    # -- uguaglianza

    def same(self, key: str, old: object, new: object) -> bool:
        """I valori di `key` sono uguali, seguendo i `$ref` e senza guardare cio che descrive soltanto. Se
        `key` contiene una mappa nome -> valore, i nomi contano tutti."""
        first = (id(old), id(new), key in _VALUES, key in _NAMED)
        if first not in self._equal:
            self._equal[first] = self._same(old, new, *first[2:])
        return self._equal[first]

    def _same(self, old: object, new: object, raw: bool, named: bool) -> bool:
        stack = [(old, new, raw, named, None)]
        above: dict[tuple, tuple | None] = {}   # coppia -> quella che la contiene

        def differ(mark: tuple | None) -> bool:
            while mark is not None:
                self._equal[mark] = False
                mark = above[mark]
            return False

        while stack:
            a, b, raw, named, parent = stack.pop()
            openapi._charge(self.budget)
            if not raw and not named:
                a, b = openapi.resolve(self.old, a), openapi.resolve(self.new, b)
            if isinstance(a, dict) and isinstance(b, dict):
                mark = (id(a), id(b), raw, named)
                if self._equal.get(mark) is False:
                    return differ(parent)
                if mark in above or mark in self._equal:
                    continue
                above[mark] = parent
                left, right = ({str(k): v for k, v in n.items()} if raw or named else _keys(n) for n in (a, b))
                if left.keys() != right.keys():
                    return differ(mark)
                openapi._charge(self.budget, len(left))
                for key, value in left.items():
                    other = right[key]
                    if not raw and not named and key in _UNORDERED and isinstance(value, list) \
                            and isinstance(other, list):
                        value, other = sorted(value, key=repr), sorted(other, key=repr)
                    stack.append((value, other, raw or not named and key in _VALUES,
                                  not raw and not named and key in _NAMED, mark))
            elif isinstance(a, list) and isinstance(b, list):
                if len(a) != len(b):
                    return differ(parent)
                stack += [(x, y, raw, False, parent) for x, y in zip(a, b)]
            elif type(a) is not type(b) or a != b:
                return differ(parent)
        self._equal.update(dict.fromkeys(above, True))
        return True

    def differ(self, what: str, key: str, old: object, new: object, where: str) -> None:
        """Una parte che non si giudica: uguale va bene, diversa e un dubbio, detto una volta."""
        mark = (what, id(old), id(new))
        if mark in self._told or self.same(key, old, new):
            return
        if old is not None and new is not None:  # oggetti del documento: il loro `id` non cambia
            self._told.add(mark)
        self.doubt(f"{what}: diverso, e lo script non sa dire se rompe chi chiama", where)

    # -- schemi

    def _others(self, doc: dict, raw: object) -> dict[str, list]:
        """Chiavi non giudicate di uno schema con i membri di `allOf`, e i loro valori."""
        out: dict[str, list] = {}
        stack, seen = [raw], set()
        while stack:
            raw = stack.pop()
            node = openapi.resolve(doc, raw)
            if raw is not node and isinstance(raw, dict):  # chiavi accanto a un `$ref`
                for key, value in _keys(raw).items():
                    if key != "$ref":
                        out.setdefault(f"{key} accanto a $ref", []).append(value)
            if not isinstance(node, dict) or id(node) in seen:
                continue
            seen.add(id(node))
            openapi._charge(self.budget)
            for key, value in _keys(node).items():
                scalar = key == "enum" and isinstance(value, list) and not any(
                    isinstance(v, (dict, list)) for v in value)
                if key not in _JUDGED or key == "nullable" and "type" not in node or key == "enum" and not scalar:
                    out.setdefault(key, []).append(value)
            if isinstance(node.get("allOf"), list):
                stack.extend(node["allOf"])
        return out

    def schema(self, old_raw: object, new_raw: object, request: bool, where: str) -> None:
        """Le differenze di due schemi, e di quelli che contengono, che `breaking_internal` tace."""
        stack = [(old_raw, new_raw, "")]
        while stack:
            old_raw, new_raw, path = stack.pop()
            old, new = openapi.resolve(self.old, old_raw), openapi.resolve(self.new, new_raw)
            here = path or "(radice)"
            if not isinstance(old, dict) or not isinstance(new, dict):
                if old is not new:
                    self.doubt(f"{here}: schema presente o diverso solo da una parte", where)
                continue
            beside = [raw if isinstance(raw, dict) and _keys(raw).keys() - {"$ref"} else node
                      for raw, node in ((old_raw, old), (new_raw, new))]
            mark = (id(beside[0]), id(beside[1]), request)
            if mark in self._pairs:
                continue
            self._pairs.add(mark)
            openapi._charge(self.budget)
            before = openapi._flatten(self.old, old, self.budget, self._flat[0])
            after = openapi._flatten(self.new, new, self.budget, self._flat[1])
            self._judge(before, after, request, path, where)
            left, right = self._others(self.old, old_raw), self._others(self.new, new_raw)
            changed = [k for k in sorted(left.keys() | right.keys()) if not self._matches(k, left.get(k), right.get(k))]
            if changed:
                self.doubt(f"{here}: {importrules._examples(changed)} diverso, e lo script non sa dire se rompe "
                           "chi chiama", where)
            for name, values in before[1].items():
                inner = clip(f"{path}.{clip(name, 60)}" if path else clip(name, 60))
                openapi._charge(self.budget, len(values) * len(after[1].get(name, ())))
                stack += [(a, b, inner) for a in values for b in after[1].get(name, ())]
            openapi._charge(self.budget, len(before[3]) * len(after[3]))
            stack += [(a, b, clip(f"{path}[]")) for a in before[3] for b in after[3]]

    def _matches(self, key: str, old: list | None, new: list | None) -> bool:
        if old is None or new is None or len(old) != len(new):
            return False
        return all(self.same(key.partition(" ")[0], a, b) for a, b in zip(old, new))

    def _judge(self, before: tuple, after: tuple, request: bool, path: str, where: str) -> None:
        here = path or "(radice)"
        inner = f"{path}." if path else ""
        types, props, required, items, enum = before
        new_types, new_props, new_required, new_items, new_enum = after
        if request:
            for name in (n for n in props if n not in new_props):
                self.add("API_SIGNATURE_CHANGED", f"la richiesta non ha piu il campo {inner}{clip(name)}", where)
        else:
            for name in sorted(required - new_required):
                if name in new_props:
                    self.add("API_SIGNATURE_CHANGED", f"{inner}{clip(name)} puo mancare nella risposta", where)
        # un vincolo che compare nella richiesta, o sparisce dalla risposta, restringe chi chiama
        wide, narrow = (before, after) if request else (after, before)
        if not wide[0] and narrow[0] and not (wide[1] and narrow[0] == ("object",)
                                              or wide[3] and narrow[0] == ("array",)):
            self.doubt(f"{here}: type presente solo da una parte", where)
        if bool(items) != bool(new_items):
            self.doubt(f"{here}: items presente solo da una parte", where)
        if request and enum is None and new_enum is not None:
            self.doubt(f"{here}: enum nuovo, i valori ammessi sono meno", where)
        elif not request and enum is not None and (new_enum is None or new_enum.keys() - enum.keys()):
            self.doubt(f"{here}: la risposta puo avere valori nuovi in enum", where)

    # -- operazioni

    def check(self) -> None:
        self.servers(self.old.get("servers"), self.new.get("servers"), "servers")
        for key in ("security", "webhooks", "jsonSchemaDialect"):
            self.differ(key, key, self.old.get(key) or None, self.new.get(key) or None, key)
        parts = [openapi.resolve(doc, doc.get("components")) or {} for doc in (self.old, self.new)]
        self.differ("securitySchemes", "securitySchemes", *(p.get("securitySchemes") for p in parts), "components")
        ops = {(m, openapi._normalized(str(p))): (str(p), item, op)
               for m, p, item, op in openapi._iter_operations(self.new)}
        for method, path, item, op in openapi._iter_operations(self.old):
            match = ops.get((method, openapi._normalized(str(path))))
            if match is not None:
                self.compared += 1
                self.operation((str(path), item, op), match, f"{method} {clip(path)}")

    def servers(self, old: object, new: object, where: str) -> None:
        old, new = old or _NO_SERVERS, new or _NO_SERVERS
        lists = [{str(s.get("url")): s for s in v if isinstance(s, dict)} if isinstance(v, list) else {}
                 for v in (old, new)]
        lost = [url for url in lists[0] if url not in lists[1]]
        if lost:
            self.add("API_SIGNATURE_CHANGED", f"servers: {redact(importrules._examples(lost))} non c'e piu", where)
        for url in lists[0].keys() & lists[1].keys():
            self.differ("servers", "", lists[0][url], lists[1][url], where)

    def operation(self, old: tuple[str, dict, dict], new: tuple[str, dict, dict], where: str) -> None:
        own = [op.get("servers") or item.get("servers") for _, item, op in (old, new)]
        if any(own):
            self.servers(own[0] or self.old.get("servers"), own[1] or self.new.get("servers"), where)
        if "security" in old[2] or "security" in new[2]:
            self.differ("security", "security", *(op.get("security", doc.get("security")) or None
                                      for op, doc in ((old[2], self.old), (new[2], self.new))), where)
        known = {"servers", "security", "parameters", "requestBody", "responses"}
        for key in sorted((_keys(old[2]).keys() | _keys(new[2]).keys()) - known):
            self.differ(clip(key), key, old[2].get(key), new[2].get(key), where)
        self.parameters(openapi._params(self.old, old[1], old[2], old[0]),
                        openapi._params(self.new, new[1], new[2], new[0]), where)
        bodies = [openapi.resolve(doc, op.get("requestBody")) for doc, op in ((self.old, old[2]), (self.new, new[2]))]
        self.media(*bodies, True, "", where)
        self.responses(*(openapi.resolve(doc, op.get("responses")) for doc, op in ((self.old, old[2]),
                                                                                  (self.new, new[2]))), where)

    def parameters(self, old: dict, new: dict, where: str) -> None:
        for key in old.keys() - new.keys():
            self.add("API_SIGNATURE_CHANGED", f"il parametro {clip(old[key]['name'])} ({key[1]}) non c'e piu", where)
        for key, param in new.items():
            name = clip(param["name"])
            if key not in old:
                if param.get("required") is not True:
                    self.add("API_ADDED", f"Solo nel nuovo: parametro {name} ({key[1]})", where, "warning")
                continue
            sides = [self._style(p, key[1]) for p in (old[key], param)]
            for name_ in sorted(sides[0].keys() | sides[1].keys()):
                self.differ(f"parametro {name}, {clip(name_)}", name_, sides[0].get(name_), sides[1].get(name_),
                            where)
            if "schema" in old[key] or "schema" in param:
                self.schema(old[key].get("schema"), param.get("schema"), True, f"{where}, parametro {name}")

    @staticmethod
    def _style(param: dict, place: str) -> dict[str, object]:
        """Cio che di un parametro non si giudica, con i valori predefiniti di OpenAPI scritti."""
        out = {k: v for k, v in _keys(param).items() if k not in ("name", "in", "required", "schema")}
        if "content" not in out:
            style = out.setdefault("style", "form" if place in ("query", "cookie") else "simple")
            out.setdefault("explode", style == "form")
        return out

    def media(self, old: object, new: object, request: bool, prefix: str, where: str) -> None:
        """Gli schemi del corpo, per ogni tipo che `breaking_internal` ha abbinato."""
        contents = []
        for doc, node in ((self.old, old), (self.new, new)):
            content = openapi.resolve(doc, node.get("content")) if isinstance(node, dict) else None
            contents.append({str(k): openapi.resolve(doc, v) for k, v in content.items()}
                            if isinstance(content, dict) else {})
        find = openapi._MediaTypes(contents[1], request).find
        for name, before in contents[0].items():
            after = find(name)
            if not isinstance(before, dict) or not isinstance(after, dict):
                continue
            place = f"{where}, {prefix}{clip(name)}"
            self.differ("encoding", "encoding", before.get("encoding"), after.get("encoding"), place)
            if "schema" in before or "schema" in after:
                self.schema(before.get("schema"), after.get("schema"), request, place)

    def responses(self, old: object, new: object, where: str) -> None:
        codes = [{str(c).upper(): r for c, r in v.items() if not str(c).startswith("x-")}
                 if isinstance(v, dict) else {} for v in (old, new)]
        for code in sorted(codes[0].keys() | codes[1].keys()):
            before, after = codes[0].get(code), codes[1].get(code)
            if code not in codes[0] or code not in codes[1]:
                if openapi._SUCCESS.match(code):
                    pass  # lo dice `breaking_internal`
                elif code in codes[1]:
                    self.add("API_ADDED", f"Solo nel nuovo: risposta {clip(code)}", where, "warning")
                else:
                    self.doubt(f"risposta {clip(code)}: non c'e piu", where)
                continue
            if not openapi._SUCCESS.match(code) and code not in self.errors:
                self.differ(f"risposta {clip(code)}", "", before, after, where)
                continue
            before, after = openapi.resolve(self.old, before), openapi.resolve(self.new, after)
            if not isinstance(before, dict) or not isinstance(after, dict):
                continue
            for key in sorted((_keys(before).keys() | _keys(after).keys()) - {"content", "headers"}):
                self.differ(f"risposta {clip(code)}, {clip(key)}", key, before.get(key) or None,
                            after.get(key) or None, where)
            self.headers(before.get("headers"), after.get("headers"), f"risposta {clip(code)}, header", where)
            self.media(before, after, False, f"risposta {clip(code)} ", where)

    def headers(self, old: object, new: object, what: str, where: str) -> None:
        old, new = ({str(k).lower(): v for k, v in side.items()} if isinstance(side, dict) else {}
                    for side in (old, new))
        for name, value in old.items():
            self.differ(f"{what} {clip(name)}", "", value, new.get(name), where)
        fresh = sorted(new.keys() - old.keys())
        if fresh:
            self.add("API_ADDED", f"Solo nel nuovo: {what} {importrules._examples(fresh)}", where, "warning")


def _judged_errors(old: dict, new: dict) -> tuple[dict, dict, dict[str, str]]:
    """I due contratti con le risposte di errore presenti in entrambi scritte come risposte 2xx, che
    `breaking_internal` giudica, e il codice vero di ognuna. Gli schemi restano gli stessi oggetti."""
    sides = []
    for doc in (old, new):
        found: dict[tuple[str, str], dict[str, object]] = {}
        for method, path, _, op in openapi._iter_operations(doc):
            answers = openapi.resolve(doc, op.get("responses"))
            if isinstance(answers, dict):
                found.setdefault((method, openapi._normalized(str(path))),
                                 {str(c).upper(): c for c in answers if not str(c).startswith("x-")})
        sides.append(found)
    shared = {key: codes.keys() & sides[1][key].keys() for key, codes in sides[0].items() if key in sides[1]}
    used = {code for side in sides for codes in side.values() for code in codes}
    free = (code for code in map(str, range(299, 199, -1)) if code not in used)
    names = dict(zip(sorted({c for codes in shared.values() for c in codes if not openapi._SUCCESS.match(c)}), free))
    out = []
    for doc in (old, new):
        paths: dict[object, dict] = {}
        for method, path, item, op in openapi._iter_operations(doc):
            here = paths.setdefault(path, dict(item))
            answers = openapi.resolve(doc, op.get("responses"))
            if isinstance(answers, dict):
                common = shared.get((method, openapi._normalized(str(path))), ())
                here[method.lower()] = {**op, "responses": {
                    names[str(c).upper()] if str(c).upper() in common and str(c).upper() in names else c: answer
                    for c, answer in answers.items()}}
        out.append({**doc, "paths": {**(doc["paths"] if paths else {}), **paths}} if paths else doc)
    return out[0], out[1], {slot: code for code, slot in names.items()}


def _contracts(root: Path, old_arg: str, new_arg: str) -> tuple[str, dict, list[Detail]]:
    old, new = openapi.load(root, old_arg), openapi.load(root, new_arg)
    left, right, errors = _judged_errors(old, new)
    diff = _Contracts(old, new, frozenset(errors.values()))
    complete = True
    for doc, arg in ((old, old_arg), (new, new_arg)):
        count = _unresolved(doc)
        if count:
            complete = False
            diff.add("EXTERNAL_REF_PRESENT", f"{count} $ref non locali o non risolti: il loro contenuto non e "
                     "confrontato", arg, "warning")
        if not openapi.operations(doc):
            complete = False
            diff.add("NO_OPERATIONS", "Il contratto non ha operazioni", arg, "warning")

    def text(change: dict) -> str:
        return redact(_RESPONSE.sub(lambda m: m[1] + errors.get(m[2], m[2]), change["detail"]))

    changes, total = openapi.breaking_internal(left, right)
    for change in changes:
        code = "API_REMOVED" if change["rule"] in _REMOVED else "API_SIGNATURE_CHANGED"
        diff.add(code, text(change), f"{change['method']} {change['path']}".strip())
    if total > len(changes):
        diff.add("API_SIGNATURE_CHANGED", f"Altre {total - len(changes)} differenze omesse", old_arg)
    diff.check()
    for change in openapi.breaking_internal(right, left)[0]:
        if change["rule"] in _ADDITIONS:
            diff.add("API_ADDED", f"Letto dal nuovo al vecchio: {text(change)}",
                     f"{change['method']} {change['path']}".strip(), "warning")
    extra = {"engine": "openapi", "compared": diff.compared, "not_checked": diff.doubts, "unread": []}
    complete = complete and not diff.doubts and diff.compared > 0
    return _status(diff.details, complete), extra, diff.details.result()


def check(root: Path, old: str, new: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi). Due cartelle o due file `.py`: firme; due altri file: contratti."""
    labels = [portorder.locate(root, arg, option, "any") for arg, option in ((old, "--old"), (new, "--new"))]
    code = [not (root / label).is_file() or label.lower().endswith(".py") for label in labels]
    if code[0] != code[1]:
        raise AvtError("ARGS_INVALID", "--old e --new devono essere due cartelle, o due contratti OpenAPI")
    if labels[0] == labels[1]:
        raise AvtError("ARGS_INVALID", "--old e --new sono lo stesso percorso")
    return _python(root, *labels) if code[0] else _contracts(root, *labels)
