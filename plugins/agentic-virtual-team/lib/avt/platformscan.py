"""Codice legato a un sistema operativo o a un'architettura (07 §3.2, decisioni Q2 e Q6).

Python si legge con `ast`, JavaScript e TypeScript dopo aver separato stringhe e commenti: commenti e
docstring non contano. Gli altri linguaggi sono elencati come non letti. Un'occorrenza è un avviso da
valutare, mai un errore: con occorrenze o file non letti l'esito è `not_run`, e `pass` vuol dire solo
"nessuna occorrenza nei file letti". Un'occorrenza che vale su tutti i sistemi di destinazione non si
segnala."""

import ast
import os
import re
import warnings
from collections import Counter
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from avt import inputs, testsrc
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.redact import redact
from avt.repoindex import EXCLUDED_DIRS, LANGUAGES, MAX_ANALYSED_BYTES, PARSED_LANGUAGES
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

CODES = ("HARDCODED_PATH", "SHELL_SPECIFIC", "OS_API", "ARCH_SPECIFIC", "NATIVE_DEPENDENCY")
_PATH, _SHELL, _API, _ARCH, _NATIVE = CODES
SYSTEMS = frozenset({"windows", "linux", "macos"})
TARGETS = SYSTEMS | {"x64", "arm64"}
MAX_ENTRIES = 10_000
_MAX_LISTED = 200
_SHOWN = 80

_WIN, _LINUX, _MAC = frozenset({"windows"}), frozenset({"linux"}), frozenset({"macos"})
_POSIX, _NONE = _LINUX | _MAC, frozenset()

# ------------------------------------------------------------------ stringhe

# non dopo una lettera, un punto o una barra: `https://host/usr/`, `src/etc/`. `/home` e `/run` da soli sono spesso rotte
_ROOTED = re.compile(
    r"(?:(?<![\w./:~-])|(?<=file://))/(?:(?:etc|usr|var|tmp|opt|dev|bin|sbin|lib|root|mnt|srv"
    r"|(?P<linux>proc|sys|(?:run|home)(?=/))|(?P<mac>Users|Applications|Library|System|Volumes|private(?=/))))(?![\w-]|\.\w)")
# né `(?s:/` e `(?-i:/` di un'espressione regolare
_DRIVE = re.compile(r"(?<![A-Za-z0-9])(?<!\(\?)(?<!\(\?-)[A-Za-z]:(?:\\|/(?!/))|(?<![\w\\])\\\\[\w.$-]+\\[\w$]")
_CPU = re.compile(r"(?<![A-Za-z0-9])(?:x86_64|x86-64|amd64|i[3-6]86|aarch64|arm64|armv[678]l?|x64|ia32)(?![A-Za-z0-9])")
_LIBRARY = re.compile(r"[\w)}-]\.(?:dll|dylib|pyd|node|so(?:\.\d+)*)\Z", re.I)
_SHELLS = {"sh": _POSIX, "bash": _POSIX, "zsh": _POSIX, "dash": _POSIX, "ksh": _POSIX, "cmd": _WIN,
           "cmd.exe": _WIN, "powershell": _WIN, "powershell.exe": _WIN, "pwsh": _NONE}

_Found = tuple[int, str, str, frozenset]  # (riga, codice, messaggio, sistemi su cui vale)


@lru_cache(maxsize=4096)
def _shown(value: str) -> str:
    return clip(redact(value), _SHOWN)


def _in_string(value: str, line: int) -> Iterator[_Found]:
    def shown() -> str:
        return _shown(value[:2000])

    rooted, drive = _ROOTED.search(value), _DRIVE.search(value)
    if drive:
        yield line, _PATH, f"Percorso assoluto di Windows: {shown()}", _WIN
    if rooted:
        works = _LINUX if rooted["linux"] else _MAC if rooted["mac"] else _POSIX
        yield line, _PATH, f"Percorso assoluto di Unix: {shown()}", works
    if _LIBRARY.search(value):
        yield line, _NATIVE, f"Libreria compilata: {shown()}", _NONE
    if _CPU.search(value):
        yield line, _ARCH, f"Nome di architettura: {shown()}", _NONE


def _shell_name(value: str, line: int) -> Iterator[_Found]:
    name = re.split(r"[\\/]", value)[-1].lower()
    if name in _SHELLS:
        yield line, _SHELL, f"Avvia la shell {name}", _SHELLS[name]


# ------------------------------------------------------------------ Python

_MODULES = {
    **dict.fromkeys(("winreg", "_winapi", "msvcrt", "winsound", "pywintypes", "pythoncom", "wmi"), (_API, _WIN)),
    **dict.fromkeys(("fcntl", "termios", "tty", "pty", "pwd", "grp", "spwd", "crypt", "resource", "syslog", "posix"),
                    (_API, _POSIX)),
    "cffi": (_NATIVE, _NONE),
}
_WIN32 = re.compile(r"win32\w+")
_NAMES = {
    **{f"os.{n}": (_API, _POSIX) for n in (
        "fork", "forkpty", "getuid", "geteuid", "getgid", "getegid", "getgroups", "setuid", "setgid", "setsid",
        "getpgid", "setpgid", "killpg", "chown", "lchown", "fchown", "chroot", "mkfifo", "mknod", "uname",
        "getloadavg", "nice", "openpty", "ttyname", "chmod", "symlink")},
    **{f"signal.{n}": (_API, _POSIX) for n in (
        "SIGKILL", "SIGHUP", "SIGQUIT", "SIGUSR1", "SIGUSR2", "SIGALRM", "SIGCHLD", "SIGSTOP", "SIGCONT", "alarm",
        "setitimer", "pause", "pthread_kill")},
    **dict.fromkeys(("os.sched_getaffinity", "os.sched_setaffinity", "select.epoll"), (_API, _LINUX)),
    "select.kqueue": (_API, _MAC), "socket.AF_UNIX": (_API, _POSIX),
    **dict.fromkeys(("os.startfile", "signal.CTRL_C_EVENT", "signal.CTRL_BREAK_EVENT", "subprocess.STARTUPINFO",
                     "subprocess.CREATE_NO_WINDOW", "subprocess.CREATE_NEW_CONSOLE", "ctypes.windll", "ctypes.oledll",
                     "ctypes.WinDLL", "ctypes.wintypes", "asyncio.WindowsSelectorEventLoopPolicy",
                     "asyncio.WindowsProactorEventLoopPolicy"), (_API, _WIN)),
    **dict.fromkeys(("sys.platform", "os.name", "platform.system", "platform.uname", "sys.getwindowsversion"),
                    (_API, _NONE)),
    **dict.fromkeys(("platform.machine", "platform.processor", "platform.architecture", "sys.byteorder",
                     "ctypes.c_long", "ctypes.c_ulong"), (_ARCH, _NONE)),
    **dict.fromkeys(("ctypes.CDLL", "ctypes.PyDLL", "ctypes.cdll", "ctypes.util.find_library"), (_NATIVE, _NONE)),
    **dict.fromkeys(("os.system", "os.popen", "subprocess.getoutput", "subprocess.getstatusoutput",
                     "asyncio.create_subprocess_shell"), (_SHELL, _NONE)),
}
_BRANCHES = {"sys.platform", "os.name", "platform.system", "platform.uname"}
_STARTS = re.compile(r"(?:subprocess\.(?:run|call|Popen|check_call|check_output)|asyncio\.create_subprocess_exec"
                     r"|os\.(?:exec|spawn)\w+)\Z")
_STRUCT = re.compile(r"struct\.(?:pack|unpack|pack_into|unpack_from|calcsize|iter_unpack|Struct)\Z")
_NATIVE_LAYOUT = re.compile(r"@|(?![<>!=]).*[hHiIlLqQnNefdP]", re.S)


_FUNCTIONS = ("run", "call", "Popen", "check_call", "check_output")
_FORK = re.compile(r"multiprocessing\.(?:set_start_method|get_context)\Z")


def _star(module: str) -> dict[str, str]:
    """I nomi noti che `from modulo import *` porta nel file."""
    known = [*_NAMES, *(f"subprocess.{name}" for name in _FUNCTIONS)]
    return {name.rpartition(".")[2]: name for name in known if name.rpartition(".")[0] == module}


def _dotted(node: ast.AST, names: dict[str, str]) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name) or node.id not in names:
        return ""
    return ".".join([names[node.id], *reversed(parts)])


def _module(name: str, line: int) -> Iterator[_Found]:
    top = name.partition(".")[0]
    rule = _MODULES.get(top) or ((_API, _WIN) if _WIN32.fullmatch(top) else None)
    if rule:
        yield line, rule[0], f"Modulo {clip(top)}", rule[1]


def _call(node: ast.Call, name: str) -> Iterator[_Found]:
    first = node.args[0] if node.args else None
    if _FORK.match(name):
        method = next((word.value for word in node.keywords if word.arg == "method"), first)
        if isinstance(method, ast.Constant) and method.value in ("fork", "forkserver"):
            yield node.lineno, _API, f"Avvio dei processi con {method.value}", _POSIX
    if (name == "importlib.import_module" or (isinstance(node.func, ast.Name) and node.func.id == "__import__")) and (
            isinstance(first, ast.Constant) and isinstance(first.value, str)):
        yield from _module(first.value, node.lineno)
    if _STRUCT.match(name) and isinstance(first, ast.Constant) and isinstance(first.value, (str, bytes)):
        layout = first.value if isinstance(first.value, str) else first.value.decode("latin-1")
        if _NATIVE_LAYOUT.match(layout.strip()):
            yield (node.lineno, _ARCH, "struct senza ordine dei byte: dimensioni e allineamento sono quelli della "
                   "macchina", _NONE)
    if not _STARTS.match(name):
        return
    if isinstance(first, (ast.List, ast.Tuple)) and first.elts:
        first = first.elts[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        yield from _shell_name(first.value, node.lineno)
    for word in node.keywords:
        if word.arg == "shell" and not (isinstance(word.value, ast.Constant) and not word.value.value):
            yield node.lineno, _SHELL, f"{name} con shell={'True' if isinstance(word.value, ast.Constant) else '...'}", _NONE


def _python(text: str) -> list[_Found]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(text)
    names: dict[str, str] = {}
    prose: set[int] = set()  # docstring e stringhe da sole
    nodes = list(ast.walk(tree))
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                names[alias.asname or alias.name.partition(".")[0]] = (
                    alias.name if alias.asname else alias.name.partition(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for a in node.names:
                names.update(_star(node.module) if a.name == "*" else {a.asname or a.name: f"{node.module}.{a.name}"})
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            prose.add(id(node.value))
    out: list[_Found] = []
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.extend(_module(alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            out.extend(_module(node.module, node.lineno))
        elif isinstance(node, (ast.Attribute, ast.Name)):
            name = _dotted(node, names)
            if name in _NAMES:
                code, works = _NAMES[name]
                note = ": controlla che ogni destinazione abbia il suo ramo" if name in _BRANCHES else ""
                out.append((node.lineno, code, name + note, works))
        elif isinstance(node, ast.Call):
            out.extend(_call(node, _dotted(node.func, names)))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
            out.extend(_in_string(node.value, node.lineno))
    return out


# ------------------------------------------------------------------ JavaScript e TypeScript

_DOT = r"\s{0,20}\??\.\s{0,20}"
_JS_NAMES = (
    (re.compile(rf"(?<![\w$.])(?:process{_DOT}platform|os{_DOT}(?:platform|type))\b"), _API, _NONE,
     "Scelta in base al sistema: controlla che ogni destinazione abbia il suo ramo"),
    (re.compile(rf"(?<![\w$.])process{_DOT}(?:gete?[ug]id|sete?[ug]id|getgroups|setgroups|initgroups)\b"), _API, _POSIX,
     "Utenti e gruppi di Unix"),
    (re.compile(rf"(?<![\w$.])(?:process{_DOT}arch|os{_DOT}(?:arch|machine|endianness))\b"), _ARCH, _NONE,
     "Scelta in base all'architettura"),
)
_JS_NATIVE = {"ffi-napi", "ref-napi", "koffi", "bindings", "node-gyp-build", "node-addon-api",
              "@mapbox/node-pre-gyp"}
_OS = re.compile(r"(?:node:)?os\Z")
_UNPACKED = re.compile(r"\{([^{}]{0,300})\}\s{0,20}(?:from|=\s{0,20}require\s{0,20}\()\s{0,20}\Z")
_FROM_PROCESS = re.compile(r"\{([^{}]{0,300})\}\s{0,20}=\s{0,20}process\b")
_MEMBER = re.compile(rf"\s{{0,20}}\){_DOT}(\w{{1,30}})")
_CHILD = re.compile(r"(?:node:)?child_process\Z")
_BOUND = re.compile(r"(?:([\w$]{1,100})\s{0,20}=\s{0,20}(?:await\s{1,20})?(?:require|import)\s{0,20}\(\s{0,20}"
                    r"|([\w$]{1,100})\s{1,20}from\s{0,20})\Z")
_EXEC = re.compile(r"(?:(?<![\w$.])|(?<![\w$.])([\w$]{1,100})\s{0,20}\.\s{0,20}|\)\s{0,20}\.\s{0,20})exec(?:Sync)?\b(?!\s{0,20}:)")
_SHELL_ON = re.compile(r"(?<![\w$.])shell\s{0,20}:\s{0,20}(?!false\b)")
_SPAWN = re.compile(r"(?<![\w$])(?:spawn|execFile)(?:Sync)?\s{0,20}\(\s{0,20}")


def _os_names(names: str, line: int) -> Iterator[_Found]:
    """I nomi presi dal modulo `os` o da `process` (`{ platform, arch: cpu }`)."""
    words = set(re.findall(r"\w+", names))
    if words & {"platform", "type"}:
        yield line, _JS_NAMES[0][1], _JS_NAMES[0][3], _NONE
    if words & {"arch", "machine", "endianness"}:
        yield line, _JS_NAMES[2][1], _JS_NAMES[2][3], _NONE


_RAW = re.compile(r"\bString\s{0,9}\.\s{0,9}raw\s{0,9}\Z")
_ESCAPE = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|u\{([0-9a-fA-F]{1,6})\}|(\r\n|[\s\S]))")
_CONTROL = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0", "\n": "", "\r\n": "", "\r": ""}


def _unescaped(match: re.Match) -> str:
    code = match[1] or match[2] or match[3]
    if code:
        return chr(int(code, 16)) if int(code, 16) < 0x110000 else ""
    return _CONTROL.get(match[4], match[4])


class _Unsure(Exception):
    """(riga, motivo): il testo non si divide con certezza in codice e stringhe."""


def _javascript(text: str) -> list[_Found]:
    source = testsrc._Source(text, testsrc._C_TOKENS)
    code, out = source.code, []
    children = set()
    child = False
    for start, token in source.literals.items():
        line = source.number(start)
        if len(token) < 2 or token[-1] != token[0]:
            raise _Unsure(line, "virgolette mai chiuse, o un apostrofo nel testo JSX")
        value = token[1:-1]
        if "\\" in value and not (token[0] == "`" and _RAW.search(code[max(0, start - 40):start])):
            value = _ESCAPE.sub(_unescaped, value)
        if _CHILD.match(value):
            child = True
            bound = _BOUND.search(code[max(0, start - 300):start])
            if bound:
                children.add(bound[1] or bound[2])
        elif _OS.match(value):
            unpacked = _UNPACKED.search(code[max(0, start - 400):start])
            member = _MEMBER.match(code, start + len(token))
            out.extend(_os_names((unpacked or member or [""] * 2)[1], line))
        elif value in _JS_NATIVE:
            out.append((line, _NATIVE, f"Modulo {value}", _NONE))
        out.extend(_in_string(value, line))
    for pattern, kind, works, message in _JS_NAMES:
        out += [(source.number(m.start()), kind, message, works) for m in pattern.finditer(code)]
    for match in _FROM_PROCESS.finditer(code):
        out.extend(_os_names(match[1], source.number(match.start())))
    if child:
        for match in _EXEC.finditer(code):
            if match[1] is None or match[1] in children:
                out.append((source.number(match.start()), _SHELL, "exec di child_process passa dalla shell", _NONE))
        out += [(source.number(m.start()), _SHELL, "Opzione shell di child_process", _NONE)
                for m in _SHELL_ON.finditer(code)]
        for match in _SPAWN.finditer(code):
            out.extend(_shell_name(source.literals.get(match.end(), "")[1:-1], source.number(match.start())))
    return out


# ------------------------------------------------------------------ file

_BY_NAME = (
    (re.compile(r"\.(?:sh|bash|zsh|ksh)\Z", re.I), _SHELL, _POSIX, "Script per una shell di Unix, contenuto non letto"),
    (re.compile(r"\.(?:bat|cmd|ps1|psm1|vbs)\Z", re.I), _SHELL, _WIN, "Script per Windows, contenuto non letto"),
    (re.compile(r"\.(?:dll|pyd|dylib|node|lib|a|o|exe|jnilib|so(?:\.\d+)*)\Z", re.I), _NATIVE, _NONE,
     "File compilato: vale per un solo sistema e una sola architettura"),
    (re.compile(r"\Abinding\.gyp\Z"), _NATIVE, _NONE, "Estensione nativa da compilare per ogni destinazione"),
    (re.compile(r"\.(?:s|asm)\Z", re.I), _ARCH, _NONE, "Sorgente assembly"),
)
_UNREAD = {".vb": "vb", ".bas": "vb", ".frm": "vb", ".pl": "perl", ".pm": "perl", ".lua": "lua", ".m": "objective-c",
           ".mm": "objective-c", ".pyx": "cython", ".f": "fortran", ".f90": "fortran", ".cob": "cobol", ".cbl": "cobol",
           ".pas": "pascal", ".groovy": "groovy", ".vue": "vue", ".svelte": "svelte", ".r": "r", ".ex": "elixir",
           ".exs": "elixir", ".hs": "haskell", ".jl": "julia", ".ipynb": "notebook"}
_COMMANDS = re.compile(r"(?:(?:docker|container)file(?:\..+)?|.+\.dockerfile)\Z|(?:gnu)?makefile\Z|jenkinsfile\Z", re.I)


def _script(path: Path) -> str | None:
    """Il tipo di un file di comandi che l'estensione non dice."""
    if _COMMANDS.match(path.name):
        return "comandi di build"
    if path.suffix:
        return None
    try:
        with open(path, "rb") as handle:
            return "script senza estensione" if handle.read(2) == b"#!" else None
    except OSError:
        return "file illeggibile"


def parse_targets(value: str) -> frozenset:
    names = [name.strip().lower() for name in value.split(",")]
    if not set(names) <= TARGETS:
        raise AvtError("ARGS_INVALID", f"--targets: valori ammessi {', '.join(sorted(TARGETS))}, separati da virgole. "
                       "Per un cambio di cloud usa service-map.py")
    return frozenset(names)


def _read(path: Path, language: str) -> tuple[list[_Found], tuple[int, str] | None]:
    """(occorrenze, perché il file non è stato letto per intero)."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_ANALYSED_BYTES + 1)
        if len(data) > MAX_ANALYSED_BYTES:
            return [], (1, f"oltre {MAX_ANALYSED_BYTES} byte")
        text = data.decode("utf-8-sig")
        if "\x00" in text:
            return [], (1, "contiene un carattere NUL")
        return (_python if language == "python" else _javascript)(text), None
    except _Unsure as exc:
        return [], exc.args
    except SyntaxError as exc:
        return [], (exc.lineno or 1, "errore di sintassi")
    except UnicodeDecodeError:
        return [], (1, "non è testo UTF-8")
    except (OSError, ValueError, MemoryError, RecursionError) as exc:
        return [], (1, type(exc).__name__)


def scan(root: Path, arg: str, targets: str) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, avvisi) del codice in `arg`, file o cartella, per le destinazioni `targets`."""
    wanted = parse_targets(targets)
    systems = wanted & SYSTEMS
    root, base = inputs.resolve(root, arg, kind="any", label="Percorso", missing_code="INPUT_NOT_FOUND")
    skipped: list[Detail] = []
    if base.is_dir():
        found, cut = bounded_walk(root, base, accept=lambda name: True, max_entries=MAX_ENTRIES, skipped=skipped,
                                  skip_dir=EXCLUDED_DIRS.__contains__)
        paths = [path for path, _ in found]
    else:
        paths, cut = [base], False
    details, totals, read = CappedDetails(), Counter(), 0
    unread: list[str] = []
    languages: Counter = Counter()
    problems: list[Detail] = []

    def report(items: list[_Found], label: str, whole: bool) -> None:
        seen = set()
        for line, code, message, works in sorted(items, key=lambda item: item[0]):
            if (systems and systems <= works) or (line, code, message) in seen:
                continue
            seen.add((line, code, message))
            totals[code] += 1
            details.add(Detail(code, "warning", message, label if whole else f"{label}:{line}"))

    for path in paths:
        label = clip(rel_posix(root, path))
        suffix = os.path.splitext(path.name)[1].lower()
        language = LANGUAGES.get(suffix) or _UNREAD.get(suffix) or _script(path)
        if language in PARSED_LANGUAGES:
            items, problem = _read(path, language)
            if problem:
                problems.append(Detail("PARSE_ERROR", "warning", f"File non letto: {problem[1]}", f"{label}:{problem[0]}"))
            else:
                read += 1
            report(items, label, False)
        elif language:
            unread.append(label)
            languages[language] += 1
        else:
            report([(0, code, message, works) for pattern, code, works, message in _BY_NAME
                    if pattern.search(path.name)], label, True)
    details.extend(problems)
    details.extend(skipped)
    if unread:
        details.add(Detail("PARSER_MISSING", "warning", "Linguaggi non letti, da controllare a mano: " + ", ".join(
            f"{name} ({count} file)" for name, count in sorted(languages.items()))))
    if cut:
        details.add(Detail("WALK_TRUNCATED", "warning", f"Visita interrotta dopo {MAX_ENTRIES} voci: indica una cartella "
                           "più piccola"))
    if not read and not details.total:
        details.add(Detail("NO_FILES", "warning", "Nessun file di codice da leggere"))
    extra = {"targets": sorted(wanted), "files": read, "found": dict(totals), "not_read": unread[:_MAX_LISTED],
             "not_read_total": len(unread)}
    return "not_run" if details.total else "pass", extra, details.result()
