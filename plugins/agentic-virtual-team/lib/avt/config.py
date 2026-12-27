"""Lettura dei file di configurazione e dei parametri calibrati."""

import re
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
from avt.text import clip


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


def migration_commands(project: dict) -> dict[str, list[str]] | None:
    """`checks.migrations` di project.yaml: `{"apply": argv, "rollback": argv}`, un comando per
    chiave come lista di argomenti (mai una riga di shell); `None` se non e configurato."""
    checks = project.get("checks")
    raw = checks.get("migrations") if isinstance(checks, dict) else None
    if raw is None or raw == {}:
        return None
    keys = ("apply", "rollback")
    if not isinstance(raw, dict) or set(raw) != set(keys) or not all(
            isinstance(raw[k], list) and raw[k]
            and all(isinstance(a, str) and a and "\x00" not in a for a in raw[k])
            for k in keys):
        raise AvtError("CONFIG_INVALID",
                       "checks.migrations deve essere {apply, rollback}: due comandi scritti come "
                       "liste non vuote di testi, per esempio [alembic, upgrade, head].")
    return {k: list(raw[k]) for k in keys}


_TOOL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_MAX_VERSION_CHARS = 64


def tool_versions(project: dict) -> dict[str, str]:
    """`environment.versions` di project.yaml: strumento -> versione richiesta, `{}` se manca.
    Un numero con la virgola e rifiutato: YAML legge `3.10` come 3.1. Un intero enorme anche."""
    environment = project.get("environment")
    if environment is None:
        return {}
    if not isinstance(environment, dict):
        raise AvtError("CONFIG_INVALID", "environment deve essere una mappa.")
    raw = environment.get("versions")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise AvtError("CONFIG_INVALID",
                       "environment.versions deve essere una mappa strumento -> versione.")
    versions = {}
    for name, value in raw.items():
        if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name):
            raise AvtError("CONFIG_INVALID",
                           f"environment.versions: nome di strumento non valido: {clip(name)}")
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 10 ** 18:
            value = str(value)
        if (not isinstance(value, str) or not value.strip() or not value.isprintable()
                or len(value) > _MAX_VERSION_CHARS):
            raise AvtError("CONFIG_INVALID",
                           f"environment.versions.{name}: serve la versione come testo tra "
                           f"virgolette, per esempio \"3.12\", non {clip(value)}")
        versions[name] = value.strip()
    return versions


_MAX_LAYERS = 20
_MAX_LAYER_GLOBS = 10
_MAX_TOTAL_GLOBS = 50  # ogni file si confronta con tutti
_MAX_GLOB_CHARS = 200
_MAX_GLOB_WILDCARDS = 3  # il confronto costa una potenza del loro numero


def _layer_glob_ok(glob) -> bool:
    return (isinstance(glob, str) and 0 < len(glob) <= _MAX_GLOB_CHARS and glob.isprintable()
            and not set("\\{}[]").intersection(glob)
            and not {"", ".", ".."}.intersection(glob.split("/"))
            and len(re.findall(r"\*\*|\*", glob)) <= _MAX_GLOB_WILDCARDS and glob.count("**") <= 2)


def architecture_layers(project: dict) -> list[dict]:
    """`architecture.layers` di project.yaml: strati `{name, globs}` dall'alto al basso, `[]` se
    manca. Uno strato importa solo se stesso e quelli dopo di lui."""
    architecture = project.get("architecture")
    if architecture is None:
        return []
    if not isinstance(architecture, dict):
        raise AvtError("CONFIG_INVALID", "architecture deve essere una mappa.")
    raw = architecture.get("layers")
    if raw is None or raw == []:
        return []
    if not isinstance(raw, list) or not 2 <= len(raw) <= _MAX_LAYERS:
        raise AvtError("CONFIG_INVALID", "architecture.layers deve essere una lista di strati "
                       f"{{name, globs}}, da 2 a {_MAX_LAYERS}.")
    layers: list[dict] = []
    for i, layer in enumerate(raw, 1):
        if not isinstance(layer, dict) or set(layer) != {"name", "globs"}:
            raise AvtError("CONFIG_INVALID",
                           f"architecture.layers, voce {i}: servono solo name e globs.")
        name, patterns = layer["name"], layer["globs"]
        if (not isinstance(name, str) or not name.strip() or len(name) > 64
                or not name.isprintable() or any(name == seen["name"] for seen in layers)):
            raise AvtError("CONFIG_INVALID", f"architecture.layers, voce {i}: name deve essere un "
                           "testo di al massimo 64 caratteri, diverso dagli altri.")
        if (not isinstance(patterns, list) or not 1 <= len(patterns) <= _MAX_LAYER_GLOBS
                or not all(_layer_glob_ok(g) for g in patterns)):
            raise AvtError("CONFIG_INVALID", f"architecture.layers, voce {i}: globs deve essere una "
                           f"lista da 1 a {_MAX_LAYER_GLOBS} percorsi relativi alla radice, con la "
                           f"barra /, al massimo {_MAX_GLOB_WILDCARDS} caratteri jolly ciascuno "
                           "(** al massimo due volte) e senza {} o [], per esempio src/dati/**.")
        layers.append({"name": name, "globs": list(patterns)})
    if sum(len(layer["globs"]) for layer in layers) > _MAX_TOTAL_GLOBS:
        raise AvtError("CONFIG_INVALID",
                       f"architecture.layers: al massimo {_MAX_TOTAL_GLOBS} globs in tutto.")
    return layers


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
