"""Porte attese contro un rilievo già fatto da altri (S17 del piano 2F). Qui non si apre nessuna connessione.

Formati: XML di nmap, uscita di `ss`, CSV di `Get-NetTCPConnection`. Il rilievo dice anche che cosa ha guardato:
una porta fuori da quell'intervallo non è chiusa, è sconosciuta, e il risultato è `not_run`. `ss` e Windows
elencano le porte in ascolto viste dal server: quelle solo su loopback non sono esposte, e un firewall davanti
non si vede."""
import csv
import ipaddress
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from xml.parsers import expat

from avt import inputs, options
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails

FORMATS = ("nmap", "ss", "windows")
_AGAIN = {"nmap": "serve -p- con -sS o -sT, e -sU per l'udp", "ss": "serve l'uscita intera di `ss -tuln`",
          "windows": "`Get-NetTCPConnection` vede solo il tcp: per l'udp serve un rilievo con nmap (-sU -p-)"}
MAX_HOSTS = 1000
_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,252}")
_PORT = re.compile(r"([0-9]{1,5})(?:-([0-9]{1,5}))?/(tcp|udp)")
_LAST = 65535
_UNSURE = {"open|filtered", "unfiltered"}
_CERTAIN_TCP = {"syn", "connect"}  # gli altri tipi (ack, fin, null...) non distinguono una porta aperta
_STATES = {"LISTEN", "UNCONN", "ESTAB", "SYN-SENT", "SYN-RECV", "FIN-WAIT-1", "FIN-WAIT-2", "TIME-WAIT", "CLOSE-WAIT",
           "LAST-ACK", "CLOSING", "CLOSED"}
_WINDOWS_STATES = {"bound", "closed", "closewait", "closing", "deletetcb", "established", "finwait1", "finwait2",
                   "lastack", "listen", "synreceived", "synsent", "timewait"}
_NETID = re.compile(r"[a-z][a-z0-9_]{1,15}|\?\?\?")

Port = tuple[int, str]  # (numero, protocollo)


@dataclass
class Expected:
    address: object = None
    required: set[Port] = field(default_factory=set)
    allowed: list[tuple[int, int, str]] = field(default_factory=list)  # intervalli tollerati, non obbligatori


@dataclass
class Seen:
    addresses: list = field(default_factory=list)
    names: set[str] = field(default_factory=set)
    finished: bool = True
    open: set[Port] = field(default_factory=set)
    unsure: set[Port] = field(default_factory=set)
    bulk_unsure: bool = False  # porte incerte che il rilievo conta senza elencarle


@dataclass
class Survey:
    hosts: list[Seen] = field(default_factory=list)
    covered: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    finished: bool = True
    header: bool = True

    def covers(self, protocol: str, first: int, last: int) -> bool:
        return any(a <= first and last <= b for a, b in self.covered.get(protocol, ()))


def _invalid(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", message, status="fail")


def _number(text) -> int:
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,5}", text) or int(text) > _LAST:
        raise _invalid("--scan: numero di porta non valido")
    return int(text)


def read_expected(root: Path, arg: str) -> dict[str, Expected]:
    text = inputs.read_text(root, arg, label="--expected", missing_code="INPUT_NOT_FOUND")[1]
    data = options.parse_yaml_map(text, "--expected")
    hosts = data.get("hosts")
    if set(data) != {"hosts"} or not isinstance(hosts, dict) or not 1 <= len(hosts) <= MAX_HOSTS:
        raise _invalid(f"--expected: serve solo `hosts`, da 1 a {MAX_HOSTS} server")
    out: dict[str, Expected] = {}
    for number, (name, item) in enumerate(hosts.items(), 1):
        where = f"--expected, server {number}"
        if not isinstance(name, str) or not _HOST.fullmatch(name):
            raise _invalid(f"{where}: il nome deve essere un nome di host o un indirizzo")
        if not isinstance(item, dict) or not set(item) <= {"address", "open"} or not isinstance(item.get("open"), list):
            raise _invalid(f"{where}: serve `open`, un elenco, e se vuoi `address`")
        expected = Expected()
        if "address" in item:
            try:
                expected.address = ipaddress.ip_address(item["address"] if isinstance(item["address"], str) else "")
            except ValueError:
                raise _invalid(f"{where}: `address` deve essere un indirizzo IP") from None
        if expected.address and any(expected.address == other.address for other in out.values()):
            raise _invalid(f"{where}: stesso indirizzo di un altro server")
        for port in item["open"]:
            match = _PORT.fullmatch(port) if isinstance(port, str) else None
            first, last = (int(match[1]), int(match[2] or match[1])) if match else (0, 0)
            if not 1 <= first <= last <= _LAST:
                raise _invalid(f"{where}: ogni porta si scrive `443/tcp`, un intervallo tollerato `49664-49700/tcp`")
            if match[2]:
                expected.allowed.append((first, last, match[3]))
            else:
                expected.required.add((first, match[3]))
        out[name] = expected
    return out


# ---- nmap
def _intervals(services: str) -> list[tuple[int, int]]:
    out = []
    for part in services.split(",") if services else ():
        first, _, last = part.partition("-")
        out.append((_number(first), _number(last or first)))
    return out


def _merged(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for first, last in sorted(intervals):
        if out and first <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], last))
        else:
            out.append((first, last))
    return out


def _read_nmap(text: str) -> Survey:
    survey, scanned, stack = Survey(finished=False), {}, []
    port: list = [None]

    def doctype(_name, _system, _public, internal) -> None:
        if internal:
            raise _invalid("--scan: un DTD interno non è ammesso")

    def start(name: str, attrs: dict) -> None:
        if not stack and name != "nmaprun":
            raise _invalid("--scan: non è l'XML di nmap (-oX)")
        parent = stack[-1] if stack else ""
        stack.append(name)
        host = survey.hosts[-1] if "host" in stack and survey.hosts else None
        if name == "scaninfo":
            protocol = attrs.get("protocol", "")
            if protocol == "udp" or attrs.get("type") in _CERTAIN_TCP:
                scanned.setdefault(protocol, []).extend(_intervals(attrs.get("services", "")))
        elif name == "host":
            survey.hosts.append(Seen(finished=attrs.get("timedout") != "true"))
        elif name == "finished":
            survey.finished = attrs.get("exit") == "success"
        elif host is None:
            return
        elif name == "status" and parent == "host":
            host.finished = host.finished and attrs.get("state") == "up"
        elif name == "address" and parent == "host" and attrs.get("addrtype") != "mac":
            try:
                host.addresses.append(ipaddress.ip_address(attrs.get("addr", "")))
            except ValueError:
                raise _invalid("--scan: un indirizzo non è valido") from None
        elif name == "hostname":
            host.names.add(attrs.get("name", "").lower().removesuffix("."))
        elif name == "extraports":
            host.bulk_unsure = host.bulk_unsure or attrs.get("state") in _UNSURE
        elif name == "port":
            port[0] = (_number(attrs.get("portid")), attrs.get("protocol", ""))
        elif name == "state" and parent == "port":
            if attrs.get("state") == "open":
                host.open.add(port[0])
            elif attrs.get("state") in _UNSURE:
                host.unsure.add(port[0])

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = doctype
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _name: stack.pop()
    try:
        parser.Parse(text, True)
    except expat.ExpatError:
        raise _invalid("--scan: XML interrotto o non valido") from None
    survey.covered = {protocol: _merged(intervals) for protocol, intervals in scanned.items()}
    return survey


# ---- elenchi delle porte in ascolto
def _exposed(address: str) -> bool:
    """Falso se la porta ascolta solo sulla macchina stessa."""
    address = address.strip("[]").partition("%")[0].rstrip("]")
    if address in ("*", ""):
        return True
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        raise _invalid("--scan: un indirizzo locale non è valido") from None
    return not (getattr(found, "ipv4_mapped", None) or found).is_loopback


def _read_ss(text: str) -> Survey:
    """Senza l'intestazione in cima l'uscita è passata da un filtro: vale per ciò che mostra, non per il resto."""
    host, covered = Seen(), {}
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines:
        words = line.split()
        if "Local Address:Port" in line:
            continue
        protocol = words.pop(0) if words[0] not in _STATES and _NETID.fullmatch(words[0]) else None
        if len(words) < 5 or words[0] not in _STATES or not words[1].isdigit() or not words[2].isdigit():
            raise _invalid("--scan: non è l'uscita di `ss -tuln`")
        protocol = protocol or {"LISTEN": "tcp", "UNCONN": "udp"}.get(words[0], "")
        if (protocol, words[0]) not in (("tcp", "LISTEN"), ("udp", "UNCONN")):
            continue
        address, _, number = words[3].rpartition(":")
        if not number.isdigit():
            raise _invalid("--scan: porte scritte per nome: rifai il rilievo con `ss -tuln` (-n le lascia in cifre)")
        covered[protocol] = [(1, _LAST)]
        if _exposed(address):
            host.open.add((_number(number), protocol))
    survey = _listening(host, covered)
    survey.header = "Local Address:Port" in lines[0]
    return survey


def _read_windows(text: str) -> Survey:
    if "\x00" in text:
        raise _invalid("--scan: il CSV è in UTF-16: esportalo con `Export-Csv -Encoding utf8`")
    host, covered = Seen(), {}
    lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#TYPE")]
    try:
        for row in csv.DictReader(lines, strict=True):
            if not all(isinstance(row.get(name), str) for name in ("LocalAddress", "LocalPort", "State")):
                raise _invalid("--scan: servono le colonne LocalAddress, LocalPort e State")
            if row["State"].lower() not in _WINDOWS_STATES:  # `2` è `Listen`, scritto da un'altra esportazione
                raise _invalid("--scan: uno stato non è tra quelli di `Get-NetTCPConnection`: serve la parola, "
                               "`Listen`, non il numero")
            if row["State"].lower() == "listen":
                covered["tcp"] = [(1, _LAST)]
                if _exposed(row["LocalAddress"]):
                    host.open.add((_number(row["LocalPort"]), "tcp"))
    except csv.Error:
        raise _invalid("--scan: CSV non valido") from None
    return _listening(host, covered)


def _listening(host: Seen, covered: dict) -> Survey:
    if not covered:
        raise _invalid("--scan: nessuna porta in ascolto: il rilievo è vuoto")
    return Survey([host], covered)


# ---- confronto
def _show(port: Port) -> str:
    return f"{port[0]}/{port[1]}"


def _find(name: str, expected: Expected, hosts: Iterable[Seen]) -> list[Seen]:
    """Con `address` conta solo quello: un nome lo sceglie chi risponde al DNS."""
    if expected.address:
        return [h for h in hosts if expected.address in h.addresses]
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return [h for h in hosts if name.lower() in h.names]
    return [h for h in hosts if address in h.addresses]


def check(root: Path, expected_arg: str, scan_arg: str, kind: str, host: str | None
          ) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi). `host`: il server a cui appartiene un elenco di `ss` o di Windows."""
    expected = read_expected(root, expected_arg)
    if kind == "nmap":
        if host is not None:
            raise AvtError("ARGS_INVALID", "--host vale solo per ss e windows: nmap dice da sé di quali server parla")
    elif host not in expected:
        raise AvtError("ARGS_INVALID", "--host: indica quale server di --expected ha dato questo elenco")
    text = inputs.read_text(root, scan_arg, label="--scan", missing_code="INPUT_NOT_FOUND")[1]
    survey = {"nmap": _read_nmap, "ss": _read_ss, "windows": _read_windows}[kind](text)

    details, shown, known, complete = CappedDetails(), [], set(), True

    def add(code: str, message: str, where: str | None, severity: str = "error") -> None:
        details.add(Detail(code, severity, message, where))

    def incomplete(message: str, where: str | None = None) -> None:
        nonlocal complete
        complete = False
        add("SCAN_INCOMPLETE", message, where, "warning")

    if not survey.finished:
        incomplete("Il rilievo non è arrivato alla fine")
    if not survey.header:
        incomplete("L'elenco non comincia con l'intestazione di `ss`: è un pezzo del rilievo, o è passato da un "
                   "filtro; serve l'uscita intera di `ss -tuln`")
    asked = expected if kind == "nmap" else {host: expected[host]}
    protocols = {"tcp"} | {protocol for item in asked.values() for _, protocol in item.required}
    for protocol in sorted(protocols):
        if not survey.covers(protocol, 1, _LAST):
            incomplete(f"Il rilievo non ha guardato tutte le porte {protocol}: {_AGAIN[kind]}")

    for name, item in asked.items():
        found = _find(name, item, survey.hosts) if kind == "nmap" else survey.hosts
        known.update(map(id, found))
        if not found or not any(h.finished for h in found):
            incomplete("Il server non è nel rilievo, non rispondeva o il suo tempo è scaduto", name)
        opened = set().union(*(h.open for h in found))
        unsure = set().union(*(h.unsure for h in found)) - opened
        for port in sorted(opened - item.required):
            if not any(a <= port[0] <= b and port[1] == protocol for a, b, protocol in item.allowed):
                add("UNEXPECTED_OPEN_PORT", f"Porta {_show(port)} aperta e non prevista", name)
        if found:
            for port in sorted(item.required - opened - unsure):
                if survey.covers(port[1], port[0], port[0]) and any(h.finished for h in found):
                    add("EXPECTED_PORT_CLOSED", f"Porta {_show(port)} attesa, ma non raggiungibile", name)
        # le porte incerte contate in blocco sono dell'udp, se il rilievo l'ha guardato
        bulk = "udp" if "udp" in survey.covered else "tcp"
        if any(p[1] in protocols for p in unsure) or bulk in protocols and any(h.bulk_unsure for h in found):
            incomplete("Porte in stato incerto (open|filtered, unfiltered): né aperte né chiuse", name)
        shown.append({"host": name, "open": [_show(port) for port in sorted(opened)][:200]})
    for other in survey.hosts:
        if id(other) not in known:
            where = str(other.addresses[0]) if other.addresses else "server senza indirizzo"
            for port in sorted(other.open):
                add("UNEXPECTED_OPEN_PORT", f"Porta {_show(port)} aperta su un server che non è in --expected", where)
    if "udp" not in protocols and not survey.covers("udp", 1, _LAST):
        add("SCAN_INCOMPLETE", "UDP non rilevato, o non tutto: le porte udp aperte non si conoscono", None, "warning")
    versions = {h.addresses[0].version for h in survey.hosts if h.addresses}
    if len(versions) == 1:  # solo nmap: gli elenchi del server hanno tutte e due
        seen = versions.pop()
        add("SCAN_INCOMPLETE", f"Rilievo solo IPv{seen}: se un server ha anche un indirizzo IPv{10 - seen}, le porte "
            f"aperte lì non si conoscono (nmap ne guarda una per volta: {'con' if seen == 4 else 'senza'} -6)", None,
            "warning")
    status = "fail" if details.error_total else "pass" if complete else "not_run"
    return status, {"hosts": shown[:200], "hosts_total": len(shown)}, details.result()
