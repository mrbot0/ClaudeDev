"""Contratto di uscita degli script: un solo JSON su stdout."""
import argparse
import json
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

from .errors import AvtError
from .redact import redact


def print_crash(exc: BaseException) -> None:
    """Dove è nato un errore imprevisto, su stderr: tipo e posizioni nel codice. Non il messaggio, che
    può contenere il testo di un file letto."""
    seen: BaseException | None = exc
    for _ in range(10):
        if seen is None:
            return
        print(type(seen).__name__, file=sys.stderr)
        for frame in traceback.extract_tb(seen.__traceback__)[-20:]:
            print(f"  {Path(frame.filename).name}:{frame.lineno} {frame.name}", file=sys.stderr)
        seen = seen.__cause__ or seen.__context__


class Status(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    ERROR = "error"
    NOT_RUN = "not_run"


EXIT_CODES = {Status.PASS: 0, Status.FAIL: 1, Status.ERROR: 2, Status.NOT_RUN: 3}


@dataclass
class Detail:
    code: str
    severity: str
    message: str
    where: str | None = None


@dataclass
class Result:
    tool: str
    version: str
    status: Status
    summary: str
    details: list[Detail] = field(default_factory=list)
    duration_ms: int = 0
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        out = {
            "tool": self.tool,
            "version": self.version,
            "status": Status(self.status).value,
            "summary": self.summary,
            "details": [asdict(d) for d in self.details],
            "duration_ms": self.duration_ms,
        }
        out.update(self.extra)
        return out


class _ArgsInvalid(Exception):
    pass


def _error_result(tool, version, code, message, status=Status.ERROR) -> Result:
    return Result(tool, version, status, message, [Detail(code, "error", message)])


def _emit(result: Result) -> None:
    data = json.dumps(result.to_dict(), ensure_ascii=False, default=str)
    out = sys.stdout
    try:
        out.buffer.write((data + "\n").encode("utf-8", "replace"))  # un surrogato isolato -> ?
        out.buffer.flush()
    except AttributeError:  # stdout senza buffer binario (es. cattura dei test)
        out.write(data + "\n")
        out.flush()


def run_cli(tool: str, version: str, parser: argparse.ArgumentParser,
            handler: Callable[[argparse.Namespace], Result],
            argv: list[str] | None = None) -> int:
    start = time.perf_counter()

    def _raise(message):
        raise _ArgsInvalid(message)

    original_error = parser.error
    parser.error = _raise  # type: ignore[method-assign]
    try:
        try:
            args = parser.parse_args(argv)
            result = handler(args)
            if not isinstance(result, Result):
                raise TypeError(
                    f"il gestore ha restituito {type(result).__name__} invece di Result")
            result.to_dict()  # verifica anticipata della forma
        except SystemExit as e:
            if e.code in (0, None):  # --help / --version: comportamento argparse
                raise
            result = _error_result(tool, version, "ARGS_INVALID",
                                   "argomenti non validi (vedi stderr)")
        except _ArgsInvalid as e:
            print(f"{parser.prog}: errore: {e}", file=sys.stderr)
            result = _error_result(tool, version, "ARGS_INVALID",
                                   f"argomenti non validi: {e}")
        except AvtError as e:
            try:
                status = Status(e.status)
            except ValueError:
                status = Status.ERROR
            result = _error_result(tool, version, e.code, e.message, status)
        except Exception as e:  # noqa: BLE001
            print_crash(e)
            result = _error_result(tool, version, "INTERNAL_ERROR",
                                   f"errore interno: {type(e).__name__}: {redact(str(e)[:4000])[:300]}")
    finally:
        parser.error = original_error  # type: ignore[method-assign]
    result.duration_ms = int((time.perf_counter() - start) * 1000)
    _emit(result)
    return EXIT_CODES[Status(result.status)]
