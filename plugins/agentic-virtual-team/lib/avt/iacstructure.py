"""Struttura di un progetto Terraform/OpenTofu (04 §4): versioni fissate, stato remoto protetto,
ambienti separati, etichette obbligatorie, nessun segreto letterale.

Legge l'HCL con un lettore lessicale (stringhe con `${}`, heredoc, commenti, blocchi) e non esegue
`terraform`. Decide solo su valori scritti per intero: un file che non si legge, un valore calcolato
o un altro strumento danno `IAC_NOT_EVALUATED` e tolgono il `pass`."""

import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from avt import inputs
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

MAX_WALK_ENTRIES = 10_000
MAX_TOTAL_BYTES = 10 * 1024 * 1024
DEFAULT_TAGS = "app,environment,owner,cost-center,managed-by"  # le stesse di `cloud-platform`
_SKIP_DIRS = {".git", ".terraform", ".terragrunt-cache", "node_modules"}
_OTHER_TOOLS = {"pulumi.yaml", "pulumi.yml", "cdk.json", "terragrunt.hcl", "ansible.cfg"}
_EXAMPLE_DIRS = {"esempi", "examples", "test", "tests"}  # dentro un modulo: sono radici di prova
_MAX_NESTING = 100  # parentesi dentro un valore
_MAX_LOCALS = 20  # `local.a` che rimanda a `local.b`, e così via


# ---------------------------------------------------------------- lettura dell'HCL

class Token(NamedTuple):
    kind: str  # id, num, str, nl, op
    value: str
    line: int
    computed: bool = False  # stringa con `${...}` o `%{...}`


class Unreadable(Exception):
    pass


_LEX = re.compile(r"(?P<space>[ \t\r\ufeff]+)|(?P<nl>\n)|(?P<comment>(?:#|//)[^\n]*)|(?P<block>/\*.*?(?:\*/|\Z))"
                  r"|(?P<heredoc><<-?(?P<tag>[^\W\d][\w-]*)[ \t]*\n)|(?P<quote>\")|(?P<id>[^\W\d][\w-]*)"
                  r"|(?P<num>\d[\w.]*)|(?P<op>==|!=|<=|>=|=>|&&|\|\||\.\.\.|[-{}\[\]()=:,.?!<>+*/%&|])", re.S)
_IN_TEXT = re.compile(r'[^"\\$%\n]+|\\.|\$\$\{|%%\{|[$%]\{|[$%]|"')
_IN_CODE = re.compile(r'[^"{}]+|["{}]')
_TEMPLATE = re.compile(r"(?<!\$)\$\{|(?<!%)%\{")
_CLOSING = {"{": "}", "[": "]", "(": ")"}


def _string_end(text: str, start: int, line: int) -> int:
    """Fine della stringa aperta prima di `start`, con le interpolazioni annidate."""
    stack, pos = ["text"], start
    while stack:
        match = (_IN_TEXT if stack[-1] == "text" else _IN_CODE).match(text, pos)
        if match is None:
            raise Unreadable(f"stringa non chiusa alla riga {line}")
        piece, pos = match.group(), match.end()
        if piece == '"':
            if stack[-1] == "text":
                stack.pop()
            else:
                stack.append("text")
        elif stack[-1] == "text":
            if piece in ("${", "%{"):
                stack.append("code")
        elif piece == "{":
            stack.append("code")
        elif piece == "}":
            stack.pop()
    return pos


def tokenize(text: str) -> list[Token]:
    out: list[Token] = []
    pos, line = 0, 1
    while pos < len(text):
        match = _LEX.match(text, pos)
        if match is None:
            raise Unreadable(f"carattere inatteso alla riga {line}")
        kind, start_line = match.lastgroup, line
        value, end = match.group(), match.end()
        if kind == "quote":
            end = _string_end(text, end, line)
            value = text[match.end():end - 1]
            out.append(Token("str", value, line, bool(_TEMPLATE.search(value))))
        elif kind == "heredoc" or match.group("tag"):
            closing = re.compile(rf"^[ \t]*{re.escape(match.group('tag'))}[ \t\r]*$", re.M).search(text, end)
            if closing is None:
                raise Unreadable(f"heredoc non chiuso alla riga {line}")
            value = text[end:closing.start()]
            out.append(Token("str", value, line, bool(_TEMPLATE.search(value))))
            end = closing.end()
        elif kind == "block":
            if not value.endswith("*/") or len(value) < 4:
                raise Unreadable(f"commento non chiuso alla riga {line}")
        elif kind not in ("space", "comment"):
            out.append(Token(kind, value, start_line))
        line += text.count("\n", pos, end)
        pos = end
    return out


@dataclass
class Block:
    type: str
    labels: list[str]
    line: int
    file: str
    attrs: dict[str, tuple[int, list[Token]]] = field(default_factory=dict)
    blocks: list["Block"] = field(default_factory=list)

    @property
    def where(self) -> str:
        return f"{self.file}:{self.line}"

    def children(self, kind: str) -> list["Block"]:
        return [b for b in self.blocks if b.type == kind]

    def text(self, name: str) -> str | None:
        return _literal(self.attrs[name][1]) if name in self.attrs else None

    def is_word(self, name: str, word: str) -> bool:
        return name in self.attrs and [t.value for t in self.attrs[name][1]] == [word]


def parse(tokens: list[Token], file: str) -> Block:
    top = Block("", [], 1, file)
    stack = [top]
    index, count = 0, len(tokens)
    while index < count:
        token = tokens[index]
        if token.kind == "nl":
            index += 1
            continue
        if token.value == "}" and token.kind == "op" and len(stack) > 1:
            stack.pop()
            index += 1
            _line_end(tokens, index)
            continue
        if token.kind != "id":
            raise Unreadable(f"riga {token.line} non riconosciuta")
        index += 1
        if index < count and tokens[index][:2] == ("op", "="):
            value, index = _expression(tokens, index + 1, token.line)
            if token.value in stack[-1].attrs:
                raise Unreadable(f"attributo ripetuto alla riga {token.line}")
            stack[-1].attrs[token.value] = (token.line, value)
            continue
        labels = []
        while index < count and tokens[index].kind in ("id", "str"):
            labels.append(tokens[index].value)
            index += 1
        if index >= count or tokens[index][:2] != ("op", "{"):
            raise Unreadable(f"riga {token.line} non riconosciuta")
        index += 1
        block = Block(token.value, labels, token.line, file)
        stack[-1].blocks.append(block)
        stack.append(block)
    if len(stack) > 1:
        raise Unreadable(f"blocco non chiuso, aperto alla riga {stack[-1].line}")
    return top


def _line_end(tokens: list[Token], index: int) -> None:
    if index < len(tokens) and tokens[index].kind != "nl" and tokens[index].value != "}":
        raise Unreadable(f"riga {tokens[index].line} non riconosciuta")


def _expression(tokens: list[Token], index: int, line: int) -> tuple[list[Token], int]:
    """I token fino a fine riga (o alla `}` del blocco), saltando gli a capo dentro le parentesi."""
    out: list[Token] = []
    open_: list[str] = []
    while index < len(tokens):
        token = tokens[index]
        if not open_ and (token.kind == "nl" or (token.kind == "op" and token.value == "}")):
            break
        if token.kind == "op":
            if token.value in _CLOSING:
                open_.append(_CLOSING[token.value])
                if len(open_) > _MAX_NESTING:
                    raise Unreadable(f"troppe parentesi annidate alla riga {token.line}")
            elif token.value in ("}", "]", ")") and (not open_ or open_.pop() != token.value):
                raise Unreadable(f"parentesi non accoppiate alla riga {token.line}")
        out.append(token)
        index += 1
    if open_ or not out:
        raise Unreadable(f"valore incompleto alla riga {line}")
    return out, index


def _literal(tokens: list[Token]) -> str | None:
    """Il testo di un valore che è una sola stringa senza interpolazioni."""
    return tokens[0].value if len(tokens) == 1 and tokens[0].kind == "str" and not tokens[0].computed else None


def _parts(tokens: list[Token], newline: bool) -> list[list[Token]]:
    """I pezzi divisi da `,` (e dagli a capo, con `newline`) fuori da ogni parentesi."""
    out: list[list[Token]] = [[]]
    depth = 0
    for token in tokens:
        if token.kind == "op" and token.value in _CLOSING:
            depth += 1
        elif token.kind == "op" and token.value in ("}", "]", ")"):
            depth -= 1
        if depth == 0 and ((token.kind == "op" and token.value == ",") or (newline and token.kind == "nl")):
            out.append([])
        elif token.kind != "nl" or depth:
            out[-1].append(token)
    return [part for part in out if part]


def _object(tokens: list[Token]) -> dict[str, list[Token]] | None:
    """Le voci di `{ chiave = valore }`; `None` se è un'altra espressione o una chiave è calcolata."""
    if len(tokens) < 2 or tokens[0][:2] != ("op", "{") or tokens[-1][:2] != ("op", "}"):
        return None
    out = {}
    for part in _parts(tokens[1:-1], True):
        key = part[0]
        if key.kind not in ("id", "str") or key.computed or len(part) < 3 or part[1].value not in ("=", ":"):
            return None
        out[key.value] = part[2:]
    return out


# ---------------------------------------------------------------- cartelle

@dataclass
class _Folder:
    """Una cartella con file `.tf`: per Terraform è un modulo solo."""
    path: str  # relativo a `--path`
    first: str = ""
    partial: bool = False
    top: list[Block] = field(default_factory=list)
    cache: dict[str, tuple[set[str], bool]] = field(default_factory=dict)

    def blocks(self, kind: str) -> Iterator[Block]:
        for file in self.top:
            for block in file.blocks:
                if block.type == kind:
                    yield block

    def nested(self, kind: str) -> list[Block]:
        """Blocchi `kind` dentro `terraform {}`."""
        return [b for t in self.blocks("terraform") for b in t.children(kind)]

    def required(self) -> dict[str, tuple[str, int, list[Token]]]:
        return {name: (b.file, line, tokens) for b in self.nested("required_providers")
                for name, (line, tokens) in b.attrs.items()}

    def used(self) -> dict[str, str]:
        """Provider usati e il primo punto in cui compaiono."""
        out: dict[str, str] = {}
        for kind in ("provider", "resource", "data", "ephemeral"):
            for block in self.blocks(kind):
                if not block.labels:
                    continue
                name = block.labels[0] if kind == "provider" else block.labels[0].split("_", 1)[0]
                if kind != "provider" and "provider" in block.attrs:
                    name = block.attrs["provider"][1][0].value
                if name != "terraform":
                    out.setdefault(name, block.where)
        return out

    def local(self, name: str) -> list[Token] | None:
        for block in self.blocks("locals"):
            if name in block.attrs:
                return block.attrs[name][1]
        return None

    def keys(self, tokens: list[Token], depth: int = 0) -> tuple[set[str], bool]:
        """(chiavi, elenco completo) di una mappa: letterale, `local.x` o `merge(...)`."""
        found = _object(tokens)
        if found is not None:
            return {key for key, value in found.items() if _literal(value) != ""}, True  # vuota: manca
        values = [t.value for t in tokens]
        if len(tokens) == 3 and values[:2] == ["local", "."] and depth < _MAX_LOCALS:
            name = values[2]
            if name not in self.cache:
                self.cache[name] = (set(), False)  # un riferimento circolare si ferma qui
                target = self.local(name)
                if target is not None:
                    self.cache[name] = self.keys(target, depth + 1)
            return self.cache[name]
        if values[:2] == ["merge", "("] and values[-1] == ")" and depth < _MAX_LOCALS:
            keys: set[str] = set()
            complete = True
            for part in _parts(tokens[2:-1], False):
                more, known = self.keys(part, depth + 1)
                keys, complete = keys | more, complete and known
            return keys, complete
        return set(), False


# ---------------------------------------------------------------- regole

_BOUND = re.compile(r"\s*(?:(?:=|~>|<=?)\s*)?v?\d")
_REGISTRY = re.compile(r"(?:[\w-]+(?:\.[\w-]+)+(?::\d+)?/)?[\w-]+/[\w-]+/[\w-]+(?://.*)?")
_GIT = re.compile(r"git::|git@|github\.com/|bitbucket\.org/")
_REF = re.compile(r"[?&]ref=([^&]+)")
_FIXED_REF = re.compile(r"[0-9a-f]{40}|(?:[A-Za-z0-9][\w-]{0,30}-v|v)?[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?")
_MAX_REF = 100
_MINIMUM = re.compile(r"\s*(?:(?:=|~>|>=?)\s*)?v?\d")
# che cosa distingue uno stato da un altro: (obbligatori, facoltativi)
_IDENTITY = {"s3": (("bucket", "key"), ()), "gcs": (("bucket",), ("prefix",)),
             "azurerm": (("container_name", "key"), ("storage_account_name",))}
_AZURE = ("azurerm", "azapi", "azurestack")
_SECRET_NAME = re.compile(r"(?i)password|passwd|passphrase|pwd|secret|token|connection[_-]?string"
                          r"|(?:api|access|private|account|shared)[_-]?key")
# un nome che finisce così dice dove sta il segreto o com'è fatto, non qual è
_REFERENCE = re.compile(r"(?:.*(?:[_-]|(?<=[a-z0-9])(?=[A-Z])))?"
                        r"(?i:name|id|arn|ref|from|path|endpoint|url|uri|audience|version|type|ttl"
                        r"|expiration|policy|permission)(?i:s?)", re.S)
# valori di configurazione: `http_tokens = "required"`, `access_token = "minutes"`
_SETTINGS = {"required", "optional", "enabled", "disabled", "seconds", "minutes", "hours", "days"}
# una mappa con questo nome ha password come valori, qualunque sia la chiave: `passwords = { db = "..." }`
_PASSWORD_MAP = re.compile(r"(?i).*(?:passwords|passphrases)", re.S)
# una mappa o un elenco con questo nome contiene segreti: una stringa scritta lì dentro si dichiara
_SECRET_MAP = re.compile(r"(?i)(?:secrets|tokens|credentials|(?:api|access|private|account|shared)[_-]?keys"
                         r"|connection[_-]?strings)\Z")
_ONLY_REFERENCE = re.compile(r"\$\{[\w.\-\[\]* ]+\}")
_SECRET_TEXT = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----"
                          r"""|://[^/\s:@"'$]{1,200}:[^@\s"'$/{]{1,200}@""")


@dataclass
class _Frame:
    opener: str = "{"  # la radice del file si legge come un blocco
    name: str = ""
    value: int | None = None  # dove sta `value` o `default`


def _is_secret(name: str) -> bool:
    return len(name) <= 1000 and bool(_SECRET_NAME.search(name)) and not _REFERENCE.fullmatch(name)


def _is_map(name: str) -> bool:
    return len(name) <= 1000 and bool(_SECRET_MAP.search(name))


def _is_key(tokens: list[Token], index: int, opener: str) -> bool:
    """`tokens[index]` è il nome di un attributo o la chiave di un oggetto: non un ramo di `a ? b : c`."""
    return (opener == "{" and tokens[index].kind in ("id", "str") and index + 1 < len(tokens)
            and tokens[index + 1].kind == "op" and tokens[index + 1].value in ("=", ":")
            and (index == 0 or tokens[index - 1].kind == "nl" or tokens[index - 1].value in ("{", ",")))


def _pairs(tokens: list[Token]) -> dict[int, int]:
    """Posizione di ogni parentesi aperta e della sua chiusura."""
    out: dict[int, int] = {}
    stack: list[int] = []
    for index, token in enumerate(tokens):
        if token.kind == "op" and token.value in _CLOSING:
            stack.append(index)
        elif token.kind == "op" and token.value in ("}", "]", ")") and stack:
            out[stack.pop()] = index
    return out


def _value_end(tokens: list[Token], index: int, pairs: dict[int, int]) -> int:
    while index < len(tokens) and tokens[index].kind != "nl" and not (
            tokens[index].kind == "op" and tokens[index].value in (",", "}", "]", ")")):
        index = pairs.get(index, index) + 1
    return index


def _compared(tokens: list[Token], index: int) -> bool:
    near = tokens[index - 1:index] + tokens[index + 1:index + 2]
    return any(t.kind == "op" and t.value in ("==", "!=") for t in near)


class _Check:
    def __init__(self, base: str, env_dir: str, module_dir: str, tags: list[str]) -> None:
        self.base, self.env_dir, self.module_dir, self.tags = base, env_dir, module_dir, tags
        self.details = CappedDetails()
        self.folders: dict[str, _Folder] = {}
        self.unevaluated = False
        self.providers: dict[str, frozenset[str]] = {}  # provider dei moduli chiamati, per cartella
        self.calling: dict[str, list[str]] = {}

    def error(self, code: str, where: str, message: str) -> None:
        self.details.add(Detail(code, "error", message, clip(where)))

    def unknown(self, where: str, message: str) -> None:
        self.unevaluated = True
        self.details.add(Detail("IAC_NOT_EVALUATED", "warning", message, clip(where)))

    def under(self, path: str, parent: str) -> bool:
        return path.startswith(parent + "/")

    # -------------------------------------------- lettura
    def read(self, rel: str, folder: str, text: str, variables: bool) -> None:
        line, last = 1, 0
        for match in _SECRET_TEXT.finditer(text):
            line, last = line + text.count("\n", last, match.start()), match.start()
            self.error("SECRET_LITERAL", f"{rel}:{line}", "Credenziale scritta nel file")
        owner = None
        if not variables:
            owner = self.folders.setdefault(folder, _Folder(folder, f"{rel}:1"))
        try:
            tokens = tokenize(text)
            top = parse(tokens, rel)
        except Unreadable as exc:
            if owner:
                owner.partial = True
            self.unknown(rel, f"File non leggibile: {exc}")
            return
        self.secrets(rel, tokens)
        for index, token in enumerate(tokens):
            if token.computed and "terraform.workspace" in token.value or (
                    token.value == "terraform"
                    and [t.value for t in tokens[index + 1:index + 3]] == [".", "workspace"]):
                self.unknown(f"{rel}:{token.line}", "terraform.workspace: i workspace condividono stato e permessi e "
                                                    "non separano gli ambienti; verifica a che cosa serve")
                break
        if owner:
            owner.top.append(top)

    def secrets(self, rel: str, tokens: list[Token]) -> None:
        """Un nome da segreto non ha una stringa scritta nel file. `frames` sono i blocchi e gli oggetti
        aperti, per le coppie `name`/`value` e per `variable`/`output`."""
        pairs = _pairs(tokens)
        frames = [_Frame()]
        for index, token in enumerate(tokens):
            if index in pairs:
                frame = _Frame(token.value)
                if token.value == "{" and index > 1 and tokens[index - 1].kind == "str" \
                        and tokens[index - 2].value in ("variable", "output"):
                    frame.name = tokens[index - 1].value
                frames.append(frame)
            elif token.kind == "op" and token.value in ("}", "]", ")") and len(frames) > 1:
                frame = frames.pop()
                if frame.value is not None and (_is_secret(frame.name) or _is_map(frame.name)):
                    self.judge(rel, frame.name, tokens, frame.value, pairs)
            elif _is_key(tokens, index, frames[-1].opener):
                if token.value in ("value", "default"):
                    frames[-1].value = index
                elif token.value == "name" and not frames[-1].name:
                    frames[-1].name = _literal(tokens[index + 2:_value_end(tokens, index + 2, pairs)]) or ""
                elif _is_secret(token.value) or _is_map(token.value):
                    self.judge(rel, token.value, tokens, index, pairs)

    def judge(self, rel: str, name: str, tokens: list[Token], key: int, pairs: dict[int, int]) -> None:
        """Il valore del segreto che comincia a `tokens[key + 2]`. Un oggetto `{ ... }` si salta: le sue voci
        si giudicano ciascuna con il proprio nome. In una mappa di segreti (`secrets = { db = "..." }`) la chiave
        non dice se il valore è un segreto: una stringa scritta lì si dichiara."""
        whole, inside, written = bool(_PASSWORD_MAP.fullmatch(name)), _is_map(name), False
        where, computed = f"{rel}:{tokens[key].line}", False
        end = _value_end(tokens, key + 2, pairs)
        opened: list[list] = []  # [parentesi, "access" o "lookup"; virgole viste]
        index = key + 2
        while index < end:
            token, before = tokens[index], tokens[index - 1]
            if inside and opened and opened[-1][0] == "{" and _is_key(tokens, index, "{") and (
                    _REFERENCE.fullmatch(token.value) or _is_secret(token.value) or _is_map(token.value)):
                index = _value_end(tokens, index + 2, pairs)  # un riferimento, o una voce giudicata da sé
                continue
            if index in pairs:
                if token.value == "{" and tokens[index + 1].value != "for" and not (whole or inside):
                    index = pairs[index] + 1
                    continue
                kind = token.value
                if kind == "[" and (before.kind == "id" and before.value != "in"
                                    or before.kind == "op" and before.value in ("]", ")")):
                    kind = "access"
                elif kind == "(" and before.value == "lookup":
                    kind = "lookup"
                elif kind == "{" and tokens[index + 1].value == "for":
                    kind = "for"
                opened.append([kind, 0])
            elif token.kind == "op" and token.value in ("}", "]", ")") and opened:
                opened.pop()
            elif token.kind == "op" and token.value == "," and opened:
                opened[-1][1] += 1
            elif token.kind == "str" and token.value.strip() and token.value not in _SETTINGS \
                    and not (opened and _is_key(tokens, index, opened[-1][0])) \
                    and not (opened and (opened[-1][0] == "access" or opened[-1] == ["lookup", 1])) \
                    and not _compared(tokens, index):
                if not token.computed and inside and any(k == "{" or k == "[" and not _is_secret(name) for k, _ in opened):
                    written = True
                elif not token.computed and _is_secret(name):
                    self.error("SECRET_LITERAL", where, f"«{clip(name)}» ha un valore scritto nel file: usa un "
                                                        "riferimento al gestore dei segreti")
                    return
                computed = computed or token.computed and not _ONLY_REFERENCE.fullmatch(token.value.strip())
            index += 1
        if written:
            self.unknown(where, f"«{clip(name)}» contiene valori scritti nel file: verifica che non siano segreti")
        elif computed:
            self.unknown(where, f"«{clip(name)}» è composto da più parti: verifica che nessuna sia un segreto "
                                "scritto nel file")

    # -------------------------------------------- versioni
    def versions(self, folder: _Folder, root: bool) -> None:
        required = folder.required()
        for name, (file, line, tokens) in required.items():
            items = _object(tokens)
            value = tokens if items is None else items.get("version")
            where = f"{file}:{line}"
            version = _literal(value) if value else ""
            if version is None:
                self.unknown(where, f"Versione del provider {clip(name)} non leggibile")
            elif not (self.bounded(version) if root else any(_MINIMUM.match(part) for part in version.split(","))):
                self.error("PROVIDER_NOT_PINNED", where, f"Provider {clip(name)}: " + (
                    "la versione deve avere un limite superiore (~> 5.80)" if root
                    else "manca la versione minima (>= 5.80)"))
        used = folder.used()
        if root:
            for name in sorted(self.called(folder) - set(required) - set(used)):
                self.error("PROVIDER_NOT_PINNED", folder.first, f"Provider {clip(name)}: lo usa un modulo chiamato da "
                           "qui, ma l'ambiente non ne fissa la versione in required_providers")
        for name, where in used.items():
            if name not in required:
                self.error("PROVIDER_NOT_PINNED", where, f"Provider {clip(name)} usato e assente da "
                                                         "required_providers")

    @staticmethod
    def bounded(version: str) -> bool:
        return any(_BOUND.match(part) for part in version.split(","))

    def calls(self, folder: _Folder) -> None:
        for block in folder.blocks("module"):
            source = block.text("source")
            name = clip(block.labels[0]) if block.labels else "?"
            if source is None:
                self.unknown(block.where, f"Modulo {name}: source assente o calcolato")
            elif source.startswith(("./", "../")):
                self.local_call(folder, block, name, source)
            elif _REGISTRY.fullmatch(source):
                version = block.text("version") if "version" in block.attrs else ""
                if version is None:
                    self.unknown(block.where, f"Modulo {name}: versione non leggibile")
                elif not self.bounded(version):
                    self.error("MODULE_NOT_PINNED", block.where, f"Modulo {name}: serve version con un "
                                                                 "limite superiore")
            else:
                ref = _REF.search(source) if _GIT.match(source) else None
                if not ref or len(ref.group(1)) > _MAX_REF or not _FIXED_REF.fullmatch(ref.group(1)):
                    self.error("MODULE_NOT_PINNED", block.where, f"Modulo {name}: serve una sorgente Git "
                               "con ref=<versione completa, per esempio v1.2.0, o commit intero>")

    def targets(self, folder: _Folder) -> list[str]:
        """Le cartelle dei moduli locali chiamati da `folder`."""
        out = []
        for block in folder.blocks("module"):
            source = block.text("source") or ""
            target = posixpath.normpath(posixpath.join(folder.path, source))
            if source.startswith(("./", "../")) and target in self.folders:
                out.append(target)
        return out

    def called(self, folder: _Folder) -> frozenset[str]:
        """I provider dei moduli locali chiamati, anche da altri moduli. Ogni cartella si calcola una volta."""
        todo = [(folder.path, False)]
        while todo:
            path, ready = todo.pop()
            if ready:
                self.providers[path] = frozenset().union(*(
                    self.providers.get(t, frozenset()) | set(self.folders[t].required()) | set(self.folders[t].used())
                    for t in self.calling.pop(path)))
            elif path not in self.providers and path not in self.calling:
                self.calling[path] = self.targets(self.folders[path])
                todo.append((path, True))
                for target in self.calling[path]:
                    if target in self.calling:  # Terraform lo rifiuta; qui l'elenco sarebbe incompleto
                        self.error("MODULE_STRUCTURE", self.folders[path].first, f"{clip(path)}: moduli che si "
                                                                                 "chiamano in cerchio")
                    todo.append((target, False))
        return self.providers[folder.path]

    def local_call(self, folder: _Folder, block: Block, name: str, source: str) -> None:
        target = posixpath.normpath(posixpath.join(folder.path, source))
        if target.startswith(".."):
            self.unknown(block.where, f"Modulo {name}: la cartella è fuori da --path")
        elif target not in self.folders:
            self.error("MODULE_STRUCTURE", block.where, f"Modulo {name}: {clip(source)} non contiene file .tf")
        elif self.under(target, self.env_dir):
            self.error("ENVIRONMENTS_NOT_SEPARATED", block.where, f"Modulo {name}: usa un ambiente come "
                                                                  "modulo; sposta il codice comune nei moduli")

    # -------------------------------------------- moduli
    def module(self, folder: _Folder) -> None:
        for kind in ("backend", "cloud"):
            for block in folder.nested(kind):
                self.error("MODULE_STRUCTURE", block.where, "Lo stato si configura negli ambienti, non in un "
                                                            "modulo")
        inside = folder.path[len(self.module_dir) + 1:].split("/")[1:]
        for block in folder.blocks("provider") if _EXAMPLE_DIRS.isdisjoint(inside) else ():
            self.error("MODULE_STRUCTURE", block.where, "Il provider si configura negli ambienti, non in un modulo")
        for kind, needed in (("variable", ("type", "description")), ("output", ("description",))):
            for block in folder.blocks(kind):
                missing = [name for name in needed if name not in block.attrs]
                if missing:
                    self.error("MODULE_STRUCTURE", block.where, f"{kind} «{clip(' '.join(block.labels))}» "
                                                                f"senza {' e '.join(missing)}")

    # -------------------------------------------- stato
    def state(self, folder: _Folder, seen: dict[tuple, str]) -> None:
        backends = folder.nested("backend") + folder.nested("cloud")
        if not backends:
            self.error("STATE_NOT_PROTECTED", folder.first, f"{clip(folder.path)}: nessuno stato remoto")
            return
        block = backends[0]
        kind = block.labels[0] if block.type == "backend" and block.labels else block.type
        if kind == "local":
            self.error("STATE_NOT_PROTECTED", block.where, "Lo stato locale non ha blocco né copie")
            return
        if kind in ("cloud", "remote"):
            spaces = block.children("workspaces")
            identity = [block.text("organization"), spaces[0].text("name") if spaces else None]
        elif kind in _IDENTITY:
            needed, optional = _IDENTITY[kind]
            identity = [block.text(name) for name in needed]
            identity += [block.text(name) if name in block.attrs else "" for name in optional]
        else:
            self.unknown(block.where, f"Stato «{clip(kind)}»: verifica a mano blocco e cifratura")
            return
        if kind == "s3" and block.is_word("encrypt", "false"):
            self.error("STATE_NOT_PROTECTED", block.where, "Stato non cifrato: encrypt = false")
            return
        if None in identity:
            self.unknown(block.where, "Configurazione parziale dello stato: posizione e protezione "
                                      "stanno altrove (-backend-config)")
            return
        if kind == "s3":
            missing = [] if block.is_word("encrypt", "true") else ["encrypt = true"]
            if not block.is_word("use_lockfile", "true") and not block.text("dynamodb_table"):
                missing.append("use_lockfile = true")
            if missing:
                self.error("STATE_NOT_PROTECTED", block.where, f"Stato s3: manca {' e '.join(missing)}")
        key = (kind, *identity)
        if key in seen:
            self.error("ENVIRONMENTS_NOT_SEPARATED", block.where, f"Stesso stato di {seen[key]}")
        else:
            seen[key] = clip(folder.path)

    # -------------------------------------------- etichette
    def labels(self, folder: _Folder) -> None:
        # i provider dei moduli locali chiamati ricevono le etichette da qui
        names = set(folder.required()) | set(folder.used()) | self.called(folder)
        for name in sorted(names):
            if name in _AZURE:
                self.unknown(folder.first, f"{name} non ha etichette predefinite: verificale su ogni risorsa")
            if name not in ("aws", "google", "google-beta"):
                continue
            providers = [b for b in folder.blocks("provider") if b.labels == [name]]
            if not providers:
                self.error("TAGS_MISSING", folder.first, f"Nessun provider «{name}» con le etichette comuni")
            for block in providers:
                if name == "aws":
                    holder = next(iter(block.children("default_tags")), None)
                    value = holder.attrs.get("tags") if holder else None
                else:
                    value = block.attrs.get("default_labels")
                keys, complete = folder.keys(value[1]) if value else (set(), True)
                missing = [tag for tag in self.tags if tag not in keys]
                if missing and complete:
                    self.error("TAGS_MISSING", block.where, f"Provider «{name}»: mancano le etichette comuni "
                                                            f"{clip(', '.join(missing))}")
                elif missing:
                    self.unknown(block.where, f"Etichette calcolate: verifica {clip(', '.join(missing))}")

    # -------------------------------------------- esito
    def run(self) -> tuple[list[str], list[str]]:
        environments, modules = set(), []
        states: dict[tuple, str] = {}
        # un modulo tenuto dentro un ambiente è già un errore dove viene chiamato: non è una radice
        inner = {t for path, folder in self.folders.items() if self.under(path, self.env_dir)
                 for t in self.targets(folder) if self.under(t, path)}
        for path in sorted(self.folders):
            folder = self.folders[path]
            is_module = self.under(path, self.module_dir)
            if self.under(path, self.env_dir):
                environments.add(path[len(self.env_dir) + 1:].split("/")[0])
            if is_module:
                modules.append(path)
            if folder.partial or path in inner:  # le regole su ciò che manca darebbero falsi errori
                continue
            self.versions(folder, not is_module)
            self.calls(folder)
            if is_module:
                self.module(folder)
            else:
                self.state(folder, states)
                self.labels(folder)
        if not environments:
            self.error("ENVIRONMENTS_NOT_SEPARATED", self.base, f"Nessun ambiente in {clip(self.env_dir)}/<nome>/: "
                       "ogni ambiente ha la sua cartella e il suo stato")
        return sorted(environments), modules


def _names(value: str, label: str) -> str:
    path = posixpath.normpath(value.replace("\\", "/"))
    if path in (".", "/") or path.startswith(("../", "/")) or path == "..":
        raise AvtError("ARGS_INVALID", f"{label}: serve una sottocartella di --path: {clip(value)}")
    return path


def check(root: Path, arg: str, env_dir: str = "ambienti", module_dir: str = "moduli",
          tags: str = DEFAULT_TAGS) -> tuple[str, dict, list[Detail]]:
    root, base = inputs.resolve(root, arg, kind="dir", label="--path", missing_code="PATH_NOT_FOUND")
    wanted = [tag.strip() for tag in tags.split(",") if tag.strip()]
    if not wanted:
        raise AvtError("ARGS_INVALID", "--tags: serve almeno un'etichetta")
    run = _Check(rel_posix(root, base), _names(env_dir, "--env-dir"), _names(module_dir, "--module-dir"), wanted)
    skipped = CappedDetails()
    found, truncated = bounded_walk(root, base, accept=lambda n: not n.startswith("."), skipped=skipped,
                                    max_entries=MAX_WALK_ENTRIES, skip_dir=lambda n: n in _SKIP_DIRS)
    names = {path.relative_to(base).as_posix(): info for path, info in found}
    files = [n for n in names if n.endswith((".tf", ".tofu", ".tfvars"))]
    if truncated or sum(names[n].st_size for n in files) > MAX_TOTAL_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"--path: oltre {MAX_WALK_ENTRIES} voci o {MAX_TOTAL_BYTES} byte: "
                       "indica una cartella più precisa", status="fail")
    run.details.extend(skipped.result())
    run.unevaluated = bool(skipped.total)
    for name in sorted(names):
        rel, folder = rel_posix(root, base / name), posixpath.dirname(name) or "."
        stem, _, extension = posixpath.basename(name).lower().rpartition(".")
        merged = (name.endswith((".tf.json", ".tofu.json")) or name in files and extension != "tfvars" and (
            stem == "override" or stem.endswith("_override")
            or extension == "tofu" and name[:-4] + "tf" in names))
        if merged:
            run.folders.setdefault(folder, _Folder(folder, f"{rel}:1")).partial = True
            run.unknown(rel, "Forma non gestita (JSON, override o .tofu che sostituisce un .tf): "
                             "la cartella va controllata a mano")
        elif name in files:
            _, text = inputs.read_text(root, str(base / name), label="file", missing_code="INPUT_NOT_FOUND")
            run.read(rel, folder, text, extension == "tfvars")
        elif (posixpath.basename(name).lower() in _OTHER_TOOLS or extension in ("bicep", "bicepparam")
              or name.endswith(".tfvars.json")):
            run.unknown(rel, "Formato o strumento non gestito: controllalo con la checklist")
    extra = {"files": len(files), "environments": [], "modules": []}
    if not run.folders:
        if not run.unevaluated:
            run.details.add(Detail("NO_FILES", "warning", "Nessun file .tf o .tofu", clip(run.base)))
        return "fail" if run.details.error_total else "not_run", extra, run.details.result()
    environments, modules = run.run()
    extra.update(environments=environments[:1000], modules=modules[:1000])
    status = "fail" if run.details.error_total else "not_run" if run.unevaluated else "pass"
    return status, extra, run.details.result()
