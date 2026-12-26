"""Riassunto di una traccia Playwright (K13 del piano 1C-4).

`trace_summary` legge uno zip di traccia come input ostile: mai `extractall`, solo i membri
`*.trace` e `*.network` con nomi puliti, letti a blocchi contando i byte estratti (tetto
`MAX_EXTRACTED_BYTES`), righe JSON illeggibili o troppo annidate saltate e contate."""

import json
import os
import re
import struct
import zipfile
import zlib
from pathlib import Path

from avt import inputs
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import clip

try:  # il modulo lzma puo mancare in un Python compilato senza liblzma
    import lzma
    _LZMA_ERRORS: tuple = (lzma.LZMAError,)
except ImportError:  # pragma: no cover - dipende dalla build di Python
    _LZMA_ERRORS = ()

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
    root, path = inputs.resolve(root, arg, kind="file", label="Traccia",
                                missing_code="TRACE_NOT_FOUND")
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
    where = clip(rel_posix(root, path))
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
