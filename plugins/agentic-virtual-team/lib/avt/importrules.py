"""Cicli di importazione e strati dell'architettura, dall'indice del codice (decisione N2).

Gli archi si ricalcolano dalle voci dell'indice con `repoindex.link`: Python, JavaScript e TypeScript.
Un ciclo che si chiude solo con import di tipi e un avviso; un import dentro una funzione conta come
gli altri, e il messaggio lo ricorda. Cio che non ha archi (altri linguaggi, file non analizzabili,
alias, import locali non risolti) si dichiara e l'esito non e mai `pass`. Tutto e iterativo e lineare
in file e archi."""

import os
import posixpath
from collections import Counter, deque
from collections.abc import Iterable
from pathlib import Path

from avt import config, globs, repoindex, sources
from avt.errors import AvtError
from avt.result import Detail
from avt.text import cap_details, clip

MAX_SHOWN = 8       # file di un ciclo nel messaggio
MAX_EXAMPLES = 5    # esempi negli avvisi che raggruppano piu file
# componenti con codice dentro, che l'indice non legge: non sono risorse come un .css
_COMPONENT_SUFFIXES = (".vue", ".svelte", ".astro")


def _components(edges: dict[str, list[str]]) -> list[list[str]]:
    """Componenti fortemente connesse con un ciclo (Tarjan, con una pila esplicita)."""
    number: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    found = []
    for start in sorted(edges):
        if start in number:
            continue
        number[start] = low[start] = len(number)
        stack.append(start)
        on_stack.add(start)
        work = [(start, iter(edges[start]))]
        while work:
            node, targets = work[-1]
            for target in targets:
                if target not in number:
                    number[target] = low[target] = len(number)
                    stack.append(target)
                    on_stack.add(target)
                    work.append((target, iter(edges.get(target, ()))))
                    break
                if target in on_stack:
                    low[node] = min(low[node], number[target])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == number[node]:
                    members = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        members.append(member)
                        if member == node:
                            break
                    if len(members) > 1 or node in edges.get(node, ()):
                        found.append(sorted(members))
    return sorted(found)


def _shortest_cycle(edges: dict[str, list[str]], members: list[str]) -> list[str]:
    """Il ciclo piu corto che passa dal primo file della componente (visita in ampiezza)."""
    start, inside = members[0], set(members)
    previous: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for target in edges.get(node, ()):
            if target == start:
                path = []
                step: str | None = node
                while step is not None:
                    path.append(step)
                    step = previous[step]
                return path[::-1]
            if target in inside and target not in previous:
                previous[target] = node
                queue.append(target)
    raise ValueError("la componente non contiene un ciclo")


def cycles(edges: dict[str, list[str]]) -> list[list[str]]:
    """Un ciclo per ogni gruppo di file che si importano a vicenda, in ordine di importazione;
    l'ultimo file importa il primo."""
    return [_shortest_cycle(edges, members) for members in _components(edges)]


def _cycle_detail(path: list[str], size: int, only_types: bool = False) -> Detail:
    shown = [clip(p) for p in path[:MAX_SHOWN]]
    if len(path) > MAX_SHOWN:
        shown.append(f"… (altri {len(path) - MAX_SHOWN} file)")
    group = (f"; il gruppo ha {size} file che dipendono uno dall'altro, possono esserci altri cicli"
             if size > len(path) else "")
    note = ("Si chiude solo con import di tipi: a esecuzione non esiste" if only_types else
            "Contano anche gli import dentro una funzione: leggili prima di giudicare")
    return Detail("IMPORT_CYCLE", "warning" if only_types else "error",
                  f"Ciclo di {len(path)} file: {' -> '.join([*shown, shown[0]])}{group}. {note}",
                  clip(path[0]))


def _examples(names: list[str]) -> str:
    more = f" e altri {len(names) - MAX_EXAMPLES}" if len(names) > MAX_EXAMPLES else ""
    return ", ".join(clip(n) for n in names[:MAX_EXAMPLES]) + more


def _owners(names: Iterable[str], layers: list[dict]) -> tuple[dict[str, list[int]], set[tuple]]:
    """(file -> strati che lo contengono, coppie (strato, glob) con almeno un file)."""
    owners: dict[str, list[int]] = {}
    used: set[tuple] = set()
    for name in names:
        hits = [(i, g) for i, layer in enumerate(layers) for g in layer["globs"]
                if globs.match(g, name)]
        used.update(hits)
        owners[name] = sorted({i for i, _ in hits})
    return owners, used


def _judge(edges: dict[str, list[str]], layers: list[dict],
           owners: dict[str, list[int]]) -> tuple[list[Detail], int]:
    """(rilievi, archi tra due file di strato certo)."""
    details = []
    judged = 0
    for origin in sorted(edges):
        for target in edges[origin]:
            source, dest = owners[origin], owners[target]
            if len(source) != 1 or len(dest) != 1:
                continue
            judged += 1
            if dest[0] < source[0]:
                details.append(Detail(
                    "LAYER_VIOLATION", "error",
                    f"Lo strato '{layers[source[0]]['name']}' importa '{layers[dest[0]]['name']}', "
                    f"che sta sopra: {clip(target)}", clip(origin)))
    linked = {*edges, *(t for targets in edges.values() for t in targets)}
    for path in sorted(p for p in linked if len(owners[p]) > 1):
        names = ", ".join(layers[i]["name"] for i in owners[path])
        details.append(Detail("LAYER_AMBIGUOUS", "error",
                              f"File in piu strati ({names}): i suoi import non sono controllati, "
                              "correggi i globs", clip(path)))
    unknown = sorted(p for p in linked if not owners[p])
    if unknown:
        details.append(Detail("LAYER_UNKNOWN", "warning",
                              f"{len(unknown)} file in nessuno strato, i loro import non sono "
                              f"controllati: {_examples(unknown)}"))
    return details, judged


def violations(edges: dict[str, list[str]], layers: list[dict]) -> list[Detail]:
    """Import che violano gli strati: `layers` va dall'alto al basso, e uno strato importa solo se
    stesso e quelli dopo di lui."""
    names = {*edges, *(t for targets in edges.values() for t in targets)}
    return _judge(edges, layers, _owners(names, layers)[0])[0]


def _stale(reason: str) -> AvtError:
    return AvtError("INDEX_STALE", f"Indice del codice {reason}: rigeneralo con repo-index.py build "
                    "--incremental (skill context-pack)", status="not_run")


def _texts(value) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) for x in value)


def _load(root: Path) -> tuple[dict, list[Detail]]:
    """L'indice, se descrive proprio i file di oggi; altrimenti `INDEX_STALE`."""
    try:
        index = repoindex.load(root)
    except RecursionError:
        index = None
    if index is None:
        raise _stale("assente o illeggibile")
    files = index["files"]
    if (index.get("schema_version") != repoindex.SCHEMA_VERSION
            or not all(isinstance(e, dict) and isinstance(e.get("language"), str)
                       and _texts(e.get("imports")) and _texts(e.get("type_imports", []))
                       for e in files.values())):
        raise _stale("con un formato non riconosciuto")
    unseen: list[Detail] = []
    present = repoindex.walk(root, None, unseen)
    for label in sorted(present.keys() | files.keys()):
        if label not in present:
            raise _stale(f"vecchio ({clip(label)} non esiste piu)")
        try:
            digest = sources.sha256_file(present[label])
        except OSError:
            digest = None
        if label not in files:
            if digest is not None:
                raise _stale(f"vecchio o parziale (manca {clip(label)})")
            unseen.append(Detail("FILE_SKIPPED", "warning", "File non leggibile", clip(label)))
        elif files[label].get("sha256") != digest:
            raise _stale(f"vecchio ({clip(label)} e cambiato)")
    return index, unseen


def _is_asset(root: Path, origin: str, spec: str) -> bool:
    """Il percorso relativo porta a un file che esiste e non e codice (stile, immagine, dati)."""
    if not spec.startswith("."):
        return False
    target = posixpath.normpath(posixpath.join(posixpath.dirname(origin), spec.partition("?")[0]))
    suffix = posixpath.splitext(target)[1].lower()
    if (target.startswith("..") or ":" in target or "\\" in target or "\0" in target or not suffix
            or suffix in _COMPONENT_SUFFIXES or suffix in repoindex.LANGUAGES):
        return False
    return os.path.isfile(root / target)


def _unseen(root: Path, files: dict[str, dict], links: repoindex.Links) -> list[Detail]:
    """Codice presente nell'indice i cui import non si conoscono."""
    details = []
    others = Counter(e["language"] for e in files.values()
                     if e["language"] not in repoindex.PARSED_LANGUAGES)
    if others:
        listed = ", ".join(f"{clip(name)} ({n})" for name, n in sorted(others.items()))
        details.append(Detail("PARSER_MISSING", "warning",
                              f"Import non letti, cicli e strati non controllati per: {listed}"))
    details += [Detail("FILE_SKIPPED", "warning", clip(e["problem"]), clip(name))
                for name, e in files.items() if e.get("problem")]
    lost = [f"{clip(name)} ({clip(spec)})" for name, spec in links.lost
            if files[name]["language"] == "python" or not _is_asset(root, name, spec)]
    if lost:
        details.append(Detail("IMPORTS_NOT_CHECKED", "warning",
                              f"{len(lost)} import che sembrano interni, non collegati a un file certo "
                              f"(alias, componenti, file mancanti o piu candidati): {_examples(lost)}"))
    return details


def check(root: Path) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) per il progetto in `root`."""
    try:
        layers = config.architecture_layers(config.load_project(root))
    except AvtError as exc:
        if exc.code != "CONFIG_MISSING":
            raise
        layers = []
    index, unseen = _load(root)
    files = index["files"]
    links = repoindex.link(files, repoindex.js_aliases(root, files, unseen))
    edges = links.graph
    unseen += _unseen(root, files, links)
    if not files:
        unseen.append(Detail("NO_FILES", "warning", "Nessun file di codice nell'indice"))
    total = sum(len(t) for t in edges.values())
    judged = 0
    empty = False
    errors: list[Detail] = []
    notes: list[Detail] = []
    if layers:
        owners, used = _owners(files, layers)
        found, judged = _judge(edges, layers, owners)
        errors = [d for d in found if d.severity == "error"]
        notes = [d for d in found if d.severity != "error"]
        for i, layer in enumerate(layers):
            unused = [g for g in layer["globs"] if (i, g) not in used]
            if len(unused) == len(layer["globs"]):
                empty = True
                notes.append(Detail("LAYER_EMPTY", "warning", f"Lo strato '{layer['name']}' non contiene "
                                    "file, non e controllato: correggi i globs o toglilo"))
            elif unused:
                notes.append(Detail("LAYER_EMPTY", "warning", f"Strato '{layer['name']}': nessun file per "
                                    + ", ".join(clip(g) for g in unused)))
    else:
        notes.append(Detail("LAYERS_NOT_CONFIGURED", "info",
                            "architecture.layers manca in project.yaml: controllati solo i cicli"))
    runtime = {name: kept for name, targets in edges.items()
               if (kept := [t for t in targets if (name, t) not in links.type_only])}
    components = _components(runtime)
    errors += [_cycle_detail(_shortest_cycle(runtime, members), len(members))
               for members in components]
    looping = {name for members in components for name in members}
    typed = [m for m in _components(edges) if looping.isdisjoint(m)] if links.type_only else []
    notes += [_cycle_detail(_shortest_cycle(edges, members), len(members), True) for members in typed]
    if errors:
        status = "fail"
    elif unseen or empty or (layers and total and not judged):
        status = "not_run"
    else:
        status = "pass"
    languages: dict[bool, Counter] = {True: Counter(), False: Counter()}
    for entry in files.values():
        read = entry["language"] in repoindex.PARSED_LANGUAGES and not entry.get("problem")
        languages[read][entry["language"]] += 1
    extra = {"files": len(files), "checked": dict(sorted(languages[True].items())),
             "unchecked": dict(sorted(languages[False].items())), "edges": total, "edges_judged": judged,
             "layers": [layer["name"] for layer in layers], "cycles_total": len(components),
             "type_cycles_total": len(typed),
             "violations_total": sum(d.code == "LAYER_VIOLATION" for d in errors)}
    return status, extra, cap_details([*errors, *unseen, *notes])
