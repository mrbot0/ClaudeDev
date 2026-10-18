import json
import multiprocessing
import os
from pathlib import Path

import pytest

from cvt.errors import CvtError
from cvt.ids import GENERAL_PREFIXES, ID_PATTERN, PROJECT_PREFIXES, next_id, parse_id
from cvt.paths import general_memory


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
    with pytest.raises(CvtError) as exc:
        next_id("XYZ", project_root)
    assert exc.value.code == "PREFIX_UNKNOWN"


def test_prefix_sets():
    assert not (PROJECT_PREFIXES & GENERAL_PREFIXES)
    assert ID_PATTERN.match("DEC-0042")


def test_parse_id():
    assert parse_id("DEC-0042") == ("DEC", 42)
    assert parse_id("DEC-10000") == ("DEC", 10000)
    for bad in ("dec-0001", "DEC-42", "DEC0001", "DEC-0001x", ""):
        with pytest.raises(CvtError) as exc:
            parse_id(bad)
        assert exc.value.code == "ID_FORMAT"


def test_corrupt_counter_file(project_root):
    path = project_root / ".team-memory" / "stato" / "ids.json"
    path.parent.mkdir(parents=True)
    path.write_text("{non json", encoding="utf-8")
    with pytest.raises(CvtError) as exc:
        next_id("DEC", project_root)
    assert exc.value.code == "STATE_CORRUPT"


def test_more_than_9999(project_root):
    path = project_root / ".team-memory" / "stato" / "ids.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"DEC": 9999}), encoding="utf-8")
    assert next_id("DEC", project_root) == "DEC-10000"
    assert parse_id("DEC-10000") == ("DEC", 10000)


def _worker(root, general, n):
    os.environ["CVT_GENERAL_MEMORY"] = general
    from cvt.ids import next_id as _next

    return [_next("BRD", Path(root)) for _ in range(n)]


def test_parallel_ids_unique(project_root):
    general = os.environ["CVT_GENERAL_MEMORY"]
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(6) as pool:
        results = pool.starmap(_worker, [(str(project_root), general, 20)] * 6)
    ids = [i for chunk in results for i in chunk]
    assert len(ids) == 120
    assert len(set(ids)) == 120
    assert sorted(ids) == [f"BRD-{n:04d}" for n in range(1, 121)]


def test_trailing_newline_rejected():
    for bad in ("DEC-0001\n", "DEC-0001\r\n"):
        with pytest.raises(CvtError) as e:
            parse_id(bad)
        assert e.value.code == "ID_FORMAT"
        assert ID_PATTERN.match(bad) is None
    assert parse_id("DEC-0001") == ("DEC", 1)
