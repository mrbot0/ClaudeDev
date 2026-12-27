"""Ordine di porting dei moduli, dal grafo degli import dell'indice del codice (decisioni Q1-Q3).

Un livello contiene i moduli che dipendono solo dai livelli precedenti; un ciclo e un gruppo da portare
insieme. L'indice deve descrivere i file di oggi (`importrules._load`). Il grafo comprende anche i file
fuori dalla cartella che questa raggiunge: una dipendenza che passa da li conta nell'ordine. Cio che non
si e letto (altri linguaggi, file con errori, import non risolti, collegamenti) si dichiara e l'esito
non e mai `pass`: `NOT_CODE` elenca cio che non e codice, ogni altro file di testo lo e. File di
costruzione, pagine e modelli (`NOTED`) si elencano soltanto. Tutto e iterativo e lineare in file e archi."""

import os
import posixpath
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from avt import importrules, inputs, paths, repoindex
from avt.links import is_link
from avt.redact import redact
from avt.result import Detail
from avt.text import cap_details, clip

# documenti, dati, configurazione, stili, immagini. Cio che non e qui si dichiara non letto
NOT_CODE = frozenset(
    ".md .markdown .rst .txt .adoc .log .csv .tsv .json .jsonl .ndjson .json5 .jsonc .yaml .yml .toml .ini "
    ".cfg .conf .properties .xml .xsd .plist .lock .sum .map .snap .po .pot .css .scss .sass .less .svg "
    ".png .jpg .jpeg .gif .webp .ico .bmp .tif .tiff .pdf .woff .woff2 .ttf .otf .eot .mp3 .mp4 .wav .zip .gz "
    ".tar .7z .docx .xlsx .pptx .pem .crt".split())
NOT_CODE_NAMES = frozenset({"license", "licence", "copying", "notice", "readme", "changelog", "changes",
                            "authors", "contributors", "version", "codeowners"})
# file di costruzione, pagine e modelli: si elencano, ma non rendono incompleta la lettura
NOTED = frozenset(".html .htm .in .j2 .jinja .jinja2 .ejs .hbs .handlebars .mustache .tmpl .tpl .erb .njk "
                  ".liquid .pug .haml".split())
NOTED_NAMES = frozenset({"makefile", "dockerfile", "jenkinsfile"})
_HEAD_BYTES = 8192


@dataclass
class Scope:
    """I file di una cartella (o un solo file) dell'indice, e cio che non si e letto."""
    label: str
    files: dict[str, dict] = field(default_factory=dict)   # letti
    unread: list[str] = field(default_factory=list)        # codice non letto
    details: list[Detail] = field(default_factory=list)    # motivi per cui non e completa
    notes: list[Detail] = field(default_factory=list)      # avvisi che non la rendono incompleta

    @property
    def complete(self) -> bool:
        return not self.details


def locate(root: Path, arg: str, option: str, kind: str = "dir") -> str:
    """L'etichetta, relativa alla radice, di un argomento controllato; '' e la radice."""
    base, path = inputs.resolve(root, arg, kind=kind, label=option, missing_code="INPUT_NOT_FOUND")
    label = paths.rel_posix(base, path)
    return "" if label == "." else label


def inside(name: str, label: str) -> bool:
    return not label or name == label or name.startswith(label + "/")


def _outside_index(root: Path, label: str) -> tuple[dict[str, str], list[str]]:
    """(codice che l'indice non elenca -> come chiamarlo, cartelle escluse dall'indice che ne contengono)."""
    start = root / label if label else root
    found: dict[str, str] = {}
    skipped: list[str] = []
    for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
        here = Path(dirpath)
        for name in dirnames:
            # le altre cartelle escluse sono pacchetti installati o prodotti da uno strumento
            if name in ("build", "dist") and _has_code(here / name):
                skipped.append(repoindex._label(root, here / name))
        dirnames[:] = sorted(n for n in dirnames
                             if n not in repoindex.EXCLUDED_DIRS and not is_link(here / n))
        for name in filenames:
            if not repoindex.is_code(name) and _may_be_code(here / name):
                found[repoindex._label(root, here / name)] = _language(name)
    if start.is_file() and not repoindex.is_code(start.name):
        found[label] = _language(start.name)
    return found, skipped


def _is_noted(name: str) -> bool:
    base = posixpath.basename(name).lower()
    return posixpath.splitext(base)[1] in NOTED or base.partition(".")[0] in NOTED_NAMES


def _language(name: str) -> str:
    return clip(posixpath.splitext(name)[1].lower() or name, 40)


def _has_code(folder: Path) -> bool:
    return any(repoindex.is_code(name) for _, _, names in os.walk(folder, followlinks=False)
               for name in names)


def _may_be_code(path: Path) -> bool:
    """Un file di testo non vuoto che `NOT_CODE` non conosce. I nomi che cominciano con un punto sono
    configurazione; un file che non si apre conta come codice."""
    stem, suffix = os.path.splitext(path.name.lower())
    if suffix in NOT_CODE or stem.startswith(".") or not suffix and stem in NOT_CODE_NAMES:
        return False
    if is_link(path):
        return True
    try:
        with open(path, "rb") as handle:
            head = handle.read(_HEAD_BYTES)
    except OSError:
        return True
    return bool(head) and (b"\0" not in head or head[:2] in (b"\xff\xfe", b"\xfe\xff"))


def scope(root: Path, label: str, entries: dict[str, dict], unseen: list[Detail],
          parsed: frozenset[str] = repoindex.PARSED_LANGUAGES) -> Scope:
    """La parte di `entries` (i file dell'indice) sotto `label`, con cio che non si e letto."""
    out = Scope(label)
    languages: Counter = Counter()
    others, skipped = _outside_index(root, label)
    noted = sorted(n for n in others if _is_noted(n))
    for name in noted:
        del others[name]
    for name, entry in entries.items():
        if not inside(name, label):
            continue
        if entry["language"] not in parsed:
            others[name] = entry["language"]
        elif entry.get("problem"):
            out.unread.append(name)
            out.details.append(Detail("FILE_SKIPPED", "warning", clip(redact(entry["problem"])), clip(name)))
        else:
            out.files[name] = entry
    languages.update(others.values())
    out.unread = sorted([*out.unread, *others, *noted])
    if noted:
        out.notes.append(Detail("FILE_SKIPPED", "warning",
                                f"{len(noted)} file di costruzione, pagine o modelli, non letti: guardali a mano. "
                                f"{importrules._examples(noted)}", clip(label or ".")))
    if languages:
        listed = importrules._examples([f"{name} ({n})" for name, n in languages.most_common()])
        out.details.append(Detail("PARSER_MISSING", "warning",
                                  f"File di testo non letti, che possono essere codice: {listed}. Leggili a mano",
                                  clip(label or ".")))
    out.details += [Detail("FILE_SKIPPED", "warning",
                           "Cartella esclusa dall'indice, ma contiene codice", clip(name))
                    for name in skipped]
    out.details += [d for d in unseen if inside(d.where or "", label)]
    return out


def levels(graph: dict[str, list[str]], nodes: set[str]) -> list[list[dict]]:
    """I gruppi di `nodes` a livelli: `{"modules", "cycle"}`. `graph`: chi importa -> importati."""
    edges = {node: graph.get(node, []) for node in sorted(nodes)}
    groups = importrules._components(edges)
    of = {name: i for i, members in enumerate(groups) for name in members}
    cyclic = len(groups)
    for node in edges:
        if node not in of:
            of[node] = len(groups)
            groups.append([node])
    needs: list[set[int]] = [set() for _ in groups]
    users: list[list[int]] = [[] for _ in groups]
    for origin, targets in edges.items():
        for target in targets:
            here, there = of[origin], of[target]
            if here != there and there not in needs[here]:
                needs[here].add(there)
                users[there].append(here)
    waiting = [len(n) for n in needs]
    ready = [i for i, n in enumerate(waiting) if not n]
    out = []
    while ready:
        out.append(sorted(({"modules": groups[i], "cycle": i < cyclic} for i in ready),
                          key=lambda g: g["modules"]))
        following = []
        for done in ready:
            for user in users[done]:
                waiting[user] -= 1
                if not waiting[user]:
                    following.append(user)
        ready = following
    return out


def _reachable(graph: dict[str, list[str]], start: set[str]) -> set[str]:
    seen, stack = set(start), list(start)
    while stack:
        for target in graph.get(stack.pop(), ()):
            if target not in seen:
                seen.add(target)
                stack.append(target)
    return seen


def _above(name: str) -> Iterator[str]:
    """Le cartelle sopra un file, dalla piu vicina alla radice."""
    while name:
        name = posixpath.dirname(name)
        yield name


class _Disk:
    """Moduli che stanno sul disco accanto a chi li importa ma non nell'indice (`build/`, `.pyx`)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._names: dict[str, dict[str, bool]] = {}   # cartella -> {nome: e una cartella}
        self._code: dict[str, bool] = {}

    def has(self, origin: str, first: str) -> bool:
        for folder in _above(origin):
            is_folder = self._in(folder).get(first)
            if is_folder is False or is_folder and self._has_code(posixpath.join(folder, first)):
                return True
        return False

    def _has_code(self, folder: str) -> bool:
        if folder not in self._code:
            self._code[folder] = _has_code(self.root / folder)
        return self._code[folder]

    def _in(self, folder: str) -> dict[str, bool]:
        if folder not in self._names:
            names = self._names[folder] = {}
            try:
                for name in sorted(os.listdir(self.root / folder)):
                    if os.path.isdir(self.root / folder / name):
                        names.setdefault(name, True)
                    elif os.path.splitext(name)[1].lower() not in NOT_CODE:
                        names[name.partition(".")[0]] = False
            except OSError:
                pass
        return self._names[folder]


def _python_links(root: Path, entries: dict[str, dict], links: repoindex.Links) -> list[tuple[str, str]]:
    """Aggiunge gli archi che `repoindex.link` non da: i moduli con un nome della libreria standard, se
    stanno accanto a chi importa o in una cartella superiore. Import che portano a codice fuori
    dall'indice finiscono in `links.lost`. Restituisce gli archi aggiunti, da mostrare."""
    added = []
    known = repoindex.python_modules(entries)
    disk = _Disk(root)
    for name, entry in entries.items():
        if entry["language"] != "python":
            continue
        new = set()
        for spec in entry.get("imports") or ():
            if spec.startswith("."):
                continue
            parts = spec.split(".")
            if parts[0] not in sys.stdlib_module_names:
                if parts[0] not in known and disk.has(name, parts[0]):
                    links.lost.append((name, spec))
                continue
            found = _standard_name(name, parts, entries)
            if found and found != name and found not in links.graph.get(name, ()):
                new.add(found)
        if new:
            links.graph[name] = sorted({*links.graph.get(name, ()), *new})
            added += [(name, target) for target in sorted(new)]
    return added


def _standard_name(origin: str, parts: list[str], entries: dict[str, dict]) -> str | None:
    """Il modulo locale di `import <nome della libreria standard>` piu vicino a `origin`."""
    for folder in _above(origin):
        for chunk in (parts, parts[:-1]):
            target = posixpath.join(folder, *chunk)
            for candidate in (target + ".py", posixpath.join(target, "__init__.py")) if chunk else ():
                if candidate in entries:
                    return candidate
    return None


def order(root: Path, arg: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) per la cartella `arg` del progetto in `root`."""
    label = locate(root, arg, "--path")
    entries, unseen = importrules._load(root)
    here = scope(root, label, entries, unseen)
    aliases = repoindex.js_aliases(root, entries, here.details)
    links = repoindex.link(entries, aliases)
    shadows = _python_links(root, entries, links)
    nodes = _reachable(links.graph, set(here.files))
    result = []
    for level in levels(links.graph, nodes):
        kept = []
        for group in level:
            modules = [m for m in group["modules"] if m in here.files]
            outside = [m for m in group["modules"] if m not in here.files]
            if modules:
                kept.append({"modules": modules, "cycle": group["cycle"],
                             **({"outside": outside} if outside else {})})
        if kept:
            result.append(kept)
    details = list(here.details)
    lost = [f"{clip(name)} ({clip(redact(spec))})" for name, spec in links.lost if name in nodes
            and (entries[name]["language"] == "python" or not importrules._is_asset(root, name, spec))]
    if lost:
        details.append(Detail("IMPORTS_NOT_CHECKED", "warning",
                              f"{len(lost)} import che sembrano interni non portano a un file certo: "
                              f"l'ordine puo essere sbagliato. {importrules._examples(lost)}"))
    details += [Detail("FILE_SKIPPED", "warning", clip(redact(entries[name]["problem"])), clip(name))
                for name in sorted(nodes - here.files.keys()) if entries[name].get("problem")]
    if not here.files:
        details.append(Detail("NO_FILES", "warning", "Nessun file letto nella cartella", clip(label or ".")))
    status = "not_run" if details else "pass"
    details += here.notes
    cycles = [g for level in result for g in level if g["cycle"]]
    for group in cycles:
        members = [*group["modules"], *group.get("outside", ())]
        details.append(Detail("IMPORT_CYCLE", "warning",
                              f"{len(members)} file si importano a vicenda, da portare insieme: "
                              f"{importrules._examples(members)}", clip(members[0])))
    shadows = [f"{clip(name)} -> {clip(target)}" for name, target in shadows if name in nodes]
    if shadows:
        details.append(Detail("DEPENDENCY_LOCAL_NAME", "info",
                              f"{len(shadows)} import con il nome di un modulo della libreria standard, collegati "
                              f"al file locale: {importrules._examples(shadows)}"))
    outside = sorted(n for n in nodes if not inside(n, label))
    if outside:
        details.append(Detail("DEPENDENCY_OUTSIDE", "warning",
                              f"{len(outside)} file fuori dalla cartella servono ai moduli da portare: "
                              f"{importrules._examples(outside)}"))
    extra = {"files": len(here.files), "levels": result, "cycles": len(cycles), "unread": here.unread,
             "unresolved": len(lost), "outside": len(outside)}
    return status, extra, cap_details(details)
