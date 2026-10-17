"""Lettura dei file di configurazione e dei parametri calibrati."""

from pathlib import Path

import yaml

from cvt import paths
from cvt.defaults import (
    DEFAULT_MODEL_RANGES,
    DEFAULT_PARAMETERS,
    LOCAL_OVERRIDES,
    TASK_TYPE_SHIFT,
)
from cvt.errors import CvtError


def load_yaml(path: Path) -> dict:
    """Legge un file YAML (UTF-8); malformato o non mappa -> CONFIG_INVALID."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise CvtError("CONFIG_INVALID", f"YAML non valido in {path}: {exc}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise CvtError("CONFIG_INVALID", f"File illeggibile {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise CvtError("CONFIG_INVALID", f"Il file {path} deve contenere una mappa.")
    return data


def load_project(root: Path) -> dict:
    """Legge config/project.yaml; mancante -> CONFIG_MISSING."""
    path = paths.area_path(root, "config") / "project.yaml"
    if not path.is_file():
        raise CvtError("CONFIG_MISSING", f"File di configurazione mancante: {path}")
    data = load_yaml(path)
    data.setdefault("profile", "cloud")
    return data


def _apply_file(params: dict, path: Path, profile: str) -> None:
    if not path.is_file():
        return
    profiles = load_yaml(path).get("profiles") or {}
    if not isinstance(profiles, dict):
        raise CvtError("CONFIG_INVALID", f"'profiles' non valido in {path}.")
    sections = ["cloud"] if profile == "cloud" else ["cloud", profile]
    for section in sections:
        entries = profiles.get(section) or {}
        if not isinstance(entries, dict):
            raise CvtError("CONFIG_INVALID", f"Sezione '{section}' non valida in {path}.")
        for name, entry in entries.items():
            if isinstance(entry, dict) and "value" in entry:
                params[name] = entry["value"]


def load_parameters(root: Path | None, profile: str = "cloud") -> dict[str, object]:
    """Default, poi sovrascritture local, poi file generale, poi file di progetto."""
    params: dict[str, object] = {
        k: list(v) if isinstance(v, list) else v for k, v in DEFAULT_PARAMETERS.items()
    }
    if profile in ("local", "hybrid"):
        params.update(LOCAL_OVERRIDES)
    general = paths.general_memory() / "calibrazione" / "parametri.yaml"
    _apply_file(params, general, profile)
    if root is not None:
        project = paths.area_path(root, "calibrazione") / "parametri.yaml"
        _apply_file(params, project, profile)
    return params


def load_models(root: Path | None) -> dict:
    """Gamme per agente e spostamenti per tipo di compito, con models.yaml sopra."""
    agents = dict(DEFAULT_MODEL_RANGES)
    task_types = dict(TASK_TYPE_SHIFT)
    if root is not None:
        path = paths.area_path(root, "config") / "models.yaml"
        if path.is_file():
            data = load_yaml(path)
            for name, rng in (data.get("agents") or {}).items():
                try:
                    agents[name] = (rng["min"], rng["default"], rng["max"])
                except (KeyError, TypeError) as exc:
                    raise CvtError(
                        "CONFIG_INVALID",
                        f"Gamma incompleta per l'agente {name} in {path}.",
                    ) from exc
            task_types.update(data.get("task_types") or {})
    return {"agents": agents, "task_types": task_types}
