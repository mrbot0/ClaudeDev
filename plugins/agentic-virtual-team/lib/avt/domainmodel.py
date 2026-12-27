"""Controllo di `progetto/dominio/modello.md` (04 §3.2): formato fisso, chiavi, relazioni, glossario.

Le tabelle dicono che cosa significa ogni nome, il diagramma ER dice com'è fatto. I due elenchi di
entità devono coincidere lettera per lettera: un nome quasi uguale è un errore, non una somiglianza."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from avt import inputs, requirements
from avt.archmodel import REQ_ID
from avt.errors import AvtError
from avt.mdtable import Document, Row, Section, is_empty, parse, split_list
from avt.result import Detail
from avt.text import clip

SECTIONS = {
    "Entità": Section(("Entità", "Termine", "Aggregato", "Descrizione")),
    "Oggetti valore": Section(("Oggetto valore", "Termine", "Usato da", "Descrizione"), required=False),
    "Aggregati": Section(("Aggregato", "Radice", "Perché è un confine")),
    "Contesti delimitati": Section(("Contesto", "Aggregati", "Motivo"), required=False),
    "Invarianti": Section(("ID", "Invariante", "Aggregato", "Requisiti", "Dove si garantisce")),
    "Diagramma ER": Section(fence="mermaid"),
    "Note": Section(required=False),
}
_NAME = r"[A-Za-z][A-Za-z0-9_]*"
_OPEN = re.compile(rf"({_NAME})\s*\{{")
_ATTRIBUTE = re.compile(rf"([A-Za-z][\w()\[\]-]*)\s+({_NAME})(?:\s+((?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*))?"
                        r'(?:\s+"[^"]*")?')
_RELATION = re.compile(rf'({_NAME})\s+([|}}{{o.-]+)\s+({_NAME})(\s*:\s*(?:"[^"]+"|[\w-]+))?')
_CARDINALITY = re.compile(r"(?:\|o|\|\||\}o|\}\|)(?:--|\.\.)(?:o\||\|\||o\{|\|\{)")
_INVARIANT = re.compile(r"INV-[0-9]{2,4}")


@dataclass
class _Entity:
    line: int
    attributes: set[str] = field(default_factory=set)
    key: bool = False


def _diagram(doc: Document) -> tuple[dict[str, _Entity], int]:
    """Entità e numero di relazioni del blocco `erDiagram`; una riga sconosciuta è un errore."""
    entities: dict[str, _Entity] = {}
    relations: list[tuple[int, str]] = []
    count = 0
    current: _Entity | None = None
    started = False
    last = 0
    for number, raw in doc.blocks.get("Diagramma ER", []):
        line, last = raw.strip(), number
        if not line or line.startswith("%%"):
            continue
        if not started:
            started = line == "erDiagram"
            if not started:
                doc.bad(number, "Il blocco mermaid deve cominciare con «erDiagram»")
                return entities, 0
            continue
        if current is not None:
            if line == "}":
                current = None
                continue
            match = _ATTRIBUTE.fullmatch(line)
            if not match:
                hint = (". Mermaid non accetta la virgola nel tipo: scrivi «numeric» e metti la precisione nella "
                        "nota" if re.match(r"[A-Za-z]\w*\([^)]*,", line) else "")
                doc.bad(number, "Attributo non leggibile (atteso: tipo nome [PK|FK|UK] [\"nota\"]): "
                                f"{clip(line)}{hint}")
                continue
            if match.group(2) in current.attributes:
                doc.error("ELEMENT_DUPLICATE", number, f"Attributo ripetuto: {clip(match.group(2))}")
            current.attributes.add(match.group(2))
            current.key = current.key or "PK" in (match.group(3) or "")
            continue
        match = _OPEN.fullmatch(line)
        if match or re.fullmatch(_NAME, line):
            name = match.group(1) if match else line
            entity = _Entity(number)
            if name in entities:
                doc.error("ELEMENT_DUPLICATE", number, f"Entità ripetuta nel diagramma: {clip(name)}")
            else:
                entities[name] = entity
            current = entity if match else None
            continue
        match = _RELATION.fullmatch(line)
        if not match:
            doc.bad(number, f"Riga del diagramma non riconosciuta: {clip(line)}")
            continue
        count += 1
        relations += [(number, match.group(1)), (number, match.group(3))]
        if not _CARDINALITY.fullmatch(match.group(2)):
            doc.error("CARDINALITY_MISSING", number, "Cardinalità assente o incompleta ai due estremi "
                      f"(per esempio ||--o{{): {clip(line)}")
        if not match.group(4):
            doc.bad(number, f"Relazione senza etichetta (: \"verbo\"): {clip(line)}")
    if current is not None:
        doc.bad(last, "Entità non chiusa: manca «}»")
    for number, name in relations:
        if name not in entities:
            doc.error("RELATION_UNDEFINED_TARGET", number, f"{clip(name)} non è un'entità del diagramma"
                      + _hint(name, entities))
    for name, entity in entities.items():
        if not entity.key:
            doc.error("ENTITY_WITHOUT_KEY", entity.line, f"{clip(name)} non ha un attributo PK")
    return entities, count


def _hint(name: str, known) -> str:
    """Il nome vero, se differisce solo per le maiuscole. Si cerca solo dopo un errore."""
    if len(known) > 200:
        return ""
    near = [k for k in known if k.casefold() == name.casefold()]
    return f" (c'è «{clip(near[0])}»: i nomi si scrivono uguali)" if near else ""


def _unique(doc: Document, section: str, column: str) -> dict[str, Row]:
    out: dict[str, Row] = {}
    for row in doc.rows.get(section, []):
        name = row[column]
        if is_empty(name):
            doc.bad(row.line, f"«{section}»: {column} vuoto")
        elif name in out:
            doc.error("ELEMENT_DUPLICATE", row.line, f"{column} ripetuto: {clip(name)}")
        else:
            out[name] = row
    return out


def _refer(doc: Document, row: Row, column: str, known, what: str) -> list[str]:
    """I nomi di una cella con un elenco; ognuno deve essere in `known`."""
    names = split_list(row[column])
    for name in names:
        if name not in known:
            doc.error("ELEMENT_UNDEFINED", row.line, f"{column}: «{clip(name)}» non è {what}"
                      + _hint(name, known))
    return names


def check(root: Path, model_arg: str, glossary_arg: str) -> tuple[str, dict, list[Detail]]:
    _, text = inputs.read_text(root, model_arg, label="--model", missing_code="MODEL_NOT_FOUND",
                                  errors="strict")
    reqs = requirements.load(root, glossary_arg)
    if not reqs.glossary:
        raise AvtError("INPUT_INVALID", f"{clip(glossary_arg)}: nessun termine sotto «## Glossario»",
                       status="fail")
    doc = parse(text, model_arg, SECTIONS)
    drawn, relations = _diagram(doc)
    entities = _unique(doc, "Entità", "Entità")
    values = _unique(doc, "Oggetti valore", "Oggetto valore")
    aggregates = _unique(doc, "Aggregati", "Aggregato")
    invariants = _unique(doc, "Invarianti", "ID")

    for name, row in entities.items():
        if name not in drawn:
            doc.error("ELEMENT_UNDEFINED", row.line, f"{clip(name)} manca nel diagramma ER"
                      + _hint(name, drawn))
    for name, entity in drawn.items():
        if name not in entities:
            doc.error("ELEMENT_UNDEFINED", entity.line, f"{clip(name)} manca nella tabella «Entità»"
                      + _hint(name, entities))
    for row in doc.rows.get("Entità", []):
        _refer(doc, row, "Aggregato", aggregates, "nella tabella «Aggregati»")
    for row in doc.rows.get("Oggetti valore", []):
        _refer(doc, row, "Usato da", entities, "nella tabella «Entità»")
    for row in [*doc.rows.get("Entità", []), *doc.rows.get("Oggetti valore", [])]:
        if row["Termine"] not in reqs.glossary:
            doc.error("TERM_NOT_IN_GLOSSARY", row.line, f"«{clip(row['Termine'])}» non è nel glossario"
                      + _hint(row["Termine"], reqs.glossary))

    for name, row in aggregates.items():
        root_entity = row["Radice"]
        if root_entity not in entities:
            _refer(doc, row, "Radice", entities, "nella tabella «Entità»")
        elif entities[root_entity]["Aggregato"] != name:
            doc.bad(row.line, f"La radice {clip(root_entity)} appartiene a un altro aggregato: "
                              f"{clip(entities[root_entity]['Aggregato'])}")
        if is_empty(row["Perché è un confine"]):
            doc.bad(row.line, f"Aggregato {clip(name)} senza il motivo del confine")

    _requirements(doc, reqs, invariants, aggregates)
    contexts = _contexts(doc, reqs, aggregates)
    extra = {"entities": len(entities), "value_objects": len(values), "aggregates": len(aggregates),
             "invariants": len(invariants), "relations": relations, "contexts": contexts}
    return "fail" if doc.details.error_total else "pass", extra, doc.details.result()


def _requirements(doc: Document, reqs: requirements.Document, invariants: dict[str, Row],
                  aggregates: dict[str, Row]) -> None:
    active = {r.id for r in reqs.requirements if r.active}
    for name, row in invariants.items():
        if not _INVARIANT.fullmatch(name):
            doc.bad(row.line, f"ID dell'invariante non valido (atteso INV-nn): {clip(name)}")
        for column in ("Invariante", "Dove si garantisce"):
            if is_empty(row[column]):
                doc.bad(row.line, f"{clip(name)}: «{column}» vuoto")
        _refer(doc, row, "Aggregato", aggregates, "nella tabella «Aggregati»")
        if is_empty(row["Requisiti"]):
            doc.error("INVARIANT_WITHOUT_REQUIREMENT", row.line,
                      f"{clip(name)} non cita un requisito: collegala o proponi il requisito mancante")
            continue
        for req in split_list(row["Requisiti"]):
            if not REQ_ID.fullmatch(req):
                doc.bad(row.line, f"{clip(name)}: requisito non valido (REQ-nnnn, NFR-nnnn): {clip(req)}")
            elif reqs.requirements and req not in active:
                doc.error("UNDEFINED_ID", row.line, f"{clip(name)}: {req} non è definito o è rimosso")
    if (invariants or doc.rows.get("Contesti delimitati")) and not reqs.requirements:
        doc.details.add(Detail("UNDEFINED_ID", "warning", "Il file del glossario non contiene requisiti: "
                               "gli ID citati da invarianti e contesti non sono stati verificati",
                               clip(reqs.where)))


def _contexts(doc: Document, reqs: requirements.Document, aggregates: dict[str, Row]) -> int:
    contexts = _unique(doc, "Contesti delimitati", "Contesto")
    if "Contesti delimitati" not in doc.present:
        return 0
    active = {r.id for r in reqs.requirements if r.active}
    owner: dict[str, str] = {}
    for name, row in contexts.items():
        for item in _refer(doc, row, "Aggregati", aggregates, "nella tabella «Aggregati»"):
            if item in owner:
                doc.error("ELEMENT_DUPLICATE", row.line, f"L'aggregato {clip(item)} è già nel contesto "
                                                         f"{clip(owner[item])}")
            owner[item] = name
        cited = REQ_ID.findall(row["Motivo"])
        if not cited:
            doc.bad(row.line, f"Il contesto {clip(name)} non cita il requisito che lo giustifica")
        for req in cited if reqs.requirements else ():
            if req not in active:
                doc.error("UNDEFINED_ID", row.line, f"Contesto {clip(name)}: {req} non è definito o è rimosso")
    for name in aggregates:
        if contexts and name not in owner:
            doc.bad(aggregates[name].line, f"L'aggregato {clip(name)} non sta in nessun contesto delimitato")
    return len(contexts)
