"""`lock-verify.py`: l'installazione dal lockfile è riproducibile? (M3)

Prima i controlli sui file (versioni esatte, impronte), poi il comando di sola verifica del gestore.
Nessun comando installa o esegue codice dei pacchetti: vedi `avt.pkgtools`. npm lavora in una copia
temporanea dei soli manifest: da 8.19 a 10.5 `npm ci --dry-run` cancella davvero `node_modules`."""

import json
import os
import posixpath
import re
import shutil
import tempfile
from collections import deque
from pathlib import Path

from avt import config, depcheck, deps, inputs, pkgtools, versions
from avt.deps import Ecosystem, Manifest
from avt.errors import AvtError
from avt.result import Detail, Status
from avt.text import CappedDetails, clip

# lockfile -> comando di sola verifica
_COMMANDS = {
    "package-lock.json": ["npm", "ci", "--dry-run", "--ignore-scripts", "--no-audit", "--no-fund"],
    "uv.lock": ["uv", "lock", "--check", "--no-build", "--no-python-downloads"],
    "poetry.lock": ["poetry", "--no-plugins", "--no-interaction", "check", "--lock"],
    "Cargo.lock": ["cargo", "metadata", "--locked", "--format-version", "1"],
    "go.sum": ["go", "mod", "verify"],
}
_COMMANDS["npm-shrinkwrap.json"] = _COMMANDS["package-lock.json"]
_HASH = re.compile(r"EINTEGRITY|checksum (?:mismatch|for|of)|verify the checksum|has been modified"
                   r"|hash mismatch|SECURITY ERROR", re.I)
_STALE = {
    "npm": re.compile(r"EUSAGE|can only install packages when", re.I),
    "uv": re.compile(r"needs to be updated|unable to find lockfile|resolution failed"
                     r"|no solution found", re.I),
    "poetry": re.compile(r"poetry\.lock|lock file", re.I),
    "cargo": re.compile(r"--locked", re.I),
    "go": re.compile(r"missing go\.sum entry|updates to go\.mod needed", re.I),
}
_COMMIT = re.compile(r"[@#][0-9a-f]{40}\b")


def project_config(root: Path) -> dict:
    """project.yaml se c'è: qui serve solo per `tools.<nome>`."""
    try:
        return config.load_project(root)
    except AvtError as exc:
        if exc.code == "CONFIG_MISSING":
            return {}
        raise


def verify(root: Path) -> tuple[Status, list[Detail], dict]:
    root = Path(root)
    project = project_config(root)
    found, notes = depcheck.load(root)
    details = CappedDetails()
    commands: list[str] = []
    for eco, manifest in found:
        details.extend(manifest.problems)
        if not eco.supported:
            continue
        details.extend(_static(root, eco, manifest))
        broken = {p.where for p in manifest.problems if p.severity == "error"}
        for lock in eco.lockfiles:
            argv = _COMMANDS.get(posixpath.basename(lock))
            if argv is None or not eco.manifests or clip(lock) in broken:
                continue
            if argv is _COMMANDS["package-lock.json"] and lock != _npm_lock(eco):
                continue
            detail = _run(root, eco, argv, project, lock)
            commands.append(f"{' '.join(argv)} ({clip(eco.directory)})")
            if detail is not None:
                details.add(detail)
    details.extend(notes)
    out = details.result()
    return pkgtools.verdict(out), out, {
        "ecosystems": [depcheck.label(eco) for eco, _ in found], "commands": commands}


def _run(root: Path, eco: Ecosystem, argv: list[str], project: dict, lock: str) -> Detail | None:
    name, where = argv[0], clip(lock)
    if reason := pkgtools.refusal(root, eco, name):
        return Detail("UNSAFE_COMMAND", "warning", f"{name} non si lancia: {reason}. Verifica non "
                      "eseguita", where)
    if name == "npm":
        run = _npm_in_copy(root, eco, argv, project, lock)
    else:
        run = pkgtools.execute(argv, root, eco.directory, project)
    detail = pkgtools.broken(run, name, where)
    if detail is not None or run.returncode == 0:
        return detail
    if name == "uv" and pkgtools.needs_build(run):
        return Detail("UNSAFE_COMMAND", "warning", "uv dovrebbe compilare un sorgente per leggerne i "
                      "metadati: verifica non eseguita", where)
    text = pkgtools.text_of(run)
    if _STALE[name].search(text):  # prima: il suo testo può nominare anche le impronte
        return Detail("NOT_REPRODUCIBLE", "error", f"{name}: il lockfile non corrisponde al manifest",
                      where)
    if _HASH.search(text):
        return Detail("HASH_MISMATCH", "error",
                      f"{name}: il contenuto di un pacchetto non ha l'impronta attesa: "
                      f"{pkgtools.tail(run)}", where)
    return Detail("TOOL_ERROR", "error", f"{name} è uscito con {run.returncode}: "
                  f"{pkgtools.tail(run)}", where)


def _npm_in_copy(root: Path, eco: Ecosystem, argv: list[str], project: dict, lock: str):
    """Lancia npm su una copia di manifest (workspace compresi), lockfile e `.npmrc`."""
    config = posixpath.normpath(posixpath.join(eco.directory, ".npmrc"))
    files = [*eco.manifests, lock, *([config] if os.path.lexists(root / config) else [])]
    temp = Path(os.path.realpath(tempfile.mkdtemp(prefix="avt-lock-")))
    try:
        base = temp / "w"  # un percorso `../x` del lockfile resta nella cartella temporanea
        for file in files:
            target = base / posixpath.relpath(file, eco.directory)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(inputs.read_text(root, file, label=clip(file), missing_code="INPUT_NOT_FOUND",
                                               errors="strict")[1], encoding="utf-8")
        return pkgtools.execute(argv, root, eco.directory, project, cwd=base)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


# ---------------------------------------------------------------- controlli sui file
def _static(root: Path, eco: Ecosystem, manifest: Manifest):
    if eco.lockfiles and not eco.manifests:
        yield Detail("NOT_REPRODUCIBLE", "error", "Lockfile senza il suo manifest",
                     clip(eco.lockfiles[0]))
    for file, names in depcheck.uncovered(eco, manifest).items():
        yield Detail("NOT_REPRODUCIBLE", "error", f"Nessun lockfile: {len(names)} dipendenze senza "
                     f"versione bloccata ({clip(', '.join(names[:5]))})", clip(file))
    if eco.name == "python":
        yield from _requirements(root, eco, manifest)
    elif eco.name == "npm" and (lock := _npm_lock(eco)):
        yield from _npm_hashes(root, lock)
    elif eco.name == "go" and eco.lockfiles:
        summed = {p.name for p in manifest.locked}
        for d in manifest.declared:
            if d.source == "registry" and not d.indirect and d.name not in summed:
                yield Detail("NOT_REPRODUCIBLE", "error", f"{clip(d.name)} non ha un'impronta in "
                             "go.sum", f"{clip(d.file)}:{d.line}")


def _requirements(root: Path, eco: Ecosystem, manifest: Manifest):
    pinned = {p.name for p in manifest.locked}
    used = set()
    for d in manifest.declared:
        if not deps._is_requirements(d.file):
            continue
        used.add(d.file)
        where = f"{clip(d.file)}:{d.line}"
        if d.source == "registry":
            if d.name not in pinned and not versions.is_exact("python", d.spec):
                yield Detail("NOT_REPRODUCIBLE", "error",
                             f"{clip(d.name)}: serve una versione esatta (==)", where)
        elif d.source == "git" and not _COMMIT.search(d.spec):
            yield Detail("NOT_REPRODUCIBLE", "warning",
                         f"{clip(d.name)}: dipendenza git senza un commit fisso", where)
    for file in sorted(used):
        try:
            text = inputs.read_text(root, file, label=clip(file), missing_code="INPUT_NOT_FOUND")[1]
        except AvtError:
            continue  # già tra i problemi della lettura
        if "--hash" not in text:
            yield Detail("NOT_REPRODUCIBLE", "warning",
                         "Versioni senza impronta (--hash): il contenuto non è verificabile",
                         clip(file))


def _npm_lock(eco: Ecosystem) -> str | None:
    names = {posixpath.basename(f): f for f in eco.lockfiles}
    return names.get("npm-shrinkwrap.json") or names.get("package-lock.json")


def _npm_hashes(root: Path, lock: str):
    """Due impronte diverse per la stessa versione, e pacchetti del registro senza impronta."""
    try:
        data = json.loads(inputs.read_text(root, lock, label=clip(lock),
                                           missing_code="INPUT_NOT_FOUND")[1])
    except (AvtError, ValueError, RecursionError):
        return
    seen: dict[tuple, str] = {}
    unverified = 0
    for name, entry in _npm_entries(data if isinstance(data, dict) else {}):
        version, resolved = entry.get("version"), entry.get("resolved")
        if entry.get("link") is True or entry.get("inBundle") or entry.get("bundled") or (
                isinstance(resolved, str) and not resolved.startswith(("http:", "https:"))):
            continue
        integrity = entry.get("integrity")
        if not isinstance(integrity, str) or not integrity:
            if not str(version).startswith(("file:", "git", "http")):
                unverified += 1
            continue
        for item in integrity.split():
            key = (name, str(version), item.split("-", 1)[0])
            if seen.setdefault(key, item) != item:
                yield Detail("HASH_MISMATCH", "error", f"{clip(name)} {clip(str(version))} ha due "
                             "impronte diverse nel lockfile", clip(lock))
    if unverified:
        yield Detail("NOT_REPRODUCIBLE", "warning",
                     f"{unverified} pacchetti senza impronta (integrity): il contenuto non è "
                     "verificabile", clip(lock))


def _npm_entries(data: dict):
    packages = data.get("packages")
    if isinstance(packages, dict):
        for path, entry in packages.items():
            _, marker, name = path.rpartition("node_modules/")
            if marker and isinstance(entry, dict):
                real = entry.get("name")
                yield (real if isinstance(real, str) else name), entry
        return
    pending = deque([data.get("dependencies")])
    while pending:
        tree = pending.popleft()
        for name, entry in tree.items() if isinstance(tree, dict) else ():
            if isinstance(entry, dict):
                yield name, entry
                pending.append(entry.get("dependencies"))
