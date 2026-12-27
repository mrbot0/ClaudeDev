"""Confronto tra un canary e la versione precedente (piano 2D, P4).

Due file JSON, uno per versione, misurati nelle stesse finestre di tempo:

    {"version": "1.4.0", "latency_unit": "ms",
     "windows": [{"start": "...", "end": "...", "requests": 5000, "errors": 3, "latency_p95": 180}]}

La versione del canary è quella del rilascio in produzione non concluso nel registro, le finestre
stanno tra il suo avvio e adesso. Ogni finestra deve stare entro le soglie.
Una soglia superata è `fail` anche se altre finestre non hanno dati; senza superamenti,
un dato mancante o non confrontabile è `not_run`, mai "prosegui"."""

import json
import math
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path

from avt import clock, config, inputs, releases
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_WINDOWS = 1000
MIN_REQUESTS = 100
MIN_WINDOW_S = 60
MAX_BASELINE_ERRORS = 5  # per cento: oltre, la versione vecchia è già guasta e non è un termine di paragone
MAX_COUNT = 10 ** 15
_TO_MS = {"ms": 1, "s": 1000}
# massimo di 00 §12.2: oltre, la soglia non protegge
_LIMITS = {"deploy.max_error_rate_increase": 2.0, "deploy.max_latency_increase": 0.5}


class Unusable(Exception):
    """Misure che non si possono confrontare: codice e motivo."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass
class Window:
    start: datetime
    end: datetime
    requests: int
    errors: int
    p95_ms: Fraction | None  # None se la finestra non ha richieste


def _bad(label: str, why: str) -> Unusable:
    return Unusable("METRICS_INVALID", f"{label}: {why}")


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_COUNT


def _window(item, label: str, factor: int) -> Window:
    if not isinstance(item, dict):
        raise _bad(label, "non è una mappa")
    try:
        start, end = clock.parse_iso(item.get("start")), clock.parse_iso(item.get("end"))
    except AvtError:
        raise _bad(label, "start e end devono essere date ISO 8601 con il fuso") from None
    if end <= start:
        raise _bad(label, "end non segue start")
    requests, errors, p95 = item.get("requests"), item.get("errors"), item.get("latency_p95")
    if not _count(requests) or not _count(errors) or errors > requests:
        raise _bad(label, "requests ed errors devono essere interi, con errors non oltre requests")
    if requests == 0:
        return Window(start, end, 0, 0, None)
    if (not isinstance(p95, (int, float)) or isinstance(p95, bool) or not math.isfinite(p95)
            or not 0 < p95 <= MAX_COUNT):
        raise _bad(label, "latency_p95 deve essere un numero maggiore di zero")
    return Window(start, end, requests, errors, Fraction(p95) * factor)


def _unique(pairs: list[tuple]) -> dict:
    """Una chiave ripetuta: gli altri programmi potrebbero leggere l'altro valore."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError
    return dict(pairs)


def _read(root: Path, arg: str, label: str) -> tuple[str, list[Window]]:
    _, text = inputs.read_text(root, arg, label=label, missing_code="INPUT_NOT_FOUND")
    try:
        data = json.loads(text, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise _bad(label, "JSON non valido o con chiavi ripetute") from None
    if not isinstance(data, dict):
        raise _bad(label, "serve una mappa")
    try:
        version = releases.check_version(data.get("version"))
    except AvtError:
        raise _bad(label, "manca `version`") from None
    unit = data.get("latency_unit")
    if not isinstance(unit, str) or unit not in _TO_MS:
        raise _bad(label, "latency_unit non dichiarata: serve ms o s")
    raw = data.get("windows")
    if not isinstance(raw, list) or len(raw) > MAX_WINDOWS:
        raise _bad(label, f"serve `windows`, una lista di al massimo {MAX_WINDOWS} finestre")
    if not raw:
        raise Unusable("NOT_ENOUGH_DATA", f"{label}: nessuna finestra")
    windows = [_window(item, f"{label}, finestra {i}", _TO_MS[unit]) for i, item in enumerate(raw, 1)]
    if any(b.start < a.end for a, b in zip(windows, windows[1:])):
        raise _bad(label, "finestre sovrapposte o non in ordine di tempo")
    return version, windows


def _threshold(params: dict, name: str) -> Fraction:
    value = params.get(name)
    if (not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value)
            or not 0 < value <= _LIMITS[name]):
        raise AvtError("PARAMETER_INVALID", f"{name}: serve un numero maggiore di 0 e non oltre "
                                            f"{_LIMITS[name]:g}, non {clip(value)}")
    return Fraction(str(value))


def _matches(root: Path, env: str | None, old_version: str, new_version: str,
             windows: list[Window]) -> list[Detail]:
    """Le misure sono di questo rilascio: versioni, periodo e durata delle finestre. Restituisce un avviso
    se il registro non sa quale versione c'era prima, come al primo rilascio registrato di un progetto."""
    release, before = releases.in_production(root, env)
    if release is None:
        raise Unusable("RELEASE_NOT_OPEN", "il registro non dice quale rilascio in produzione è in corso: "
                       "serve release-record.py start, e --env se ce n'è più di uno")
    if new_version != release["version"]:
        raise Unusable("WINDOWS_NOT_COMPARABLE", f"--canary è della versione {new_version}, il rilascio in corso "
                       f"è di {release['version']}" + (": i due file sono scambiati"
                                                       if old_version == release["version"] else ""))
    if old_version == new_version:
        raise Unusable("WINDOWS_NOT_COMPARABLE", f"i due file sono della stessa versione {new_version}")
    if before not in (None, old_version):
        raise Unusable("WINDOWS_NOT_COMPARABLE", f"--baseline è della versione {old_version}, prima in "
                       f"produzione c'era {before}")
    gone = next((r["result"] for r in reversed(releases.production_releases(root) or [])
                 if (r["env"], r["version"]) == (release["env"], old_version)), None)
    if before is None and gone:
        raise Unusable("WINDOWS_NOT_COMPARABLE", f"--baseline è della versione {old_version}, che il registro dà "
                       f"come `{gone}`: non è quella in produzione")
    if windows[0].start < clock.parse_iso(release["at"]):
        raise Unusable("WINDOWS_NOT_COMPARABLE", f"la prima finestra comincia prima del rilascio ({release['at']})")
    if windows[-1].end > clock.now():
        raise Unusable("WINDOWS_NOT_COMPARABLE", "l'ultima finestra finisce nel futuro")
    if any((w.end - w.start).total_seconds() < MIN_WINDOW_S for w in windows):
        raise Unusable("WINDOWS_NOT_COMPARABLE", f"una finestra dura meno di {MIN_WINDOW_S} secondi")
    return [] if before else [Detail("BASELINE_NOT_VERIFIED", "warning", "versione di base non verificata: il registro "
                                     f"non sa che cosa c'era in produzione, controlla che fosse {old_version}")]


def analyse(root: Path, baseline: str, canary: str,
            env: str | None = None) -> tuple[str, list[Detail], dict]:
    root = Path(root)
    params = config.load_parameters(root, config.active_profile(root))
    max_errors = _threshold(params, "deploy.max_error_rate_increase")  # punti percentuali
    max_latency = _threshold(params, "deploy.max_latency_increase")  # frazione
    # con meno richieste un solo errore basterebbe a superare la soglia
    needed = max(MIN_REQUESTS, math.ceil(100 / max_errors))
    extra: dict = {"min_requests": needed, "max_error_rate_increase": float(max_errors),
                   "max_latency_increase": float(max_latency)}
    try:
        old_version, old = _read(root, baseline, "--baseline")
        new_version, new = _read(root, canary, "--canary")
        if [(w.start, w.end) for w in old] != [(w.start, w.end) for w in new]:
            raise Unusable("WINDOWS_NOT_COMPARABLE", "le finestre dei due file non coprono gli stessi "
                                                     "periodi: misura le due versioni nello stesso tempo")
        notes = _matches(root, env, old_version, new_version, new)
    except Unusable as exc:
        return "not_run", [Detail(exc.code, "warning", exc.message)], extra
    extra.update(baseline_version=old_version, canary_version=new_version, windows=len(new),
                 measured_until=clock.iso(new[-1].end))
    details, exceeded, gaps = CappedDetails(), False, False
    for note in notes:
        details.add(note)
    for i, (a, b) in enumerate(zip(old, new), 1):
        where = f"finestra {i}"
        few = [f"{name} {w.requests}" for name, w in (("precedente", a), ("canary", b)) if w.requests < needed]
        if few:
            gaps = True
            details.add(Detail("NOT_ENOUGH_DATA", "warning", f"servono almeno {needed} richieste per "
                               f"versione ({', '.join(few)})", where))
            continue
        if 100 * Fraction(a.errors, a.requests) > MAX_BASELINE_ERRORS:
            gaps = True
            details.add(Detail("BASELINE_UNHEALTHY", "warning", "la versione precedente ha più del "
                               f"{MAX_BASELINE_ERRORS}% di errori: restare sotto non dice che il canary va bene",
                               where))
        rise = 100 * (Fraction(b.errors, b.requests) - Fraction(a.errors, a.requests))
        if rise > max_errors:
            exceeded = True
            details.add(Detail("ERROR_RATE_EXCEEDED", "error", f"errori +{float(rise):.3f} punti "
                               f"percentuali (massimo {float(max_errors):g})", where))
        growth = b.p95_ms / a.p95_ms - 1
        if growth > max_latency:
            exceeded = True
            details.add(Detail("LATENCY_EXCEEDED", "error", f"latenza p95 +{float(100 * growth):.2f}% "
                               f"(massimo {float(100 * max_latency):g}%)", where))
    return "fail" if exceeded else "not_run" if gaps else "pass", details.result(), extra
