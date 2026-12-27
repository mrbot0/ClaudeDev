"""Core Web Vitals da misure già prese (S14 del piano 2F): qui non si apre nessuna pagina.

Fonti: rapporti JSON di Lighthouse, e un file con le misure lette da una traccia o dai dati reali degli
utenti. Un dato reale (`field`) è già il 75° percentile di molte visite: ne basta uno, e per la sua metrica decide
lui. Senza, decide il laboratorio: mediana di almeno `MIN_MEASURES` misure diverse, ogni fonte a parte, perché LCP
simulato e LCP osservato non sono lo stesso numero, e conta la fonte peggiore.

INP nasce da un'interazione: una pagina solo caricata non ce l'ha. Se manca non è un `pass`."""
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from avt import clock, inputs, options
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

MIN_MEASURES = 3
MAX_ROWS = 2000
MAX_PAGES_SHOWN = 200
# https://web.dev/articles/defining-core-web-vitals-thresholds (aggiornata il 2025-05-07, letta il 2026-12-27)
METRICS = {"lcp_ms": ("LCP", 2500, 4000, " ms"), "inp_ms": ("INP", 200, 500, " ms"), "cls": ("CLS", 0.1, 0.25, "")}
DEVICES = ("mobile", "desktop")
LAB, FIELD = ("trace", "lighthouse"), "field"
_AUDITS = {"lcp_ms": "largest-contentful-paint", "inp_ms": "interaction-to-next-paint",
           "cls": "cumulative-layout-shift"}
# sotto, il valore è quasi certamente in secondi. La durata di un evento ha passi di 8 ms nell'API del browser
# (https://www.w3.org/TR/event-timing/, bozza del 2026-12-25, letta il 2026-12-27), ma una traccia non arrotonda:
# su una pagina minima si è misurato 7,931
_SMALLEST_MS = {"lcp_ms": 20, "inp_ms": 4}
_KEYS = {"page", "device", "source", "at", "percentile", *METRICS}


def _invalid(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", message, status="fail")


def _shown(url: str) -> str:
    return clip(redact(url))


def _page(value, where: str) -> str:
    """L'indirizzo senza frammento. `ValueError` di `urlsplit` compreso, tutto è `INPUT_INVALID`."""
    try:
        parts = urlsplit(value) if isinstance(value, str) and value.isprintable() else None
        if parts and parts.scheme in ("http", "https") and parts.hostname:
            return parts._replace(path=parts.path or "/", fragment="").geturl()
    except ValueError:
        pass
    raise _invalid(f"{where}: `page` deve essere l'indirizzo completo, con http o https")


def _number(name: str, value, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise _invalid(f"{where}: {name} deve essere un numero non negativo")
    if value == 0 and name in _SMALLEST_MS:
        raise _invalid(f"{where}: {name} vale 0: zero non è una misura, togli la chiave se "
                       + ("nessuno ha interagito" if name == "inp_ms" else "non è stato misurato"))
    if value < _SMALLEST_MS.get(name, 0):
        raise _invalid(f"{where}: {name} vale {value:g}: sembrano secondi, servono millisecondi")
    return value


def _moment(value, where: str) -> str:
    try:
        when = clock.parse_iso(value.isoformat() if isinstance(value, datetime) else value)
        return when.astimezone(timezone.utc).isoformat()
    except (AvtError, OverflowError):
        raise _invalid(f"{where}: `at` deve dire quando è stata presa la misura, con il fuso "
                       "(2026-12-27T10:00:00+01:00)") from None


class _Rows:
    """Le misure, per pagina e dispositivo. La stessa ora è la stessa misura: una metrica ripetuta conta una volta."""

    def __init__(self):
        self.values: dict[tuple[str, str], dict[str, dict[str, list[float]]]] = {}
        self.seen: dict[tuple, float] = {}

    def add(self, page: str, device: str, source: str, at: str | None, values: dict, where: str) -> None:
        group = self.values.setdefault((page, device), {name: {} for name in METRICS})
        for name, value in values.items():
            key = (page, device, source, at, name)
            if at is not None and key in self.seen:
                if self.seen[key] != value:
                    raise _invalid(f"{where}: {name} vale {value:g}, ma per la stessa pagina e la stessa ora c'è già "
                                   f"{self.seen[key]:g}: `at` è l'ora di ogni misura, non del file")
                continue
            self.seen[key] = value
            group[name].setdefault(source, []).append(value)


def _read_measures(root: Path, arg: str, rows: _Rows) -> None:
    text = inputs.read_text(root, arg, label="--measures", missing_code="INPUT_NOT_FOUND")[1]
    data = options.parse_yaml_map(text, "--measures")
    entries = data.get("measures")
    if set(data) != {"measures"} or not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ROWS:
        raise _invalid(f"--measures: serve solo `measures`, un elenco da 1 a {MAX_ROWS} voci")
    for number, entry in enumerate(entries, 1):
        where = f"--measures, voce {number}"
        if not isinstance(entry, dict) or not set(entry) <= _KEYS:
            raise _invalid(f"{where}: ammessi solo {', '.join(sorted(_KEYS))}")
        source = entry.get("source")
        if entry.get("device") not in DEVICES or source not in (*LAB, FIELD):
            raise _invalid(f"{where}: `device` è mobile o desktop, `source` è trace, lighthouse o field")
        if source == FIELD and entry.get("percentile") != 75:
            raise _invalid(f"{where}: un dato reale vale solo come 75° percentile: serve `percentile: 75`")
        if source != FIELD and "percentile" in entry:
            raise _invalid(f"{where}: `percentile` vale solo per `source: field`")
        values = {name: _number(name, entry[name], where) for name in METRICS if entry.get(name) is not None}
        if not values:
            raise _invalid(f"{where}: nessuna metrica tra {', '.join(METRICS)}")
        rows.add(_page(entry.get("page"), where), entry["device"], source,
                 None if source == FIELD else _moment(entry.get("at"), where), values, where)


def _constant(_name):
    raise ValueError("NaN")


def _read_report(root: Path, arg: str, rows: _Rows, details: CappedDetails) -> None:
    """Un rapporto JSON di Lighthouse."""
    text = inputs.read_text(root, arg, label="--lighthouse", missing_code="INPUT_NOT_FOUND")[1]
    where = f"--lighthouse {clip(arg)}"
    try:
        data = json.loads(text, parse_constant=_constant)
    except (ValueError, RecursionError):
        raise _invalid(f"{where}: non è JSON") from None
    audits = data.get("audits") if isinstance(data, dict) else None
    if not isinstance(audits, dict) or "lighthouseVersion" not in data:
        raise _invalid(f"{where}: non è un rapporto di Lighthouse")
    settings, error = data.get("configSettings"), data.get("runtimeError")
    device = settings.get("formFactor") if isinstance(settings, dict) else None
    if device not in DEVICES:
        raise _invalid(f"{where}: manca `configSettings.formFactor`, non si sa per quale dispositivo")
    page = _page(data.get("finalDisplayedUrl") or data.get("finalUrl"), where)
    at = _moment(data.get("fetchTime"), where)
    if isinstance(error, dict) and error.get("code") != "NO_ERROR":
        code = str(error.get("code"))
        details.add(Detail("CWV_NOT_MEASURED", "warning", "Lighthouse non è riuscito a misurare la pagina"
                           + (f" ({code})" if re.fullmatch(r"[A-Z_]{1,60}", code) else ""), clip(arg)))
        return
    values = {}
    for name, audit in _AUDITS.items():
        found = audits.get(audit)
        value = found.get("numericValue") if isinstance(found, dict) else None
        if value is not None and found.get("scoreDisplayMode") == "numeric":  # con `error` il valore non vale
            values[name] = _number(name, value, where)
    if not values:
        details.add(Detail("CWV_NOT_MEASURED", "warning", "Il rapporto non contiene le prestazioni: quello del server "
                           "MCP Chrome DevTools le esclude, si misurano con performance_start_trace", clip(arg)))
        return
    rows.add(page, device, "lighthouse", at, values, where)


def _judge(where: str, name: str, sources: dict[str, list[float]], details: CappedDetails) -> dict | None:
    """Il dato reale se c'è, se no il valore peggiore tra le fonti di laboratorio con abbastanza misure."""
    label, good, poor, unit = METRICS[name]
    enough = {source: median(found) for source, found in sources.items()
              if source in LAB and len(found) >= MIN_MEASURES}
    if FIELD in sources:
        slow = max(enough.values(), default=0)
        enough = {FIELD: max(sources[FIELD])}
        if slow > good >= enough[FIELD]:
            details.add(Detail("CWV_POOR", "warning", f"{label} {slow:g}{unit} in laboratorio, oltre la soglia di "
                               f"{good:g}{unit}; decide il dato reale, che è buono ma guarda indietro: controlla "
                               "che la pagina non sia peggiorata adesso", where))
    if not enough:
        if sources:
            most = max(map(len, sources.values()))
            details.add(Detail("NOT_ENOUGH_DATA", "warning", f"{label}: {most} misure diverse della stessa fonte, ne "
                               f"servono almeno {MIN_MEASURES}", where))
        else:
            hint = {"inp_ms": "nasce da un'interazione, il solo caricamento non lo misura",
                    "lcp_ms": "serve una traccia; `lighthouse_audit` del server MCP Chrome DevTools esclude le "
                              "prestazioni"}.get(name, "nessuna misura")
            details.add(Detail("CWV_NOT_MEASURED", "warning", f"{label} non misurato: {hint}", where))
        return None
    source = max(enough, key=enough.get)
    value = enough[source]
    if value > good:
        grade = "scarso" if value > poor else "da migliorare"
        details.add(Detail("CWV_POOR", "error", f"{label} {value:g}{unit} ({source}): {grade}, la soglia è "
                           f"{good:g}{unit}", where))
    return {"value": value, "source": source, "measures": len(sources[source])}


def check(root: Path, measures: str | None, reports: list[str], pages: list[str] | None = None
          ) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi). `pages`: le pagine critiche, che devono avere tutte le loro misure."""
    if measures is None and not reports:
        raise AvtError("ARGS_INVALID", "serve --measures o --lighthouse")
    rows, details, shown = _Rows(), CappedDetails(), []
    if measures is not None:
        _read_measures(root, measures, rows)
    for arg in reports:
        _read_report(root, arg, rows, details)
    for wanted in pages or []:
        # anche solo il percorso: `/carrello`
        full = _page(wanted, "--page") if wanted.lower().startswith(("http://", "https://")) else wanted
        found = {device for page, device in rows.values if full in (page, page[page.index("/", 8):])}
        if not found:
            details.add(Detail("CWV_NOT_MEASURED", "warning", "Pagina critica senza misure, o che rimanda a un'altra",
                               _shown(wanted)))
        elif missing := [device for device in DEVICES if device not in found]:
            details.add(Detail("CWV_NOT_MEASURED", "warning", f"Pagina critica senza misure {missing[0]}: le soglie "
                               "valgono per ognuno dei due dispositivi", _shown(wanted)))
    for (page, device), metrics in sorted(rows.values.items()):
        where = f"{_shown(page)} {device}"
        judged = {name: _judge(where, name, sources, details) for name, sources in metrics.items()}
        shown.append({"page": _shown(page), "device": device, **judged})
    found = details.result()
    status = ("fail" if details.error_total else
              "not_run" if not shown or any(d.code != "CWV_POOR" for d in found) else "pass")
    kinds = {"field" if judged["source"] == FIELD else "lab" for page in shown for judged in map(page.get, METRICS)
             if judged}
    return status, {"pages": shown[:MAX_PAGES_SHOWN], "pages_total": len(shown),
                    "data": "mixed" if len(kinds) > 1 else "".join(kinds) or None}, found
