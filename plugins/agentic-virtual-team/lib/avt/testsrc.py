"""Test dichiarati in un file sorgente e requisiti che citano (00 §4.3, M8 del piano 2A).

`scan` restituisce tre cose. I titoli: ogni testo con un ID che un runner puo mettere nel nome di un
esito (nome di funzione o classe, titolo di `it`, `describe`, `t.Run`, `DisplayName`...). I test
dichiarati, con tutti gli ID citati nella loro dichiarazione, anche in un commento attaccato, in un
commento del corpo o in un'annotazione dedicata. Gli ID di test che devono fallire (`xfail`,
`test.fail`, `it.fails`): un esito verde li non prova niente. Le altre stringhe sono dati; i
commenti staccati e i test commentati non contano. Python si legge con `ast`, gli altri linguaggi
togliendo stringhe, espressioni regolari e commenti; ogni passaggio e lineare nella dimensione del
file."""

import ast
import re
import warnings
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from avt.trace import _REF

JS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".dart"}
OTHER = {".java", ".kt", ".kts", ".cs", ".go", ".rs", ".swift", ".php", ".scala"}
SUFFIXES = {".py"} | JS | OTHER
MAX_IDS = 200  # ID distinti letti per un test
MAX_SCOPES = 20  # classi o gruppi annidati ricordati
_TITLE_CHARS = 1000

# in un nome l'ID puo seguire una minuscola: `testREQ_0001_vuoto`
_NAME_REF = re.compile(r"(?<![A-Z0-9])(REQ|NFR)[-_]([0-9]{4})(?!\d)")
# stringhe non chiuse: fino a fine riga, o a fine file se possono stare su piu righe
_PY_TOKENS = re.compile(
    r"#[^\n]*"
    r'|"""(?:[^\\]|\\(?:.|\Z))*?(?:"""|\Z)' r"|'''(?:[^\\]|\\(?:.|\Z))*?(?:'''|\Z)"
    r'|"(?:[^"\\\n]|\\(?:.|\Z))*"?' r"|'(?:[^'\\\n]|\\(?:.|\Z))*'?", re.DOTALL)
_C_TOKENS = re.compile(
    r"//[^\n]*|/\*.*?(?:\*/|\Z)"
    r'|"""(?:[^\\]|\\(?:.|\Z))*?(?:"""|\Z)'  # blocco di testo di Java, Kotlin, C#, Swift, Scala
    r'|"(?:[^"\\\n]|\\(?:.|\Z))*"?' r"|'(?:[^'\\\n]|\\(?:.|\Z))*'?"
    r"|`(?:[^`\\]|\\(?:.|\Z))*`?"
    r"|/", re.DOTALL)  # divisione o espressione regolare: decide `_Source`
_REGEX = re.compile(r"/(?:[^\\/\[\n]|\\[^\n]|\[(?:[^\]\\\n]|\\[^\n])*\])+/\w*")
# prima di un'espressione regolare c'e un operatore, `=>` o una di queste parole, mai un valore
_BEFORE_REGEX = re.compile(
    r"(?:[(,=:\[!&|?{;+*%~^-]|=>|(?<![\w.$])(?:return|typeof|case|in|of|throw|await|yield|else)"
    r"|\A)\Z")
_VISIBLE = re.compile(r"[^\n]")
_NEXT_LINE = re.compile(r"[^\S\n]*\n?[^\S\n]*")
# un test tolto commentandolo: i suoi ID non sono di nessuno
_DEAD = re.compile(
    r"\bdef\s+test|(?<![\w.])(?:it|test|describe|context|suite|group)(?:\.\w|\(|`)|\.Run\("
    r"|(?<!\w)\w{0,60}Test\(\s*[\"'`]|@Test\b|\[(?:Fact|Theory|Test|TestMethod)\b"
    r"|\b(?:void|fun|func|function|fn|Task)\s+(?:\w+|`[^`\n]*`)\s*\(")

_JS_CALL = re.compile(r"(?<![\w.$])(?P<base>[\w$]+)(?P<mods>(?:\.\w+)*)(?P<open>\s*[(`])?")
_JS_GROUPS = {"describe", "fdescribe", "xdescribe", "context", "suite", "group"}
_JS_TESTS = {"it", "fit", "xit", "test", "xtest", "testWidgets"}
_JS_FIXTURE = re.compile(r"(?<![\w.$])([\w$]+)\s*=\s*[\w$]+(?:\.\w+)*\.extend\b")
_JS_OTHER_MODS = {"step", "use", "extend", "info", "configure", "beforeAll", "beforeEach",
                  "afterAll", "afterEach", "setTimeout"}
_JS_WITH_ARGS = {"each", "for", "skipIf", "runIf"}  # il titolo sta nella chiamata seguente
_JS_FAILS = re.compile(r"\s*,\s*\{[^{}]*\bfails\s*:\s*(?!false)")
_FAILING = {"fail", "fails", "failing"}  # il test e verde quando il controllo fallisce
_SPACE = re.compile(r"\s*")

_DECLARATION = re.compile(
    r"(?<![\w.$@:])(?:(?P<kind>class|object|struct)\s+(?=\w)"
    r"|(?:func|fun|function|fn|void|Task)\s+(?=\w+\s*\(|`)"
    r"|func\s+\([^()\n]{0,200}\)\s*(?=\w+\s*\())")  # metodo di Go con il suo ricevitore
_WORD = re.compile(r"\w+")
_PARAMS = re.compile(r"[^\w(){};]*\(")
_BODY = re.compile(r"[^{};\n]*(?:\n\s*(?:throws\b[^{};\n]*)?)?\{")
_CLASS_BODY = re.compile(r"[^{};]*\{")
_PACKAGE = re.compile(r"^[^\S\n]*(?:package|namespace)[^\S\n]+([\w.\\]+)", re.MULTILINE)
_CALLED = re.compile(r"\s*\(")
# stringhe che diventano il nome di un esito: la stringa comincia dove finisce la corrispondenza
_TITLE = re.compile(
    r"(?<![\w.])(?:DisplayName|TestDox|Test|test|it|describe|context)\s*\(\s*(?=[\"'`])"
    r"|(?<!\w)(?:DisplayName|TestName)\s*=\s*(?=\")"
    r"|(?<!\w)(?:ParameterizedTest|RepeatedTest)\s*\([^()\"]*\bname\s*=\s*(?=\")")
_GO_TITLE = re.compile(r"(?<!\w)[nN]ame\s*:\s*(?=[\"`])|\.Run\s*\(\s*(?=[\"`])")
# annotazioni che dicono che cosa il test verifica; ogni altra (`@ValueSource`...) porta dati
_ANNOTATIONS = re.compile(
    r"(?<!\w)(?:Tags?|Requirements?|Trait|Category|TestCategory|Property|TestProperty|Group)\s*\(")
_PY_MARKS = {"requirement", "requirements", "req", "reqs", "tag", "tags", "covers", "verifies"}
# parti di un titolo che nell'esito cambiano: `%s`, `$nome`, `${n}`, `{0}`, `\n`
_COMPUTED = re.compile(r"\$\{[^}]*\}|\$[\w.]+|%[-+.0-9]*[a-zA-Z#%$]|\{\w*\}|\\[nrtuxbf0]\w*")
_PAIRS = {")": "(", "}": "{", "]": "["}
_BRACKET = re.compile(r"[()\[\]{};]")


@dataclass
class SourceTest:
    name: str
    scopes: tuple[str | None, ...]  # classi o gruppi che lo contengono; None: nome non letterale
    line: int
    ids: list[str]
    expected_failure: bool = False  # xfail, test.fail...: verde non prova niente
    pieces: tuple[str, ...] | None = None  # titolo calcolato: solo le parti fisse


@dataclass
class SourceFile:
    package: str = ""
    tests: list[SourceTest] = field(default_factory=list)
    # (riga, titolo con un ID); `…` al posto delle parti che nell'esito cambiano
    titles: list[tuple[int, str]] = field(default_factory=list)
    # Python, da confrontare tra file: nomi che valgono `xfail`; nomi definiti nel modulo, con i
    # nomi che usano; nomi importati, con modulo e nome originale; ogni modulo importato; ID dei
    # test per nome usato nei decoratori; classi base di una classe `xfail`
    aliases: set[str] = field(default_factory=set)
    defined: dict[str, set[str]] = field(default_factory=dict)
    imported: dict[str, tuple[str, str]] = field(default_factory=dict)
    modules: set[str] = field(default_factory=set)
    decorated: dict[str, set[str]] = field(default_factory=dict)
    failing_bases: set[str] = field(default_factory=set)


def _ids(pattern: re.Pattern, text: str) -> list[str]:
    return list(dict.fromkeys(f"{kind}-{number}" for kind, number in pattern.findall(text)))


def refs(text: str) -> list[str]:
    """Gli ID citati in `text`, nella forma `REQ-nnnn`, senza ripetizioni."""
    return _ids(_REF, text)


def name_refs(name: str) -> list[str]:
    """Come `refs`, per il nome di una funzione, di una classe o di un esito."""
    return _ids(_NAME_REF, name)


def _distinct(parts: Iterable[Iterable[str]]) -> list[str]:
    out: dict[str, None] = {}
    for part in parts:
        out.update(dict.fromkeys(part))
        if len(out) > MAX_IDS:
            break
    return list(out)[:MAX_IDS]


def _inside(scopes: tuple, name: str | None) -> tuple:
    return (*scopes, name) if len(scopes) < MAX_SCOPES else (None,)


class _Marks:
    """ID con la loro posizione, in ordine: `between` li legge a intervalli."""

    def __init__(self) -> None:
        self.at: list[int] = []
        self.ids: list[str] = []

    def add(self, position: int, text: str) -> None:
        for match in _REF.finditer(text):
            self.at.append(position + match.start())
            self.ids.append(f"{match[1]}-{match[2]}")

    def between(self, start: int, end: int) -> list[str]:
        first = bisect_left(self.at, start)
        return self.ids[first:min(bisect_left(self.at, end), first + MAX_IDS)]


class _Source:
    """Il testo diviso: `code` con stringhe, espressioni regolari e commenti in bianco (della
    stringa resta il segno di apertura), ID dei commenti e delle stringhe, stringhe per
    posizione. `notes` ha tutti i commenti per posizione, anche quelli con un test tolto."""

    def __init__(self, text: str, tokens: re.Pattern) -> None:
        self.text = text
        self.starts = [0, *(m.end() for m in re.finditer("\n", text))]
        self.comments, self.strings = _Marks(), _Marks()
        self.literals: dict[int, str] = {}
        self.notes: dict[int, str] = {}
        code: list[str] = []
        block: list[tuple[int, str]] = []  # commenti su righe consecutive
        pos = retry = block_end = 0
        before = ""  # la fine del codice gia letto, per riconoscere un'espressione regolare
        while match := tokens.search(text, pos):
            token, start = match[0], match.start()
            code.append(text[pos:start])
            before = text[pos:start].rstrip()[-20:] or before
            pos = match.end()
            if token == "/":
                regex = None
                if start >= retry and _BEFORE_REGEX.search(before):
                    regex = _REGEX.match(text, start)
                    if regex is None:  # su questa riga non si riprova: il costo resta lineare
                        retry = text.find("\n", start) + 1 or len(text)
                pos = regex.end() if regex else pos
                code.append("0".ljust(pos - start) if regex else token)
                before = "0" if regex else token
            elif token[0] in "#/":
                if block and _NEXT_LINE.fullmatch(text, block_end, start) is None:
                    self._close(block)
                block_end = pos
                block.append((start, token))
                self.notes[start] = token
                code.append(_VISIBLE.sub(" ", token))
            else:
                self.strings.add(start, token)
                self.literals[start] = token
                code.append(token[0] + _VISIBLE.sub(" ", token[1:]))
                before = token[0]
        self._close(block)
        code.append(text[pos:])
        self.code = "".join(code)
        self._leads: dict[int, int] = {}

    def _close(self, block: list[tuple[int, str]]) -> None:
        if not any(_DEAD.search(token) for _, token in block):
            for start, token in block:
                self.comments.add(start, token)
        block.clear()

    def number(self, position: int) -> int:
        return bisect_right(self.starts, position)

    def start(self, number: int) -> int:
        return self.starts[number - 1] if number <= len(self.starts) else len(self.text)

    def lead(self, number: int) -> int:
        """Posizione d'inizio delle righe di solo commento attaccate sopra la riga `number`."""
        if number not in self._leads:
            first = number
            while first > 1:
                start, end = self.start(first - 1), self.start(first)
                if self.code[start:end].strip() or not self.text[start:end].strip():
                    break
                first -= 1
            self._leads[number] = self.start(first)
        return self._leads[number]


def _pieces(literal: str) -> tuple[str, ...]:
    """Le parti fisse di un titolo, senza virgolette e senza barre rovesciate."""
    quote = 3 if literal.startswith('"""') else 1
    return tuple(re.sub(r"\\(.)", r"\1", part, flags=re.DOTALL)
                 for part in _COMPUTED.split(literal[quote:-quote][:_TITLE_CHARS]))


# ---------------------------------------------------------------- Python

def _called(node: ast.AST) -> str | None:
    """L'ultimo nome di `a.b.c` o di `a.b.c(...)`."""
    if isinstance(node, ast.Call):
        node = node.func
    return getattr(node, "attr", None) or getattr(node, "id", None)


def _words(*nodes: ast.AST) -> set[str]:
    """I nomi e gli attributi usati nei nodi."""
    return {name for node in nodes for n in ast.walk(node)
            if (name := getattr(n, "attr", None) or getattr(n, "id", None))}


def _python(text: str) -> SourceFile | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    source, out = _Source(text, _PY_TOKENS), SourceFile(aliases={"xfail", "expectedFailure"})
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            module = (getattr(node, "module", None) or "").rpartition(".")[2]
            for name in node.names:
                tail = name.name.rpartition(".")[2]
                if isinstance(node, ast.ImportFrom):
                    out.imported[name.asname or tail] = (module, tail)
                out.modules.add(module if tail == "*" else tail)
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    out.defined[target.id] = _words(node.value)

    def marked(body: list[ast.stmt]) -> bool:
        """Raccoglie gli alias (`noto = pytest.mark.xfail(...)`, `CASI = [pytest.param(...)]`);
        vero se tra questi c'e `pytestmark`, che vale per tutto il modulo o la classe."""
        found = False
        for node in body:
            if (isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None
                    and _words(node.value) & out.aliases):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = {t.id for t in targets if isinstance(t, ast.Name)}
                found = found or "pytestmark" in names
                out.aliases |= names - {"pytestmark"}
        return found

    def body_end(node) -> int:
        """Ultima riga della funzione, compresi i commenti rientrati in coda, che `ast` non conta."""
        last = node.end_lineno or node.lineno
        while last < len(source.starts):
            written = text[source.start(last + 1):source.start(last + 2)]
            indent = len(written) - len(written.lstrip())
            if not written.lstrip().startswith("#") or indent <= node.col_offset:
                break
            last += 1
        return last

    def cited(node, last: int) -> list[str]:
        """ID del nome, dei marcatori dedicati, della docstring e dei commenti fino alla riga
        `last`."""
        top = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        parts = [name_refs(node.name), refs(ast.get_docstring(node, clean=False) or "")]
        if parts[0]:
            out.titles.append((node.lineno, node.name))
        for decorator in node.decorator_list:
            if _called(decorator) in _PY_MARKS:
                parts += [refs(n.value) for n in ast.walk(decorator)
                          if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        parts.append(source.comments.between(source.lead(top), source.start(last + 1)))
        return _distinct(parts)

    stack: list[tuple] = [(tree, (), [], marked(tree.body))]
    while stack:
        node, scopes, inherited, failing = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                fails = marked(child.body) or bool(_words(*child.decorator_list) & out.aliases)
                if fails:  # vale anche per i test ereditati
                    out.failing_bases |= set(filter(None, map(_called, child.bases)))
                stack.append((child, _inside(scopes, child.name),
                              _distinct([inherited, cited(child, child.lineno)]),
                              failing or fails))
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not child.name.startswith("test"):
                    continue
                ids = _distinct([cited(child, body_end(child)), inherited])
                out.tests.append(SourceTest(child.name, scopes, child.lineno, ids,
                                            failing or bool(_words(child) & out.aliases)))
                for word in _words(*child.decorator_list) if ids else ():
                    out.decorated.setdefault(word, set()).update(ids)
            elif isinstance(child, (ast.If, ast.Try, ast.With, ast.ExceptHandler)):
                stack.append((child, scopes, inherited, failing))
    out.tests.sort(key=lambda t: t.line)
    return out


# ---------------------------------------------------------------- altri linguaggi

def _structure(code: str, js: bool) -> tuple[dict[int, int], list[int]]:
    """(chiusura di ogni parentesi, posizioni in cui puo cominciare una dichiarazione: dopo `;` e
    dopo le graffe). Le graffe dentro una parentesi tonda sono blocchi solo in JavaScript
    (`describe('a', () => {`); altrove sono dati di un'annotazione."""
    closing: dict[int, int] = {}
    starts = [0]
    stack: list[tuple[str, int]] = []
    curly = other = 0  # parentesi aperte
    for match in _BRACKET.finditer(code):
        char, at = match[0], match.start()
        if char in "([{":
            stack.append((char, at))
            curly += char == "{"
            other += char != "{"
        elif char in _PAIRS:
            if char == "}" and curly:  # chiude anche le tonde rimaste aperte per errore
                while stack[-1][0] != "{":
                    stack.pop()
                    other -= 1
            if stack and stack[-1][0] == _PAIRS[char]:
                closing[stack.pop()[1]] = at
                curly -= char == "}"
                other -= char != "}"
        if char in "{};" and (not other or (js and stack and stack[-1][0] == "{")):
            starts.append(at + 1)
    return closing, starts


@dataclass
class _Frame:
    """Un test, un gruppo o una classe con la sua estensione nel testo."""
    end: int
    scopes: tuple
    ids: list[str]
    failing: bool
    parent: "_Frame | None"
    test: SourceTest | None = None


class _Frames:
    """Le dichiarazioni aperte nella posizione corrente e tutte quelle viste, in ordine."""

    def __init__(self) -> None:
        self.top = _Frame(-1, (), [], False, None)
        self.open: list[_Frame] = []
        self.seen: list[_Frame] = []

    def at(self, position: int) -> _Frame:
        while self.open and self.open[-1].end <= position:
            self.open.pop()
        return self.open[-1] if self.open else self.top

    def push(self, frame: _Frame) -> None:
        self.seen.append(frame)
        self.open.append(frame)

    def tests(self) -> list[SourceTest]:
        for frame in self.seen:  # un gruppo viene sempre prima di cio che contiene
            frame.failing = frame.failing or frame.parent.failing
            if frame.test is not None:
                frame.test.expected_failure = frame.failing
        return [frame.test for frame in self.seen if frame.test is not None]


def _javascript(text: str) -> SourceFile:
    source, out = _Source(text, _C_TOKENS), SourceFile()
    code = source.code
    closing, starts = _structure(code, True)
    bases = _JS_TESTS | _JS_GROUPS | {match[1] for match in _JS_FIXTURE.finditer(code)}
    frames = _Frames()
    for match in _JS_CALL.finditer(code):
        base, mods = match["base"], set(match["mods"].split(".")[1:])
        if (base not in bases and not base.endswith("Test")) or mods & _JS_OTHER_MODS:
            continue
        failing = bool(mods & _FAILING)
        at = match.start()
        parent = frames.at(at)
        opened = match.end() - 1 if match["open"] else len(code)
        if mods & _JS_WITH_ARGS:  # it.each(...)('titolo', it.each`...`('titolo'
            after = (opened + len(source.literals[opened]) if opened in source.literals
                     else closing.get(opened, len(code)) + 1)
            opened = _SPACE.match(code, after).end()
        title = _SPACE.match(code, opened + 1).end() if code[opened:opened + 1] == "(" else -1
        literal = source.literals.get(title)
        group = base in _JS_GROUPS or "describe" in mods
        if literal is None and (title < 0 or not group):
            if failing:  # `test.fail()` nel corpo di un test o di un gruppo, o un alias
                parent.failing = True
            continue
        number = source.number(at)
        pieces = _pieces(literal) if literal else ("", "")
        if literal:
            after = _SPACE.match(code, title + len(literal)).end()
            failing = failing or bool(_JS_FAILS.match(code, after))
            if code.startswith("+", after):  # 'una parte ' + altro
                pieces += ("",)
            if refs(literal):
                out.titles.append((number, "…".join(pieces)))
        fixed = len(pieces) == 1
        end = closing.get(opened, min(source.start(number + 1), len(text)))
        ids = refs(literal or "")
        if group:
            frames.push(_Frame(end, _inside(parent.scopes, pieces[0] if fixed else None),
                               _distinct([parent.ids, ids]) if ids else parent.ids, failing,
                               parent))
            continue
        lead = starts[bisect_right(starts, at) - 1]
        if lead <= source.start(number):  # altrimenti sulla riga c'e gia altro codice
            lead = source.lead(number)
        test = SourceTest("…".join(pieces), parent.scopes, number,
                          _distinct([ids, source.comments.between(lead, end), parent.ids]),
                          pieces=None if fixed else pieces)
        frames.push(_Frame(end, parent.scopes, parent.ids, failing, parent, test))
    out.tests = frames.tests()
    return out


def _heading(source: _Source, begin: int, at: int) -> tuple[int, int]:
    """(inizio dei commenti, inizio delle annotazioni) della dichiarazione in `at`, che comincia
    dopo `begin`. Se prima c'e altro codice, conta solo la riga della dichiarazione."""
    number = source.number(at)
    written = source.code[begin:at]
    first = begin + len(written) - len(written.lstrip())
    if source.number(first) != number and not source.code.startswith(("@", "[", "#["), first):
        first = max(begin, source.start(number))
    top = source.number(first)
    if source.start(top) < begin:  # sulla stessa riga finisce un'altra dichiarazione
        return begin, first
    return source.lead(top), first


def _declared(text: str, go: bool, subtests: bool) -> SourceFile:
    source, out = _Source(text, _C_TOKENS), SourceFile()
    code = source.code
    closing, starts = _structure(code, False)
    if package := _PACKAGE.search(code):
        out.package = package[1]
    literals = list(source.literals)
    titled = _Marks()

    def title(at: int, literal: str) -> None:
        if refs(literal):
            out.titles.append((source.number(at), "…".join(_pieces(literal))))

    for match in (_GO_TITLE if go else _TITLE).finditer(code):
        literal = source.literals[match.end()]
        titled.add(match.end(), literal)
        title(match.end(), literal)
    for match in _WORD.finditer(code):  # ogni metodo, anche con un tipo di ritorno
        if name_refs(match[0]) and _CALLED.match(code, match.end()):
            out.titles.append((source.number(match.start()), match[0]))
    frames = _Frames()
    found = list(_DECLARATION.finditer(code))
    previous = 0
    for index, match in enumerate(found):
        at = match.start()
        limit = found[index + 1].start() if index + 1 < len(found) else len(code)
        number = source.number(at)
        parent = frames.at(at)
        literal = source.literals.get(match.end())  # nome Kotlin tra backtick
        if literal is None:
            word = _WORD.match(code, match.end())
            name, name_end = word[0], word.end()
        else:
            name, name_end = literal[1:-1][:_TITLE_CHARS], match.end() + len(literal)
        # le annotazioni stanno tra la fine della dichiarazione precedente e questa
        next_line = source.start(source.number(previous) + 1) if previous else 0
        begin = max(starts[bisect_right(starts, at) - 1], next_line if next_line <= at else previous)
        previous = name_end
        lead, first = _heading(source, begin, at)
        parts = [name_refs(name), titled.between(first, at)]
        if parts[0]:
            out.titles.append((number, name))
        for note in _ANNOTATIONS.finditer(code, first, at):
            parts.append(source.strings.between(note.end(), closing.get(note.end() - 1, note.end())))
        if match["kind"]:
            body = _CLASS_BODY.match(code, name_end, limit)
        else:
            params = _PARAMS.match(code, name_end, limit)
            after = closing.get(params.end() - 1) if params else None
            body = _BODY.match(code, after + 1, limit) if after is not None else None
        end = closing.get(body.end() - 1) if body else None
        if match["kind"]:
            if end is not None:
                parts += [source.comments.between(lead, at), parent.ids]
                frames.push(_Frame(end, _inside(parent.scopes, name), _distinct(parts), False,
                                   parent))
            continue
        if end is None:
            end = min(source.start(number + 1), limit)
        if subtests and name.startswith("Test") and ".Run(" in code[at:end]:
            # i titoli dei sottotesti possono venire da una tabella, da una mappa o da `Sprintf`
            for position in literals[bisect_left(literals, at):bisect_left(literals, end)]:
                title(position, source.literals[position])
        parts += [source.comments.between(lead, end), parent.ids]
        test = SourceTest(name, parent.scopes, number, _distinct(parts))
        frames.push(_Frame(end, parent.scopes, parent.ids, False, parent, test))
    out.tests = frames.tests()
    return out


def scan(text: str, name: str) -> SourceFile | None:
    """Titoli e test del file `name` (l'estensione dice il linguaggio); `None` se il file Python
    non si puo analizzare."""
    suffix = PurePosixPath(name).suffix.lower()
    if suffix == ".py":
        return _python(text)
    return _javascript(text) if suffix in JS else _declared(text, suffix == ".go",
                                                             name.endswith("_test.go"))


def read(text: str, name: str) -> list[SourceTest] | None:
    """Solo i test di `scan`, in ordine di riga."""
    found = scan(text, name)
    return None if found is None else found.tests
