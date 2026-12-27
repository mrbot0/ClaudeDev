"""Nomi pubblici del sorgente senza un corrispondente nella destinazione (decisioni Q1, Q2 e Q4).

Si abbinano prima i nomi identici, poi quelli uguali tra stili (`load_user`, `loadUser`, `LoadUser`), se la
coppia e una sola nelle due parti o in due moduli dallo stesso nome. Cio che resta da entrambe le parti e
`SYMBOL_AMBIGUOUS` finche una rinomina dichiarata non lo risolve. Una funzione non si abbina a un tipo.
Python si legge con `apisurface`; in JavaScript e TypeScript ogni `export` si riconosce per intero o si
dichiara non letto. Un nome importato e riesportato conta una volta, dove e definito; con un altro nome,
o da fuori della cartella, conta da solo. Metodi e comportamento non si confrontano."""

import posixpath
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from avt import apisurface, importrules, inputs, options, portorder, repoindex, testsrc
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails, clip

_ID = r"[A-Za-z_$][\w$]*"
_END = r"[ \t]*(?:;|\r?\n|\Z)"
_EXPORT = re.compile(r"(?<![\w$.])export(?![\w$])\s*")
_DECLARED = re.compile(
    r"(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
    r"(?:function(?:\s*\*\s*|\s+)|(?:class|interface|type|namespace|module|enum|const\s+enum)\s+)"
    rf"(?!(?:extends|implements)\b)({_ID})")
_VARIABLE = re.compile(rf"(?:declare\s+)?(?:const|let|var)\s+({_ID})")
_LIST = re.compile(r"(?:type\s+)?\{([^{}]*)\}\s*(from\b\s*)?")
_ITEM = re.compile(rf"(?:type\s+)?({_ID})(?:\s+as\s+({_ID}))?")
_STAR = re.compile(rf"(?:type\s+)?\*\s*(?:as\s+({_ID})\s+)?from\b\s*")
_NAMED = re.compile(rf"(?:default\s+|=\s*)({_ID}){_END}")
_IMPORT = re.compile(rf"import\s+({_ID})\s*=")
_COMMON = re.compile(r"(?<![\w$.])(module\s{0,9}\.\s{0,9})?exports(?![\w$])")
_COMMON_MEMBER = re.compile(rf"\s*\.\s*({_ID})(\s*=(?!=))?")
# `.a[b] ??=` e ogni altra assegnazione a un membro, non `==`, `<=`, `=>`
_ASSIGNED = re.compile(rf"(?:\s*\.\s*{_ID}|\s*\[[^\[\]]*\])+\s*"
                       r"(?:\*\*|<<|>>>?|&&|\|\||\?\?|[-+*/%&|^])?=(?![=>])")
_GLOBAL = re.compile(r"(?<![\w$.])(?:window|globalThis|global|self|this)(?=\s*[.\[])")
_COMMON_OBJECT = re.compile(r"\s*=\s*\{")
_KEY = re.compile(rf"\s*(?:(?:async|get|set)\s+)?(?:\*\s*)?({_ID})\s*([:,}}(])")
_COMMON_NAME = re.compile(rf"\s*=\s*({_ID}){_END}")
_COMMON_DECLARED = re.compile(rf"\s*=\s*(?:async\s+)?(?:function(?:\s*\*\s*|\s+)|class\s+)(?!extends\b)({_ID})")
_LOCAL = re.compile(rf"(?<![\w$.])(function|class|const|let|var|interface|type|enum)(?:\s|\*)\s*({_ID})")
_NEXT_VARIABLE = re.compile(rf",\s*({_ID})\s*(?:[=:,;]|\r?\n|\Z)")
_IMPORT_WORD = re.compile(r"(?<![\w$.])import(?![\w$])")
_FROM = re.compile(r"(?<![\w$.])from(?![\w$])\s*")
_REQUIRE = re.compile(r"\s*require\s*\(\s*")
_REQUIRED = re.compile(rf"(?<![\w$.])(?:const|let|var)\s*(?:({_ID})|\{{([^{{}}]*)\}})\s*=\s*require\s*\(\s*")
_IS_NAME = re.compile(rf"\s*({_ID})\s*(?=[,;}}]|\r?\n|\Z)")
_BRACKET = re.compile(r"(?<![\w$.])module\s*\[")
_RAW = re.compile(r"^[ \t]*(export\b|module\.exports\b|exports\.)", re.MULTILINE)
_LITERALS = frozenset({"null", "true", "false", "undefined", "this", "async", "function", "class", "new"})


_KINDS = {"function": "funzione", "class": "classe", "enum": "classe", "interface": "tipo", "type": "tipo"}


@dataclass(frozen=True)
class Export:
    kind: str = ""                # "funzione", "classe", "tipo", "valore"; vuoto se non si sa
    spec: str | None = None       # il file da cui viene, se e importato
    original: str = ""            # il suo nome in quel file; "default", o "*" per il modulo intero


@dataclass
class Js:
    names: dict[str, Export] = field(default_factory=dict)
    doubts: list[str] = field(default_factory=list)              # export non letti: riga
    sources: list[tuple[str, str]] = field(default_factory=list)  # `export * from`: (file, riga)
    empty: bool = False           # nessun codice


class _JsReader:
    def __init__(self, text: str) -> None:
        self.text = text
        self.source = testsrc._Source(text, testsrc._C_TOKENS)
        self.code = self.source.code
        self.out = Js(empty=not self.code.strip())
        self.local: dict[str, str] = {}
        for word, name in _LOCAL.findall(self.code):
            kind = _KINDS.get(word, "valore")
            if self.local.get(name, "tipo") == "tipo":  # `interface A` accanto a `class A`: vale la classe
                self.local[name] = kind
        self.imported: dict[str, Export] = {}
        self._imports()

    def doubt(self, position: int) -> None:
        self.out.doubts.append(self._line(position))

    def _line(self, position: int) -> str:
        return f"riga {self.source.number(position)}"

    def put(self, name: str, export: Export) -> None:
        old = self.out.names.get(name)
        if old is None or old.kind == "tipo":
            self.out.names[name] = export

    def spec(self, position: int) -> str | None:
        return self.source.literals.get(position, "")[1:-1] or None

    def origin(self, name: str) -> Export:
        """Da dove viene un nome usato in questo file."""
        return self.imported.get(name) or Export(self.local.get(name, ""))

    def _imports(self) -> None:
        code = self.code
        froms = [(m.start(), m.end()) for m in _FROM.finditer(code)]
        words = [(m.start(), m.end()) for m in _IMPORT_WORD.finditer(code)]
        at = 0
        for i, (_, start) in enumerate(words):
            limit = words[i + 1][0] if i + 1 < len(words) else len(code)
            while at < len(froms) and froms[at][0] < start:
                at += 1
            if at < len(froms) and froms[at][0] < limit and (spec := self.spec(froms[at][1])):
                self._clause(code[start:froms[at][0]], spec)
        for match in _REQUIRED.finditer(code):
            spec = self.spec(match.end())
            if spec and match[1]:
                self.imported[match[1]] = Export("", spec, "default")
            elif spec:
                for item in match[2].split(","):
                    old, _, new = (part.strip() for part in item.partition(":"))
                    self.imported[new or old] = Export("", spec, old)

    def _clause(self, clause: str, spec: str) -> None:
        """`a, { b, c as d }` e `* as e` di un import."""
        outer, _, inner = clause.partition("{")
        for item in inner.partition("}")[0].split(","):
            if parts := _ITEM.fullmatch(item.strip()):
                self.imported[parts[2] or parts[1]] = Export("", spec, parts[1])
        for item in outer.split(","):
            words = item.split()
            if words[:1] == ["type"] and len(words) > 1:
                del words[0]
            if words[:2] == ["*", "as"] and len(words) == 3:
                self.imported[words[2]] = Export("", spec, "*")
            elif len(words) == 1:
                self.imported[words[0]] = Export("", spec, "default")

    # -- export di ES

    def exports(self) -> None:
        code = self.code
        found = list(_EXPORT.finditer(code))
        for i, match in enumerate(found):
            at = match.end()
            limit = found[i + 1].start() if i + 1 < len(found) else len(code)
            if declared := _DECLARED.match(code, at):
                word = re.search(r"function|class|interface|type|enum|namespace|module", declared[0])[0]
                self.put(declared[1], Export(_KINDS.get(word, "valore")))
            elif variable := _VARIABLE.match(code, at):
                names, sure = _more_variables(code, variable.end(), limit)
                for name in (variable[1], *names):
                    self.put(name, Export("valore"))
                if not sure:
                    self.doubt(match.start())
            elif star := _STAR.match(code, at):
                if star[1]:
                    self.put(star[1], Export("valore"))
                else:
                    self._source(star.end(), match.start())
            elif listed := _LIST.match(code, at):
                self._list(listed, match.start())
            elif (named := _NAMED.match(code, at) or _IMPORT.match(code, at)) and named[1] not in _LITERALS:
                self.put(named[1], self.origin(named[1]))
            else:
                self.doubt(match.start())

    def _source(self, at: int, position: int) -> None:
        """I nomi stanno in un altro file: se e un pacchetto non si conoscono."""
        spec = self.spec(at)
        if spec and spec.startswith("."):
            self.out.sources.append((spec, self._line(position)))
        else:
            self.doubt(position)

    def _list(self, listed: re.Match, position: int) -> None:
        spec = self.spec(listed.end()) if listed[2] else None
        for item in filter(None, map(str.strip, listed[1].split(","))):
            parts = _ITEM.fullmatch(item)
            if parts is None or listed[2] and spec is None:
                self.doubt(position)
                continue
            name = parts[1] if parts[2] in (None, "default") else parts[2]
            if name == "default":
                self._source(listed.end(), position) if listed[2] else self.doubt(position)
            else:
                self.put(name, Export("", spec, parts[1]) if spec else self.origin(parts[1]))

    # -- CommonJS

    def common(self) -> None:
        uses = list(_COMMON.finditer(self.code))
        for i, match in enumerate(uses):
            self._use(match, uses[i + 1].start() if i + 1 < len(uses) else len(self.code))
        for match in _BRACKET.finditer(self.code):  # `module["exports"]`
            self.doubt(match.start())

    def _use(self, match: re.Match, limit: int) -> None:
        """Una assegnazione a `exports` o `module.exports`; ogni altro uso di `exports` e un dubbio."""
        code, at = self.code, match.end()
        if member := _COMMON_MEMBER.match(code, at):
            if member[2]:
                self.put(member[1], self._value(member.end()))
            elif _ASSIGNED.match(code, at):  # `exports.a ??= f`, `exports.a.b = f`
                self.doubt(match.start())
            return
        if match[1]:
            if opened := _COMMON_OBJECT.match(code, at):
                if (keys := self._keys(opened.end(), limit)) is not None:
                    for name, export in keys:
                        self.put(name, export)
                    return
            elif declared := _COMMON_DECLARED.match(code, at):
                self.put(declared[1], Export("classe" if "class" in declared[0].split() else "funzione"))
                return
            elif (named := _COMMON_NAME.match(code, at)) and named[1] not in _LITERALS:
                self.put(named[1], self.origin(named[1]))
                return
        self.doubt(match.start())

    def globals(self) -> None:
        """Le assegnazioni che creano nomi globali, o con `this` esportati: solo un dubbio."""
        code, at, depth = self.code, 0, 0
        for match in _GLOBAL.finditer(code):
            depth += code.count("{", at, match.start()) - code.count("}", at, match.start())
            at = match.start()
            if match[0] == "this" and depth or match[0] == "self" and "self" in self.local:
                continue
            if _ASSIGNED.match(code, match.end()):
                self.doubt(at)

    def _value(self, at: int) -> Export:
        """Cio che si assegna a un nome esportato."""
        if required := _REQUIRE.match(self.code, at):
            return Export("", self.spec(required.end()), "default")
        name = _IS_NAME.match(self.code, at)
        return self.origin(name[1]) if name and name[1] not in _LITERALS else Export("valore")

    def _keys(self, start: int, limit: int) -> list[tuple[str, Export]] | None:
        """Le chiavi dell'oggetto che si apre prima di `start`; `None` se una non e un nome, o se non si
        chiude prima di `limit`."""
        code = self.code
        out = []
        depth = 1
        key = True  # qui comincia una voce
        at = start
        while at < limit:
            if key and not code[at].isspace() and code[at] != "}":
                match = _KEY.match(code, at)
                if match is None:
                    return None
                out.append((match[1], self._value(match.end()) if match[2] == ":" else
                            Export("funzione") if match[2] == "(" else self.origin(match[1])))
                key, at = False, match.start(2)
                continue
            if code[at] in "([{":
                depth += 1
            elif code[at] in ")]}":
                depth -= 1
                if not depth:
                    return out
            elif code[at] == "," and depth == 1:
                key = True
            at += 1
        return None

    def read(self) -> Js:
        self.exports()
        self.common()
        self.globals()
        for match in _RAW.finditer(self.text):  # cio che la divisione del testo ha preso per una stringa
            if self.code[match.start(1)] != self.text[match.start(1)]:
                self.doubt(match.start(1))
        self.out.doubts = list(dict.fromkeys(self.out.doubts))
        return self.out


def read_js(text: str) -> Js:
    return _JsReader(text).read()


def _more_variables(code: str, start: int, limit: int) -> tuple[list[str], bool]:
    """(gli altri nomi di `const a = 1, b = 2`, si sono letti tutti): le virgole fuori da ogni parentesi,
    fino a `;`, alla fine dell'istruzione o al prossimo `export`. `<` attaccato a un nome, o dopo `=`,
    `(`, `:`, apre gli argomenti di un tipo."""
    out = []
    depth = angle = 0
    last = ""
    sure = True
    for at in range(start, limit):
        char = code[at]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif depth == 0 and char == "<" and at and (code[at - 1].isalnum() or code[at - 1] in "_$" or last in "=(:,"):
            angle += 1
        elif depth == 0 and char == ">" and angle and last != "=":
            angle -= 1
        if depth < 0 or (depth == angle == 0 and (char == ";" or char == "\n" and last not in "=,"
                                                  and not code[at:at + 200].lstrip().startswith(","))):
            break
        if depth == angle == 0 and char == ",":
            if match := _NEXT_VARIABLE.match(code, at):
                out.append(match[1])
            else:
                sure = False  # `const a = 1, { b } = x`
        if not char.isspace():
            last = char
    return out, sure and angle == 0


@dataclass(frozen=True)
class Symbol:
    file: str
    name: str
    sure: bool = True  # falso per un nome Python che puo non essere interfaccia (variabile, import)
    kind: str = ""     # come `Export.kind`, o "variabile"

    @property
    def key(self) -> str:
        return self.name.replace("_", "").lower()


def _fits(one: str, other: str) -> bool:
    """Un `interface` o un `type` corrisponde a una classe, non a una funzione o a un valore."""
    return "tipo" not in (one, other) or not {one, other} & {"funzione", "valore"}


class _Side:
    """Una delle due parti: i simboli e cio che non si e letto."""

    def __init__(self, root: Path, label: str, entries: dict, unseen: list[Detail], source: bool) -> None:
        self.scope = portorder.scope(root, label, entries, unseen)
        self.label, self.entries, self.source = label, entries, source
        self._offered: dict[str, set[str]] = {}
        self.symbols: list[Symbol] = []
        self.silent: list[str] = []
        modules: list[apisurface.Module] = []
        self.js: dict[str, Js] = {}
        for name, entry in self.scope.files.items():
            if entry["language"] == "python":
                try:
                    modules.append(apisurface.read_module(root / name, name))
                except ValueError as exc:
                    self.scope.unread.append(name)
                    self._warn("FILE_SKIPPED", str(exc), name)
            else:
                try:
                    self.js[name] = read_js((root / name).read_bytes().decode("utf-8-sig", errors="replace"))
                except OSError as exc:
                    self.js[name] = Js(doubts=[exc.strerror or type(exc).__name__])
        self._python(modules)
        # file -> quelli di cui riesporta tutto
        self.stars = {name: [t for spec, _ in js.sources
                             if (t := repoindex.resolve_js(spec, name, self.entries)) in self.js]
                      for name, js in self.js.items()}
        for name, js in self.js.items():
            self._js(name, js)
        self.by_name: dict[str, list[Symbol]] = defaultdict(list)
        for symbol in self.symbols:
            self.by_name[symbol.name].append(symbol)

    def _warn(self, code: str, message: str, file: str) -> None:
        """Un motivo per cui la parte non e letta tutta."""
        self.scope.details.append(Detail(code, "warning", message, clip(file)))

    # -- Python

    def _python(self, modules: list[apisurface.Module]) -> None:
        package = apisurface.Package(self.label, modules)
        public = {id(m): m.public() for m in modules}
        places = {key: set(names) for key, names in public.items()}
        links: set[tuple[str, int]] = set()
        for module in modules:
            before = len(self.symbols)
            ghosts = []
            for name in public[id(module)]:
                entry = module.names.get(name)
                if entry is None:
                    if package.submodule(module, name) is None and not module.open:
                        ghosts.append(name)
                    continue
                found = package.follow(module, entry)
                if isinstance(found, tuple) and found[1] is not entry and entry.kind == "import":
                    home, target = found
                    mark = (name, id(target))
                    if home.names.get(name) is target and name in places[id(home)] or mark in links:
                        continue  # conta dove e definito
                    links.add(mark)
                symbol = self._symbol(module, name, entry, found)
                if symbol:
                    self.symbols.append(symbol)
            if module.open or ghosts:
                why = ("import *, __getattr__, __all__ calcolato o nomi creati a esecuzione" if module.open
                       else f"in __all__ ma non definiti: {importrules._examples(ghosts)}")
                self._warn("EXPORT_NOT_READ", f"Nomi pubblici che non si leggono, vanno controllati a mano: {why}",
                           module.label)
            elif len(self.symbols) == before and not module.package:
                self.silent.append(module.label)

    @staticmethod
    def _symbol(module: apisurface.Module, name: str, entry: apisurface.Entry, found) -> Symbol | None:
        explicit = module.exported is not None
        if isinstance(found, apisurface.Module):  # i nomi di un modulo si contano nel modulo
            return None if name == posixpath.basename(found.key) else Symbol(module.label, name, explicit)
        if found is None or isinstance(found, apisurface.Beyond):
            spec = entry.link[0] or ""
            if apisurface._is_standard(entry) and not explicit:
                return None  # `import os` in un `__init__.py`
            return Symbol(module.label, name, explicit or spec.startswith("."))
        target = found[1]
        if target.kind == "classe":
            return Symbol(module.label, name, True, "classe")
        if target.kind != "variabile":
            return Symbol(module.label, name, True, "funzione")
        return Symbol(module.label, name, explicit or target.maker, "variabile")

    # -- JavaScript e TypeScript

    def _js(self, file: str, js: Js) -> None:
        lost = [line for spec, line in js.sources if repoindex.resolve_js(spec, file, self.entries) not in self.js]
        doubts = [*js.doubts, *lost]
        if doubts:
            self._warn("EXPORT_NOT_READ", "Export in una forma non letta, o da un file fuori dalla cartella: i nomi "
                       f"vanno controllati a mano: {importrules._examples(doubts)}", file)
        for name, export in js.names.items():
            kind = export.kind
            if export.spec:
                target = repoindex.resolve_js(export.spec, file, self.entries)
                if target in self.js and target != file:
                    if export.original in (name, "default") and name in self._exports(target):
                        continue  # conta dove e definito
                    there = self.js[target].names.get(export.original)
                    kind = there.kind if there else ""
            self.symbols.append(Symbol(file, name, True, kind))
        if not js.names and not doubts and not js.sources and not js.empty:
            if self.entries[file].get("imports"):
                self.silent.append(file)
            else:
                # nella destinazione non toglie nulla a cio che si cerca: solo un avviso
                (self.scope.details if self.source else self.scope.notes).append(Detail(
                    "NO_SYMBOLS", "warning", "File senza export e senza import: se crea nomi globali, controllali "
                    "a mano", clip(file)))

    def _exports(self, file: str) -> set[str]:
        """I nomi esportati da `file`, anche con `export *` da un altro file della cartella."""
        if file not in self._offered:
            names = self._offered[file] = set()
            seen, stack = {file}, [file]
            while stack:
                here = stack.pop()
                if here != file and here in self._offered:
                    names |= self._offered[here]
                    continue
                names.update(self.js[here].names)
                for target in self.stars[here]:
                    if target not in seen:
                        seen.add(target)
                        stack.append(target)
        return self._offered[file]

    # -- ricerca

    def module(self, symbol: Symbol) -> str:
        """Il modulo di un simbolo, reso uguale tra stili e relativo alla cartella."""
        if symbol.file == self.label:
            return ""
        inner = symbol.file[len(self.label) + 1:] if self.label else symbol.file
        parts = posixpath.splitext(inner)[0].split("/")
        if parts[-1] in ("__init__", "index"):
            parts.pop()
        return "/".join(re.sub(r"[_-]", "", p).lower() for p in parts)

    @property
    def single(self) -> bool:
        return self.label in self.entries

    def find(self, reference: str) -> tuple[list[Symbol], bool]:
        """(simboli indicati da `nome` o `file:nome`, il file esiste ma sta fuori da questa parte). Il
        file e relativo alla cartella indicata, a quella che contiene il file indicato, o alla radice."""
        file, _, name = reference.rpartition(":")
        found = self.by_name.get(name, [])
        if not file:
            return list(found), False
        bases = [self.label, "", *([posixpath.dirname(self.label)] if self.single else [])]
        places = {posixpath.normpath(posixpath.join(base, file)) for base in bases}
        known = [p for p in places if p in self.entries]
        return ([s for s in found if s.file in places],
                bool(known) and not any(portorder.inside(p, self.label) for p in known))


def _read_renames(root: Path, arg: str) -> dict[str, str]:
    _, text = inputs.read_text(root, arg, label="--renames", missing_code="INPUT_NOT_FOUND", errors="strict")
    data = options.parse_yaml_map(text, "--renames")
    for old, new in data.items():
        if not all(isinstance(v, str) and v.strip() for v in (old, new)):
            raise AvtError("INPUT_INVALID", f"--renames: la voce {clip(old)} deve avere la forma "
                           "vecchio: nuovo, con due nomi (tra virgolette se YAML li legge come altro)", "fail")
    return data


def _names(symbols: list[Symbol]) -> str:
    return importrules._examples([f"{s.file}:{s.name}" for s in symbols])


class _Match:
    def __init__(self, source: _Side, target: _Side) -> None:
        self.source, self.target = source, target
        self.details = CappedDetails()
        self.used: set[tuple[bool, Symbol]] = set()  # (e del sorgente, simbolo)
        self.count: Counter = Counter()

    def missing(self, symbol: Symbol, note: str = "") -> None:
        """Con una destinazione letta solo in parte il simbolo puo esserci: avviso, non errore."""
        self.count["missing"] += 1
        sure = self.target.scope.complete
        self.details.add(Detail("SYMBOL_NOT_PORTED", "error" if sure else "warning",
                                f"{clip(symbol.name)}: {note or 'nessun simbolo corrispondente'}"
                                + ("" if sure else " nella parte letta"), clip(symbol.file)))

    def ambiguous(self, sources: list[Symbol], targets: list[Symbol]) -> None:
        self.count["ambiguous"] += 1
        old, new = sources[0], targets[0]
        self.details.add(Detail("SYMBOL_AMBIGUOUS", "warning",
                                f"Nomi che si equivalgono: {_names(sources)} e {_names(targets)}. Dichiara le "
                                "coppie in --renames, una riga ciascuna, in questa forma: "
                                f"{clip(old.file)}:{clip(old.name)}: {clip(new.file)}:{clip(new.name)}",
                                clip(old.file)))

    def renames(self, pairs: dict[str, str]) -> None:
        for old, new in pairs.items():
            (here, outside), (there, _) = self.source.find(old), self.target.find(new)
            if not here and (outside or self.source.single and ":" not in old):
                self.details.add(Detail("RENAME_IGNORED", "warning",
                                        f"{clip(old)} non riguarda --source: riga ignorata", "--renames"))
            elif not here:
                sure = self.source.scope.complete
                self.invalid(f"{clip(old)} non esiste nel sorgente" + ("" if sure else " letto"), sure)
            elif len(here) > 1 or len(there) > 1:
                self.ambiguous(here, there or here)
            elif (True, here[0]) in self.used or there and (False, there[0]) in self.used:
                self.invalid(f"{clip(old)}: {clip(new)} usa un simbolo gia abbinato da un'altra riga", True)
            elif not there:
                self.missing(here[0], f"dichiarato come {clip(new)}, che non esiste")
            elif not _fits(here[0].kind, there[0].kind):
                self.missing(here[0], f"dichiarato come {clip(new)}, che e solo un tipo da una delle due parti")
            else:
                self.count["matched"] += 1
                self.count["renamed"] += 1
            self.used.update((True, s) for s in here)
            self.used.update((False, s) for s in there)

    def invalid(self, message: str, sure: bool) -> None:
        self.details.add(Detail("RENAME_INVALID", "error" if sure else "warning", message, "--renames"))

    def _free(self, source: bool) -> dict[str, list[Symbol]]:
        out = defaultdict(list)
        for symbol in (self.source if source else self.target).symbols:
            if (source, symbol) not in self.used:
                out[symbol.key].append(symbol)
        return out

    def names(self) -> None:
        old, new = self._free(True), self._free(False)
        variables: list[Symbol] = []
        for key, symbols in old.items():
            others = new.pop(key, [])
            wanted = [s for s in symbols if s.sure]
            loose = [s for s in symbols if not s.sure]
            wanted, sure = self.settle(wanted, [s for s in others if s.sure])
            wanted, others = self.settle(wanted, [*sure, *(s for s in others if not s.sure)])
            loose, others = self.settle(loose, others)
            variables += loose
            sources, targets = _fitting(wanted, others)
            if sources:
                self.ambiguous(sources, targets)
            paired = {*sources}, {*targets}
            for symbol in (s for s in wanted if s not in paired[0]):
                self.missing(symbol)
            if not loose:
                for symbol in (s for s in others if s not in paired[1]):
                    self.extra(symbol)
        for symbol in (s for symbols in new.values() for s in symbols):
            self.extra(symbol)
        if variables:
            self.details.add(Detail(
                "SYMBOL_NOT_PORTED", "warning",
                f"{len(variables)} nomi Python senza un corrispondente, che possono non essere interfaccia "
                f"(variabili di modulo, import di altri pacchetti), da valutare: {_names(variables)}"))

    def extra(self, symbol: Symbol) -> None:
        if symbol.sure:
            self.count["extra"] += 1
            self.details.add(Detail("EXTRA_PUBLIC_SYMBOL", "warning",
                                    f"{clip(symbol.name)}: non c'e nel sorgente", clip(symbol.file)))

    def settle(self, sources: list[Symbol], targets: list[Symbol]) -> tuple[list[Symbol], list[Symbol]]:
        """Abbina le coppie uniche, dalla somiglianza piu stretta alla piu larga; restituisce il resto."""
        steps: tuple[Callable[[_Side, Symbol], object], ...] = (
            lambda side, s: (s.name, side.module(s)), lambda side, s: s.name,
            lambda side, s: side.module(s), lambda side, s: None)
        for step in steps:
            if not sources or not targets:
                break
            groups: dict[object, tuple[list[Symbol], list[Symbol]]] = defaultdict(lambda: ([], []))
            for i, (side, symbols) in enumerate(((self.source, sources), (self.target, targets))):
                for symbol in symbols:
                    groups[step(side, symbol)][i].append(symbol)
            done: set[tuple[bool, Symbol]] = set()
            for here, there in groups.values():
                here, there = _fitting(here, there)
                if len(here) == len(there) == 1:
                    done.update(((True, here[0]), (False, there[0])))
                    self.count["matched"] += 1
            sources = [s for s in sources if (True, s) not in done]
            targets = [s for s in targets if (False, s) not in done]
        return sources, targets


def _fitting(sources: list[Symbol], targets: list[Symbol]) -> tuple[list[Symbol], list[Symbol]]:
    """I simboli di ogni parte che possono corrispondere ad almeno uno dell'altra."""
    here, there = {s.kind for s in sources}, {s.kind for s in targets}
    return ([s for s in sources if any(_fits(s.kind, k) for k in there)],
            [s for s in targets if any(_fits(s.kind, k) for k in here)])


def check(root: Path, source: str, target: str, renames: str | None) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) per le due cartelle, o i due file, del progetto in `root`."""
    old = portorder.locate(root, source, "--source", "any")
    new = portorder.locate(root, target, "--target", "any")
    if portorder.inside(old, new) or portorder.inside(new, old):
        raise AvtError("ARGS_INVALID", "--source e --target devono essere due percorsi distinti, nessuno "
                       "dentro l'altro")
    pairs = _read_renames(root, renames) if renames else {}
    entries, unseen = importrules._load(root)
    sides = [_Side(root, label, entries, unseen, label == old) for label in (old, new)]
    match = _Match(*sides)
    for side in sides:
        match.details.extend([*side.scope.details, *side.scope.notes])
        if not side.scope.files:
            match.details.add(Detail("NO_FILES", "warning", "Nessun file letto", clip(side.label)))
        elif side.silent:
            match.details.add(Detail("NO_SYMBOLS", "info", f"{len(side.silent)} file senza nomi pubblici: "
                                     f"{importrules._examples(side.silent)}", clip(side.label)))
    ready = bool(sides[0].symbols and sides[1].scope.files)
    if sides[0].scope.files and not sides[0].symbols:
        match.details.add(Detail("NO_SYMBOLS", "warning", "Il sorgente non ha nomi pubblici da confrontare",
                                 clip(old)))
    if ready:
        match.renames(pairs)
        match.names()
        if not any(match.count[k] for k in ("matched", "ambiguous", "missing")):
            match.details.add(Detail("NO_SYMBOLS", "warning", "Nessun nome abbinato: non c'e nulla di confrontato",
                                     clip(old)))
    complete = (ready and all(s.scope.complete for s in sides) and not match.count["ambiguous"]
                and match.count["matched"])
    status = "fail" if match.details.error_total else "pass" if complete else "not_run"
    extra = {"source_symbols": len(sides[0].symbols), "target_symbols": len(sides[1].symbols),
             **{k: match.count[k] for k in ("matched", "renamed", "missing", "extra", "ambiguous")},
             "unread_source": sorted(sides[0].scope.unread), "unread_target": sorted(sides[1].scope.unread)}
    return status, extra, match.details.result()
