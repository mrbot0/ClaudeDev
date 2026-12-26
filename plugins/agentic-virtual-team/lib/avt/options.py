"""Confronto pesato delle alternative di architettura (H12) e lettura sicura dei file YAML."""
import math
from pathlib import Path

import yaml

from .errors import AvtError
from .requirements import MAX_INPUT_BYTES
from .result import Detail
from .text import clip

MAX_NODES = 200_000
WEIGHT_TOLERANCE = 0.001
_CONTAINERS = (dict, list, tuple)


class TooManyNodes(yaml.YAMLError):
    """Le chiavi di fusione (`<<`) copiano piu di `MAX_NODES` coppie."""


class _Loader(yaml.SafeLoader):
    """`SafeLoader` con un tetto alle coppie delle mappe: `<<` copia quelle della mappa riferita,
    e una cascata di alias le moltiplica prima che `count_nodes` possa contarle."""

    def __init__(self, stream):
        super().__init__(stream)
        self._pairs = 0

    def flatten_mapping(self, node):
        super().flatten_mapping(node)
        self._pairs += len(node.value)
        if self._pairs > MAX_NODES:
            raise TooManyNodes(f"oltre {MAX_NODES} coppie nelle mappe")


# errori di `parse` su un testo non valido: PyYAML lascia uscire anche quelli di un valore che non
# corrisponde al suo tag (`!!int ""`, `!!bool x`, `!!timestamp x`) o e fuori scala (OverflowError)
PARSE_ERRORS = (yaml.YAMLError, RecursionError, ValueError, LookupError, AttributeError, TypeError,
                ArithmeticError)


def parse(data: str | bytes):
    """Il valore YAML (o JSON) di `data`, senza controllarne la forma: solleva `PARSE_ERRORS`. I
    byte si decodificano dal BOM (UTF-8 o UTF-16; UTF-8 se manca)."""
    return yaml.load(data, Loader=_Loader)  # sottoclasse di SafeLoader


def _children(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield value
    else:
        yield from node


def count_nodes(data, limit: int) -> int:
    """Dimensione della struttura letta, calcolata senza espanderla.

    Ogni contenitore e visitato una sola volta (identificato da `id()`), la visita e iterativa e un
    oggetto condiviso (alias YAML) vale tante volte la sua dimensione quante sono le volte che e
    riferito: una cascata di alias supera il tetto senza costruire l'albero esponenziale. Un
    riferimento circolare conta come un nodo. Il calcolo si ferma appena il totale supera `limit`.
    """
    if not isinstance(data, _CONTAINERS):
        return 1
    memo: dict[int, int] = {}
    active = {id(data)}
    stack = [[id(data), _children(data), 1]]
    while stack:
        frame = stack[-1]
        try:
            child = next(frame[1])
        except StopIteration:
            stack.pop()
            active.discard(frame[0])
            memo[frame[0]] = frame[2]
            if not stack:
                return frame[2]
            stack[-1][2] += frame[2]
            if stack[-1][2] > limit:
                return stack[-1][2]
            continue
        if isinstance(child, _CONTAINERS):
            cid = id(child)
            if cid in memo:
                frame[2] += memo[cid]
            elif cid in active:
                frame[2] += 1
            else:
                active.add(cid)
                stack.append([cid, _children(child), 1])
                continue
        else:
            frame[2] += 1
        if frame[2] > limit:
            return frame[2]
    return 1  # pragma: no cover


def load_yaml(root: Path, arg: str) -> dict:
    """Legge un file YAML la cui radice e una mappa; errori attesi come `AvtError` di stato `fail`."""
    path = Path(arg)
    if not path.is_absolute():
        path = Path(root) / path
    try:
        if not path.is_file():
            raise AvtError("INPUT_NOT_FOUND", f"File non trovato: {arg}", status="fail")
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"{arg} supera {MAX_INPUT_BYTES} byte: non viene letto", status="fail")
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AvtError("INPUT_INVALID", f"File illeggibile: {arg} ({exc})", status="fail") from exc
    return parse_yaml_map(text, arg)


def parse_yaml_map(text: str, label: str) -> dict:
    """Il testo YAML di `label` come mappa, con gli stessi controlli di `load_yaml`."""
    try:
        data = parse(text)
    except TooManyNodes as exc:
        raise AvtError("INPUT_TOO_LARGE",
                       f"{label}: {exc} (alias a cascata?): non viene elaborato",
                       status="fail") from exc
    except PARSE_ERRORS as exc:
        raise AvtError("INPUT_INVALID", f"YAML non valido in {label}: {exc}", status="fail") from exc
    if not isinstance(data, dict):
        raise AvtError("INPUT_INVALID", f"{label}: la radice deve essere una mappa", status="fail")
    if count_nodes(data, MAX_NODES) > MAX_NODES:
        raise AvtError("INPUT_TOO_LARGE",
                       f"{label} supera {MAX_NODES} nodi (alias a cascata?): non viene elaborato",
                       status="fail")
    return data


def _invalid(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", message, status="fail")


MAX_WEIGHT = 1e300


def _is_number(value) -> bool:
    """Numero finito e convertibile in float: un intero enorme non arriva mai a `math.isfinite`
    (che darebbe OverflowError)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return -MAX_WEIGHT <= value <= MAX_WEIGHT
    return isinstance(value, float) and math.isfinite(value)


def _rating_value(value):
    """Intero tra 1 e 5 (un float con valore intero e ammesso); `None` se non valido."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 5 else None
    if not isinstance(value, float) or not math.isfinite(value):
        return None
    if value != int(value) or not 1 <= value <= 5:
        return None
    return int(value)


def _key(value) -> str:
    """Chiave di un criterio: il testo intero (serve al confronto); si taglia solo in uscita."""
    return value if isinstance(value, str) else clip(value)


def score(options: dict, weights: dict) -> tuple[dict, list[Detail]]:
    """H12: punteggio pesato. Ritorna `({"scores", "best"}, dettagli)`; con errori `scores == []`."""
    items = options.get("options") if isinstance(options, dict) else None
    if not isinstance(items, list) or not items:
        raise _invalid("'options' deve essere una lista non vuota di alternative")
    wmap = weights.get("weights") if isinstance(weights, dict) else None
    if not isinstance(wmap, dict):
        raise _invalid("'weights' deve essere una mappa criterio -> peso")
    seen_ids: set = set()
    parsed = []
    for item in items:
        if (not isinstance(item, dict) or item.get("id") in (None, "")
                or isinstance(item.get("id"), (dict, list))):
            raise _invalid("ogni alternativa deve essere una mappa con 'id'")
        full = item["id"] if isinstance(item["id"], str) else clip(item["id"])
        oid = clip(full)  # il testo del documento entra nell'uscita tagliato
        if full in seen_ids:
            raise _invalid(f"id di alternativa duplicato: {oid}")
        seen_ids.add(full)
        ratings = item.get("ratings")
        if not isinstance(ratings, dict):
            raise _invalid(f"alternativa {oid}: 'ratings' deve essere una mappa")
        name = item.get("name")
        parsed.append((oid, clip(name) if name not in (None, "") else oid,
                       {_key(c): r for c, r in ratings.items()}))

    details: list[Detail] = []
    weight_values: dict[str, float] = {}
    for crit, weight in wmap.items():
        if not _is_number(weight):
            details.append(Detail("WEIGHTS_NOT_NORMALIZED", "error",
                                  f"Peso di {clip(crit)} non numerico", "weights"))
        elif weight < 0:
            details.append(Detail("WEIGHTS_NOT_NORMALIZED", "error",
                                  f"Peso di {clip(crit)} negativo ({clip(weight)})", "weights"))
        else:
            weight_values[_key(crit)] = float(weight)
    if len(weight_values) == len(wmap):
        total = math.fsum(weight_values.values())
        if abs(total - 1) > WEIGHT_TOLERANCE:
            details.append(Detail("WEIGHTS_NOT_NORMALIZED", "error",
                                  f"I pesi sommano a {total:g}, non a 1", "weights"))
    weighted = {_key(c) for c in wmap}

    for oid, _name, ratings in parsed:
        for crit, rating in ratings.items():
            where = f"{oid}:{clip(crit)}"
            if not isinstance(rating, dict):
                details.append(Detail("RATING_INVALID", "error",
                                      "La valutazione deve essere {value, reason}", where))
                continue
            if _rating_value(rating.get("value")) is None:
                details.append(Detail("RATING_INVALID", "error",
                                      f"Valore {clip(rating.get('value'))!r} non valido: serve un intero da 1 a 5",
                                      where))
            reason = rating.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                details.append(Detail("RATING_WITHOUT_REASON", "error",
                                      "Valutazione senza motivo", where))
            if crit not in weighted:
                details.append(Detail("RATING_UNWEIGHTED", "warning",
                                      f"Criterio {clip(crit)} valutato ma non pesato: non conta", where))
        for crit in weighted:
            if crit not in ratings:
                details.append(Detail("RATING_MISSING", "error",
                                      f"Manca la valutazione del criterio pesato {clip(crit)}",
                                      f"{oid}:{clip(crit)}"))

    if any(d.severity == "error" for d in details):
        return {"scores": [], "best": []}, details

    scores = []
    for oid, name, ratings in parsed:
        parts = {crit: w * _rating_value(ratings[crit]["value"]) for crit, w in weight_values.items()}
        scores.append({"id": oid, "name": name, "score": round(math.fsum(parts.values()), 3),
                       "contributions": {clip(c): round(v, 3) for c, v in parts.items()}})
    scores.sort(key=lambda s: (-s["score"], s["id"]))
    top = scores[0]["score"]
    return {"scores": scores, "best": [s["id"] for s in scores if s["score"] == top]}, details
