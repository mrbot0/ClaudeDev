"""Percorsi della radice di progetto e delle aree di memoria."""

import os
from pathlib import Path

from avt.errors import AvtError

AREAS: dict[str, str] = {
    "config": "config",
    "requisiti": "progetto/requisiti",
    "adr": "progetto/adr",
    "contratti": "progetto/contratti",
    "decisioni": "progetto/decisioni",
    "fonti": "contesto/fonti",
    "pacchetti": "contesto/pacchetti",
    "intake": "contesto/intake",
    "ricerche": "contesto/ricerche",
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

# nomi di dispositivo di Windows: non possono essere nomi di file, neppure con un'estensione
RESERVED_NAMES: frozenset[str] = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)),
     *(f"lpt{i}" for i in range(10))})

GENERAL_AREAS: dict[str, str] = {
    "lezioni": "lezioni",
    "conoscenza": "conoscenza",
    "buone-pratiche": "buone-pratiche",
    "calibrazione": "calibrazione",
    "config": "config",
    "browser": "browser",
}


def rel_posix(root: Path, path: Path) -> str:
    """`path` relativo a `root` con le barre `/`; `.` se e la radice stessa."""
    return path.relative_to(root).as_posix() if path != root else "."


def is_reserved_name(part: str) -> bool:
    """`part` (un solo segmento di percorso) è un nome di dispositivo di Windows."""
    return part.split(".")[0].lower() in RESERVED_NAMES


def project_root(arg: str | None = None) -> Path:
    """Radice del progetto: argomento `arg`, altrimenti AVT_PROJECT_ROOT."""
    raw = arg or os.environ.get("AVT_PROJECT_ROOT")
    if not raw:
        raise AvtError(
            "ROOT_MISSING",
            "Radice del progetto non indicata: usare --root o AVT_PROJECT_ROOT.",
        )
    root = Path(raw).resolve()
    if not root.is_dir():
        raise AvtError("ROOT_MISSING", f"Cartella di progetto inesistente: {root}")
    return root


def team_memory(root: Path) -> Path:
    """Cartella della memoria di progetto (.team-memory)."""
    return root / ".team-memory"


def general_memory() -> Path:
    """Memoria generale: AVT_GENERAL_MEMORY, altrimenti ~/.claude/team-memory."""
    raw = os.environ.get("AVT_GENERAL_MEMORY")
    if raw:
        return Path(raw)
    return Path.home() / ".claude" / "team-memory"


def area_path(
    root: Path, area: str, *, general: bool = False, create: bool = False
) -> Path:
    """Percorso di un'area di memoria; con `create` ne crea la cartella."""
    if general:
        if area not in GENERAL_AREAS:
            raise AvtError("AREA_UNKNOWN", f"Area generale sconosciuta: {area}")
        path = general_memory() / GENERAL_AREAS[area]
    else:
        if area not in AREAS:
            raise AvtError("AREA_UNKNOWN", f"Area sconosciuta: {area}")
        path = team_memory(root) / AREAS[area]
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path
