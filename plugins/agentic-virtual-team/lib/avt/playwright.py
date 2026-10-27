"""Lint dei test Playwright, riassunto di una traccia, esecuzione e ripetizione dei test (K13 del
piano 1C-4). `run` e `flaky` sono descritti nella loro sezione in fondo al modulo.

`lint` legge i file `*.spec.*` / `*.test.*` sotto un percorso della radice e segnala attese
fisse, selettori fragili, test senza asserzioni e titoli senza ID del requisito. Le espressioni
regolari non hanno quantificatori annidati ambigui e le stringhe si leggono con un tetto di
caratteri: il costo resta lineare anche con una riga di qualche MB.

`trace_summary` legge uno zip di traccia come input ostile: mai `extractall`, solo i membri
`*.trace` e `*.network` con nomi puliti, letti a blocchi contando i byte estratti (tetto
`MAX_EXTRACTED_BYTES`), righe JSON illeggibili o troppo annidate saltate e contate."""

import json
import os
import stat
import re
import struct
import zipfile
import zlib
from bisect import bisect_left, bisect_right
from pathlib import Path

from avt import config, paths, scheduler, tools
from avt.errors import AvtError
from avt.links import is_link, is_link_info
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import MAX_DETAILS, cap_details, clip

try:  # il modulo lzma puo mancare in un Python compilato senza liblzma
    import lzma
    _LZMA_ERRORS: tuple = (lzma.LZMAError,)
except ImportError:  # pragma: no cover - dipende dalla build di Python
    _LZMA_ERRORS = ()

# ---------------------------------------------------------------- tetti

MAX_WALK_FILES = 10_000  # voci (file e cartelle) visitate nella cartella dei test
MAX_TOTAL_BYTES = 50 * 1024 * 1024  # byte letti in tutto dal lint
# Decisione S12: lo zip di traccia puo arrivare a 200 MB (le tracce con screenshot superano
# spesso MAX_INPUT_BYTES); il tetto vero e sui byte estratti e sulla directory centrale,
# controllata prima di aprire lo zip.
MAX_TRACE_FILE_BYTES = 200 * 1024 * 1024
MAX_CENTRAL_DIR_BYTES = 5 * 1024 * 1024  # directory centrale dichiarata dallo zip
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
_BOUNDARY = re.compile(r"(?<![\w.$])test\.(?:describe|beforeEach|afterEach|beforeAll|afterAll)"
                       r"(?:\.\w+)?\s*\(")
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
    `MAX_DETAILS` errori e `MAX_DETAILS` avvisi. Stesse regole di `text.cap_details` (lista
    invariata sotto il tetto, errori prima degli avvisi, riepilogo `DETAILS_TRUNCATED` con lo
    stesso messaggio): se cambia quella funzione, va cambiata anche questa classe."""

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

    def unreadable(exc: OSError) -> None:
        name = exc.filename if isinstance(exc.filename, str) else str(base)
        try:
            where = _rel(root, Path(os.path.normpath(name)))
        except ValueError:
            where = name
        out.add(Detail("FILE_SKIPPED", "warning", "Cartella illeggibile", clip(where)))

    for current, dirs, files in os.walk(base, onerror=unreadable, followlinks=False):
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
                out.add(Detail("FILE_SKIPPED", "warning", "File illeggibile",
                               clip(_rel(root, path))))
                continue
            if is_link_info(info):
                out.add(Detail("FILE_SKIPPED", "warning", "Collegamento non seguito",
                               clip(_rel(root, path))))
                continue
            if not stat.S_ISREG(info.st_mode):  # una FIFO bloccherebbe la lettura
                out.add(Detail("FILE_SKIPPED", "warning", "Non e un file regolare",
                               clip(_rel(root, path))))
                continue
            found.append((path, info.st_size))
    return found


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() if path != root else "."


def _read(path: Path) -> bytes | None:
    """Byte del file, al massimo `MAX_INPUT_BYTES`; None se illeggibile o piu lungo."""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_INPUT_BYTES + 1)
    except OSError:
        return None
    return None if len(data) > MAX_INPUT_BYTES else data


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
    boundaries = [m.start() for m in _BOUNDARY.finditer(text)]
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
        after = bisect_left(boundaries, match.end())  # describe o hook dopo il test
        if after < len(boundaries):
            end = min(end, boundaries[after])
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
        data = _read(path)
        if data is None:
            out.add(Detail("FILE_SKIPPED", "warning",
                           "Illeggibile o cambiato durante la lettura", where))
            continue
        total_bytes += len(data)  # i byte letti davvero, non la dimensione dichiarata
        if total_bytes > MAX_TOTAL_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"Oltre {MAX_TOTAL_BYTES} byte di test sotto {clip(arg)}: indica "
                           "una cartella piu precisa", status="fail")
        linted += 1
        tests += _lint_text(data.decode("utf-8", errors="replace"), where, out)
    if not linted:  # S14: niente controllato -> not_run (lo decide lo script)
        out.add(Detail("NO_TEST_FILES", "warning",
                       f"Nessun file *.spec.* o *.test.* letto sotto {clip(arg)}", clip(arg)))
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
        call = event.get("callId")
        known = self.calls.pop(call, None) if isinstance(call, str) else None
        if not error:  # azione riuscita: la mappa tiene solo le azioni in corso
            return
        action = _action_name(metadata)
        selector = _get(metadata, "params", "selector")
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


# errori di uno zip rotto o ostile durante l'apertura o la lettura (CRC e dati compressi
# sbagliati, metodo non supportato, membro cifrato, intestazioni incoerenti)
_ZIP_ERRORS = (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, OSError,
               NotImplementedError, RuntimeError, ValueError, struct.error) + _LZMA_ERRORS

_EOCD = b"PK\x05\x06"
_EOCD_SIZE = 22
_ZIP64_LOCATOR = b"PK\x06\x07"
_ZIP64_LOCATOR_SIZE = 20
_ZIP64_EOCD = b"PK\x06\x06"
_ZIP64_EOCD_SIZE = 56


def _invalid(arg: str, reason: str) -> AvtError:
    return AvtError("TRACE_INVALID", f"Traccia illeggibile: {clip(arg)} ({reason})",
                    status="fail")


def _check_central_directory(path: Path, arg: str) -> None:
    """S12: prima di `zipfile.ZipFile`, che legge tutta la directory centrale, si legge solo
    il record finale (e quello zip64 se c'e) dagli ultimi `ZIP_MAX_COMMENT` + 22 byte: voci
    dichiarate oltre `MAX_MEMBERS` o directory oltre `MAX_CENTRAL_DIR_BYTES` -> `INPUT_TOO_LARGE`;
    record assente o incoerente -> `TRACE_INVALID`."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            # il commento dello zip e lungo al massimo ZIP_MAX_COMMENT byte: il record finale
            # sta per intero negli ultimi _EOCD_SIZE + ZIP_MAX_COMMENT byte
            start = max(0, size - (_EOCD_SIZE + zipfile.ZIP_MAX_COMMENT))
            f.seek(start)
            tail = f.read()
            # come `zipfile._EndRecData`: prima il record senza commento in coda, poi l'ultimo
            # record nella finestra
            if (len(tail) >= _EOCD_SIZE and tail[-_EOCD_SIZE:-_EOCD_SIZE + 4] == _EOCD
                    and tail[-2:] == b"\0\0"):
                pos = len(tail) - _EOCD_SIZE
            else:
                pos = tail.rfind(_EOCD)
            if pos < 0 or len(tail) - pos < _EOCD_SIZE:
                raise _invalid(arg, "record finale assente")
            (_, _, _, _, entries, cd_size, _, _) = struct.unpack(
                "<4sHHHHIIH", tail[pos:pos + _EOCD_SIZE])
            # zip64: come `zipfile._EndRecData64`, il record si legge subito prima del
            # locatore (EOCD - 20 - 56) e il campo offset del locatore si ignora; leggere un
            # altro punto lascerebbe a zipfile un record diverso da quello controllato
            eocd_at = start + pos
            loc_at = eocd_at - _ZIP64_LOCATOR_SIZE
            if loc_at >= 0:
                f.seek(loc_at)
                locator = f.read(_ZIP64_LOCATOR_SIZE)
                if len(locator) == _ZIP64_LOCATOR_SIZE and locator[:4] == _ZIP64_LOCATOR:
                    _, disk, _, disks = struct.unpack("<4sIQI", locator)
                    if disk != 0 or disks > 1:
                        raise _invalid(arg, "zip su piu dischi")
                    record_at = loc_at - _ZIP64_EOCD_SIZE
                    record = b""
                    if record_at >= 0:
                        f.seek(record_at)
                        record = f.read(_ZIP64_EOCD_SIZE)
                    if len(record) < _ZIP64_EOCD_SIZE or record[:4] != _ZIP64_EOCD:
                        raise _invalid(arg, "record zip64 assente o fuori posto")
                    (_, _, _, _, _, _, _, entries, cd_size, _) = struct.unpack(
                        "<4sQHHIIQQQQ", record)
    except OSError as exc:
        raise _invalid(arg, type(exc).__name__) from exc
    if entries > MAX_MEMBERS:
        raise AvtError("INPUT_TOO_LARGE",
                       f"La traccia dichiara {entries} membri (oltre {MAX_MEMBERS}): non viene "
                       "letta", status="fail")
    if cd_size > MAX_CENTRAL_DIR_BYTES:
        raise AvtError("INPUT_TOO_LARGE",
                       f"La directory centrale della traccia supera {MAX_CENTRAL_DIR_BYTES} "
                       "byte: non viene letta", status="fail")


def _read_chunks(zf: zipfile.ZipFile, info: zipfile.ZipInfo):
    """Contenuto di un membro a blocchi di `CHUNK_BYTES` (decompressione incrementale). Solo
    gli errori di apertura e decompressione diventano `TRACE_INVALID`: il codice che consuma
    i blocchi gira fuori da questo `try`."""
    try:
        with zf.open(info) as member:
            while True:
                data = member.read(CHUNK_BYTES)
                if not data:
                    return
                yield data
    except _ZIP_ERRORS as exc:
        raise _invalid(info.filename, type(exc).__name__) from exc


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
    _check_central_directory(path, arg)
    summary = _Summary()
    ignored = read = extracted = 0
    try:
        zf = zipfile.ZipFile(path)
    except _ZIP_ERRORS as exc:
        raise _invalid(arg, type(exc).__name__) from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:  # gia escluso dal record finale; per sicurezza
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


# ---------------------------------------------------------------- esecuzione (K13)
#
# `run` e `flaky` lanciano `npx --no-install playwright test --reporter=json` nella radice
# (Playwright legge la configurazione del progetto: e l'uso previsto, K13). `--no-install`: npx
# non scarica mai pacchetti; nessuno script scarica i browser. Il report JSON su stdout e un
# input ostile: al massimo `MAX_TOOL_OUTPUT` byte (oltre -> `error`), annidamento e numero di
# nodi visitati con un tetto, titoli e messaggi tagliati.

RUN_TIMEOUT_S = 30 * 60
MAX_REPEAT = 100  # ripetizioni di pw-flaky
MAX_FLAKY_TESTS = 50  # filtri di --tests
MAX_FILTER_CHARS = 500
MAX_GREP_CHARS = 1000
MAX_REPORT_NODES = 200_000  # suite, spec, test e risultati visitati nel report
MAX_SUITE_DEPTH = 50
MAX_TESTS = 10_000  # test distinti (file, riga, titolo, progetto) ricordati
_TITLE_PART_CHARS = 100
_TITLE_CHARS = 300
_ERROR_CHARS = 300
_ERROR_READ_CHARS = 4000

_PROJECT = re.compile(r"[A-Za-z0-9_.-]{1,50}")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_SPACES = re.compile(r"\s+")
_LINE_SUFFIX = re.compile(r":\d+(?::\d+)?$")
_REPORT_START = re.compile(r"(?m)^\{")
_NOT_INSTALLED = re.compile(
    r"canceled due to missing packages|could not determine executable to run"
    r"|cannot find module ['\"](?:@playwright/test|playwright)"
    r"|playwright: (?:command )?not found|'playwright' is not recognized"
    r"|please install @playwright/test", re.IGNORECASE)
_BROWSER_MISSING = "Executable doesn't exist"
_NO_TESTS = "No tests found"

# il report va su stdout: le variabili che lo manderebbero in un file si tolgono; npm non
# controlla aggiornamenti (nessuna rete)
PLAYWRIGHT_ENV = {"PLAYWRIGHT_JSON_OUTPUT_NAME": None, "PLAYWRIGHT_JSON_OUTPUT_FILE": None,
                  "PLAYWRIGHT_JSON_OUTPUT_DIR": None, "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1",
                  "NPM_CONFIG_UPDATE_NOTIFIER": "false"}

_STATUS_OF = {"expected": "passed", "unexpected": "failed", "flaky": "flaky",
              "skipped": "skipped"}
_RANK = {"skipped": 0, "passed": 1, "flaky": 2, "failed": 3}


def _report_error(message: str) -> AvtError:
    return AvtError("TOOL_ERROR", clip(message, 400), status="error")


def _load_json(text: str):
    """Il report JSON; se stdout ha righe di rumore attorno (log del webServer), il report
    dalla prima riga che inizia con `{`."""
    try:
        return json.loads(text)
    except RecursionError as exc:
        raise _report_error("report di Playwright troppo annidato") from exc
    except ValueError:
        pass
    start = _REPORT_START.search(text)
    if start is not None:
        try:
            return json.JSONDecoder().raw_decode(text, start.start())[0]
        except RecursionError as exc:
            raise _report_error("report di Playwright troppo annidato") from exc
        except ValueError:
            pass
    raise _report_error("uscita di Playwright non leggibile come JSON")


def _message(value) -> str:
    """Testo di un errore di Playwright: senza colori ANSI, spazi compattati, tagliato."""
    text = value.get("message") if isinstance(value, dict) else value
    if not isinstance(text, str):
        text = value.get("value") if isinstance(value, dict) else None
    if not isinstance(text, str) or not text:
        return ""
    text = _ANSI.sub("", text[:_ERROR_READ_CHARS])
    return clip(_SPACES.sub(" ", text).strip(), _ERROR_CHARS)


def _result_error(result: dict) -> str:
    text = _message(result.get("error"))
    if not text and isinstance(result.get("errors"), list):
        for item in result["errors"][:10]:
            text = _message(item)
            if text:
                break
    return text


def _report_file(root: Path | None, root_dir, file) -> str:
    """Percorso del file di un test relativo alla radice: `file` e relativo a `config.rootDir`;
    se la cartella non sta dentro la radice, il percorso cosi come lo da il report."""
    if not isinstance(file, str) or not file or "\x00" in file:
        return "?"
    if (root is not None and isinstance(root_dir, str) and 0 < len(root_dir) <= 4096
            and "\x00" not in root_dir and len(file) <= 4096 and os.path.isabs(root_dir)):
        full = Path(os.path.normpath(os.path.join(root_dir, file)))
        for base in (Path(os.path.normpath(Path(root))), Path(root).resolve()):
            try:
                return clip(full.relative_to(base).as_posix())
            except ValueError:
                continue
    return clip(file[:4096].replace("\\", "/"))


def _line_of(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 \
        else None


class _Report:
    """Report normalizzato: conti per esito, test distinti (al massimo `MAX_TESTS`), errori
    fuori dai test."""

    def __init__(self) -> None:
        self.counts = {"passed": 0, "failed": 0, "skipped": 0, "flaky": 0}
        self.tests: dict[tuple, dict] = {}
        self.unlisted = 0
        self.errors: list[str] = []
        self.errors_total = 0
        self.nodes = 0

    def visit(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_REPORT_NODES:
            raise _report_error(f"report di Playwright oltre {MAX_REPORT_NODES} voci")

    @property
    def executed(self) -> int:
        return self.counts["passed"] + self.counts["failed"] + self.counts["flaky"]


def _shape(message: str) -> AvtError:
    return _report_error(f"report di Playwright non valido: {message}")


def _list(container: dict, key: str) -> list:
    value = container.get(key, [])
    if not isinstance(value, list):
        raise _shape(f"'{key}' non e un elenco")
    return value


def _add_test(report: _Report, root: Path | None, root_dir, spec: dict, suite: dict,
              titles: tuple, case) -> None:
    if not isinstance(case, dict):
        raise _shape("un test non e un oggetto")
    raw_status = case.get("status")
    status = _STATUS_OF.get(raw_status, "failed") if isinstance(raw_status, str) else "failed"
    report.counts[status] += 1
    expected = case.get("expectedStatus")
    expected = expected if isinstance(expected, str) else "passed"
    runs = passes = 0
    error = ""
    for result in _list(case, "results"):
        report.visit()
        if not isinstance(result, dict):
            raise _shape("un risultato non e un oggetto")
        outcome = result.get("status")
        if not isinstance(outcome, str) or outcome in ("skipped", "interrupted"):
            continue
        runs += 1
        if outcome == expected:
            passes += 1
        elif not error:
            error = _result_error(result) or f"esito {clip(outcome, 30)}"
    if status == "failed" and not error:
        error = "esito sconosciuto" if raw_status not in _STATUS_OF else "nessun messaggio"
    file = spec.get("file") if spec.get("file") is not None else suite.get("file")
    title = spec.get("title")
    parts = titles + ((clip(title, _TITLE_PART_CHARS),) if isinstance(title, str) else ())
    project = case.get("projectName")
    entry_key = (file if isinstance(file, str) else None, _line_of(spec.get("line")),
                 parts, project if isinstance(project, str) else "")
    entry = report.tests.get(entry_key)
    if entry is None:
        if len(report.tests) >= MAX_TESTS:
            report.unlisted += 1
            return
        entry = {"title": clip(" › ".join(parts) or "?", _TITLE_CHARS),
                 "file": _report_file(root, root_dir, file), "line": entry_key[1],
                 "project": clip(entry_key[3], 50), "status": status, "runs": 0, "passes": 0,
                 "error": None}
        report.tests[entry_key] = entry
    elif _RANK[status] > _RANK[entry["status"]]:
        entry["status"] = status
    entry["runs"] += runs
    entry["passes"] += passes
    if error and entry["error"] is None:
        entry["error"] = error


def _parse(text: str, root: Path | None) -> _Report:
    data = _load_json(text)
    if not isinstance(data, dict) or not isinstance(data.get("suites"), list):
        raise _shape("manca l'elenco 'suites'")
    config_ = data.get("config")
    root_dir = config_.get("rootDir") if isinstance(config_, dict) else None
    report = _Report()
    stack = [(suite, 1, ()) for suite in reversed(data["suites"])]
    while stack:
        suite, depth, titles = stack.pop()
        report.visit()
        if not isinstance(suite, dict):
            raise _shape("una suite non e un oggetto")
        if depth > MAX_SUITE_DEPTH:
            raise _report_error(f"report di Playwright con suite annidate oltre "
                                f"{MAX_SUITE_DEPTH} livelli")
        title = suite.get("title")
        # il primo livello e il file: il suo titolo non entra nel nome del test
        if depth > 1 and isinstance(title, str) and title:
            titles = titles + (clip(title, _TITLE_PART_CHARS),)
        for spec in _list(suite, "specs"):
            report.visit()
            if not isinstance(spec, dict):
                raise _shape("uno spec non e un oggetto")
            for case in _list(spec, "tests"):
                report.visit()
                _add_test(report, root, root_dir, spec, suite, titles, case)
        for child in reversed(_list(suite, "suites")):
            stack.append((child, depth + 1, titles))
    errors = data.get("errors", [])
    if isinstance(errors, list):
        for item in errors:
            report.visit()
            report.errors_total += 1
            if len(report.errors) < 10:
                report.errors.append(_message(item) or "errore senza messaggio")
    return report


def parse_report(json_text: str) -> tuple[dict, list[dict]]:
    """Conti (`passed`, `failed`, `skipped`, `flaky`) e test distinti di un report JSON di
    Playwright (percorsi relativi a `config.rootDir`). Report illeggibile -> `TOOL_ERROR`."""
    report = _parse(json_text, None)
    return dict(report.counts), [dict(e) for e in report.tests.values()]


# ---------------------------------------------------------------- argomenti

def _args_invalid(message: str) -> AvtError:
    return AvtError("ARGS_INVALID", message)


def _has_control(value: str) -> bool:
    """Caratteri di controllo (codice < 32, compresi NUL, CR e LF) o DEL."""
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _check_grep(grep: str | None) -> None:
    if grep is None:
        return
    if (not isinstance(grep, str) or not grep or len(grep) > MAX_GREP_CHARS
            or _has_control(grep) or grep.startswith("-")):
        raise _args_invalid(f"--grep non valido (1-{MAX_GREP_CHARS} caratteri, senza caratteri "
                            f"di controllo e senza '-' iniziale): {clip(grep)!r}")


def _check_project(project: str | None) -> None:
    if project is None:
        return
    if (not isinstance(project, str) or not _PROJECT.fullmatch(project)
            or project.startswith("-")):
        raise _args_invalid(f"--project non valido (1-50 caratteri tra A-Z a-z 0-9 _ . -, senza "
                            f"'-' iniziale): {clip(project)!r}")


def _check_filters(root: Path, tests: list[str]) -> None:
    if not isinstance(tests, list) or not tests:
        raise _args_invalid("--tests: indica almeno un test (file, file:riga o parte del nome)")
    if len(tests) > MAX_FLAKY_TESTS:
        raise _args_invalid(f"--tests: al massimo {MAX_FLAKY_TESTS} test, non {len(tests)}")
    base_root = Path(os.path.normpath(Path(root)))
    for value in tests:
        if (not isinstance(value, str) or not value or len(value) > MAX_FILTER_CHARS
                or _has_control(value) or value.startswith("-")):
            raise _args_invalid(f"--tests: filtro non valido (1-{MAX_FILTER_CHARS} caratteri, "
                                f"senza caratteri di controllo e senza '-' iniziale): "
                                f"{clip(value)!r}")
        path = _LINE_SUFFIX.sub("", value)
        parts = path.replace("\\", "/").split("/")
        if os.path.isabs(path) or ".." in parts:  # S13: un percorso resta dentro la radice
            full = Path(os.path.normpath(base_root / path))
            inside = full.is_relative_to(base_root) or \
                full.resolve(strict=False).is_relative_to(base_root.resolve())
            if not inside:
                raise AvtError("INPUT_OUTSIDE_ROOT",
                               f"--tests: il percorso deve stare dentro la radice: {clip(value)}",
                               status="fail")


def _repeat(root: Path, repeat: int | None) -> int:
    if repeat is None:
        value = _parameter(root, "playwright.flaky_repeats")
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_REPEAT:
            raise AvtError("PARAMETER_INVALID", f"playwright.flaky_repeats deve essere un "
                           f"intero tra 1 e {MAX_REPEAT}, non {clip(value)}")
        return value
    if isinstance(repeat, bool) or not isinstance(repeat, int) or not 1 <= repeat <= MAX_REPEAT:
        raise _args_invalid(f"--repeat deve essere un intero tra 1 e {MAX_REPEAT}, "
                            f"non {clip(repeat)}")
    return repeat


def _pass_rate(root: Path) -> float:
    value = _parameter(root, "playwright.flaky_pass_rate")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 1:
        raise AvtError("PARAMETER_INVALID", f"playwright.flaky_pass_rate deve essere un numero "
                       f"in (0, 1], non {clip(value)}")
    return float(value)


def flaky_settings(root: Path, repeat: int | None) -> tuple[int, float]:
    """(ripetizioni, soglia) di pw-flaky: `repeat` o `playwright.flaky_repeats`, e
    `playwright.flaky_pass_rate`, controllati."""
    return _repeat(root, repeat), _pass_rate(root)


def _parameter(root: Path, name: str):
    return config.load_parameters(root, scheduler.profile(root)).get(name)


# ---------------------------------------------------------------- esecuzione

def _npx(root: Path) -> list[str]:
    """`tools.npx` di project.yaml (un programma relativo si risolve dalla radice) o `npx`."""
    project = None
    if (paths.area_path(root, "config") / "project.yaml").is_file():
        project = config.load_project(root)
    command = tools.declared_command("npx", project) or ["npx"]
    first = command[0]
    if ("/" in first or "\\" in first) and not os.path.isabs(first):
        command[0] = tools.resolve(first, root) or str(Path(root) / first)
    return command


def _not_installed(message: str) -> tuple[str, None, list[Detail]]:
    return "not_run", None, [Detail("PLAYWRIGHT_NOT_INSTALLED", "warning", message)]


def _fault(code: str, message: str) -> tuple[str, None, list[Detail]]:
    return "error", None, [Detail(code, "error", clip(message, 400))]


def _execute(root: Path, extra: list[str]) -> tuple[str, "_Report | None", list[Detail]]:
    """Esegue Playwright; ("ok", report, []) o (stato, None, rilievi) per un guasto."""
    argv = _npx(root) + ["--no-install", "playwright", "test", "--reporter=json"] + extra
    try:
        run = tools.run(argv, root, RUN_TIMEOUT_S, PLAYWRIGHT_ENV)
    except AvtError as exc:
        if exc.code != "ARGS_INVALID":
            raise
        # S16: ARGS_INVALID e sempre `error` (anche da `tools.run`, che rifiuta gli argomenti
        # che cmd.exe interpreterebbe quando npx e un lanciatore .cmd/.bat): qui si aggiunge
        # solo il suggerimento.
        raise AvtError("ARGS_INVALID",
                       f"{exc.message}. npx e un lanciatore .cmd: cmd.exe non ammette & | < > "
                       "^ % negli argomenti; usa una forma equivalente (per esempio "
                       "--grep REQ-001[23] invece di REQ-0012|REQ-0013)") from exc
    if run.missing:
        return _not_installed("npx non trovato: Playwright non eseguito (test non eseguiti)")
    if run.timed_out:
        return _fault("TOOL_TIMEOUT", f"Playwright oltre il tempo massimo di {RUN_TIMEOUT_S} s")
    if run.returncode is None:
        return _fault("TOOL_ERROR", "Playwright non avviato: "
                      f"{run.stderr.strip() or 'motivo ignoto'}")
    if run.truncated:
        return _fault("TOOL_ERROR", "uscita di Playwright oltre il tetto: report non affidabile")
    try:
        report = _parse(run.stdout, root)
    except AvtError as exc:
        if exc.code != "TOOL_ERROR":
            raise
        if _NOT_INSTALLED.search(run.stderr[:65536]) or _NOT_INSTALLED.search(run.stdout[:65536]):
            return _not_installed("Playwright non installato nel progetto (npx --no-install non "
                                  "scarica pacchetti): test non eseguiti")
        tail = _message(run.stderr.strip()[-_ERROR_READ_CHARS:])
        return _fault("TOOL_ERROR", f"{exc.message} (uscita {run.returncode})"
                      + (f": {tail}" if tail else ""))
    failed = [e for e in report.tests.values() if e["status"] == "failed"]
    if (failed and not report.counts["passed"] and not report.counts["flaky"]
            and all(_BROWSER_MISSING in (e["error"] or "") for e in failed)):
        return _not_installed("browser di Playwright non installati: lo script non li scarica "
                              "(serve `npx playwright install`, con rete): test non eseguiti")
    return "ok", report, []


def _where(entry: dict) -> str:
    return f"{entry['file']}:{entry['line']}" if entry["line"] else entry["file"]


def _name(entry: dict) -> str:
    return f"{entry['title']} [{entry['project']}]" if entry["project"] else entry["title"]


def _outside_tests(report: _Report) -> tuple[str, list[Detail]] | None:
    """Esito quando nessun test e stato eseguito, oppure None. Nessun test trovato o tutti
    saltati -> `not_run`; errori della configurazione senza test -> `error`."""
    if report.executed:
        return None
    if report.errors_total and not any(_NO_TESTS in e for e in report.errors):
        return "error", [Detail("TOOL_ERROR", "error",
                                f"Playwright non ha eseguito test: {report.errors[0]}")]
    return "not_run", [Detail("NO_TESTS_RUN", "warning",
                              "Nessun test eseguito (nessun test trovato o tutti saltati): non "
                              "e un successo")]


def _global_errors(report: _Report) -> list[Detail]:
    details = [Detail("RUN_ERROR", "error", f"Errore fuori dai test: {message}")
               for message in report.errors]
    if report.errors_total > len(report.errors):
        details.append(Detail("RUN_ERROR", "error",
                              f"Altri {report.errors_total - len(report.errors)} errori fuori "
                              "dai test"))
    return details


def _unlisted(report: _Report) -> list[Detail]:
    if not report.unlisted:
        return []
    return [Detail("TESTS_UNLISTED", "warning",
                   f"Oltre {MAX_TESTS} test distinti: {report.unlisted} esecuzioni contate ma "
                   "non elencate")]


def run(root: Path, grep: str | None, project: str | None) -> tuple[str, dict, list[Detail]]:
    """`pw-run.py`: esegue i test e normalizza il report (K13). Restituisce (stato, conti
    `passed`/`failed`/`skipped`/`flaky` e `errors_outside_tests`, rilievi)."""
    _check_grep(grep)
    _check_project(project)
    extra: list[str] = []
    if grep is not None:
        extra += ["--grep", grep]
    if project is not None:
        extra += ["--project", project]
    counts = {"passed": 0, "failed": 0, "skipped": 0, "flaky": 0, "errors_outside_tests": 0}
    state, report, details = _execute(Path(root), extra)
    if report is None:
        return state, counts, details
    counts = dict(report.counts, errors_outside_tests=report.errors_total)
    empty = _outside_tests(report)
    if empty:
        return empty[0], counts, empty[1]
    for entry in report.tests.values():
        if entry["status"] == "failed":
            details.append(Detail("TESTS_FAILED", "error",
                                  f"Test fallito: {_name(entry)}: {entry['error']}",
                                  _where(entry)))
        elif entry["status"] == "flaky":
            details.append(Detail("TEST_FLAKY", "warning",
                                  f"Test riuscito solo al nuovo tentativo: {_name(entry)}",
                                  _where(entry)))
    details += _global_errors(report) + _unlisted(report)
    status = "fail" if counts["failed"] or report.errors_total else "pass"
    return status, counts, cap_details(details)


def _percent(value: float) -> str:
    return f"{round(value * 100, 1):g}%"


def _rate_percent(passes: int, runs: int) -> str:
    """Percentuale con un decimale troncata (aritmetica intera): 20000 su 20001 e 99.9%, mai
    un 100% che nasconde un fallimento."""
    tenths = passes * 1000 // runs
    return f"{tenths // 10}%" if tenths % 10 == 0 else f"{tenths // 10}.{tenths % 10}%"


def flaky(root: Path, tests: list[str], repeat: int | None,
          stats: dict | None = None) -> tuple[str, list[dict], list[Detail]]:
    """`pw-flaky.py`: ripete i test `repeat` volte (`--repeat-each`, senza nuovi tentativi) e
    calcola il tasso di successo di ciascuno: sotto `playwright.flaky_pass_rate` e sopra 0 ->
    `FLAKY`; 0 -> `TESTS_FAILED` (K13). Restituisce (stato, test, rilievi); `stats`, se dato,
    riceve `errors_outside_tests` (errori del report fuori dai test)."""
    root = Path(root)
    _check_filters(root, tests)
    count, threshold = flaky_settings(root, repeat)
    state, report, details = _execute(
        root, ["--repeat-each", str(count), "--retries=0", "--max-failures=0", *tests])
    if stats is not None:
        stats["errors_outside_tests"] = report.errors_total if report is not None else 0
    if report is None:
        return state, [], details
    out: list[dict] = []
    bad = 0
    for entry in report.tests.values():
        runs, passes = entry["runs"], entry["passes"]
        out.append({"title": entry["title"], "file": entry["file"], "line": entry["line"],
                    "project": entry["project"], "runs": runs, "passes": passes,
                    "pass_rate": round(passes / runs, 4) if runs else None})  # solo uscita
        if not runs:
            continue
        if passes == 0:
            bad += 1
            details.append(Detail("TESTS_FAILED", "error",
                                  f"Test mai riuscito in {runs} esecuzioni: {_name(entry)}: "
                                  f"{entry['error'] or 'nessun messaggio'}", _where(entry)))
        elif passes / runs < threshold:  # confronto senza arrotondare
            bad += 1
            details.append(Detail("FLAKY", "error",
                                  f"Test instabile: {_name(entry)}: riuscito {passes} volte su "
                                  f"{runs} ({_rate_percent(passes, runs)}, "
                                  f"soglia {_percent(threshold)})",
                                  _where(entry)))
    empty = _outside_tests(report)
    if empty:
        return empty[0], out, empty[1]
    details += _global_errors(report)
    if report.unlisted:
        details.append(Detail("TESTS_UNLISTED", "error",
                              f"Oltre {MAX_TESTS} test distinti: {report.unlisted} esecuzioni "
                              "non valutate"))
    if bad or report.errors_total:
        status = "fail"
    else:
        status = "error" if report.unlisted else "pass"
    return status, out, cap_details(details)
