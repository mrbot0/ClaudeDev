"""`sample-size.py`: dimensione del campione e durata di un esperimento, calcolate prima."""
import pytest

from avt import samplesize
from avt.errors import AvtError

SCRIPT = "skills/product-analytics/scripts/sample-size.py"


def _size(**kw):
    kw.setdefault("metric", "proportion")
    return samplesize.plan(**kw)


# R, `help(power.prop.test)`: 76.7 e 10451937 sono scritti nella pagina (letta il 2026-12-27)
@pytest.mark.parametrize("args,expected", [
    ({"baseline": 0.5, "mde": 0.25, "power": 0.90}, 77),
    ({"baseline": 0.5, "mde": 0.001, "power": 0.90, "alpha": 0.001}, 10451937),
    # a mano: p1 0,20, p2 0,25, media 0,225
    # (1,959964 * √(2*0,225*0,775) + 0,841621 * √(0,16+0,1875))² / 0,05² = (1,157466+0,496127)² / 0,0025 = 1093,7
    ({"baseline": 0.2, "mde": 0.05}, 1094),
])
def test_proportions_match_published_values(args, expected):
    assert _size(**args)[1]["n_per_group"] == expected


# test t a due campioni, alfa 0,05, due code: il più piccolo n la cui potenza esatta (t non centrale, integrata a parte)
# arriva a 0,80 o a 0,90. 64 per d = 0,5 è anche pubblicato: conductscience.com, letta il 2026-12-27
@pytest.mark.parametrize("effect,power,expected", [
    (0.2, 0.8, 394), (0.5, 0.8, 64), (0.8, 0.8, 26), (0.2, 0.9, 527), (0.5, 0.9, 86), (0.8, 0.9, 34)])
def test_means_match_the_t_test_table(effect, power, expected):
    # conta solo il rapporto tra effetto e deviazione standard
    for sd in (1, 40):
        assert _size(metric="mean", sd=sd, mde=effect * sd, power=power)[1]["n_per_group"] == expected


def test_the_effect_may_go_either_way():
    up_only = _size(baseline=0.1, mde=0.05)[1]["n_per_group"]
    assert _size(baseline=0.9, mde=0.05)[1]["n_per_group"] == up_only  # 0,85, non 0,95: serve il caso più grande
    assert up_only == 686


def test_an_impossible_direction_is_left_out():
    status, out, _ = _size(baseline=0.02, mde=0.03)  # -0,01 non esiste
    assert status == "pass" and out["compared_rates"] == [0.02, 0.05]


def test_relative_effect():
    assert _size(baseline=0.2, mde_relative=0.25)[1]["n_per_group"] == 1094


def test_bonferroni_counts_variants_and_metrics():
    out = _size(baseline=0.2, mde=0.05, variants=2, metrics=2)[1]
    assert (out["comparisons"], out["alpha_per_comparison"], out["groups"]) == (4, 0.0125, 3)
    assert out["n_per_group"] == _size(baseline=0.2, mde=0.05, alpha=0.0125)[1]["n_per_group"] > 1094
    assert out["total"] == 3 * out["n_per_group"]


def test_duration_is_in_whole_weeks():
    out = _size(baseline=0.2, mde=0.05, daily=300)[1]  # 2188 / 300 = 7,3 giorni
    assert (out["total"], out["days"], out["days_full_weeks"]) == (2188, 8, 14)
    assert _size(baseline=0.2, mde=0.05, daily=300, share=0.5)[1]["days"] == 15


def test_without_traffic_the_duration_is_declared_unknown():
    status, out, details = _size(baseline=0.2, mde=0.05)
    assert (status, out["days"], [d.code for d in details]) == ("pass", None, ["DURATION_UNKNOWN"])


def test_an_experiment_longer_than_eight_weeks_is_told():
    """2188 unità in tutto: 55 giorni con 40 al giorno, 58 con 38."""
    assert [_size(baseline=0.2, mde=0.05, daily=daily)[2] for daily in (300, 40)] == [[], []]
    status, out, details = _size(baseline=0.2, mde=0.05, daily=38)
    assert (status, out["days"], [(d.code, d.severity) for d in details]) == ("pass", 58, [("DURATION_TOO_LONG", "warning")])


@pytest.mark.parametrize("args", [
    {"baseline": 0.001, "mde": 0.5},  # attesi meno di 10 successi per gruppo
    {"baseline": 0.99, "mde": 0.3},
    {"metric": "mean", "sd": 1, "mde": 1.5}])  # meno di 30 per gruppo
def test_the_approximation_does_not_hold_on_small_samples(args):
    status, out, details = _size(**args, daily=100)
    assert status == "not_run" and [d.code for d in details] == ["APPROXIMATION_INVALID"]
    assert out["n_per_group"] > 0


@pytest.mark.parametrize("args,word", [
    ({"baseline": 0.2}, "effetto"), ({"metric": "mean", "sd": 1}, "effetto"),
    ({"baseline": 0.2, "mde": 0.1, "mde_relative": 0.1}, "uno solo"),
    ({"mde": 0.1}, "baseline"), ({"baseline": 0.0, "mde": 0.1}, "baseline"), ({"baseline": 1.0, "mde": 0.1}, "baseline"),
    ({"baseline": 10, "mde": 2}, "0.10"), ({"baseline": 0.2, "mde": 0.0}, "maggiore di 0"),
    ({"baseline": 0.5, "mde": 0.5}, "fuori"), ({"baseline": 0.2, "mde": 0.1, "sd": 3}, "--sd"),
    ({"metric": "mean", "mde": 1}, "--sd"), ({"metric": "mean", "sd": 0, "mde": 1}, "--sd"),
    ({"metric": "mean", "sd": 1, "mde_relative": 0.1}, "--baseline"),
    ({"baseline": 0.2, "mde": 0.1, "alpha": 0.5}, "alpha"), ({"baseline": 0.2, "mde": 0.1, "alpha": 0}, "alpha"),
    ({"baseline": 0.2, "mde": 0.1, "power": 0.4}, "power"), ({"baseline": 0.2, "mde": 0.1, "power": 1}, "power"),
    ({"baseline": 0.2, "mde": 0.1, "variants": 0}, "variants"), ({"baseline": 0.2, "mde": 0.1, "metrics": 999}, "metrics"),
    ({"baseline": 0.2, "mde": 0.1, "daily": 0}, "daily"), ({"baseline": 0.2, "mde": 0.1, "daily": 9, "share": 0}, "share"),
    ({"baseline": 0.2, "mde": 0.1, "share": 0.5}, "--daily")])
def test_invalid_arguments(args, word):
    with pytest.raises(AvtError) as error:
        _size(**args)
    assert error.value.code == "ARGS_INVALID" and error.value.status == "error" and word in error.value.message


def test_mean_with_a_relative_effect():
    assert _size(metric="mean", sd=10, baseline=50, mde_relative=0.1)[1]["n_per_group"] == 64


def test_huge_samples_stay_exact():
    out = _size(baseline=0.0001, mde_relative=0.0001, daily=1)[1]
    assert out["n_per_group"] > 10 ** 12 and out["days"] == out["total"]


def test_script(run_script, project_root):
    code, out = run_script(SCRIPT, "--metric", "proportion", "--baseline", "0.20", "--mde", "0.05", "--daily", "300")
    assert (code, out["status"], out["n_per_group"], out["days_full_weeks"]) == (0, "pass", 1094, 14)
    assert "1094" in out["summary"]


@pytest.mark.parametrize("args", [
    [], ["--metric", "proportion", "--baseline", "0.2"], ["--metric", "proportion", "--baseline", "0,2", "--mde", "0.05"],
    ["--metric", "proportion", "--baseline", "nan", "--mde", "0.05"], ["--metric", "mean", "--sd", "inf", "--mde", "1"],
    ["--metric", "proportion", "--baseline", "0.2", "--mde", "-0.05"], ["--metric", "boh", "--mde", "1"],
    ["--metric", "mean", "--sd", "9" * 400, "--mde", "1"]])
def test_script_refuses(run_script, project_root, args):
    code, out = run_script(SCRIPT, *args)
    assert (code, out["details"][0]["code"]) == (2, "ARGS_INVALID")
