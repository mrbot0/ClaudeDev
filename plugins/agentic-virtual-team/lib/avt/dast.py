"""Scansioni dinamiche con ZAP (`zap-run.py`, `dast-triage.py`; M1 e M10 del piano 2A).

L'indirizzo passa sempre da `checks_target.check_url`. Comando, programma configurato e significato dei
codici di uscita sono quelli del livello 4. L'esito pero viene dal rapporto: ZAP esce con 2 ("solo
avvisi") anche per un'iniezione SQL, se nessuna regola e impostata su FAIL. Senza un rapporto valido
che contenga il bersaglio non c'e mai un `pass`.

Il testo del rapporto arriva in parte dall'applicazione: e un dato ostile. Se ne mostrano solo nome
della regola, metodo, indirizzo senza parametri, nome del parametro e soluzione, puliti e tagliati."""
import html
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from urllib.parse import quote, urlsplit

from avt import approvals, checks, clock, config, inputs, locking, paths, tools
from avt import findings as fnd
from avt.checks_target import (
    LEVEL4_TIMEOUT_S, LEVEL4_TOOLS, production_names, read_endpoint, same_service,
    check_url, zap_command,
)
from avt.errors import AvtError
from avt.ignored import ignored_folder
from avt.options import parse_yaml_map
from avt.redact import redact
from avt.result import Detail
from avt.text import cap_details, clip

AGENT = "DynamicSecurityTesting"
MAX_FINDINGS = 1000
MAX_SHOWN = 5  # posizioni citate per ogni rilievo
FULL_TIMEOUT_S = 4 * 3600.0
_BASELINE = LEVEL4_TOOLS["zap-baseline"]
SCANS = {"baseline": ("zap-baseline", _BASELINE, LEVEL4_TIMEOUT_S),
         "full": ("zap-full", ["zap-full-scan.py", *_BASELINE[1:]], FULL_TIMEOUT_S)}
_REPORT = "report.json"
# `riskcode` di ZAP -> gravita dei rilievi (00 §3.9, review-protocol §4)
SEVERITY = {"3": "critical", "2": "important", "1": "minor", "0": "minor"}
_RISK = {"3": "alto", "2": "medio", "1": "basso", "0": "informativo"}
# `confidence` di ZAP: 0 falso positivo, 1 bassa, 2 media, 3 alta, 4 confermata
_CONFIDENCE = {"0": 0.1, "1": 0.4, "2": 0.7, "3": 0.9, "4": 1.0}
_REF = re.compile(r"-?[0-9]{1,10}(?:-[0-9]{1,5})?")
_TAG = re.compile(r"<[^<>]*>")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
_HEADER_NAME = re.compile(r"[A-Za-z0-9-]{1,100}")
_ORIGIN = re.compile(r"(https?://[^/?#\\]+)/?")
_URI = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://[^/?#]*)(.*)", re.S)
_PATH_PARAMS = re.compile(r"(?:;|%3b)[^/]*", re.I)
_ADDRESS = re.compile(r"[^/]*(?:@|%40)[^/]*")
_QUERY_ADDRESS = re.compile(r"[^?#&=]*(?:@|%40)[^&#]*")
_BETWEEN = "\n\n\n\n\x00\n\n\n\n"  # `redact` attraversa al massimo tre spazi
MAX_KEPT_BYTES = 64 * 2 ** 20  # un rapporto piu grande non si conserva: non si sa ripulirlo
MIN_SECRET_WORD = 6
# numeri che `parse_report` controlla: una credenziale uguale a uno di loro li renderebbe illeggibili
_NUMBERS = {"pluginid", "alertRef", "riskcode", "confidence", "cweid", "wascid", "count", "@port"}
_AUTH_ENV = ("ZAP_AUTH_HEADER", "ZAP_AUTH_HEADER_VALUE", "ZAP_AUTH_HEADER_SITE")


def _clean(value, limit: int = 200) -> str:
    """Testo del rapporto su una riga, senza caratteri di controllo ne credenziali, tagliato."""
    text = "".join(c if c.isprintable() else " " for c in value) if isinstance(value, str) else ""
    return clip(redact(" ".join(text.split())), limit)


# ---------------------------------------------------------------- rapporto

@dataclass
class Alert:
    site: str
    ref: str
    risk: str
    name: str
    confidence: str
    cwe: str
    solution: str
    total: int = 0
    instances: list[dict] = field(default_factory=list)


def _invalid(message: str) -> AvtError:
    return AvtError("REPORT_INVALID", f"Rapporto di ZAP non utilizzabile: {message}", status="fail")


def _alert(site: str, raw, where: str) -> Alert:
    if not isinstance(raw, dict):
        raise _invalid(f"{where} non è una mappa")

    def text(*keys: str) -> str:
        value = next((raw[k] for k in keys if raw.get(k) not in (None, "")), "")
        return str(value) if isinstance(value, (str, int)) else ""

    ref, risk, confidence = text("alertRef", "pluginid"), text("riskcode"), text("confidence")
    instances = raw.get("instances", [])
    if not _REF.fullmatch(ref):
        raise _invalid(f"{where} senza un `pluginid` valido")
    if risk not in SEVERITY or confidence not in _CONFIDENCE:
        raise _invalid(f"{where}: `riskcode` o `confidence` fuori dai valori di ZAP")
    if not isinstance(instances, list) or not all(isinstance(i, dict) for i in instances):
        raise _invalid(f"{where}: `instances` non è una lista di mappe")
    cwe = text("cweid")
    return Alert(site, ref, risk, text("name", "alert"), confidence,
                 cwe if cwe.isascii() and cwe.isdigit() and len(cwe) < 6 else "", text("solution"),
                 len(instances), instances)


def _not_json(name: str):
    raise ValueError(name)


def _insights(data: dict, auth: bool) -> list[Detail]:
    """Che cosa dice ZAP (dalla 2.17) della scansione stessa. `SCAN_FAILED` (`error`): si e fermata, ha un
    problema grave o, con `auth`, l'accesso non e riuscito. Gli altri rilievi sono avvisi."""
    listed, stopped = data.get("insights"), data.get("stoppingInsight")
    if listed is None and stopped is None:
        return [Detail("SCAN_VALIDITY_UNKNOWN", "warning", "Questa versione di ZAP non dice se la "
                       "scansione è valida: controlla che le pagine non fossero errori")]
    listed = [] if listed is None else listed
    if not isinstance(listed, list) or not all(isinstance(i, dict) for i in listed):
        raise _invalid("`insights` non è una lista di mappe")
    details = []
    if stopped is not None:
        text = _insight_text(stopped) if isinstance(stopped, dict) else ""
        details.append(Detail("SCAN_FAILED", "error", f"ZAP si è fermato prima della fine: {text}"))
    for item in listed:
        level = str(item.get("level")).lower()
        if level == "high" or (auth and item.get("key") == "insight.auth.failure"):
            details.append(Detail("SCAN_FAILED", "error", f"Scansione non valida: {_insight_text(item)}"))
        elif level not in ("low", "info", "informational"):
            details.append(Detail("SCAN_INSIGHT", "warning", _insight_text(item)))
    return details


def _insight_text(item: dict) -> str:
    parts = (_clean(str(item.get(key, "")), 120) for key in ("key", "description", "statistic", "site"))
    return ", ".join(filter(None, parts)) or "motivo non indicato"


def parse_report(text: str, auth: bool = False) -> tuple[list[str], list[Alert], list[Detail]]:
    """(siti, avvisi, validita della scansione) di un rapporto JSON di ZAP. Una parte malformata
    rifiuta tutto il rapporto (`fail` `REPORT_INVALID`): un avviso non si perde mai in silenzio."""
    try:
        data = json.loads(text, parse_constant=_not_json)
    except (ValueError, RecursionError):
        raise _invalid("non è JSON valido") from None
    sites = data.get("site") if isinstance(data, dict) else None
    if not isinstance(sites, list) or not sites:
        raise _invalid("nessun sito esaminato (`site` assente o vuoto)")
    names, alerts = [], []
    for i, site in enumerate(sites):
        name = site.get("@name") if isinstance(site, dict) else None
        listed = site.get("alerts") if isinstance(site, dict) else None
        if not isinstance(name, str) or not _clean(name) or not isinstance(listed, list):
            raise _invalid(f"site[{i}] senza `@name` o senza `alerts`")
        names.append(name)
        alerts += [_alert(name, raw, f"site[{i}].alerts[{j}]") for j, raw in enumerate(listed)]
    return names, alerts, _insights(data, auth)


def _merge(alerts: list[Alert]) -> list[Alert]:
    """Un solo avviso per sito, regola, rischio e nome, i piu gravi prima."""
    groups: dict[tuple, Alert] = {}
    for alert in alerts:
        first = groups.setdefault((alert.site, alert.ref, alert.risk, alert.name), alert)
        if first is not alert:
            first.total += alert.total
            first.instances += alert.instances[:MAX_SHOWN]
            first.confidence = max(first.confidence, alert.confidence)
    return sorted(groups.values(), key=lambda a: a.risk, reverse=True)


def outcome(alerts: list[Alert], report: str) -> tuple[str, list[Detail]]:
    """`fail` se c'e un avviso di rischio medio o alto (`CHECK_FAILED`), `pass` altrimenti; gli
    avvisi minori si contano (`WARNINGS_FOUND`)."""
    serious = [a for a in alerts if SEVERITY[a.risk] in fnd.BLOCKING_SEVERITIES]
    details = [Detail("CHECK_FAILED", "error", f"ZAP {a.ref}, rischio {_RISK[a.risk]}: "
                      f"{_clean(a.name) or 'senza nome'}", _clean(a.site))
               for a in serious[:MAX_FINDINGS]]
    if len(serious) > MAX_FINDINGS:
        details.append(Detail("CHECK_FAILED", "error",
                              f"Altri {len(serious) - MAX_FINDINGS} avvisi di rischio medio o alto"))
    if len(alerts) > len(serious):
        details.append(Detail("WARNINGS_FOUND", "warning", f"{len(alerts) - len(serious)} avvisi di "
                              "rischio basso o informativo", report))
    return "fail" if serious else "pass", details


# ---------------------------------------------------------------- triage

def _safe_uri(uri: str) -> str:
    """`uri` senza parametri del percorso e senza parti che contengono una `@`. Va fatto prima di
    `redact`, che leggerebbe una `@` dopo l'host come la fine di utente e password."""
    match = _URI.fullmatch(uri)
    if match is None:
        return uri
    path, query = re.match(r"([^?#]*)(.*)", match.group(2), re.S).groups()
    return (match.group(1) + _ADDRESS.sub("***", _PATH_PARAMS.sub("", path))
            + _QUERY_ADDRESS.sub("***", query))


def _position(instance: dict) -> str:
    """Metodo, indirizzo e parametro di un'istanza. La query e i parametri del percorso (`;jsessionid=`)
    si tolgono: possono contenere token."""
    uri = instance.get("uri")
    uri = _safe_uri(re.split(r"[?#]", uri, maxsplit=1)[0]) if isinstance(uri, str) else ""
    param = _clean(instance.get("param"), 60)
    return " ".join(filter(None, (_clean(instance.get("method"), 10), _clean(uri),
                                  param and f"(parametro {param})"))) or "posizione non indicata"


def _finding(alert: Alert, report: str) -> dict:
    """Il rilievo nel formato 00 §3.9. L'applicazione in esecuzione non ha file ne riga: `file` e il
    sito, `line` e nullo e la categoria finisce quindi in `-design`; contiene l'ID della regola,
    cosi due avvisi diversi non sembrano mai lo stesso rilievo."""
    shown = "; ".join(_position(i) for i in alert.instances[:MAX_SHOWN])
    more = alert.total - min(len(alert.instances), MAX_SHOWN)
    cwe = f", CWE-{alert.cwe}" if alert.cwe else ""
    solution = _clean(html.unescape(_TAG.sub(" ", alert.solution)), 500)
    return {
        "level": "project", "author": AGENT, "reviewer": AGENT, "severity": SEVERITY[alert.risk],
        "category": f"dast-{alert.ref}-design", "file": _clean(alert.site), "line": None,
        "evidence": f"ZAP {alert.ref} «{_clean(alert.name)}» (rischio {_RISK[alert.risk]}{cwe}), "
                    f"{alert.total} posizioni: {shown or 'nessuna indicata'}"
                    + (f"; altre {more}" if more > 0 else "") + f". Rapporto: {report}",
        "tool_result": f"zap:{alert.ref}",
        "suggested_fix": solution or f"Vedi la regola ZAP {alert.ref}",
        "confidence": _CONFIDENCE[alert.confidence], "status": "open"}


def triage(root: Path, report: str, task: str | None = None, wave: str | None = None
           ) -> tuple[str, dict, list[Detail]]:
    """`dast-triage.py`: (stato, rilievi pronti per `findings.py add`, dettagli). Lo stato e quello
    di `outcome`; oltre `MAX_FINDINGS` rilievi si tengono i piu gravi e l'esito e `fail`. Se ZAP dice che
    la scansione non e valida l'esito e `error`, ma i rilievi ci sono lo stesso."""
    scope = {}
    if wave is not None:
        scope["wave"] = fnd.check_wave(wave)
    if task is not None:
        scope["task"] = task if task in approvals.PHASES else fnd.check_task(task)
    path, text = inputs.read_text(root, report, label="Rapporto", missing_code="INPUT_NOT_FOUND",
                                  errors="strict")
    _, alerts, notes = parse_report(text)
    merged = _merge(alerts)
    shown = clip(report if not Path(report).is_absolute() else path.name)
    status, details = outcome(merged, shown)
    details = notes + details
    if len(merged) > MAX_FINDINGS:
        status = "fail"
        details.append(Detail("FINDINGS_TRUNCATED", "error", f"Mostrati i {MAX_FINDINGS} rilievi più "
                              f"gravi su {len(merged)}: gli altri sono solo nel rapporto", shown))
    if any(d.code == "SCAN_FAILED" for d in notes):
        status = "error"
    return status, {"findings": [{**_finding(a, shown), **scope} for a in merged[:MAX_FINDINGS]],
                    "findings_total": len(merged), "alerts_total": len(alerts)}, cap_details(details)


# ---------------------------------------------------------------- permessi e accesso

def _origin(url: str) -> str:
    """L'origine di `url` per una scansione completa. ZAP toglie il percorso e attacca tutto l'host:
    accettare `/area` farebbe credere, a chi approva, che il resto non sia toccato."""
    match = _ORIGIN.fullmatch(url)
    if match is None:
        raise AvtError("ARGS_INVALID", "Con --mode full ZAP attacca tutto l'host: --url deve essere solo "
                       "http(s)://host[:porta], senza percorso, query o frammento")
    return match.group(1)


def approval_line(mode: str, url: str) -> str:
    """La riga che la domanda dell'approvazione deve contenere, da sola e identica."""
    return f"zap {mode}: {url}"


def _require_full_approval(root: Path, approval: str | None, origin: str) -> None:
    """La scansione attiva vuole la risposta `approve` a una domanda che ha la riga di questa modalita
    e di questo host: un'approvazione non vale mai per un'altra scansione."""
    line = approval_line("full", origin)
    if approval is not None:
        approvals.require_approved(root, approval, answer="approve", kinds=approvals.DECISIONS)
        question = approvals._read(approvals._path(root, approval))[0].get("question")
        if line in (row.strip() for row in str(question or "").splitlines()):
            return
    raise AvtError("SCAN_NEEDS_APPROVAL", "La modalità full attacca tutto l'host, non solo una pagina: "
                   "serve --approval APR-n con risposta `approve`. La domanda deve contenere, su una riga "
                   f"propria: `{line}`", status="fail")


def _program(root: Path, program: str, name: str) -> str:
    """Il programma di `tools.<name>`: un nome da cercare nel PATH o un percorso dentro il progetto.
    Il controllo e solo sul testo: su Windows guardare `//server/share` apre una connessione."""
    path = PureWindowsPath(program)  # separa sia con `/` sia con `\\`
    if path.drive or path.root or ".." in path.parts:
        raise AvtError("CONFIG_INVALID", f"tools.{name}: serve il nome di un programma del PATH o un "
                       f"percorso relativo dentro il progetto, non {clip(program)}")
    if len(path.parts) < 2:
        return program
    return tools.resolve(program, root) or str(root / program)


def _auth_env(root: Path, auth: str | None, url: str) -> dict:
    """Variabili con cui ZAP aggiunge un'intestazione di accesso, solo verso il bersaglio. Il file ha
    `value_env` (nome della variabile d'ambiente con il valore) e `header`; il valore non sta mai in
    un file ne in un argomento. Senza `auth` le variabili si tolgono."""
    if auth is None:
        return dict.fromkeys(_AUTH_ENV)
    _, text = inputs.read_text(root, auth, label="File di accesso", missing_code="INPUT_NOT_FOUND",
                               errors="strict")
    data = parse_yaml_map(text, "File di accesso")
    name, header = data.get("value_env"), data.get("header", "Authorization")
    if (set(data) - {"value_env", "header"} or not isinstance(name, str)
            or not _ENV_NAME.fullmatch(name) or not isinstance(header, str)
            or not _HEADER_NAME.fullmatch(header)):
        raise AvtError("INPUT_INVALID", "File di accesso: ammessi solo `value_env` (nome di una "
                       "variabile d'ambiente, obbligatorio) e `header` (nome di intestazione)",
                       status="fail")
    value = os.environ.get(name, "")
    if not value.strip() or not value.isprintable():
        raise AvtError("AUTH_MISSING", f"La variabile {name} manca, è vuota o ha caratteri non "
                       "ammessi: scansione non eseguita", status="not_run")
    return dict(zip(_AUTH_ENV, (header, value, urlsplit(url).hostname)))


# ---------------------------------------------------------------- scansione

def _failed(message: str) -> list[Detail]:
    return [Detail("SCAN_FAILED", "error", message)]


def _hider(secret: str | None):
    """Funzione che toglie da un testo la credenziale, intera o una sua parola di almeno
    `MIN_SECRET_WORD` caratteri, anche scritta come in HTML o in un indirizzo."""
    words = {secret, *(w for w in secret.split() if len(w) >= MIN_SECRET_WORD)} if secret else set()
    forms = {form for w in words for form in (
        w, html.escape(w), html.escape(w).replace("&#x27;", "&#39;"), html.escape(w, quote=False),
        quote(w), quote(w, safe=""))}
    ordered = sorted(forms, key=len, reverse=True)

    def hide(text: str) -> str:
        for form in ordered:
            text = text.replace(form, "***")
        return text
    return hide


def _redact_all(texts: list[str]) -> list[str]:
    """`redact` di molti testi in poche chiamate. Se un riconoscitore passa da un testo al seguente
    (una chiave privata non chiusa) il gruppo si divide a meta."""
    if len(texts) < 2:
        return [redact(t) for t in texts]
    if len(texts) <= 1000:
        parts = redact(_BETWEEN.join(texts)).split("\x00")
        if len(parts) == len(texts) and not any("\x00" in t for t in texts):
            return [part.strip("\n") for part in parts]
    half = len(texts) // 2
    return _redact_all(texts[:half]) + _redact_all(texts[half:])


def _cleaned(data, hide) -> str:
    """Il rapporto da conservare: ogni testo senza la credenziale della scansione e senza quelle che
    `redact` riconosce. Si lavora sui valori, cosi il JSON resta valido."""
    texts: dict[str, str] = {}

    def walk(item, use, key=None):
        if isinstance(item, dict):
            return {k: walk(v, use, k) for k, v in item.items()}
        if isinstance(item, list):
            return [walk(v, use, key) for v in item]
        if not isinstance(item, str) or (key in _NUMBERS and _REF.fullmatch(item)):
            return item
        return use(_safe_uri(hide(item)) if key == "uri" else hide(item))

    walk(data, lambda text: texts.setdefault(text, text))
    texts = dict(zip(texts, _redact_all(list(texts))))
    text = json.dumps(walk(data, texts.__getitem__), ensure_ascii=False, separators=(",", ":"))
    return text.encode("utf-8", "replace").decode("utf-8")  # un surrogato isolato non si scrive


def _oversized(folder: Path, hide) -> tuple[str | None, list[str]]:
    """Il testo ripulito di un rapporto troppo grande per essere analizzato e i suoi siti, se si
    riesce."""
    try:
        with open(folder / _REPORT, "rb") as handle:
            raw = handle.read(MAX_KEPT_BYTES + 1)
        if len(raw) > MAX_KEPT_BYTES:
            return None, []
        data = json.loads(raw)
        return _cleaned(data, hide), [str(site["@name"]) for site in data["site"]]
    except (OSError, ValueError, LookupError, TypeError, RecursionError, MemoryError):
        return None, []


def _production_seen(project: dict, sites: list[str]) -> bool:
    envs = project.get("environments")
    production = [read_endpoint(envs[k])[0] for k in production_names(envs)]
    seen = filter(None, (read_endpoint(s)[0] for s in set(sites)))
    return any(same_service(site, p) for site in seen for p in production if p)


def _credential_seen(url: str, sites: list[str]) -> bool:
    """ZAP confronta `ZAP_AUTH_HEADER_SITE` per "contiene": un altro host il cui nome comprende
    quello del bersaglio ha ricevuto la credenziale. Un nome non leggibile vale se lo contiene."""
    target = read_endpoint(url)[0][1]
    for site in set(sites):
        endpoint = read_endpoint(site)[0]
        host = site.lower() if endpoint is None else endpoint[1]
        if host != target and target in host:
            return True
    return False


def _wrong_hosts(project: dict, url: str, secret: str | None, sites: list[str]) -> list[Detail]:
    """Gli host raggiunti che rendono la scansione un incidente."""
    found = []
    if secret is not None and _credential_seen(url, sites):
        found.append(Detail("CREDENTIAL_EXPOSED", "error", "ZAP ha contattato un altro host il cui "
                            "nome contiene quello del bersaglio e gli ha mandato la credenziale "
                            "di --auth: revocala e avvisa il responsabile"))
    if _production_seen(project, sites):
        found.append(Detail("PRODUCTION_TARGET", "error", "Durante la scansione ZAP ha raggiunto "
                            "la produzione, di solito per un reindirizzamento: ferma le "
                            "scansioni e avvisa il responsabile"))
    return found


def _judge(run: tools.ToolRun, folder: Path, url: str, project: dict, secret: str | None,
           timeout_s: float, shown: str) -> tuple[str, list[Detail], str | None]:
    """(stato, rilievi, testo del rapporto da conservare)."""
    hide = _hider(secret)
    name = clip(run.argv[0])
    if run.missing:
        return "not_run", [Detail("ZAP_NOT_INSTALLED", "warning",
                                  f"{name} non trovato: scansione non eseguita")], None
    if run.timed_out:
        return "error", _failed(f"Scansione oltre {timeout_s:g} s. Se ZAP gira in un container, controlla "
                                "che non sia ancora attivo"), None
    entry = checks.exit_entry(checks.EXIT_CODES["zap-baseline"], run)
    if run.returncode != 0 and (entry is None or entry[0] == "error"):
        output = redact(hide(run.stderr.strip() or run.stdout.strip())).strip()
        return "error", _failed(f"{name} uscito con {run.returncode}: …{output[-300:]}"), None
    try:
        _, text = inputs.read_text(folder, _REPORT, label="Rapporto", missing_code="INPUT_NOT_FOUND",
                                   errors="strict")
        sites, alerts, notes = parse_report(text, secret is not None)
    except AvtError as exc:
        kept, sites = _oversized(folder, hide) if exc.code == "INPUT_TOO_LARGE" else (None, [])
        wrong = _wrong_hosts(project, url, secret, sites)
        where = f". Conservato ma non analizzato: {shown}" if kept is not None else ""
        failed = _failed(f"{name} uscito con {run.returncode}: {exc.message}{where}")
        return "fail" if wrong else "error", wrong + failed, kept
    status, details = outcome(_merge(alerts), shown)
    if run.returncode == 1 and status == "pass":
        status = "fail"
        details.insert(0, Detail("CHECK_FAILED", "error", "Una regola configurata come FAIL in ZAP "
                                                          "ha trovato un problema"))
    if read_endpoint(url)[0] not in (read_endpoint(s)[0] for s in sites):
        notes = _failed("Il rapporto non contiene il sito richiesto: non è stato esaminato") + notes
    if any(d.code == "SCAN_FAILED" for d in notes):  # gli avvisi trovati restano nell'elenco
        status = "error"
    details = notes + details
    wrong = _wrong_hosts(project, url, secret, sites)
    if wrong:
        status, details = "fail", wrong + details
    return status, details, _cleaned(json.loads(text), hide)


def zap_run(root: Path, url: str, mode: str, auth: str | None, approval: str | None
            ) -> tuple[str, dict, list[Detail]]:
    """`zap-run.py`: prima l'indirizzo, poi il permesso, poi ZAP in una cartella temporanea."""
    root = Path(root)
    url = check_url(root, url)
    if mode == "full":
        url = _origin(url)
        _require_full_approval(root, approval, url)
    elif approval is not None:
        raise AvtError("ARGS_INVALID", "--approval serve solo con --mode full")
    env = _auth_env(root, auth, url)
    project = config.load_project(root)
    name, command, default_s = SCANS[mode]
    timeout_s = checks.timeout_from_env(os.environ, default_s)
    argv = [url if a == "{url}" else a for a in zap_command(project, command, name)]
    argv[0] = _program(root, argv[0], name)
    stamp = clock.now().strftime("%Y%m%dT%H%M%S")  # un nome per scansione: i rilievi lo citano
    kept = paths.area_path(root, "stato") / "dast" / f"{mode}-{stamp}.json"
    ignore_notes = ignored_folder(root, kept.parent)
    extra: dict = {"url": clip(redact(url)), "mode": mode, "report_path": None}
    # un processo rimasto vivo puo tenere aperto il rapporto: la pulizia non deve fallire
    with tempfile.TemporaryDirectory(prefix="avt-dast-", ignore_cleanup_errors=True) as folder:
        run = tools.run(argv, Path(folder), timeout_s, env)
        status, details, text = _judge(run, Path(folder), url, project, env["ZAP_AUTH_HEADER_VALUE"],
                                       timeout_s, kept.relative_to(root).as_posix())
    if text is not None:
        locking.atomic_write_text(kept, text)
        extra["report_path"] = kept.relative_to(root).as_posix()
        details += ignore_notes
        if auth is not None:
            details.append(Detail("AUTH_NOT_VERIFIED", "warning", "Il rapporto non dice se l'accesso è "
                                  "riuscito: controlla che contenga pagine riservate"))
    elif auth is not None and not run.missing:
        details.append(Detail("AUTH_NOT_VERIFIED", "warning", "Non si sa quali host ha contattato ZAP "
                              "con la credenziale di --auth: se possono esserci reindirizzamenti "
                              "verso altri siti, revocala"))
    return status, extra, cap_details(details)
