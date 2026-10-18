"""Rilievi di revisione (`rilievi/FND-*.md`, file 00 sezione 3.9)."""
from pathlib import Path

from . import paths
from .entries import read_entry
from .errors import AvtError

BLOCKING_SEVERITIES = ("critical", "important")


def load(root: Path) -> list[dict]:
    """Frontmatter di ogni rilievo (con `id` dal nome del file se manca)."""
    out = []
    for path in sorted(paths.area_path(root, "rilievi").glob("FND-*.md")):
        try:
            meta, _ = read_entry(path)
        except AvtError as exc:
            raise AvtError("FINDING_INVALID", f"{path.name}: {exc.message}") from None
        meta.setdefault("id", path.stem)
        out.append(meta)
    return out


def blocking(items: list[dict], wave: str | None = None, task: str | None = None) -> list[dict]:
    """Rilievi bloccanti (E8): aperti, non duplicati, `critical` o `important`."""
    out = []
    for item in items:
        if item.get("status") != "open" or item.get("duplicate_of"):
            continue
        if item.get("severity") not in BLOCKING_SEVERITIES:
            continue
        if wave is not None and not (
                item.get("wave") == wave or str(item.get("task") or "").startswith(f"{wave}-")):
            continue
        if task is not None and item.get("task") != task:
            continue
        out.append(item)
    return out
