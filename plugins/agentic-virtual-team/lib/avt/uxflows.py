"""Flussi utente e requisiti (`flow-check.py`, 03 §4.3).

Il documento dei flussi ha un formato fisso, descritto nella skill `ux-design`: una tabella
`## Schermate` con gli ID `SCR-nn` e una sezione `## FLW-nn — Titolo` per flusso, con i campi
`Requisiti` ed `Errori` e almeno un diagramma Mermaid. Anche il diagramma e a formato chiuso: solo
`flowchart` (o `graph`), `subgraph`/`end` e catene di nodi in tre forme; ogni altra riga e un errore, cosi una
schermata disegnata in un altro modo non passa in silenzio."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import inputs, requirements
from .result import Detail
from .text import CappedDetails, clip

SCREEN = re.compile(r"(?<![A-Za-z0-9])SCR-[0-9]{2,4}(?![A-Za-z0-9])")
_SCREEN_LIKE = re.compile(r"(?<![A-Za-z0-9])scr[-_ ]?[0-9]{1,9}(?![A-Za-z0-9])", re.I)
_REQ_LIKE = re.compile(r"(?<![A-Za-z0-9])(?:REQ|NFR)[-_ ]?[0-9]{1,9}(?![A-Za-z0-9])", re.I)
_FLOW = re.compile(r"(FLW-[0-9]{2,4})\s+[—–-]\s+(\S.*)")
_FLOW_LIKE = re.compile(r"[*_`]{0,3}(?:FLW|flusso\s+[0-9])", re.I)
_HEADING = re.compile(r"(#{1,6})\s+(\S.*)")
_FENCE = re.compile(r"\s*(`{3,}|~{3,})\s*(\w*)")
_FIELD = re.compile(r"[-*+]\s+\*\*([^*]{1,60}?):?\*\*:?\s*(.*)")
_FLOWCHART = re.compile(r"(?:flowchart|graph)\s+(?:TD|TB|BT|LR|RL)")
_SUBGRAPH = re.compile(r"subgraph\s+\S")
_TEXT = r"""(?:"[^"]+"|(?![/\\])[^\[\]{}()"|]+)"""
_NODE = re.compile(rf"""\s*([A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*)
                       (?:(\[){_TEXT}\]|(\{{){_TEXT}\}}|(\(\[){_TEXT}\]\))?\s*""", re.X)
_EDGE = re.compile(r"-->\s*(?:\|[^|]+\|)?")
_SHAPES = "[ ] per una schermata, { } per una scelta, ([ ]) per l'inizio, la fine o un'azione"
_UI = {"ui": True, "api": False, "nessuna": False}
MAX_LISTED = 1000


@dataclass
class Flow:
    id: str
    line: int
    requirements: list[str] = field(default_factory=list)
    screens: dict[str, None] = field(default_factory=dict)
    fields: dict[str, str] = field(default_factory=dict)
    diagrams: int = 0


class _Diagram:
    """Un blocco Mermaid, riga per riga."""

    def __init__(self, flow: Flow | None, opened: int) -> None:
        self.flow, self.opened = flow, opened
        self.started = False
        self.groups: list[int] = []  # righe dei `subgraph` aperti
        self.shaped: set[str] = set()
        self.bare: dict[str, int] = {}  # nodi citati senza forma -> prima riga


class _Reader:
    def __init__(self, text: str, where: str, details: CappedDetails) -> None:
        self.where, self.details = where, details
        self.screens: dict[str, int] = {}
        self.cited: list[tuple[str, int]] = []
        self.flows: dict[str, Flow] = {}
        self.requested: list[tuple[str, int]] = []
        self._read(requirements._clean(text))

    def bad(self, message: str, line: int, code: str = "UX_FLOW_INVALID") -> None:
        self.details.add(Detail(code, "error", message, f"{self.where}:{line}"))

    def _read(self, lines: list[str]) -> None:
        flow: Flow | None = None
        table = False
        fence = ""
        opened = 0
        diagram: _Diagram | None = None
        name = ""  # campo aperto: le righe rientrate gli appartengono
        for number, line in enumerate(lines, 1):
            mark = _FENCE.match(line)
            if fence:
                if mark and mark[1].startswith(fence) and not mark[2]:
                    fence = ""
                    if diagram:
                        self._drawn(diagram)
                elif diagram:
                    self._draw(diagram, line, number)
                continue
            if mark:
                fence, opened, name = mark[1], number, ""
                diagram = _Diagram(flow, number) if mark[2].lower() == "mermaid" else None
                if diagram and flow:
                    flow.diagrams += 1
                continue
            heading = _HEADING.match(line)
            if heading and _FLOW_LIKE.match(heading[2]):
                flow, table = self._flow(heading, number), False
            elif heading and len(heading[1]) <= 2:
                flow = None
                table = len(heading[1]) == 2 and requirements.norm(heading[2]) == "schermate"
                continue
            elif table and line.lstrip().startswith("|"):
                self._screen(line, number)
                continue
            elif flow and (found := _FIELD.match(line)):
                name = found[1].strip().casefold()
                self._field(flow, name, found[2], number)
            elif flow and name and line[:1] in (" ", "\t"):
                self._field(flow, name, line, number)
            elif line.strip():
                name = ""
            self._cite(line, number)
        if fence:
            self.bad("Blocco di codice mai chiuso: il resto del documento non si legge", opened)
        for flow in self.flows.values():
            for name in ("requisiti", "errori"):
                if not flow.fields.get(name):
                    self.bad(f"{flow.id}: manca il campo `{name.capitalize()}`, o è vuoto", flow.line)
            if not flow.diagrams:
                self.bad(f"{flow.id}: manca il diagramma Mermaid", flow.line)
            elif not flow.screens:
                self.bad(f"{flow.id}: nessuna schermata nel diagramma", flow.line)

    def _flow(self, heading: re.Match, number: int) -> Flow:
        match = _FLOW.fullmatch(heading[2].strip())
        name = match[1] if match else ""
        flow = Flow(name or clip(heading[2], 40), number)
        if match is None or len(heading[1]) != 2:
            self.bad(f"Titolo del flusso non valido: {clip(heading[2])} "
                     "(atteso `## FLW-nn — Titolo`)", number)
        elif name in self.flows:
            self.bad(f"{name} è già definito alla riga {self.flows[name].line}", number)
        else:
            self.flows[name] = flow
        return flow

    def _field(self, flow: Flow, name: str, value: str, number: int) -> None:
        value = re.sub(r"^\s*[-*+]\s+", "", value).strip()
        if not value:
            return
        flow.fields[name] = value
        if name == "requisiti":
            for found in _REQ_LIKE.findall(value):
                self.requested.append((found, number))
                flow.requirements.append(found)
            if _REQ_LIKE.sub("", value).strip(" ,"):
                self.bad("`Requisiti` contiene solo ID separati da virgole, o un ID per riga: "
                         f"{clip(value, 80)}", number)

    def _screen(self, line: str, number: int) -> None:
        cell = line.strip().strip("|").partition("|")[0].strip().strip("*_` ")
        if SCREEN.fullmatch(cell):
            if cell in self.screens:
                self.bad(f"{cell} è già definita alla riga {self.screens[cell]}", number)
            self.screens.setdefault(cell, number)
        elif _SCREEN_LIKE.fullmatch(cell):
            self.bad(f"ID di schermata non valido: {clip(cell)} (atteso SCR-nn)", number)

    def _cite(self, line: str, number: int) -> None:
        self.cited.extend((match[0], number) for match in _SCREEN_LIKE.finditer(line))

    def _draw(self, diagram: _Diagram, line: str, number: int) -> None:
        text = line.strip()
        if not text or text.startswith("%%"):
            return
        text = text.removesuffix(";").rstrip()
        self._cite(text, number)
        if not diagram.started:
            diagram.started = True
            if not _FLOWCHART.fullmatch(text):
                self.bad("Il diagramma deve cominciare con `flowchart TD` (o TB, BT, LR, RL), non "
                         f"{clip(text, 60)}", number)
        elif _SUBGRAPH.match(text):
            diagram.groups.append(number)
        elif text == "end" and diagram.groups:
            diagram.groups.pop()
        else:
            self._chain(diagram, text, number)

    def _chain(self, diagram: _Diagram, text: str, number: int) -> None:
        """`nodo --> nodo -->|testo| nodo`: una riga intera, o un errore."""
        at, bare = 0, []
        while True:
            node = _NODE.match(text, at)
            if node is None or node[1] in ("end", "subgraph"):
                break
            name, screen = node[1], SCREEN.fullmatch(node[1])
            if node[3] or node[4]:
                if screen:
                    break
                diagram.shaped.add(name)
            elif node[2] and not screen:
                diagram.shaped.add(name)
                if not _SCREEN_LIKE.fullmatch(name):
                    self.bad(f"Il rettangolo {clip(name, 60)} non ha un ID di schermata: usa SCR-nn, "
                             f"oppure un'altra forma ({_SHAPES})", number, "SCREEN_NOT_DEFINED")
            elif screen and diagram.flow:
                diagram.flow.screens[name] = None
            elif not _SCREEN_LIKE.fullmatch(name):
                bare.append(name)
            if node.end() == len(text):
                for name in bare:
                    diagram.bare.setdefault(name, number)
                return
            edge = _EDGE.match(text, node.end())
            if edge is None:
                break
            at = edge.end()
        self.bad(f"Riga del diagramma non ammessa: {clip(text, 80)}. Valgono solo `A --> B` e "
                 f"`A -->|testo| B`, con le forme {_SHAPES}, `subgraph` ed `end`", number)

    def _drawn(self, diagram: _Diagram) -> None:
        """Controlli a fine blocco."""
        if not diagram.started:
            self.bad("Diagramma vuoto", diagram.opened)
        for line in diagram.groups:
            self.bad("`subgraph` senza `end`", line)
        for name, line in diagram.bare.items():
            if name not in diagram.shaped:
                self.bad(f"Il nodo {clip(name, 60)} non ha una forma in questo diagramma: Mermaid lo "
                         f"disegna come un rettangolo. Usa SCR-nn, oppure {_SHAPES}", line,
                         "SCREEN_NOT_DEFINED")


def _needs_ui(req: requirements.Requirement) -> bool | None:
    """Il requisito ha un'interfaccia utente; `None` se non lo dice con i valori ammessi."""
    words = [w.strip().casefold() for w in re.split(r"[,/+]| e ", req.field("Interfaccia"))]
    if not all(w in _UI for w in words):
        return None
    return any(_UI[w] for w in words)


def check(root: Path, req_arg: str, flows_arg: str) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, dati) dei flussi rispetto ai requisiti."""
    doc = requirements.load(root, req_arg)
    _, text = inputs.read_text(root, flows_arg, label="documento dei flussi",
                               missing_code="INPUT_NOT_FOUND", errors="strict")
    details = CappedDetails()
    details.extend(doc.problems)
    reader = _Reader(text, clip(flows_arg), details)
    active = {r.id: r for r in doc.requirements if r.active}
    for name, line in reader.requested:
        if name not in active:
            reader.bad(f"{clip(name)}: requisito non definito, rimosso o scritto male", line,
                       "REQ_NOT_FOUND")
    for name, line in dict.fromkeys(reader.cited):
        if name not in reader.screens:
            reader.bad(f"{name}: schermata assente dalla tabella `Schermate`", line,
                       "SCREEN_NOT_DEFINED")
    covered = {name for flow in reader.flows.values() for name in flow.requirements}
    wanted = unknown = 0
    for req in active.values():
        if req.kind != "REQ":
            continue
        needs = _needs_ui(req)
        wanted += bool(needs) or req.id in covered
        if req.id in covered or needs is False:
            continue
        where = f"{clip(req_arg)}:{req.line}"
        if needs:
            details.add(Detail("REQ_WITHOUT_FLOW", "error",
                               f"{req.id} ha un'interfaccia utente ma nessun flusso lo cita", where))
        else:
            unknown += 1
            details.add(Detail("INTERFACE_NOT_DECLARED", "warning",
                               f"{req.id}: senza `Interfaccia:` (UI, API o nessuna) non si sa se "
                               "serve un flusso", where))
    if not wanted and not unknown and not details.error_total:
        details.add(Detail("NO_REQUIREMENTS", "warning",
                           "Nessun requisito attivo con interfaccia utente"))
    status = "fail" if details.error_total else "not_run" if unknown or not wanted else "pass"
    used = {name for flow in reader.flows.values() for name in flow.screens}
    extra = {
        "flows": [{"id": f.id, "requirements": list(dict.fromkeys(f.requirements)),
                   "screens": list(f.screens)} for f in reader.flows.values()][:MAX_LISTED],
        "flows_total": len(reader.flows), "screens_total": len(reader.screens),
        "unused_screens": [s for s in reader.screens if s not in used][:MAX_LISTED]}
    return status, details.result(), extra
