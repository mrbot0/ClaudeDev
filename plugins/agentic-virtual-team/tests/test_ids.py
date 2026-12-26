import json
import multiprocessing
import os
from pathlib import Path

import pytest

from avt import (adr, archmodel, context, contracts, findings, ids, journal, ledger, openapi,
                 playwright, requirements, sources, trace, waveplan, waves)
from avt.errors import AvtError
from avt.ids import GENERAL_PREFIXES, ID_PATTERN, PROJECT_PREFIXES, next_id, parse_id
from avt.paths import general_memory


def test_sequence(project_root):
    assert next_id("DEC", project_root) == "DEC-0001"
    assert next_id("DEC", project_root) == "DEC-0002"
    assert next_id("RUL", project_root) == "RUL-0001"


def test_general_prefix_uses_general_memory(project_root):
    assert next_id("GLES", project_root) == "GLES-0001"
    assert next_id("GLES", project_root) == "GLES-0002"
    counter = general_memory() / "config" / "ids.json"
    assert json.loads(counter.read_text(encoding="utf-8")) == {"GLES": 2}
    assert not (project_root / ".team-memory" / "stato" / "ids.json").exists()


def test_unknown_prefix(project_root):
    with pytest.raises(AvtError) as exc:
        next_id("XYZ", project_root)
    assert exc.value.code == "PREFIX_UNKNOWN"


def test_prefix_sets():
    assert not (PROJECT_PREFIXES & GENERAL_PREFIXES)
    assert ID_PATTERN.match("DEC-0042")


def test_parse_id():
    assert parse_id("DEC-0042") == ("DEC", 42)
    assert parse_id("DEC-10000") == ("DEC", 10000)
    for bad in ("dec-0001", "DEC-42", "DEC0001", "DEC-0001x", ""):
        with pytest.raises(AvtError) as exc:
            parse_id(bad)
        assert exc.value.code == "ID_FORMAT"


def test_corrupt_counter_file(project_root):
    path = project_root / ".team-memory" / "stato" / "ids.json"
    path.parent.mkdir(parents=True)
    path.write_text("{non json", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        next_id("DEC", project_root)
    assert exc.value.code == "STATE_CORRUPT"


def test_more_than_9999(project_root):
    path = project_root / ".team-memory" / "stato" / "ids.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"DEC": 9999}), encoding="utf-8")
    assert next_id("DEC", project_root) == "DEC-10000"
    assert parse_id("DEC-10000") == ("DEC", 10000)


def _worker(root, general, n):
    os.environ["AVT_GENERAL_MEMORY"] = general
    from avt.ids import next_id as _next

    return [_next("BRD", Path(root)) for _ in range(n)]


def test_parallel_ids_unique(project_root):
    general = os.environ["AVT_GENERAL_MEMORY"]
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(6) as pool:
        results = pool.starmap(_worker, [(str(project_root), general, 20)] * 6)
    ids = [i for chunk in results for i in chunk]
    assert len(ids) == 120
    assert len(set(ids)) == 120
    assert sorted(ids) == [f"BRD-{n:04d}" for n in range(1, 121)]


def test_trailing_newline_rejected():
    for bad in ("DEC-0001\n", "DEC-0001\r\n"):
        with pytest.raises(AvtError) as e:
            parse_id(bad)
        assert e.value.code == "ID_FORMAT"
        assert ID_PATTERN.match(bad) is None
    assert parse_id("DEC-0001") == ("DEC", 1)


# ---------------------------------------------------------------- solo cifre ASCII (L5)

ARABIC = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
ID_REGEXES = [  # (regex, testo con cifre ASCII che la regex riconosce)
    (ids, "ID_PATTERN", "FND-1234"),
    (waves, "WAVE_ID", "W01"),
    (waves, "TASK_TITLE", "### W01-T02 — Titolo"),
    (findings, "_WAVE", "W01"),
    (findings, "_TASK", "W01-T02"),
    (findings, "_FND_FILE", "FND-1234.md"),
    (ledger, "_TASK_RE", "W01-T02"),
    (context, "_TASK_ID", "W01-T02"),
    (adr, "_REQUIREMENT", "REQ-0001"),
    (adr, "_ADR_FILE", "ADR-0001.md"),
    (requirements, "ID_RE", "REQ-0001"),
    (requirements, "_REQ_HEADING", "REQ-0001 — Titolo"),
    (trace, "_REF", "REQ-0001"),
    (sources, "_PART_RE", "SRC-0001 p.12"),
    (archmodel, "REQ_ID", "NFR-0001"),
    (openapi, "_REQ_ID", "NFR-0001"),
    (playwright, "_REQ_ID", "REQ-0001"),
]
# T8: queste trovano le citazioni in un testo e accettano ogni cifra, così l'ID sbagliato arriva
# al controllo che lo rifiuta invece di sparire
FINDERS = [
    (waves, "_TASK_ID_HEADING", "### Task W01-T02"),
    (waves, "_REQ_ID", "REQ-0001"),
    (context, "_DECISION_REF", "DEC-0001"),
    (contracts, "_PRODUCER", "(W01-T02)"),
    (waveplan, "_PRODUCER", "(W01-T02)"),
    (journal, "_ID", "DEC-0001"),
]


@pytest.mark.parametrize("module, name, good", FINDERS,
                         ids=[f"{m.__name__}.{n}" for m, n, _ in FINDERS])
def test_finders_see_any_digit(module, name, good):
    regex = getattr(module, name)
    assert regex.search(good) and regex.search(good.translate(ARABIC))


@pytest.mark.parametrize("module, name, good", ID_REGEXES,
                         ids=[f"{m.__name__}.{n}" for m, n, _ in ID_REGEXES])
def test_ids_ascii_only(module, name, good):
    regex = getattr(module, name)
    assert regex.search(good)
    assert regex.search(good.translate(ARABIC)) is None


def test_task_ids_ascii_only_in_the_task_number():
    """La seconda metà di `Wnn-Tnn` ha le sue cifre: si prova da sola."""
    bad = "W01-T" + "02".translate(ARABIC)
    for regex in (findings._TASK, ledger._TASK_RE, context._TASK_ID):
        assert regex.fullmatch(bad) is None
    assert waves.TASK_TITLE.match(f"### {bad} — Titolo") is None


@pytest.mark.parametrize("module, name, good", [
    (archmodel, "REQ_ID", "REQ-0001"), (openapi, "_REQ_ID", "REQ-0001"),
    (trace, "_REF", "REQ-0001")])
def test_ascii_only_keeps_unicode_boundaries(module, name, good):
    """Cambiano solo le cifre: una lettera accentata o una cifra non ASCII attaccata all'ID
    conta ancora come parte della parola."""
    regex = getattr(module, name)
    assert regex.search(good + "٣") is None
    if module is not trace:  # `trace._REF` guarda solo lettere e cifre ASCII davanti
        assert regex.search(good + "è") is None and regex.search("è" + good) is None


def test_ascii_only_keeps_unicode_spaces():
    nbsp = "\u00a0"
    assert waves.TASK_TITLE.match(f"###{nbsp}W01-T02{nbsp}— Titolo{nbsp}").group(2) == "Titolo"
    assert waves._TASK_ID_HEADING.match(f"###{nbsp}Task W01-T02")
    assert waveplan._PRODUCER.search(f"({nbsp}W01-T02{nbsp})")
    assert sources._PART_RE.fullmatch(f"SRC-0001{nbsp}p.12")


def test_requirement_heading_ascii_only():
    doc = requirements.parse_text(
        "## Requisiti funzionali\n\n### REQ-" + "0001".translate(ARABIC) + " — Titolo\n", "r.md")
    assert doc.requirements == [] and [p.code for p in doc.problems] == ["ID_FORMAT"]
