"""Test dichiarati che girano davvero, per `authz` e `apitests`.

`testsrc` dice quali test ci sono; qui restano solo quelli che si riconoscono per intero: il file che
l'esecutore raccoglie, la dichiarazione e tutto cio che la contiene hanno una forma nota, senza salti
ne fallimenti attesi. Qualunque altra forma scarta il test, che finisce nel conto di `read`; un salto
con una condizione vale come un salto. In Python e JavaScript la regola vale per ogni elemento; negli
altri linguaggi si riconosce l'annotazione del test e si scarta cio che lo puo saltare. Ogni passaggio
e lineare nella dimensione del file."""

import ast
import re
import warnings
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator
from pathlib import PurePosixPath

from avt import testsrc
from avt.testsrc import SourceTest

Spans = list[tuple[int, int]]


def read(text: str, name: str) -> tuple[list[SourceTest] | None, int]:
    """(test con un ID che girano, test con un ID che non contano); `None` come `testsrc.read`. Di
    `name` contano il nome del file e, se ci sono, le cartelle (`__tests__`)."""
    tests = testsrc.read(text, name)
    if tests is None:
        return None, 0
    named = sum(bool(t.ids) for t in tests)
    if not named:
        return [], 0
    suffix = PurePosixPath(name).suffix.lower()
    lines = None  # righe dei test riconosciuti; `None`: tutti quelli rimasti
    if suffix == ".py":
        lines, nested = _python(text, name)
        text = _anonymous(text, nested)
    elif suffix in testsrc.JS:
        spans, lines = _javascript(text, name)
        text = _blank(text, spans)
    else:
        text = _blank(text, _declared(text, name))
    live = [t for t in testsrc.read(text, name) or [] if t.ids and not t.expected_failure
            and (lines is None or t.line in lines)]
    return live, max(0, named - len(live))


def _blank(text: str, spans: Spans) -> str:
    """`text` con gli intervalli in bianco: restano le righe e un `;`, che stacca i commenti sopra."""
    out, pos = [], 0
    for start, end in sorted(spans):
        end = min(end + 1, len(text))
        if end <= pos:
            continue
        start = max(start, pos)
        out += [text[pos:start], ";", re.sub(r"[^\n]", " ", text[start + 1:end])]
        if text[start:start + 1] == "\n":
            out[-2] = "\n"
        pos = end
    return "".join([*out, text[pos:]])


def _anonymous(text: str, ranges: Spans) -> str:
    """`text` senza gli ID citati nelle righe di `ranges`: sono di test che nessuno raccoglie, non
    di quello che li contiene."""
    if not ranges:
        return text
    lines = text.split("\n")
    done = 0
    for first, last in sorted(ranges):
        for index in range(max(first - 1, done), min(last, len(lines))):
            lines[index] = testsrc._NAME_REF.sub("ID", testsrc._REF.sub("ID", lines[index]))
        done = max(done, last)
    return "\n".join(lines)


# ---------------------------------------------------------------- Python

_PY_FILE = re.compile(r"test.*\.py|.*_test\.py", re.I)
_SKIPS = {"skip", "skipif", "skipIf", "skipUnless", "xfail", "expectedFailure"}
_CALLS = {"skip", "xfail", "importorskip"}
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# decoratori, oltre a `pytest.mark`, che lasciano girare il test; un altro potrebbe saltarlo
_DECORATORS = testsrc._PY_MARKS | {
    "patch", "object", "dict", "multiple", "mock", "Mocker", "override_settings", "modify_settings",
    "given", "settings", "example", "freeze_time", "travel", "expand", "parameterized", "ddt", "data",
    "unpack", "activate", "use_cassette", "staticmethod", "classmethod", "gen_test"}
_MAX_BASES = 50  # classi base seguite nel file
_MOTO = re.compile(r"mock_\w+")


def _name(node: ast.AST) -> str | None:
    return getattr(node, "attr", None) or getattr(node, "id", None)


def _mentions(nodes: Iterable[ast.AST], names: set[str]) -> bool:
    return any(_name(n) in names for node in nodes for n in ast.walk(node))


def _shallow(body: list[ast.stmt]) -> Iterator[ast.AST]:
    """I nodi di `body` senza entrare in funzioni e classi, che si danno ma non si aprono."""
    stack: list[ast.AST] = list(reversed(body))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (*_FUNCTIONS, ast.ClassDef, ast.Lambda)):
            stack += reversed(list(ast.iter_child_nodes(node)))


def _always(test: ast.expr) -> bool:
    """`sys.version_info >= (3, n)` con una versione che ogni progetto supera."""
    if not (isinstance(test, ast.Compare) and _name(test.left) == "version_info"
            and len(test.ops) == 1 and isinstance(test.ops[0], (ast.Gt, ast.GtE))
            and isinstance(test.comparators[0], ast.Tuple)):
        return False
    version = [getattr(e, "value", None) for e in test.comparators[0].elts]
    return all(type(v) is int for v in version) and version <= [3, 10]


def _direct(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Le istruzioni che si eseguono sempre: `body`, il corpo dei `try` e i controlli di versione."""
    stack = list(reversed(body))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Try):
            stack += reversed([*node.body, *node.orelse, *node.finalbody])
        elif isinstance(node, ast.If):
            stack += reversed(node.body) if _always(node.test) else ()
        else:
            yield node


class _Python:
    def __init__(self, tree: ast.Module) -> None:
        self.live: set[int] = set()  # righe delle funzioni di test che girano
        self.nested: Spans = []  # righe di funzioni di test dentro altre funzioni
        self.modules, self.direct = {"pytest", "unittest"}, set()
        self.roots, self.aliases = {"mark"}, set()  # `mark` importato; `lento = pytest.mark.slow`
        self.values: dict[str, ast.expr | None] = {}  # costanti del modulo; `None` se riassegnate
        self.off: set[str] = set()  # classi saltate: chi ne deriva e saltato
        functions, self.classes = self._collect(tree)
        self.skippers = self._skipping(functions)  # funzioni e fixture che possono saltare
        for name, value in self.values.items():
            if value is not None and self._mark(value) and self._fine(value):
                self.aliases.add(name)
        # (corpo, se i suoi test contano, se e una classe di unittest)
        self.stack: list[tuple[list[ast.stmt], bool, bool]] = [
            (tree.body, not self._stopped(tree.body), False)]
        while self.stack:
            self._container(*self.stack.pop())

    def _collect(self, tree: ast.Module) -> tuple[list, dict[str, ast.ClassDef]]:
        functions, classes, stack = [], {}, [tree]
        while stack:
            owner = stack.pop()
            for node in _shallow(owner.body):
                if isinstance(node, _FUNCTIONS):
                    functions.append(node)
                    self._inner(node)
                elif isinstance(node, ast.ClassDef):
                    classes[node.name] = node
                    stack.append(node)
                elif isinstance(node, ast.Import):
                    self.modules |= {a.asname for a in node.names if a.name == "pytest" and a.asname}
                elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                        ("pytest", "_pytest")):
                    self.direct |= {a.asname or a.name for a in node.names if a.name in _CALLS}
                    self.roots |= {a.asname or a.name for a in node.names if a.name == "mark"}
                elif isinstance(node, ast.Assign) and owner is tree:
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            self.values[target.id] = None if target.id in self.values else node.value
        return functions, classes

    def _inner(self, node) -> None:
        for inner in ast.walk(node):
            if (inner is not node and isinstance(inner, _FUNCTIONS)
                    and inner.name.startswith("test")):
                top = min([inner.lineno, *(d.lineno for d in inner.decorator_list)])
                self.nested.append((top, inner.end_lineno or inner.lineno))

    def _skipping(self, functions: list) -> set[str]:
        """Nomi delle funzioni e delle fixture del file che saltano, anche passando per altre."""
        users: dict[str, set[str]] = {}
        todo = []
        for node in functions:
            names = {node.name}
            for decorator in node.decorator_list:
                if _mentions([decorator], {"fixture"}):
                    names |= {k.value.value for k in getattr(decorator, "keywords", ())
                              if k.arg == "name" and isinstance(k.value, ast.Constant)
                              and isinstance(k.value.value, str)}
            for used in self._uses(node) if not node.name.startswith("test") else ():
                users.setdefault(used, set()).update(names)
            if self._skips(ast.walk(node)) and not node.name.startswith("test"):
                todo += names
        out: set[str] = set()
        while todo:
            name = todo.pop()
            if name not in out:
                out.add(name)
                todo += users.get(name, ())
        return out

    @staticmethod
    def _uses(node) -> set[str]:
        """Funzioni chiamate, metodi di `self` chiamati e fixture chieste."""
        args = node.args
        out = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call):
                called = inner.func
                if isinstance(called, ast.Name):
                    out.add(called.id)
                elif isinstance(called, ast.Attribute) and _name(called.value) in ("self", "cls"):
                    out.add(called.attr)
        return out

    def _skips(self, nodes: Iterable[ast.AST]) -> bool:
        """Se tra `nodes` c'e un modo di saltare il test, anche solo nominato."""
        for node in nodes:
            if _name(node) in ("SkipTest", "skipTest") or (
                    isinstance(node, ast.Name) and node.id in self.direct):
                return True
            if (isinstance(node, ast.Attribute) and node.attr in _CALLS
                    and isinstance(node.value, ast.Name) and node.value.id in self.modules):
                return True
        return False

    def _mark(self, node: ast.expr) -> str | None:
        """`slow` per `pytest.mark.slow` e `pytest.mark.slow(...)`."""
        node = node.func if isinstance(node, ast.Call) else node
        if not isinstance(node, ast.Attribute):
            return None
        root = node.value
        known = (isinstance(root, ast.Name) and root.id in self.roots
                 or isinstance(root, ast.Attribute) and root.attr == "mark"
                 and isinstance(root.value, ast.Name) and root.value.id in self.modules)
        return node.attr if known else None

    def _fine(self, node: ast.expr) -> bool:
        """Se un decoratore o una marcatura si riconosce e lascia girare il test."""
        mark = self._mark(node)
        if mark == "parametrize" and isinstance(node, ast.Call):
            values = node.args[1:2] + [k.value for k in node.keywords if k.arg == "argvalues"]
            return bool(values) and self._cases(values[0])
        if _mentions([node], _SKIPS):
            return False
        if mark == "usefixtures":
            return isinstance(node, ast.Call) and all(
                isinstance(a, ast.Constant) and a.value not in self.skippers for a in node.args)
        if mark or isinstance(node, ast.Name) and node.id in self.aliases:
            return True
        called = _name(node.func if isinstance(node, ast.Call) else node) or ""
        return called in _DECORATORS or _MOTO.fullmatch(called) is not None

    def _cases(self, values: ast.expr) -> bool:
        """Se almeno un caso di `parametrize` gira."""
        if isinstance(values, ast.Name) and self.values.get(values.id) is not None:
            values = self.values[values.id]
        if isinstance(values, (ast.List, ast.Tuple, ast.Set)):
            return any(not _mentions([value], _SKIPS) for value in values.elts)
        return not _mentions([values], _SKIPS)

    def _stopped(self, body: list[ast.stmt]) -> bool:
        """Se il modulo o la classe con questo corpo non gira."""
        nodes = list(_shallow(body))
        if self._skips(nodes):
            return True
        for node in nodes:
            if isinstance(node, ast.Call) and _name(node.func) in self.skippers:
                return True
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = {_name(t) for t in targets if isinstance(t, ast.Name)}
                if "pytestmark" in names and node.value is not None:
                    marks = (node.value.elts if isinstance(node.value, (ast.List, ast.Tuple))
                             else [node.value])
                    if not all(map(self._fine, marks)):
                        return True
                if "__test__" in names and not (isinstance(node.value, ast.Constant)
                                                and node.value.value is True):
                    return True
            elif isinstance(node, _FUNCTIONS) and node.name in self.skippers:
                if node.name.lower().startswith(("setup", "asyncsetup")) or any(
                        isinstance(k, ast.keyword) and k.arg == "autouse"
                        for d in node.decorator_list for k in ast.walk(d)):
                    return True
        return False

    def _kind(self, node: ast.ClassDef) -> str:
        """Chi raccoglie la classe: `unittest`, `pytest` (nome `Test*`, nessun costruttore) o
        nessuno. Le classi base si cercano nel file."""
        found, todo, built = {node.name}, [node], False
        while todo:
            if len(found) > _MAX_BASES:
                return ""
            current = todo.pop()
            built = built or any(isinstance(n, _FUNCTIONS) and n.name in ("__init__", "__new__")
                                 for n in current.body)
            for base in filter(None, map(_name, current.bases)):
                if base.endswith("TestCase"):
                    return "unittest"
                if base not in found and base in self.classes:
                    found.add(base)
                    todo.append(self.classes[base])
        return "pytest" if node.name.startswith("Test") and not built else ""

    def _container(self, body: list[ast.stmt], counted: bool, unittest: bool) -> None:
        last: dict[str, ast.AST] = {}  # l'ultima istruzione che da un valore al nome, o lo toglie
        for node in _shallow(body):
            if isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
                last[node.name] = node
            elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                last[node.id] = node
            elif isinstance(node, ast.alias):
                last[node.asname or node.name] = node
            elif (isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load)
                  and isinstance(node.value, ast.Name)):  # `test_a.__test__ = False`
                last[node.value.id] = node
        for node in _direct(body):
            if not isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
                continue
            fine = (counted and last.get(node.name) is node
                    and all(map(self._fine, node.decorator_list)))
            if isinstance(node, ast.ClassDef):
                stopped = (not all(map(self._fine, node.decorator_list)) or self._stopped(node.body)
                           or any(_name(b) in self.off for b in node.bases))
                if stopped:
                    self.off.add(node.name)
                kind = self._kind(node)
                fine = fine and not stopped and bool(kind) and not unittest
                self.stack.append((node.body, fine, kind == "unittest"))
            elif (fine and node.name.startswith("test") and not self._uses(node) & self.skippers
                  and not self._skips(ast.walk(node))
                  and not any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in _shallow(node.body))):
                self.live.add(node.lineno)


def _python(text: str, name: str) -> tuple[set[int], Spans]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        found = _Python(ast.parse(text))  # `testsrc.read` lo ha gia analizzato
    return found.live if _PY_FILE.fullmatch(PurePosixPath(name).name) else set(), found.nested


# ---------------------------------------------------------------- JavaScript, TypeScript, Dart

_JS_FILE = re.compile(r"(?:.*[._-])?(?:tests?|specs?|cy|e2e)\.\w+|tests?[._-].*|.*_test\.dart", re.I)
_GROUPS = {"describe", "fdescribe", "context", "suite", "group"}
_TESTS = {"it", "fit", "test", "testWidgets"}
_OFF_NAMES = {"xit", "xtest", "xdescribe", "xcontext", "xspecify"}
_FOCUS = {"only", "fit", "fdescribe"}
_NAMES = "|".join(sorted(_GROUPS | _TESTS))
_EXTENDED = r"\s*=\s*(?:require\b|mergeTests\b|[\w$]+(?:\s*\.\s*\w+)*\s*\.\s*extend\b)"
_FIXTURE = re.compile(r"(?<![\w.$])([\w$]+)\s*=\s*[\w$]+(?:\s*\.\s*\w+)*\s*\.\s*extend\b")
# un nome dei test ridefinito nel file non e piu quello dell'esecutore
_REBOUND = re.compile(
    rf"\b(?:const|let|var|function|class)\s+({_NAMES})\b(?!{_EXTENDED})"
    rf"|[;{{}}\n][^\S\n]*({_NAMES})(?!{_EXTENDED})\s*=(?![=>])"
    rf"|\b(?:\w{{0,40}}skip\w{{0,40}}|todo|xit|xtest|xdescribe)\s*(?:\bas\b|:)\s*({_NAMES})\b", re.I)
_CONTEXTS = {"this", "t", "ctx", "context", "testInfo"}
_MODIFIERS = {"only", "each", "for", "concurrent", "sequential", "parallel", "serial", "shuffle",
              "describe"}
_TABLES = {"each", "for"}  # `it.each(tabella)('titolo', ...)`
_SKIP_CALLS = {"skip", "todo", "fixme", "pending"}
_FAIL_CALLS = {"fail", "fails", "failing"}
# opzioni di un test che lo lasciano girare
_OPTIONS = {"timeout", "retry", "retries", "repeats", "tag", "tags", "annotation", "concurrent",
            "concurrency", "sequential", "shuffle", "plan", "signal", "only", "meta", "viewportWidth",
            "viewportHeight", "baseUrl", "env", "defaultCommandTimeout", "scrollBehavior",
            "testIsolation"}
_ENTRY = re.compile(r"\s*([\w$]+)\s*:\s*")
_NOTHING = {"false", "null", "undefined"}
_NUMBER = re.compile(r"\s*(?:[\d_][\d_.*+\s]*|[\w$.]*(?:timeout|ms|seconds?)\w*)\s*", re.I)
_REFERENCE = re.compile(r"\s*[A-Za-z_$][\w$.]*\s*")
_HEAD = re.compile(r"\s*(?:async\b\s*)?(?:(?P<word>function\b\s*\*?\s*[\w$]*\s*)"
                   r"|(?P<name>[\w$]+)\s*=>\s*)?")
_AFTER_FUNCTION = re.compile(r"\s*(?::[^{}]*)?")
_AFTER_ARROW = re.compile(r"\s*(?::[^={}]*)?=>\s*")
_AFTER_DART = re.compile(r"\s*(?:async\b\*?\s*)?(?:=>\s*)?")
_DART_MAIN = re.compile(r"\bmain\s*\([^()]*\)\s*(?:async\s*)?\Z")
_FOR_OF = re.compile(r"\s*(?:const|let|var)\b[^=;]*?\bof\s*(?=\[)")
_OPEN = re.compile(r"[(\[{]")
_SEPARATOR = re.compile(r"[,(\[{]")
_SPACES = re.compile(r"\s*")
_WORD_BEFORE = re.compile(r"[\w$]+\Z")
_NOT_A_CALL = {"if", "for", "while", "with", "switch", "catch"}
# dopo queste parole l'istruzione continua sulla riga seguente
_CONTINUES = {"else", "do", "return", "case", "typeof", "new", "in", "of", "void", "yield", "delete",
              "throw", "await", "extends", "instanceof"}


def _callee(code: str, opening: dict[int, int], at: int) -> tuple[int, list[str]]:
    """(inizio, parole) di cio che si chiama con la parentesi in `at`: `describe.skipIf(x)(` ->
    `[describe, skipIf]`. Oltre 20 pezzi non si legge: `[skip]`, cioe nel dubbio."""
    words: list[str] = []
    i = at
    for _ in range(20):
        while i and code[i - 1].isspace():
            i -= 1
        if i and code[i - 1] == "`":  # `describe.each`...`(`: il testo e in bianco
            i -= 1
            continue
        if i and code[i - 1] == ")" and i - 1 in opening:
            i = opening[i - 1]
            continue
        end = i
        while i and (code[i - 1].isalnum() or code[i - 1] in "_$"):
            i -= 1
        if i == end:
            return i, words[::-1]
        words.append(code[i:end])
        start = i
        while i and code[i - 1].isspace():
            i -= 1
        if not i or code[i - 1] != ".":
            return start, words[::-1]
        i -= 1
    return i, ["skip"]


class _Script:
    """Le dichiarazioni di un file JavaScript, TypeScript o Dart."""

    def __init__(self, text: str, dart: bool) -> None:
        self.source = testsrc._Source(text, testsrc._C_TOKENS)
        self.code, self.dart = self.source.code, dart
        self.closing, _ = testsrc._structure(self.code, True)
        self.opening = {end: start for start, end in self.closing.items()}
        self.fixtures = {m[1] for m in _FIXTURE.finditer(self.code)}
        rebound = {name for m in _REBOUND.finditer(self.code) for name in m.groups() if name}
        self.groups = _GROUPS - rebound
        self.tests = (_TESTS - rebound) | self.fixtures
        self.good: set[int] = set()  # graffe del corpo dei gruppi riconosciuti
        self.single: dict[int, int] = {}  # gruppo `() => it(...)`: parentesi -> inizio del corpo
        self.killed: Spans = []  # test e gruppi che si saltano dal loro corpo
        self.found: list[tuple[int, int, bool, bool, tuple[int, int] | None]] = []
        self.focused: list[int] = []
        self._visit()

    def _before(self, at: int) -> int:
        while at and self.code[at - 1].isspace():
            at -= 1
        return at

    def _word(self, at: int) -> str:
        match = _WORD_BEFORE.search(self.code, max(0, at - 20), at)
        return match[0] if match else ""

    def _statement(self, start: int) -> bool:
        """Se in `start` comincia un'istruzione: `ok && it(...)` e `if (x) it(...)` no."""
        code, at = self.code, self._before(start)
        if self._word(at) == "await":
            start = at - 5
            at = self._before(start)
        if not at or code[at - 1] in ";{}":
            return True
        if "\n" not in code[at:start]:
            return False
        last = code[at - 1]
        if last == ")":
            opened = self.opening.get(at - 1, 0)
            return self._word(self._before(opened)) not in _NOT_A_CALL
        if last == ">":
            return code[at - 2:at] != "=>"
        return (last in "]'\"`" or last.isalnum() or last in "_$") and (
            self._word(at) not in _CONTINUES)

    def _split(self, begin: int, end: int) -> Spans | None:
        """Gli elementi separati da virgole tra `begin` e `end`; `None` se una parentesi non si
        chiude."""
        out, start, pos = [], begin, begin
        while match := _SEPARATOR.search(self.code, pos, end):
            pos = match.end()
            if match[0] == ",":
                out.append((start, match.start()))
                start = pos
            elif match.start() in self.closing:
                pos = self.closing[match.start()] + 1
            else:
                return None
        if self.code[start:end].strip():
            out.append((start, end))
        return out

    def _function(self, begin: int, end: int) -> tuple[int, str] | None:
        """(inizio del corpo, parametri) se tra `begin` e `end` c'e solo una funzione."""
        code = self.code
        head = _HEAD.match(code, begin, end)
        body, params = head.end(), head["name"] or ""
        if not params:
            if code[body:body + 1] != "(" or body not in self.closing:
                return None
            close = self.closing[body]
            params = code[body + 1:close]
            after = (_AFTER_FUNCTION if head["word"] else _AFTER_DART if self.dart
                     else _AFTER_ARROW).match(code, close + 1, end)
            if not after:
                return None
            body = after.end()
            if (head["word"] or self.dart and "=>" not in after[0]) and code[body:body + 1] != "{":
                return None
        if code[body:body + 1] == "{":
            close = self.closing.get(body)
            return None if close is None or code[close + 1:end].strip() else (body, params)
        return (body, params) if body < end else None

    def _entry(self, begin: int, end: int) -> bool:
        """Se `chiave: valore` e un'opzione che lascia girare il test."""
        match = _ENTRY.match(self.code, begin, end)
        return match is not None and (
            match[1] in _OPTIONS or self.code[match.end():end].strip() in _NOTHING)

    def _option(self, begin: int, end: int, after: bool) -> bool:
        first = _SPACES.match(self.code, begin, end).end()
        if self.code[first:first + 1] == "{":
            close = self.closing.get(first)
            if close is None or self.code[close + 1:end].strip():
                return False
            entries = self._split(first + 1, close)
            return entries is not None and all(self._entry(*entry) for entry in entries)
        return after and (_NUMBER.fullmatch(self.code, begin, end) is not None
                          or self.dart and self._entry(begin, end))

    def _shape(self, at: int, group: bool) -> tuple[int, str] | None:
        """Come `_function`, per la funzione di `it('titolo', opzioni, funzione, opzioni)`."""
        args = self._split(at + 1, self.closing[at])
        if not args or len(args) > 6:
            return None
        first = _SPACES.match(self.code, args[0][0]).end()
        if first not in self.source.literals and not (
                group and _REFERENCE.fullmatch(self.code, *args[0])):
            return None
        found = None
        for begin, end in args[1:]:
            function = self._function(begin, end) if found is None else None
            if function:
                found = function
            elif not self._option(begin, end, found is not None):
                return None
        return found

    def _table(self, at: int) -> bool:
        """Se la tabella di `it.each(...)(` ha almeno una riga; una che non e una lista vale."""
        end = self._before(at) - 1
        if end not in self.opening:
            return True
        table = self.code[self.opening[end] + 1:end]
        return re.fullmatch(r"\s*(?:\[\s*\]\s*)?", table) is None

    def _loop(self, at: int, start: int, words: list[str]) -> int | None:
        """La graffa del corpo di `[1, 2].forEach((n) => {` con una lista scritta e non vuota."""
        array = self.opening.get(start - 1) if words == ["forEach"] else None
        if array is None or self.code[array] != "[" or not self.code[array + 1:start - 1].strip():
            array = self.opening.get(start - 2) if array is None and words == ["forEach"] else None
            if array is None or self.code[array] != "[" or not self.code[array + 1:start - 2].strip():
                return None
        function = self._function(at + 1, self.closing[at])
        return function[0] if function and self._statement(array) else None

    def _for(self, brace: int) -> bool:
        """`for (const n of [1, 2]) {` con una lista scritta e non vuota."""
        end = self._before(brace) - 1
        opened = self.opening.get(end)
        if opened is None or self.code[opened] != "(":
            return False
        at = self._before(opened)
        match = _FOR_OF.match(self.code, opened + 1, end) if self._word(at) == "for" else None
        close = self.closing.get(match.end()) if match else None
        return (close is not None and not self.code[close + 1:end].strip()
                and bool(self.code[match.end() + 1:close].strip()) and self._statement(at - 3))

    def _visit(self) -> None:
        code, closing = self.code, self.closing
        brackets: list[int] = []
        # (inizio, fine, parametri, il piu vicino scelto con `only`) di test e gruppi aperti
        frames: list[tuple[int, int, str, tuple[int, int] | None]] = []
        ends = dict(closing)  # una parentesi che non si chiude contiene il resto del suo blocco
        for match in _OPEN.finditer(code):
            at = match.start()
            while brackets and ends[brackets[-1]] < at:
                brackets.pop()
            while frames and frames[-1][1] < at:
                frames.pop()
            parent = brackets[-1] if brackets else None
            brackets.append(at)
            if at not in closing:
                ends[at] = ends[parent] if parent is not None else len(code)
                continue
            inside = parent is None or parent in self.good
            if code[at] == "{":
                if inside and (self._for(at) or self.dart and parent is None and _DART_MAIN.search(
                        code, max(0, at - 80), at)):
                    self.good.add(at)
                continue
            if code[at] != "(":
                continue
            start, words = _callee(code, self.opening, at)
            if not words:
                continue
            end, head, mods = closing[at], words[0], set(words[1:])
            first = _SPACES.match(code, at + 1).end()
            titled = first in self.source.literals
            is_group = head in _GROUPS or "describe" in mods
            known = head in self.tests or head in self.groups or head in _OFF_NAMES
            named = known or is_group or head in _TESTS or head.endswith("Test")
            if self._stops(words, frames, titled and named):
                self.killed.append(frames[-1][:2] if frames else (0, len(code)))
                continue
            if inside and (loop := self._loop(at, start, words)) is not None:
                self.good.add(loop)
            if not named or mods & testsrc._JS_OTHER_MODS or not (titled or is_group) or (
                    words[-1] in _TABLES and code.startswith("(", _SPACES.match(code, end + 1).end())):
                continue
            placed = inside or parent is not None and self.single.get(parent) == start
            shape = self._shape(at, is_group)
            fine = (known and head not in _OFF_NAMES and mods <= _MODIFIERS and placed
                    and shape is not None and (inside is False or self._statement(start))
                    and (not mods & _TABLES or self._table(at)))
            focus = bool(_FOCUS & set(words))
            chosen = frames[-1][3] if frames else None
            if focus:
                self.focused.append(start)
            if is_group and fine:
                if code[shape[0]] == "{":
                    self.good.add(shape[0])
                else:
                    self.single[at] = shape[0]
            elif not is_group:
                self.found.append((start, end, fine, focus, chosen))
            frames.append((start, end, shape[1] if shape else "",
                           (start, end) if focus else chosen))

    def _stops(self, words: list[str], frames: list, declares: bool) -> bool:
        """Se la chiamata salta, o fa fallire apposta, cio che la contiene."""
        head, last = words[0], words[-1]
        if declares or last not in _SKIP_CALLS | _FAIL_CALLS:
            return False
        known = head in self.tests or head in _TESTS or head in _GROUPS
        if last in _FAIL_CALLS:
            return len(words) > 1 and (known or head == "testInfo")
        if len(words) == 1:
            return last in ("skip", "pending")
        return known or head in _CONTEXTS or bool(frames) and re.search(
            rf"(?:^|,)\s*{re.escape(head)}\s*(?::[^,]*)?(?:,|$)", frames[-1][2][:200]) is not None

    def result(self) -> tuple[Spans, set[int]]:
        """(intervalli dei test che non contano, righe degli altri)."""
        killed: Spans = []
        for start, end in sorted(self.killed):  # annidati o separati
            if not killed or start > killed[-1][1]:
                killed.append((start, end))
        begins = [start for start, _ in killed]
        self.focused.sort()
        dead, lines = [], set()
        for start, end, fine, focus, chosen in self.found:
            index = bisect_right(begins, start) - 1
            if index >= 0 and start <= killed[index][1]:
                fine = False
            if self.focused and not focus:  # con un `only` nel file gli altri non girano
                fine = fine and chosen is not None and bisect_left(
                    self.focused, chosen[1]) == bisect_right(self.focused, chosen[0])
            if fine:
                lines.add(self.source.number(start))
            else:
                dead.append((start, end))
        return dead, lines


def _javascript(text: str, name: str) -> tuple[Spans, set[int]]:
    path = PurePosixPath(name)
    dart = path.suffix.lower() == ".dart"
    if not _JS_FILE.fullmatch(path.name) and "__tests__" not in path.parts:
        return [], set()
    script = _Script(text, dart)
    if dart and re.search(r"@(?:Skip|TestOn)\b", script.code):
        return [], set()
    return script.result()


# ---------------------------------------------------------------- altri linguaggi

_NOTES = {  # annotazioni che rendono una funzione un test
    ".java": r"@(?:\w+\.)*(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate|Property)\b",
    ".cs": r"[\[,]\s*(?:\w+\.)*(?:Fact|Theory|Test|TestCase|TestCaseSource|TestMethod"
           r"|DataTestMethod)(?:Attribute)?\b",
    ".rs": r"#\[\s*(?:\w+::)*(?:test|rstest)\b",
    ".swift": r"@Test\b", ".php": r"#\[\s*(?:[\w\\]+\\)?Test\b"}
_IS_TEST = {suffix: re.compile(pattern) for suffix, pattern in _NOTES.items()}
for _suffix in (".kt", ".kts", ".scala"):
    _IS_TEST[_suffix] = _IS_TEST[".java"]
_GO_TEST = re.compile(r"(?:Test|Fuzz)(?![a-z])\w*\s*\(\s*\w+\s+\*testing\.[TF]\b")
_NAMED_TEST = re.compile(r"test\w*", re.I)
_PHPDOC = re.compile(r"\*\s*@test\b")
_OFF = re.compile(
    r"@(?:\w+\.)*(?:Disabled|Ignore|Enabled|Skip)\w*|[\[,]\s*(?:\w+\.)*(?:Ignore|Explicit|Skip)"
    r"|\bSkip\w*\s*=|\b[Ee]nabled\s*=\s*false\b|\bExplicit\s*=\s*true\b|#\[[^\]\n]{0,200}\bignore\b"
    r"|\bshould_panic\b|\.(?:disabled|enabled)\b|#\[\s*(?:[\w\\]+\\)?Requires"
    r"|#\[\s*cfg\s*\((?!\s*test\s*\))")
_ABSTRACT = re.compile(r"\babstract\b")  # i suoi test girano solo nelle classi che ne derivano
_STOPS = re.compile(
    r"\bassum(?:e|ing)\w*\s*\(|\bAssum(?:e|ptions)\b|\bSkipException\b|\bSkip\."
    r"|\bAssert\.(?:Ignore|Inconclusive|Skip\w*)\b|\bXCTSkip\w*|\bXCTExpectFailure\b"
    r"|\bwithKnownIssue\b|\bmarkTest(?:Skipped|Incomplete)\b")
_GO_STOPS = re.compile(r"\.Skip(?:f|Now)?\s*\(")
# codice compilato solo con certe opzioni: blocchi di C# e Swift, moduli di Rust, file di Go
_CONDITIONAL = re.compile(r"^[^\S\n]*#(if|endif)\b", re.MULTILINE)
_RUST_MODULE = re.compile(
    r"#\[\s*cfg\s*\((?!\s*test\s*\))[^\]\n]{0,300}\]\s*(?:pub\s+)?mod\s+\w+\s*(?=\{)")
_GO_BUILD = re.compile(r"^//(?:go:build| \+build)\b", re.MULTILINE)
# testify: `func (s *Ordini) TestX()` gira se il file ha `suite.Run(t, new(Ordini))`
_GO_METHOD = re.compile(r"func\s+\(\s*(?:\w+\s+)?\*?\s*(\w+)\s*\)\s*(Test\w*\s*\(\s*\))?")
_GO_SUITE = re.compile(r"\bsuite\.Run\s*\(\s*\w+\s*,\s*(?:new\s*\(\s*|&\s*)(\w+)")
_GO_SETUP = re.compile(r"(?:Setup(?:Test|Suite|SubTest)|BeforeTest)\b")
_IMPORT = re.compile(r"^[^\S\n]*(?:import|using|use)\b[^\n]*", re.MULTILINE)
_CALL = re.compile(r"\b(\w+)\s*\(")
_SETUP = re.compile(r"@Before\w*|[\[,]\s*(?:OneTime)?SetUp\b|[\[,]\s*(?:Test|Class)Initialize\b")


def _declared(text: str, name: str) -> Spans:
    suffix = PurePosixPath(name).suffix.lower()
    if suffix == ".go" and (not name.endswith("_test.go") or _GO_BUILD.search(text)):
        return [(0, len(text))]
    source = testsrc._Source(text, testsrc._C_TOKENS)
    code = source.code
    closing, starts = testsrc._structure(code, False)
    found = list(testsrc._DECLARATION.finditer(code))
    is_test, stops = _IS_TEST.get(suffix), _GO_STOPS if suffix == ".go" else _STOPS
    suites = set(_GO_SUITE.findall(code)) if suffix == ".go" else set()
    dead = _conditional(code, closing, suffix)
    bodies: list[tuple[int, int, str, bool, bool]] = []  # (inizio, fine, nome, test, puo saltare)
    classes: Spans = []
    done = previous = 0  # `done`: fine dell'ultima dichiarazione gia giudicata per intero
    for index, match in enumerate(found):
        at = match.start()
        if at < done:
            continue
        limit = found[index + 1].start() if index + 1 < len(found) else len(code)
        # come in `testsrc`: le annotazioni stanno tra la fine della dichiarazione prima e questa
        line = source.start(source.number(previous) + 1) if previous else 0
        begin = max(starts[bisect_right(starts, at) - 1], line if line <= at else previous)
        literal = source.literals.get(match.end(), "")
        previous = match.end() + len(literal) if literal else testsrc._WORD.match(
            code, match.end()).end()
        brace = (testsrc._CLASS_BODY if match["kind"] else testsrc._BODY).match(
            code, _after_parameters(code, closing, previous, limit) if not match["kind"]
            else previous, limit)
        end = closing.get(brace.end() - 1) if brace else None
        off = _OFF.search(code, begin, at) is not None
        while classes and classes[-1][1] <= at:
            classes.pop()
        if match["kind"]:
            if end is None:
                continue
            if off or _ABSTRACT.search(code, begin, at):
                dead.append((begin, end))
                done = end
            else:
                classes.append((begin, end))
            continue
        if end is None:
            end = min(source.start(source.number(at) + 1) - 1, limit)
        done = end
        stopped = stops.search(code, at, end) is not None
        called = code[match.end():previous]
        if stopped and (_SETUP.search(code, begin, at) or called == "setUp"
                        or suffix == ".go" and _GO_SETUP.match(called)):
            bodies.append((begin, end, called, False, True))
            dead.append(classes[-1] if classes else (0, len(text)))
            done = dead[-1][1]
            continue
        if suffix == ".go":
            method = _GO_METHOD.match(code, at)
            test = (method[2] is not None and method[1] in suites if method
                    else _GO_TEST.match(code, match.end()) is not None)
        else:
            test = is_test is not None and is_test.search(code, begin, at) is not None
            if not test and suffix in (".php", ".swift"):
                test = (_NAMED_TEST.match(code, match.end()) is not None
                        or suffix == ".php" and _PHPDOC.search(text, begin, at) is not None)
        bodies.append((begin, end, called, test, stopped))
        if off or stopped or not test:
            dead.append((begin, end))
    return dead + _helpers(code, bodies, stops)


def _conditional(code: str, closing: dict[int, int], suffix: str) -> Spans:
    out: Spans = []
    if suffix in (".cs", ".swift"):
        depth = start = 0
        for match in _CONDITIONAL.finditer(code):
            if match[1] == "if":
                start = start if depth else match.start()
                depth += 1
            elif depth:
                depth -= 1
                if not depth:
                    out.append((start, match.start()))
        if depth:
            out.append((start, len(code)))
    elif suffix == ".rs":
        out += [(m.start(), closing.get(m.end(), len(code))) for m in _RUST_MODULE.finditer(code)]
    return out


def _helpers(code: str, bodies: list[tuple[int, int, str, bool, bool]], stops: re.Pattern) -> Spans:
    """I test che chiamano una funzione del file che puo saltare; tutto il file se il salto sta in
    una dichiarazione che non si riconosce."""
    begins = [body[0] for body in bodies]
    imports = [m.span() for m in _IMPORT.finditer(code)]
    lines = [start for start, _ in imports]
    found = False
    for match in stops.finditer(code):
        found = True
        index, line = bisect_right(begins, match.start()) - 1, bisect_right(lines, match.start()) - 1
        if (index < 0 or match.start() > bodies[index][1]) and (
                line < 0 or match.start() >= imports[line][1]):
            return [(0, len(code))]
    if not found:
        return []
    users: dict[str, list[int]] = {}
    for index, (begin, end, *_) in enumerate(bodies):
        for name in set(_CALL.findall(code, begin, end)):
            users.setdefault(name, []).append(index)
    out: Spans = []
    todo, seen = [b[2] for b in bodies if b[4] and not b[3]], set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for index in users.get(name, ()):
            begin, end, caller, test, _ = bodies[index]
            if test:
                out.append((begin, end))
            elif caller != name:
                todo.append(caller)
    return out


def _after_parameters(code: str, closing: dict[int, int], start: int, limit: int) -> int:
    params = testsrc._PARAMS.match(code, start, limit)
    end = closing.get(params.end() - 1) if params else None
    return start if end is None else end + 1
