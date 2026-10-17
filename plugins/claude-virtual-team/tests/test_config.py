import pytest
import yaml

from cvt.agents import SECURITY
from cvt.config import load_models, load_parameters, load_project, load_yaml
from cvt.errors import CvtError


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
    with pytest.raises(CvtError) as exc:
        load_yaml(bad)
    assert exc.value.code == "CONFIG_INVALID"


def test_malformed_parameters_file(project_root):
    path = project_root / ".team-memory" / "calibrazione"
    path.mkdir(parents=True)
    (path / "parametri.yaml").write_text("a: [1,", encoding="utf-8")
    with pytest.raises(CvtError) as exc:
        load_parameters(project_root)
    assert exc.value.code == "CONFIG_INVALID"


def test_missing_project_config(project_root):
    with pytest.raises(CvtError) as exc:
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
