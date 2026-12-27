"""Regole sul piano delle wave: grafo delle dipendenze, file, interfacce e copertura (H15).

`avt.waves` resta l'unico lettore dei file di wave; qui si lavora sulle strutture già lette.
Le visite del grafo sono iterative: un piano con migliaia di wave in catena non esaurisce la pila.
"""

import posixpath
import re
from pathlib import Path

from avt import flows, links, portgate, requirements, waves
from avt.errors import AvtError
from avt.requirements import MAX_INPUT_BYTES, Document
from avt.result import Detail

MAX_CYCLES = 100  # tetto ai cicli riportati: oltre, il piano è comunque da rifare
EXIT_SECTION = "controllo di uscita"

# `\d` di proposito (T8): un produttore con cifre non ASCII risulta inesistente, non ignorato
_PRODUCER = re.compile(r"\(\s*(W\d{2,}-T\d{2,})\s*\)")
_IDENT = re.compile(r"[A-Za-z_][\w.]*")
_STEP = re.compile(r"^\s*[-*]\s+\[[ xX]\]", re.M)


def _where(root: Path, path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except (ValueError, OSError):
        return Path(path).as_posix()


def load_dir(root: Path, arg: str) -> tuple[list[waves.Wave], list[Detail]]:
    """Legge `wave-*.md` della cartella `arg` (relativa alla radice o assoluta).

    Cartella assente o senza wave → `WAVES_NOT_FOUND` (fail). Un file che `parse_wave` rifiuta,
    troppo grande o che ripete l'ID di un'altra wave diventa un rilievo `WAVE_INVALID` /
    `INPUT_TOO_LARGE` e gli altri si leggono lo stesso."""
    folder = Path(arg)
    if not folder.is_absolute():
        folder = Path(root) / folder
    if not folder.is_dir():
        raise AvtError("WAVES_NOT_FOUND", f"Cartella delle wave non trovata: {arg}", status="fail")
    files = sorted(p for p in folder.glob("wave-*.md") if p.is_file())
    if not files:
        raise AvtError("WAVES_NOT_FOUND", f"Nessun file wave-*.md in {arg}", status="fail")
    found: list[waves.Wave] = []
    details: list[Detail] = []
    seen: dict[str, str] = {}
    for path in files:
        where = _where(root, path)
        try:
            if path.stat().st_size > MAX_INPUT_BYTES:
                details.append(Detail("INPUT_TOO_LARGE", "error",
                                      f"{where} supera {MAX_INPUT_BYTES} byte: non viene letto", where))
                continue
            wave = waves.parse_wave(path)
        except AvtError as exc:
            details.append(Detail("WAVE_INVALID", "error", exc.message, where))
            continue
        except OSError as exc:
            details.append(Detail("WAVE_INVALID", "error", f"{where} illeggibile ({exc})", where))
            continue
        if wave.id in seen:
            details.append(Detail("WAVE_INVALID", "error",
                                  f"La wave {wave.id} è dichiarata anche in {seen[wave.id]}", where))
            continue
        seen[wave.id] = where
        found.append(wave)
    return found, details


def _deps(wave: waves.Wave) -> list[str]:
    value = wave.meta.get("depends_on")
    if not isinstance(value, list):
        return []
    return [d for d in value if isinstance(d, str)]


def _graph(waves_: list[waves.Wave]) -> dict[str, list[str]]:
    """wave → dipendenze note (quelle sconosciute le segnala `DEPENDENCY_UNKNOWN`)."""
    known = {w.id for w in waves_}
    return {w.id: list(dict.fromkeys(d for d in _deps(w) if d in known)) for w in waves_}


def cycles(waves_: list[waves.Wave]) -> list[list[str]]:
    """Cicli di `depends_on` (anche una wave su sé stessa), al massimo `MAX_CYCLES`.

    Visita iterativa a tre colori: ogni ciclo è il tratto di cammino dal nodo raggiunto di nuovo
    fino alla cima, ruotato in modo da cominciare dall'ID minore e chiuso sul primo nodo."""
    graph = _graph(waves_)
    colour: dict[str, int] = {}  # assente = bianco, 1 = grigio, 2 = nero
    found: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for start in sorted(graph):
        if start in colour:
            continue
        colour[start] = 1
        path = [start]
        position = {start: 0}
        stack = [(start, iter(sorted(graph[start])))]
        while stack:
            node, children = stack[-1]
            advanced = False
            for child in children:
                state = colour.get(child)
                if state is None:
                    colour[child] = 1
                    position[child] = len(path)
                    path.append(child)
                    stack.append((child, iter(sorted(graph[child]))))
                    advanced = True
                    break
                if state == 1 and len(found) < MAX_CYCLES:
                    ring = path[position[child]:]
                    pivot = ring.index(min(ring))
                    ring = ring[pivot:] + ring[:pivot]
                    if tuple(ring) not in seen:
                        seen.add(tuple(ring))
                        found.append(ring + [ring[0]])
            if not advanced:
                stack.pop()
                colour[node] = 2
                path.pop()
                del position[node]
    return found


def ancestors(waves_: list[waves.Wave]) -> dict[str, set[str]]:
    """Per ogni wave, le dipendenze transitive (visita iterativa; termina anche sui cicli)."""
    graph = _graph(waves_)
    out: dict[str, set[str]] = {}
    for wave_id in graph:
        reached: set[str] = set()
        todo = list(graph[wave_id])
        while todo:
            node = todo.pop()
            if node not in reached:
                reached.add(node)
                todo.extend(graph[node])
        out[wave_id] = reached
    return out


def _reaches(graph: dict[str, list[str]], start: str, target: str) -> bool:
    """`target` è tra le dipendenze transitive di `start` (esce alla prima occorrenza)."""
    seen: set[str] = set()
    todo = list(graph.get(start, ()))
    while todo:
        node = todo.pop()
        if node == target:
            return True
        if node not in seen:
            seen.add(node)
            todo.extend(graph.get(node, ()))
    return False


def _norm_path(raw: str) -> str:
    text = raw.strip().replace("\\", "/")
    return posixpath.normpath(text) if text else text


def _name(entry: str) -> str | None:
    match = _IDENT.search(entry)
    return match.group(0).strip(".") if match else None


def _same_name(a: str, b: str) -> bool:
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _interfaces(wave: waves.Wave, task: waves.Task, by_id: dict[str, waves.Wave],
                graph: dict[str, list[str]]) -> list[Detail]:
    out = []
    for entry in task.uses:
        reason = _iface_problem(wave, entry, by_id, graph)
        if reason:
            out.append(Detail("IFACE_NOT_PRODUCED", "error",
                              f"{task.id}: {entry[:80]!r}: {reason}", task.id))
    return out


def _iface_problem(wave: waves.Wave, entry: str, by_id: dict[str, waves.Wave],
                   graph: dict[str, list[str]]) -> str | None:
    name = _name(entry)
    if name is None:
        return "nome dell'interfaccia non riconoscibile"
    producers = _PRODUCER.findall(entry)
    if not producers:
        return "nessun task produttore tra parentesi"
    producer = producers[-1]
    producer_wave = by_id.get(producer.split("-")[0])
    produced = producer_wave.tasks.get(producer) if producer_wave else None
    if produced is None:
        return f"il task produttore {producer} non esiste"
    if producer_wave.id == wave.id:
        return f"il produttore {producer} sta nella stessa wave"
    if not _reaches(graph, wave.id, producer_wave.id):
        return (f"la wave {producer_wave.id} del produttore {producer} non è tra le "
                f"dipendenze di {wave.id}")
    if not any(n and _same_name(name, n) for n in map(_name, produced.produces)):
        return f"{producer} non produce {name}"
    return None


def validate(root: Path, waves_: list[waves.Wave], doc: Document, max_tasks: int) -> list[Detail]:
    """Controlli di H15 sulle wave lette; ogni rilievo `error` rende `fail` il piano."""
    out: list[Detail] = []
    by_id = {w.id: w for w in waves_}
    graph = _graph(waves_)
    defined = requirements.defined_ids(doc)
    cited: set[str] = set()
    port = flows.is_port(root)

    for ring in cycles(waves_):
        out.append(Detail("DEPENDENCY_CYCLE", "error",
                          "Dipendenze circolari: " + " -> ".join(ring), ring[0]))
    for wave in waves_:
        where = _where(root, wave.path)
        raw = wave.meta.get("depends_on")
        if raw is not None and (not isinstance(raw, list) or not all(isinstance(d, str) for d in raw)):
            out.append(Detail("WAVE_INVALID", "error",
                              f"{wave.id}: depends_on deve essere un elenco di ID di wave", where))
        problem = portgate.problem(root, wave)
        if problem:
            out.append(Detail("WAVE_INVALID", "error", f"{wave.id}: {problem}", where))
        ported = [t.id for t in wave.tasks.values() if "codeporting" in (t.agent or "").casefold()]
        if port and not problem and len(ported) > len(set(wave.meta.get("port_modules") or [])):
            out.append(Detail("WAVE_INVALID", "warning", f"{wave.id}: {len(ported)} task di CodePorting e "
                              f"{len(set(wave.meta.get('port_modules') or []))} moduli in port_modules. Se un modulo manca "
                              "dall'elenco, il gate della wave non lo controlla", where))
        for dep in dict.fromkeys(_deps(wave)):
            if dep not in by_id:
                out.append(Detail("DEPENDENCY_UNKNOWN", "error",
                                  f"{wave.id} dipende da {dep}, che non esiste", wave.id))
        if len(wave.tasks) > max_tasks:
            out.append(Detail("WAVE_TOO_LARGE", "error",
                              f"{wave.id} ha {len(wave.tasks)} task, al massimo {max_tasks}", where))
        exit_text = next((t for k, t in wave.sections.items() if k.strip().casefold() == EXIT_SECTION), "")
        if not exit_text.strip():
            out.append(Detail("TASK_WITHOUT_EXIT", "error",
                              f"{wave.id}: manca la sezione '## Controllo di uscita' o è vuota", where))
        owners: dict[str, list[str]] = {}
        for task in wave.tasks.values():
            for problem in task.problems:
                out.append(Detail("WAVE_INVALID", "error", f"{task.id}: {problem}", task.id))
            for path in dict.fromkeys(_norm_path(f) for f in task.files):
                owners.setdefault(path, []).append(task.id)
            if not task.tests:
                out.append(Detail("TASK_WITHOUT_TEST", "error",
                                  f"{task.id} non ha un file di test", task.id))
            if not _STEP.search(task.text):
                out.append(Detail("TASK_WITHOUT_EXIT", "error",
                                  f"{task.id} non ha passi '- [ ]'", task.id))
            for req_id in dict.fromkeys(task.requirements):
                cited.add(req_id)
                if req_id not in defined:
                    out.append(Detail("UNDEFINED_ID", "warning",
                                      f"{task.id} cita {req_id}, che il documento non definisce",
                                      task.id))
            out += _interfaces(wave, task, by_id, graph)
        for path, ids in owners.items():
            if len(ids) > 1:
                out.append(Detail("WAVE_FILE_OVERLAP", "error",
                                  f"{wave.id}: il file {path} è toccato da {', '.join(ids)}", wave.id))
    for req in doc.requirements:
        if req.status == "approvato" and req.id not in cited:
            out.append(Detail("REQ_NOT_COVERED", "error",
                              f"{req.id} è approvato ma nessun task lo cita", req.id))
    out += _index_mismatch(root, waves_, by_id)
    return out


def _index_mismatch(root: Path, waves_: list[waves.Wave], by_id: dict) -> list[Detail]:
    """`00-indice.md` della stessa cartella delle wave (se c'è)."""
    if not waves_:
        return []
    folder = waves_[0].path.parent
    where = _where(root, folder / "00-indice.md")
    try:
        meta = waves.parse_index(root, folder)
    except (AvtError, OSError) as exc:
        message = exc.message if isinstance(exc, AvtError) else str(exc)
        return [Detail("WAVE_INVALID", "error", message, where)]
    listed = meta.get("waves")
    if listed is None:
        return []
    names = {w for w in listed if isinstance(w, str)} if isinstance(listed, list) else set()
    if names == set(by_id):
        return []
    missing, extra = sorted(set(by_id) - names), sorted(names - set(by_id))
    parts = []
    if missing:
        parts.append(f"non elencate nell'indice: {', '.join(missing)}")
    if extra:
        parts.append(f"nell'indice ma senza file: {', '.join(extra)}")
    return [Detail("WAVE_INDEX_MISMATCH", "warning",
                   "L'indice delle wave non coincide: " + "; ".join(parts), where)]


def critical_path(waves_: list[waves.Wave]) -> list[str]:
    """Cammino di dipendenze con più task in totale; a parità, la sequenza minore in ordine di ID.

    Programmazione dinamica in ordine topologico inverso (Kahn, iterativo): per ogni wave si tiene il
    totale del cammino che parte da lei e il successore scelto, così il costo è lineare nel grafo e
    nessun cammino viene copiato. Le wave dentro un ciclo non hanno ordine e restano fuori (i cicli
    li segnalano `cycles` e `validate`)."""
    graph = _graph(waves_)
    weight = {w.id: len(w.tasks) for w in waves_}
    successors: dict[str, list[str]] = {wave_id: [] for wave_id in graph}
    pending = {wave_id: len(deps) for wave_id, deps in graph.items()}
    for wave_id, deps in graph.items():
        for dep in deps:
            successors[dep].append(wave_id)
    order = [wave_id for wave_id in sorted(graph) if pending[wave_id] == 0]
    for node in order:  # `order` cresce mentre lo si scorre: è la coda di Kahn
        for nxt in successors[node]:
            pending[nxt] -= 1
            if pending[nxt] == 0:
                order.append(nxt)
    total: dict[str, int] = {}
    follow: dict[str, str | None] = {}
    for node in reversed(order):
        best = None
        for nxt in sorted(successors[node]):
            if best is None or total[nxt] > total[best]:
                best = nxt
        follow[node] = best
        total[node] = weight[node] + (total[best] if best else 0)
    if not total:
        return []
    cursor: str | None = min(total, key=lambda w: (-total[w], w))
    path: list[str] = []
    while cursor is not None:
        path.append(cursor)
        cursor = follow[cursor]
    return path


_LABEL_ESCAPES = {"#": "#35;", '"': "#quot;", "[": "#91;", "]": "#93;", "<": "#lt;", ">": "#gt;",
                  "`": "#96;"}
_LABEL_BREAKERS = re.compile(r"[\x00-\x1f\x7f  ]+")


def _label(text: str) -> str:
    text = _LABEL_BREAKERS.sub(" ", text)
    return "".join(_LABEL_ESCAPES.get(ch, ch) for ch in text)


def mermaid(waves_: list[waves.Wave], critical: list[str]) -> str:
    """Grafo `graph TD`: un nodo per wave, un arco `dipendenza --> wave`, classe `critical`."""
    graph = _graph(waves_)
    lines = ["graph TD"]
    for wave in sorted(waves_, key=lambda w: w.id):
        name = wave.meta.get("name")
        title = f"{wave.id} {name}" if isinstance(name, str) and name.strip() else wave.id
        lines.append(f'    {wave.id}["{_label(f"{title} ({len(wave.tasks)} task)")}"]')
    for wave_id in sorted(graph):
        for dep in sorted(graph[wave_id]):
            lines.append(f"    {dep} --> {wave_id}")
    lines.append("    classDef critical fill:#fdd,stroke:#c00,stroke-width:2px")
    marked = [w for w in critical if w in graph]
    if marked:
        lines.append(f"    class {','.join(marked)} critical")
    return "\n".join(lines) + "\n"


def _safe_relative(raw: str) -> str | None:
    """Percorso POSIX relativo alla radice, o `None` se assoluto, con unità o che ne esce."""
    text = raw.strip().replace("\\", "/")
    if not text or "\x00" in text or ":" in text or text.startswith("/"):
        return None
    text = posixpath.normpath(text)
    if text in (".", "..") or text.startswith("../"):
        return None
    return text


def _count_lines(root: Path, rel: str) -> tuple[int | None, str | None]:
    """(righe non vuote, motivo dello scarto) del file di codice `rel` sotto la radice.

    `(None, None)` = il file non c'è ancora: il task non è misurabile, senza avvisi."""
    safe = _safe_relative(rel)
    if safe is None:
        return None, "il percorso esce dalla radice del progetto"
    current = Path(root)
    try:
        for part in safe.split("/"):
            current = current / part
            if links.is_link(current):
                return None, "collegamento simbolico o giunzione: non si segue"
        if not current.is_file():
            return None, None
        current.resolve().relative_to(Path(root).resolve())
        with open(current, "rb") as handle:
            data = handle.read(MAX_INPUT_BYTES + 1)
    except ValueError:
        return None, "il percorso esce dalla radice del progetto"
    except OSError as exc:
        return None, f"illeggibile ({exc})"
    if len(data) > MAX_INPUT_BYTES:
        return None, f"supera {MAX_INPUT_BYTES} byte"
    return sum(1 for line in data.decode("utf-8", errors="replace").splitlines() if line.strip()), None


def sizes(root: Path, waves_: list[waves.Wave]) -> tuple[list[dict], list[Detail]]:
    """Per ogni wave: righe del piano dei task misurabili e righe del loro codice (H15).

    Un task è misurabile se almeno un file `crea`/`modifica` esiste già sotto la radice (i file di
    test non contano). `ratio` è nullo se la wave non ha codice misurabile."""
    memo: dict[str, int | None] = {}
    details: list[Detail] = []

    def lines_of(key: str, rel: str) -> int | None:
        if key not in memo:
            count, reason = _count_lines(root, rel)
            memo[key] = count
            if reason:
                details.append(Detail("FILE_SKIPPED", "warning",
                                      f"{rel}: file di codice non letto, {reason}", rel))
        return memo[key]

    rows = []
    for wave in sorted(waves_, key=lambda w: w.id):
        plan = code = 0
        counted: set[str] = set()
        for task in wave.tasks.values():
            measured = []
            for rel in dict.fromkeys(task.creates + task.modifies):
                key = _safe_relative(rel) or rel
                n = lines_of(key, rel)
                if n is not None:
                    measured.append((key, n))
            if not measured:
                continue
            plan += sum(1 for line in task.text.splitlines() if line.strip())
            for key, n in measured:
                if key not in counted:
                    counted.add(key)
                    code += n
        rows.append({"id": wave.id, "plan_lines": plan, "code_lines": code,
                     "ratio": round(plan / code, 3) if code else None})
    return rows, details
