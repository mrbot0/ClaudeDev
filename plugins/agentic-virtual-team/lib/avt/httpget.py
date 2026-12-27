"""Una sola richiesta GET verso un indirizzo gia ammesso da `checks_target` (M1).

`http.client` non segue i reindirizzamenti e non legge i proxy dell'ambiente. L'attesa ha una
scadenza unica: il tempo massimo del socket da solo ricomincerebbe a ogni byte ricevuto, e non vale
per il DNS."""
import http.client
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

from .text import clip

TIMEOUT_S = 10.0
MAX_BODY_BYTES = 1024 * 1024
MAX_HEADER_BYTES = 1024 * 1024
_KEPT = "/%:@!$&()*+,;=~-._?"


@dataclass
class Response:
    status: int
    pairs: list[tuple[str, str]]  # intestazioni nell'ordine ricevuto, ripetizioni comprese
    body: bytes  # al massimo `MAX_BODY_BYTES`
    truncated: bool

    @property
    def headers(self) -> dict[str, str]:
        """Nomi in minuscolo; piu valori uniti da `, `."""
        out: dict[str, str] = {}
        for name, value in self.pairs:
            name = name.lower()
            out[name] = f"{out[name]}, {value}" if name in out else value
        return out


class RequestFailed(Exception):
    """Nessuna risposta utilizzabile: il testo dice perche."""


class _Bounded:
    """Il flusso della risposta con un tetto di byte: `http.client` ne ha solo per riga."""

    def __init__(self, stream) -> None:
        self.stream, self.left = stream, MAX_HEADER_BYTES

    def readline(self, limit: int = -1) -> bytes:
        line = self.stream.readline(limit)
        self.left -= len(line)
        if self.left < 0:
            raise RequestFailed(f"intestazioni oltre {MAX_HEADER_BYTES} byte")
        return line

    def __getattr__(self, name):
        return getattr(self.stream, name)


class _Answer(http.client.HTTPResponse):
    def begin(self) -> None:
        self.fp = _Bounded(self.fp)
        super().begin()
        if self.fp is not None:  # il tetto vale per le intestazioni, non per il corpo a pezzi
            self.fp = self.fp.stream

    def _read_status(self):
        """Salta le risposte provvisorie (103 Early Hints): `http.client` salta solo 100."""
        while True:
            version, status, reason = super()._read_status()
            if not 102 <= status < 200:
                return version, status, reason
            http.client.parse_headers(self.fp)


def get(url: str, headers: Mapping[str, str] | None = None, *, body: bool = True,
        timeout_s: float | None = None) -> Response:
    """La risposta a `GET url`; con `body=False` il corpo non si legge. L'host e solo quello di
    `url`: percorso e intestazioni non lo cambiano. Senza risposta entro `timeout_s` (di norma
    `TIMEOUT_S`) o con un errore di rete -> `RequestFailed`."""
    limit = TIMEOUT_S if timeout_s is None else timeout_s
    parts = urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    # senza porta `http.client` la cerca dopo i due punti dell'host, anche in `::1`
    port = kind.default_port if parts.port is None else parts.port
    connection = kind(parts.hostname, port, timeout=limit)
    connection.response_class = _Answer
    outcome: list = []

    def ask() -> None:
        try:
            target = quote(parts.path or "/", safe=_KEPT + "'")
            target += f"?{quote(parts.query, safe=_KEPT)}" if parts.query else ""
            connection.request("GET", target, headers={
                "User-Agent": "avt", "Accept-Encoding": "identity", "Connection": "close",
                **(headers or {})})
            answer = connection.getresponse()
            data = answer.read(MAX_BODY_BYTES + 1) if body else b""
            outcome.append(Response(answer.status, answer.getheaders(), data[:MAX_BODY_BYTES],
                                    len(data) > MAX_BODY_BYTES))
        except RequestFailed as exc:
            outcome.append(exc)
        except OSError as exc:
            outcome.append(RequestFailed(clip(f"{type(exc).__name__}: {exc}")))
        except (http.client.HTTPException, ValueError) as exc:  # il testo puo venire dal server
            outcome.append(RequestFailed(type(exc).__name__))
        finally:
            connection.close()

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    worker.join(limit)
    if not outcome:
        raise RequestFailed(f"nessuna risposta completa entro {limit:g} s")
    if isinstance(outcome[0], RequestFailed):
        raise outcome[0]
    return outcome[0]
