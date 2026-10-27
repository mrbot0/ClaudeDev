"""Lint dei test Playwright e riassunto di una traccia (K13 del piano 1C-4).

`lint` legge i file `*.spec.*` / `*.test.*` sotto un percorso della radice e segnala attese
fisse, selettori fragili, test senza asserzioni e titoli senza ID del requisito. Le espressioni
regolari non hanno quantificatori annidati ambigui e le stringhe si leggono con un tetto di
caratteri: il costo resta lineare anche con una riga di qualche MB.

`trace_summary` legge uno zip di traccia come input ostile: mai `extractall`, solo i membri
`*.trace` e `*.network` con nomi puliti, letti a blocchi contando i byte estratti (tetto
`MAX_EXTRACTED_BYTES`), righe JSON illeggibili o troppo annidate saltate e contate."""

import json
import os
import re
import zipfile
import zlib
from bisect import bisect_right
from pathlib import Path

from avt.errors import AvtError
from avt.links import is_link, is_link_info
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import MAX_DETAILS, clip

# ---------------------------------------------------------------- tetti

MAX_WALK_FILES = 10_000  # voci (file e cartelle) visitate nella cartella dei test
MAX_TOTAL_BYTES = 50 * 1024 * 1024  # byte letti in tutto dal lint
MAX_TRACE_FILE_BYTES = 200 * 1024 * 1024  # dimensione dello zip di traccia
MAX_EXTRACTED_BYTES = 50 * 1024 * 1024  # byte estratti in tutto dai membri letti
MAX_MEMBERS = 10_000
MAX_LINE_BYTES = MAX_INPUT_BYTES  # una riga JSON piu lunga si salta
CHUNK_BYTES = 64 * 1024
MAX_LISTED = 50  # errori di console e richieste fallite nell'uscita
MAX_CALLS = 10_000  # azioni `before` ricordate in attesa del loro `after`
_STRING_MAX = 500  # caratteri letti di un titolo o di un selettore

SKIP_DIRS = {"node_modules", "__pycache__"}

_TEST_NAME = re.compile(r"\.(?:spec|test)\.[A-Za-z0-9]+$")


def _string(prefix: str) -> re.Pattern:
    """`prefix` seguito da una stringa JS fra apici, virgolette o backtick, letta al massimo per
    `_STRING_MAX` caratteri; l'ultima alternativa prende l'apertura di una stringa non chiusa
    entro il tetto. Le due alternative interne iniziano con caratteri diversi: niente
    backtracking esponenziale."""
    n = _STRING_MAX
    return re.compile(
        prefix + r"\s*\(\s*(?:"
        r"'((?:[^'\\\n]|\\.){0," + str(n) + r"})'"
        r"|\"((?:[^\"\\\n]|\\.){0," + str(n) + r"})\""
        r"|`((?:[^`\\]|\\.){0," + str(n) + r"})`"
        r"|(['\"`]))", re.DOTALL)


_TEST = _string(r"(?<![\w.$])test(?:\.(only|skip|fixme|fail|slow))?")
_LOCATOR = _string(r"(?<![\w$])locator")
_EXPECT = re.compile(r"(?<![\w$])expect(?:\.\w+)?\s*\(")
_FIXED_WAIT = re.compile(r"waitForTimeout\s*\(")
_REQ_ID = re.compile(r"(?:REQ|NFR)-\d")
_CLASS = re.compile(r"\.[A-Za-z_-][\w-]*")
_XPATH_START = ("//", "(//", "xpath=", "..")
_NO_ASSERT_KINDS = {"skip", "fixme"}


# ---------------------------------------------------------------- percorsi

def _resolve(root: Path, arg: str, label: str, missing_code: str) -> tuple[Path, Path]:
    """(radice, percorso) di un argomento: dentro la radice (relativo o assoluto), nessun
    segmento collegamento; altrimenti `fail`."""
    root = Path(os.path.normpath(Path(root)))
    candidate = Path(arg)
    if not candidate.is_absolute():
        candidate = root / candidate
    candidate = Path(os.path.normpath(candidate))
    if not candidate.is_relative_to(root):
        resolved = candidate.resolve(strict=False)
        root_resolved = root.resolve()
        if not resolved.is_relative_to(root_resolved):
            raise AvtError("INPUT_OUTSIDE_ROOT",
                           f"{label}: il percorso deve stare dentro la radice: {clip(arg)}",
                           status="fail")
        candidate, root = resolved, root_resolved
    cur = root
    for part in candidate.relative_to(root).parts:
        cur = cur / part
        if is_link(cur):
            raise AvtError("INPUT_UNREADABLE",
                           f"{label} non puo essere un collegamento: {clip(arg)}", status="fail")
    if not candidate.exists():
        raise AvtError(missing_code, f"{label} non trovato: {clip(arg)}", status="fail")
    return root, candidate


# ---------------------------------------------------------------- rilievi con tetto

class _Details:
    """Rilievi con il tetto di `text.cap_details`, senza tenere in memoria piu di
    `MAX_DETAILS` errori e `MAX_DETAILS` avvisi."""

    def __init__(self) -> None:
        self.ordered: list[Detail] = []
        self.errors: list[Detail] = []
        self.others: list[Detail] = []
        self.total = 0
        self.error_total = 0

    def add(self, detail: Detail) -> None:
        self.total += 1
        if detail.severity == "error":
            self.error_total += 1
            if len(self.errors) < MAX_DETAILS:
                self.errors.append(detail)
        elif len(self.others) < MAX_DETAILS:
            self.others.append(detail)
        if len(self.ordered) <= MAX_DETAILS:
            self.ordered.append(detail)

    def result(self) -> list[Detail]:
        if self.total <= MAX_DETAILS:
            return self.ordered
        kept = (self.errors + self.others)[:MAX_DETAILS]
        dropped_errors = max(0, self.error_total - MAX_DETAILS)
        return kept + [Detail(
            "DETAILS_TRUNCATED", "error" if dropped_errors else "warning",
            f"Mostrati {MAX_DETAILS} rilievi su {self.total} (di cui {self.error_total} "
            f"errori): {self.total - MAX_DETAILS} omessi")]


# ---------------------------------------------------------------- lint

def _test_files(root: Path, base: Path, out: _Details) -> list[tuple[Path, int]]:
    """File di test sotto `base`, senza seguire collegamenti, entro `MAX_WALK_FILES` voci."""
    if base.is_file():
        return [(base, base.stat().st_size)]
    found: list[tuple[Path, int]] = []
    seen = 0

    def count() -> None:
        nonlocal seen
        seen += 1
        if seen > MAX_WALK_FILES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"Oltre {MAX_WALK_FILES} voci sotto {clip(_rel(root, base))}: "
                           "indica una cartella piu precisa", status="fail")

    for current, dirs, files in os.walk(base, followlinks=False):
        cur = Path(current)
        keep = []
        for name in sorted(dirs):
            count()
            if name in SKIP_DIRS or name.startswith("."):
                continue
            if is_link(cur / name):
                out.add(Detail("FILE_SKIPPED", "warning", "Collegamento non seguito",
                               clip(_rel(root, cur / name))))
                continue
            keep.append(name)
        dirs[:] = keep
        for name in sorted(files):
            count()
            if not _TEST_NAME.search(name):
                continue
            path = cur / name
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if is_link_info(info):
                out.add(Detail("FILE_SKIPPED", "warning", "Collegamento non seguito",
                               clip(_rel(root, path))))
                continue
            found.append((path, info.st_size))
    return found


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() if path != root else "."


def _read(path: Path) -> str | None:
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_INPUT_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_INPUT_BYTES:
        return None
    return data.decode("utf-8", errors="replace")


def _literal(match: re.Match, first_group: int) -> str | None:
    """Contenuto della stringa catturata a partire dal gruppo `first_group` (apici, virgolette,
    backtick); None se non si chiude entro il tetto."""
    for group in range(first_group, first_group + 3):
        value = match.group(group)
        if value is not None:
            return value
    return None


def _fragile(selector: str) -> str | None:
    lowered = selector.lower()
    if "nth-child" in lowered or "nth-of-type" in lowered or ":nth(" in lowered:
        return "posizione nel DOM (nth)"
    if selector.lstrip().startswith(_XPATH_START):
        return "XPath"
    if len(_CLASS.findall(selector)) > 3:
        return "catena di piu di 3 classi"
    return None


def _lint_text(text: str, where: str, out: _Details) -> int:
    """Rilievi di un file; restituisce il numero di test trovati."""
    starts = [0]
    pos = text.find("\n")
    while pos >= 0:
        starts.append(pos + 1)
        pos = text.find("\n", pos + 1)

    def at(index: int) -> str:
        return f"{where}:{bisect_right(starts, index)}"

    for match in _FIXED_WAIT.finditer(text):
        out.add(Detail("FIXED_WAIT", "warning",
                       "waitForTimeout(): attesa fissa, usa un'asserzione con attesa automatica",
                       at(match.start())))
    for match in _LOCATOR.finditer(text):
        selector = _literal(match, 1)
        if selector is None:
            continue
        reason = _fragile(selector)
        if reason:
            out.add(Detail("FRAGILE_SELECTOR", "warning",
                           f"Selettore fragile ({reason}): {clip(selector, 120)}; preferisci "
                           "getByRole, getByLabel, getByText o data-testid",
                           at(match.start())))
    tests = list(_TEST.finditer(text))
    for i, match in enumerate(tests):
        kind = match.group(1)
        title = _literal(match, 2)
        shown = clip(title if title is not None else text[match.end():match.end() + 80], 80)
        if title is None or not _REQ_ID.search(title):
            out.add(Detail("MISSING_REQ_ID", "warning",
                           f"Il titolo del test non contiene un ID REQ-/NFR-: '{shown}'",
                           at(match.start())))
        if kind in _NO_ASSERT_KINDS:
            continue
        end = tests[i + 1].start() if i + 1 < len(tests) else len(text)
        if not _EXPECT.search(text, match.end(), end):
            out.add(Detail("NO_ASSERTION", "error",
                           f"Il test '{shown}' non contiene nessun expect(",
                           at(match.start())))
    return len(tests)


def lint(root: Path, arg: str) -> tuple[dict, list[Detail]]:
    """Lint dei test Playwright sotto `arg` (cartella o file dentro la radice)."""
    root, base = _resolve(root, arg, "Percorso dei test", "PATH_NOT_FOUND")
    out = _Details()
    files = _test_files(root, base, out)
    total_bytes = tests = linted = 0
    for path, size in files:
        where = clip(_rel(root, path))
        if size > MAX_INPUT_BYTES:
            out.add(Detail("FILE_SKIPPED", "warning",
                           f"Oltre {MAX_INPUT_BYTES} byte: non viene letto", where))
            continue
        total_bytes += size
        if total_bytes > MAX_TOTAL_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"Oltre {MAX_TOTAL_BYTES} byte di test sotto {clip(arg)}: indica "
                           "una cartella piu precisa", status="fail")
        text = _read(path)
        if text is None:
            out.add(Detail("FILE_SKIPPED", "warning",
                           "Illeggibile o cambiato durante la lettura", where))
            continue
        linted += 1
        tests += _lint_text(text, where, out)
    if not files:
        out.add(Detail("NO_TEST_FILES", "warning",
                       f"Nessun file *.spec.* o *.test.* sotto {clip(arg)}", clip(arg)))
    return {"files": linted, "tests": tests}, out.result()


def lint_path(root: Path, arg: str) -> list[Detail]:
    return lint(root, arg)[1]


# ---------------------------------------------------------------- traccia

def _get(value, *keys):
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _error_text(error, depth: int = 0) -> str:
    if isinstance(error, str):
        return error
    if isinstance(error, dict) and depth < 3:
        if isinstance(error.get("message"), str):
            return error["message"]
        if "error" in error:
            return _error_text(error["error"], depth + 1)
        if isinstance(error.get("value"), str):
            return error["value"]
        if error:
            return "errore senza messaggio"
    return ""


def _action_name(event: dict) -> str | None:
    name = event.get("apiName")
    if isinstance(name, str):
        return name
    cls, method = event.get("class"), event.get("method")
    if isinstance(cls, str) and isinstance(method, str):
        return f"{cls}.{method}"
    return method if isinstance(method, str) else None


def _clip_or_none(value) -> str | None:
    return None if value is None else clip(value)


class _Summary:
    def __init__(self) -> None:
        self.calls: dict[str, tuple] = {}
        self.failed_step: dict | None = None
        self.console: list[dict] = []
        self.console_total = 0
        self.requests: list[dict] = []
        self.requests_total = 0
        self.invalid = 0

    def line(self, raw: bytes) -> None:
        raw = raw.strip()
        if not raw:
            return
        try:
            event = json.loads(raw)
        except (ValueError, RecursionError):
            self.invalid += 1
            return
        if not isinstance(event, dict):
            self.invalid += 1
            return
        kind = event.get("type")
        if kind == "before":
            self._before(event)
        elif kind in ("after", "action"):
            self._after(event)
        elif kind == "console":
            level = event.get("messageType", event.get("level"))
            self._console(level, event.get("text"))
        elif kind == "event" and event.get("method") == "console":
            message = _get(event, "params", "message")
            self._console(_get(message, "type"), _get(message, "text"))
        elif kind == "resource-snapshot":
            self._request(event.get("snapshot"))

    def _before(self, event: dict) -> None:
        call = event.get("callId")
        if self.failed_step is None and isinstance(call, str) and len(self.calls) < MAX_CALLS:
            self.calls[call] = (_action_name(event), _get(event, "params", "selector"))

    def _after(self, event: dict) -> None:
        if self.failed_step is not None:
            return
        metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else event
        error = _error_text(event.get("error") or metadata.get("error"))
        if not error:
            return
        action = _action_name(metadata)
        selector = _get(metadata, "params", "selector")
        known = self.calls.get(event.get("callId")) if isinstance(event.get("callId"),
                                                                     str) else None
        if known:
            action = action or known[0]
            selector = selector if selector is not None else known[1]
        self.failed_step = {"action": _clip_or_none(action), "selector": _clip_or_none(selector),
                            "error": clip(error)}
        self.calls.clear()

    def _console(self, level, text) -> None:
        if level != "error":
            return
        self.console_total += 1
        if len(self.console) < MAX_LISTED:
            self.console.append({"text": clip(text if text is not None else "")})

    def _request(self, snapshot) -> None:
        status = _get(snapshot, "response", "status")
        failure = _get(snapshot, "_failureText") or _get(snapshot, "response", "_failureText")
        failed = (isinstance(status, int) and not isinstance(status, bool) and status >= 400)
        if not failed and not failure:
            return
        self.requests_total += 1
        if len(self.requests) < MAX_LISTED:
            self.requests.append({
                "method": _clip_or_none(_get(snapshot, "request", "method")),
                "url": _clip_or_none(_get(snapshot, "request", "url")),
                "status": status if isinstance(status, int) and not isinstance(status, bool)
                and -10 ** 6 < status < 10 ** 6 else None,
                "failure": _clip_or_none(failure) if failure else None})


def _unsafe_name(name: str) -> bool:
    norm = name.replace("\\", "/")
    return (norm.startswith("/") or re.match(r"^[A-Za-z]:", norm) is not None
            or ".." in norm.split("/") or "\x00" in norm)


def _read_chunks(zf: zipfile.ZipFile, info: zipfile.ZipInfo):
    """Contenuto di un membro a blocchi di `CHUNK_BYTES` (decompressione incrementale)."""
    with zf.open(info) as member:
        while True:
            data = member.read(CHUNK_BYTES)
            if not data:
                return
            yield data


def _feed(zf: zipfile.ZipFile, info: zipfile.ZipInfo, summary: _Summary, extracted: int) -> int:
    """Passa le righe del membro a `summary`; restituisce i byte estratti in tutto."""
    pieces: list[bytes] = []
    pending = 0
    skipping = False
    for data in _read_chunks(zf, info):
        extracted += len(data)
        if extracted > MAX_EXTRACTED_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"La traccia supera {MAX_EXTRACTED_BYTES} byte estratti: lettura "
                           "interrotta", status="fail")
        start = 0
        while True:
            newline = data.find(b"\n", start)
            piece = data[start:] if newline < 0 else data[start:newline]
            if not skipping:
                if pending + len(piece) > MAX_LINE_BYTES:
                    skipping, pieces, pending = True, [], 0
                    summary.invalid += 1
                else:
                    pieces.append(piece)
                    pending += len(piece)
            if newline < 0:
                break
            if not skipping:
                summary.line(b"".join(pieces))
            skipping, pieces, pending = False, [], 0
            start = newline + 1
    if pieces and not skipping:
        summary.line(b"".join(pieces))
    return extracted


def trace_summary(root: Path, arg: str) -> tuple[dict, list[Detail]]:
    """Riassunto di uno zip di traccia Playwright: primo passo fallito, errori di console,
    richieste fallite (K13)."""
    root, path = _resolve(root, arg, "Traccia", "TRACE_NOT_FOUND")
    if not path.is_file():
        raise AvtError("TRACE_NOT_FOUND", f"Traccia non trovata: {clip(arg)}", status="fail")
    if path.stat().st_size > MAX_TRACE_FILE_BYTES:
        raise AvtError("INPUT_TOO_LARGE",
                       f"La traccia supera {MAX_TRACE_FILE_BYTES} byte: non viene letta",
                       status="fail")
    summary = _Summary()
    ignored = read = extracted = 0
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_MEMBERS:
                raise AvtError("INPUT_TOO_LARGE",
                               f"La traccia ha oltre {MAX_MEMBERS} membri: non viene letta",
                               status="fail")
            for info in infos:
                if _unsafe_name(info.filename):
                    ignored += 1
                    continue
                if info.is_dir() or not info.filename.endswith((".trace", ".network")):
                    continue
                read += 1
                extracted = _feed(zf, info, summary, extracted)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, OSError,
            NotImplementedError, RuntimeError, ValueError) as exc:
        raise AvtError("TRACE_INVALID",
                       f"Traccia illeggibile: {clip(arg)} ({type(exc).__name__})",
                       status="fail") from exc
    if not read:
        raise AvtError("TRACE_INVALID",
                       f"Nessun membro *.trace o *.network leggibile in {clip(arg)}",
                       status="fail")
    details: list[Detail] = []
    where = clip(_rel(root, path))
    if ignored:
        details.append(Detail("MEMBER_IGNORED", "warning",
                              f"{ignored} membri con percorsi non sicuri ignorati", where))
    if summary.invalid:
        details.append(Detail("LINES_SKIPPED", "warning",
                              f"{summary.invalid} righe JSON illeggibili saltate", where))
    extra = {"failed_step": summary.failed_step,
             "console_errors": summary.console, "console_errors_total": summary.console_total,
             "failed_requests": summary.requests,
             "failed_requests_total": summary.requests_total,
             "invalid_lines": summary.invalid, "ignored_members": ignored}
    return extra, details
