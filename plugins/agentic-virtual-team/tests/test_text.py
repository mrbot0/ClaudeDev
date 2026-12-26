import pytest

from avt import findings, text
from avt.result import Detail


def _mixed(count, error_every=3):
    return [Detail(f"C{i}", "error" if i % error_every == 0 else "warning", f"m{i}", f"w{i}")
            for i in range(count)]


@pytest.mark.parametrize("error_every", [1, 3, 10 ** 6])
@pytest.mark.parametrize("count", [0, 999, 1000, 1001, 3000])
def test_capped_details_matches_cap_details(count, error_every):
    items = _mixed(count, error_every)
    errors = [d for d in items if d.severity == "error"]
    expected = items
    if count > 1000:  # la regola scritta per esteso: cap_details usa la stessa classe
        others = [d for d in items if d.severity != "error"]
        expected = (errors + others)[:1000] + [Detail(
            "DETAILS_TRUNCATED", "error" if len(errors) > 1000 else "warning",
            f"Mostrati 1000 rilievi su {count} (di cui {len(errors)} errori): "
            f"{count - 1000} omessi")]
    capped = text.CappedDetails()
    for item in items:
        capped.add(item)
    assert capped.result() == text.cap_details(items) == expected
    assert (capped.total, capped.error_total) == (count, len(errors))


def test_capped_details_memory_bound():
    capped = text.CappedDetails(3)
    capped.extend(_mixed(100, 2))
    capped.append(Detail("X", "error", "x"))
    assert capped.total == 101 and capped.error_total == 51
    assert len(capped.errors) == len(capped.others) == 3 and len(capped.ordered) <= 4


def test_capped_details_result_is_a_copy():
    capped = text.CappedDetails(3)
    capped.extend(_mixed(2))
    capped.result().clear()
    assert len(capped.result()) == 2


@pytest.mark.parametrize("count, last", [
    (0, None),
    (1000, None),
    (1001, "Mostrati 1000 rilievi su 1001 (di cui 0 errori): 1 omessi"),
    (1002, "Mostrati 1000 avvisi su 1002: 2 omessi"),
    (3000, "Mostrati 1000 avvisi su 3000: 2000 omessi"),
])
def test_finding_skips_capped_details_text(count, last):
    """I testi del riepilogo di `findings._Skips` restano quelli di prima di `CappedDetails`."""
    skips = findings._Skips()
    for i in range(count):
        skips.add(f"FND-{i:04d}.md", "motivo")
    expected = [Detail("FINDING_SKIPPED", "warning", "Rilievo saltato: motivo", f"FND-{i:04d}.md")
                for i in range(min(count, 1000))]
    if last is not None:
        expected.append(Detail("DETAILS_TRUNCATED", "warning", last))
    assert skips.details() == expected and skips.count == count
