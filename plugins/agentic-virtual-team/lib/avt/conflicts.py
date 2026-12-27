"""Conflitti di merge non risolti (N8): marcatori rimasti, percorsi non uniti, lockfile.

Un marcatore è una riga che inizia con sette `<`, sette `>` o sette `|` (la base, con lo stile diff3),
seguiti da uno spazio o dalla fine della riga: ne basta uno, perché un conflitto risolto a
metà ne lascia spesso uno solo. Una riga di `=======` da sola è un titolo Markdown e non conta. Chi
vuole citare un conflitto in un documento lo rientra: non ci sono eccezioni per tipo di file. I
marcatori più lunghi di sette contano solo in un blocco completo, salvo la lunghezza scelta con
l'attributo `conflict-marker-size`: da 4 a 20 si cerca anche quella, ogni altro valore si dichiara
(sotto 4 si confonderebbe con citazioni, tabelle e `>>>` di Python).

Senza `--files` si cercano in tutti i file tracciati del repository con `git grep`, che non lancia
filtri né textconv; `--text` perché un attributo `binary` non nasconda un file. Si guarda anche
l'indice: è ciò che entra nel commit, e un file con `working-tree-encoding` è UTF-8 solo lì."""

import posixpath
import re
from pathlib import Path

from avt import commits, deps, inputs, tools
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_LISTED = 1000
_SIZE = 7
_SIZES = {str(size): size for size in range(4, 21)}
_ATTRIBUTE = "conflict-marker-size"
_MARKER = re.compile(r"(<+|>+|\|+|=+)(?: .*)?", re.S)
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


def markers(text: str, usual: int = _SIZE) -> list[int]:
    """Righe (da 1) in cui inizia un conflitto rimasto o sta un marcatore isolato lungo `usual`."""
    found: list[int] = []
    start = size = 0  # blocco aperto: riga e lunghezza del marcatore
    middle = False
    for number, line in enumerate(text.split("\n"), 1):
        if line[:1] not in "<>=|" or (match := _MARKER.fullmatch(line.rstrip("\r"))) is None:
            continue
        kind, length = line[0], len(match[1])
        if length < usual:
            continue
        if kind == "=":
            middle = middle or (start > 0 and length == size)
        elif kind == "|":  # la base: apre un blocco solo se l'inizio non c'è più
            if not start or (length == usual and size != usual):
                start, size, middle = number, length, False
        elif kind == "<":
            if start and size == usual:
                found.append(start)
            start, size, middle = number, length, False
        elif start and length == size:
            if middle or size == usual:
                found.append(start)
            start = 0
        elif length == usual:
            found.append(number)
    if start and size == usual:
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


def _sizes(base: Path, files: list[str] | None) -> tuple[dict[str, int], list[str]]:
    """File con marcatori di lunghezza diversa da sette, e file con un valore che non si riconosce."""
    if files is None:  # i file tracciati in cui l'attributo ha un valore qualsiasi
        out = commits.ask(base, "ls-files", "-z", "--", ":(top)", f":(top,exclude,attr:!{_ATTRIBUTE})")
        files = list(dict.fromkeys(filter(None, out.split("\0"))))
    sizes: dict[str, int] = {}
    unclear: list[str] = []
    command = ["git", "check-attr", "-z", _ATTRIBUTE, "--"]
    for argv in tools.batches(command, files, cwd=base) if files else []:
        fields = commits.ask(base, *argv[1:]).split("\0")
        if len(fields) != 3 * (len(argv) - len(command)) + 1:
            raise AvtError("TOOL_ERROR", "uscita di git check-attr non leggibile")
        for name, value in zip(fields[::3], fields[2::3]):
            if value in _SIZES:
                sizes[name] = _SIZES[value]
            elif value not in ("unspecified", "set", "unset"):  # senza un numero git usa sette
                unclear.append(name)
    return sizes, unclear


def _candidates(base: Path, sizes: dict[str, int], *where: str) -> dict[str, None]:
    """File sotto `base` con una riga che inizia come un marcatore; `--cached` cerca nell'indice."""
    found: dict[str, None] = {}
    for size in sorted({_SIZE, *sizes.values()}):
        pattern = f"^({'<' * size}|{'>' * size}|[|]{{{size}}})"
        run = commits.git(base, "grep", *where, "-l", "-z", "--text", "--no-color",
                          "--no-recurse-submodules", "-E", "-e", pattern)
        if run.returncode not in (0, 1):
            raise commits.failed(run, "grep")
        found.update(dict.fromkeys(name for name in run.stdout.split("\0")
                                   if name and size in (_SIZE, sizes.get(name))))
    return found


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
    base, names = top, None
    if files is not None:  # un argomento sbagliato ferma tutto, come negli altri script
        base = Path(root)
        names = list(dict.fromkeys(
            rel_posix(*inputs.resolve(base, name, kind="file", label="File",
                                      missing_code="INPUT_NOT_FOUND")) for name in files))
    sizes, unclear = _sizes(base, names)
    staged = _candidates(base, sizes, "--cached")
    if names is None:
        names = list(_candidates(base, sizes))
    else:
        staged = {name: None for name in names if name in staged}
    total = skipped = 0

    def skip(name: str, reason: str) -> None:
        nonlocal skipped
        skipped += 1
        details.add(Detail("FILE_SKIPPED", "warning", reason, clip(name)))

    for name in unclear:
        skip(name, f"Attributo {_ATTRIBUTE} non previsto (ammessi da 4 a 20): cercati solo i marcatori "
             "di lunghezza normale")
    for name, indexed in [(name, False) for name in names] + [(name, True) for name in staged]:
        if indexed and name not in staged:  # già segnalato nel file
            continue
        if files is None and is_lockfile(name):  # l'inizio di riga basta: può superare il tetto
            locks.add(name)
            continue
        try:
            text = (commits.ask(base, "cat-file", "blob", f":./{name}") if indexed else
                    inputs.read_text(base, name, label="File", missing_code="INPUT_NOT_FOUND",
                                     raw_newlines=True)[1])
        except AvtError as exc:
            skip(name, f"File non controllato: {exc.message}")
            continue
        if "\0" in text:
            skip(name, "File binario: marcatori non cercati")
            continue
        lines = sorted({*markers(text), *markers(text, sizes.get(name, _SIZE))})
        total += len(lines)
        if lines and not indexed:
            staged.pop(name, None)
        if lines and is_lockfile(name):
            locks.add(name)
            continue
        for line in lines:
            details.add(Detail("CONFLICT_MARKER", "error", "Marcatore di conflitto rimasto"
                               + (" nell'indice di git, quindi nel prossimo commit" if indexed else ""),
                               f"{clip(name)}:{line}"))
    for path in sorted(locks):
        details.add(Detail("LOCKFILE_CONFLICT", "error", "Lockfile in conflitto: non si unisce a mano. "
                           "Risolvi il manifest, poi fallo rigenerare a DependencyManager", clip(path)))
    status = "fail" if details.error_total else "not_run" if skipped else "pass"
    return status, details.result(), {
        "unmerged": [clip(p) for p in list(stages)[:MAX_LISTED]], "unmerged_total": len(stages),
        "markers": total, "lockfiles": len(locks), "skipped": skipped}
