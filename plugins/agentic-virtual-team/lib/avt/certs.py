"""Certificati TLS (S17 del piano 2F): scadenza, nomi e catena, da un file o da un ambiente dichiarato.

Mai una chiave privata: un file dal nome di chiave non si apre, un blocco `PRIVATE KEY` si salta senza
decodificarlo e si segnala. Il lettore DER è piccolo e severo: legge i campi che servono e rifiuta il resto.

Di un file la catena si controlla su nomi, identificativi di chiave, validità e uso: le firme no, e il risultato
lo dice (`signatures_verified`). Di un ambiente le verifica OpenSSL, con una seconda connessione. La revoca non si
controlla mai. Gli orari sono in UTC. L'host si contatta solo se lo ammette `checks_target`, quindi mai la
produzione."""
import base64
import ipaddress
import re
import socket
import ssl
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from avt import clock, config, health, inputs
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

TIMEOUT_S = 10.0  # per tutte e due le connessioni
MAX_CERTIFICATES = 20
MAX_ROOTS = 500
MAX_NAMES_SHOWN = 20
_WARN_DAYS = 30
_REASONS = {socket.gaierror: "il nome del server non si risolve", ConnectionRefusedError: "connessione rifiutata"}
_KEY_NAME = re.compile(r".*\.(?:key|pfx|p12|jks|keystore|ppk)|id_(?:rsa|dsa|ecdsa|ed25519)", re.I)
_BEGIN = re.compile(r"-----BEGIN ([A-Z0-9 ]{1,60})-----")
_LABEL = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?<!-)")
_PRIVATE = re.compile(r"-----BEGIN [A-Z0-9 ]{0,60}PRIVATE KEY-----")  # anche a metà riga
_SAN, _BASIC, _KEY_ID, _SIGNER_ID, _USAGE = (bytes([0x55, 0x1D, n]) for n in (17, 19, 14, 35, 37))
_SERVER_AUTH, _ANY_USAGE = bytes.fromhex("2b06010505070301"), bytes.fromhex("551d2500")
_RSA, MIN_RSA_BITS = bytes.fromhex("2a864886f70d010101"), 2048
_KEYS = {bytes.fromhex("2a8648ce3d0201"): "EC", bytes.fromhex("2b6570"): "Ed25519"}
_SIGNATURES = {bytes.fromhex(oid): name for oid, name in {
    "2a864886f70d010104": "MD5", "2a864886f70d010105": "SHA-1", "2a864886f70d01010b": "SHA-256",
    "2a864886f70d01010c": "SHA-384", "2a864886f70d01010d": "SHA-512", "2a8648ce3d0401": "SHA-1",
    "2a8648ce3d040302": "SHA-256", "2a8648ce3d040303": "SHA-384", "2a8648ce3d040304": "SHA-512",
    "2b6570": "Ed25519"}.items()}


class Malformed(ValueError):
    """I byte non sono un certificato X.509 leggibile."""


@dataclass
class Certificate:
    raw: bytes
    subject: bytes
    issuer: bytes
    not_before: datetime
    not_after: datetime
    names: list[str] = field(default_factory=list)
    ips: list = field(default_factory=list)
    ca: bool = False
    key: bytes | None = None  # identificativo della sua chiave
    signer: bytes | None = None  # e di quella di chi l'ha firmato
    usage: set[bytes] | None = None  # uso esteso; `None` se l'estensione non c'è: allora vale per tutto
    public: str | None = None  # `RSA 2048`, `EC`; `None` se il tipo non si riconosce
    signature: str | None = None  # `SHA-256`; `None` come sopra

    def signed_by(self, other: "Certificate") -> bool:
        """Per nome e identificativo di chiave: la firma non si verifica."""
        return self.issuer == other.subject and (None in (self.signer, other.key) or self.signer == other.key)


# ---- DER
def _read(data: bytes, at: int) -> tuple[int, bytes, int]:
    """(tag, contenuto, posizione successiva) dell'elemento in `at`; solo lunghezze definite e minime."""
    if at + 2 > len(data) or data[at] & 0x1F == 0x1F:
        raise Malformed("elemento DER non valido")
    size, start = data[at + 1], at + 2
    if size >= 0x80:
        count = size & 0x7F
        raw = data[start:start + count]
        if not 1 <= count <= 4 or len(raw) != count or raw[0] == 0 or (count == 1 and raw[0] < 0x80):
            raise Malformed("lunghezza DER non valida")
        size, start = int.from_bytes(raw, "big"), start + count
    if start + size > len(data):
        raise Malformed("DER troncato")
    return data[at], data[start:start + size], start + size


def _items(data: bytes) -> list[tuple[int, bytes]]:
    out, at = [], 0
    while at < len(data):
        tag, content, at = _read(data, at)
        out.append((tag, content))
    return out


def _only(data: bytes, tag: int) -> bytes:
    items = _items(data)
    if len(items) != 1 or items[0][0] != tag:
        raise Malformed("struttura inattesa")
    return items[0][1]


def _moment(tag: int, content: bytes) -> datetime:
    """UTCTime fino al 2049 (due cifre: da 50 in su è il 1900), GeneralizedTime dopo; sempre con `Z`."""
    if not re.fullmatch({0x17: rb"[0-9]{12}Z", 0x18: rb"[0-9]{14}Z"}.get(tag, rb"(?!)"), content):
        raise Malformed("data non valida")
    text = content[:-1].decode("ascii")
    if tag == 0x17:
        text = ("19" if text[:2] >= "50" else "20") + text
    try:
        return datetime.strptime(text, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        raise Malformed("data non valida") from None


def _extensions(cert: Certificate, content: bytes) -> None:
    seen = set()
    for tag, extension in _items(_only(content, 0x30)):
        parts = _items(extension)
        if tag != 0x30 or not 2 <= len(parts) <= 3 or parts[0][0] != 6 or parts[-1][0] != 4 or parts[0][1] in seen:
            raise Malformed("estensione non valida")
        oid, value = parts[0][1], parts[-1][1]
        seen.add(oid)
        if oid == _SAN:
            for kind, name in _items(_only(value, 0x30)):
                try:
                    if kind == 0x82:
                        cert.names.append(name.decode("ascii"))
                    elif kind == 0x87:
                        cert.ips.append(ipaddress.ip_address(name))
                except ValueError:
                    raise Malformed("nome alternativo non valido") from None
        elif oid == _BASIC:
            basic = _items(_only(value, 0x30))
            cert.ca = bool(basic) and basic[0][0] == 1 and basic[0][1] == b"\xff"
        elif oid == _KEY_ID:
            cert.key = _only(value, 4)
        elif oid == _SIGNER_ID:
            cert.signer = dict(_items(_only(value, 0x30))).get(0x80)
        elif oid == _USAGE:
            cert.usage = {use for _, use in _items(_only(value, 0x30))}


def _algorithm(content: bytes) -> bytes:
    parts = _items(content)
    if not parts or parts[0][0] != 6:
        raise Malformed("algoritmo non leggibile")
    return parts[0][1]


def _public(content: bytes) -> str | None:
    """Il tipo della chiave pubblica; di una RSA anche i bit."""
    parts = _items(content)
    if [tag for tag, _ in parts] != [0x30, 3]:
        raise Malformed("chiave pubblica non leggibile")
    kind = _algorithm(parts[0][1])
    if kind != _RSA:
        return _KEYS.get(kind)
    numbers = _items(_only(parts[1][1][1:], 0x30))
    if [tag for tag, _ in numbers] != [2, 2]:
        raise Malformed("chiave pubblica non leggibile")
    return f"RSA {int.from_bytes(numbers[0][1], 'big').bit_length()}"


def parse(der: bytes) -> Certificate:
    """Un certificato X.509. `Malformed` se i byte non lo sono per intero."""
    outer = _items(_only(der, 0x30))
    if [tag for tag, _ in outer] != [0x30, 0x30, 3]:
        raise Malformed("non è un certificato")
    fields = _items(outer[0][1])
    if fields and fields[0][0] == 0xA0:
        fields.pop(0)
    if [tag for tag, _ in fields[:6]] != [2, 0x30, 0x30, 0x30, 0x30, 0x30]:
        raise Malformed("non è un certificato")
    period = _items(fields[3][1])
    if len(period) != 2:
        raise Malformed("validità non leggibile")
    cert = Certificate(der, fields[4][1], fields[2][1], _moment(*period[0]), _moment(*period[1]),
                       public=_public(fields[5][1]), signature=_SIGNATURES.get(_algorithm(outer[1][1])))
    for tag, content in fields[6:]:
        if tag == 0xA3:
            _extensions(cert, content)
    return cert


# ---- file
def read_pem(text: str) -> list[bytes]:
    """I certificati, in DER. Il contenuto di ogni altro blocco si salta."""
    out, label, lines = [], None, []
    for line in map(str.strip, text.splitlines()):
        begin = _BEGIN.fullmatch(line)
        if label is None:
            if begin:
                label, lines = begin[1], []
        elif line == f"-----END {label}-----":
            if label == "CERTIFICATE":
                try:
                    out.append(base64.b64decode("".join(lines), validate=True))
                except ValueError:
                    raise Malformed("base64 non valido") from None
            label = None
        elif begin:
            raise Malformed("un blocco comincia prima che finisca il precedente")
        elif label == "CERTIFICATE":
            lines.append(line)
    if label is not None:
        raise Malformed("l'ultimo blocco non finisce")
    return out


def _load(root: Path, arg: str, label: str, limit: int) -> tuple[list[Certificate], bool]:
    """(certificati, il file contiene anche una chiave privata)."""
    if _KEY_NAME.fullmatch(Path(arg).name):
        raise AvtError("PRIVATE_KEY_FOUND", f"{label}: il nome è di una chiave privata, il file non viene aperto: "
                       "indica il certificato", status="fail")
    text = inputs.read_text(root, arg, label=label, missing_code="INPUT_NOT_FOUND", errors="surrogateescape",
                            raw_newlines=True)[1]
    key = bool(_PRIVATE.search(text))
    try:
        if "-----BEGIN " in text:
            ders = read_pem(text)
        else:
            ders = [text.encode("utf-8", "surrogateescape")]
            # chiave o archivio PKCS#12 in DER: comincia con un numero di versione. Non si legge oltre
            head = _read(ders[0], 0)[1]
            if head[:1] == b"\x02":
                ders, key = [], True
        if len(ders) > limit:
            raise AvtError("INPUT_TOO_LARGE", f"{label}: oltre {limit} certificati", status="fail")
        certificates = [parse(der) for der in ders]
    except Malformed as exc:
        if key:
            raise AvtError("PRIVATE_KEY_FOUND", f"{label}: il file contiene una chiave privata, e il resto non è "
                           "leggibile", status="fail") from None
        raise AvtError("INPUT_INVALID", f"{label}: non è un certificato PEM o DER leggibile ({exc})",
                       status="fail") from None
    if key and not certificates:
        raise AvtError("PRIVATE_KEY_FOUND", f"{label}: il file contiene una chiave privata, non un certificato",
                       status="fail")
    if not certificates:
        raise AvtError("INPUT_INVALID", f"{label}: nessun certificato nel file", status="fail")
    return certificates, key


def _system_roots() -> list[Certificate]:
    """Le radici del sistema. Solo quelle autofirmate: su Windows l'archivio ha anche intermedi, che farebbero
    sembrare completa una catena che altrove non lo è."""
    context = ssl.create_default_context()
    folder = ssl.get_default_verify_paths().capath
    if not context.get_ca_certs(binary_form=True) and folder and (Path(folder) / "ca-certificates.crt").is_file():
        context.load_verify_locations(cafile=str(Path(folder) / "ca-certificates.crt"))  # Debian: solo la cartella
    out = []
    for der in context.get_ca_certs(binary_form=True):
        try:
            cert = parse(der)
        except Malformed:
            continue
        if cert.signed_by(cert):
            out.append(cert)
    return out


# ---- regole
def _wanted(name: str):
    """Il nome da cercare: un indirizzo IP, o un nome DNS in minuscolo."""
    try:
        return ipaddress.ip_address(name)
    except ValueError:
        pass
    lowered = name.lower().removesuffix(".")
    labels = lowered.split(".")
    if len(lowered) > 253 or labels[-1].isdigit() or not all(map(_LABEL.fullmatch, labels)):
        raise AvtError("ARGS_INVALID", f"nome non valido: {clip(redact(name), 100)}: serve un nome DNS (quelli non "
                       "ASCII nella forma `xn--`) o un indirizzo IP, senza schema né porta")
    return lowered


def _covers(pattern: str, name: str) -> bool:
    """RFC 9525: il carattere jolly è un'intera etichetta, la prima, e ne vale una sola."""
    pattern = pattern.lower().removesuffix(".")
    if pattern.startswith("*."):
        rest = pattern[2:]
        return "*" not in rest and "." in rest and name.partition(".")[2] == rest
    return pattern == name


def _check_names(cert: Certificate, names: list[str], details: CappedDetails) -> None:
    for name in names:
        wanted = _wanted(name)
        if isinstance(wanted, str):
            found = any(_covers(pattern, wanted) for pattern in cert.names)
        else:
            found = wanted in cert.ips
        if not found:
            why = "" if cert.names or cert.ips else ": non ha nomi alternativi, e il CN non conta più"
            details.add(Detail("CERT_NAME_MISMATCH", "error", f"Il certificato non vale per {clip(str(wanted), 100)}"
                               f"{why}"))


def _check_dates(cert: Certificate, role: str, days: int | None, details: CappedDetails) -> None:
    now = clock.now()
    if now < cert.not_before:
        details.add(Detail("CERT_NOT_YET_VALID", "error", f"Certificato {role}: vale solo dal "
                           f"{cert.not_before.isoformat()}"))
    elif now > cert.not_after:
        details.add(Detail("CERT_EXPIRED", "error", f"Certificato {role}: scaduto il {cert.not_after.isoformat()}"))
    else:
        # un certificato di 45 giorni si rinnova a due terzi: 30 giorni fissi lo darebbero sempre in scadenza
        quarter = (cert.not_after - cert.not_before) / 4
        limit = timedelta(days=days) if days else min(timedelta(days=_WARN_DAYS), quarter)
        if cert.not_after - now < limit:
            details.add(Detail("CERT_EXPIRING", "error", f"Certificato {role}: scade il {cert.not_after.isoformat()}, "
                               f"tra {(cert.not_after - now).days} giorni"))


def _check_use(cert: Certificate, role: str, details: CappedDetails) -> None:
    """L'uso esteso, la chiave e la firma. La firma di una radice su sé stessa non la controlla nessuno."""
    if cert.usage is not None and _SERVER_AUTH not in cert.usage:
        details.add(Detail("CERT_USAGE_INVALID", "error", f"Certificato {role}: l'uso esteso "
                           + ("è `anyExtendedKeyUsage` senza `serverAuth`: OpenSSL lo rifiuta" if _ANY_USAGE in cert.usage
                              else "non comprende `serverAuth`: non vale per un server TLS")))
    weak, unknown = [], []
    if cert.public is None:
        unknown.append("chiave di tipo non riconosciuto, da controllare a mano")
    elif cert.public.startswith("RSA ") and int(cert.public[4:]) < MIN_RSA_BITS:
        weak.append(f"chiave RSA di {cert.public[4:]} bit, sotto {MIN_RSA_BITS}")
    if not cert.signed_by(cert):
        if cert.signature is None:
            unknown.append("firma di tipo non riconosciuto, da controllare a mano")
        elif cert.signature in ("MD5", "SHA-1"):
            weak.append(f"firma con {cert.signature}, che i client non accettano più")
    for found, severity in ((weak, "error"), (unknown, "warning")):  # `openssl verify` rifiuta i deboli
        if found:
            details.add(Detail("CERT_ALGORITHM", severity, f"Certificato {role}: {'; '.join(found)}"))


def _path(certs: list[Certificate], roots: list[Certificate], details: CappedDetails
          ) -> tuple[list[Certificate], Certificate | None]:
    """(certificati dal server in su, radice fidata o `None`). Ciò che manca è un rilievo: errore quando la catena è
    sbagliata, avviso quando manca solo una radice che questa macchina non conosce."""
    def invalid(message: str, severity: str = "error") -> None:
        details.add(Detail("CERT_CHAIN_INVALID", severity, message))

    def best(found: list[Certificate]) -> Certificate:
        now = clock.now()
        return max(found, key=lambda c: (c.not_before <= now <= c.not_after, c.not_after))

    path = [certs[0]]
    if certs[0].ca and any(not c.ca for c in certs):
        invalid("Il primo certificato deve essere quello del server: qui è di un'autorità")
        return path, None
    while True:
        last = path[-1]
        anchors = [r for r in roots if r.raw == last.raw] or [r for r in roots if last.signed_by(r)]
        if anchors:
            break
        if last.signed_by(last):
            if len(path) == 1:
                invalid("Certificato autofirmato: nessun client lo accetta; se è voluto, indicalo con --ca")
            else:
                invalid("La catena finisce con una radice sconosciuta a questa macchina: se è dell'azienda, indicala "
                        "con --ca", "warning")
            return path, None
        above = [c for c in certs if last.issuer == c.subject and c not in path]
        usable = [c for c in above if c.ca and last.signed_by(c)]
        if not usable:
            if above:
                invalid("L'emittente nella catena non è quello che ha firmato: altra chiave, o non è un'autorità")
            elif len(path) == 1 and roots:
                invalid("Manca chi ha emesso il certificato del server: aggiungi i certificati intermedi, o indica con "
                        "--ca l'autorità dell'azienda")
            else:
                invalid("La catena si ferma prima di una radice nota a questa macchina: manca un intermedio, o la "
                        "radice va indicata con --ca", "warning")
            return path, None
        path.append(best(usable))
    if path != certs[:len(path)]:
        invalid("Certificati in disordine: ognuno deve seguire quello che ha firmato", "warning")
    return path, best(anchors)


def _judge(certs: list[Certificate], names: list[str], ca: list[Certificate], days: int | None,
           details: CappedDetails) -> tuple[bool, dict]:
    """(la catena arriva a una radice fidata, extra)."""
    _check_names(certs[0], names, details)
    path, anchor = _path(certs, ca + _system_roots(), details)
    for number, cert in enumerate(path):
        role = "intermedio" if number else "del server"
        _check_dates(cert, role, days, details)
        _check_use(cert, role, details)
    if anchor is not None and anchor.raw != path[-1].raw:
        _check_dates(anchor, "radice", days, details)
    now = clock.now()
    shown = [{"role": "issuer" if number else "server", "not_before": cert.not_before.isoformat(),
              "not_after": cert.not_after.isoformat(), "days_left": (cert.not_after - now).days,
              "public_key": cert.public, "signature": cert.signature,
              "names": [clip(redact(name), 100) for name in [*cert.names, *map(str, cert.ips)][:MAX_NAMES_SHOWN]]}
             for number, cert in enumerate(path)]
    return anchor is not None, _extra(shown)


def _extra(certificates: list[dict]) -> dict:
    """`checked_at`: l'ora contro cui si sono confrontate le scadenze (`AVT_NOW`, se c'è, vince sull'orologio)."""
    return {"certificates": certificates, "signatures_verified": False,
            "checked_at": clock.now().astimezone(timezone.utc).isoformat(timespec="seconds")}


def _status(trusted: bool, details: CappedDetails) -> str:
    return "fail" if details.error_total else "pass" if trusted else "not_run"


def check_file(root: Path, arg: str, names: list[str], ca: str | None, days: int | None
               ) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) del certificato in un file, con la sua catena."""
    details = CappedDetails()
    certs, key = _load(root, arg, "--file", MAX_CERTIFICATES)
    extra_roots = _load(root, ca, "--ca", MAX_ROOTS)[0] if ca else []
    if key:
        details.add(Detail("PRIVATE_KEY_FOUND", "error", "Il file contiene anche una chiave privata: non è stata "
                           "letta. Tienila in un file a parte, fuori dal progetto", clip(arg)))
    trusted, extra = _judge(certs, names, extra_roots, days, details)
    return _status(trusted, details), extra, details.result()


# ---- ambiente
def _presented(connection: ssl.SSLSocket) -> list[bytes]:
    """La catena come la manda il server, in DER. Prima di Python 3.13 il metodo c'è ma non è pubblico; se manca,
    resta il solo certificato del server e la catena risulta incompleta."""
    if hasattr(connection, "get_unverified_chain"):
        return list(connection.get_unverified_chain())
    inner = getattr(connection, "_sslobj", None)
    if hasattr(inner, "get_unverified_chain"):
        import _ssl
        return [cert.public_bytes(_ssl.ENCODING_DER) for cert in inner.get_unverified_chain() or ()]
    return [connection.getpeercert(binary_form=True)]


def _ask(host: str, port: int, roots: list[Certificate]) -> tuple[list[bytes], str]:
    """(catena presentata, esito della verifica di OpenSSL: "" o il motivo). `OSError` se il server non risponde."""
    def context() -> ssl.SSLContext:
        made = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        made.check_hostname = False  # il nome lo controlla `_check_names`
        return made

    reading = context()
    reading.verify_mode = ssl.CERT_NONE  # serve a leggere anche un certificato sbagliato; non si manda nessun dato
    with socket.create_connection((host, port), timeout=TIMEOUT_S) as raw:
        with reading.wrap_socket(raw, server_hostname=host) as connection:
            chain = _presented(connection)
    if not roots:
        return chain, "nessuna radice"
    checking = context()
    checking.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    try:
        checking.load_verify_locations(cadata=b"".join(root.raw for root in roots))
        with socket.create_connection((host, port), timeout=TIMEOUT_S) as raw:
            with checking.wrap_socket(raw, server_hostname=host) as connection:
                same = connection.getpeercert(binary_form=True) == chain[0]
                return chain, "" if same else "alla seconda connessione il server presenta un altro certificato"
    except ssl.SSLCertVerificationError as exc:
        return chain, f"codice {exc.verify_code}"
    except ssl.SSLError:
        return chain, "radice non utilizzabile, o connessione rifiutata"


def check_env(root: Path, env: str, ca: str | None, days: int | None) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) del certificato che un ambiente ammesso presenta davvero."""
    url, production = health.base_url(config.load_project(root), env)
    if production:
        raise AvtError("TARGET_NOT_ALLOWED", f"{clip(env)} è la produzione: controlla il file del certificato con "
                       "--file", status="fail")
    details = CappedDetails()
    extra_roots = _load(root, ca, "--ca", MAX_ROOTS)[0] if ca else []
    parts = urlsplit(url)
    nothing = _extra([])
    if parts.scheme != "https":
        return "not_run", nothing, [Detail("ENV_NOT_READY", "warning", "L'ambiente risponde in http: non c'è nessun "
                                           "certificato", clip(env))]
    roots, outcome = extra_roots + _system_roots(), []

    def work() -> None:
        try:
            outcome.append(_ask(parts.hostname, parts.port or 443, roots))
        except (OSError, ValueError) as exc:  # `SSLError` è un `OSError`; il testo può venire dal server
            outcome.append(_REASONS.get(type(exc), type(exc).__name__))

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(TIMEOUT_S)
    answer = outcome[0] if outcome else f"nessuna risposta entro {TIMEOUT_S:g} s"
    if isinstance(answer, str):
        return "not_run", nothing, [Detail("ENV_NOT_READY", "warning", f"Nessun certificato letto: {answer}",
                                           clip(env))]
    chain, refused = answer
    try:
        certs = [parse(der) for der in chain[:MAX_CERTIFICATES]]
    except Malformed as exc:
        raise AvtError("INPUT_INVALID", f"il server presenta un certificato illeggibile ({exc})",
                       status="fail") from None
    if not certs:
        return "not_run", nothing, [Detail("ENV_NOT_READY", "warning", "Il server non presenta certificati", clip(env))]
    trusted, extra = _judge(certs, [parts.hostname], extra_roots, days, details)
    if refused and trusted and not details.error_total:
        details.add(Detail("CERT_CHAIN_INVALID", "error", f"La verifica di OpenSSL non riesce ({refused})"))
    extra["signatures_verified"] = not refused
    return _status(trusted, details), extra, details.result()
