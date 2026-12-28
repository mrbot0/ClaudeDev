"""Fughe tra addestramento e prova (S6)."""
import random
import time
import unicodedata

import pytest

from avt import leakage
from avt.errors import AvtError

SCRIPT = "skills/ml-engineering/scripts/leakage-check.py"
HEADER = ["id", "cliente", "giorno", "eta", "saldo", "esito"]


def table(start, n, day="2026-01", seed=0):
    """Righe senza fughe: `esito` è casuale."""
    rng = random.Random(seed + start)
    return [[str(i), f"c{i}", f"{day}-{1 + i % 28:02d}", str(rng.randint(18, 80)), f"{rng.random() * 1000:.4f}",
             str(rng.randint(0, 1))] for i in range(start, start + n)]


class Parts:
    def __init__(self, root):
        self.root = root
        self.train, self.test = table(0, 300), table(1000, 100, "2026-02")

    def write(self, name, rows, header=HEADER):
        (self.root / name).write_text("\n".join(",".join(r) for r in [header, *rows]) + "\n", encoding="utf-8")

    def check(self, **options):
        self.write("train.csv", self.train)
        self.write("test.csv", self.test)
        options = {"keys": ["id"], "groups": ["cliente"], "times": "giorno", **options}
        return leakage.check(self.root, train="train.csv", test="test.csv", target="esito", **options)


@pytest.fixture
def parts(project_root):
    return Parts(project_root)


def test_a_file_without_header_shows_no_value(parts, project_root):
    parts.write("train.csv", parts.train)
    parts.write("test.csv", [], ["1000", "Mario Rossi", "mario@example.com", "RSSMRA80A01H501U", "si"])
    with pytest.raises(AvtError) as caught:
        leakage.check(project_root, train="train.csv", test="test.csv", target="esito", keys=["id"], groups=["cliente"], times="giorno")
    assert "intestazione" in caught.value.message and "saldo" in caught.value.message
    assert not any(value in caught.value.message for value in ("Mario", "mario", "RSSMRA"))


def test_a_column_of_a_longer_key_is_not_a_key(project_root):
    """Vendite per negozio e giorno, divise bene per data: `negozio` da solo si ripete, e il messaggio lo dice."""
    def rows(days):
        return "negozio,giorno,vendite\n" + "".join(f"N{shop},2026-{day},{shop * 7 + n}\n" for n, day in enumerate(days) for shop in range(40))
    (project_root / "a.csv").write_text(rows([f"01-{d:02}" for d in range(1, 29)]), encoding="utf-8")
    (project_root / "b.csv").write_text(rows([f"02-{d:02}" for d in range(1, 11)]), encoding="utf-8")
    status, _, details = leakage.check(project_root, train="a.csv", test="b.csv", target="vendite", keys=["negozio"], groups=[], times="giorno")
    assert status == "fail" and any("da sola non identifica l'esempio" in d.message for d in details)


def errors(details):
    return [d for d in details if d.severity == "error"]


def codes(details):
    return {d.code for d in details}


def suspected(details, severity="warning"):
    """I messaggi di fuga di quella gravità."""
    return " ".join(d.message for d in details if d.code == "LEAKAGE_SUSPECTED" and d.severity == severity)


def test_clean_split_passes_and_says_what_it_cannot_see(parts):
    status, extra, details = parts.check()
    assert status == "pass", details
    assert extra["rows"] == {"train": 300, "test": 100}
    assert "PREPROCESSING_NOT_CHECKED" in codes(details)


def test_same_rows_in_another_order(parts):
    parts.test[:10] = list(reversed(parts.train[50:60]))
    status, extra, details = parts.check(keys=[], groups=[], times=None)
    assert status == "fail" and codes(errors(details)) == {"LEAKAGE_SUSPECTED"}
    assert extra["shared_rows"] == {"train/test": 10}


def test_columns_in_another_order(parts):
    moved = [r[1:] + r[:1] for r in parts.train[:5]]
    parts.write("train.csv", parts.train)
    parts.write("test.csv", moved, HEADER[1:] + HEADER[:1])
    status, extra, _ = leakage.check(parts.root, train="train.csv", test="test.csv", target="esito", keys=[], groups=[], times=None)
    assert status == "fail" and extra["shared_rows"] == {"train/test": 5}


def test_shared_key(parts):
    parts.test[0][0] = "7.0"  # pandas scrive così gli interi di una colonna con vuoti
    status, _, details = parts.check()
    assert status == "fail" and "`id`" in errors(details)[0].message and "c7" not in str(details)


def test_shared_group(parts):
    parts.test[0][1] = " c5"
    status, _, details = parts.check()
    assert status == "fail" and "`cliente`" in errors(details)[0].message


@pytest.mark.parametrize("one,two", [("Perù 5", unicodedata.normalize("NFD", "Perù 5")), ("C  5", "C 5"), ("C\u00a05", " C 5 ")])
def test_the_same_key_written_in_another_way(parts, one, two):
    parts.train[0][0], parts.test[0][0] = one, two
    assert parts.check()[0] == "fail"


@pytest.mark.parametrize("one,two", [("0035g00000XkAbC", "0035g00000XkABC"), ("C 5", "C5")])
def test_keys_that_only_look_alike_are_a_warning(parts, one, two):
    """Gli id di 15 caratteri distinguono le maiuscole: `AbC` e `ABC` sono due record."""
    parts.train[0][0], parts.test[0][0] = one, two
    status, _, details = parts.check()
    assert status == "pass" and "`id`" in suspected(details)


def test_same_example_with_a_new_key_is_a_warning(parts):
    parts.test[0] = ["9999", "c9999", *parts.train[0][2:]]
    status, _, details = parts.check(times=None, groups=[], ignore=["cliente"])
    assert status == "pass" and any(d.code == "LEAKAGE_SUSPECTED" and d.severity == "warning" for d in details)


def test_test_set_is_a_copy_with_new_keys(parts):
    parts.test = [[f"n{i}", f"n{i}", *r[2:]] for i, r in enumerate(parts.train[:100])]
    status, extra, details = parts.check(groups=[], times=None, ignore=["cliente"])
    assert status == "fail" and "100 righe di test su 100" in suspected(details, "error")
    assert extra["shared_examples"] == {"train/test": 100}


def test_few_possible_values_repeat_everywhere(parts):
    """Sesso, area e fascia: gli stessi esempi tornano nelle due parti e dentro la prova. Non è una copia."""
    rng = random.Random(1)

    def rows(name, n):
        return [[f"{name}{i}", rng.choice("MF"), rng.choice("NSC"), str(rng.randint(1, 9)), "x", str(rng.randint(0, 1))] for i in range(n)]
    for sizes in ((3000, 200), (300, 300), (200, 3000)):
        parts.train, parts.test = rows("a", sizes[0]), rows("b", sizes[1])
        status, _, details = parts.check(groups=[], times=None)
        assert status == "pass" and "uguali" in suspected(details), details
        status, _, details = parts.check(keys=[], groups=[], times=None, ignore=["id"])  # senza chiave: righe intere
        assert status == "pass" and suspected(details), details


def test_ignored_column_does_not_hide_a_shared_row(parts):
    parts.test[0] = [*parts.train[0][:4], "9.9999", parts.train[0][5]]
    assert parts.check(keys=[], groups=[], times=None)[0] == "pass"
    assert parts.check(keys=[], groups=[], times=None, ignore=["saldo"])[0] == "fail"


def test_training_after_test(parts):
    parts.train[3][2] = "2026-02-20"
    status, _, details = parts.check()
    assert status == "fail" and "`giorno`" in errors(details)[0].message


def test_same_day_is_a_warning(parts):
    parts.train[3][2] = "2026-02-01"
    status, _, details = parts.check()
    assert status == "pass" and any(d.code == "LEAKAGE_SUSPECTED" and d.severity == "warning" for d in details)


@pytest.mark.parametrize("value", ["20/02/2026", "1771545600", "", "2026-02-20T10:00:00", "NULL"])
def test_unreadable_dates_are_not_a_pass(parts, value):
    parts.train[3][2] = value
    status, _, details = parts.check()
    assert status == "not_run" and "DATE_UNCLEAR" in codes(details)


def test_missing_key_is_not_a_pass(parts):
    parts.train[3][0] = ""
    parts.test[3][0] = "NULL"
    status, _, details = parts.check()
    assert status == "not_run" and "NOT_COMPARED" in codes(details) and not errors(details)


def test_checks_not_asked_are_declared(parts):
    _, _, details = parts.check(keys=[], groups=[], times=None)
    assert sum(d.code == "NOT_COMPARED" for d in details) == 3


# ---------------------------------------------------------------- una colonna determina il risultato

def determined(parts, column):
    """`column(esito, i)` dà il valore di una colonna in più. Ritorna lo stato e i messaggi d'errore."""
    header = [*HEADER, "extra"]
    for name, rows in (("train.csv", parts.train), ("test.csv", parts.test)):
        parts.write(name, [[*r, column(r[5], i)] for i, r in enumerate(rows)], header)
    status, _, details = leakage.check(parts.root, train="train.csv", test="test.csv", target="esito", keys=["id"],
                                       groups=["cliente"], times="giorno")
    return status, " ".join(d.message for d in errors(details))


@pytest.mark.parametrize("column", [
    lambda y, i: "chiuso" if y == "1" else "aperto",                  # categoria
    lambda y, i: f"{'a' if y == '1' else 'b'}{i % 40}",               # più categorie, ognuna con un solo risultato
    lambda y, i: str(1000 + i) if y == "1" else str(-i),              # soglia su valori tutti diversi
    lambda y, i: f"2026-03-01T10:00:{i // 60:02d}.{i:06d}" if y == "1" else "",  # pieno solo se è successo
    lambda y, i: y, lambda y, i: "" if i == 7 else y])
def test_a_column_that_gives_the_answer(parts, column):
    status, message = determined(parts, column)
    assert status == "fail" and "`extra`" in message


@pytest.mark.parametrize("column", [
    lambda y, i: str(i), lambda y, i: f"u{i}", lambda y, i: "x", lambda y, i: "",
    lambda y, i: f"g{i // 2}" if i < 4 else f"u{i}"])                 # quasi tutti diversi: può essere un caso
def test_a_column_that_does_not(parts, column):
    assert determined(parts, column)[0] == "pass"


@pytest.mark.parametrize("column", [
    lambda y, i: "SI" if (y == "1") != (i == 7) else "NO",            # una riga su trecento sbagliata
    lambda y, i: "SI" if (y == "1") != (i == 0) else "NO",            # sbagliata proprio la prima
    lambda y, i: f"{(int(y) != (i == 7)) * 10 + i / 2000:.5f}"])  # soglia quasi esatta
def test_one_wrong_cell_does_not_hide_a_leak(parts, column):
    status, message = determined(parts, column)
    assert status == "pass" and "`extra`" not in message
    details = leakage.check(parts.root, train="train.csv", test="test.csv", target="esito", keys=["id"], groups=["cliente"],
                            times="giorno")[2]
    assert "`extra`" in suspected(details)


def test_the_result_written_with_other_digits(parts):
    assert "uguale al risultato" in determined(parts, lambda y, i: f"{y}.00")[1]


def test_a_common_class_is_not_agreement(parts):
    """Con una classe al 99,7% ogni colonna concorda col risultato quasi sempre."""
    for i, row in enumerate(parts.train):
        row[5] = "1" if i % 299 == 0 else "0"
    status, _, details = parts.check()
    assert status == "pass" and not suspected(details)


def numeric(parts, column, n=500, wrong=()):
    rng = random.Random(9)
    header = ["id", "x", "extra", "prezzo"]

    def rows(start, n):
        prices = [round(rng.uniform(10, 5000), 2) for _ in range(n)]
        return [[f"k{start + i}", str(rng.random()), "" if i in wrong else column(v), f"{v:.2f}"] for i, v in enumerate(prices)]
    parts.write("train.csv", rows(0, n), header)
    parts.write("test.csv", rows(9000, 50), header)
    return leakage.check(parts.root, train="train.csv", test="test.csv", target="prezzo", keys=["id"], groups=[], times=None)


@pytest.mark.parametrize("column,severity", [
    (lambda v: f"{v:.3f}", "error"), (lambda v: f"{v * 1.22:.4f}", "warning"), (lambda v: f"{-v / 7 + 3:.6f}", "warning")])
def test_a_numeric_result_in_another_form(parts, column, severity):
    status, _, details = numeric(parts, column)
    assert "`extra`" in suspected(details, severity) and status == ("fail" if severity == "error" else "pass")
    assert "`extra`" in suspected(numeric(parts, column, wrong=(3,))[2])  # una cella vuota
    assert "`extra`" in suspected(numeric(parts, column, n=3000)[2], severity)


def test_a_good_numeric_predictor_is_not_a_leak(parts):
    noise = random.Random(2)
    status, _, details = numeric(parts, lambda v: f"{v + noise.gauss(0, 150):.2f}", n=3000)
    assert status == "pass" and not suspected(details)


def test_few_repeated_values_are_not_a_proof(parts):
    """Una misura molto predittiva ma con eccezioni: i pochi valori ripetuti concordano, e non basta per bocciare."""
    rng = random.Random(8)
    header = ["id", "extra", "esito"]

    def rows(start, n):
        out = []
        for i in range(start, start + n):
            y = rng.randint(0, 1)
            out.append([f"k{i}", f"{y + rng.gauss(0, 0.2):.5f}", str(y)])
        return out
    parts.write("train.csv", rows(0, 4000), header)
    parts.write("test.csv", rows(9000, 500), header)
    status, _, details = leakage.check(parts.root, train="train.csv", test="test.csv", target="esito", keys=["id"], groups=[], times=None)
    assert status == "pass", details


# ---------------------------------------------------------------- dati onesti con righe che si ripetono

def patients(n, seed=5):
    """Cinque esami a persona; il risultato è della persona."""
    rng, out = random.Random(seed), []
    for p in range(n):
        y, born = str(int(rng.random() < 0.4)), f"19{rng.randint(30, 99)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
        out += [[f"e{p}-{e}", f"p{p}", born, f"{rng.gauss(5 + int(y), 2):.2f}", y] for e in range(5)]
    return out


PATIENT = ["id", "cliente", "nato_il", "valore", "esito"]


def test_an_attribute_of_the_person_is_not_a_leak(parts):
    rows = patients(300)
    parts.write("train.csv", rows[:1200], PATIENT)
    parts.write("test.csv", rows[1200:], PATIENT)
    options = {"train": "train.csv", "test": "test.csv", "target": "esito", "keys": ["id"], "times": None}
    status, _, details = leakage.check(parts.root, groups=["cliente"], **options)
    assert status == "pass" and not suspected(details), details
    status, _, details = leakage.check(parts.root, groups=[], ignore=["cliente"], **options)
    assert status == "fail" and "--group" in suspected(details, "error")  # senza il gruppo non si distingue: lo si dice


def test_few_groups_do_not_hide_a_leak(parts):
    """Dieci negozi e centinaia di righe ciascuno, con risultati diversi: le righe dello stesso negozio contano."""
    for row in (*parts.train, *parts.test):
        row[1] = f"c{int(row[0]) % 4}{'t' if int(row[0]) >= 1000 else ''}"
    status, message = determined(parts, lambda y, i: "chiuso" if y == "1" else "aperto")
    assert status == "fail" and "`extra`" in message


SITE = ["id", "sito", "misura", "citta", "extra", "guasto"]


def sites(parts, count, column, varies=False):
    """`count` siti da 60 righe; il guasto è fisso nel sito, o `varies`. Ritorna i messaggi sulla colonna in più, per gravità."""
    rng, rows = random.Random(count), []
    for s in range(count + 6):
        for i in range(60):
            y = rng.randint(0, 1) if varies else s % 2
            rows.append([f"e{s}-{i}", f"s{s}", f"{rng.gauss(5 + y, 2):.2f}", f"c{s}", column(y, s, rng), str(y)])
    parts.write("train.csv", rows[:count * 60], SITE)
    parts.write("test.csv", rows[count * 60:], SITE)
    status, _, details = leakage.check(parts.root, train="train.csv", test="test.csv", target="guasto", keys=["id"], groups=["sito"],
                                       times=None)
    others = [d.message for d in details if d.code == "LEAKAGE_SUSPECTED" and "`extra`" not in d.message]
    assert not others or count == 2, others  # la misura e la città non dicono nulla; con due siti ogni nome è una copia
    return status, suspected(details, "error"), suspected(details)


@pytest.mark.parametrize("count", [2, 8, 12, 16])
@pytest.mark.parametrize("column", [lambda y, s, rng: str(y), lambda y, s, rng: "ab"[y], lambda y, s, rng: f"{y}.0"])
def test_a_copy_of_the_result_is_said_even_with_few_groups(parts, count, column):
    """Dodici siti con un risultato fisso sono dodici prove: poche per un errore, non per tacere."""
    status, error, warning = sites(parts, count, column)
    assert status == "pass" and not error and f"prove indipendenti sono {count} " in warning


@pytest.mark.parametrize("column", [
    lambda y, s, rng: f"{'ab'[y]}{s % 4}",                    # più categorie, sempre concordi
    lambda y, s, rng: f"{y * 10 + rng.random():.4f}"])        # un punteggio che separa i risultati
def test_a_column_always_right_is_said_even_with_few_groups(parts, column):
    status, error, warning = sites(parts, 12, column)
    assert status == "pass" and not error and "prove indipendenti sono 12 " in warning


def test_with_enough_groups_it_is_an_error(parts):
    status, error, _ = sites(parts, 60, lambda y, s, rng: "ab"[y])
    assert status == "fail" and "`extra`" in error


@pytest.mark.parametrize("column", [
    lambda y, s, rng: f"r{s % 3}", lambda y, s, rng: str(1990 + s), lambda y, s, rng: rng.choice("ab"),
    lambda y, s, rng: f"p{s // 2}"])                          # regione, anno, rumore, coppie di siti con risultati diversi
def test_attributes_of_few_groups_are_not_said(parts, column):
    assert sites(parts, 12, column) == ("pass", "", "")


def test_a_different_result_for_every_group_is_not_a_copy(parts):
    """Trecento macchine, ognuna con la sua durata: ogni attributo che le distingue la "determina", e non dice nulla."""
    rng, rows = random.Random(2), []
    for s in range(320):
        born, life = f"2020-01-01T{s // 60:02d}:{s % 60:02d}", f"{rng.uniform(10, 5000):.3f}"
        rows += [[f"e{s}-{i}", f"s{s}", born, life] for i in range(5)]
    header = ["id", "sito", "installata", "durata"]
    parts.write("train.csv", rows[:1500], header)
    parts.write("test.csv", rows[1500:], header)
    status, _, details = leakage.check(parts.root, train="train.csv", test="test.csv", target="durata", keys=["id"], groups=["sito"],
                                       times=None)
    assert status == "pass" and not suspected(details), details


def test_the_order_of_the_rows_does_not_matter(parts):
    """Sessanta eccezioni su ottomila, tutte nelle prime mille righe, tutte in fondo o sparse: stesso esito."""
    rng, rows = random.Random(3), []
    for i in range(8000):
        y = rng.randint(0, 1)
        said = 1 - y if i < 60 else y
        rows.append([f"k{i}", str(said), f"{'ab'[said]}{i % 40}", f"{said * 10 + rng.random():.5f}", f"{rng.random():.5f}", str(y)])
    header = ["id", "copia", "categoria", "punteggio", "rumore", "esito"]
    parts.write("test.csv", [[f"t{i}", *r[1:4], f"{rng.random():.5f}", r[5]] for i, r in enumerate(rows[:50])], header)
    found = []
    for order in (rows, rows[::-1], sorted(rows, key=lambda r: r[5]), rng.sample(rows, len(rows))):
        parts.write("train.csv", order, header)
        details = leakage.check(parts.root, train="train.csv", test="test.csv", target="esito", keys=["id"], groups=[], times=None,
                                ignore=["punteggio"])[2]
        more = leakage.check(parts.root, train="train.csv", test="test.csv", target="esito", keys=["id"], groups=[], times=None,
                             ignore=["categoria"])[2]
        found.append(sorted(d.message for d in (*details, *more) if d.where == "train"))
    assert all(f"`{name}`" in str(found[0]) for name in ("copia", "categoria", "punteggio")) and "`rumore`" not in str(found[0])
    assert found[0] == found[1] == found[2] == found[3]


def test_a_straight_line_hidden_by_the_first_rows(parts):
    """Righe ordinate per prezzo: nelle prime mille l'arrotondamento copre la retta, nel resto no."""
    rng = random.Random(4)
    prices = [rng.uniform(0, 1) for _ in range(1000)] + [rng.uniform(0, 5000) for _ in range(5000)]
    header = ["id", "ivato", "prezzo"]
    rows = [[f"k{i}", f"{v * 1.22 + rng.gauss(0, 1):.4f}", f"{v:.4f}"] for i, v in enumerate(prices)]
    parts.write("test.csv", [["t1", "1", "7"]], header)
    for order in (rows, rows[::-1]):
        parts.write("train.csv", order, header)
        details = leakage.check(parts.root, train="train.csv", test="test.csv", target="prezzo", keys=["id"], groups=[], times=None)[2]
        assert "`ivato`" in suspected(details)


def test_a_person_seen_again_with_a_fixed_result_has_a_way_out(parts):
    """Stessi clienti nel tempo e risultato che non cambia: il messaggio dice di dividere anche per cliente, e così passa."""
    rng, header = random.Random(21), ["id", "cliente", "mese", "nato_il", "spesa", "moroso"]
    people = [(f"c{i}", f"19{rng.randint(30, 99)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}", int(rng.random() < 0.4))
              for i in range(300)]
    rows = [[f"{c}-{m}", c, f"2025-{m:02d}-01", born, f"{rng.gauss(100 + 20 * y, 30):.2f}", str(y)] for m in range(1, 13) for c, born, y in people]

    def check(train, test, groups):
        parts.write("train.csv", train, header)
        parts.write("test.csv", test, header)
        status, _, details = leakage.check(parts.root, train="train.csv", test="test.csv", target="moroso", keys=["id"], groups=groups,
                                           times="mese")
        return status, suspected(details, "error")
    status, message = check(rows[:2700], rows[2700:], [])
    assert status == "fail" and "`cliente`" in message and "--group" in message and "dividi anche" in message
    status, message = check(rows[:2700], rows[2700:], ["cliente"])
    assert status == "fail" and "il risultato non cambia mai" in message and "`nato_il`" not in message
    held = {c for c, _, _ in people[:60]}
    assert check([r for r in rows[:2700] if r[1] not in held], [r for r in rows[2700:] if r[1] in held], ["cliente"])[0] == "pass"


def test_a_group_whose_result_changes_may_be_split_by_date(parts):
    parts.test[0][1] = "c5"
    parts.train[6][1], parts.train[5][5], parts.train[6][5] = "c5", "0", "1"
    status, _, details = parts.check()
    assert status == "fail" and "togli --group" in suspected(details, "error")
    assert parts.check(groups=[], ignore=["cliente"])[0] == "pass"


def test_resampled_rare_class_is_not_a_leak(parts):
    """Ricampionare la classe rara sul solo addestramento è ammesso: copie della stessa riga non sono prove."""
    rng = random.Random(4)
    for i, row in enumerate(parts.train):
        row[5] = str(int(i % 10 == 0))
    rare = [r for r in parts.train if r[5] == "1"]
    parts.train += [[f"s{k}", *rng.choice(rare)[1:]] for k in range(270)]
    status, _, details = parts.check()
    assert status == "pass" and not suspected(details), details


def test_a_few_rows_recorded_twice_are_not_a_leak(parts):
    rng = random.Random(6)
    rows = [[f"h{i}", f"{rng.uniform(41, 42):.6f}", f"{rng.uniform(30, 200):.2f}", f"{rng.uniform(5e4, 5e5):.2f}"] for i in range(1200)]
    header = ["id", "lat", "mq", "prezzo"]
    again = [[f"d{k}", *r[1:]] for k, r in enumerate(rows[:4])]
    moved = [[f"m{k}", r[1], f"{k}", r[3]] for k, r in enumerate(rows[4:8])]  # registrate due volte con una misura corretta
    parts.write("train.csv", rows[:1000] + again + moved, header)
    parts.write("test.csv", rows[1000:], header)
    status, _, details = leakage.check(parts.root, train="train.csv", test="test.csv", target="prezzo", keys=["id"], groups=[], times=None)
    assert status == "pass" and not suspected(details), details


def test_rare_class_by_chance_is_not_a_leak(parts):
    for i, row in enumerate(parts.train):
        row[5] = "1" if i == 0 else "0"
    assert determined(parts, lambda y, i: f"g{i % 30}" if y == "0" else "unico")[0] == "pass"


def test_ignored_column(parts):
    parts.train = [[*r[:4], r[5] * 3, r[5]] for r in parts.train]
    parts.test = [[*r[:4], r[5] * 3, r[5]] for r in parts.test]
    assert parts.check()[0] == "fail"
    status, extra, _ = parts.check(ignore=["saldo"])
    assert status == "pass" and extra["ignored"] == ["saldo"]


def test_one_class_only_is_not_a_pass(parts):
    for row in parts.train:
        row[5] = "0"
    status, _, details = parts.check()
    assert status == "not_run" and "NOT_ENOUGH_DATA" in codes(details)


# ---------------------------------------------------------------- ingressi

def test_different_columns_or_missing_names(parts):
    parts.write("train.csv", parts.train)
    parts.write("test.csv", [r[1:] for r in parts.test], HEADER[1:])
    for keys, target in ((["cliente"], "esito"), (["manca"], "esito"), ([], "manca")):
        with pytest.raises(AvtError) as caught:
            leakage.check(parts.root, train="train.csv", test="test.csv", target=target, keys=keys, groups=[], times=None)
        assert caught.value.status in ("fail", "error")


def test_a_column_has_one_role(parts):
    with pytest.raises(AvtError) as caught:
        parts.check(keys=["esito"])
    assert caught.value.code == "ARGS_INVALID"


def test_empty_part_is_not_a_pass(parts):
    parts.test = []
    status, _, details = parts.check()
    assert status == "not_run" and "TABLE_EMPTY" in codes(details)


def test_validation_is_compared_with_both(parts):
    parts.write("val.csv", [parts.train[0], *table(5000, 20, "2026-01")])
    parts.train = [[*r[:2], "2025-12-01", *r[3:]] for r in parts.train]
    status, extra, details = parts.check(validation="val.csv")
    assert status == "fail" and "train e validation" in " ".join(d.message for d in errors(details))


@pytest.mark.parametrize("target", ["bilanciato", "raro", "numerico"])
def test_cost_is_linear_on_large_files(parts, target):
    def cost(n):
        parts.train, parts.test = table(0, n), table(10_000_000, n // 4, "2026-02")
        for i, row in enumerate(parts.train if target != "bilanciato" else []):
            row[5] = str(int(i % 199 == 0)) if target == "raro" else f"{i * 7919 % 100_003 / 7:.3f}"
        parts.write("train.csv", parts.train)
        parts.write("test.csv", parts.test)
        start = time.process_time()
        status, _, details = leakage.check(parts.root, train="train.csv", test="test.csv", target="esito", keys=["id"],
                                           groups=["cliente"], times="giorno")
        assert status == "pass", details
        return time.process_time() - start
    cost(1000)
    assert cost(80_000) < 12 * max(cost(20_000), 0.05)


def test_distinct_values_in_memory_have_a_cap(parts, monkeypatch):
    monkeypatch.setattr(leakage, "MAX_VALUES", 60)
    status, _, details = parts.check()
    assert status == "pass" and "COLUMN_NOT_COMPARED" in codes(details)


def test_script(parts, run_script):
    parts.check()
    args = ["--train", "train.csv", "--test", "test.csv", "--target", "esito", "--key", "id", "--group", "cliente", "--time", "giorno"]
    code, data = run_script(SCRIPT, *args)
    assert code == 0 and "Nessuna fuga visibile" in data["summary"], data
    sites(parts, 12, lambda y, s, rng: "ab"[y])
    code, data = run_script(SCRIPT, "--train", "train.csv", "--test", "test.csv", "--target", "guasto", "--key", "id", "--group", "sito")
    assert code == 0 and "Nessuna fuga visibile" not in data["summary"] and "1 sospett" in data["summary"], data
    parts.write("train.csv", parts.train)
    parts.write("test.csv", parts.train[:20])
    code, data = run_script(SCRIPT, *args)
    assert code == 1 and data["details"][0]["code"] == "LEAKAGE_SUSPECTED"
