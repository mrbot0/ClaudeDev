"""Parte comune ai moduli dei test Playwright (K13 del piano 1C-4): `avt.pw_lint` (lint dei test),
`avt.pw_trace` (riassunto di una traccia) e `avt.pw_run` (esecuzione e ripetizione dei test)."""

from pathlib import Path


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() if path != root else "."
