"""Controlli deterministici di livello 4 (DAST, carico, SBOM e firme) verso un ambiente ammesso:
mai la produzione. Le parti comuni sono in `avt.checks`. `check_url` e la guardia di ogni script
che contatta un indirizzo."""

import ipaddress
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from avt import config
from avt.checks import (
    EXIT_CODES, _checks_section, _known_argv, _overall, _result_details, _run_command, entry_specs,
    is_inside,
)
from avt.errors import AvtError
from avt.links import is_link
from avt.result import Detail, Status
from avt.text import cap_details, clip

LEVEL4_TIMEOUT_S = 1800.0
# Livello 4 (K4): `{url}` e l'URL ammesso di --target, `{out}` una cartella temporanea,
# `{script}` `checks.k6_script`, `{key}`/`{signature}`/`{artifact}` una voce di `checks.cosign`.
LEVEL4_TOOLS: dict[str, list[str]] = {
    "zap-baseline": ["zap-baseline.py", "-t", "{url}", "-J", "report.json"],
    "k6": ["k6", "run", "--out", "json={out}", "{script}"],
    "syft": ["syft", "dir:.", "-o", "json"],
    "cosign": ["cosign", "verify-blob", "--key", "{key}", "--signature", "{signature}",
               "{artifact}"],
}
_MAX_COSIGN = 100
_DEFAULT_PORTS = {"http": 80, "https": 443}
_BRACKETED = re.compile(r"\[[^\[\]]*\](?::[0-9]*)?")
# ultima etichetta di un host che e un indirizzo IPv4, valido o no: mai un nome
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")
# il trattino basso non e di un nome DNS, ma i nomi locali (Docker, Windows) lo usano
_LABEL = re.compile(r"[a-z0-9_-]+")


def _ipv4(host: str) -> str | None:
    """Forma canonica di un indirizzo IPv4 scritto con 1-4 parti decimali o esadecimali
    (`0x...`), l'ultima delle quali riempie i byte rimasti (`127.1`, `0x7f000001`); `None` se non
    e valido o se una parte ha zeri iniziali (`010`: ottale per alcuni programmi, decimale per
    altri). Regole nostre: quelle di `socket.inet_aton` cambiano col sistema."""
    parts = host.split(".")
    if len(parts) > 4:
        return None
    values = []
    for part in parts:
        if re.fullmatch(r"0x[0-9a-f]+", part):
            values.append(int(part, 16))
        elif re.fullmatch(r"0|[1-9][0-9]*", part):
            values.append(int(part))
        else:
            return None
    *head, last = values
    if any(v > 255 for v in head) or last >= 256 ** (4 - len(head)):
        return None
    for i, value in enumerate(head):
        last += value << (8 * (3 - i))
    return ipaddress.IPv4Address(last).compressed


def _ipv6(host: str) -> str | None:
    """Forma canonica di un indirizzo IPv6; un IPv4 mappato (`::ffff:a.b.c.d`) diventa IPv4."""
    try:
        address = ipaddress.IPv6Address(host)
    except ValueError:
        return None
    return (address.ipv4_mapped or address).compressed


def read_endpoint(url) -> tuple[tuple[str, str, int] | None, str]:
    """`((schema, host canonico, porta effettiva), "")` di un URL http/https, oppure
    `(None, che cosa correggere)`. Host: minuscolo, senza punto finale, indirizzi IP nella forma
    canonica; porta predefinita 80/443. Nessuna risoluzione DNS."""
    generic = "serve un indirizzo http o https completo e valido, senza spazi né barre rovesciate"
    if not isinstance(url, str):
        return None, generic
    url = url.strip()
    # `isprintable` esclude anche i controlli C1, i separatori Unicode e i surrogati isolati
    if not url or " " in url or "\\" in url or not url.isprintable():
        return None, generic
    try:
        parts = urlsplit(url)
        netloc, host, port = parts.netloc, parts.hostname, parts.port
    except ValueError:
        return None, generic
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not host:
        return None, generic
    if "@" in netloc:
        return None, "togli le credenziali (`utente@`) dall'URL"
    if not netloc.isascii():
        return None, ("l'host ha caratteri non ASCII: scrivi un nome nella forma `xn--` "
                      "(punycode) e un indirizzo IP con cifre ASCII")
    if "%" in netloc:
        return None, "togli `%` dall'host: né caratteri codificati né zona IPv6"
    if "[" in netloc:
        canonical = _ipv6(host) if _BRACKETED.fullmatch(netloc) else None
        if canonical is None:
            return None, "tra parentesi quadre serve un indirizzo IPv6 valido"
    else:
        canonical = host.lower().rstrip(".")
        labels = canonical.split(".")
        if not all(0 < len(label) <= 63 for label in labels):
            return None, "l'host ha un'etichetta vuota o più lunga di 63 caratteri"
        if not all(_LABEL.fullmatch(label) for label in labels):
            return None, "nell'host sono ammessi solo lettere, cifre, punti, `-` e `_`"
        if _NUMERIC_LABEL.fullmatch(labels[-1]):
            canonical = _ipv4(canonical)
            if canonical is None:
                return None, ("l'host finisce con un numero ma non è un indirizzo IPv4 valido: "
                              "scrivilo nella forma usuale a.b.c.d, senza zeri iniziali")
    return (scheme, canonical, _DEFAULT_PORTS[scheme] if port is None else port), ""


def _endpoint(url) -> tuple[str, str, int] | None:
    """(schema, host canonico, porta effettiva) di un URL, `None` se non e leggibile."""
    return read_endpoint(url)[0]


def _checked_url(url: str, endpoint: tuple[str, str, int]) -> str:
    """`url` (gia letto da `read_endpoint`) con schema, host e porta di `endpoint`: lo strumento
    riceve l'indirizzo controllato, non una forma che potrebbe leggere in altro modo. Il resto
    (percorso, query, frammento) resta com'e scritto."""
    scheme, host, port = endpoint
    url = url.strip()
    rest = url[len(scheme) + len("://") + len(urlsplit(url).netloc):]
    netloc = f"[{host}]" if ":" in host else host
    if port != _DEFAULT_PORTS[scheme]:
        netloc += f":{port}"
    return f"{scheme}://{netloc}{rest}"


_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


def _machine(host: str) -> str:
    """L'host canonico ridotto alla macchina che raggiunge, solo per riconoscere la produzione: un
    IPv6 che contiene un IPv4 (compatibile, NAT64, 6to4) vale quell'IPv4, e ogni indirizzo locale
    (`localhost`, 127.0.0.0/8, `::1`, `0.0.0.0`, `::`) vale `localhost`."""
    if host == "localhost" or host.endswith(".localhost"):
        return "localhost"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 6:
        value = int(address)
        if address.sixtofour is not None:
            address = address.sixtofour
        elif address in _NAT64 or 1 < value < 2 ** 32:
            address = ipaddress.IPv4Address(value & 0xFFFFFFFF)
    return "localhost" if address.is_loopback or address.is_unspecified else address.compressed


def same_service(a: tuple[str, str, int], b: tuple[str, str, int]) -> bool:
    """Stessa macchina e stessa porta; le porte web predefinite (80 e 443) contano come una sola,
    perche http e https dello stesso host sono di norma lo stesso servizio. Serve solo contro la
    produzione: `dast_allowlist` resta a uguaglianza esatta."""
    if _machine(a[1]) != _machine(b[1]):
        return False
    return a[2] == b[2] or {a[2], b[2]} <= set(_DEFAULT_PORTS.values())


_PRODUCTION_LIKE = re.compile(r"prod|prd|(?<![a-z])live(?![a-z])")
_BEFORE_PRODUCTION = re.compile(
    r"(?:pre|non)[-_. ]?(?:prod|prd|live|production|produzione)[-_. ]?\d*")


def looks_like_production(name) -> bool:
    """`production`, `prod-eu`, `proddb`, `Live 2`; non `pre-prod`, `non-prod`, `preprod2`. Solo
    il nome intero vale come eccezione: nel dubbio e produzione."""
    lowered = str(name).strip().lower()
    return bool(_PRODUCTION_LIKE.search(lowered)) and not _BEFORE_PRODUCTION.fullmatch(lowered)


def production_names(envs) -> list:
    """Le chiavi di `environments` che sono la produzione, a giudicare dal nome."""
    if not isinstance(envs, dict):
        return []
    return [k for k in envs if isinstance(k, str) and looks_like_production(k)]


def _admit(project: dict, url, name: str) -> str:
    """La regola unica degli indirizzi (M1): `url` nella forma controllata se il suo schema, host
    e porta sono in `dast_allowlist` e non e la produzione, che vince sull'elenco. Altrimenti
    `fail` `PRODUCTION_TARGET` o `TARGET_NOT_ALLOWED` (anche quando la produzione non si puo
    escludere). `name` e il soggetto dei messaggi: l'URL non si ripete, puo avere credenziali."""
    def refuse(reason: str) -> AvtError:
        return AvtError("TARGET_NOT_ALLOWED", reason, status="fail")

    envs = project.get("environments")
    if envs is not None and not isinstance(envs, dict):
        raise refuse("environments non è una mappa, impossibile escludere la produzione")
    production = []
    for key in production_names(envs):
        endpoint, reason = read_endpoint(envs[key])
        if endpoint is None:
            raise refuse(f"l'URL di {clip(key)} non è leggibile, impossibile escludere la "
                         f"produzione: {reason}")
        production.append(endpoint)
    endpoint, reason = read_endpoint(url)
    if endpoint is None:
        raise refuse(f"l'URL di {name} non è leggibile: {reason}")
    if any(same_service(endpoint, p) for p in production):
        raise AvtError("PRODUCTION_TARGET",
                       f"{name} punta allo stesso host e porta della produzione", status="fail")
    allow = project.get("dast_allowlist")
    entries = allow if isinstance(allow, list) else []
    if endpoint not in map(_endpoint, entries):
        reasons = [reason for _, reason in map(read_endpoint, entries) if reason]
        unread = f" (una voce non è leggibile: {reasons[0]})" if reasons else ""
        raise refuse(f"l'URL di {name} non è in dast_allowlist di project.yaml{unread}")
    return _checked_url(url, endpoint)


def check_url(root: Path, url: str) -> str:
    """L'indirizzo da contattare al posto di `url`: schema, host e porta nella forma controllata,
    percorso, query e frammento come scritti. Rifiuto -> `fail` `TARGET_NOT_ALLOWED` o
    `PRODUCTION_TARGET` (regole in `_admit`). Il DNS non si interroga e un reindirizzamento
    porterebbe altrove: chi chiama non lo segue."""
    return _admit(config.load_project(Path(root)), url, "destinazione")


def target_url(project: dict, target: str) -> tuple[str | None, str | None]:
    """(URL ammesso, con l'host nella forma controllata, None) oppure (None, motivo del rifiuto)
    per un ambiente di `environments`. Ambiente sconosciuto -> `ARGS_INVALID`. Rifiutati: un
    ambiente che si chiama `production` e tutto cio che rifiuta `_admit`."""
    envs = project.get("environments")
    if not isinstance(target, str) or not isinstance(envs, dict) or target not in envs:
        known = ", ".join(map(str, envs)) if isinstance(envs, dict) else "nessuno"
        raise AvtError("ARGS_INVALID",
                       f"Ambiente sconosciuto: {clip(target)} (environments: {clip(known)})")
    name = clip(target)
    if target in production_names(envs):
        return None, f"{name} è l'ambiente di produzione: mai controlli di livello 4"
    try:
        return _admit(project, envs[target], name), None
    except AvtError as exc:
        return None, exc.message


def _project_file(root: Path, raw, key: str) -> str:
    """Percorso relativo di un file dichiarato in project.yaml: dentro la radice, esistente,
    non collegamento e non scambiabile per un'opzione; altrimenti `CONFIG_INVALID`."""
    bad = AvtError("CONFIG_INVALID", f"{key}: serve il percorso relativo di un file del progetto "
                                     f"(non collegamento): {clip(raw)}")
    if not isinstance(raw, str) or not raw or "\x00" in raw or Path(raw).is_absolute():
        raise bad
    path = root / raw
    if not is_inside(path, root) or is_link(path) or not path.is_file():
        raise bad
    rel = path.resolve().relative_to(root.resolve()).as_posix()
    if rel.startswith("-"):
        raise bad
    return rel


def zap_command(project: dict, command: list[str], name: str) -> list[str]:
    """`command` con il programma dichiarato in `tools.<name>`, che deve finire con lo script di
    `command`: un altro script cambierebbe modalita (da passiva ad attiva), un'opzione in coda il
    bersaglio. Altrimenti `CONFIG_INVALID`."""
    argv = _known_argv(project, command, name)
    last = argv[-len(command)]
    if re.split(r"[/\\]", last)[-1] != command[0]:
        raise AvtError("CONFIG_INVALID", f"tools.{name}: l'ultimo elemento deve essere {command[0]}, "
                                         f"senza opzioni dopo, non {clip(last)}")
    return argv


def _level4_commands(root: Path, project: dict, name: str, command: list[str] | None,
                     url: str, out_dir: str) -> list[tuple[list[str], Path | None, dict | None]]:
    """Comandi `(argv, cwd, env)` di una voce del livello 4; `[]` se manca la configurazione."""
    checks_cfg = _checks_section(project)
    if command is not None:
        return [([url if a == "{url}" else a for a in command], None, None)]
    if name == "zap-baseline":  # report.json nella cartella temporanea, non nel progetto
        argv = zap_command(project, LEVEL4_TOOLS[name], name)
        return [([url if a == "{url}" else a for a in argv], Path(out_dir), None)]
    argv = _known_argv(project, LEVEL4_TOOLS[name], name)
    if name == "syft":
        return [(argv, None, None)]
    if name == "k6":
        raw = checks_cfg.get("k6_script")
        if raw is None or raw == "":
            return []
        script = _project_file(root, raw, "checks.k6_script")
        out = os.path.join(out_dir, "k6.json")
        return [([{"json={out}": f"json={out}", "{script}": script}.get(a, a) for a in argv],
                 None, {"AVT_TARGET_URL": url})]
    entries = checks_cfg.get("cosign")  # cosign
    if entries is None or entries == []:
        return []
    if not isinstance(entries, list) or len(entries) > _MAX_COSIGN:
        raise AvtError("CONFIG_INVALID", f"checks.cosign deve essere una lista di al massimo "
                                         f"{_MAX_COSIGN} voci {{artifact, signature, key}}.")
    commands = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise AvtError("CONFIG_INVALID",
                           "checks.cosign: ogni voce è {artifact, signature, key}.")
        values = {f"{{{k}}}": _project_file(root, entry.get(k), f"checks.cosign.{k}")
                  for k in ("artifact", "signature", "key")}
        commands.append(([values.get(a, a) for a in argv], None, None))
    return commands


def run_level4(root: Path, target: str, timeout_s: float = LEVEL4_TIMEOUT_S
               ) -> tuple[Status, list[Detail], list[dict]]:
    """Livello 4 (K4): prima si controlla `target` (mai produzione, URL in `dast_allowlist`:
    altrimenti `fail` `TARGET_NOT_ALLOWED` e nessuno strumento parte), poi si preparano tutti i
    comandi (configurazione non valida -> `CONFIG_INVALID` prima di avviare qualcosa) e si
    eseguono con una sola scadenza."""
    root = Path(root)
    project = config.load_project(root)
    url, refused = target_url(project, target)
    if refused is not None:
        return Status.FAIL, [Detail("TARGET_NOT_ALLOWED", "error",
                                    f"Destinazione non ammessa: {refused}", clip(target))], []
    specs = entry_specs(_checks_section(project).get("level4"), "checks.level4",
                         tuple(LEVEL4_TOOLS), "{url}", 4)
    details: list[Detail] = []
    results: list[dict] = []
    if not specs:
        details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                              "Nessuno strumento di livello 4 configurato (checks.level4)."))
        return Status.NOT_RUN, details, results
    # un processo rimasto vivo puo tenere aperto un report: la pulizia non deve fallire
    with tempfile.TemporaryDirectory(prefix="avt-l4-", ignore_cleanup_errors=True) as out_dir:
        planned = [(name, command, _level4_commands(root, project, name, command, url, out_dir))
                   for name, command in specs]
        deadline = time.monotonic() + timeout_s
        for name, command, commands in planned:
            exit_map = EXIT_CODES.get(name) if command is None else None
            if not commands:
                key = "checks.k6_script" if name == "k6" else "checks.cosign"
                results.append({"tool": name, "status": "not_run",
                                "output": f"{key} non configurato"})
                details.append(Detail("NO_CHECKS_CONFIGURED", "warning",
                                      f"{name}: manca {key} in project.yaml: controllo non "
                                      "eseguito"))
                continue
            for argv, cwd, env in commands:
                res = _run_command(name, (argv, [], [], []), root, deadline, cwd, env, exit_map)
                res.pop("files", None)
                results.append(res)
                details.extend(_result_details(name, res, None, timeout_s))
    return _overall(results), cap_details(details), results
