"""Contratti condivisi (`progetto/contratti/`) e loro citazioni nei file di wave (regola E9)."""

import re
from pathlib import Path

from avt import paths, waves
from avt.result import Detail

CITATION = re.compile(r"\[contratto:\s*([a-z0-9]+(?:-[a-z0-9]+)*)-v(\d+)\]")
_FILE_NAME = re.compile(r"^([a-z0-9]+(?:-[a-z0-9]+)*)-v(\d+)\.[^.]+$")
# `\d` di proposito (T8): un produttore con cifre non ASCII non è mai di questa wave
_PRODUCER = re.compile(r"\b(W\d{2,})-T\d{2,}\b")  # con o senza parentesi


def _versions(root: Path) -> dict[str, set[int]]:
    found: dict[str, set[int]] = {}
    folder = paths.area_path(root, "contratti")
    if folder.is_dir():
        for item in folder.iterdir():
            m = _FILE_NAME.match(item.name)
            if m and item.is_file():
                found.setdefault(m.group(1), set()).add(int(m.group(2)))
    return found


def available(root: Path) -> dict[str, int]:
    """nome -> versione più alta tra i file `<nome>-v<N>.<estensione>` dei contratti."""
    return {name: max(vs) for name, vs in _versions(root).items()}


def _check_entry(entry: str, where: str, found: dict[str, set[int]], *, required: bool) -> list[Detail]:
    citations = CITATION.findall(entry)
    if not citations:
        if not required:
            return []
        return [Detail("CONTRACT_MISSING", "error",
                       f"Interfaccia da un'altra wave senza citazione [contratto: <nome>-vN]: {entry}", where)]
    out = []
    for name, version in citations:
        n = int(version)
        have = found.get(name, set())
        newest = max(have, default=0)
        if newest > n:
            out.append(Detail("CONTRACT_VERSION_MISMATCH", "error",
                              f"La wave cita {name}-v{n} ma esiste {name}-v{newest}", where))
        elif n not in have:
            out.append(Detail("CONTRACT_MISSING", "error",
                              f"Contratto {name}-v{n} citato ma assente in progetto/contratti/", where))
    return out


def check(root: Path, waves_dir: Path) -> list[Detail]:
    """Controlla le citazioni dei contratti in tutti i `wave-*.md` della cartella."""
    found = _versions(root)
    details: list[Detail] = []
    for path in sorted(Path(waves_dir).glob("wave-*.md")):
        wave = waves.parse_wave(path)
        for entry in wave.receives:
            details += _check_entry(entry, path.name, found, required=True)
        for task in wave.tasks.values():
            for entry in task.uses:
                producers = _PRODUCER.findall(entry)
                other = any(p != wave.id for p in producers)
                details += _check_entry(entry, task.id, found, required=other)
    return details
