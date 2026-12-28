"""Dimensione del campione di un esperimento a gruppi uguali, prima di avviarlo (piano 2F, S9).

Confronto di ogni variante con il controllo, due code. `z_a` è il quantile di 1 - alfa/2, `z_b` quello della potenza.

Proporzioni (test z, varianza comune sotto l'ipotesi nulla, senza correzione di continuità; è la formula di
`power.prop.test` di R), con p = (p1 + p2) / 2:

    n = (z_a * √(2 * p * (1 - p)) + z_b * √(p1 * (1 - p1) + p2 * (1 - p2)))² / (p1 - p2)²

L'effetto può andare in su o in giù: si prende la direzione che chiede più unità.

Medie (deviazione standard `sd` uguale nei due gruppi), con la correzione di Guenther per il test t:

    n = 2 * (z_a + z_b)² * sd² / effetto² + z_a² / 4

Con più varianti o più metriche alfa si divide per il numero dei confronti (Bonferroni): basta se per decidere è sufficiente
una qualunque delle metriche. Se devono vincere tutte insieme la potenza è più bassa di quella chiesta (due all'80%
indipendenti fanno il 64%): con k metriche va chiesta a ciascuna 1 - (1 - potenza) / k. Il calcolo riguarda una metrica
alla volta: si rifà per ognuna, con i suoi numeri, e vale il più grande.

Le due formule approssimano con la distribuzione normale. Non valgono con meno di 10 successi o 10 insuccessi attesi
in un gruppo (proporzioni vicine a 0 o 1) o con meno di 30 unità per gruppo: lì l'esito è `not_run`. Per le medie
molto asimmetriche (spesa per utente) possono non bastare nemmeno 30: lo script non lo vede, non riceve i dati."""

import math
from fractions import Fraction
from statistics import NormalDist

from avt.errors import AvtError
from avt.result import Detail

METRICS = ("proportion", "mean")
MIN_EXPECTED = 10  # successi e insuccessi attesi in ogni gruppo
MIN_GROUP = 30
MAX_VARIANTS, MAX_METRICS = 20, 50
MAX_DAYS = 56
_MIN_ALPHA = 0.0001
_ROUNDING = 1e-6  # un intero esatto calcolato in virgola mobile non sale di uno


def _bad(message: str) -> AvtError:
    return AvtError("ARGS_INVALID", message)


def _proportion(p1: float, effect: float, z_a: float, z_b: float) -> tuple[float, float]:
    """(unità per gruppo, proporzione confrontata) nella direzione che ne chiede di più."""
    rates = [rate for rate in (p1 + effect, p1 - effect) if 0 < rate < 1]
    if not rates:
        raise _bad(f"l'effetto porta la proporzione fuori da 0-1 in entrambe le direzioni: baseline {p1:g}, effetto {effect:g}")

    def size(p2: float) -> float:
        mean = (p1 + p2) / 2
        return (z_a * math.sqrt(2 * mean * (1 - mean)) + z_b * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / (p1 - p2) ** 2

    return max((size(rate), rate) for rate in rates)


def _effect(baseline: float | None, mde: float | None, mde_relative: float | None) -> float:
    if mde is None and mde_relative is None:
        raise _bad("manca l'effetto minimo che interessa (--mde o --mde-relative): non esiste un valore predefinito, lo decide "
                   "chi userà il risultato")
    if mde is not None and mde_relative is not None:
        raise _bad("uno solo tra --mde e --mde-relative")
    if mde_relative is not None and baseline is None:
        raise _bad("--mde-relative si calcola su --baseline")
    effect = mde if mde_relative is None else abs(baseline) * mde_relative
    if not effect > 0:
        raise _bad("l'effetto minimo deve essere maggiore di 0: il test ha due code, il verso non si indica")
    return effect


def plan(metric: str, *, baseline: float | None = None, sd: float | None = None, mde: float | None = None,
         mde_relative: float | None = None, alpha: float = 0.05, power: float = 0.8, variants: int = 1, metrics: int = 1,
         daily: int | None = None, share: float | None = None) -> tuple[str, dict, list[Detail]]:
    """(stato, numeri, avvisi). `variants` sono i trattamenti senza il controllo, `metrics` le metriche che decidono,
    `daily` le unità nuove al giorno e `share` la quota di quelle che entra nell'esperimento."""
    if metric == "proportion":
        if baseline is None or not 0 < baseline < 1:
            raise _bad("--baseline: la proporzione di oggi, tra 0 e 1 esclusi (0.10 per il 10%)")
        if sd is not None:
            raise _bad("--sd vale solo per una media")
    elif sd is None or not sd > 0:
        raise _bad("--sd: per una media serve la deviazione standard misurata sui dati, maggiore di 0")
    if not _MIN_ALPHA <= alpha < 0.5:
        raise _bad(f"--alpha: da {_MIN_ALPHA} a meno di 0.5")
    if not 0.5 <= power < 1:
        raise _bad("--power: da 0.5 a meno di 1")
    if not 1 <= variants <= MAX_VARIANTS or not 1 <= metrics <= MAX_METRICS:
        raise _bad(f"--variants da 1 a {MAX_VARIANTS}, --metrics da 1 a {MAX_METRICS}")
    if daily is not None and daily < 1:
        raise _bad("--daily: almeno 1 unità al giorno")
    if share is not None and (daily is None or not 0 < share <= 1):
        raise _bad("--share: da più di 0 a 1, e solo con --daily")
    effect = _effect(baseline, mde, mde_relative)

    comparisons = variants * metrics
    each = alpha / comparisons
    z_a, z_b = NormalDist().inv_cdf(1 - each / 2), NormalDist().inv_cdf(power)
    rates = None
    if metric == "proportion":
        raw, other = _proportion(baseline, effect, z_a, z_b)
        rates = [baseline, round(other, 12)]
    else:
        raw = 2 * ((z_a + z_b) * (sd / effect)) ** 2 + z_a ** 2 / 4
    if not math.isfinite(raw):
        raise _bad("l'effetto è troppo piccolo rispetto alla deviazione standard: il campione non si può calcolare")
    size = max(2, math.ceil(raw - _ROUNDING))
    groups = variants + 1
    total = size * groups

    details = []
    if rates and size * min(*rates, *(1 - rate for rate in rates)) < MIN_EXPECTED or size < MIN_GROUP:
        reason = (f"meno di {MIN_EXPECTED} successi o insuccessi attesi in un gruppo" if rates else
                  f"meno di {MIN_GROUP} unità per gruppo")
        details.append(Detail("APPROXIMATION_INVALID", "warning", f"Con {reason} l'approssimazione normale non vale: il "
                              "numero è solo indicativo. Usa un test esatto (Fisher, permutazione) con uno strumento statistico"))
    days = None
    if daily is None:
        details.append(Detail("DURATION_UNKNOWN", "warning", "Senza --daily la durata non è calcolata: l'esperimento potrebbe "
                              "non finire mai"))
    else:
        days = math.ceil(total / (daily * Fraction(str(share or 1))))
        if days > MAX_DAYS:
            details.append(Detail("DURATION_TOO_LONG", "warning", f"{days} giorni, oltre 8 settimane: in pratica non è fattibile. Serve "
                                  "un effetto minimo più grande, una metrica più vicina alla modifica o nessun esperimento"))
    out = {"metric": metric, "n_per_group": size, "groups": groups, "total": total, "effect": effect,
           "compared_rates": rates, "alpha": alpha, "power": power, "comparisons": comparisons,
           "alpha_per_comparison": each, "days": days, "days_full_weeks": days and math.ceil(days / 7) * 7}
    return "not_run" if any(d.code == "APPROXIMATION_INVALID" for d in details) else "pass", out, details
