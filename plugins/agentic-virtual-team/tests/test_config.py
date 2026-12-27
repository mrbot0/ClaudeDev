import pytest
import yaml

from avt.agents import SECURITY
from avt.config import (
    load_models, load_parameters, load_project, load_yaml, migration_commands, tool_versions,
)
from avt.errors import AvtError


def _write_params(base, section, name, value):
    path = base / "calibrazione"
    path.mkdir(parents=True, exist_ok=True)
    (path / "parametri.yaml").write_text(
        yaml.safe_dump({"profiles": {section: {name: {"value": value}}}}),
        encoding="utf-8",
    )


def test_parameters_default_and_local(project_root):
    assert load_parameters(None)["scheduler.max_active"] == 10
    assert load_parameters(None, "local")["scheduler.max_active"] == 3
    assert load_parameters(None, "hybrid")["wave.max_tasks"] == 3


def test_parameters_table_values(project_root):
    p = load_parameters(None)
    assert p["deploy.max_error_rate_increase"] == 0.5
    assert p["gates.blocking_severity"] == "important"
    assert p["models.weights.novelty"] == 0.10
    assert "veloce" in p["requirements.ambiguous_lexicon"]
    assert "delete" in p["browser.confirm_patterns"]


def test_project_override(project_root):
    _write_params(project_root / ".team-memory", "cloud", "scheduler.max_active", 6)
    assert load_parameters(project_root)["scheduler.max_active"] == 6


def test_general_override_and_project_wins(project_root, tmp_path):
    _write_params(tmp_path / "general-memory", "cloud", "wave.max_tasks", 4)
    assert load_parameters(project_root)["wave.max_tasks"] == 4
    _write_params(project_root / ".team-memory", "cloud", "wave.max_tasks", 6)
    assert load_parameters(project_root)["wave.max_tasks"] == 6


def test_local_profile_inherits_cloud_section(project_root):
    _write_params(project_root / ".team-memory", "cloud", "fix_loop.max_rounds", 4)
    assert load_parameters(project_root, "local")["fix_loop.max_rounds"] == 4
    _write_params(project_root / ".team-memory", "local", "fix_loop.max_rounds", 6)
    assert load_parameters(project_root, "local")["fix_loop.max_rounds"] == 6


def test_defaults_not_mutated(project_root):
    load_parameters(None)["requirements.ambiguous_lexicon"].append("zzz")
    assert "zzz" not in load_parameters(None)["requirements.ambiguous_lexicon"]


def test_malformed_yaml(project_root, tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [1,", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        load_yaml(bad)
    assert exc.value.code == "CONFIG_INVALID"


def test_malformed_parameters_file(project_root):
    path = project_root / ".team-memory" / "calibrazione"
    path.mkdir(parents=True)
    (path / "parametri.yaml").write_text("a: [1,", encoding="utf-8")
    with pytest.raises(AvtError) as exc:
        load_parameters(project_root)
    assert exc.value.code == "CONFIG_INVALID"


def test_missing_project_config(project_root):
    with pytest.raises(AvtError) as exc:
        load_project(project_root)
    assert exc.value.code == "CONFIG_MISSING"


def test_project_config_default_profile(project_root):
    cfg = project_root / ".team-memory" / "config"
    cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text("name: demo\n", encoding="utf-8")
    assert load_project(project_root)["profile"] == "cloud"


def test_security_agents_min_sonnet():
    m = load_models(None)["agents"]
    assert all(m[a][0] == "sonnet" for a in SECURITY)


def test_models_override(project_root):
    cfg = project_root / ".team-memory" / "config"
    cfg.mkdir(parents=True)
    (cfg / "models.yaml").write_text(
        "agents:\n  DocumentIngestion: {min: haiku, default: sonnet, max: opus}\n"
        "task_types:\n  design: 0\n",
        encoding="utf-8",
    )
    m = load_models(project_root)
    assert m["agents"]["DocumentIngestion"] == ("haiku", "sonnet", "opus")
    assert m["task_types"]["design"] == 0 and m["task_types"]["classify"] == -1
    assert m["agents"]["WavePlanner"] == ("sonnet", "opus", "opus")


def _models_yaml(root, text):
    cfg = root / ".team-memory" / "config"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "models.yaml").write_text(text, encoding="utf-8")


@pytest.mark.parametrize("text, key", [
    ("agents:\n  - WavePlanner\n", "agents"),
    ("agents:\n  WavePlanner: {min: small, default: sonnet, max: opus}\n", "agents.WavePlanner.min"),
    ("agents:\n  WavePlanner: {min: haiku, default: sonnet}\n", "WavePlanner"),
    ("agents:\n  WavePlanner: sonnet\n", "WavePlanner"),
    ("task_types: [design]\n", "task_types"),
    ("task_types:\n  design: 2\n", "task_types.design"),
    ("task_types:\n  design: alto\n", "task_types.design"),
    ("task_types:\n  design: true\n", "task_types.design"),
])
def test_models_malformed_is_config_invalid(project_root, text, key):
    _models_yaml(project_root, text)
    with pytest.raises(AvtError) as e:
        load_models(project_root)
    assert e.value.code == "CONFIG_INVALID"
    assert "models.yaml" in e.value.message and key in e.value.message


@pytest.mark.parametrize("value", ["dieci", True, [1], None])
def test_parameter_wrong_type_is_config_invalid(project_root, value):
    _write_params(project_root / ".team-memory", "cloud", "scheduler.max_active", value)
    with pytest.raises(AvtError) as e:
        load_parameters(project_root)
    assert e.value.code == "CONFIG_INVALID"
    assert "parametri.yaml" in e.value.message and "scheduler.max_active" in e.value.message


def test_parameters_sections_must_be_mappings(project_root):
    base = project_root / ".team-memory" / "calibrazione"
    base.mkdir(parents=True)
    for text in ("profiles: [cloud]\n", "profiles:\n  cloud: [a]\n"):
        (base / "parametri.yaml").write_text(text, encoding="utf-8")
        with pytest.raises(AvtError) as e:
            load_parameters(project_root)
        assert e.value.code == "CONFIG_INVALID"


def test_scheduler_cli_malformed_config_exit_2(project_root, run_script):
    script = "skills/team-scheduler/scripts/scheduler.py"
    base = project_root / ".team-memory" / "calibrazione"
    base.mkdir(parents=True)
    (base / "parametri.yaml").write_text(
        "profiles:\n  cloud:\n    scheduler.max_active: {value: dieci}\n", encoding="utf-8")
    code, out = run_script(script, "--root", str(project_root), "status")
    assert code == 2 and out["status"] == "error"
    assert out["details"][0]["code"] == "CONFIG_INVALID"
    (base / "parametri.yaml").unlink()
    _models_yaml(project_root, "agents:\n  - WavePlanner\n")
    code, out = run_script(script, "--root", str(project_root), "enqueue", "--agent",
                           "SecuritySAST", "--task", "x", "--task-type", "review",
                           "--priority", "2")
    assert code == 2 and out["details"][0]["code"] == "CONFIG_INVALID"
    _models_yaml(project_root, "agents:\n  WavePlanner: {min: small, default: sonnet, max: opus}\n")
    code, out = run_script(script, "--root", str(project_root), "enqueue", "--agent",
                           "SecuritySAST", "--task", "x", "--task-type", "review",
                           "--priority", "2")
    assert code == 2 and out["details"][0]["code"] == "CONFIG_INVALID"


@pytest.mark.parametrize("data", [
    b"a: " + b"[" * 5000 + b"\n",            # annidamento oltre la ricorsione
    b"a: 2026-13-45\n",                       # data impossibile: ValueError da safe_load
    b"a: " + b"x" * (5 * 1024 * 1024) + b"\n"],  # oltre MAX_INPUT_BYTES
    ids=["deep", "bad-date", "too-large"])
def test_load_yaml_hostile_is_config_invalid(tmp_path, data):
    """M4: mai RecursionError o ValueError, e nessuna lettura oltre il tetto."""
    p = tmp_path / "c.yaml"
    p.write_bytes(data)
    with pytest.raises(AvtError) as exc:
        load_yaml(p)
    assert exc.value.code == "CONFIG_INVALID"


def test_migration_commands():
    assert migration_commands({}) is None
    assert migration_commands({"checks": None}) is None
    assert migration_commands({"checks": {"level3": []}}) is None
    assert migration_commands({"checks": {"migrations": {}}}) is None
    commands = {"apply": ["alembic", "upgrade", "head"], "rollback": ["alembic", "downgrade", "-1"]}
    out = migration_commands({"checks": {"migrations": commands}})
    assert out == commands and out["apply"] is not commands["apply"]


@pytest.mark.parametrize("value", [
    "alembic upgrade head", ["alembic"], {"apply": ["a"]}, {"rollback": ["a"]},
    {"apply": ["a"], "rollback": []}, {"apply": "a b", "rollback": ["a"]},
    {"apply": ["a", 1], "rollback": ["a"]}, {"apply": ["a", ""], "rollback": ["a"]},
    {"apply": ["a\x00"], "rollback": ["a"]}, {"apply": [["a"]], "rollback": ["a"]},
    {"apply": ["a"], "rollback": ["a"], "rolback": ["a"]},
])
def test_migration_commands_invalid(value):
    with pytest.raises(AvtError) as exc:
        migration_commands({"checks": {"migrations": value}})
    assert exc.value.code == "CONFIG_INVALID" and "checks.migrations" in exc.value.message


def test_tool_versions():
    assert tool_versions({}) == {}
    assert tool_versions({"environment": None}) == {}
    assert tool_versions({"environment": {"versions": None}}) == {}
    assert tool_versions({"environment": {"versions": {"python": "3.10", "node": 22}}}) == {
        "python": "3.10", "node": "22"}


@pytest.mark.parametrize("value", [
    ["python"], {"python": 3.10}, {"python": True}, {"python": None}, {"python": ""},
    {"python": "3.12\n"}, {"python": "x" * 65}, {"../python": "3"}, {"-c": "3"}, {3: "3"},
    {"python": 10 ** 31}, {"python": 10 ** 5000}, {"python": -3},
], ids=range(13))
def test_tool_versions_invalid(value):
    with pytest.raises(AvtError) as exc:
        tool_versions({"environment": {"versions": value}})
    assert exc.value.code == "CONFIG_INVALID" and "environment.versions" in exc.value.message


def test_tool_versions_environment_not_a_map():
    with pytest.raises(AvtError) as exc:
        tool_versions({"environment": ["versions"]})
    assert exc.value.code == "CONFIG_INVALID"
