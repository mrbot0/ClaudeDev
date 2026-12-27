"""Copertura di `progetto/sicurezza/modello-minacce.md` (04 §3.4): ogni elemento e ogni flusso ha una
risposta per ogni categoria STRIDE e, dove ci sono dati personali, LINDDUN.

Una cella contiene gli ID delle minacce o `n/a: <motivo>`. Lo script controlla che nulla sia stato
saltato e che cella e minaccia dicano la stessa cosa; non giudica se l'analisi è giusta."""

import hashlib
import json
import re
from pathlib import Path

from avt import agents, approvals, inputs, paths
from avt.entries import read_entry
from avt.errors import AvtError
from avt.mdtable import Document, Row, Section, is_empty, parse, split_list
from avt.result import Detail
from avt.text import clip

STRIDE = ("S", "T", "R", "I", "D", "E")
LINDDUN = ("Collegabilità", "Identificabilità", "Non ripudio", "Rilevabilità", "Divulgazione",
           "Inconsapevolezza", "Non conformità")
KINDS = ("entità esterna", "processo", "archivio")
ACCEPTED = "rischio accettato"
PENDING = "in attesa"
SECTIONS = {
    "Diagramma dei flussi": Section(fence="mermaid"),
    "Elementi": Section(("ID", "Elemento", "Tipo", "Zona di fiducia", "Dati personali")),
    "Flussi": Section(("ID", "Da", "A", "Contenuto", "Dati personali")),
    "Valutazione STRIDE": Section(("Elemento", *STRIDE)),
    "Valutazione LINDDUN": Section(("Elemento", *LINDDUN), required=False),
    "Minacce": Section(("ID", "Elementi", "Categorie", "Minaccia", "P", "I", "Contromisura",
                        "Requisito di sicurezza", "Test previsto")),
    "Rischi accettati": Section(("Minaccia", "Motivo", "Responsabile", "Approvazione"), required=False),
    "Note": Section(required=False),
}
_IDS = {"Elementi": re.compile(r"E-[0-9]{2,4}"), "Flussi": re.compile(r"F-[0-9]{2,4}"),
        "Minacce": re.compile(r"M-[0-9]{2,4}")}
_HEADER = re.compile(r"(?:flowchart|graph)(?: (?:LR|RL|TB|TD|BT))?")
_DIRECTION = re.compile(r"direction (?:LR|RL|TB|TD|BT)")
_SUBGRAPH = re.compile(r'subgraph (?:\w+(?: ?\[(?:"[^"]+"|[^\[\](){}"]+)\])?|"[^"]+")')
_SHAPES = {"[": "]", "(": ")", "{": "}", "([": "])", "[(": ")]", "[[": "]]", "((": "))", "{{": "}}"}
_NODE = re.compile(r'(\w+)([\[({]{1,2})(?:"(E-[0-9]{2,4})(?![\w-])[^"]*"|(E-[0-9]{2,4})(?![\w-])[^\[\](){}|"]*)'
                   r"([\])}]{1,2})")
_EDGE = re.compile(r'(\w+) *(?:-->|-\.->|==>) *\|(?:"(F-[0-9]{2,4})(?![\w-])[^"|]*"|(F-[0-9]{2,4})(?![\w-])'
                   r'[^\[\](){}|"]*)\| *(\w+)')
_BARE = re.compile(r'(?:subgraph |\w+[\[({]{1,2}E-|\w+ *(?:-->|-\.->|==>) *\|F-)[^"]*')  # etichetta senza virgolette
_AGENT_NAMES = {name.casefold() for name in agents.AGENTS}
_NOT_APPLICABLE = re.compile(r"n/a(?:\s*:\s*(.*))?")
_APPROVAL = re.compile(r"APR-[0-9]{4,}")


def _table(doc: Document, section: str, column: str = "ID") -> dict[str, Row]:
    out: dict[str, Row] = {}
    for row in doc.rows.get(section, []):
        name = row[column]
        if section in _IDS and not _IDS[section].fullmatch(name):
            doc.bad(row.line, f"«{section}»: ID non valido: {clip(name) or 'vuoto'}")
        elif name in out:
            doc.error("ELEMENT_DUPLICATE", row.line, f"«{section}»: {clip(name)} ripetuto")
        else:
            out[name] = row
    return out


def _filled(doc: Document, row: Row, name: str, columns: tuple[str, ...]) -> None:
    for column in columns:
        if is_empty(row[column]):
            doc.bad(row.line, f"{clip(name)}: «{column}» vuoto")


def check(root: Path, arg: str) -> tuple[str, dict, list[Detail]]:
    _, text = inputs.read_text(root, arg, label="modello delle minacce", errors="strict",
                               missing_code="INPUT_NOT_FOUND")
    doc = parse(text, arg, SECTIONS)
    elements, flows = _table(doc, "Elementi"), _table(doc, "Flussi")
    targets = {**elements, **flows}
    personal = set()
    for name, row in targets.items():
        if row["Dati personali"] not in ("sì", "no"):
            doc.bad(row.line, f"{name}: «Dati personali» vale «sì» o «no»: {clip(row['Dati personali'])}")
        if row["Dati personali"] != "no":
            personal.add(name)
    for name, row in elements.items():
        _filled(doc, row, name, ("Elemento", "Zona di fiducia"))
        if row["Tipo"] not in KINDS:
            doc.bad(row.line, f"{name}: tipo «{clip(row['Tipo'])}» non previsto ({', '.join(KINDS)})")
    boundary = []
    for name, row in flows.items():
        _filled(doc, row, name, ("Contenuto",))
        ends = [row["Da"], row["A"]]
        for end in ends:
            if end not in elements:
                doc.error("ELEMENT_UNDEFINED", row.line, f"{name}: «{clip(end)}» non è tra gli «Elementi»")
        if all(e in elements for e in ends) and len({elements[e]["Zona di fiducia"] for e in ends}) > 1:
            boundary.append(name)
        bare = [e for e in ends if e in elements and elements[e]["Dati personali"] == "no"]
        if row["Dati personali"] == "sì" and bare:
            doc.bad(row.line, f"{name} porta dati personali, ma {', '.join(bare)} ha «Dati personali» = «no»")

    _diagram(doc, elements, flows)

    threats = _table(doc, "Minacce")
    declared = {name: _threat(doc, name, row, targets) for name, row in threats.items()}
    cited: dict[str, set[tuple[str, str]]] = {name: set() for name in threats}
    _assess(doc, "Valutazione STRIDE", STRIDE, targets, targets, declared, cited)
    _assess(doc, "Valutazione LINDDUN", LINDDUN, targets, personal, declared, cited)
    for name, (wanted, categories) in declared.items():
        seen = cited[name]
        found = {x for pair in seen for x in pair}
        lost = [x for x in wanted + categories if x not in found]
        if lost:
            doc.bad(threats[name].line, f"{name}: nessuna cella delle valutazioni la cita per "
                                        f"{clip(', '.join(lost))}")
    accepted, pending = _accepted(root, doc, threats)
    extra = {"elements": len(elements), "flows": len(flows), "boundary_flows": boundary[:1000],
             "threats": len(threats), "accepted": accepted[:1000], "pending_acceptance": pending[:1000],
             "acceptance_lines": [acceptance_line(n, threats[n]) for n in accepted[:1000]]}
    return "fail" if doc.details.error_total else "pass", extra, doc.details.result()


def _diagram(doc: Document, elements: dict[str, Row], flows: dict[str, Row]) -> None:
    """Il disegno e le tabelle dicono la stessa cosa. Formato chiuso: `flowchart`, `subgraph`/`end`,
    `direction`, un nodo per riga con l'ID nell'etichetta, una freccia per riga con l'ID del flusso.
    Una riga diversa è un errore: potrebbe disegnare un pezzo di sistema che le tabelle non hanno."""
    nodes: dict[str, str] = {}
    drawn: set[str] = set()
    edges: list[tuple[int, str, str, str]] = []
    started, depth, last = False, 0, 0
    for number, raw in doc.blocks.get("Diagramma dei flussi", []):
        line = raw.strip()
        if not line or line.startswith("%%"):
            continue
        last = number
        if not started:
            if not _HEADER.fullmatch(line):
                doc.bad(number, f"Il blocco mermaid deve cominciare con «flowchart LR»: {clip(line)}")
                return
            started = True
            continue
        node, edge = _NODE.fullmatch(line), _EDGE.fullmatch(line)
        if _SUBGRAPH.fullmatch(line):
            depth += 1
        elif line == "end" and depth:
            depth -= 1
        elif edge:
            edges.append((number, edge.group(1), edge.group(2) or edge.group(3), edge.group(4)))
        elif node and _SHAPES.get(node.group(2)) == node.group(5):
            name, element = node.group(1), node.group(3) or node.group(4)
            if element not in elements:
                doc.error("ELEMENT_UNDEFINED", number, f"{element} è nel diagramma ma non tra gli «Elementi»")
            if name in nodes or element in drawn:
                doc.error("ELEMENT_DUPLICATE", number, f"{element}: nodo disegnato due volte")
            nodes[name] = element
            drawn.add(element)
        elif _BARE.fullmatch(line):
            depth += line.startswith("subgraph ")
            doc.bad(number, "Etichetta non leggibile: con parentesi, o più parole dopo subgraph, va tra virgolette "
                            f"(E01[\"E-01 API (REST)\"], subgraph \"Rete interna\"): {clip(line)}")
        elif not _DIRECTION.fullmatch(line):
            doc.bad(number, "Riga del diagramma non riconosciuta (attesi: E01[E-01 nome], E01 -->|F-01| E02, "
                            f"subgraph, end): {clip(line)}")
    if depth:
        doc.bad(last, "«subgraph» non chiuso: manca «end»")
    for number, source, flow, target in edges:
        for name in (source, target):
            if name not in nodes:
                doc.error("ELEMENT_UNDEFINED", number, f"{flow}: il nodo {clip(name)} non è definito nel diagramma")
        if flow not in flows:
            doc.error("ELEMENT_UNDEFINED", number, f"{flow} è nel diagramma ma non tra i «Flussi»")
        elif flow in drawn:
            doc.error("ELEMENT_DUPLICATE", flows[flow].line, f"{flow}: disegnato di nuovo alla riga {number}")
        elif source in nodes and target in nodes and \
                (nodes[source], nodes[target]) != (flows[flow]["Da"], flows[flow]["A"]):
            doc.bad(number, f"{flow}: nel diagramma va da {nodes[source]} a {nodes[target]}, nella tabella da "
                            f"{clip(flows[flow]['Da'])} a {clip(flows[flow]['A'])}")
        drawn.add(flow)
    for name, row in {**elements, **flows}.items():
        if name not in drawn:
            doc.error("ELEMENT_UNDEFINED", row.line, f"{name} non compare nel diagramma dei flussi")


def _threat(doc: Document, name: str, row: Row, targets: dict[str, Row]) -> tuple[list[str], list[str]]:
    """(elementi, categorie) validi della minaccia."""
    wanted, categories = split_list(row["Elementi"]), split_list(row["Categorie"])
    for item in wanted:
        if item not in targets:
            doc.error("ELEMENT_UNDEFINED", row.line, f"{name}: «{clip(item)}» non è un elemento o un flusso")
    for item in categories:
        if item not in STRIDE and item not in LINDDUN:
            doc.bad(row.line, f"{name}: categoria non prevista: «{clip(item)}»")
    _filled(doc, row, name, ("Minaccia",))
    for column in ("P", "I"):
        if row[column] not in ("1", "2", "3", "4", "5"):
            doc.bad(row.line, f"{name}: {column} va da 1 a 5: «{clip(row[column])}»")
    measure = row["Contromisura"]
    if is_empty(measure):
        doc.error("THREAT_WITHOUT_MITIGATION", row.line,
                  f"{name}: scrivi una contromisura oppure «{ACCEPTED}»")
    elif measure != ACCEPTED:
        if measure.casefold().startswith(ACCEPTED):
            doc.bad(row.line, f"{name}: per accettare il rischio la cella contiene solo «{ACCEPTED}»")
        _filled(doc, row, name, ("Requisito di sicurezza", "Test previsto"))
    return ([x for x in wanted if x in targets],
            [x for x in categories if x in STRIDE or x in LINDDUN])


def _assess(doc: Document, section: str, categories: tuple[str, ...], targets: dict[str, Row], needed,
            declared: dict, cited: dict) -> None:
    rows = _table(doc, section, "Elemento")
    for name in targets:
        if name in needed and name not in rows:
            doc.error("ELEMENT_NOT_ASSESSED", targets[name].line, f"{name} non compare in «{section}»")
    for name, row in rows.items():
        if name not in targets:
            doc.error("ELEMENT_UNDEFINED", row.line, f"«{section}»: «{clip(name)}» non è un elemento o un flusso")
            continue
        for category in categories:
            _cell(doc, row, name, category, declared, cited)


def _cell(doc: Document, row: Row, name: str, category: str, declared: dict, cited: dict) -> None:
    value = row[category]
    reason = _NOT_APPLICABLE.fullmatch(value)
    if is_empty(value) or (reason and is_empty(reason.group(1) or "")):
        doc.error("CATEGORY_MISSING", row.line, f"{name}, {category}: servono gli ID delle minacce o "
                                                "«n/a: motivo»")
        return
    if reason:
        return
    for threat in split_list(value):
        if not _IDS["Minacce"].fullmatch(threat):
            doc.bad(row.line, f"{name}, {category}: né un ID (M-nn) né «n/a: motivo»: {clip(threat)}")
        elif threat not in declared:
            doc.error("ELEMENT_UNDEFINED", row.line, f"{name}, {category}: {threat} non è tra le «Minacce»")
        elif name not in declared[threat][0] or category not in declared[threat][1]:
            doc.bad(row.line, f"{name}, {category}: la riga di {threat} non elenca questo elemento e "
                              "questa categoria")
        else:
            cited[threat].add((name, category))


def acceptance_line(name: str, row: Row) -> str:
    """La riga che l'utente approva: l'impronta lega il sì alla minaccia com'è scritta ora."""
    content = [sorted(split_list(row["Elementi"])), sorted(split_list(row["Categorie"])),
               " ".join(row["Minaccia"].split()), row["P"], row["I"]]
    digest = hashlib.sha256(json.dumps(content, ensure_ascii=False).encode("utf-8")).hexdigest()
    return f"accept risk: {name} {digest[:32]}"


def _consent(root: Path, approval: str, line: str) -> None:
    """Solleva se `approval` non è il sì dell'utente a questo rischio: un'`action` con la sua riga nella
    domanda. Un'`approval` chiuderebbe la fase. Non si usa `approvals.missing_lines`, che rifiuta una voce già
    in un commit: vale per un'azione da eseguire una volta, mentre questo documento si ricontrolla nel tempo."""
    approvals.require_approved(root, approval, answer="approve", kinds=("action",))
    question = read_entry(paths.area_path(root, "approvazioni") / f"{approval}.md")[0].get("question")
    if line not in [row.strip() for row in str(question or "").splitlines()]:
        raise AvtError("APPROVAL_MISMATCH", f"la domanda di {approval} non contiene, da sola su una riga, `{line}`",
                       status="fail")


def _accepted(root: Path, doc: Document, threats: dict[str, Row]) -> tuple[list[str], list[str]]:
    rows = _table(doc, "Rischi accettati", "Minaccia")
    accepted = [name for name, row in threats.items() if row["Contromisura"] == ACCEPTED]
    pending = []
    for name in accepted:
        if name not in rows:
            doc.error("ACCEPTED_RISK_WITHOUT_OWNER", threats[name].line,
                      f"{name} è accettata ma non compare in «Rischi accettati»")
    for name, row in rows.items():
        if name not in threats:
            doc.error("ELEMENT_UNDEFINED", row.line, f"«Rischi accettati»: «{clip(name)}» non è tra le «Minacce»")
            continue
        if threats[name]["Contromisura"] != ACCEPTED:
            doc.bad(row.line, f"{name}: la contromisura non è «{ACCEPTED}»: decidi quale delle due vale")
        if is_empty(row["Responsabile"]):
            doc.error("ACCEPTED_RISK_WITHOUT_OWNER", row.line, f"{name}: manca il responsabile")
        elif re.sub(r"[\s_-]", "", row["Responsabile"]).casefold() in _AGENT_NAMES:
            doc.error("ACCEPTED_RISK_WITHOUT_OWNER", row.line,
                      f"{name}: il responsabile è una persona o un ruolo del progetto, non un agente")
        _filled(doc, row, name, ("Motivo",))
        if row["Approvazione"] == PENDING:
            pending.append(name)
            doc.details.add(Detail("APPROVAL_PENDING", "warning", f"{name}: l'utente non ha ancora "
                                   f"accettato il rischio; riga da approvare: `{acceptance_line(name, threats[name])}`",
                                   f"{doc.where}:{row.line}"))
        elif not _APPROVAL.fullmatch(row["Approvazione"]):
            doc.bad(row.line, f"{name}: «Approvazione» vale APR-nnnn o «{PENDING}»")
        else:
            try:
                _consent(root, row["Approvazione"], acceptance_line(name, threats[name]))
            except AvtError as exc:
                doc.error(exc.code, row.line, f"{name}: {clip(exc.message, 300)}")
    return accepted, pending
