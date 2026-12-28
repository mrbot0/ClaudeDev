"""Metriche dalle predizioni (S7). I valori attesi sono calcolati a mano, nel commento accanto."""
import math
import os
import random
import subprocess
import time

import pytest
import yaml

from avt import offlineeval
from avt.errors import AvtError

SCRIPT = "skills/ml-engineering/scripts/eval-offline.py"

# positivi 0.9 0.8 0.4; negativi 0.7 0.4 0.3 0.2 0.1; previsto positivo da 0.5 in su: tp 2, fp 1, fn 1, tn 4
Y = [1, 1, 1, 0, 0, 0, 0, 0]
S = [0.9, 0.8, 0.4, 0.7, 0.4, 0.3, 0.2, 0.1]
P = [1, 1, 0, 1, 0, 0, 0, 0]


def rank(expected, scores):
    return offlineeval.ranking([(s, y == 1) for y, s in zip(expected, scores)])


def test_ranking_against_hand_values():
    auc, ap = rank(Y, S)
    assert auc == pytest.approx(13.5 / 15)  # 5 + 5 + (3 vinte e mezza pari) su 3 x 5 coppie
    assert ap == pytest.approx((1 + 1 + 3 / 5) / 3)  # il gruppo a 0.4 conta insieme: 3 positivi su 5
    auc, ap = rank([0, 0, 1, 1], [0.1, 0.4, 0.35, 0.8])  # esempio della documentazione di scikit-learn
    assert auc == pytest.approx(0.75) and ap == pytest.approx(0.5 * 1 + 0.5 * 2 / 3)


def test_ranking_ties():
    assert rank([1, 0, 1, 0], [0.5] * 4) == (0.5, 0.5)  # tutte pari: caso, e quota dei positivi
    assert rank([0, 1, 0, 0], [3, 3, 3, 3]) == (0.5, 0.25)
    assert rank([0, 1, 1, 0], [0.2, 0.2, 0.8, 0.1])[0] == pytest.approx(3.5 / 4)
    assert rank([1, 1, 0], [1, 2, 3]) == (0.0, pytest.approx((1 / 2 + 2 / 3) / 2))


def test_ranking_order_does_not_matter():
    pairs = [(s, y == 1) for y, s in zip(Y, S)]
    assert offlineeval.ranking(pairs) == offlineeval.ranking(pairs[::-1])


def test_ranking_against_every_pair():
    """Con molte parità, contro il conto coppia per coppia e soglia per soglia."""
    rng = random.Random(7)
    for _ in range(50):
        y, s = [rng.randint(0, 1) for _ in range(40)], [rng.randint(0, 6) for _ in range(40)]
        up, down = [a for a, b in zip(s, y) if b], [a for a, b in zip(s, y) if not b]
        pairs = sum((a > b) + (a == b) / 2 for a in up for b in down)
        ap = before = 0.0
        for cut in sorted(set(s), reverse=True):
            taken = [b for a, b in zip(s, y) if a >= cut]
            ap += (sum(taken) / len(up) - before) * sum(taken) / len(taken)
            before = sum(taken) / len(up)
        assert rank(y, s) == (pytest.approx(pairs / len(up) / len(down)), pytest.approx(ap))


def test_ranking_without_a_class():
    assert rank([0, 0], [1, 2]) == (None, None)
    assert rank([1, 1], [1, 2])[0] is None


# dieci volte gli stessi otto esempi: le metriche a mano non cambiano, e gli esempi bastano per un confronto
YS, PS, SS, BS = Y * 10, P * 10, S * 10, [1, 0, 0, 0, 0, 0, 0, 1] * 10


class Case:
    def __init__(self, root):
        self.root = root
        self.spec = {"task": "classification", "classes": ["0", "1"], "positive": "1", "min_examples": 10,
                     "primary": "f1", "over_baseline": 0.05, "thresholds": {"f1": 0.6}}
        self.write("model.csv", YS, PS, SS)
        self.write("base.csv", YS, BS, [0.5] * 80)  # tp 1, fp 1, fn 2: f1 0.4

    def write(self, name, expected, predicted, scores=None, ids=None, header="id,expected,predicted"):
        """Senza `scores` il file non ha la colonna `score`."""
        rows = zip(ids or range(len(expected)), expected, predicted, *([scores] if scores else []))
        header += ",score" * bool(scores)
        (self.root / name).write_text("\n".join([header, *(",".join(map(str, r)) for r in rows)]) + "\n", encoding="utf-8")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                       cwd=self.root, check=True, capture_output=True)

    def save(self):
        (self.root / "metrics.yaml").write_text(yaml.safe_dump(self.spec), encoding="utf-8")

    def commit(self):
        self.save()
        if not (self.root / ".git").exists():
            self.git("init", "-q")
        self.git("add", "metrics.yaml")
        self.git("commit", "-qm", "metriche", "--allow-empty")
        for path in self.root.glob("*.csv"):
            os.utime(path)  # le predizioni si fanno dopo aver fissato le metriche

    def check(self, commit=True, **options):
        if commit:
            self.commit()
        return offlineeval.check(self.root, **{"predictions": "model.csv", "baseline": "base.csv", "metrics": "metrics.yaml",
                                               **options})


@pytest.fixture
def case(project_root):
    return Case(project_root)


def codes(details):
    return {d.code for d in details}


def test_every_classification_metric_by_hand(case):
    case.spec["thresholds"] = dict.fromkeys(
        ("accuracy", "macro_f1", "precision", "recall", "f1", "roc_auc", "average_precision"), 0.1) | {"brier": 0.5}
    status, extra, details = case.check()
    assert status == "pass", details
    model = {name: value["model"] for name, value in extra["metrics"].items()}
    assert model == {"accuracy": 0.75, "precision": 0.666667, "recall": 0.666667, "f1": 0.666667,  # 4 / (4 + 1 + 1)
                     "macro_f1": 0.733333,  # classe 1: 2/3; classe 0: 8 / (8 + 1 + 1)
                     "roc_auc": 0.9, "average_precision": 0.866667,
                     "brier": 0.15}  # (.01 + .04 + .36 + .49 + .16 + .09 + .04 + .01) / 8
    assert extra["confusion"] == {"tp": 20, "fp": 10, "fn": 10, "tn": 40}
    assert (extra["only_model_right"], extra["only_baseline_right"]) == (20, 10)  # giusti solo 1 e 7; solo il 3 per la baseline
    assert extra["metrics"]["f1"]["baseline"] == 0.4 and extra["metrics"]["roc_auc"]["baseline"] == 0.5
    assert len(extra["metrics_commit"]) == 40 and extra["metrics_changes"] == 1


def test_positive_class_changes_the_result(case):
    case.spec.update(positive="0", thresholds={"recall": 0.5, "precision": 0.5}, primary="recall", over_baseline=0)
    case.write("base.csv", YS, [1] * 80)
    _, extra, _ = case.check()
    assert extra["metrics"]["recall"]["model"] == 0.8 and extra["metrics"]["precision"]["model"] == 0.8  # 4 / 5


def test_regression_by_hand(case):
    case.spec = {"task": "regression", "min_examples": 10, "primary": "mae", "over_baseline": 0.1,
                 "thresholds": {"mae": 0.6, "rmse": 1, "r2": 0.1}}
    case.write("model.csv", [1, 2, 3, 4] * 10, [1, 2, 5, 4] * 10)
    case.write("base.csv", [1, 2, 3, 4] * 10, [2.5] * 40)
    status, extra, details = case.check()
    assert status == "pass", details
    # errori 0 0 2 0: mae 2/4, rmse √(4/4), r2 1 - 4/5 con somma dei quadrati 5; baseline: mae 1, r2 0
    assert {n: v["model"] for n, v in extra["metrics"].items()} == {"mae": 0.5, "rmse": 1.0, "r2": 0.2}
    assert extra["metrics"]["mae"]["baseline"] == 1.0 and extra["metrics"]["r2"]["baseline"] == 0.0


def test_constant_regression_target_is_not_run(case):
    case.spec = {"task": "regression", "min_examples": 10, "primary": "r2", "over_baseline": 0.1, "thresholds": {"r2": 0.1}}
    case.write("model.csv", [2] * 12, [1, 2, 3] * 4)
    case.write("base.csv", [2] * 12, [1] * 12)
    assert case.check()[0] == "not_run"


# ---------------------------------------------------------------- classe rara, assente, pochi esempi

def test_rare_class_never_found_fails(case):
    """Accuratezza 0,99 e ROC AUC alta non bastano se il modello non trova nessun positivo."""
    y = [1] * 10 + [0] * 990
    case.write("model.csv", y, [0] * 1000, [0.4] * 10 + [0.1] * 990)
    case.write("base.csv", y, [0] * 1000, [0.1] * 1000)
    case.spec.update(primary="average_precision", thresholds={"accuracy": 0.9, "average_precision": 0.5})
    status, extra, details = case.check()
    assert status == "fail" and extra["metrics"]["accuracy"]["model"] == 0.99
    assert "EVAL_BELOW_THRESHOLD" in codes(details)


@pytest.mark.parametrize("thresholds,primary", [({"accuracy": 0.9}, "accuracy"), ({"roc_auc": 0.9, "precision": 0.5}, "roc_auc")])
def test_metrics_blind_to_the_rare_class_are_refused(case, thresholds, primary):
    case.spec.update(thresholds=thresholds, primary=primary)
    with pytest.raises(AvtError) as caught:
        case.check()
    assert caught.value.code == "INPUT_INVALID"


@pytest.mark.parametrize("y", [[0] * 80, [1] * 80])
def test_one_class_only_is_not_run(case, y):
    case.write("model.csv", y, PS, SS)
    case.write("base.csv", y, PS, SS)
    status, _, details = case.check()
    assert status == "not_run" and codes(details) >= {"NOT_ENOUGH_DATA"}


def test_few_examples_are_not_run(case):
    case.spec["min_examples"] = 31  # i positivi sono 30
    status, _, details = case.check()
    assert status == "not_run" and "NOT_ENOUGH_DATA" in codes(details)


def test_no_positive_predicted_makes_precision_undefined(case):
    case.spec["thresholds"]["precision"] = 0.5
    case.write("model.csv", YS, [0] * 80, SS)
    status, extra, _ = case.check()
    assert status == "fail" and extra["metrics"]["precision"]["model"] is None


# ---------------------------------------------------------------- baseline

def test_below_baseline(case):
    case.spec["over_baseline"] = 0.3  # 0.667 contro 0.4: il margine è 0.267
    status, _, details = case.check()
    assert status == "fail" and codes(details) >= {"BELOW_BASELINE"}


def test_equal_to_baseline_is_not_better(case):
    case.spec["over_baseline"] = 0
    case.write("base.csv", YS, PS, SS)
    status, _, details = case.check()
    assert status == "fail" and "BELOW_BASELINE" in codes(details)


def test_lower_is_better_for_errors(case):
    case.spec.update(primary="brier", thresholds={"brier": 0.2, "recall": 0.1}, over_baseline=0.05)
    assert case.check()[0] == "pass"  # 0.15 contro 0.25
    case.spec["thresholds"]["brier"] = 0.1
    assert case.check()[0] == "fail"


def test_baseline_on_other_examples_is_not_run(case):
    case.write("base.csv", YS, PS, SS, ids=range(1, 81))
    status, extra, details = case.check()
    assert status == "not_run" and "EXAMPLES_DIFFER" in codes(details) and extra["metrics"] == {}


def test_baseline_with_other_answers_is_not_run(case):
    case.write("base.csv", [0, *YS[1:]], PS, SS)
    status, _, details = case.check()
    assert status == "not_run" and "EXAMPLES_DIFFER" in codes(details)


def test_baseline_in_another_order_is_the_same(case):
    case.write("base.csv", YS[::-1], BS[::-1], SS[::-1], ids=range(79, -1, -1))
    assert "EXAMPLES_DIFFER" not in codes(case.check()[2])


def test_the_same_file_twice_is_refused(case):
    for options in ({"baseline": "model.csv"}, {"repeat": "./model.csv"}):
        with pytest.raises(AvtError) as caught:
            case.check(**options)
        assert caught.value.code == "ARGS_INVALID"


# ---------------------------------------------------------------- metriche fissate prima

def test_metrics_changed_after_the_commit(case):
    case.commit()
    case.spec["thresholds"]["f1"] = 0.1
    case.save()
    status, extra, details = case.check(commit=False)
    assert status == "fail" and codes(details) == {"METRICS_NOT_FIXED"} and extra["metrics"] == {}


def test_a_change_hidden_from_git_status_is_seen(case):
    case.commit()
    case.git("update-index", "--assume-unchanged", "metrics.yaml")
    case.spec["thresholds"]["f1"] = 0.1
    case.save()
    assert codes(case.check(commit=False)[2]) == {"METRICS_NOT_FIXED"}


def test_staged_or_untracked_metrics_are_not_fixed(case):
    """Mai in un commit: non è dimostrato che siano cambiate, ma nemmeno che fossero fissate."""
    def refused():
        status, _, details = case.check(commit=False)
        assert status == "not_run" and codes(details) == {"METRICS_NOT_FIXED"}, details
    case.save()
    refused()  # nessun repository
    case.git("init", "-q")
    refused()  # nessun commit
    case.git("add", "metrics.yaml")
    refused()
    case.git("commit", "-q", "--allow-empty", "--only", "-m", "altro")
    refused()


def test_line_endings_are_not_a_change(case):
    case.commit()
    path = case.root / "metrics.yaml"
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert case.check(commit=False)[0] == "pass"


def test_later_changes_are_counted(case):
    assert "METRICS_CHANGED" not in codes(case.check()[2])
    case.spec["thresholds"]["f1"] = 0.5
    status, extra, details = case.check()
    assert status == "pass" and extra["metrics_changes"] == 2 and "METRICS_CHANGED" in codes(details)


def test_a_renamed_file_keeps_its_history(case):
    case.commit()
    case.spec["thresholds"]["f1"] = 0.5
    case.commit()
    case.git("mv", "metrics.yaml", "nuove.yaml")
    case.git("commit", "-qm", "nome")
    for path in case.root.glob("*.csv"):
        os.utime(path)
    _, extra, details = case.check(commit=False, metrics="nuove.yaml")
    assert extra["metrics_changes"] == 3 and "METRICS_CHANGED" in codes(details)


@pytest.mark.parametrize("old", ["model.csv", "again.csv"])
def test_thresholds_chosen_after_the_result(case, old):
    """Il primo commit del file è successivo alle predizioni: le soglie potevano già tenerne conto."""
    case.write("again.csv", YS, PS, SS)
    case.commit()
    os.utime(case.root / old, (time.time() - 60,) * 2)
    status, extra, details = case.check(commit=False, repeat="again.csv")
    assert status == "not_run" and codes(details) == {"METRICS_NOT_FIXED"} and extra["metrics"] == {}
    assert old in details[0].where and "squash" in details[0].message


class Timeline:
    """Una storia git con date scelte. Le predizioni sono dell'istante 100."""

    def __init__(self, case):
        self.case, self.start = case, int(time.time()) - 100_000
        case.git("init", "-q", "-b", "main")
        (case.root / "altro.txt").write_text("a", encoding="utf-8")
        self.git(0, "add", "altro.txt")
        self.git(0, "commit", "-qm", "inizio")

    def git(self, at, *args, cwd=None):
        stamp = f"{self.start + at} +0000"
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args], check=True,
                       cwd=cwd or self.case.root, capture_output=True, env={**os.environ, "GIT_COMMITTER_DATE": stamp, "GIT_AUTHOR_DATE": stamp})

    def write(self, f1, name="metrics.yaml"):
        self.case.spec["thresholds"]["f1"] = f1
        (self.case.root / name).write_text(yaml.safe_dump(self.case.spec), encoding="utf-8")

    def commit(self, at, f1, name="metrics.yaml", *options):
        self.write(f1, name)
        self.git(at, "add", name)
        self.git(at, "commit", "-qm", f"soglia {f1}", *options)

    def check(self, root=None, metrics="metrics.yaml"):
        root = root or self.case.root
        for name in ("model.csv", "base.csv"):
            (root / name).write_bytes((self.case.root / name).read_bytes())
            os.utime(root / name, (self.start + 100,) * 2)
        status, extra, details = offlineeval.check(root, predictions="model.csv", baseline="base.csv", metrics=metrics)
        assert status == "pass" or codes(details) == {"METRICS_NOT_FIXED"}, details
        return status

    def clone(self, folder):
        self.git(500, "clone", "-q", self.case.root.as_uri(), str(folder))
        return folder


@pytest.fixture
def line(case):
    return Timeline(case)


def test_rebase_after_the_predictions(line):
    line.git(10, "checkout", "-qb", "lavoro")
    line.commit(50, 0.6)
    line.git(150, "checkout", "-q", "main")
    line.git(160, "commit", "-qm", "intanto", "--allow-empty")
    line.git(170, "checkout", "-q", "lavoro")
    line.git(200, "rebase", "-q", "main")
    assert line.check() == "pass"


def test_squash_after_the_predictions(line, tmp_path):
    line.git(10, "checkout", "-qb", "lavoro")
    line.commit(50, 0.6)
    line.git(150, "checkout", "-q", "main")
    line.git(200, "merge", "-q", "--squash", "lavoro")
    line.git(200, "commit", "-qm", "tutto insieme")
    line.git(210, "branch", "-qD", "lavoro")
    assert line.check() == "pass"
    assert line.check(line.clone(tmp_path / "clone")) == "not_run"  # lì si vede solo un commit successivo


def test_rename_or_new_message_after_the_predictions(line):
    line.commit(50, 0.6)
    line.git(200, "commit", "-q", "--amend", "-m", "messaggio più chiaro")
    assert line.check() == "pass"
    line.git(210, "mv", "metrics.yaml", "nuove.yaml")
    line.git(210, "commit", "-qm", "sposta")
    assert line.check(metrics="nuove.yaml") == "pass"


def test_another_version_on_another_branch_is_not_a_change(line, tmp_path):
    line.commit(5, 0.9)
    line.git(10, "worktree", "add", "-q", "-b", "lavoro", str(tmp_path / "altro"))
    line.write(0.6)
    (tmp_path / "altro/metrics.yaml").write_bytes((line.case.root / "metrics.yaml").read_bytes())
    line.git(50, "commit", "-qam", "soglia 0.6", cwd=tmp_path / "altro")
    assert line.check(tmp_path / "altro") == "pass"
    line.git(60, "checkout", "-q", "metrics.yaml")
    line.git(200, "merge", "-q", "--no-ff", "-m", "unione", "lavoro")  # qui, all'istante 100, c'era la versione di main
    assert line.check() == "pass"


def test_the_old_thresholds_of_old_predictions(line):
    """Le soglie sono cambiate per il modello successivo: le vecchie predizioni si rivalutano con le loro."""
    line.commit(50, 0.6)
    line.commit(200, 0.65)
    line.write(0.6)
    assert line.check() == "pass"


@pytest.mark.parametrize("name", ["metrics.yaml", "nuove.yaml"])
@pytest.mark.parametrize("options", [(), ("--amend",)])
def test_a_threshold_lowered_after_the_predictions(line, tmp_path, name, options):
    line.commit(50, 0.95)
    line.git(150, "mv", "metrics.yaml", name) if name != "metrics.yaml" else None
    line.write(0.6, name)
    if name == "metrics.yaml":
        assert line.check() == "fail"  # non ancora in un commit
    line.commit(200, 0.6, name, *options)
    found = line.check(metrics=name)
    assert found == ("not_run" if options and name != "metrics.yaml" else "fail")  # rinomina e amend insieme: nessuna traccia del nome
    assert line.check(line.clone(tmp_path / "clone"), name) == ("not_run" if options else "fail")


@pytest.mark.parametrize("back", ["commit", "rinomina", "amend", "reset", "disco"])
def test_going_back_to_a_lower_threshold_after_the_predictions(line, tmp_path, back):
    """La soglia bassa era in un commit prima delle predizioni, ma non era più quella in uso."""
    line.commit(10, 0.6)
    line.commit(50, 0.95, "metrics.yaml", *(["--amend"] if back == "amend" else []))
    if back == "commit":
        line.commit(200, 0.6)
        assert line.check(line.clone(tmp_path / "clone")) == "fail"  # senza reflog
    elif back == "amend":
        line.commit(200, 0.6, "metrics.yaml", "--amend")
    elif back == "reset":
        line.git(200, "reset", "-q", "--hard", "HEAD~1")
    elif back == "rinomina":
        line.git(200, "mv", "metrics.yaml", "nuove.yaml")
        line.commit(200, 0.6, "nuove.yaml")
        assert line.check(metrics="nuove.yaml") == "fail"
        return
    else:
        line.write(0.6)
    assert line.check() == "fail"


def test_thresholds_taken_from_another_model(line):
    line.commit(10, 0.6, "frodi.yaml")
    line.commit(50, 0.95)
    line.commit(200, 0.6)
    assert line.check() == "fail"


def test_a_commit_dated_after_the_predictions_proves_nothing(line):
    line.commit(101, 0.6)
    assert line.check() == "not_run"


def _merged(line, at):
    """Su `f` cambia `min_examples`, su `main` la soglia: il file finale nasce nel merge, all'istante `at`."""
    line.commit(10, 0.9)
    line.git(10, "checkout", "-qb", "f")
    line.case.spec["min_examples"] = 12
    line.commit(20, 0.9)
    line.git(20, "checkout", "-q", "main")
    line.case.spec["min_examples"] = 10
    line.commit(30, 0.6)
    line.git(at, "merge", "-q", "--no-edit", "f")


def test_metrics_born_in_a_merge(line, tmp_path):
    """`git log` non mostra i file di un merge se non glielo si chiede."""
    _merged(line, 40)
    assert line.check() == line.check(line.clone(tmp_path / "clone")) == "pass"
    line.commit(200, 0.5)
    assert line.check() == "fail"


def test_metrics_changed_by_a_later_merge(line):
    _merged(line, 200)
    assert line.check() == "fail"


def test_a_clone_without_contents(line, tmp_path):
    """Con --filter i contenuti mancano e git non segue il file: la storia non si vede, e lo si dice."""
    line.commit(20, 0.9)
    line.commit(50, 0.6)
    line.git(60, "config", "uploadpack.allowFilter", "true")

    line.git(500, "clone", "-q", "--filter=blob:none", line.case.root.as_uri(), str(tmp_path / "clone"))
    with pytest.raises(AvtError) as caught:
        line.check(tmp_path / "clone")
    assert (caught.value.code, caught.value.status) == ("HISTORY_INCOMPLETE", "not_run")


def test_metrics_of_a_project_in_a_subfolder(line):
    line.commit(50, 0.95)
    (line.case.root / "app").mkdir()
    line.commit(60, 0.6, "app/metrics.yaml")
    assert line.check(line.case.root / "app") == "pass"
    line.commit(200, 0.5, "app/metrics.yaml")
    assert line.check(line.case.root / "app") == "fail"


def test_an_old_baseline_is_fine(case):
    case.commit()
    os.utime(case.root / "base.csv", (time.time() - 9000,) * 2)
    assert case.check(commit=False)[0] == "pass"


def test_a_partial_clone_does_not_know(case, tmp_path):
    case.commit()
    case.commit()
    case.git("clone", "-q", "--depth", "1", case.root.as_uri(), str(tmp_path / "clone"))
    for name in ("model.csv", "base.csv"):
        (tmp_path / "clone" / name).write_bytes((case.root / name).read_bytes())
    with pytest.raises(AvtError) as caught:
        offlineeval.check(tmp_path / "clone", predictions="model.csv", baseline="base.csv", metrics="metrics.yaml")
    assert (caught.value.code, caught.value.status) == ("HISTORY_INCOMPLETE", "not_run")


def test_a_threshold_written_twice_is_refused(case):
    case.commit()
    (case.root / "metrics.yaml").write_text("task: classification\nclasses: ['0', '1']\npositive: '1'\nprimary: f1\nover_baseline: 0\n"
                                            "thresholds:\n  f1: 0.95\n  f1: 0.1\n", encoding="utf-8")
    case.git("commit", "-qam", "metriche")
    os.utime(case.root / "model.csv")
    with pytest.raises(AvtError) as caught:
        case.check(commit=False)
    assert caught.value.code == "INPUT_INVALID" and "riga 8" in caught.value.message


# ---------------------------------------------------------------- vantaggio o caso

def paired(case, positives, negatives):
    """Predizioni da gruppi (quanti, modello, baseline)."""
    y, model, base = [], [], []
    for expected, groups in ((1, positives), (0, negatives)):
        for count, one, two in groups:
            y += [expected] * count
            model += [one] * count
            base += [two] * count
    case.write("model.csv", y, model)
    case.write("base.csv", y, base)


@pytest.mark.parametrize("primary", ["f1", "recall", "accuracy", "macro_f1"])
def test_a_small_lead_is_not_a_win(case, primary):
    """12 contro 9 su mille: con la moneta capita due volte su tre."""
    paired(case, [(12, 1, 0), (9, 0, 1), (79, 1, 1)], [(900, 0, 0)])
    case.spec.update(primary=primary, over_baseline=0, thresholds={"recall": 0.5, primary: 0.5})
    status, extra, details = case.check()
    assert status == "not_run" and "BASELINE_NOT_DISTINGUISHED" in codes(details)
    assert extra["baseline_chance"] == pytest.approx(0.6636, abs=1e-4)
    paired(case, [(40, 1, 0), (9, 0, 1), (51, 1, 1)], [(900, 0, 0)])
    status, extra, details = case.check()
    assert status == "pass" and extra["baseline_chance"] < 0.001, details


@pytest.mark.parametrize("primary", ["f1", "recall", "macro_f1"])
def test_beating_a_baseline_that_finds_nothing_proves_nothing(case, primary):
    """Un modello che tira a caso batte sempre "mai positivo": lì la metrica vale 0 per costruzione."""
    rng = random.Random(3)
    y = [int(i < 60) for i in range(200)]
    case.write("model.csv", y, [int(rng.random() < (0.35 if primary == "macro_f1" else 0.6)) for _ in y])
    case.write("base.csv", y, [0] * 200)
    case.spec.update(primary=primary, over_baseline=0, thresholds={"recall": 0.1, primary: 0.1})
    status, extra, details = case.check()
    message = next(d.message for d in details if d.code == "BASELINE_NOT_DISTINGUISHED")
    assert status == "not_run" and "baseline" in message and extra["baseline_chance"] is None
    # la via d'uscita del messaggio: contro una baseline che qualche positivo lo trova, il caso perde e un modello vero vince
    simple = [int(rng.random() < 0.3) for _ in y] if primary == "macro_f1" else [1] * 200
    case.write("base.csv", y, simple)
    if primary != "recall":  # nel richiamo "sempre positivo" vale 1 e non si batte
        assert case.check()[0] != "pass"
        case.write("model.csv", y, [v if i % 12 else 1 - v for i, v in enumerate(y)])
        assert case.check()[0] == "pass"


def test_the_mean_is_a_fair_baseline_for_a_regression(case):
    """Predire la media dà r2 = 0: lì lo zero è una baseline vera."""
    rng = random.Random(4)
    y = [round(rng.gauss(0, 10), 3) for _ in range(200)]
    case.spec = {"task": "regression", "primary": "r2", "over_baseline": 0, "thresholds": {"r2": 0.1}}
    case.write("model.csv", y, [v + rng.gauss(0, 3) for v in y])
    case.write("base.csv", y, [sum(y) / 200] * 200)
    status, extra, _ = case.check()
    assert status == "pass" and extra["metrics"]["r2"]["baseline"] == 0


def test_five_differences_never_prove_anything(case):
    paired(case, [(5, 1, 0), (30, 1, 1)], [(60, 0, 0)])
    case.spec.update(over_baseline=0)
    assert "BASELINE_NOT_DISTINGUISHED" in codes(case.check()[2])


def test_a_rare_class_model_with_more_false_alarms_than_hits(case):
    """Contro una regola che trova poco della classe rara: l'F1 migliora anche se gli esempi giusti diminuiscono."""
    paired(case, [(2, 1, 1), (58, 1, 0), (20, 0, 0)], [(90, 1, 0), (9830, 0, 0)])
    case.spec.update(thresholds={"f1": 0.3})
    status, extra, details = case.check()
    assert status == "pass" and extra["only_model_right"] < extra["only_baseline_right"], details


@pytest.mark.parametrize("primary", ["mae", "rmse", "r2"])
def test_regression_lead(case, primary):
    rng = random.Random(3)
    y = [rng.gauss(0, 10) for _ in range(300)]
    base = [v + rng.gauss(0, 5) for v in y]
    case.spec = {"task": "regression", "primary": primary, "over_baseline": 0, "thresholds": {"mae": 9, primary: 0.1 if primary == "r2" else 9}}
    for spread, expected in ((3, "pass"), (4.95, "not_run")):
        case.write("base.csv", y, base)
        case.write("model.csv", y, [v + rng.gauss(0, spread) for v in y])
        status, extra, details = case.check()
        assert status == expected or "BELOW_BASELINE" in codes(details), (extra, details)


def test_ranking_leads_are_declared_unverified(case):
    case.spec.update(primary="roc_auc", thresholds={"roc_auc": 0.8, "recall": 0.5}, over_baseline=0.1)
    status, extra, details = case.check(repeat=None)
    assert status == "pass" and extra["baseline_chance"] is None
    assert any(d.code == "NOT_COMPARED" and "roc_auc" in d.message for d in details)


def test_chance_against_the_whole_binomial():
    for n in (6, 7, 21, 40):
        for k in range(n + 1):
            exact = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(k, n - k) + 1)) / 2 ** n)
            assert offlineeval.chance([1.0] * k + [-1.0] * (n - k) + [0.0] * 5) == pytest.approx(exact)
    assert offlineeval.chance([1.0] * 500_000 + [-1.0] * 500_000) == pytest.approx(1)
    assert offlineeval.chance([1.0] * 501_500 + [-1.0] * 498_500) == pytest.approx(math.erfc(3 / math.sqrt(2)), rel=0.02)


def test_chance_against_every_swap():
    """Differenze di peso diverso: contro il conto di tutti gli scambi possibili."""
    rng = random.Random(5)
    for _ in range(6):
        gains = [rng.uniform(-0.6, 1) for _ in range(14)]
        seen, total = abs(sum(gains)), 0
        for mask in range(1 << 14):
            total += abs(sum(g if mask >> i & 1 else -g for i, g in enumerate(gains))) >= seen - 1e-12
        assert offlineeval.chance(gains) == pytest.approx(total / (1 << 14), abs=0.02)


def test_gains_add_up_to_the_metric():
    """Il test guarda la metrica principale, non un'altra: la somma dei vantaggi per esempio è il miglioramento."""
    rng = random.Random(11)
    for classes in (["0", "1"], ["a", "b", "c"]):
        for name in ("accuracy", "precision", "recall", "f1", "macro_f1"):
            spec = offlineeval._Spec("classification", name, 0, {name: 0.1}, classes=classes, positive=classes[1])
            for _ in range(20):
                y = classes * 5 + rng.choices(classes, k=60)
                one, two = ([(e, rng.choice([e, rng.choice(classes)]), None) for e in y] for _ in range(2))
                gain = offlineeval.measure(one, spec)[name] - offlineeval.measure(two, spec)[name]
                assert sum(offlineeval._gains(one, two, spec)) == pytest.approx(gain, abs=1e-9)


# ---------------------------------------------------------------- riproducibilità

def test_repeat(case):
    assert "NOT_COMPARED" in codes(case.check()[2])
    case.write("again.csv", YS, PS, SS)
    status, extra, details = case.check(repeat="again.csv")
    assert status == "pass" and extra["repeat"] == {"different": 0} and "NOT_COMPARED" not in codes(details)
    case.write("again.csv", YS, PS, [0.9001, *SS[1:]])
    status, extra, details = case.check(repeat="again.csv")
    assert status == "fail" and "NOT_REPRODUCIBLE" in codes(details) and extra["repeat"] == {"different": 1}
    case.spec["repeat_tolerance"] = 0.001
    assert case.check(repeat="again.csv")[0] == "pass"
    case.write("again.csv", YS, [0, *PS[1:]], SS)
    assert case.check(repeat="again.csv")[0] == "fail"


def test_a_tolerance_that_accepts_everything_is_refused(case):
    """In una regressione il massimo è un centesimo della deviazione standard dei risultati attesi."""
    y = [float(i) for i in range(40)]  # deviazione standard 11,54
    case.spec = {"task": "regression", "primary": "mae", "over_baseline": 0, "thresholds": {"mae": 9}, "repeat_tolerance": 0.11}
    case.write("model.csv", y, [v + 0.1 for v in y])
    case.write("again.csv", y, [v + 0.2 for v in y])
    case.write("base.csv", y, [20] * 40)
    assert case.check(repeat="again.csv")[0] == "pass"
    case.spec["repeat_tolerance"] = 0.12
    with pytest.raises(AvtError) as caught:
        case.check(repeat="again.csv")
    assert caught.value.code == "INPUT_INVALID" and "repeat_tolerance" in caught.value.message


# ---------------------------------------------------------------- ingressi

@pytest.mark.parametrize("change", [
    {"task": "ranking"}, {"classes": ["0"]}, {"classes": ["0", "0"]}, {"classes": [True, False]}, {"positive": "2"}, {"positive": None},
    {"primary": "recall"}, {"primary": "gini"}, {"over_baseline": -1}, {"over_baseline": None}, {"thresholds": {}},
    {"thresholds": {"f1": 0}}, {"thresholds": {"f1": 1.2}}, {"thresholds": {"f1": "0.5"}}, {"thresholds": {"f1": 0.5, "mae": 1}},
    {"min_examples": 0}, {"min_examples": 9}, {"soglia": 1}, {"repeat_tolerance": -1}, {"repeat_tolerance": 0.02}])
def test_metrics_file_is_strict(case, change):
    case.spec.update(change)
    case.spec = {k: v for k, v in case.spec.items() if v is not None}
    with pytest.raises(AvtError) as caught:
        case.check()
    assert caught.value.code == "INPUT_INVALID"


@pytest.mark.parametrize("row", ["80,1,1.0,0.5", "80,1,,0.5", "80,,1,0.5", ",1,1,0.5", "7,0,0,0.1", '80,1,1,"0,5"', "80,1,1,NaN", "80,1,1,"])
def test_a_bad_row_is_refused(case, row):
    """Una riga senza predizione non si scarta, e `1.0` non è la classe `1`."""
    case.spec.update(primary="average_precision", thresholds={"average_precision": 0.1})
    with open(case.root / "model.csv", "a", encoding="utf-8") as handle:
        handle.write(row + "\n")
    with pytest.raises(AvtError) as caught:
        case.check()
    assert caught.value.code in ("INPUT_INVALID", "KEY_DUPLICATE") and "model.csv:82" in caught.value.message


def test_brier_needs_probabilities(case):
    case.spec["thresholds"]["brier"] = 0.5
    case.write("model.csv", YS, PS, [s * 10 for s in SS])
    with pytest.raises(AvtError) as caught:
        case.check()
    assert caught.value.code == "INPUT_INVALID"


def test_missing_columns(case):
    case.write("model.csv", YS, PS, header="id,expected,previsto")
    with pytest.raises(AvtError) as caught:
        case.check()
    assert caught.value.code == "INPUT_INVALID" and "predicted" in caught.value.message


def test_score_is_required_only_where_a_metric_uses_it(case):
    case.write("base.csv", YS, BS)
    case.spec.update(thresholds={"f1": 0.6, "roc_auc": 0.8})
    status, extra, _ = case.check()
    assert status == "pass" and extra["metrics"]["roc_auc"] == {"model": 0.9, "baseline": None, "threshold": 0.8}
    case.spec["primary"] = "roc_auc"
    with pytest.raises(AvtError) as caught:
        case.check()
    assert "base.csv" in caught.value.message and "score" in caught.value.message


def test_empty_predictions_are_not_run(case):
    case.write("model.csv", [], [])
    status, _, details = case.check()
    assert status == "not_run"


def test_script(case, run_script):
    case.commit()
    args = ["--predictions", "model.csv", "--baseline", "base.csv", "--metrics", "metrics.yaml"]
    code, data = run_script(SCRIPT, *args)
    assert code == 0 and data["metrics"]["f1"]["model"] == 0.666667, data
    case.write("model.csv", YS, [0] * 80, SS)
    code, data = run_script(SCRIPT, *args)
    assert code == 1, data
