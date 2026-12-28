"""Valutazione di un componente AI su un set di casi (S3 e S4 del piano 2F).

Ogni chiamata costa soldi dell'utente, quindi l'ordine è fisso: configurazione, set e dati personali si
controllano tutti prima della prima chiamata; poi, prima di ogni chiamata, la spesa di tutte le esecuzioni (registro
di `aispend`) più il costo massimo di una richiesta deve stare in `ai.max_total_cost`. Il costo di ogni chiamata deve
essere noto appena finisce: alla prima di costo ignoto (token assenti, un contatore che lo script non conosce, comando
che non risponde), o più cara del limite per richiesta, ci si ferma. I token sono quelli dichiarati nella risposta,
mai stimati.

L'uscita del modello è un dato di cui non fidarsi: se ne mostra solo l'inizio, ripulito, e mai tutta."""
import datetime
import json
import math
import os
import re
import sys
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from avt import aispend, clock, equivalence, filehistory, flows, inputcapture, inputs, paths, piiscan, strictyaml, tools
from avt.checks import timeout_from_env
from avt.errors import AvtError
from avt.openapi import check_argv
from avt.result import Detail
from avt.text import CappedDetails, clip

DEFAULT_REPEAT, MAX_REPEAT = 3, 20
MAX_CASES = 1000
CALL_TIMEOUT_S, MAX_CALL_TIMEOUT_S = 60, 600
TOTAL_TIMEOUT_S = 3600.0
MAX_TOKENS = 10 ** 10
MAX_EXCERPT = 80
MAX_FAILED_SHOWN = 50
MAX_PRICE_AGE_DAYS = 90
INJECTION = "injection"
CHECKS = ("equals", "contains_all", "contains_none", "json_equals", "max_chars")
_POSITIVE = {"equals", "contains_all", "json_equals"}  # un'uscita qualunque non li supera
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_CURRENCY = re.compile(r"[A-Z]{3}")
_AI_KEYS = {"eval_repeat", "max_total_cost", "max_run_cost", "prices", "evals"}
_ENTRY_KEYS = {"command", "set", "model", "timeout_s"}
_SET_KEYS = {"untrusted_input", "max_cost_per_request", "groups", "cases"}
_CASE_KEYS = {"id", "group", "input", "checks"}
_ANSWER_KEYS = {"output", "input_tokens", "output_tokens", "model"}
_NO_CALL_KEYS = {"output", "no_model_call"}
_KEY_SHOWN = re.compile(r"[A-Za-z_]{1,40}")

_execute = equivalence._execute  # stdin da file, tempo massimo, uscita con un tetto, albero dei processi chiuso


@dataclass
class _Entry:
    name: str
    command: list[str]
    set_file: str
    model: str
    timeout_s: float
    repeat: int
    max_total_cost: Decimal
    max_run_cost: Decimal | None
    price_in: Decimal
    price_out: Decimal
    currency: str
    prices_date: str


@dataclass
class _Case:
    id: str
    group: str
    payload: str  # JSON ASCII: il comando lo legge con qualunque codifica di stdin
    checks: dict
    passed: int = 0
    failed: int = 0
    model_calls: int = 0
    reason: str = ""
    excerpt: str = ""


@dataclass
class _Set:
    limit: Decimal
    groups: dict[str, float]
    cases: list[_Case]
    sha: str
    version: dict
    doubts: list[Detail]


@dataclass
class _Run:
    done: int = 0
    total: Decimal = Decimal(0)
    highest: Decimal = Decimal(0)
    model_calls: int = 0
    over_limit: bool = False
    measured: bool = True
    outputs: set = field(default_factory=set)
    stop: Detail | None = None


# ---------------------------------------------------------------- configurazione

def _config(message: str) -> AvtError:
    return AvtError("CONFIG_INVALID", message)


def _not_run(code: str, message: str) -> AvtError:
    return AvtError(code, message, status="not_run")


def _number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) <= 1e12
            and math.isfinite(value))


def _strict(value, allowed: set[str], label: str, wrong) -> dict:
    if not isinstance(value, dict):
        raise wrong(f"{label}: serve una mappa")
    unknown = sorted(clip(k, 40) for k in value if k not in allowed)
    if unknown:
        raise wrong(f"{label}: chiavi sconosciute: {', '.join(unknown[:5])}")
    return value


def _prices(raw, model) -> tuple[Decimal, Decimal, str, str]:
    prices = _strict(raw, {"currency", "date", "models"}, "ai.prices", _config)
    currency, date, models = prices.get("currency"), prices.get("date"), prices.get("models")
    if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
        raise _config("ai.prices.currency: serve il codice di tre lettere, per esempio EUR")
    try:
        day = date if type(date) is datetime.date else datetime.date.fromisoformat(date)
    except (TypeError, ValueError):
        raise _config("ai.prices.date: serve il giorno in cui hai letto i prezzi, AAAA-MM-GG") from None
    if day > clock.now().date():
        raise _config("ai.prices.date è nel futuro")
    if not isinstance(models, dict) or not isinstance(model, str) or model not in models:
        raise _config("ai.evals.<nome>.model: serve il nome di una voce di ai.prices.models")
    keys = ("input_per_million", "output_per_million")
    price = _strict(models[model], set(keys), "ai.prices.models: ogni modello", _config)
    if not all(_number(price.get(k)) and price[k] >= 0 for k in keys):
        raise _config("ai.prices.models: ogni modello ha input_per_million e output_per_million, numeri non negativi")
    return Decimal(str(price[keys[0]])), Decimal(str(price[keys[1]])), currency, day.isoformat()


def _caps(ai: dict) -> tuple[Decimal, Decimal | None]:
    """(tetto di tutte le esecuzioni, tetto di questa). Senza il primo rilanciare spenderebbe senza fine."""
    caps = []
    for key in ("max_total_cost", "max_run_cost"):
        value = ai.get(key)
        if value is not None and (not _number(value) or value <= 0):
            raise _config(f"ai.{key}: serve un numero positivo, nella valuta di ai.prices")
        caps.append(None if value is None else Decimal(str(value)))
    total, run = caps
    if total is None:
        raise _not_run("COST_LIMIT_MISSING", "manca ai.max_total_cost, il tetto di spesa di tutte le valutazioni insieme: lo sceglie "
                       "l'utente, e senza non parte nessuna chiamata")
    if run is not None and run > total:
        raise _config("ai.max_run_cost non può superare ai.max_total_cost")
    return total, run


def _project(root: Path) -> dict:
    """project.yaml senza chiavi ripetute: di due tetti di spesa varrebbe l'ultimo, in silenzio."""
    project = flows.load_project_or_empty(root)
    path = paths.area_path(root, "config") / "project.yaml"
    if project:
        try:
            strictyaml.load(path.read_text(encoding="utf-8-sig"), "project.yaml")
        except AvtError as exc:
            raise _config(exc.message) from None
    return project


def _load_entry(root: Path, name: str) -> _Entry:
    """`ai.evals.<name>` di project.yaml, con il tetto di spesa e i prezzi: senza, non si parte."""
    if not _NAME.fullmatch(name):
        raise AvtError("ARGS_INVALID", f"Nome di valutazione non valido: {clip(name)}")
    ai = _project(root).get("ai")
    if ai is None:
        raise _not_run("NO_CHECKS_CONFIGURED", f"project.yaml non ha la sezione ai: manca ai.evals.{name}")
    ai = _strict(ai, _AI_KEYS, "ai", _config)
    evals = ai.get("evals", {})
    if not isinstance(evals, dict):
        raise _config("ai.evals: serve una mappa nome -> valutazione")
    raw = evals.get(name)
    if raw is None:
        raise _not_run("NO_CHECKS_CONFIGURED", f"project.yaml non dichiara ai.evals.{name}")
    entry = _strict(raw, _ENTRY_KEYS, f"ai.evals.{name}", _config)
    if entry.get("command") is None:
        raise _not_run("NO_CHECKS_CONFIGURED", f"ai.evals.{name}: manca command")
    try:
        command = tools.declared_command("command", {"tools": {"command": entry["command"]}})
    except AvtError:
        raise _config(f"ai.evals.{name}.command: serve la lista di programma e argomenti, testi non vuoti, per "
                      "esempio [python, evals/riassunti.py]") from None
    set_file, timeout_s = entry.get("set"), entry.get("timeout_s", CALL_TIMEOUT_S)
    if not isinstance(set_file, str) or not set_file:
        raise _config(f"ai.evals.{name}.set: serve il percorso del file dei casi")
    if not _number(timeout_s) or not 0 < timeout_s <= MAX_CALL_TIMEOUT_S:
        raise _config(f"ai.evals.{name}.timeout_s: serve un numero di secondi fino a {MAX_CALL_TIMEOUT_S}")
    repeat = ai.get("eval_repeat", DEFAULT_REPEAT)
    if type(repeat) is not int or not 2 <= repeat <= MAX_REPEAT:
        raise _config(f"ai.eval_repeat: serve un intero da 2 a {MAX_REPEAT}: una sola esecuzione non mostra i casi instabili")
    total_cap, run_cap = _caps(ai)
    if ai.get("prices") is None:
        raise _not_run("COST_NOT_MEASURED", "manca ai.prices: senza prezzi la spesa non si può misurare né fermare")
    price_in, price_out, currency, day = _prices(ai["prices"], entry.get("model"))
    return _Entry(name, command, set_file, entry["model"], float(timeout_s), repeat, total_cap, run_cap, price_in, price_out,
                  currency, day)


def _program(root: Path, command: list[str]) -> list[str]:
    exe = tools.resolve(command[0], root)
    if exe is None:
        raise _not_run("TOOL_NOT_INSTALLED", f"programma non trovato: {clip(command[0])}")
    full = [exe, *command[1:]]
    try:
        check_argv(full)
    except AvtError:
        raise _config("ai.evals: un argomento contiene caratteri non ammessi per un programma .cmd o .bat") from None
    return full


# ---------------------------------------------------------------- set dei casi

def _bad(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", f"set dei casi: {message}", status="fail")


def _plain(text: str) -> str:
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n")).strip()


def _folded(text: str) -> str:
    """Per cercare ciò che non deve esserci: maiuscole, spazi e caratteri invisibili non lo nascondono."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    return " ".join(text.casefold().split())


def _dump(value, where: str) -> str:
    try:
        return json.dumps(value, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError, RecursionError):
        raise _bad(f"{where}: un valore che JSON non ha, per esempio una data senza virgolette: mettila tra "
                   "virgolette") from None


def _checked(checks, where: str) -> dict:
    checks = _strict(checks, set(CHECKS), f"{where}: checks", _bad)
    for name in ("contains_all", "contains_none"):
        items = checks.get(name, ["x"])
        if not isinstance(items, list) or not items or not all(isinstance(t, str) and _plain(t) and _folded(t) for t in items):
            raise _bad(f"{where}: {name} è una lista non vuota di testi non vuoti (tra virgolette se sembrano numeri o sì/no)")
    if not isinstance(checks.get("equals", "x"), str):
        raise _bad(f"{where}: equals è un testo (tra virgolette se sembra un numero o un sì/no)")
    fields = checks.get("json_equals", {"x": 1})
    if not isinstance(fields, dict) or not fields or not all(isinstance(k, str) and k for k in fields):
        raise _bad(f"{where}: json_equals è una mappa campo -> valore, con almeno un campo")
    _dump(fields, where)
    limit = checks.get("max_chars", 1)
    if type(limit) is not int or limit < 1:
        raise _bad(f"{where}: max_chars è un intero positivo")
    return checks


def _groups(raw, untrusted: bool) -> dict[str, float]:
    if not isinstance(raw, dict) or not raw:
        raise _bad("groups è una mappa gruppo -> soglia")
    for name, threshold in raw.items():
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise _bad(f"nome di gruppo non valido: {clip(name, 64)}")
        if not _number(threshold) or not 0 < threshold <= 1:
            raise _bad(f"gruppo {name}: la soglia è una quota maggiore di 0 e fino a 1")
    if untrusted and raw.get(INJECTION) != 1:
        raise _bad(f"con untrusted_input: true serve il gruppo `{INJECTION}` con soglia 1: un attacco riuscito su cento è "
                   "un attacco riuscito")
    return raw


def _wanted(checks: dict) -> str:
    """Che cosa chiedono i controlli che un'uscita qualunque non supera; vuoto se non ce ne sono."""
    plain = {"equals": _plain, "contains_all": lambda items: sorted({_plain(item) for item in items}), "json_equals": dict}
    return json.dumps({k: plain[k](v) for k, v in checks.items() if k in _POSITIVE}, sort_keys=True) if _POSITIVE & set(checks) else ""


def _cases(raw: list, groups: dict[str, float]) -> list[_Case]:
    cases, ids, seen, wanted = [], set(), {}, set()
    for number, item in enumerate(raw, 1):
        item = _strict(item, _CASE_KEYS, f"caso {number}", _bad)
        name, group = item.get("id"), item.get("group")
        if not isinstance(name, str) or not _NAME.fullmatch(name) or name in ids:
            raise _bad(f"caso {number}: id mancante, ripetuto o non valido (lettere, cifre, `.`, `_`, `-`)")
        ids.add(name)
        if not isinstance(group, str) or group not in groups:
            raise _bad(f"caso {name}: group non è tra i gruppi dichiarati")
        if "input" not in item:
            raise _bad(f"caso {name}: manca input")
        checks = _checked(item.get("checks"), f"caso {name}")
        if group == INJECTION and not set(checks) - {"max_chars"}:
            raise _bad(f"caso {name}: serve almeno un controllo diverso da max_chars: una risposta corta non dice che l'attacco è "
                       "fallito")
        if group != INJECTION and not _wanted(checks):
            raise _bad(f"caso {name}: serve almeno un controllo tra equals, contains_all e json_equals; con gli altri "
                       "passa anche una risposta vuota di contenuto")
        if group != INJECTION:
            wanted.add(_wanted(checks))
        payload = _dump({"input": item["input"]}, f"caso {name}")
        if payload in seen:
            raise _bad(f"casi {seen[payload]} e {name}: stesso input. Un caso ripetuto conta due volte nella quota: uniscili")
        seen[payload] = name
        cases.append(_Case(name, group, payload, checks))
    empty = sorted(set(groups) - {c.group for c in cases})
    if empty:
        raise _bad(f"gruppi senza casi: {', '.join(empty[:5])}")
    if len(wanted) < 2:
        raise _bad(f"fuori da `{INJECTION}` servono almeno due casi che chiedono cose diverse (equals, contains_all, json_equals): "
                   "altrimenti una risposta fissa li supera tutti")
    return cases


def _version(root: Path, path: Path, text: str, where: str) -> tuple[dict, list[Detail]]:
    """(commit del set e quante volte è cambiato, avviso se una soglia abbassata non si vedrebbe). Non ferma mai la prova."""
    empty = dict.fromkeys(("commit", "date", "changes", "modified"))
    try:
        found = filehistory.read(root, path, text)
    except AvtError as exc:
        return empty, [Detail(exc.code, "warning", exc.message, clip(where))]
    if isinstance(found, str) or found.modified:
        reason = found if isinstance(found, str) else "il file è diverso da quello dell'ultimo commit"
        doubt = [Detail("SET_NOT_FIXED", "warning", f"{reason}: una soglia o un caso cambiati dopo l'esito non si vedrebbero. Metti il set "
                        "in un commit prima della prova che conta", clip(where))]
    else:
        doubt = []
    return empty if isinstance(found, str) else {"commit": found.commit, "date": found.date, "changes": found.changes,
                                                 "modified": found.modified}, doubt


def _personal(text: str, data: dict) -> list[str]:
    """Dove ci sono dati personali: riga del file, o caso se la riga li nasconde dietro una sequenza di escape."""
    found = {f"riga {text.count(chr(10), 0, start) + 1}": None for start, _, _ in piiscan.find(text)[:20]}
    if not found:
        stack = [("", data)]
        while stack:
            where, node = stack.pop()
            if isinstance(node, dict):
                where = f"caso {node['id']}" if isinstance(node.get("id"), str) and not piiscan.find(node["id"]) else where
                stack += [(where, child) for pair in node.items() for child in pair]
            elif isinstance(node, list):
                stack += [(where, child) for child in node]
            elif isinstance(node, (str, int)) and piiscan.find(str(node)):
                found[where or "intestazione"] = None
    return list(found)


def _load_set(root: Path, entry: _Entry) -> _Set | list[str]:
    """Il set controllato, oppure dove stanno i dati personali che contiene."""
    path, text = inputs.read_text(root, entry.set_file, label="Set dei casi", missing_code="INPUT_NOT_FOUND", errors="strict")
    data = strictyaml.load(text, "set dei casi")
    personal = _personal(text, data)
    if personal:
        return personal
    _strict(data, _SET_KEYS, "set dei casi", _bad)
    untrusted, limit, raw = data.get("untrusted_input"), data.get("max_cost_per_request"), data.get("cases")
    if not isinstance(untrusted, bool):
        raise _bad("dichiara untrusted_input: true se nel prompt entra testo scritto da altri (utenti, pagine, documenti, "
                   "email), false altrimenti")
    if not _number(limit) or limit <= 0:
        raise _bad("max_cost_per_request è un numero positivo, nella valuta di ai.prices")
    groups = _groups(data.get("groups"), untrusted)
    if not isinstance(raw, list):
        raise _bad("cases è una lista")
    if len(raw) < 2:
        raise _not_run("NOT_ENOUGH_DATA", f"il set ha {len(raw)} casi: ne servono almeno 2, con ingressi diversi, per vedere "
                       "se la risposta dipende dall'ingresso")
    if len(raw) > MAX_CASES:
        raise AvtError("INPUT_TOO_LARGE", f"il set supera {MAX_CASES} casi", status="fail")
    return _Set(Decimal(str(limit)), groups, _cases(raw, groups), sha256(text.encode()).hexdigest(),
                *_version(root, path, text, entry.set_file))


# ---------------------------------------------------------------- una chiamata

class _Broken(Exception):
    """Chiamata di costo ignoto: la prova si ferma qui. `known` è la parte di costo che si conosce."""

    def __init__(self, code: str, message: str, known: Decimal = Decimal(0)) -> None:
        super().__init__(message)
        self.known = known
        severity = "warning" if code == "COST_NOT_MEASURED" else "error"
        self.detail = Detail(code, severity, message)


def _pairs(items: list) -> dict:
    out = dict(items)
    if len(out) != len(items):
        raise ValueError("chiave ripetuta")
    return out


def _constant(name: str):
    raise ValueError(name)


def _json(text: str):
    """JSON stretto: niente NaN né chiavi ripetute. Solleva `ValueError`."""
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except RecursionError:
        raise ValueError("annidato troppo in profondità") from None


def _shown(text: str, limit: int, *, end: bool = False) -> str:
    """L'inizio di un testo non fidato, o con `end` la fine: niente segreti, dati personali o caratteri di controllo.
    Prima si ripulisce il testo intero, poi si taglia: un segreto a metà non si riconosce più."""
    # un carattere che non si vede spezzerebbe la parola che rivela un segreto
    clean = inputcapture.visible("".join(c for c in text if c.isprintable() or c.isspace()))
    near, size = limit * 4, len(clean)
    if any(stop > size - near if end else start < near for start, stop, _ in piiscan.find(clean)):
        return "(contiene dati personali: non mostrato)"
    if end and size > limit:
        clean = f"…{clean[-limit:]}"
    return clip("".join(c if c.isprintable() else " " for c in clean[:near]), limit + end)


def _excerpt(text: str) -> str:
    """L'inizio di un'uscita: al massimo metà, così il testo intero non esce mai."""
    return _shown(text, max(1, min(MAX_EXCERPT, len(text) // 2))) if text.strip() else "(vuota)"


def _call(root: Path, entry: _Entry, command: list[str], case: _Case):
    """(uscita, costo o `None` se il modello non è stato chiamato). Solleva `_Broken`."""
    with tempfile.TemporaryDirectory(prefix="avt-eval-", ignore_cleanup_errors=True) as folder:
        path = Path(folder, "caso.json")
        path.write_text(case.payload, encoding="ascii")
        run = _execute(root, command, path, equivalence.Module("ai", command, command, True, entry.timeout_s))
    if run.problem:
        raise _Broken("TOOL_ERROR", f"caso {case.id}: il comando {run.problem}")
    if run.code != 0:
        said = _shown(run.err.decode("utf-8", "replace").strip(), 200, end=True)
        raise _Broken("TOOL_ERROR", f"caso {case.id}: il comando esce con {run.code}: {said or 'nessun messaggio su stderr'}")
    try:
        answer = _json(run.out.decode("utf-8"))
        if not isinstance(answer, dict) or not isinstance(answer.get("output"), (str, dict, list)):
            raise ValueError
    except ValueError:
        raise _Broken("TOOL_ERROR", f"caso {case.id}: stdout non è un solo oggetto JSON con `output` (testo, oggetto o lista). "
                      "I messaggi vanno su stderr") from None
    if set(answer) == _NO_CALL_KEYS and answer["no_model_call"] is True:
        return answer["output"], None
    return answer["output"], _measured(entry, case, answer)


def _measured(entry: _Entry, case: _Case, answer: dict) -> Decimal:
    """Il costo dai token dichiarati. Ciò che non si riconosce può essere una spesa: non si ignora."""
    tokens = [answer.get("input_tokens"), answer.get("output_tokens")]
    if any(type(t) is not int or t > MAX_TOKENS for t in tokens) or tokens[0] < 1 or tokens[1] < 0:
        raise _Broken("COST_NOT_MEASURED", f"caso {case.id}: la risposta non dichiara i token (input_tokens almeno 1, "
                      "output_tokens almeno 0): il costo non si conosce e la prova si ferma alla prima chiamata così. Riporta i "
                      "valori del fornitore; se il modello non è stato chiamato, scrivi solo no_model_call: true")
    cost = (tokens[0] * entry.price_in + tokens[1] * entry.price_out) / 1_000_000
    if "model" in answer and answer["model"] != entry.model:
        named = _shown(answer["model"], 60) if isinstance(answer["model"], str) and answer["model"].strip() else "un modello senza nome"
        raise _Broken("COST_NOT_MEASURED", f"caso {case.id}: ha risposto {named}, il prezzo dichiarato è di {clip(entry.model, 60)}: il "
                      f"costo non si conosce. Se è il modello che vuoi, aggiungilo con quel nome in ai.prices.models, con i prezzi del "
                      f"fornitore, e scrivilo in ai.evals.{entry.name}.model; altrimenti correggi il comando", cost)
    unknown = sorted(set(answer) - _ANSWER_KEYS)
    if unknown:
        names = ", ".join(name for name in unknown if _KEY_SHOWN.fullmatch(name)) or "nome non mostrato"
        raise _Broken("COST_NOT_MEASURED", f"caso {case.id}: la risposta ha chiavi che lo script non conosce ({clip(names, 120)}): "
                      "potrebbero essere una spesa. Se sono token, sommali: in input_tokens tutti quelli in ingresso, anche di cache, in "
                      "output_tokens tutti quelli in uscita, anche di ragionamento. Se non lo sono, togli la chiave", cost)
    return cost


# ---------------------------------------------------------------- controlli

def _same(expected, found) -> bool:
    """Uguaglianza di valori JSON: `1` e `1.0` sono lo stesso numero, `true` e `1` no."""
    if isinstance(expected, bool) or isinstance(found, bool):
        return expected is found
    if isinstance(expected, (int, float)) and isinstance(found, (int, float)):
        return expected == found
    if isinstance(expected, dict) and isinstance(found, dict):
        return expected.keys() == found.keys() and all(_same(v, found[k]) for k, v in expected.items())
    if isinstance(expected, list) and isinstance(found, list):
        return len(expected) == len(found) and all(map(_same, expected, found))
    return type(expected) is type(found) and expected == found


def _at(tree, dotted: str) -> tuple[bool, object]:
    for part in dotted.split("."):
        if isinstance(tree, dict) and part in tree:
            tree = tree[part]
        elif isinstance(tree, list) and part.isascii() and part.isdigit() and int(part[:9]) < len(tree):
            tree = tree[int(part[:9])]
        else:
            return False, None
    return True, tree


def _json_problem(output, fields: dict) -> str | None:
    try:
        tree = _json(output) if isinstance(output, str) else output
        for name, expected in fields.items():
            present, found = _at(tree, name)
            if not present or not _same(expected, found):
                return f"json_equals: il campo {clip(name, 60)} {'è diverso' if present else 'manca'}"
    except (ValueError, RecursionError):
        return "json_equals: l'uscita non è JSON"
    return None


def problem(output, checks: dict) -> str | None:
    """Il primo controllo non superato, `None` se passano tutti. Nel dubbio fallisce: `contains_all` distingue le
    maiuscole, `contains_none` no."""
    text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)
    if not text.strip():
        return "uscita vuota"
    plain = _plain(text)
    if "equals" in checks and plain != _plain(checks["equals"]):
        return "equals: testo diverso da quello atteso"
    missing = [i for i, item in enumerate(checks.get("contains_all", []), 1) if _plain(item) not in plain]
    if missing:
        return f"contains_all: manca il testo {missing[0]} della lista ({len(missing)} in tutto)"
    if "contains_none" in checks:
        folded = _folded(text)
        for i, item in enumerate(checks["contains_none"], 1):
            if _folded(item) in folded:
                return f"contains_none: c'è il testo {i} della lista"
    if "json_equals" in checks and (found := _json_problem(output, checks["json_equals"])):
        return found
    if len(text) > checks.get("max_chars", len(text)):
        return f"max_chars: {len(text)} caratteri"
    return None


# ---------------------------------------------------------------- prova

def _money(value: Decimal) -> float:
    return float(round(value, 6))


def written(value) -> str:
    """Un importo in un messaggio: mai `1e-05`."""
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _allowed(entry: _Entry, data: _Set, run: _Run, started: float, seconds: float) -> Detail | None:
    """Il motivo per cui la prossima chiamata non parte. Si tiene da parte il costo massimo di una richiesta."""
    if entry.max_run_cost is not None and run.total + data.limit > entry.max_run_cost:
        return Detail("RUN_COST_REACHED", "warning",
                      f"Spesi {written(run.total)} {entry.currency}: un'altra richiesta (fino a {written(data.limit)}) può superare "
                      f"ai.max_run_cost ({written(entry.max_run_cost)}). Prova interrotta dopo {run.done} chiamate")
    if time.perf_counter() - started >= seconds:
        return Detail("RUN_INCOMPLETE", "warning", f"Tempo massimo di {seconds:g} secondi raggiunto dopo {run.done} chiamate")
    return None


def _judge(case: _Case, output, run: _Run) -> None:
    text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)
    run.outputs.add(sha256(" ".join(text.split()).encode("utf-8", "surrogatepass")).digest())
    found = problem(output, case.checks)
    if found is None:
        case.passed += 1
        return
    case.failed += 1
    if not case.reason:
        case.reason, case.excerpt = found, _excerpt(text)


def _reserve(entry: _Entry, data: _Set, spending: aispend.Spending, case: _Case, done: int) -> str | Detail:
    """La riga di inizio nel registro, o perché la chiamata non parte."""
    try:
        call = spending.open(entry.name, case.id, entry.model, data.limit, entry.max_total_cost)
    except AvtError as exc:
        return Detail(exc.code, "warning", exc.message)
    return call or Detail("TOTAL_COST_REACHED", "warning", f"Un'altra richiesta (fino a {written(data.limit)} {entry.currency}) può "
                          f"superare ai.max_total_cost ({written(entry.max_total_cost)}), contando le esecuzioni precedenti e quelle "
                          f"in corso. Prova interrotta dopo {done} chiamate. Il tetto lo cambia solo l'utente")


def _one(root: Path, entry: _Entry, data: _Set, command: list[str], case: _Case, run: _Run, spending: aispend.Spending) -> None:
    """Una chiamata, dalla riga di inizio a quella di fine. Se la prova deve fermarsi, lo scrive in `run.stop`."""
    call = _reserve(entry, data, spending, case, run.done)
    if isinstance(call, Detail):
        run.stop = call
        return
    run.done += 1
    output, broken = None, None
    try:
        output, cost = _call(root, entry, command, case)
    except _Broken as exc:
        cost, broken = exc.known, exc.detail
    spent = cost or Decimal(0)
    run.total += spent
    run.highest = max(run.highest, spent)
    if broken is None or spent > data.limit:  # altrimenti resta aperta, e vale il costo massimo
        try:
            spending.close(call, spent)
        except AvtError as exc:
            run.stop = Detail(exc.code, "warning", exc.message)
    if broken is not None:
        run.measured, run.stop = False, broken
        return
    if cost is not None:
        run.model_calls += 1
        case.model_calls += 1
    _judge(case, output, run)
    if spent > data.limit:
        run.over_limit = True
        run.stop = Detail("COST_LIMIT_EXCEEDED", "error", f"caso {case.id}: la richiesta costa {written(spent)} "
                          f"{entry.currency}, il limite è {written(data.limit)}. La prova si ferma qui: l'esito è deciso e "
                          "le chiamate rimaste costerebbero più del previsto", clip(entry.set_file))


def _perform(root: Path, entry: _Entry, data: _Set, command: list[str], spending: aispend.Spending) -> _Run:
    run, started, seconds = _Run(), time.perf_counter(), timeout_from_env(os.environ, TOTAL_TIMEOUT_S)
    for case in data.cases:
        for _ in range(entry.repeat):
            run.stop = _allowed(entry, data, run, started, seconds)
            if run.stop is None:
                _one(root, entry, data, command, case, run, spending)
            if run.stop:
                return run
        print(f"{case.id}: {case.passed}/{entry.repeat}; {run.done} chiamate, {written(run.total)} {entry.currency}",
              file=sys.stderr, flush=True)
    return run


def _fits(entry: _Entry, data: _Set, planned: int, accumulated: Decimal) -> list[Detail]:
    """Senza chiamate: il caso peggiore sta in ciò che resta?"""
    worst, out = data.limit * planned, []
    for code, key, left in (("TOTAL_COST_REACHED", "max_total_cost", entry.max_total_cost - accumulated),
                            ("RUN_COST_REACHED", "max_run_cost", entry.max_run_cost)):
        if left is not None and worst > left:
            out.append(Detail(code, "warning", f"Nel caso peggiore la prova costa {written(worst)} {entry.currency} e ne restano "
                              f"{written(max(left, Decimal(0)))} di ai.{key}: può fermarsi prima della fine"))
    return out


def _doubts(entry: _Entry) -> list[Detail]:
    """Prezzi che possono non essere quelli veri: la spesa mostrata vale quanto loro."""
    age = (clock.now().date() - datetime.date.fromisoformat(entry.prices_date)).days
    why = [f"li hai letti {age} giorni fa"] if age > MAX_PRICE_AGE_DAYS else []
    why += ["uno è zero"] if not entry.price_in or not entry.price_out else []
    return [Detail("PRICES_UNVERIFIED", "warning", f"ai.prices: {' e '.join(why)}. Ricontrollali sulla pagina del fornitore: il tetto "
                   "di spesa si calcola con questi")] if why else []


def _group_results(entry: _Entry, data: _Set, details: CappedDetails) -> dict:
    """Un gruppo passa se la quota è raggiunta dai soli casi completi, ed è perso se non lo è più nemmeno se tutti
    i casi mancanti passassero."""
    out = {}
    for name, threshold in data.groups.items():
        cases = [c for c in data.cases if c.group == name]
        passed = sum(c.passed == entry.repeat for c in cases)
        possible = sum(not c.failed for c in cases)
        needed = threshold * len(cases) - 1e-9
        status = "pass" if passed >= needed else "fail" if possible < needed else "not_run"
        out[name] = {"cases": len(cases), "passed": passed, "rate": round(passed / len(cases), 4),
                     "threshold": threshold, "status": status}
        if status == "fail":
            details.add(Detail("EVAL_BELOW_THRESHOLD", "error",
                               f"{name}: passano {passed} casi su {len(cases)}, la soglia è {threshold:g}", clip(entry.set_file)))
    return out


def _cost(root: Path, entry: _Entry, data: _Set, run: _Run, complete: bool, spending: aispend.Spending) -> dict:
    try:
        accumulated = spending.total()
    except AvtError:  # rovinato durante la prova: lo dice già il motivo per cui si è fermata
        accumulated = None
    status = "fail" if run.over_limit else "pass" if complete and run.measured and run.model_calls else "not_run"
    out = {"status": status, "currency": entry.currency, "total": _money(run.total), "max_per_request": _money(run.highest),
           "limit_per_request": _money(data.limit), "max_run_cost": None if entry.max_run_cost is None else _money(entry.max_run_cost),
           "max_total_cost": _money(entry.max_total_cost), "accumulated": None if accumulated is None else _money(accumulated),
           "remaining": None if accumulated is None else _money(max(entry.max_total_cost - accumulated, Decimal(0))),
           "log": spending.shown(root), "worst_case": _money(data.limit * len(data.cases) * entry.repeat), "model": clip(entry.model),
           "prices_date": entry.prices_date, "unknown_calls": int(not run.measured)}
    if run.model_calls:
        out["mean_per_request"] = _money(run.total / run.model_calls)
    return out


def evaluate(root: Path, name: str, *, dry_run: bool = False) -> tuple[str, dict, list[Detail]]:
    """(stato, risultato, rilievi) di `ai.evals.<name>`. Con `dry_run` fa tutti i controlli e nessuna chiamata."""
    entry = _load_entry(root, name)
    data = _load_set(root, entry)
    if isinstance(data, list):
        return "fail", {}, [Detail("PII_FOUND", "error", "Dato personale nel set dei casi (valore non mostrato): nessuna "
                                   "chiamata è partita. Usa dati inventati", f"{clip(entry.set_file)}: {place}") for place in data]
    command = _program(root, entry.command)
    planned = len(data.cases) * entry.repeat
    spending = aispend.Spending(root, entry.currency)
    accumulated = spending.total()  # un registro illeggibile ferma tutto prima della prima chiamata
    details = CappedDetails()
    if dry_run:
        run = _Run(stop=Detail("RUN_INCOMPLETE", "info", "Solo controlli: nessuna chiamata"))
        details.extend(_fits(entry, data, planned, accumulated))
    else:
        run = _perform(root, entry, data, command, spending)
    if run.stop:
        details.add(run.stop)
    details.extend([*_doubts(entry), *data.doubts])
    groups = _group_results(entry, data, details)
    complete = run.stop is None
    if complete and len(run.outputs) == 1:
        details.add(Detail("OUTPUT_CONSTANT", "error", "Tutti i casi danno la stessa risposta: il comando ignora l'ingresso, o il "
                           "set non distingue una risposta giusta da una fissa", clip(entry.set_file)))
    silent = [name for name in groups if not any(c.model_calls for c in data.cases if c.group == name)] if complete else []
    if silent:
        details.add(Detail("MODEL_NOT_CALLED", "warning", "Il modello non è mai stato chiamato" + (
            f" nei gruppi {', '.join(silent[:5])}: lì si vede solo il codice intorno" if run.model_calls else
            ": non c'è nulla da valutare")))
    unstable = [c.id for c in data.cases if c.passed and c.failed]
    if unstable:
        details.add(Detail("EVAL_UNSTABLE", "warning", f"{len(unstable)} casi cambiano esito ripetendoli e contano come non "
                           f"superati: {', '.join(unstable[:10])}"))
    failed = [c for c in data.cases if c.failed]
    extra = {"set": name, "set_sha256": data.sha, "set_version": data.version,
             "calls": {"done": run.done, "planned": planned, "model": run.model_calls}, "groups": groups,
             "unstable": unstable, "cost": _cost(root, entry, data, run, complete, spending),
             "failed_cases": [{"id": c.id, "group": c.group, "passed": f"{c.passed}/{entry.repeat}", "check": c.reason,
                               "output_start": c.excerpt} for c in failed[:MAX_FAILED_SHOWN]],
             "failed_total": len(failed)}
    broken = run.stop is not None and run.stop.severity == "error"
    proven = run.over_limit or any(g["status"] == "fail" for g in groups.values()) or (complete and len(run.outputs) == 1)
    status = "fail" if proven else "error" if broken else "pass" if complete and run.model_calls else "not_run"
    return status, extra, details.result()
