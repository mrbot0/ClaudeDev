"""Test di carico con k6, solo in staging, e confronto con gli NFR (piano 2D, P3 e P11).

    thresholds:
      - {requirement: NFR-0004, measure: latency_p95, limit: "300 ms"}

La soglia deve essere quella scritta nella `Misura` del requisito: allargarla qui non lo soddisfa. La
Misura si confronta solo se `read_target` ne capisce ogni numero.

A k6 si dice di non seguire i reindirizzamenti e di non contattare l'host della produzione. Lo script è
codice: deve leggere l'indirizzo da `__ENV.AVT_TARGET_URL`, e si rifiuta se nomina un altro indirizzo o
un'opzione che cambia la destinazione (`hosts`, `redirects`). La lettura non prova tutto: un nome
costruito a pezzi o scritto in un file importato non si vede. Il DNS non si interroga: due nomi diversi
che portano alla stessa macchina non si riconoscono.

Opzioni e riepilogo seguono la documentazione di k6 e non sono stati provati con il programma vero."""

import ipaddress
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from avt import checks_target, config, e2e, inputs, migrations, pkgtools, releases, requirements, slo, tools
from avt.errors import AvtError
from avt.result import Detail, Status
from avt.text import clip

TIMEOUT_S = 1800.0
MIN_REQUESTS = 100
MAX_THRESHOLDS = 100
MAX_SILENT_ERRORS = 0.01  # senza una soglia sugli errori, oltre questa quota la latenza non dice nulla
REQUIREMENTS = ".team-memory/progetto/requisiti/requisiti.md"
_THRESHOLDS_CROSSED = 99  # uscita di k6
_UNITS = {"ms": Fraction(1), "s": Fraction(1000), "%": Fraction(1, 100), "req/s": Fraction(1),
          "richieste/s": Fraction(1)}
_TIME, _RATE = ("ms", "s"), ("req/s", "richieste/s")
# misura -> (metrica di k6, valore, unità ammesse, la soglia è un minimo)
_MEASURES = {
    "latency_avg": ("http_req_duration", "avg", _TIME, False),
    "latency_p50": ("http_req_duration", "p(50)", _TIME, False),
    "latency_p95": ("http_req_duration", "p(95)", _TIME, False),
    "latency_p99": ("http_req_duration", "p(99)", _TIME, False),
    "error_rate": ("http_req_failed", "value", ("%",), False),
    "throughput": ("http_reqs", "rate", _RATE, True)}
_LIMIT = re.compile(r"([0-9]{1,9}(?:[.,][0-9]{1,6})?) ?(ms|s|%|req/s|richieste/s)")
# opzioni di k6 che cambiano la destinazione: `hosts` sostituisce il DNS dopo il controllo del nome
# vietato, `redirects` di una richiesta vince su --max-redirects
_REROUTES = re.compile(r"(?<![\w$])(?:hosts|redirects|maxRedirects|K6_\w+)(?![\w$])")

_HEX = re.compile(r"\\x([0-9a-fA-F]{2})|\\u\{0*([0-9a-fA-F]{1,5})\}")
_PROXIES = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}

# lettura della `Misura`: tutto in minuscolo e con spazi singoli
_NUMBER = re.compile(r"[0-9](?:[0-9.,]*[0-9])?")
_PLAIN = re.compile(r"[0-9]{1,9}(?:[.,][0-9]{1,6})?")
_THOUSANDS = re.compile(r"[1-9][0-9]{0,2}[.,][0-9]{3}")  # 10.000: diecimila o dieci?
# verso subito prima del numero -> (è un minimo, l'uguale non basta)
_ARTICLE = r"(?: (?:i|il|lo|l'))? ?"
_AT_MOST = "≤|<=|al massimo|massimo|non oltre|non superior[ei] (?:a|al|allo|all'|ai)|entro"
_BELOW = "<|sotto|meno (?:di|del|dello|dell'|dei)|inferior[ei] (?:a|al|allo|all'|ai)"
_DIRECTIONS = [(re.compile(rf"(?:^|[^\w<>=≤≥])({words}){_ARTICLE}$"), minimum, strict)
               for words, minimum, strict in (
    (_AT_MOST, False, False), (_BELOW, False, True), ("≥|>=|almeno|non meno di", True, False))]
_NEGATED = re.compile(r"\bnon ?$")
_UNIT = re.compile(r" ?(?:(ms|millisecond[io])|(s|second[io])|(%)|(req/s|richieste/s|richieste al secondo))(?![\w/%])")
_UNIT_NAMES = ("ms", "s", "%", "req/s")
# dopo una percentuale: che cosa conta il limite
_OF_FAILURES = re.compile(r" (?:(?:di|delle) richieste (?:fallite|in errore)|di errori)(?!\w)")
_USERS = r" (?:utenti|users)(?: (?:contemporanei|simultanei|attivi))?(?!\w)"
# carico prima del limite: poi un segno, un articolo o ciò che si misura
_LOAD_BEFORE = re.compile(_USERS + r"(?= ?(?:[,;:)]|(?:il|la|l'|p[0-9]|[≤<])))")
_LOAD_INTRO = re.compile(r"(?:\bcon )?(?:(?:\bun )?\bcarico di )?$")
# coda dopo il limite: niente, o il carico
_TAIL = re.compile(r"(?:,? ?\(?(?:con )?(?:(?:un )?carico di )?([1-9][0-9]{0,6})" + _USERS + r"\)?)?[ .;]*")
_BEFORE_P = re.compile(r"(?<!\w)p$")
_PERCENTILE = re.compile(r" ?[°º]? percentile(?!\w)")
# «il 95% delle richieste entro 300 ms» è il 95° percentile
_SHARE_INTRO = re.compile(r"(?:^|[,;:(] ?| (?=il |almeno il ))((?:almeno )?(?:il )?)$")
_SHARE = re.compile(r" ?% delle (?:richieste|risposte)(?: (?:risponde|rispondono))?(?: in)? ?"
                    rf"(?=(?:{_AT_MOST}|{_BELOW}){_ARTICLE}[0-9])")
_MEAN = re.compile(r"\b(?:(?:tempo|latenza)(?: di risposta)? (?:medi[oa]|in media)|tempo medio di risposta"
                   r"|media (?:del tempo di risposta|della latenza))(?: è)? ?$")
# quantità, carichi e negazioni che, se restano prima del limite, ne cambiano il senso
_QUANTITIES = re.compile(
    r"\b(?:utent\w*|users?|vus?|session\w*|sessions?|conness\w*|connection\w*|rps|req|client\w*|visitator\w*"
    r"|traffic\w*|caric(?:o|hi)|picc(?:o|hi)|contemporane\w*|simultane\w*|concorrent\w*|parallel\w*"
    r"|\w*(?:cento|mille|mila|milion|miliard)\w*|migliai\w*|centinai\w*"
    r"|(?:vent(?:i|un|ott)|trent|quarant|cinquant|sessant|settant|ottant|novant)\w*"
    r"|due|tre|quattro|cinque|sei|sette|otto|nove|dieci|undici|dodici|tredici|quattordici|quindici|sedici"
    r"|diciassette|diciotto|diciannove|decin\w*|dozzin\w*|quindicin\w*|zero|nessun\w*|doppi\w*|tripl\w*|metà|mezz\w*"
    r"|second[io]|minut[io]|or[ae]|giorn\w*|quotidian\w*|settiman\w*|mes[ei]|mensil\w*|\w*mestral\w*"
    r"|ann[oi]|annu\w*"
    r"|non|mai|senza|salvo|tranne|eccetto|almeno|oltre|meno|più|quasi|circa|solo|fino|superior\w*|maggior\w*"
    r"|percentil\w*|median\w*|medi[ao])\b|[<>=≤≥%]|/(?:s|min|h)\b")
_FAILURES = re.compile(r"\b(?:error[ei]|fallit[aeio]|falliment[io])\b")
_SUCCESSES = re.compile(r"\b(?:riuscit\w*|success\w*|corrett\w*|buon fine)\b")
_TEMPLATE_FIELDS = {"categoria", "misura", "come si verifica", "stato"}  # il modello di un NFR
_RULE_LINE = re.compile(r" {0,3}([-*_])(?: *\1){2,} *")  # separatore di Markdown
_REWRITE = ("Scrivi un solo limite con il verso e dopo solo gli utenti, per esempio «95° percentile ≤ 300 ms con 50 "
            "utenti contemporanei» o «richieste fallite ≤ 1 %»")


# ---------------------------------------------------------------- bersaglio

def _strict(project: dict) -> dict:
    """`project` con un nome che `checks_target`, `migrations` ed `e2e` riconoscono per ogni ambiente che
    `releases` considera produzione: loro lasciano passare un nome ambiguo come `www`. Non c'è uno ambiguo
    ancora senza indirizzo, né uno di prova che loro prenderebbero per produzione (`product-demo`)."""
    envs = project.get("environments")
    if not isinstance(envs, dict):
        return project
    production, out = releases.production_names(project), {}
    for name, value in envs.items():
        if (str(name) in production) == checks_target.looks_like_production(name):
            out[name] = value
        elif str(name) in production and value is not None and value != "":
            out[f"production ({name!r})"] = value
    return {**project, "environments": out}


def staging(project: dict, env: str) -> dict:
    """Solleva se `env` non è `staging`, o se sta sulla macchina della produzione, su qualunque porta:
    carico e ripristino la toccherebbero comunque. Restituisce il progetto di `_strict`, da usare per
    ogni altro controllo sulla produzione."""
    production = releases.production_names(project)
    if env in production:
        raise AvtError("PRODUCTION_TARGET", f"{clip(env)} è la produzione: qui si lavora solo in "
                                            f"{releases.STAGING}", status="fail")
    envs = project.get("environments")
    if env != releases.STAGING and isinstance(envs, dict) and env in envs:
        raise AvtError("TARGET_NOT_ALLOWED", f"si lavora solo in `{releases.STAGING}`, non in {clip(env)}",
                       status="fail")
    project = _strict(project)
    migrations.check_target(project, env)
    envs = project["environments"]
    machine = checks_target._machine(checks_target.read_endpoint(envs[env])[0][1])
    for name in releases.production_names(project):
        if checks_target._machine(checks_target.read_endpoint(envs[name])[0][1]) == machine:
            raise AvtError("PRODUCTION_TARGET", f"{clip(env)} sta sulla stessa macchina di {clip(name)}",
                           status="fail")
    return project


def _blocked(project: dict) -> list[str]:
    """Le opzioni che vietano a k6 l'host della produzione. k6 confronta il nome scritto nello script:
    `hosts` le aggirerebbe, vedi `_REROUTES`."""
    out = []
    envs = project["environments"]
    staging_host = checks_target.read_endpoint(envs[releases.STAGING])[0][1]
    for name in releases.production_names(project):
        host = checks_target.read_endpoint(envs[name])[0][1]
        try:
            network = ipaddress.ip_network(host)  # k6 vuole il prefisso: /32 o /128
        except ValueError:
            out += ["--block-hostnames", host]
            # anche i sottodomini, se lo staging non è uno di questi
            if "." in host and not staging_host.endswith("." + host):
                out += ["--block-hostnames", "*." + host]
        else:
            out += ["--blacklist-ip", str(network)]
    return out


# ---------------------------------------------------------------- soglie

def _read_thresholds(root: Path, arg: str) -> list[dict]:
    _, text = inputs.read_text(root, arg, label="--thresholds", missing_code="INPUT_NOT_FOUND")
    items = slo.unique_map(text, "--thresholds").get("thresholds")
    if not isinstance(items, list) or not 0 < len(items) <= MAX_THRESHOLDS:
        raise AvtError("INPUT_INVALID", f"--thresholds: serve `thresholds`, da 1 a {MAX_THRESHOLDS} voci",
                       status="fail")
    out = []
    for number, item in enumerate(items, 1):
        def bad(why: str) -> AvtError:
            return AvtError("INPUT_INVALID", f"--thresholds, voce {number}: {why}", status="fail")

        if not isinstance(item, dict) or set(item) != {"requirement", "measure", "limit"}:
            raise bad("servono solo requirement, measure e limit")
        requirement, measure, limit = item["requirement"], item["measure"], item["limit"]
        if not isinstance(requirement, str) or not re.fullmatch(r"NFR-[0-9]{4}", requirement):
            raise bad("requirement deve essere un NFR-nnnn")
        if not isinstance(measure, str) or measure not in _MEASURES:
            raise bad(f"measure deve essere una di {', '.join(_MEASURES)}")
        match = _LIMIT.fullmatch(limit.strip()) if isinstance(limit, str) else None
        if match is None or match[2] not in _MEASURES[measure][2]:
            raise bad(f"limit è un testo con numero e unità ({' o '.join(_MEASURES[measure][2])})")
        number_text = match[1].replace(",", ".")
        out.append({"requirement": requirement, "measure": measure, "limit": limit.strip(),
                    "number": Fraction(number_text),
                    "unit": "req/s" if match[2] in _RATE else match[2],
                    "value": Fraction(number_text) * _UNITS[match[2]]})
    return out


@dataclass(frozen=True)
class Target:
    """Ciò che una `Misura` chiede."""
    number: Fraction
    unit: str
    minimum: bool
    strict: bool  # «meno di»: l'uguale non basta
    percentile: str | None
    users: int | None
    rest: str  # testo non interpretato: descrive che cosa si misura


def _limit(text: str, start: int, end: int) -> tuple[tuple, int, int] | None:
    """((numero, unità, minimo, stretto), inizio, fine) se il numero in `text[start:end]` è un limite."""
    number, before = text[start:end], text[max(0, start - 40):start]
    unit = _UNIT.match(text, end)
    if not unit or not _PLAIN.fullmatch(number) or _THOUSANDS.fullmatch(number):
        return None
    for pattern, minimum, strict in _DIRECTIONS:
        word = pattern.search(before)
        if word and not _NEGATED.search(before[:word.start(1)]):
            name = _UNIT_NAMES[unit.lastindex - 1]
            return ((Fraction(number.replace(",", ".")), name, minimum, strict),
                    start - len(before) + word.start(1), unit.end())
    return None


def _role(text: str, start: int, end: int) -> tuple[str, object, int, int] | None:
    """(ruolo, valore, inizio, fine) di un numero che viene prima del limite, None se non si capisce."""
    number, before = text[start:end], text[max(0, start - 40):start]
    if not number.isdigit() or len(number) > 7:
        return None
    if (word := _LOAD_BEFORE.match(text, end)):
        return "carico", int(number), start - len(_LOAD_INTRO.search(before)[0]), word.end()
    if _BEFORE_P.search(before) and not re.match(r"\w", text[end:end + 1]):
        return "percentile", number, start - 1, end
    if (word := _PERCENTILE.match(text, end)):
        return "percentile", number, start, word.end()
    intro, word = _SHARE_INTRO.search(before), _SHARE.match(text, end)
    if intro and word:
        return "percentile", number, start - len(intro[1]), word.end()
    return None


def read_target(target: str, measure: str) -> Target:
    """La `Misura` letta in tre parti: ciò che si misura, il limite, il carico. Prima del limite il testo
    è libero, ma senza numeri, quantità o carichi non capiti; dopo si accetta solo il carico in utenti.
    Altrimenti `ValueError` con la parte non capita: indovinare vorrebbe dire dichiarare rispettato un
    altro limite."""
    text = " ".join(target.lower().replace("’", "'").split())
    roles: dict = {}
    rest, last, limit = [], 0, None
    for match in _NUMBER.finditer(text):
        role = _role(text, *match.span())
        if role is None:
            limit = _limit(text, *match.span())
            if limit is None:
                raise ValueError(f"non si capisce il numero in «{clip(text[match.start():match.end() + 25].strip())}»")
            break
        name, value, start, end = role
        if name in roles:
            raise ValueError(f"contiene più di un {name}")
        roles[name] = value
        rest.append(text[last:start])
        last = end
    if limit is None:
        raise ValueError("manca un limite con verso e unità")
    (number, unit, minimum, strict), start, end = limit
    rest.append(text[last:start])
    failures = _OF_FAILURES.match(text, end) if unit == "%" else None
    end = failures.end() if failures else end
    tail = _TAIL.fullmatch(text, end)
    if tail is None:
        raise ValueError(f"dopo il limite non si capisce «{clip(text[end:].strip())}»")
    if tail[1]:
        if "carico" in roles:
            raise ValueError("contiene più di un carico")
        roles["carico"] = int(tail[1])
    percentile = roles.get("percentile")
    if measure == "latency_avg":
        if percentile or not (mean := _MEAN.search(rest[-1])):
            raise ValueError("latency_avg vale solo se subito prima del limite c'è «tempo medio di risposta»")
        rest[-1] = rest[-1][:mean.start()]
    left = " | ".join(rest)
    if any(c.isnumeric() for c in left):
        raise ValueError("contiene un numero scritto con simboli non riconosciuti")
    if (word := _QUANTITIES.search(left)):
        raise ValueError(f"non si capisce «{word[0]}» prima del limite")
    if measure == "error_rate" and (not (failures or _FAILURES.search(left)) or _SUCCESSES.search(left)):
        raise ValueError("error_rate vale solo se parla di errori o richieste fallite, non di quelle riuscite")
    shown = " … ".join(part for r in rest if (part := r.strip(" ,;:.()")))
    return Target(number, unit, minimum, strict, percentile, roles.get("carico"), shown)


def _outside(lines: list[str], requirement: requirements.Requirement) -> str:
    """Ciò che l'NFR dice fuori dalla riga della `Misura`: campi che il modello non prevede e sottoelenchi.
    `ValueError` se una condizione può essersi persa: sotto la Misura, in un campo ripetuto, o in una riga
    che il lettore dei requisiti scarta."""
    if requirement.item_list("Misura"):
        raise ValueError("ha un sottoelenco: scrivi tutto su una riga")
    labels: set[str] = set()
    inside = False
    for line in lines[requirement.line:]:
        heading = requirements._HEADING.match(line)
        if heading and (len(heading[1]) <= 3 or requirements._LOOKS_LIKE_ID.match(heading[2].lstrip("*_` "))):
            break
        field = requirements._FIELD.match(line)
        if field:
            label, inside = field[1].strip().casefold(), True
            if label in labels:
                raise ValueError(f"il campo «{clip(field[1].strip())}» del requisito è ripetuto")
            labels.add(label)
        elif line.strip() and not _RULE_LINE.fullmatch(line) and (
                not inside or not line[0].isspace() or requirements._FENCE.match(line)):
            raise ValueError(f"nel requisito c'è una riga fuori dai campi, «{clip(line.strip())}»: scrivi tutto "
                             "sulla riga della Misura")
    out = []
    for label in {**requirement.fields, **requirement.items}:
        known = label.casefold() in _TEMPLATE_FIELDS
        parts = [] if known else [requirement.fields.get(label, "")]
        parts = [p for p in (*parts, *requirement.items.get(label, [])) if p]
        if parts:
            out.append(f"{label}: {'; '.join(parts)}")
    return " … ".join(out)


def _check_same(threshold: dict, target: Target) -> None:
    """`ValueError` se la soglia non è quella della Misura per percentile, valore, unità o verso."""
    measure = threshold["measure"]
    percentile = measure.removeprefix("latency_p") if measure.startswith("latency_p") else None
    if target.percentile != percentile:
        raise ValueError(f"{measure} non corrisponde: il percentile della Misura è {target.percentile or 'assente'}")
    if (target.number, target.unit) != (threshold["number"], threshold["unit"]):
        raise ValueError(f"il limite non è «{threshold['limit']}»")
    if target.minimum != _MEASURES[measure][3]:
        raise ValueError(f"{measure} ha un {'minimo' if _MEASURES[measure][3] else 'massimo'}, la Misura il contrario")


# ---------------------------------------------------------------- misure

def _value(metrics: dict, metric: str, stat: str) -> float | None:
    found = metrics.get(metric)
    value = found.get(stat) if isinstance(found, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None
    return value


def _summary(path: Path) -> dict:
    """`metrics` del riepilogo di k6; `{}` se manca o non si legge."""
    try:
        with open(path, "rb") as handle:
            data = json.loads(handle.read(requirements.MAX_INPUT_BYTES))
    except (OSError, ValueError, RecursionError):
        return {}
    metrics = data.get("metrics") if isinstance(data, dict) else None
    return metrics if isinstance(metrics, dict) else {}


def _compare(threshold: dict, metrics: dict, target: "Target") -> tuple[Detail | None, float | None]:
    metric, stat, _, minimum = _MEASURES[threshold["measure"]]
    where = threshold["requirement"]
    measured = _value(metrics, metric, stat)
    if measured is None:
        return Detail("NFR_NOT_COMPARABLE", "warning", f"k6 non ha misurato {metric} {stat}", where), None
    reached = _value(metrics, "vus", "max")
    if target.users is not None and (reached is None or reached < target.users):
        return Detail("NFR_NOT_COMPARABLE", "warning", f"il requisito vale con {target.users} utenti, il test ha "
                      f"raggiunto {'?' if reached is None else f'{reached:g}'}", where), measured
    exact, limit = Fraction(str(measured)), threshold["value"]  # 0.01 è 1/100, non il binario più vicino
    if (exact < limit if minimum else exact > limit) or (target.strict and exact == limit):
        shown = f"{100 * measured:g} %" if metric == "http_req_failed" else f"{measured:g}"
        return Detail("NFR_NOT_MET", "error", f"{threshold['measure']}: misurato {shown}, "
                      f"{'minimo' if minimum else 'massimo'} {threshold['limit']}", where), measured
    return None, measured


# ---------------------------------------------------------------- esecuzione

def check(root: Path, script: str, env: str, thresholds: str) -> tuple[Status, list[Detail], dict]:
    """`load-test.py`: avvia k6 su `env` e confronta le misure con gli NFR."""
    root = Path(root)
    project = config.load_project(root)
    project = staging(project, env)
    url, refused = checks_target.target_url(project, env)
    if url is None:
        raise AvtError("TARGET_NOT_ALLOWED", str(refused), status="fail")
    path, text = inputs.read_text(root, script, label="--script", missing_code="INPUT_NOT_FOUND")
    plain = _HEX.sub(lambda m: chr(min(int(m[1] or m[2], 16), 0x10FFFF)), text)
    e2e._check_command(project, ["k6", text, plain], url, root)
    if "AVT_TARGET_URL" not in text:
        raise AvtError("TARGET_NOT_ALLOWED", "lo script non legge __ENV.AVT_TARGET_URL: non si sa verso "
                                             "dove va il carico", status="fail")
    if _REROUTES.search(e2e._decoded(plain)):
        raise AvtError("TARGET_NOT_ALLOWED", "lo script nomina hosts, redirects, maxRedirects o una variabile "
                                             "K6_*, anche solo in un commento: possono portare il carico "
                                             "altrove. Toglili", status="fail")
    wanted = _read_thresholds(root, thresholds)
    document = requirements.load(root, REQUIREMENTS)
    active = {r.id: r for r in document.requirements if r.active}
    extra: dict = {"env": env, "requests": 0, "results": []}
    missing = sorted({t["requirement"] for t in wanted} - set(active))
    if missing:
        return Status.FAIL, [Detail("REQ_NOT_FOUND", "error", "requisito assente o rimosso", m)
                             for m in missing], extra
    targets, details = [], []
    for threshold in wanted:
        text = active[threshold["requirement"]].field("Misura")
        try:
            target = read_target(text, threshold["measure"])
            _check_same(threshold, target)
            outside = _outside(document.lines, active[threshold["requirement"]])
            targets.append(target)
        except ValueError as exc:
            details.append(Detail("NFR_NOT_COMPARABLE", "warning", f"Misura «{clip(text)}»: {exc}. {_REWRITE}",
                                  threshold["requirement"]))
        else:  # il testo non interpretato si mostra sempre: lo giudica chi legge
            extra["results"].append({k: threshold[k] for k in ("requirement", "measure", "limit")} | {
                "measured": None, "text": clip(text, 500), "not_interpreted": clip(
                    " … ".join(p for p in (target.rest, outside) if p), 500)})
    if details:  # con soglie da correggere il carico sarebbe sprecato
        return Status.NOT_RUN, details, extra
    with tempfile.TemporaryDirectory(prefix="avt-k6-", ignore_cleanup_errors=True) as temp:
        summary, settings = Path(temp) / "summary.json", Path(temp) / "config.json"
        settings.write_text("{}", encoding="utf-8")  # quella dell'utente potrebbe contenere `hosts`
        argv = [*tools.plain_command("k6", project, root), "run", "--config", str(settings), "--quiet",
                "--no-color", "--no-usage-report", "--max-redirects", "0", *_blocked(project),
                "--summary-trend-stats", "avg,p(50),p(95),p(99)", "--summary-export", str(summary), str(path)]
        # K6_* cambia opzioni e può mandare i risultati fuori; con un proxy k6 si collega a quello e gli
        # indirizzi vietati non si controllano più
        k6_env = {n: None for n in os.environ if n.upper().startswith("K6_") or n.upper() in _PROXIES}
        run = tools.run(argv, root, TIMEOUT_S, {**k6_env, "AVT_TARGET": env, "AVT_TARGET_URL": url})
        metrics = _summary(summary)
    if run.missing or run.timed_out or run.returncode is None or run.returncode < 0:
        broken = pkgtools.broken(run, "k6", None, TIMEOUT_S)
        return Status.NOT_RUN if run.missing else Status.ERROR, [broken], extra
    if run.returncode not in (0, _THRESHOLDS_CROSSED):
        return Status.ERROR, [Detail("TOOL_ERROR", "error", f"k6 uscito con {run.returncode}: "
                                     f"{pkgtools.tail(run)}")], extra
    if run.returncode:
        details.append(Detail("NFR_NOT_MET", "error", "una soglia scritta nello script è superata", clip(script)))
    count = _value(metrics, "http_reqs", "count") or 0
    extra["requests"] = count
    if count < MIN_REQUESTS:
        details.append(Detail("NOT_ENOUGH_DATA", "warning", f"{count:g} richieste misurate: ne servono almeno "
                              f"{MIN_REQUESTS}"))
    else:
        for threshold, target, row in zip(wanted, targets, extra["results"]):
            detail, row["measured"] = _compare(threshold, metrics, target)
            details += [detail] if detail else []
        failed = _value(metrics, "http_req_failed", "value")
        if not any(t["measure"] == "error_rate" for t in wanted) and (
                failed is None or failed > MAX_SILENT_ERRORS):
            details.append(Detail("NFR_NOT_COMPARABLE", "warning", "richieste fallite oltre l'1% o non misurate, "
                                  "e nessuna soglia sugli errori: le altre misure non valgono"))
    status = (Status.FAIL if any(d.severity == "error" for d in details)
              else Status.NOT_RUN if details else Status.PASS)
    return status, details, extra
