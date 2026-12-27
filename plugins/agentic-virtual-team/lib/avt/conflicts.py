"""Conflitti di merge non risolti (N8): marcatori rimasti, percorsi non uniti, lockfile.

Un marcatore è una riga che inizia con sette `<`, sette `>` o sette `|` (la base, con lo stile diff3),
seguiti da uno spazio o dalla fine della riga: ne basta uno, perché un conflitto risolto a
metà ne lascia spesso uno solo. Una riga di `=======` da sola è un titolo Markdown e non conta. Chi
vuole citare un conflitto in un documento lo rientra: non ci sono eccezioni per tipo di file. I
marcatori più lunghi di sette (attributo `conflict-marker-size`) contano solo in un blocco completo.

Senza `--files` si cercano in tutti i file tracciati del repository con `git grep`, che non lancia
filtri né textconv; `--text` perché un attributo `binary` non nasconda un file."""

import posixpath
import re
from pathlib import Path

from avt import commits, deps, inputs
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_LISTED = 1000
_SIZE = 7
_MARKER = re.compile(r"(<{7,}|>{7,}|\|{7,}|={7,})(?: .*)?", re.S)
_LOCKS = {name.lower() for name in deps._LOCKFILES} | {
    "packages.lock.json", ".terraform.lock.hcl", "package.resolved"}
_STAGES = {"12": "cancellato dall'altro ramo, modificato da questo",
           "13": "cancellato da questo ramo, modificato dall'altro",
           "23": "aggiunto da entrambi i rami", "123": "modificato da entrambi i rami",
           "1": "cancellato o rinominato da entrambi i rami",
           "2": "aggiunto da questo ramo", "3": "aggiunto dall'altro ramo"}


def is_lockfile(path: str) -> bool:
    name = posixpath.basename(path).lower()
    return name in _LOCKS or name.endswith((".lock", ".lockb", ".lockfile"))


def markers(text: str) -> list[int]:
    """Righe (da 1) in cui inizia un conflitto rimasto o sta un marcatore isolato."""
    found: list[int] = []
    start = size = 0  # blocco aperto: riga e lunghezza del marcatore
    middle = False
    for number, line in enumerate(text.split("\n"), 1):
        if line[:1] not in "<>=|" or (match := _MARKER.fullmatch(line.rstrip("\r"))) is None:
            continue
        kind, length = line[0], len(match[1])
        if kind == "=":
            middle = middle or (start > 0 and length == size)
        elif kind == "|":  # la base: apre un blocco solo se l'inizio non c'è più
            if not start or (length == _SIZE and size != _SIZE):
                start, size, middle = number, length, False
        elif kind == "<":
            if start and size == _SIZE:
                found.append(start)
            start, size, middle = number, length, False
        elif start and length == size:
            if middle or size == _SIZE:
                found.append(start)
            start = 0
        elif length == _SIZE:
            found.append(number)
    if start and size == _SIZE:
        found.append(start)
    return sorted(found)


def _unmerged(top: Path) -> dict[str, str]:
    """Percorsi non uniti, relativi alla cima del repository, con le versioni presenti nell'indice."""
    stages: dict[str, str] = {}
    for entry in commits.ask(top, "ls-files", "--unmerged", "-z").split("\0"):
        info, tab, path = entry.partition("\t")
        if tab:
            stages[path] = stages.get(path, "") + info[-1:]
    return stages


def _candidates(top: Path) -> list[str]:
    run = commits.git(top, "grep", "-l", "-z", "--text", "--no-color", "--no-recurse-submodules",
                      "-E", "-e", "^(<<<<<<<|>>>>>>>|[|]{7})")
    if run.returncode not in (0, 1):
        raise commits.failed(run, "grep")
    return [path for path in run.stdout.split("\0") if path]


def check(root: Path, files: list[str] | None) -> tuple[str, list[Detail], dict]:
    """Esito, dettagli ed extra. I percorsi non uniti si cercano sempre in tutto il repository; i
    marcatori nei `files` dati o, senza, nei file tracciati."""
    top = Path(commits.ask(root, "rev-parse", "--show-toplevel").rstrip("\r\n"))
    details = CappedDetails()
    stages = _unmerged(top)
    locks = {path for path in stages if is_lockfile(path)}
    for path, stage in stages.items():
        if path not in locks:
            details.add(Detail("UNMERGED_PATH", "error", "Percorso non ancora unito: "
                               + _STAGES.get(stage, "stato non riconosciuto"), clip(path)))
    if files is None:
        base, names = top, _candidates(top)
    else:  # un argomento sbagliato ferma tutto, come negli altri script
        base = Path(root)
        names = list(dict.fromkeys(
            rel_posix(*inputs.resolve(base, name, kind="file", label="File",
                                      missing_code="INPUT_NOT_FOUND")) for name in files))
    total = skipped = 0
    for name in names:
        if files is None and is_lockfile(name):  # l'inizio di riga basta: può superare il tetto
            locks.add(name)
            continue
        try:
            text = inputs.read_text(base, name, label="File", missing_code="INPUT_NOT_FOUND",
                                    raw_newlines=True)[1]
        except AvtError as exc:
            skipped += 1
            details.add(Detail("FILE_SKIPPED", "warning", f"File non controllato: {exc.message}",
                               clip(name)))
            continue
        if "\0" in text:
            skipped += 1
            details.add(Detail("FILE_SKIPPED", "warning", "File binario: marcatori non cercati",
                               clip(name)))
            continue
        lines = markers(text)
        total += len(lines)
        if lines and is_lockfile(name):
            locks.add(name)
            continue
        for line in lines:
            details.add(Detail("CONFLICT_MARKER", "error", "Marcatore di conflitto rimasto",
                               f"{clip(name)}:{line}"))
    for path in sorted(locks):
        details.add(Detail("LOCKFILE_CONFLICT", "error", "Lockfile in conflitto: non si unisce a mano. "
                           "Risolvi il manifest, poi fallo rigenerare a DependencyManager", clip(path)))
    status = "fail" if details.error_total else "not_run" if skipped else "pass"
    return status, details.result(), {
        "unmerged": [clip(p) for p in list(stages)[:MAX_LISTED]], "unmerged_total": len(stages),
        "markers": total, "lockfiles": len(locks), "skipped": skipped}
