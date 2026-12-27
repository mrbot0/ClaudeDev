"""Suite end-to-end dichiarate in `checks.e2e` di project.yaml (Task 6 del piano 2A).

    checks:
      e2e:
        ordini: [pytest, tests/integration, "--junitxml={report}"]

Ogni suite e un comando come lista di argomenti, mai una riga di shell. `{url}` diventa l'indirizzo
controllato dell'ambiente, `{report}` un file temporaneo in cui il comando scrive i risultati JUnit,
poi conservato in `.team-memory/stato/e2e/<suite>.xml`; il comando riceve anche `AVT_TARGET` (nome)
e `AVT_TARGET_URL`. Senza `{report}` un'uscita 0 non dice se dei test sono girati: l'esito e
`not_run`. Prima si controllano gli indirizzi
(mai la produzione), poi che l'ambiente risponda; solo allora la suite parte. Nessun test si ripete:
una ripetizione nasconderebbe l'instabilita, che si legge invece dal report (`TEST_FLAKY`)."""

import http.client
import re
import tempfile
import threading
import unicodedata
from itertools import chain
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree

from avt import checks, checks_target, config, ignored, inputs, junit, locking, paths, tools
from avt.errors import AvtError
from avt.links import is_link
from avt.redact import redact
from avt.result import Detail
from avt.text import MAX_DETAILS, cap_details, clip

RUN_TIMEOUT_S = 30 * 60
READY_TIMEOUT_S = 10.0
DEFAULT_ENV = "dev"
MAX_ARGS = 1000
MAX_ADDRESSES = 100  # indirizzi diversi scritti in un comando
_SUITE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?")
_RESERVED = re.compile(r"(?i)(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?")  # nomi di Windows
# ogni indirizzo web, anche dentro un altro: `,` e `;` separano gli elementi di una lista
_ADDRESS = re.compile(r"(http|ws)(s?)://([^\s/?#\"'<>,;|&]*)", re.IGNORECASE)
_ESCAPED = re.compile(r"\\u([0-9a-fA-F]{4})")
_ELEMENT = re.compile(r"[^\s,;=\"']+")
_NAMES = (re.compile(r"[\w.-]+"),  # un nome o un numero; poi un IPv6
          re.compile(r"(?<![\w.:-])[0-9a-fA-F]*(?::[0-9a-fA-F.]*){2,}(?![\w.-])"))
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+")
_EMAIL_OPTION = re.compile(r"(?i)--(?:(?:test|login|admin)-)?(?:e?mail|user(?:name)?)")
_REMOTE = {"ssh", "scp", "sftp", "rsync"}  # qui `utente@host` e un host
# caratteri che la risoluzione dei nomi (UTS 46) ignora, oltre alla categoria Cf
_INVISIBLE = re.compile("[\\u034f\\u180b-\\u180f\\ufe00-\\ufe0f\\U000e0100-\\U000e01ef]")
_PARAMETERS = re.compile(r"\[.*", re.DOTALL)
_LAUNCHERS = {"uv", "uvx", "poetry", "pipenv", "pdm", "hatch", "rye", "coverage"}
_SPACES = re.compile(r"\s+")
_REPORT = "{report}"


# ---------------------------------------------------------------- configurazione

def suites(project: dict) -> dict[str, list[str]]:
    """`checks.e2e` di project.yaml: suite -> comando; `{}` se non e configurato."""
    section = project.get("checks")
    raw = section.get("e2e") if isinstance(section, dict) else None
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise AvtError("CONFIG_INVALID", "checks.e2e deve essere una mappa suite -> comando.")
    for name, command in raw.items():
        if (not isinstance(name, str) or not _SUITE.fullmatch(name) or _RESERVED.fullmatch(name)):
            raise AvtError("CONFIG_INVALID", f"checks.e2e: nome di suite non valido: {clip(name)}")
        if not (isinstance(command, list) and 0 < len(command) <= MAX_ARGS
                and all(isinstance(a, str) and a and "\x00" not in a for a in command)):
            raise AvtError("CONFIG_INVALID",
                           f"checks.e2e.{name}: serve un comando scritto come lista non vuota di "
                           "testi, per esempio [pytest, tests/integration].")
    if len({name.lower() for name in raw}) < len(raw):  # avrebbero lo stesso file di risultati
        raise AvtError("CONFIG_INVALID", "checks.e2e: due suite hanno lo stesso nome a parte le "
                                         "maiuscole.")
    return {name: list(command) for name, command in raw.items()}


# ---------------------------------------------------------------- indirizzi nel comando

def _decoded(text: str) -> str:
    """`text` e le sue forme senza `\\uxxxx` e `%xx`, anche codificate piu volte, una per riga."""
    forms = [text, _ESCAPED.sub(lambda m: chr(int(m[1], 16)), text)]
    for _ in range(3):
        plain = unquote(forms[-1])
        if plain == forms[-1]:
            break
        forms.append(plain)
    return "\n".join(forms)


def _plain(text: str) -> str:
    """`text` come lo legge chi risolve un nome: senza caratteri invisibili, larghezze normali."""
    text = "".join(c for c in _INVISIBLE.sub("", text) if unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFKC", text).replace("\u3002", ".")


def _ascii_names(name: str) -> list[str]:
    """Le forme `xn--` di un nome non ASCII: i programmi ne usano due diverse (`ß`, `ς`)."""
    labels = ["xn--" + part.encode("punycode").decode("ascii") if not part.isascii() else part
              for part in name.lower().split(".")]
    try:
        return [".".join(labels), name.encode("idna").decode("ascii")]
    except UnicodeError:
        return [".".join(labels)]


def _is_production(name: str, element: str, end: int, production: tuple[str, str, int]) -> bool:
    """Vero se `name`, che finisce in `end` dentro `element`, e l'host della produzione. Sulla
    macchina locale conta anche la porta; un nome che non si legge basta che contenga l'host."""
    if not name.isascii():
        return any(_is_production(n, element, end, production) for n in _ascii_names(name))
    host = checks_target._machine(production[1])
    port = re.match(r":[0-9]+", element[end:]) if host == "localhost" else None
    if host == "localhost" and name.isdigit() and not port:  # un numero qualunque, come 0
        return False
    if ":" in name:
        name = f"[{name}]"
    elif "." in host:
        name = name.strip("._-")
    endpoint = checks_target._read_endpoint(f"http://{name}{port[0] if port else ''}")[0]
    if endpoint is None:
        return host in name.lower() if "." in host else name.strip("._").lower() == host
    if host == "localhost":
        return checks_target._same_service(endpoint, production)
    return checks_target._machine(endpoint[1]) == host


def _is_path(element: str, root: Path | None) -> bool:
    """Vero se `element` e un percorso del progetto, o ha una `/` senza schema, porta o utente."""
    if "/" in element and not re.search(r"//|[:@]", element):
        return True
    try:
        return root is not None and (root / element).exists()
    except (OSError, ValueError):
        return False


def _names_production(project: dict, argv: list[str], url: str, root: Path | None) -> bool:
    """Vero se il comando contiene l'host della produzione, comunque sia separato dal resto. Sono
    ammessi l'indirizzo dato, `utente@host` come valore di un'opzione come `--email` e, se l'host
    non ha punti (`app`), un percorso come `tests/app`."""
    envs = project.get("environments")
    production = [e for key in checks_target._production_names(envs)
                  if (e := checks_target._read_endpoint(envs[key])[0])]
    allowed = re.compile(rf"(?<![\w.@-]){re.escape(urlsplit(url).netloc)}(?![\w:.-])")
    remote = PurePosixPath(argv[0].replace("\\", "/")).stem.lower() in _REMOTE
    previous = ""
    for arg in argv:
        option, equals, value = arg.partition("=")
        if not equals:
            option, value = previous, arg
        previous = arg
        if not remote and _EMAIL_OPTION.fullmatch(option) and _EMAIL.fullmatch(value):
            continue
        text = allowed.sub(" ", _plain(_decoded(arg)))
        for element in dict.fromkeys(_ELEMENT.findall(text)):
            for match in chain.from_iterable(p.finditer(element) for p in _NAMES):
                if any(_is_production(match[0], element, match.end(), p)
                       and ("." in p[1] or ":" in p[1] or p[1] == "localhost"
                            or not _is_path(element, root)) for p in production):
                    return True
    return False


def _check_command(project: dict, argv: list[str], url: str, root: Path | None = None) -> None:
    """Rifiuta un comando che nomina la produzione, con qualunque schema o senza, oppure un
    indirizzo http, https, ws o wss non ammesso (`fail`, come `checks_target.check_url`). `url` e
    l'ambiente gia ammesso: puo stare sullo stesso host della produzione, su un'altra porta."""
    if _names_production(project, argv, url, root):
        raise AvtError("PRODUCTION_TARGET", "il comando nomina l'host della produzione",
                       status="fail")
    text = "\n".join(map(_decoded, argv))
    addresses = dict.fromkeys(f"http{m[2].lower()}://{m[3]}" for m in _ADDRESS.finditer(text))
    if len(addresses) > MAX_ADDRESSES:
        raise AvtError("TARGET_NOT_ALLOWED", f"oltre {MAX_ADDRESSES} indirizzi diversi",
                       status="fail")
    for address in addresses:
        checks_target._admit(project, address, "un indirizzo")


# ---------------------------------------------------------------- ambiente

def _answer(url: str) -> int:
    """Lo stato HTTP di una sola GET. `http.client` non segue i reindirizzamenti e non usa proxy;
    il corpo non si legge."""
    parts = urlsplit(url)
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname, parts.port, timeout=READY_TIMEOUT_S)
    try:
        path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._")
        query = f"?{quote(parts.query, safe='/%:@!$&()*+,;=~-._?')}" if parts.query else ""
        connection.request("GET", path + query, headers={"User-Agent": "avt-e2e",
                                                         "Connection": "close"})
        return connection.getresponse().status
    finally:
        connection.close()


def not_ready(url: str) -> str | None:
    """Perche l'ambiente non e pronto, `None` se risponde. Ogni stato sotto 500 e una risposta,
    anche un reindirizzamento o un 404. L'attesa ha una scadenza unica: il tempo massimo del socket
    da solo ricomincerebbe a ogni byte (e non vale per il DNS)."""
    outcome: list = []

    def ask() -> None:
        try:
            outcome.append(_answer(url))
        except (OSError, http.client.HTTPException, ValueError) as exc:
            outcome.append(f"{type(exc).__name__}: {exc}")

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    worker.join(READY_TIMEOUT_S)
    if not outcome:
        return f"nessuna risposta entro {READY_TIMEOUT_S:g} s"
    if isinstance(outcome[0], str):
        return clip(outcome[0])
    return f"risponde con lo stato {outcome[0]}" if outcome[0] >= 500 else None


# ---------------------------------------------------------------- esecuzione

def _tail(run: tools.ToolRun) -> str:
    """La fine dell'uscita del comando, su una riga: e un dato, solo per capire il guasto."""
    text = redact(run.stderr.strip() or run.stdout.strip())  # prima di tagliare
    return _SPACES.sub(" ", text[-300:]).strip()


def _is_pytest(command: list[str]) -> bool:
    """`pytest`, `python ... -m pytest`, `uv run pytest`..."""
    program = Path(command[0]).name.lower().removesuffix(".exe").removesuffix(".cmd")
    return (program in ("pytest", "py.test") or ("-m", "pytest") in zip(command, command[1:])
            or (program in _LAUNCHERS and "pytest" in command[1:]))


def _case_details(report: junit.Report, returncode: int, extra: dict) -> list[Detail]:
    """Conti in `extra` e rilievi dei test. Un test rosso e poi verde con lo stesso nome nella
    stessa suite, quando il comando esce con 0, e una ripetizione riuscita: instabile, non fallito.
    In un'altra suite e lo stesso test su un altro browser."""
    green = {(c.suite, c.classname, c.name) for c in report.cases if c.outcome == "passed"}
    counts = {"passed": 0, "failed": 0, "skipped": 0, "flaky": 0}
    details: list[Detail] = []
    for case in report.cases:
        outcome = case.outcome
        repeated = returncode == 0 and (case.suite, case.classname, case.name) in green
        if outcome == "failed" and repeated:
            outcome = "flaky"
        counts[outcome] += 1
        if outcome not in ("failed", "flaky"):
            continue
        name = message = ""
        if counts[outcome] <= MAX_DETAILS:  # gli altri non si mostrano: basta contarli
            name = clip(redact(f"{case.classname}::{case.name}" if case.classname else case.name))
            message = clip(redact(case.message)) or "nessun messaggio"
        if outcome == "failed":
            details.append(Detail("TESTS_FAILED", "error", f"Test fallito: {name}: {message}",
                                  clip(case.file) or None))
        else:
            details.append(Detail("TEST_FLAKY", "warning", "Test riuscito solo dopo una "
                                  f"ripetizione: {name}", clip(case.file) or None))
    details += [Detail("RUN_ERROR", "error", f"Errore fuori dai test: {clip(redact(message))}")
                for message in report.errors]
    if report.errors_total > len(report.errors):
        details.append(Detail("RUN_ERROR", "error", f"Altri {report.errors_total - len(report.errors)}"
                                                    " errori fuori dai test"))
    extra.update(counts)
    return details


# ---------------------------------------------------------------- report conservato

def _kept_report(root: Path, suite: str) -> Path:
    """`.team-memory/stato/e2e/<suite>.xml`; nessun tratto puo essere un collegamento."""
    target = paths.area_path(root, "stato") / "e2e" / f"{suite}.xml"
    current = Path(root)
    for part in target.relative_to(root).parts:
        current = current / part
        if is_link(current):
            raise AvtError("CONFIG_INVALID",
                           f"Collegamento non ammesso nel percorso dei risultati: {clip(current)}")
    return target


_DROPPED = {"system-out", "system-err", "properties"}


def _clean(text: str) -> str:
    """Il report senza uscita dei test, proprieta e credenziali. I nomi dei test restano, tranne i
    segreti nei parametri `[...]`: servono a collegarli ai requisiti. `text` e gia passato da `junit.parse` (niente DTD ne entita)."""
    root = ElementTree.fromstring(text)
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag.rpartition("}")[2] in _DROPPED:
                parent.remove(child)
        for key, value in parent.attrib.items():
            parent.set(key, _PARAMETERS.sub(lambda m: redact(m[0]), value)
                       if key in ("name", "classname", "file") else redact(value))
        parent.text = redact(parent.text) if parent.text else parent.text
        parent.tail = redact(parent.tail) if parent.tail else parent.tail
    return ElementTree.tostring(root, encoding="unicode") + "\n"


def _forget(path: Path) -> None:
    """Toglie il report dell'esecuzione precedente: se la suite non parte non deve restare."""
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise AvtError("TOOL_ERROR", "Il report dell'esecuzione precedente non si può togliere: "
                                     f"{type(exc).__name__}") from None


def _judge(command: list[str], run: tools.ToolRun, folder: Path | None, extra: dict,
           kept: Path | None = None) -> tuple[str, list[Detail]]:
    """Esito della suite. Col report contano sia i test sia il codice di uscita; un report
    leggibile si conserva in `kept`."""
    if run.missing:
        return "not_run", [Detail("TOOL_NOT_INSTALLED", "warning",
                                  f"Programma non trovato: {clip(command[0])}")]
    if run.timed_out:
        return "error", [Detail("TOOL_TIMEOUT", "error",
                                f"Suite oltre il tempo massimo di {RUN_TIMEOUT_S:g} s")]
    if run.returncode is None or run.returncode < 0:
        return "error", [Detail("TOOL_ERROR", "error",
                                f"Suite non avviata o interrotta: {_tail(run) or 'motivo ignoto'}")]
    code = run.returncode
    if _is_pytest(command) and code in checks.EXIT_CODES["pytest"]:
        status, note = checks.EXIT_CODES["pytest"][code]
        return status, [Detail(note or "TOOL_ERROR", "warning" if status == "not_run" else "error",
                               f"pytest è uscito con {code}: {_tail(run)}")]
    if folder is None:
        details = [Detail("NO_TEST_REPORT", "warning",
                          "Il comando non usa {report}: non si sa se dei test sono girati, quindi "
                          "non vale come successo")]
        if code:
            details.insert(0, Detail("TESTS_FAILED", "error",
                                     f"La suite è uscita con {code}: {_tail(run)}"))
        return "fail" if code else "not_run", details
    try:
        _, text = inputs.read_text(folder, "report.xml", label="risultati",
                                   missing_code="INPUT_NOT_FOUND", errors="strict")
        report = junit.parse(text, "risultati")
    except AvtError as exc:
        return "error", [Detail("TOOL_ERROR", "error", f"Uscita {code}, report JUnit non "
                                f"utilizzabile: {exc.message}. {_tail(run)}".strip())]
    if kept is not None:
        locking.atomic_write_text(kept, _clean(text))
        extra["report_path"] = ".team-memory/" + "/".join(kept.parts[-3:])
    details = _case_details(report, code, extra)
    if any(d.severity == "error" for d in details):
        return "fail", details
    if code:
        return "fail", [Detail("RUN_ERROR", "error", f"Nessun test fallito nel report, ma la suite "
                               f"è uscita con {code}: {_tail(run)}")] + details
    if not extra["passed"] and not extra["flaky"]:
        return "not_run", [Detail("NO_TESTS_RUN", "warning",
                                  "Nessun test eseguito (nessuno trovato o tutti saltati): non è "
                                  "un successo")]
    return "pass", details


def run(root: Path, suite: str, env: str | None) -> tuple[str, dict, list[Detail]]:
    """`e2e-run.py`: esegue `checks.e2e.<suite>` verso `environments.<env>` (predefinito `dev`).
    Restituisce (stato, conti dei test, rilievi); i conti e `report_path` sono `None` senza
    report."""
    root = Path(root)
    env = DEFAULT_ENV if env is None else env
    extra: dict = {"suite": clip(suite), "environment": clip(env), "passed": None, "failed": None,
                   "skipped": None, "flaky": None, "report_path": None}
    project = config.load_project(root)
    known = suites(project)
    if not known:
        return "not_run", extra, [Detail("NO_CHECKS_CONFIGURED", "warning",
                                         "Nessuna suite in checks.e2e di project.yaml")]
    if suite not in known:
        raise AvtError("ARGS_INVALID", f"Suite sconosciuta: {clip(suite)} (checks.e2e: "
                                       f"{clip(', '.join(known))})")
    kept = _kept_report(root, suite)
    warnings = ignored.ignored_folder(root, kept.parent)
    _forget(kept)
    url, refused = checks_target.target_url(project, env)
    if url is None:
        return "fail", extra, [Detail("TARGET_NOT_ALLOWED", "error",
                                      f"Destinazione non ammessa: {refused}", clip(env))]
    wants_report = any(_REPORT in a for a in known[suite])
    command = [a.replace("{url}", url) for a in known[suite]]
    try:  # un indirizzo scritto a mano nel comando passa dalla stessa guardia
        _check_command(project, command, url, root)
    except AvtError as exc:
        if exc.status != "fail":
            raise
        return "fail", extra, [Detail(exc.code, "error", f"Indirizzo nel comando di "
                                      f"checks.e2e.{suite}: {exc.message}. Usa {{url}}")]
    reason = not_ready(url)
    if reason is not None:
        return "not_run", extra, [Detail("ENV_NOT_READY", "warning",
                                         f"L'ambiente {clip(env)} non è pronto: {reason}. Suite "
                                         "non eseguita", clip(env))]
    # un processo rimasto vivo puo tenere aperto il report: la pulizia non deve fallire
    with tempfile.TemporaryDirectory(prefix="avt-e2e-", ignore_cleanup_errors=True) as folder:
        report = str(Path(folder) / "report.xml")
        argv = [a.replace(_REPORT, report) for a in command]
        result = tools.run(argv, root, RUN_TIMEOUT_S, {"AVT_TARGET": env, "AVT_TARGET_URL": url})
        status, details = _judge(command, result, Path(folder) if wants_report else None, extra,
                                 kept)
    return status, extra, cap_details(details + warnings)
