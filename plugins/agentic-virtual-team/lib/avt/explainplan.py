"""Piani di esecuzione di PostgreSQL già salvati, in formato JSON (decisione N3 del piano 2B).

Legge solo la forma di `EXPLAIN (FORMAT JSON)`, una lista di oggetti con `Plan`, e quella di
`auto_explain`, un solo oggetto con `Plan`. Ogni altra forma, un
nodo senza i numeri attesi o un numero impossibile è `FORMAT_UNSUPPORTED` (`not_run`): un piano letto a
metà non è un piano senza problemi. I conteggi sono per passata, come li scrive PostgreSQL, e qui si
moltiplicano per `Actual Loops`, che comprende i processi paralleli.

Un nodo sul lato interno di un Nested Loop, o in una sottoquery correlata, si attribuisce al nodo più
vicino che lo fa ripetere: quello con meno passate di lui. Ciò che si legge una volta e resta in memoria
non si ripete.

Condizioni e testo della query possono contenere dati personali: non si mostrano mai. Escono solo il
tipo del nodo, il nome della tabella e i numeri."""

import json
import re
from pathlib import Path

from avt import inputs
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails, clip

DEFAULT_ROWS = 10_000
MISESTIMATE = 10
MISESTIMATE_ROWS = 1000  # sotto, uno scarto non è un errore: cambia di rado il piano
_MAX_NUMBER = 1e101  # PostgreSQL limita le stime a 1e100
_KIND = re.compile(r"[A-Za-z][A-Za-z /-]{0,40}")
_APPEND = {"Append", "Merge Append"}
_REMOTE = {"Foreign Scan", "Custom Scan"}
_NO_ROWS = {"BitmapAnd", "BitmapOr"}  # PostgreSQL riporta sempre 0 righe effettive


def _unsupported(reason: str) -> AvtError:
    return AvtError("FORMAT_UNSUPPORTED", f"Non è un piano JSON di PostgreSQL leggibile: {reason}. "
                    "Serve l'uscita intera di EXPLAIN (FORMAT JSON)", status="not_run")


def _number(node: dict, key: str) -> float:
    value = node.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not (
            0 <= value <= _MAX_NUMBER):  # falso anche per NaN
        raise _unsupported(f"{key} mancante o non valido in un nodo")
    return float(value)


def _show(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") if value < 1e15 else f"{value:.3g}"


class _Node:
    """I campi di un nodo che servono, già controllati, e il suo posto nel piano."""

    def __init__(self, raw, parent: "_Node | None", index: int) -> None:
        if not isinstance(raw, dict):
            raise _unsupported("un nodo non è un oggetto")
        kind, table = raw.get("Node Type"), raw.get("Relation Name", "")
        plans = raw.get("Plans", [])
        if not isinstance(kind, str) or not _KIND.fullmatch(kind):
            raise _unsupported("Node Type mancante o non valido")
        if not isinstance(table, str) or not isinstance(plans, list):
            raise _unsupported("Relation Name o Plans non valido")
        self.kind, self.plans, self.index = kind, plans, index
        self.where = f"nodo {index}: {kind} {clip(table, 100)}".rstrip()
        self.analyzed = "Actual Loops" in raw or "Actual Rows" in raw
        if parent and parent.analyzed != self.analyzed:
            raise _unsupported("solo una parte dei nodi ha i valori effettivi")
        side = raw.get("Parent Relationship")
        looped = parent is not None and parent.kind == "Nested Loop" and side == "Inner"
        self.estimated = self.read = _number(raw, "Plan Rows")
        self.actual = 0.0
        # senza ANALYZE si conosce solo la ripetizione del lato interno diretto
        self.loops = min(parent.loops * parent.outer, _MAX_NUMBER) if looped else 1.0
        if self.analyzed:
            self.loops, self.actual = _number(raw, "Actual Loops"), _number(raw, "Actual Rows")
            self.read = self.actual  # a ogni passata, comprese le righe scartate dal filtro
            if "Rows Removed by Filter" in raw:
                self.read += _number(raw, "Rows Removed by Filter")
        self.outer = _outer_rows(plans) if kind == "Nested Loop" else 0.0
        # il nodo che fa ripetere questo, e il sottoalbero interno di un Merge Join
        self.repeater = parent if looped or parent and side == "SubPlan" else (
            parent.repeater if parent else None)
        while self.repeater and self.repeater.loops >= self.loops:
            self.repeater = self.repeater.repeater
        self.reread = parent is not None and (
            parent.reread or parent.kind == "Merge Join" and side == "Inner")
        self.group = None  # l'Append più in alto di una serie: le sue partizioni si sommano
        if kind in _APPEND or kind == "Seq Scan":
            above = parent.group if parent and parent.kind in _APPEND else None
            self.group = above or self
        self.scans, self.scanned = 0, 0.0
        self.worst: tuple[float, _Node] | None = None


def _outer_rows(plans: list) -> float:
    sides = {"Outer": [], "Inner": []}
    for plan in plans:
        side = plan.get("Parent Relationship") if isinstance(plan, dict) else None
        if isinstance(side, str) and side in sides:
            sides[side].append(plan)
    if len(sides["Outer"]) != 1 or len(sides["Inner"]) != 1:
        raise _unsupported("un Nested Loop non ha un lato Outer e un lato Inner")
    return _number(sides["Outer"][0], "Plan Rows")


def _count(node: _Node, extra: dict) -> None:
    """Somma le letture del nodo a chi ne risponde."""
    if node.kind == "Seq Scan":
        total = node.read * node.loops if node.analyzed else node.read
        extra["seq_scan_rows"] += total
        node.group.scans += 1
        node.group.scanned += total
    if node.repeater and node.kind != "Memoize":  # Memoize risponde dalla memoria: conta il figlio
        work = node.loops * max(1.0, node.read)  # anche una ricerca a vuoto costa
        if node.repeater.worst is None or work > node.repeater.worst[0]:
            node.repeater.worst = work, node


def _judge(node: _Node, rows: int, details: CappedDetails) -> None:
    guess = "" if node.analyzed else " (stima per difetto)"
    if node.scanned > rows:
        what = f"{node.scans} Seq Scan" if node.kind in _APPEND else "Scansione completa"
        passes = (f" in {_show(node.loops)} passate o processi"
                  if node.kind == "Seq Scan" and node.loops > 1 and node.analyzed else "")
        details.add(Detail("SEQ_SCAN_LARGE", "error", f"{what}: {_show(node.scanned)} righe lette"
                           f"{passes}{guess}, soglia {rows}", node.where))
    if node.worst and node.worst[0] > rows:
        work, inner = node.worst
        details.add(Detail("NESTED_LOOP_LARGE", "error", f"Lettura ripetuta: {inner.where}, "
                           f"{_show(inner.loops)} passate o processi, {_show(work)} righe{guess}, "
                           f"soglia {rows}", node.where))
    if node.kind in _REMOTE and node.loops:
        details.add(Detail("REMOTE_NOT_VISIBLE", "warning", "Lavoro remoto o di un'estensione, non "
                           "visibile in questo piano: non è stato controllato", node.where))
    if node.analyzed and node.loops and node.kind not in _NO_ROWS:
        low, high = sorted((max(1.0, node.estimated), max(1.0, node.actual)))
        if high >= MISESTIMATE * low:
            over = node.estimated > node.actual
            few = node.actual * node.loops <= MISESTIMATE_ROWS
            note = ("; se sopra c'è un LIMIT, un EXISTS o un Merge Join la lettura può essersi "
                    "fermata prima" if over else "; un Merge Join può contare più volte le stesse "
                    "righe" if node.reread else "")
            details.add(Detail("ROWS_MISESTIMATED", "warning" if over or few or node.reread
                               else "error", f"Righe per passata: {_show(node.estimated)} previste, "
                               f"{_show(node.actual)} effettive{note}", node.where))


def _read(data, rows: int) -> tuple[CappedDetails, dict]:
    if isinstance(data, dict):  # auto_explain
        data = [data]
    if not isinstance(data, list) or not data:
        raise _unsupported("non è una lista di piani")
    nodes: list[_Node] = []
    extra = {"nodes": 0, "analyzed": True, "seq_scan_rows": 0.0, "remote_scans": 0}
    for entry in data:
        if not isinstance(entry, dict) or "Plan" not in entry:
            raise _unsupported("manca Plan")
        stack = [(entry["Plan"], None)]
        while stack:
            raw, parent = stack.pop()
            node = _Node(raw, parent, len(nodes) + 1)
            nodes.append(node)
            _count(node, extra)
            extra["analyzed"] = extra["analyzed"] and node.analyzed
            extra["remote_scans"] += node.kind in _REMOTE and node.loops > 0
            stack.extend((plan, node) for plan in reversed(node.plans))
    details = CappedDetails()
    for node in nodes:
        _judge(node, rows, details)
    if not extra["analyzed"]:
        details.add(Detail("PLAN_NOT_ANALYZED", "warning", "Piano senza ANALYZE: ROWS_MISESTIMATED non "
                           "si calcola e i conteggi sono stime. Cicli annidati e sottoquery sono contati "
                           "per difetto; le righe scartate dal filtro di un Seq Scan non si conoscono"))
    total = extra["seq_scan_rows"]
    extra["nodes"] = len(nodes)
    extra["seq_scan_rows"] = int(total) if total < 1e15 else total
    return details, extra


def read(data, rows: int = DEFAULT_ROWS) -> list[Detail]:
    """I rilievi di un piano già decodificato; `AvtError` se non è un piano di PostgreSQL."""
    return _read(data, rows)[0].result()


def _not_json(name: str):
    raise ValueError(name)


def check(root: Path, file: str, rows: int = DEFAULT_ROWS) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, conti) del piano salvato in `file`. `pass` solo con ANALYZE e
    senza lavoro remoto."""
    _, text = inputs.read_text(root, file, label="Il piano", missing_code="INPUT_NOT_FOUND",
                               errors="strict")
    try:
        data = json.loads(text, parse_constant=_not_json)
    except RecursionError as exc:
        raise _unsupported("troppi livelli annidati") from exc
    except ValueError as exc:  # il messaggio di json non si riporta: può citare il testo
        raise _unsupported("non è JSON valido") from exc
    details, extra = _read(data, rows)
    status = "fail" if details.error_total else "pass" if (
        extra["analyzed"] and not extra["remote_scans"]) else "not_run"
    return status, details.result(), extra
