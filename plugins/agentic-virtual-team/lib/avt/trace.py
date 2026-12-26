"""Tracciabilità dai requisiti ai test e ruling di salto dei passi."""
import os
import re
from pathlib import Path

from . import globs, paths
from .entries import read_entry
from .errors import AvtError
from .routing import TEST_GLOBS

EXCLUDED_DIRS = {".git", "node_modules", ".team-memory", ".venv", "venv", "dist", "build"}
MAX_FILE_BYTES = 2 * 1024 * 1024
_REF = re.compile(r"(?<![A-Za-z0-9])(REQ|NFR)[-_]([0-9]{4})(?!\d)")


def requirement_refs(root: Path) -> dict[str, list[str]]:
    """ID (`REQ-0012`, anche scritto `REQ_0012`) -> file di test che lo contengono."""
    root = Path(root)
    refs: dict[str, set[str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            if not globs.match_any(TEST_GLOBS, rel):
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for kind, num in _REF.findall(text):
                refs.setdefault(f"{kind}-{num}", set()).add(rel)
    return {k: sorted(v) for k, v in sorted(refs.items())}


def skip_rulings(root: Path, phase: str) -> set[str]:
    """Agenti con ruling attivo `salto:<fase>:<Agente>` (regola di orchestrate-flow)."""
    prefix = f"salto:{phase}:"
    out: set[str] = set()
    for path in sorted(paths.area_path(root, "decisioni").glob("RUL-*.md")):
        try:
            meta, _ = read_entry(path)
        except AvtError:
            continue  # un ruling illeggibile non salta nulla: il gate resta più severo
        subject = str(meta.get("subject") or "")
        if meta.get("status") == "active" and subject.startswith(prefix):
            out.add(subject[len(prefix):].strip())
    return out
