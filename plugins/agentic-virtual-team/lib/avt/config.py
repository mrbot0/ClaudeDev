"""Lettura dei file di configurazione e dei parametri calibrati."""

from pathlib import Path

import yaml

from avt import paths
from avt.defaults import (
    DEFAULT_MODEL_RANGES,
    DEFAULT_PARAMETERS,
    LOCAL_OVERRIDES,
    TASK_TYPE_SHIFT,
)
from avt.errors import AvtError
from avt.requirements import MAX_INPUT_BYTES


def load_yaml(path: Path) -> dict:
    """Legge un file YAML (UTF-8); malformato, non mappa, oltre `MAX_INPUT_BYTES` o annidato
    oltre la ricorsione -> CONFIG_INVALID."""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_INPUT_BYTES + 1)
        if len(raw) > MAX_INPUT_BYTES:
            raise AvtError("CONFIG_INVALID",
                           f"Il file {path} supera {MAX_INPUT_BYTES} byte: non viene letto")
        text = raw.decode("utf-8")
        if text.startswith("\ufeff"):
            text = text[1:]
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise AvtError("CONFIG_INVALID", f"YAML non valido in {path}: {exc}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise AvtError("CONFIG_INVALID", f"File illeggibile {path}: {exc}") from exc
    except RecursionError:
        raise AvtError("CONFIG_INVALID", f"YAML annidato troppo in profondità in {path}") from None
    except ValueError as exc:  # per esempio una data impossibile (2026-13-45)
        raise AvtError("CONFIG_INVALID", f"Valore non valido in {path}: {exc}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise AvtError("CONFIG_INVALID", f"Il file {path} deve contenere una mappa.")
    return data


def load_project(root: Path) -> dict:
    """Legge config/project.yaml; mancante -> CONFIG_MISSING."""
    path = paths.area_path(root, "config") / "project.yaml"
    if not path.is_file():
        raise AvtError("CONFIG_MISSING", f"File di configurazione mancante: {path}")
    data = load_yaml(path)
    data.setdefault("profile", "cloud")
    return data


def active_profile(root: Path | None) -> str:
    """Il `profile` di project.yaml; `cloud` senza progetto o senza file."""
    if root is None:
        return "cloud"
    try:
        return str(load_project(root).get("profile") or "cloud")
    except AvtError as exc:
        if exc.code == "CONFIG_MISSING":
            return "cloud"
        raise


TIERS = ("haiku", "sonnet", "opus")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_param(path: Path, name: str, value) -> None:
    """Il valore deve avere il tipo del default (numero, testo o lista)."""
    default = DEFAULT_PARAMETERS.get(name, LOCAL_OVERRIDES.get(name))
    if default is None:
        return
    if _is_number(default):
        ok = _is_number(value)
        expected = "un numero"
    elif isinstance(default, str):
        ok = isinstance(value, str)
        expected = "un testo"
    elif isinstance(default, list):
        ok = isinstance(value, list)
        expected = "una lista"
    else:
        return
    if not ok:
        raise AvtError("CONFIG_INVALID",
                       f"{path}: il parametro '{name}' deve essere {expected}, non {value!r}.")


def _apply_file(params: dict, path: Path, profile: str) -> None:
    if not path.is_file():
        return
    profiles = load_yaml(path).get("profiles")
    if profiles is None:
        profiles = {}
    if not isinstance(profiles, dict):
        raise AvtError("CONFIG_INVALID", f"{path}: 'profiles' deve essere una mappa.")
    sections = ["cloud"] if profile == "cloud" else ["cloud", profile]
    for section in sections:
        entries = profiles.get(section)
        if entries is None:
            entries = {}
        if not isinstance(entries, dict):
            raise AvtError("CONFIG_INVALID",
                           f"{path}: la sezione '{section}' deve essere una mappa.")
        for name, entry in entries.items():
            if isinstance(entry, dict) and "value" in entry:
                _check_param(path, str(name), entry["value"])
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
            raw_agents = data.get("agents")
            if raw_agents is None:
                raw_agents = {}
            if not isinstance(raw_agents, dict):
                raise AvtError("CONFIG_INVALID", f"{path}: 'agents' deve essere una mappa.")
            for name, rng in raw_agents.items():
                if not isinstance(rng, dict) or not all(k in rng for k in ("min", "default", "max")):
                    raise AvtError(
                        "CONFIG_INVALID",
                        f"{path}: gamma incompleta per l'agente {name} (servono min, default, max).")
                for k in ("min", "default", "max"):
                    if rng[k] not in TIERS:
                        raise AvtError(
                            "CONFIG_INVALID",
                            f"{path}: agents.{name}.{k} non valido {rng[k]!r} "
                            f"(atteso haiku|sonnet|opus).")
                agents[name] = (rng["min"], rng["default"], rng["max"])
            raw_types = data.get("task_types")
            if raw_types is None:
                raw_types = {}
            if not isinstance(raw_types, dict):
                raise AvtError("CONFIG_INVALID", f"{path}: 'task_types' deve essere una mappa.")
            for name, shift in raw_types.items():
                if isinstance(shift, bool) or not isinstance(shift, int) or not -1 <= shift <= 1:
                    raise AvtError(
                        "CONFIG_INVALID",
                        f"{path}: task_types.{name} deve essere un intero da -1 a 1, "
                        f"non {shift!r}.")
                task_types[name] = shift
    return {"agents": agents, "task_types": task_types}
