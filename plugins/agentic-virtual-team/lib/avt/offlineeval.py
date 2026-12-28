"""Metriche di un modello calcolate dalle sue predizioni (S7 del piano 2F).

Le metriche non si ricevono già calcolate: si leggono le predizioni del modello e della baseline sugli stessi
esempi. Soglie, metrica principale e margine sulla baseline stanno in un file il cui contenuto deve essere in un commit
da prima delle predizioni: altrimenti si potrebbero scegliere dopo aver visto i risultati. Le date sono quelle del commit
e del file: chi riscrive la prima o ricopia il secondo non si vede. Una metrica che non si può calcolare (una classe
assente, un denominatore nullo) vale `None`, mai 0 o 1 per convenzione."""
import math
import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path

from avt import filehistory, inputs, strictyaml, tabular
from avt.errors import AvtError
from avt.result import Detail
from avt.text import clip

ON_POSITIVE = ("precision", "recall", "f1", "roc_auc", "average_precision", "brier")
CLASSIFICATION = ("accuracy", "macro_f1", *ON_POSITIVE)
REGRESSION = ("mae", "rmse", "r2")
_ON_SCORE = {"roc_auc", "average_precision", "brier"}
_LOWER_IS_BETTER = {"brier", "mae", "rmse"}
# senza una di queste, un modello che non trova mai la classe rara può sembrare ottimo
_SEES_RARE = {"recall", "f1", "average_precision", "macro_f1"}
_KEYS = {"task", "classes", "positive", "min_examples", "primary", "over_baseline", "repeat_tolerance", "thresholds"}
MIN_EXAMPLES, LEAST_EXAMPLES = 30, 10
MAX_CHANCE = 0.05
_FEW_DIFFERENCES = 6  # sotto, nemmeno una serie tutta a favore scende a MAX_CHANCE
MAX_TOLERANCE = 0.01  # sul punteggio; in una regressione, in deviazioni standard dei risultati attesi
MAX_CLASSES = 1000
_DIGITS = 6


@dataclass
class _Spec:
    task: str
    primary: str
    over_baseline: float
    thresholds: dict[str, float]
    classes: list[str] = field(default_factory=list)
    positive: str | None = None
    min_examples: int = MIN_EXAMPLES
    tolerance: float = 0.0


Prediction = tuple  # (atteso, previsto, punteggio o None): testi per una classificazione, numeri per una regressione


# ---------------------------------------------------------------- metriche

def ranking(scored: Iterable[tuple[float, bool]]) -> tuple[float | None, float | None]:
    """(area sotto la curva ROC, precisione media) da coppie (punteggio, è positivo). Gli esempi con lo stesso
    punteggio contano insieme: per la ROC una coppia pari vale mezza vittoria, per la precisione media sono una
    soglia sola. Nessuna interpolazione."""
    wins = positives = negatives = 0  # `wins` in mezze vittorie, per restare tra gli interi
    steps = []
    for _, group in groupby(sorted(scored, key=lambda p: p[0], reverse=True), key=lambda p: p[0]):
        marks = [positive for _, positive in group]
        up = sum(marks)
        down = len(marks) - up
        wins += down * (2 * positives + up)
        positives += up
        negatives += down
        if up:
            steps.append(up * positives / (positives + negatives))
    if not positives:
        return None, None
    return wins / (2 * positives * negatives) if negatives else None, math.fsum(steps) / positives


def _ratio(top: float, bottom: float) -> float | None:
    return top / bottom if bottom else None


def _confusion(rows: list[Prediction], label: str) -> tuple[int, int, int, int]:
    tp = fp = fn = 0
    for expected, predicted, _ in rows:
        if predicted == label:
            tp += expected == label
            fp += expected != label
        elif expected == label:
            fn += 1
    return tp, fp, fn, len(rows) - tp - fp - fn


def _counts(rows: list[Prediction], spec: _Spec) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """Per classe: quante giuste, quante dette, quante vere."""
    hits, said, real = (dict.fromkeys(spec.classes, 0) for _ in range(3))
    for expected, predicted, _ in rows:
        real[expected] += 1
        said[predicted] += 1
        hits[expected] += expected == predicted
    return hits, said, real


def _classification(rows: list[Prediction], spec: _Spec) -> dict[str, float | None]:
    out = {"accuracy": _ratio(sum(e == p for e, p, _ in rows), len(rows))}
    hits, said, real = _counts(rows, spec)
    scores = [_ratio(2 * hits[c], real[c] + said[c]) for c in spec.classes]
    out["macro_f1"] = None if None in scores else math.fsum(scores) / len(scores)
    if spec.positive is not None:
        tp, fp, fn, _ = _confusion(rows, spec.positive)
        out |= {"precision": _ratio(tp, tp + fp), "recall": _ratio(tp, tp + fn), "f1": _ratio(2 * tp, 2 * tp + fp + fn)}
        if rows and rows[0][2] is not None:
            out["roc_auc"], out["average_precision"] = ranking((s, e == spec.positive) for e, _, s in rows)
            out["brier"] = _ratio(math.fsum((s - (e == spec.positive)) * (s - (e == spec.positive)) for e, _, s in rows), len(rows))
    return out


def _regression(rows: list[Prediction]) -> dict[str, float | None]:
    try:
        errors = [p - e for e, p, _ in rows]
        mean = math.fsum(e for e, _, _ in rows) / len(rows)
        squares, spread = math.fsum(x * x for x in errors), math.fsum((e - mean) * (e - mean) for e, _, _ in rows)
        out = {"mae": math.fsum(map(abs, errors)) / len(rows), "rmse": math.sqrt(squares / len(rows)),
               "r2": 1 - squares / spread if spread else None}
    except (OverflowError, ValueError):  # valori così grandi che la somma non è più un numero
        return dict.fromkeys(REGRESSION)
    return {name: value if value is not None and math.isfinite(value) else None for name, value in out.items()}


def measure(rows: list[Prediction], spec: _Spec) -> dict[str, float | None]:
    """Le metriche calcolabili: quelle sul punteggio mancano se il file non lo ha."""
    return _regression(rows) if spec.task == "regression" else _classification(rows, spec)


# ---------------------------------------------------------------- file delle metriche

def _bad(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", f"file delle metriche: {message}", status="fail")


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e300 and value == value


def _spec(text: str) -> _Spec:
    data = strictyaml.load(text, "file delle metriche")
    unknown = sorted(clip(k, 40) for k in data if k not in _KEYS)
    if unknown:
        raise _bad(f"chiavi sconosciute: {', '.join(unknown[:5])}. Ammesse: {', '.join(sorted(_KEYS))}")
    task, thresholds = data.get("task"), data.get("thresholds")
    if task not in ("classification", "regression"):
        raise _bad("task è classification o regression")
    known = CLASSIFICATION if task == "classification" else REGRESSION
    if not isinstance(thresholds, dict) or not thresholds or not all(isinstance(k, str) and k in known for k in thresholds):
        raise _bad(f"thresholds è una mappa metrica -> soglia, con metriche tra {', '.join(known)}")
    for name, value in thresholds.items():
        top = math.inf if task == "regression" and name != "r2" else 1
        if not _number(value) or not (0 <= value if name in _LOWER_IS_BETTER else 0 < value) or value > top:
            raise _bad(f"thresholds.{name}: soglia non valida ({'massimo ammesso' if name in _LOWER_IS_BETTER else 'minimo richiesto'})")
    primary, margin, tolerance = data.get("primary"), data.get("over_baseline"), data.get("repeat_tolerance", 0)
    if primary not in thresholds:
        raise _bad("primary è la metrica che deve battere la baseline: una di quelle in thresholds")
    if not _number(margin) or margin < 0:
        raise _bad("over_baseline è il miglioramento minimo sulla baseline, da 0 in su: non ha un valore predefinito")
    if not _number(tolerance) or tolerance < 0 or task == "classification" and tolerance > MAX_TOLERANCE:
        raise _bad(f"repeat_tolerance è un numero da 0 in su; per classification fino a {MAX_TOLERANCE:g}, o accetterebbe tutto")
    least = data.get("min_examples", MIN_EXAMPLES)
    if type(least) is not int or least < LEAST_EXAMPLES:
        raise _bad(f"min_examples è un intero da {LEAST_EXAMPLES} in su: con meno esempi le metriche sono rumore")
    spec = _Spec(task, primary, float(margin), thresholds, min_examples=least, tolerance=float(tolerance))
    if task == "regression":
        if "classes" in data or "positive" in data:
            raise _bad("classes e positive valgono solo per classification")
        return spec
    classes, positive = data.get("classes"), data.get("positive")
    if (not isinstance(classes, list) or not 2 <= len(classes) <= MAX_CLASSES
            or not all(type(c) is int or isinstance(c, str) and c for c in classes)):
        raise _bad("classes è la lista di tutte le classi, almeno 2, come sono scritte nei CSV (tra virgolette sì/no e decimali)")
    spec.classes = [str(c) for c in classes]
    if len(set(spec.classes)) != len(classes):
        raise _bad("classes ripete una classe")
    if positive is not None:
        if (type(positive) is not int and not isinstance(positive, str)) or str(positive) not in spec.classes:
            raise _bad("positive è una delle classi: quella che conta trovare")
        spec.positive = str(positive)
    elif len(classes) == 2 or set(ON_POSITIVE) & set(thresholds):
        raise _bad(f"manca positive: serve con due classi e per {', '.join(ON_POSITIVE)}")
    if not _SEES_RARE & set(thresholds):
        raise _bad(f"serve una soglia per almeno una tra {', '.join(sorted(_SEES_RARE))}: le altre restano alte anche se la "
                   "classe rara non viene mai trovata")
    return spec


def _resolved(root: Path, arg: str) -> Path:
    return inputs.resolve(root, arg, kind="file", label="File delle predizioni", missing_code="INPUT_NOT_FOUND")[1]


def _fixed(root: Path, path: Path, text: str, made: list[str]) -> tuple[dict, Detail | None]:
    """(commit che ha fissato il file, problema). `made` sono i file scritti dall'addestramento: devono venire dopo. È un errore solo
    se la storia dimostra che il file è cambiato dopo di loro."""
    history = filehistory.read(root, path, text)
    when, oldest = min((_resolved(root, arg).stat().st_mtime, arg) for arg in made)
    found = filehistory.before(root, path, int(when))
    if found.commit:
        return {"metrics_commit": found.commit, "metrics_commit_date": found.date,
                "metrics_changes": None if isinstance(history, str) else history.changes}, None
    if found.changed:
        return {}, Detail("METRICS_NOT_FIXED", "error", "Il file delle metriche è cambiato dopo queste predizioni, o non è quello di un "
                          "commit: soglie e metrica principale si fissano prima dell'addestramento. Rimetti quelle di allora, o fai un "
                          "commit di queste e rifai le predizioni", clip(oldest))
    return {}, Detail("METRICS_NOT_FIXED", "warning", "Nessun commit precedente a queste predizioni contiene queste soglie, quindi non si "
                      "sa se erano già fissate. Dopo un rebase o uno squash valuta nel clone in cui le hai fissate, meglio se prima di "
                      "riscrivere la storia. Se in un commit non c'erano, fallo ora e rifai le predizioni", clip(oldest))


# ---------------------------------------------------------------- predizioni

def _load(root: Path, arg: str, spec: _Spec, needed: set[str]) -> dict[str, Prediction]:
    """Le predizioni per identificativo. Una riga incompleta ferma tutto: scartarla cambierebbe le metriche. In una
    classificazione il punteggio si legge se c'è, ed è obbligatorio se una metrica di `needed` lo usa."""
    names, rows = tabular.rows(root, arg, label="File delle predizioni")
    scored = spec.task == "classification" and ("score" in names or bool(_ON_SCORE & needed))
    wanted = ["id", "expected", "predicted", *(["score"] if scored else [])]
    missing = [name for name in wanted if name not in names]
    if missing:
        raise AvtError("INPUT_INVALID", f"{clip(arg)}: mancano le colonne {', '.join(missing)}", status="fail")
    at = [names.index(name) for name in wanted]
    classes = {name: name for name in spec.classes}
    probability = "brier" in spec.thresholds
    out: dict[str, Prediction] = {}

    def bad(line: int, message: str, code: str = "INPUT_INVALID") -> AvtError:
        return AvtError(code, f"{clip(arg)}:{line}: {message}", status="fail")

    for line, values in rows:
        name, expected, predicted, *score = (values[i] for i in at)
        if not name or not expected or not predicted:
            raise bad(line, "id, expected o predicted vuoto: ogni esempio ha la sua predizione")
        if spec.task == "classification":
            pair = classes.get(expected), classes.get(predicted)
            if None in pair:
                raise bad(line, "expected o predicted non è tra le classi dichiarate (`1.0` non è la classe `1`)")
        else:
            pair = tabular.number(expected), tabular.number(predicted)
            if None in pair:
                raise bad(line, "expected o predicted non è un numero")
        value = tabular.number(score[0]) if scored else None
        if scored and (value is None or probability and not 0 <= value <= 1):
            raise bad(line, "score non è un numero" if value is None else "per brier score è una probabilità da 0 a 1")
        if name in out:
            raise bad(line, "id già visto: le predizioni di un esempio contano una volta", "KEY_DUPLICATE")
        out[name] = (*pair, value)
    return out


def _differ(one: dict[str, Prediction], two: dict[str, Prediction]) -> str | None:
    """Perché due file non sono sugli stessi esempi con gli stessi risultati attesi."""
    only = len(one.keys() ^ two.keys())
    if only:
        return f"{only} esempi sono solo in uno dei due file"
    changed = sum(row[0] != two[name][0] for name, row in one.items())
    return f"{changed} esempi hanno un risultato atteso diverso" if changed else None


def _changed(one: dict[str, Prediction], two: dict[str, Prediction], tolerance: float) -> int:
    """Quante predizioni cambiano tra due addestramenti uguali. Una classe diversa non ha tolleranza."""
    def same(a, b) -> bool:
        return a == b if a is None or b is None or isinstance(a, str) else abs(a - b) <= tolerance
    return sum(not (same(row[1], two[name][1]) and same(row[2], two[name][2])) for name, row in one.items())


def _few(rows: list[Prediction], spec: _Spec) -> str | None:
    if spec.task == "regression":
        return f"{len(rows)} esempi, ne servono {spec.min_examples}" if len(rows) < spec.min_examples else None
    counts = dict.fromkeys(spec.classes, 0)
    for expected, _, _ in rows:
        counts[expected] += 1
    few = [f"{clip(name, 40)}: {n}" for name, n in counts.items() if n < spec.min_examples]
    return f"classi con meno di {spec.min_examples} esempi nella prova ({', '.join(few[:5])})" if few else None


# ---------------------------------------------------------------- vantaggio o caso

def _gains(rows: list[Prediction], base: list[Prediction], spec: _Spec) -> list[float] | None:
    """Quanto ogni esempio contribuisce al miglioramento della metrica principale: la somma è (per `rmse` e `r2` ha il segno
    di) modello meno baseline. `None` per le metriche sull'ordine, che non si dividono per esempio."""
    name = spec.primary
    if name in ("roc_auc", "average_precision"):
        return None
    if name in ("accuracy", "recall"):
        pairs = [(m, b) for m, b in zip(rows, base) if name == "accuracy" or m[0] == spec.positive]
        return [((m[0] == m[1]) - (b[0] == b[1])) / len(pairs) for m, b in pairs]
    if name in _LOWER_IS_BETTER or spec.task == "regression":
        def loss(row: Prediction) -> float:
            miss = row[2] - (row[0] == spec.positive) if name == "brier" else row[1] - row[0]
            return abs(miss) if name == "mae" else miss * miss
        return [(loss(b) - loss(m)) / len(rows) for m, b in zip(rows, base)]
    # precision, f1, macro_f1: giuste / dette, con la quota media dei due come punto di equilibrio
    classes = spec.classes if name == "macro_f1" else [spec.positive]
    (hits, said, real), (hits2, said2, _) = _counts(rows, spec), _counts(base, spec)
    half = 1 if name == "precision" else 0.5  # nell'F1 una risposta conta metà, l'altra metà sono gli attesi
    even, weight = {}, {}
    for label in classes:
        fixed = (1 - half) * real[label]
        one, two = fixed + half * said[label], fixed + half * said2[label]
        even[label], weight[label] = (hits[label] + hits2[label]) / (one + two), (1 / one + 1 / two) / 2 / len(classes)

    def worth(row: Prediction) -> float:
        label = row[1]
        return ((row[0] == label) - half * even[label]) * weight[label] if label in even else 0.0
    return [worth(m) - worth(b) if m[1] != b[1] else 0.0 for m, b in zip(rows, base)]


def chance(gains: list[float]) -> float:
    """Se modello e baseline si equivalessero, scambiarli su un esempio non cambierebbe nulla: quanto spesso gli scambi a
    caso danno uno scarto almeno così grande, in una direzione o nell'altra. Con differenze tutte uguali è il test binomiale
    esatto sulle coppie discordi; altrimenti si usa la normale con la stessa varianza."""
    moved = [g for g in gains if g]
    if not moved:
        return 1.0
    n, top = len(moved), max(map(abs, moved))
    if all(abs(g) == top for g in moved):
        few = min(sum(g > 0 for g in moved), sum(g < 0 for g in moved))
        term = total = math.exp(math.lgamma(n + 1) - math.lgamma(few + 1) - math.lgamma(n - few + 1) - n * math.log(2))
        for i in range(few, 0, -1):
            term *= i / (n - i + 1)
            total += term
            if term <= total * 1e-17:
                break
        return min(1.0, 2 * total)
    if n < _FEW_DIFFERENCES:
        return 1.0
    return math.erfc(abs(math.fsum(g / top for g in moved)) / math.sqrt(2 * math.fsum((g / top) ** 2 for g in moved)))


# ---------------------------------------------------------------- giudizio

def _round(value: float | None) -> float | None:
    return None if value is None else round(value, _DIGITS)


def _judge(spec: _Spec, model: dict, baseline: dict) -> tuple[list[Detail], bool]:
    """(rilievi, qualcosa non si può giudicare). I confronti si fanno sui valori arrotondati che si mostrano."""
    details, unsure = [], False
    for name, threshold in spec.thresholds.items():
        value, lower = _round(model[name]), name in _LOWER_IS_BETTER
        if value is None:
            unsure = True
            details.append(Detail("NOT_ENOUGH_DATA", "warning", f"{name} non si può calcolare su queste predizioni"))
        elif value > threshold if lower else value < threshold:
            details.append(Detail("EVAL_BELOW_THRESHOLD", "error", f"{name} è {value:g}, "
                                  f"{'il massimo ammesso' if lower else 'il minimo richiesto'} è {threshold:g}"))
    if spec.positive is not None and model["recall"] == 0:
        details.append(Detail("EVAL_BELOW_THRESHOLD", "error", f"Il modello non trova nessun esempio della classe "
                              f"{clip(spec.positive, 40)}: le altre metriche non contano"))
    one, two = _round(model[spec.primary]), _round(baseline.get(spec.primary))
    if two is None:
        unsure = True
        details.append(Detail("NOT_ENOUGH_DATA", "warning", f"{spec.primary} non si può calcolare sulla baseline: scegli una metrica "
                              "principale definita anche per lei, o una baseline che predice tutte le classi"))
    elif one is not None:
        gain = round(two - one if spec.primary in _LOWER_IS_BETTER else one - two, _DIGITS)
        if gain <= 0 or gain < spec.over_baseline:
            details.append(Detail("BELOW_BASELINE", "error", f"{spec.primary}: modello {one:g}, baseline {two:g}. Il miglioramento è "
                                  f"{gain:g}, ne serve almeno {spec.over_baseline:g} (e più di 0)"))
    return details, unsure


def _empty(spec: _Spec, base: list[Prediction]) -> str | None:
    """Perché battere questa baseline non dimostra nulla: la sua metrica è bassa per costruzione, e la supera anche il caso."""
    if spec.primary == "macro_f1" and len({predicted for _, predicted, _ in base}) == 1:
        return "la baseline risponde sempre la stessa classe, e in macro_f1 la supera spesso anche chi tira a caso. Usa una regola semplice " \
               "che distingue le classi"
    if spec.primary in ("precision", "recall", "f1") and measure(base, spec)[spec.primary] == 0:
        rule = "una regola semplice che ne trova qualcuno" + (" (con recall \"sempre positivo\" vale già 1)" if spec.primary == "recall" else
                                                              ", o \"sempre positivo\"")
        return f"{spec.primary} della baseline è 0 perché non trova nessun positivo, e lo supera anche chi tira a caso. Come baseline usa {rule}"
    return None


def _luck(spec: _Spec, rows: list[Prediction], base: list[Prediction]) -> tuple[float | None, Detail | None]:
    """(probabilità che il vantaggio sulla baseline sia un caso, rilievo)."""
    if empty := _empty(spec, base):
        return None, Detail("BASELINE_NOT_DISTINGUISHED", "warning", f"Il confronto non dimostra nulla: {empty}")
    gains = _gains(rows, base, spec)
    if gains is None:
        return None, Detail("NOT_COMPARED", "warning", f"{spec.primary} dipende dall'ordine di tutti gli esempi: non è verificato che il "
                            "vantaggio sulla baseline sia più del caso. Guarda anche l'intervallo da un ricampionamento")
    found = chance(gains)
    if found < MAX_CHANCE:
        return found, None
    return found, Detail("BASELINE_NOT_DISTINGUISHED", "warning", f"{spec.primary}: modello e baseline differiscono su "
                         f"{sum(map(bool, gains))} esempi, e uno scarto così capita per caso con probabilità {found:.2g} (serve meno "
                         f"di {MAX_CHANCE:g}). Non dimostra che il modello è meglio: servono più esempi")


def _tolerance(spec: _Spec, rows: list[Prediction]) -> None:
    """In una regressione la tolleranza è nell'unità del risultato: ha senso solo rispetto a quanto varia."""
    if spec.task == "regression" and spec.tolerance:
        mean = math.fsum(e / len(rows) for e, _, _ in rows)
        top = MAX_TOLERANCE * math.sqrt(math.fsum((e - mean) ** 2 / len(rows) for e, _, _ in rows))
        if not spec.tolerance <= top:
            raise _bad(f"repeat_tolerance è {spec.tolerance:g}, il massimo è un centesimo della deviazione standard dei risultati "
                       f"attesi ({top:.3g}), o accetterebbe un addestramento diverso")


def check(root: Path, *, predictions: str, baseline: str, metrics: str, repeat: str | None = None
          ) -> tuple[str, dict, list[Detail]]:
    """(stato, metriche, rilievi). Prima si controlla che le metriche siano fissate, poi si leggono le predizioni."""
    for other in (baseline, repeat):
        if other is not None and os.path.samefile(_resolved(root, predictions), _resolved(root, other)):
            raise AvtError("ARGS_INVALID", "Le predizioni sono confrontate con lo stesso file")
    path, text = inputs.read_text(root, metrics, label="File delle metriche", missing_code="INPUT_NOT_FOUND", errors="strict")
    commit, problem = _fixed(root, path, text, [predictions, *([repeat] if repeat is not None else [])])
    if problem:
        return "fail" if problem.severity == "error" else "not_run", {"metrics": {}}, [problem]
    spec = _spec(text)
    model = _load(root, predictions, spec, set(spec.thresholds))
    base = _load(root, baseline, spec, {spec.primary})
    extra: dict = {**commit, "examples": len(model), "metrics": {}}
    details: list[Detail] = []
    if not model:
        return "not_run", extra, [Detail("TABLE_EMPTY", "warning", "Nessuna predizione", clip(predictions))]
    again = _load(root, repeat, spec, set(spec.thresholds)) if repeat is not None else None
    for other, label in ((base, baseline), (again, repeat)):
        reason = _differ(model, other) if other is not None else None
        if reason:
            details.append(Detail("EXAMPLES_DIFFER", "warning", f"{reason}: il confronto non dice nulla", clip(label or "")))
    if details:
        return "not_run", extra, details
    rows, base_rows = list(model.values()), [base[name] for name in model]
    _tolerance(spec, rows)
    few = _few(rows, spec)
    values, base_values = measure(rows, spec), measure(base_rows, spec)
    extra["metrics"] = {name: {"model": _round(values[name]), "baseline": _round(base_values.get(name)), "threshold": threshold}
                        for name, threshold in spec.thresholds.items()}
    if spec.positive is not None:
        extra["confusion"] = dict(zip(("tp", "fp", "fn", "tn"), _confusion(rows, spec.positive)))
    if spec.task == "classification":
        pairs = [(one[0] == one[1], two[0] == two[1]) for one, two in zip(rows, base_rows)]
        extra["only_model_right"], extra["only_baseline_right"] = pairs.count((True, False)), pairs.count((False, True))
    if few:
        return "not_run", extra, [Detail("NOT_ENOUGH_DATA", "warning", f"{few}: le metriche non si giudicano", clip(predictions))]
    details, unsure = _judge(spec, values, base_values)
    if values[spec.primary] is not None and base_values.get(spec.primary) is not None:
        extra["baseline_chance"], doubt = _luck(spec, rows, base_rows)
        if doubt and not any(d.code == "BELOW_BASELINE" for d in details):
            details.append(doubt)
            unsure = unsure or doubt.code != "NOT_COMPARED"
    if commit["metrics_changes"] != 1:
        how = "Il file non è nell'ultimo commit" if commit["metrics_changes"] is None else \
            f"Il file, o quello da cui è stato copiato, ha {commit['metrics_changes']} commit"
        details.append(Detail("METRICS_CHANGED", "warning", f"{how}: guarda con git log --follow -p se le soglie sono scese dopo un "
                              "risultato", clip(metrics)))
    if again is None:
        details.append(Detail("NOT_COMPARED", "warning", "Manca --repeat: non si sa se rifare l'addestramento dà le stesse predizioni"))
    else:
        extra["repeat"] = {"different": _changed(model, again, spec.tolerance)}
        if extra["repeat"]["different"]:
            details.append(Detail("NOT_REPRODUCIBLE", "error", f"{extra['repeat']['different']} predizioni su {len(model)} cambiano "
                                  f"rifacendo l'addestramento (tolleranza {spec.tolerance:g})", clip(repeat or "")))
    status = "fail" if any(d.severity == "error" for d in details) else "not_run" if unsure else "pass"
    return status, extra, details
