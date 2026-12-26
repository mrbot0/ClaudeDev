import pytest

from avt import paths
from avt.errors import AvtError
from avt.paths import (
    AREAS,
    GENERAL_AREAS,
    area_path,
    general_memory,
    project_root as pr,
    team_memory,
)


def test_root_from_env(project_root):
    assert pr().resolve() == project_root.resolve()


def test_root_from_arg(project_root):
    assert pr(str(project_root)).resolve() == project_root.resolve()


def test_root_missing(monkeypatch):
    monkeypatch.delenv("AVT_PROJECT_ROOT", raising=False)
    with pytest.raises(AvtError) as e:
        pr()
    assert e.value.code == "ROOT_MISSING"


def test_root_folder_does_not_exist(tmp_path, monkeypatch):
    monkeypatch.setenv("AVT_PROJECT_ROOT", str(tmp_path / "inesistente"))
    with pytest.raises(AvtError) as e:
        pr()
    assert e.value.code == "ROOT_MISSING"


def test_team_memory(project_root):
    assert team_memory(project_root) == project_root / ".team-memory"


def test_general_memory_from_env(project_root, tmp_path):
    assert general_memory() == tmp_path / "general-memory"


def test_general_memory_default_home(monkeypatch, tmp_path):
    monkeypatch.delenv("AVT_GENERAL_MEMORY", raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert general_memory() == tmp_path / ".claude" / "team-memory"


def test_area_path_creates(project_root):
    p = area_path(project_root, "decisioni", create=True)
    assert p == project_root / ".team-memory" / "progetto" / "decisioni"
    assert p.is_dir()


def test_area_path_does_not_create_by_default(project_root):
    p = area_path(project_root, "adr")
    assert p == project_root / ".team-memory" / "progetto" / "adr"
    assert not p.exists()


def test_areas_contain_required_entries():
    required = {
        "config": "config",
        "requisiti": "progetto/requisiti",
        "adr": "progetto/adr",
        "contratti": "progetto/contratti",
        "decisioni": "progetto/decisioni",
        "fonti": "contesto/fonti",
        "pacchetti": "contesto/pacchetti",
        "intake": "contesto/intake",
        "stato": "stato",
        "approvazioni": "stato/approvazioni",
        "modelli": "stato/modelli",
        "locks": "stato/locks",
        "wave": "stato/wave",
        "bacheca": "bacheca",
        "rilievi": "rilievi",
        "lezioni": "lezioni",
        "rischi": "rischi",
        "conoscenza": "conoscenza",
        "calibrazione": "calibrazione",
        "browser": "browser",
        "mail": "mail",
    }
    for name, rel in required.items():
        assert AREAS[name] == rel


def test_general_areas_map_to_their_names():
    assert GENERAL_AREAS == {
        name: name
        for name in ("lezioni", "conoscenza", "buone-pratiche", "calibrazione", "config", "browser")
    }


def test_general_area(project_root, tmp_path):
    p = area_path(project_root, "lezioni", general=True, create=True)
    assert p == tmp_path / "general-memory" / "lezioni"
    assert p.is_dir()
    assert project_root not in p.parents


def test_general_area_unknown(project_root):
    with pytest.raises(AvtError) as e:
        area_path(project_root, "decisioni", general=True)
    assert e.value.code == "AREA_UNKNOWN"


def test_unknown_area(project_root):
    with pytest.raises(AvtError) as e:
        area_path(project_root, "nonesiste")
    assert e.value.code == "AREA_UNKNOWN"


@pytest.mark.parametrize("part, reserved", [
    ("CON.json", True), ("com1", True), ("nul.txt", True), ("LPT9.tar.gz", True), ("Aux", True),
    ("console", False), ("com10", False), ("a.con", False), ("", False)])
def test_reserved_names(part, reserved):
    assert paths.is_reserved_name(part) is reserved


def test_reserved_names_set():
    assert isinstance(paths.RESERVED_NAMES, frozenset) and len(paths.RESERVED_NAMES) == 24


def test_rel_posix(tmp_path):
    assert paths.rel_posix(tmp_path, tmp_path) == "."
    assert paths.rel_posix(tmp_path, tmp_path / "a" / "b.js") == "a/b.js"
