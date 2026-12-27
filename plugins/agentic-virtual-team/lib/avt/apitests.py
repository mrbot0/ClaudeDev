"""Richieste HTTP scritte nei test (`api-impl-check.py`, piano 2A Task 3).

Una richiesta e certa solo se si riconosce per intero: un cliente HTTP noto dal nome o da come nasce,
un metodo scritto, un percorso letterale verso il servizio stesso, dentro un test che gira secondo
`livetests`. Ogni altra chiamata o stringa che somiglia a un percorso resta con un motivo e vale solo
come dubbio. Rotte finte (nock, MSW, `requests_mock`...) e rotte dichiarate nei test non contano."""
import ast
import re
import warnings
from collections.abc import Iterator
from dataclasses import dataclass

from . import livetests, testsrc
from .routes import METHODS, _dotted
from .routes_text import _JS, Source

ANY = "\0"  # una parte calcolata del percorso
MAX_PATH_CHARS = 1000
MAX_MARKED = 9999  # richieste di un file che si possono legare a un test
MAX_CHAIN = 10  # pezzi letti di `a.b().c()`
MAX_PIECES = 20  # pezzi di un indirizzo composto con `+`
_REMOTE = re.compile(r"[a-z][a-z0-9+.-]*://([^/?#]*)", re.IGNORECASE)
_LOCAL = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0|test|testserver|testhost)(?::\d+)?")
# indirizzo di base di un client, con il testo se e scritto li
_BASE = re.compile(r"(?:\bbase_?(?:ur[li]|address)\s*[=:(]|\brequest\s*\((?=\s*[\"'`]))\s*"
                   r"(?:new\s+Uri\s*\(\s*)?(?:[\"'`]([^\"'`\n]*)[\"'`])?", re.IGNORECASE)
_VERB = re.compile(r"(get|post|put|patch|delete|head|options)(?:Async|AsJsonAsync|FromJsonAsync"
                   r"|StringAsync|StreamAsync|ByteArrayAsync|ForObject|ForEntity|Form|_json)?",
                   re.IGNORECASE)
_CLIENT = re.compile(r"\w*(?:client|agent|mvc)\d*|api|axios|http|request|supertest|rest\w*|cy",
                     re.IGNORECASE)
_NOT_HTTP = re.compile(r"redis|cache|storage|s3|blob|db|mongo|query|dynamo", re.IGNORECASE)
_DOUBLE = re.compile(r"mock(?!mvc)|fake|stub|spy|nock|respx|responses|httpretty|httpserver|wiremock"
                     r"|msw", re.IGNORECASE)
_VERIFY = re.compile(r"\b(?:when|verify|stubFor|every|coEvery|given|willReturn|doReturn)\s*\(\s*\Z")
_REF = re.compile(r"(REQ|NFR)(?=[-_]\d{4})")
_NAMED_METHOD = re.compile(r"(?:\w+\s*\.\s*)?(?:Http)?Method\s*\.?\s*"
                           r"(Get|Post|Put|Patch|Delete|Head|Options)\b", re.IGNORECASE)

UNSURE_CALL = "non è chiaro se un test fa questa richiesta"
UNSURE_TEST = "la richiesta non sta in un test che gira di sicuro"
UNSURE_METHOD = "il metodo della richiesta non è scritto"
UNSURE_HOST = "la richiesta va a un altro host o a un indirizzo di base calcolato"
UNSURE_PATH = "il percorso della richiesta è calcolato"


@dataclass(frozen=True)
class Request:
    method: str | None  # `None`: non si capisce
    segments: tuple[str, ...] | None  # `ANY` dentro un segmento: calcolato; `None`: tutto
    where: str
    doubt: str  # perche non e certa, vuoto se lo e


@dataclass
class _Call:
    method: str | None
    address: str | None
    at: int  # riga (Python) o posizione dopo la parentesi, dove si lega al test
    line: int
    doubt: str = ""


def read(label: str, text: str) -> list[Request] | None:
    """Le richieste di un file, `None` se non si puo analizzare."""
    if testsrc.read(text, label) is None:
        return None
    text = _REF.sub("REF", text)  # restano solo gli ID messi qui: legano ogni richiesta al test
    python = label.endswith(".py")
    calls = list(_python(text) if python else _others(label, text))
    marked = [call for call in calls if not call.doubt][:MAX_MARKED]
    live, _ = livetests.read((_mark_python if python else _mark_others)(text, marked), label)
    alive = {name for test in live or () for name in test.ids}
    sure = {id(call) for number, call in enumerate(marked) if f"REQ-{number:04}" in alive}
    elsewhere = any(_far(match[1]) for match in _BASE.finditer(text))
    out = []
    for call in calls:
        doubt = call.doubt or ("" if id(call) in sure else UNSURE_TEST)
        segments = None
        if call.address is not None:
            segments, reason = _segments(call.address)
            doubt = doubt or reason
            if elsewhere and not _REMOTE.match(call.address):
                doubt = doubt or UNSURE_HOST
            if segments is None and call.method is None:
                continue  # una stringa qualunque
        out.append(Request(call.method, segments, f"{label}:{call.line}", doubt or (
            UNSURE_METHOD if call.method is None else UNSURE_PATH if segments is None else "")))
    return out


def _segments(text: str) -> tuple[tuple[str, ...] | None, str]:
    """(segmenti del percorso o `None`, dubbio) di un indirizzo."""
    if len(text) > MAX_PATH_CHARS or "\n" in text or " " in text:
        return None, UNSURE_PATH
    doubt = ""
    remote = _REMOTE.match(text)
    if remote:
        doubt = "" if _LOCAL.fullmatch(remote[1]) else UNSURE_HOST
        text = text[remote.end():] or "/"
    elif text.startswith(ANY + "/"):  # `${base}/orders`
        doubt, text = UNSURE_HOST, text[1:]
    path = re.split(r"[?#]", text, maxsplit=1)[0]
    if not path.startswith("/"):
        if not path or ANY in path.partition("/")[0]:
            return None, UNSURE_PATH
        doubt = doubt or UNSURE_CALL  # relativo: `dict.get("orders")` ha la stessa forma
    return tuple(path.strip("/").split("/")), doubt


def _far(base: str | None) -> bool:
    """Se un indirizzo di base e calcolato o di un altro host; `GET` o `/v1` non sono indirizzi."""
    remote = _REMOTE.match(base) if base else None
    return base is None or remote is not None and not _LOCAL.fullmatch(remote[1])


def _http(name: str) -> bool:
    return _CLIENT.fullmatch(name) is not None and _NOT_HTTP.search(name) is None


# ---------------------------------------------------------------- Python

_MAKERS = {"TestClient", "Client", "AsyncClient", "APIClient", "Session", "test_client",
           "AsyncTestClient", "RequestsClient"}
_PERCENT = re.compile(r"%[a-z]|\{[^}]*\}")


def _mark_python(text: str, calls: list[_Call]) -> str:
    lines = text.split("\n")
    for number, call in enumerate(calls):
        lines[call.at - 1] += f"  # REQ-{number:04}"
    return "\n".join(lines)


def _template(node, constants: dict[str, str | None]) -> str | None:
    """Il testo di una stringa, con `ANY` al posto delle parti calcolate."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.JoinedStr):
        parts = [_template(n.value if isinstance(n, ast.FormattedValue) else n, constants)
                 for n in node.values]
        return "".join(ANY if p is None else p for p in parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        text = _template(node.left, {})
        return None if text is None else _PERCENT.sub(ANY, text)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        parts = []
        while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts.append(node.right)
            node = node.left
            if len(parts) > MAX_PIECES:
                return None
        texts = [None if isinstance(p, ast.BinOp) else _template(p, constants)
                 for p in (node, *reversed(parts))]
        return None if set(texts) == {None} else "".join(ANY if t is None else t for t in texts)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format"):
        text = _template(node.func.value, {})
        return None if text is None else _PERCENT.sub(ANY, text)
    return None


def _made(node) -> bool:
    """Se l'espressione crea un cliente HTTP: `TestClient(app)`, `app.test_client()`."""
    return isinstance(node, ast.Call) and (getattr(node.func, "attr", None)
                                           or getattr(node.func, "id", None)) in _MAKERS


def _python(text: str) -> Iterator[_Call]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(text)  # `testsrc.read` lo ha gia analizzato
    constants: dict[str, str | None] = {}
    clients: set[str] = set()
    for node in ast.walk(tree):
        pairs = []
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, ast.withitem):
            pairs = [(node.optional_vars, node.context_expr)]
        for target, value in pairs:
            name = _dotted(target)
            if name and _made(value):
                clients.add(name)
            elif name:  # due valori per lo stesso nome: non si sa quale vale
                constants[name] = None if name in constants else _template(value, {})
    stack: list[tuple[ast.AST, int]] = [(tree, 0)]
    while stack:
        node, depth = stack.pop()
        address = _template(node, {})
        if address is not None:
            yield _Call(None, address, node.lineno, node.lineno, UNSURE_CALL)
            continue
        children = list(ast.iter_child_nodes(node))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            depth += 1
        elif isinstance(node, ast.Call):
            call, used = _python_call(node, depth, constants, clients)
            if call is not None:
                yield call
            children = [c for c in children if c is not used and getattr(c, "value", c) is not used]
        stack.extend((child, depth) for child in children)


def _python_call(node: ast.Call, depth: int, constants, clients: set[str]
                 ) -> tuple[_Call | None, ast.AST | None]:
    """(la richiesta, il nodo dell'indirizzo gia letto) di una chiamata."""
    if not isinstance(node.func, ast.Attribute):
        return None, None
    holder = _dotted(node.func.value) or ""
    name = holder.rpartition(".")[2]
    verb = _VERB.fullmatch(node.func.attr)
    given = {k.arg: k.value for k in node.keywords}
    args = list(node.args)
    if not verb and node.func.attr != "request":
        return None, None
    if verb:
        method = verb[1].upper()
    else:
        value = _template(given.get("method") or (args.pop(0) if args else None), constants)
        method = value.upper() if value and value.upper() in METHODS else None
    address = given.get("url") or given.get("path") or (args[0] if args else None)
    if _DOUBLE.search(holder):
        return None, address
    known = (holder in clients or _made(node.func.value) or name in ("requests", "httpx")
             or "client" in name.lower() and _http(name))
    text = _template(address, constants)
    if not known:
        doubt = UNSURE_CALL
        if text is None:
            return None, None
    else:
        # una funzione dentro un test puo non essere mai chiamata
        doubt = UNSURE_TEST if depth != 1 else ""
    return _Call(method, text, node.end_lineno, node.lineno, doubt), address


# ---------------------------------------------------------------- altri linguaggi

_CALLED = re.compile(r"(@\s*)?(?<![\w$])([A-Za-z_$][\w$]*)\s*(?:<[^()<>]{0,80}>\s*)?\(")
_COMPUTED = {"js": re.compile(r"\$\{([^}]*)\}"), "cs": re.compile(r"\{([^}]*)\}"),
             "other": re.compile(r"\$\{([^}]*)\}|\$\w+|\{[^}]*\}|%[a-z]")}
_WRAPPER = re.compile(r"(?:new\s+)?(?:fmt\s*\.\s*Sprintf|String\s*\.\s*format|URI\s*\.\s*create"
                      r"|Uri|URL)\s*\(")
_PLUS = re.compile(r"[+()\[\]{}]")
_KEY = re.compile(r"(\w+)\s*(:)?\s*")
_FUNCTION = re.compile(r"(?:async\s*)?(?:function\b|\([^()]{0,200}\)\s*(?::[^=]{0,80})?=>"
                       r"|[\w$]+\s*=>)")
# posizione del metodo e dell'indirizzo; cio che invia davvero una richiesta costruita a parte
_BUILT = {"request": (0, 1, None), "newrequest": (0, 1, r"\.(?:ServeHTTP|Do|Test)\s*\("),
          "newrequestwithcontext": (1, 2, r"\.(?:ServeHTTP|Do|Test)\s*\("),
          "exchange": (1, 0, None), "httprequestmessage": (0, 1, r"\.Send(?:Async)?\s*\(")}
_OBJECTS = {"fetch", "axios", "inject", "request"}  # `fetch(url, {method})`, `axios({method, url})`


def _mark_others(text: str, calls: list[_Call]) -> str:
    out, last = [], 0
    for at, number in sorted((call.at, number) for number, call in enumerate(calls)):
        out += [text[last:at], f"/*REQ-{number:04}*/"]
        last = at
    return "".join([*out, text[last:]])


def _others(label: str, text: str) -> Iterator[_Call]:
    source = Source(label, text)
    suffix = "." + label.rpartition(".")[2]
    kind = "js" if suffix in testsrc.JS else "cs" if suffix == ".cs" else "other"
    apps = {m[1] for m in _JS["bind"].finditer(source.code)} if kind == "js" else set()
    used: list[tuple[int, int]] = []
    for match in _CALLED.finditer(source.code):
        found = None if match[1] else _call(source, match, kind, apps)
        if found is None:
            continue
        call, (start, end) = found
        used.append((start, end))
        if call is not None:
            yield call
    read = 0
    for at, token in source.literals.items():  # le stringhe rimaste, in ordine
        while read < len(used) and used[read][1] <= at:
            read += 1
        if read < len(used) and used[read][0] <= at:
            continue
        value = _literal(source, at, kind)
        if value and source.code[source.skip(at + len(token)):][:1] == "+":
            value += ANY
        if value and (value[0] == "/" or value.startswith(ANY + "/") or _REMOTE.match(value)):
            yield _Call(None, value, at, source.lines.number(at), UNSURE_CALL)


def _chain(source: Source, at: int) -> tuple[int, list[str]]:
    """(inizio, nomi) di `a.b().c` che finisce in `at`: `[a, b, c]`."""
    code, names = source.code, []
    while len(names) < MAX_CHAIN:
        while at and code[at - 1].isspace():
            at -= 1
        if at and code[at - 1] == ")" and at - 1 in source.opening:
            at = source.opening[at - 1]
            continue
        end = at
        while at and (code[at - 1].isalnum() or code[at - 1] in "_$"):
            at -= 1
        names.append(code[at:end])
        before = len(code[max(0, at - 200):at].rstrip()) + max(0, at - 200)
        if at == end or not before or code[before - 1] != ".":
            break
        at = before - 1
    return at, names[::-1]


def _call(source: Source, match: re.Match, kind: str, apps: set[str]
          ) -> tuple[_Call | None, tuple[int, int]] | None:
    """(richiesta, estensione dell'indirizzo) della chiamata trovata, `None` se non lo e."""
    code, opened, name = source.code, match.end() - 1, match[2]
    lower, verb = name.lower(), _VERB.fullmatch(name)
    if not (verb or lower in _BUILT or lower in _OBJECTS or name == "uri"):
        return None
    args = source.args(opened)
    if not args:
        return None
    start, names = _chain(source, match.end(2))
    holder = names[-2] if len(names) > 1 else ""
    line, sender = source.lines.number(opened), None
    known = _http(holder) or names[0] in ("given", "RestAssured") or names[0] == "when" != name
    method: str | None = None
    index = 0
    if verb:
        method = verb[1].upper()
        if kind != "js" and len(names) == 1:  # `mvc.perform(get("/orders"))`
            known = re.search(r"\bperform\s*\(\s*\Z", code[max(0, start - 40):start]) is not None
        if kind == "js" and len(args) > 1 and (holder in apps or _FUNCTION.match(code, args[-1])):
            return None, _extent(source, args, 0, opened)  # dichiara una rotta
    elif name == "uri":  # `client.get().uri("/orders")`
        before = _VERB.fullmatch(holder)
        method = before[1].upper() if before else None
        known = len(names) > 2 and _http(names[-3])
    elif code[args[0]] == "{" and lower in _OBJECTS:
        return _from_object(source, args[0], names, line)
    elif lower in ("fetch", "axios"):
        known = len(names) == 1 or holder in ("window", "globalThis")
        method = _option(source, args[1]) if len(args) > 1 else "GET"
    elif lower in _BUILT:
        method_at, index, sender = _BUILT[lower]
        if len(args) <= max(method_at, index):
            return None  # `request(app)`
        method = _method(source, args[method_at])
        known = known or sender is not None and re.search(sender, code) is not None
    else:
        return None
    extent = _extent(source, args, index, opened)
    if any(map(_DOUBLE.search, names)) or _VERIFY.search(code[max(0, start - 40):start]):
        return None, extent
    address = _address(source, *extent, kind)
    if address is None and not known:
        return None
    return _Call(method, address, opened + 1, line, "" if known else UNSURE_CALL), extent


def _extent(source: Source, args: list[int], index: int, opened: int) -> tuple[int, int]:
    return args[index], args[index + 1] if index + 1 < len(args) else source.closing[opened]


def _method(source: Source, at: int) -> str | None:
    value = source.string(at)[0]
    if value is not None:
        return value.upper() if value.upper() in METHODS else None
    named = _NAMED_METHOD.match(source.code, at)
    return named[1].upper() if named else None


def _keys(source: Source, at: int) -> dict[str, int] | None:
    """Le chiavi di un oggetto letterale con la posizione del valore; `None` se non e tutto li."""
    if source.code[at] != "{":
        return None
    out = {}
    for item in source.args(at) or ():
        key = _KEY.match(source.code, item)
        if key is None:
            return None
        out[key[1]] = key.end() if key[2] else item
    return out


def _option(source: Source, at: int) -> str | None:
    """Il metodo nelle opzioni di `fetch`: `GET` se non c'e."""
    keys = _keys(source, at)
    if keys is None:
        return None
    return _method(source, keys["method"]) if "method" in keys else "GET"


def _from_object(source: Source, at: int, names: list[str], line: int):
    keys = _keys(source, at)
    place = None if keys is None else keys.get("url", keys.get("path"))
    if place is None:
        return None
    extent = place, next((item for item in source.args(at) if item > place), source.closing[at])
    known = names[-1] in ("inject", "axios") or len(names) > 1 and _http(names[-2])
    return _Call(_option(source, at), _address(source, *extent, "js"), at, line,
                 "" if known else UNSURE_CALL), extent


def _literal(source: Source, at: int, kind: str) -> str | None:
    """Il testo della stringa in `at`, con `ANY` al posto delle parti calcolate."""
    token = source.literals[at]
    if not 2 < len(token) <= MAX_PATH_CHARS or token[-1] != token[0] or token.startswith('"""'):
        return None
    if kind == "cs" and "$" not in source.code[max(0, at - 2):at] or kind == "js" and token[0] != "`":
        return token[1:-1]
    return _COMPUTED[kind].sub(lambda m: (m.lastindex and source.constants.get(m[1])) or ANY,
                               token[1:-1])


def _address(source: Source, start: int, end: int, kind: str, depth: int = 0
             ) -> str | None:
    """L'indirizzo scritto in `[start, end)`: stringhe, costanti e valori uniti con `+`. `None` se
    e tutto calcolato."""
    code = source.code
    out: list[str] = []
    while start < end and len(out) <= MAX_PIECES:
        start = source.skip(start)
        first = start
        while code[start:start + 1] in ("$", "@"):
            start += 1
        plus = start
        while (match := _PLUS.search(code, plus, end)) is not None and match[0] != "+":
            plus = source.closing.get(match.start(), end) + 1
        stop = match.start() if match else end
        if start in source.literals:
            text = _literal(source, start, kind)
            whole = not code[start + len(source.literals[start]):stop].strip(" \t\r\n,")
            out.append(text if text is not None and whole else ANY)
        elif (wrapper := _WRAPPER.match(code, first, stop)) and depth < 3 and (
                args := source.args(wrapper.end() - 1)):
            inner = _extent(source, args, 0, wrapper.end() - 1)
            out.append(_address(source, *inner, kind, depth + 1) or ANY)
        else:
            name = code[first:stop].strip(" \t\r\n,")
            out.append("http://localhost" if name.endswith(".URL") else
                       source.constants.get(name) or ANY)
        start = stop + 1
    return None if set(out) <= {ANY} else "".join(out)
