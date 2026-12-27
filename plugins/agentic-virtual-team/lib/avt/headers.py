"""Intestazioni di sicurezza di una pagina in esecuzione (05 §5.4, M1 del piano 2A).

Una sola GET verso un indirizzo ammesso da `checks_target.check_url`. `evaluate` giudica i valori,
non la sola presenza. Il corpo non si legge. I messaggi non riportano mai valori ricevuti (nonce,
cookie, parametri): solo nomi, parole note e numeri."""

import http.client
import re
import threading
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from avt import checks_target
from avt.result import Detail
from avt.text import cap_details, clip

TIMEOUT_S = 10.0
MAX_BYTES = 1024 * 1024
MIN_HSTS_S = 31_536_000  # un anno: OWASP ASVS 5.0, 3.4.1
TRIAL_HSTS_S = 86_400  # un giorno: da qui a un anno e una fase di avvio, non un errore

_HTML = {"", "text/html", "application/xhtml+xml", "image/svg+xml"}
_DIGITS = re.compile(r'"?([0-9]+)"?')
_NONCE_OR_HASH = re.compile(r"'(?:nonce|sha(?:256|384|512))-[^']+'")
_ANY_HOST = re.compile(r"(?:[a-z][a-z0-9+.-]*://)?\*(?::[0-9*]+)?(?:/.*)?")
_BROAD_SCHEMES = {"http:", "https:", "data:", "blob:", "ws:", "wss:"}
# parole intere del nome (`connect.sid`, `authToken`): `sidebar` e `author` non sono sessioni
_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_SESSION_WORDS = {"sid", "sess", "sessione", "auth", "oauth", "authorization", "jwt", "remember",
                  "login"}
_SESSION = re.compile(r"session|sessid|token", re.I)
# nomi predefiniti di ASP.NET, WordPress e Symfony; `C1`, `C2`: pezzi di un cookie lungo
_DEFAULT_SESSIONS = re.compile(r"\.AspNetCore\.(?:Identity\.\w+|Cookies)(?:C[0-9]+)?|\.ASPXAUTH"
                               r"|wordpress_(?:logged_in|sec)_\w+|rememberme", re.I)
_CSRF = re.compile(r"csrf|xsrf", re.I)
_REFERRER_OK = {"no-referrer", "same-origin", "origin", "strict-origin", "origin-when-cross-origin",
                "strict-origin-when-cross-origin"}
_REFERRER = _REFERRER_OK | {"unsafe-url", "no-referrer-when-downgrade"}

Pairs = list[tuple[str, str]]


# ---------------------------------------------------------------- richiesta

class _Bounded:
    """Il flusso della risposta con un tetto di byte: `http.client` ne ha solo per riga."""

    def __init__(self, stream) -> None:
        self.stream, self.left = stream, MAX_BYTES

    def readline(self, limit: int = -1) -> bytes:
        line = self.stream.readline(limit)
        self.left -= len(line)
        if self.left < 0:
            raise http.client.HTTPException(f"intestazioni oltre {MAX_BYTES} byte")
        return line

    def __getattr__(self, name):
        return getattr(self.stream, name)


class _Response(http.client.HTTPResponse):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fp = _Bounded(self.fp)

    def _read_status(self):
        """Salta le risposte provvisorie (103 Early Hints): `http.client` salta solo 100."""
        while True:
            version, status, reason = super()._read_status()
            if not 102 <= status < 200:
                return version, status, reason
            http.client.parse_headers(self.fp)


def _ask(url: str) -> tuple[int, Pairs]:
    """Stato e intestazioni nell'ordine ricevuto, ripetizioni comprese. `http.client` non segue i
    reindirizzamenti e non usa i proxy dell'ambiente."""
    parts = urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname, parts.port, timeout=TIMEOUT_S)
    connection.response_class = _Response
    try:
        path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._")
        query = f"?{quote(parts.query, safe='/%:@!$&()*+,;=~-._?')}" if parts.query else ""
        connection.request("GET", path + query, headers={
            "User-Agent": "avt-security-headers", "Accept": "text/html,*/*;q=0.8",
            "Connection": "close"})
        answer = connection.getresponse()
        return answer.status, answer.getheaders()
    finally:
        connection.close()


def fetch(url: str) -> tuple[int, Pairs] | str:
    """La risposta, o perche non c'e. L'attesa ha una scadenza unica: il tempo massimo del socket
    ricomincerebbe a ogni byte e non vale per il DNS."""
    outcome: list = []

    def ask() -> None:
        try:
            outcome.append(_ask(url))
        except (OSError, http.client.HTTPException, ValueError) as exc:
            outcome.append(f"nessuna risposta utilizzabile ({type(exc).__name__})")

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    worker.join(TIMEOUT_S)
    return outcome[0] if outcome else f"nessuna risposta entro {TIMEOUT_S:g} s"


# ---------------------------------------------------------------- valutazione

def _weak(name: str, message: str, severity: str = "error") -> Detail:
    return Detail("HEADER_WEAK", severity, f"{name}: {message}", name)


def _missing(name: str, message: str, severity: str = "error") -> Detail:
    return Detail("HEADER_MISSING", severity, f"{name}: {message}", name)


def _values(pairs: Pairs, name: str) -> list[str]:
    return [value.strip() for key, value in pairs if key.lower() == name.lower()]


def _hsts(https: bool, values: list[str]) -> list[Detail]:
    name = "Strict-Transport-Security"
    if not https:
        return [_weak(name, "inviata su http, dove i browser la ignorano", "warning") if values else
                _missing(name, "non verificabile su http: controlla l'ambiente in https", "warning")]
    if not values:
        return [_missing(name, "assente: il browser accetta ancora http")]
    out = []
    if len(values) > 1:
        out.append(_weak(name, "ripetuta: i browser usano solo la prima", "warning"))
    directives = [d.strip().partition("=") for d in values[0].split(";") if d.strip()]
    names = [d[0].strip().lower() for d in directives]
    age = next((_DIGITS.fullmatch(d[2].strip()) for d, n in zip(directives, names)
                if n == "max-age"), None)
    if age is None or len(set(names)) != len(names):
        return out + [_weak(name, "valore non valido (max-age assente, illeggibile o direttive "
                                  "ripetute): i browser la ignorano")]
    seconds = int(age[1][:18])  # oltre 18 cifre conta solo che sia enorme
    if seconds < MIN_HSTS_S:
        out.append(_weak(name, f"max-age={seconds}: almeno {MIN_HSTS_S} secondi (un anno)"
                         if seconds else "max-age=0 disattiva la protezione",
                         "warning" if seconds >= TRIAL_HSTS_S else "error"))
    if "includesubdomains" not in names:
        out.append(_weak(name, "senza includeSubDomains i sottodomini restano su http", "warning"))
    return out


def _policies(values: list[str]) -> list[dict[str, list[str]]]:
    """Le politiche CSP in vigore: una per intestazione o parte separata da virgola. Di una
    direttiva ripetuta vale la prima."""
    out = []
    for text in ",".join(values).split(","):
        policy: dict[str, list[str]] = {}
        for directive in text.split(";"):
            words = directive.lower().split()
            if words:
                policy.setdefault(words[0], words[1:])
        if policy:
            out.append(policy)
    return out


def _broad(source: str) -> bool:
    return source in _BROAD_SCHEMES or _ANY_HOST.fullmatch(source) is not None


_NONE, _INLINE, _HOSTS, _EVAL = "assente", "inline", "origini", "eval"


def _limits(policy: dict[str, list[str]], *chain: str) -> set[str]:
    """Cio che `policy` lascia aperto per la prima direttiva presente di `chain`."""
    sources = next((policy[name] for name in chain if name in policy), None)
    if sources is None:
        return {_NONE, _INLINE, _HOSTS, _EVAL}
    trusted = any(_NONCE_OR_HASH.fullmatch(s) for s in sources)
    dynamic = "'strict-dynamic'" in sources
    out = set()
    if "'unsafe-inline'" in sources and not trusted and not dynamic:
        out.add(_INLINE)
    if any(map(_broad, sources)) and not dynamic:
        out.add(_HOSTS)
    if "'unsafe-eval'" in sources:
        out.add(_EVAL)
    return out


def _open(policies: list[dict[str, list[str]]], *chain: str) -> set[str]:
    """Piu politiche si sommano: resta aperto solo cio che tutte lasciano aperto."""
    return set.intersection(*(_limits(p, *chain) for p in policies))


def _csp(policies: list[dict[str, list[str]]]) -> list[Detail]:
    name = "Content-Security-Policy"
    out = []
    script = (_open(policies, "script-src-elem", "script-src", "default-src")
              | _open(policies, "script-src-attr", "script-src", "default-src"))
    if _NONE in script:
        out.append(_weak(name, "né script-src né default-src: gli script non sono limitati"))
    else:
        if _INLINE in script:
            out.append(_weak(name, "script con 'unsafe-inline' senza nonce né hash: non ferma un "
                                   "XSS"))
        if _HOSTS in script:
            out.append(_weak(name, "script ammessi da qualunque origine (*, uno schema intero o "
                                   "data:)"))
        if _EVAL in script:
            out.append(_weak(name, "script con 'unsafe-eval'", "warning"))
        if _open(policies, "object-src", "default-src") & {_NONE, _HOSTS}:
            out.append(_weak(name, "object-src non limitata: usa 'none'", "warning"))
        if _open(policies, "default-src") & {_NONE, _HOSTS}:
            out.append(_weak(name, "default-src assente o aperta a tutti: ciò che non è elencato "
                                   "è ammesso", "warning"))
    style = _open(policies, "style-src", "default-src")
    if _INLINE in style and _NONE not in style:
        out.append(_weak(name, "stili con 'unsafe-inline'", "warning"))
    if _open(policies, "base-uri") & {_NONE, _HOSTS}:
        out.append(_weak(name, "base-uri assente o aperta: usa 'none' o 'self'", "warning"))
    return out


def _framing(policies: list[dict[str, list[str]]], values: list[str], severity: str
             ) -> list[Detail]:
    if any("frame-ancestors" in p for p in policies):  # il browser ignora X-Frame-Options
        if _open(policies, "frame-ancestors") & {_HOSTS}:
            return [_weak("Content-Security-Policy", "frame-ancestors ammette qualunque sito",
                          severity)]
        return []
    name = "X-Frame-Options"
    found = {v.strip().lower() for v in ",".join(values).split(",") if v.strip()}
    if not found:
        return [_missing(name, "né frame-ancestors né X-Frame-Options: la pagina si può includere "
                               "in un altro sito", severity)]
    if len(found) > 1 or not found <= {"deny", "sameorigin"}:
        return [_weak(name, "valore non valido o contraddittorio: solo DENY o SAMEORIGIN",
                      severity)]
    return []


def _nosniff(values: list[str]) -> list[Detail]:
    name = "X-Content-Type-Options"
    if not values:
        return [_missing(name, "assente: serve nosniff")]
    parts = [v.strip().lower() for v in ",".join(values).split(",")]
    if parts[0] != "nosniff":
        return [_weak(name, "valore diverso da nosniff")]
    return [_weak(name, "ripetuta", "warning")] if len(parts) > 1 else []


def _referrer(values: list[str]) -> list[Detail]:
    name = "Referrer-Policy"
    if not values:
        return [_missing(name, "assente: vale la scelta del browser", "warning")]
    known = [v for v in (w.strip().lower() for w in ",".join(values).split(",")) if v in _REFERRER]
    if not known:
        return [_weak(name, "nessun valore riconosciuto", "warning")]
    if known[-1] in _REFERRER_OK:  # vale l'ultimo valore riconosciuto
        return []
    return [_weak(name, f"{known[-1]} manda l'URL completo ad altri siti",
                  "error" if known[-1] == "unsafe-url" else "warning")]


def _is_session(name: str) -> bool:
    words = {word.lower() for word in _WORDS.findall(name)}
    return not _CSRF.search(name) and bool(
        _SESSION.search(name) or words & _SESSION_WORDS or _DEFAULT_SESSIONS.fullmatch(name))


def _removed(attributes: dict[str, str]) -> bool:
    """Se la risposta cancella il cookie; `Max-Age` vince su `Expires`."""
    age = attributes.get("max-age", "")
    if re.fullmatch(r"-?[0-9]+", age):
        return age.startswith("-") or not age.strip("0")
    try:
        expires = parsedate_to_datetime(attributes.get("expires", ""))
    except (TypeError, ValueError, OverflowError, IndexError):
        return False
    return (expires if expires.tzinfo else expires.replace(tzinfo=timezone.utc)
            ) <= datetime.now(timezone.utc)


def _cookie(https: bool, value: str) -> list[Detail]:
    first, *rest = value.split(";")
    name, equals, _ = first.partition("=")
    # senza `=` il browser prende tutto come valore: non si mostra
    shown = f"cookie {clip(name.strip(), 60)}" if equals and name.strip() else "cookie senza nome"
    attributes = {}
    for part in rest:
        key, _, text = part.partition("=")
        attributes[key.strip().lower()] = text.strip()
    secure, same = "secure" in attributes, attributes.get("samesite", "").lower()
    if _removed(attributes):
        return []
    session = _is_session(name)
    problems: list[tuple[str, str]] = []
    if not secure:
        problems.append(("senza Secure: viaggia anche su http", "error" if https else "warning"))
    if "httponly" not in attributes:
        problems.append(("senza HttpOnly: uno script lo può leggere",
                         "error" if session else "warning"))
    if same == "none":
        if not secure:
            problems.append(("SameSite=None senza Secure: i browser lo rifiutano", "error"))
        elif session:
            problems.append(("SameSite=None: parte anche dalle richieste di altri siti; serve una "
                             "difesa dal CSRF", "warning"))
    elif same not in ("lax", "strict"):
        problems.append(("senza un SameSite valido: dipende dal browser", "warning"))
    prefix = name.strip().lower()
    host_only = secure and attributes.get("path") == "/" and "domain" not in attributes
    if prefix.startswith("__host-") and not host_only:
        problems.append(("il prefisso __Host- chiede Secure, Path=/ e nessun Domain: i browser lo "
                         "rifiutano", "error"))
    elif prefix.startswith("__secure-") and not secure:
        problems.append(("il prefisso __Secure- chiede Secure: i browser lo rifiutano", "error"))
    elif "domain" in attributes and session:
        problems.append(("Domain lo manda anche ai sottodomini", "warning"))
    return [_weak("Set-Cookie", f"{shown}: {text}", severity) for text, severity in problems]


def _content_type(pairs: Pairs) -> str:
    return (_values(pairs, "Content-Type") or [""])[-1].split(";")[0].strip().lower()


def evaluate(https: bool, status: int, pairs: Pairs) -> list[Detail]:
    """I rilievi sulle intestazioni ricevute. Per una risposta che non e una pagina (JSON, file) la
    CSP e la protezione dai riquadri sono solo consigliate; per un reindirizzamento contano solo
    HSTS e cookie, perche la pagina e un'altra."""
    details = _hsts(https, _values(pairs, "Strict-Transport-Security"))
    if not 300 <= status < 400:
        html = _content_type(pairs) in _HTML
        policies = _policies(_values(pairs, "Content-Security-Policy"))
        if policies:
            details += _csp(policies) if html else []
        elif _values(pairs, "Content-Security-Policy"):
            details.append(_weak("Content-Security-Policy", "vuota"))
        else:
            only = _values(pairs, "Content-Security-Policy-Report-Only")
            details.append(_missing("Content-Security-Policy", "c'è solo Report-Only, che segnala "
                                    "e non blocca" if only else "assente",
                                    "error" if html else "warning"))
        framed = _framing(policies, _values(pairs, "X-Frame-Options"),
                          "error" if html else "warning")
        if html or policies:
            details += framed
        details += _nosniff(_values(pairs, "X-Content-Type-Options"))
        details += _referrer(_values(pairs, "Referrer-Policy"))
        if html and not _values(pairs, "Permissions-Policy"):
            details.append(_missing("Permissions-Policy", "assente: le funzioni del browser "
                                                          "(posizione, camera) restano disponibili",
                                    "warning"))
    for value in _values(pairs, "Set-Cookie"):
        details += _cookie(https, value)
    return details


# ---------------------------------------------------------------- controllo

def _public(url: str) -> str:
    """L'indirizzo senza parametri ne frammento, che possono contenere segreti."""
    parts = urlsplit(url)
    return clip(f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}")


def check(root: Path, url: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi). Senza una risposta 2xx le intestazioni della pagina non si sono
    viste: mai `pass`."""
    allowed = checks_target.check_url(root, url)
    extra = {"url": _public(allowed), "http_status": None, "headers": []}
    answer = fetch(allowed)
    if isinstance(answer, str):
        return "not_run", extra, [Detail("ENV_NOT_READY", "warning",
                                         f"L'ambiente non risponde: {answer}", extra["url"])]
    status, pairs = answer
    extra["http_status"] = status
    names = dict.fromkeys(name.lower() for name, _ in pairs)
    extra["headers"] = [clip(name, 80) for name in names][:100]
    details = evaluate(allowed.startswith("https:"), status, pairs)
    if not 200 <= status < 300:
        target = "reindirizzamento non seguito: ripeti con l'indirizzo finale, se è ammesso" \
            if 300 <= status < 400 else "risposta di errore: indica una pagina che risponde"
        details.append(Detail("PAGE_NOT_CHECKED", "warning", f"Stato {status}: {target}",
                              extra["url"]))
    if any(d.severity == "error" for d in details):
        outcome = "fail"
    else:
        outcome = "pass" if 200 <= status < 300 else "not_run"
    return outcome, extra, cap_details(details)
