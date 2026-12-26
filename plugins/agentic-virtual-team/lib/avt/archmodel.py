"""Lettura del modello C4 (Mermaid C4 o Structurizr DSL): elementi, gerarchia, relazioni, tag, requisiti.

Un solo tokenizzatore lineare (stringhe, parentesi, graffe) e uno stack esplicito dei blocchi:
nessuna ricorsione sulla profondità del file.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from avt.errors import AvtError
from avt.requirements import MAX_INPUT_BYTES, Document
from avt.result import Detail
from avt.text import clip

REQ_ID = re.compile(r"\b(?:REQ|NFR)-[0-9]{4}\b")
EXTENSIONS = {".mmd": "mermaid", ".dsl": "structurizr"}

_HEADERS = ("C4Context", "C4Container", "C4Component")
_MM_ELEMENTS: dict[str, tuple[str, bool]] = {}
for _base, _kind, _suffixes in (("Person", "person", ("",)), ("System", "system", ("", "Db", "Queue")),
                                ("Container", "container", ("", "Db", "Queue")),
                                ("Component", "component", ("", "Db", "Queue"))):
    for _suffix in _suffixes:
        _MM_ELEMENTS[_base + _suffix] = (_kind, False)
        _MM_ELEMENTS[_base + _suffix + "_Ext"] = (_kind, True)
_MM_BOUNDARIES = {"Boundary": None, "Enterprise_Boundary": None,
                  "System_Boundary": "system", "Container_Boundary": "container"}
_MM_REL = re.compile(r"^(?:Rel|BiRel)(?:_(?:U|D|L|R|Up|Down|Left|Right|Back))?$")
_MM_IGNORED = {"UpdateElementStyle", "UpdateRelStyle", "UpdateLayoutConfig", "AddElementTag",
               "AddRelTag", "LAYOUT_WITH_LEGEND", "LAYOUT_TOP_DOWN", "LAYOUT_LEFT_RIGHT",
               "LAYOUT_AS_SKETCH", "SHOW_LEGEND", "SHOW_FLOATING_LEGEND", "HIDE_STEREOTYPE"}

_DSL_KINDS = {"person": "person", "softwaresystem": "system", "container": "container",
              "component": "component"}
_DSL_SKIP = {"views", "styles", "configuration", "properties", "deploymentenvironment"}
_DSL_BLOCKS = {"workspace", "model", "enterprise", "group"}
_DSL_ATTRS = {"description", "technology", "url", "name", "title"}

_STR = r'(?P<str>"(?:[^"\\\n]|\\.)*")|(?P<badstr>"[^\n]*)'
_REST = r'(?P<arrow>->)|(?P<punct>[(){},=;])|(?P<word>(?:(?!->)[^\s"(){},=;])+)'
_RX = {
    "mermaid": re.compile(r"(?P<title>^[ \t]*title\b[^\n]*)|(?P<comment>%%[^\n]*)|"
                          + _STR + "|" + _REST, re.M),
    "structurizr": re.compile(r"(?P<bcomment>(?s:/\*.*?(?:\*/|\Z)))|(?P<comment>^[ \t]*(?://|#)[^\n]*)|"
                              + _STR + "|" + _REST, re.M),
}


@dataclass
class Element:
    alias: str
    kind: str
    label: str
    external: bool
    parent: str | None
    tags: list[str]
    requirements: list[str]
    line: int


@dataclass
class Model:
    format: str
    elements: dict[str, Element]
    relations: list[tuple[str, str, int]]
    problems: list[Detail]
    duplicates: list[tuple[str, int]] = field(default_factory=list)
    where: str = ""
    boundaries: set[str] = field(default_factory=set)


def _unique(items):
    return list(dict.fromkeys(items))


def _split_tags(text: str) -> list[str]:
    return [t.strip() for t in text.split(",") if t.strip()]


class _Builder:
    def __init__(self, fmt: str, where: str):
        self.fmt, self.where = fmt, where
        self.elements: dict[str, Element] = {}
        self.relations: list[tuple[str, str, int]] = []
        self.problems: list[Detail] = []
        self.duplicates: list[tuple[str, int]] = []
        # (riga di apertura, elemento che contiene, elemento il cui blocco è aperto qui)
        self.stack: list[tuple[int, str | None, str | None]] = []
        self.boundaries: set[str] = set()
        self.skip = 0
        self.seen_sets: dict[str, tuple[set, set]] = {}

    def err(self, line: int, message: str) -> None:
        self.problems.append(Detail("PARSE_ERROR", "error", message, f"{self.where}:{line}"))

    @property
    def current(self) -> str | None:
        return self.stack[-1][1] if self.stack else None

    @property
    def owner(self) -> str | None:
        return self.stack[-1][2] if self.stack else None

    def add_element(self, alias, kind, label, external, tags, texts, line) -> bool:
        """True se l'elemento è nuovo; un alias ripetuto resta registrato in `duplicates`."""
        if not alias:
            self.err(line, "alias dell'elemento mancante")
            return False
        if alias in self.elements or alias in self.boundaries:
            self.duplicates.append((alias, line))
            return False
        tags = _unique(tags)
        reqs = _unique(m for t in [*texts, *tags] for m in REQ_ID.findall(t))
        self.elements[alias] = Element(alias, kind, label, external, self.current, tags, reqs, line)
        return True

    # --- tokenizzatore -------------------------------------------------------------------
    def tokenize(self, text: str) -> list[tuple[str, str, int]]:
        toks: list[tuple[str, str, int]] = []
        line, last = 1, 0
        for m in _RX[self.fmt].finditer(text):
            line += text.count("\n", last, m.start())
            last = m.end()
            kind, val = m.lastgroup, m.group()
            if kind in ("comment", "title"):
                continue
            if kind == "bcomment":
                if not val.endswith("*/") or len(val) < 4:
                    self.err(line, "commento /* non chiuso")
                line += val.count("\n")
            elif kind == "badstr":
                self.err(line, "stringa non chiusa")
            elif kind == "str":
                toks.append(("str", val[1:-1].replace('\\"', '"'), line))
            elif kind == "arrow":
                toks.append(("->", val, line))
            elif kind == "punct":
                toks.append((val, val, line))
            else:
                toks.append(("word", val, line))
        return toks

    # --- blocchi -------------------------------------------------------------------------
    def open_block(self, line: int, info) -> None:
        if info is None:
            self.err(line, "graffa aperta senza un'istruzione che la introduca")
            info = ("block", None)
        kind, alias = info
        if kind == "skip":
            self.stack.append((line, self.current, None))
            self.skip = 1
        elif kind in ("element", "dup"):
            self.stack.append((line, alias, alias if kind == "element" else None))
        else:
            self.stack.append((line, self.current, None))

    def close_block(self, line: int) -> None:
        if self.skip:
            self.skip -= 1
            if self.skip:
                return
        if not self.stack:
            self.err(line, "graffa chiusa in più")
            return
        self.stack.pop()

    def run(self, toks, unit_fn) -> None:
        """Divide i token in istruzioni (per riga, `;` o graffa) e tiene lo stack dei blocchi."""
        cur: list = []
        last_open = None

        def flush():
            nonlocal cur, last_open
            last_open = unit_fn(cur) if cur and not self.skip else None
            cur = []

        for tok in toks:
            kind, _, line = tok
            if cur and (line != cur[-1][2] or kind == ";"):
                flush()
            if kind == ";":
                continue
            if kind == "{":
                if self.skip:
                    self.skip += 1
                    cur = []
                    continue
                info = unit_fn(cur) if cur else last_open
                cur, last_open = [], None
                self.open_block(line, info)
            elif kind == "}":
                flush()
                last_open = None
                self.close_block(line)
            else:
                cur.append(tok)
        flush()
        for opened, _, _ in self.stack:
            self.err(opened, "graffa non chiusa")

    # --- Mermaid -------------------------------------------------------------------------
    def mermaid_unit(self, toks):
        i, n, info = 0, len(toks), None
        while i < n:
            kind, val, line = toks[i]
            if kind != "word" or i + 1 >= n or toks[i + 1][0] != "(":
                self.err(line, f"istruzione non riconosciuta: {val!r}")
                return None
            depth, j = 0, i + 1
            while j < n:
                if toks[j][0] == "(":
                    depth += 1
                elif toks[j][0] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            else:
                self.err(line, "parentesi non chiusa")
                return None
            info = self.mermaid_macro(val, line, toks[i + 2:j])
            i = j + 1
        return info

    def mermaid_macro(self, name, line, argtoks):
        args: list[list] = [[]]
        depth = 0
        for t in argtoks:
            depth += (t[0] == "(") - (t[0] == ")")
            if t[0] == "," and depth == 0:
                args.append([])
            else:
                args[-1].append(t)
        pos: list[str] = []
        named: dict[str, str] = {}
        for a in args:
            if len(a) == 3 and a[0][0] == "word" and a[0][1].startswith("$") and a[1][0] == "=":
                named[a[0][1].lower()] = a[2][1]
            else:
                pos.append(" ".join(t[1] for t in a))
        if name in _MM_IGNORED:
            return None
        if name in _MM_ELEMENTS or name in _MM_BOUNDARIES:
            if name in _MM_ELEMENTS:
                kind, external = _MM_ELEMENTS[name]
            else:
                kind, external = _MM_BOUNDARIES[name], False
            alias = pos[0] if pos else ""
            label = pos[1] if len(pos) > 1 else ""
            if kind is None:
                if not alias:
                    self.err(line, "alias del confine mancante")
                elif alias in self.elements or alias in self.boundaries:
                    self.duplicates.append((alias, line))
                else:
                    self.boundaries.add(alias)
                return ("boundary", None)
            added = self.add_element(alias, kind, label, external, _split_tags(named.get("$tags", "")),
                                     [*pos[1:], *named.values()], line)
            if name in _MM_BOUNDARIES and alias:
                return ("element" if added else "dup", alias)
            return None
        if _MM_REL.match(name):
            if len(pos) < 2 or not pos[0] or not pos[1]:
                self.err(line, f"{name}: servono almeno due alias")
            else:
                self.relations.append((pos[0], pos[1], line))
            return None
        self.err(line, f"istruzione non riconosciuta: {name!r}")
        return None

    # --- Structurizr ---------------------------------------------------------------------
    def dsl_unit(self, toks):
        line = toks[0][2]
        kinds = [t[0] for t in toks]
        if "->" in kinds:
            i = kinds.index("->")
            if i == 1 and kinds[0] == "word":
                src = toks[0][1]
            elif i == 0 and self.current:
                src = self.current
            else:
                self.err(line, "relazione senza elemento di partenza")
                return None
            if i + 1 >= len(toks) or kinds[i + 1] != "word":
                self.err(line, "relazione senza elemento di arrivo")
                return None
            self.relations.append((src, toks[i + 1][1], line))
            return ("relation", None)  # un blocco proprio della relazione non tocca gli elementi
        if kinds[0] != "word":
            self.err(line, f"istruzione non riconosciuta: {toks[0][1]!r}")
            return None
        if len(toks) >= 3 and kinds[1] == "=" and kinds[2] == "word":
            return self.dsl_element(toks[0][1], toks[2][1], toks[3:], line)
        word = toks[0][1].lower()
        strings = [t[1] for t in toks[1:] if t[0] == "str"]
        if word.startswith("!"):
            return None
        if word in _DSL_KINDS:
            return self.dsl_element("", toks[0][1], toks[1:], line)
        if word in _DSL_SKIP:
            return ("skip", None)
        if word in _DSL_BLOCKS:
            return ("block", None)
        cur = self.elements.get(self.owner or "")
        if word == "tags":
            if cur:
                seen_tags, seen_reqs = self._seen(cur)
                for s in strings:
                    for t in _split_tags(s):
                        if t not in seen_tags:
                            seen_tags.add(t)
                            cur.tags.append(t)
                    self._add_reqs(cur, seen_reqs, s)
                cur.external = any(t.lower() == "external" for t in cur.tags)
            return None
        if word in _DSL_ATTRS:
            if cur:
                seen_reqs = self._seen(cur)[1]
                for s in strings:
                    self._add_reqs(cur, seen_reqs, s)
            return None
        self.err(line, f"istruzione non riconosciuta: {toks[0][1]!r}")
        return None

    def _seen(self, cur):
        """Gli insiemi di tag e ID gia presenti nell'elemento (accanto alle liste: ricerca O(1))."""
        if cur.alias not in self.seen_sets:
            self.seen_sets[cur.alias] = (set(cur.tags), set(cur.requirements))
        return self.seen_sets[cur.alias]

    @staticmethod
    def _add_reqs(cur, seen_reqs, text):
        for r in REQ_ID.findall(text):
            if r not in seen_reqs:
                seen_reqs.add(r)
                cur.requirements.append(r)

    def dsl_element(self, alias, keyword, rest, line):
        kind = _DSL_KINDS.get(keyword.lower())
        if kind is None:
            self.err(line, f"istruzione non riconosciuta: {keyword!r}")
            return None
        strings = [t[1] for t in rest if t[0] == "str"]
        label = strings[0] if strings else ""
        tag_index = 3 if kind in ("container", "component") else 2
        tags = _split_tags(strings[tag_index]) if len(strings) > tag_index else []
        alias = alias or label
        # il nome (prima stringa) e l'etichetta dell'elemento: i suoi ID contano (H9)
        added = self.add_element(alias, kind, label, any(t.lower() == "external" for t in tags), tags,
                                 strings, line)
        if not alias:
            return ("block", None)
        return ("element" if added else "dup", alias)


MAX_PROBLEMS = 100


def _cap(problems: list[Detail], where: str) -> list[Detail]:
    if len(problems) <= MAX_PROBLEMS:
        return problems
    rest = len(problems) - MAX_PROBLEMS
    return problems[:MAX_PROBLEMS] + [Detail("PARSE_ERROR", "error",
                                             f"altri {rest} problemi non mostrati", where)]


def parse_text(text: str, fmt: str, where: str) -> Model:
    """Interpreta il testo di un modello; i problemi di lettura sono `PARSE_ERROR` in `problems`."""
    if fmt not in _RX:
        raise ValueError(f"formato sconosciuto: {fmt!r}")
    b = _Builder(fmt, where)
    toks = b.tokenize(text.lstrip("\ufeff"))
    if fmt == "mermaid":
        if not toks or toks[0][0] != "word" or toks[0][1] not in _HEADERS:
            b.err(toks[0][2] if toks else 1,
                  "intestazione C4 mancante (C4Context, C4Container o C4Component)")
            return Model(fmt, {}, [], _cap(b.problems, where), where=where)
        b.run(toks[1:], b.mermaid_unit)
    else:
        b.run(toks, b.dsl_unit)
    return Model(fmt, b.elements, b.relations, _cap(b.problems, where), b.duplicates, where,
                 b.boundaries)


def load(root: Path, arg: str) -> Model:
    """Percorso relativo alla radice del progetto oppure assoluto."""
    path = Path(arg)
    if not path.is_absolute():
        path = Path(root) / path
    fmt = EXTENSIONS.get(path.suffix.lower())
    if fmt is None:
        problem = Detail("PARSE_ERROR", "error",
                         f"Estensione non riconosciuta: {path.suffix!r} (attese .mmd o .dsl)", arg)
        return Model("unknown", {}, [], [problem], where=arg)
    try:
        if not path.is_file():
            raise AvtError("MODEL_NOT_FOUND", f"Modello non trovato: {arg}", status="fail")
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"{arg} supera {MAX_INPUT_BYTES} byte: non viene letto", status="fail")
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AvtError("MODEL_UNREADABLE", f"Modello illeggibile: {arg} ({exc})",
                       status="fail") from exc
    return parse_text(text, fmt, arg)


def check(model: Model) -> list[Detail]:
    """H10: problemi di lettura, alias definiti due volte, relazioni verso alias non definiti."""
    out = list(model.problems)
    for alias, line in model.duplicates:
        out.append(Detail("ELEMENT_DUPLICATE", "error", f"Alias definito più volte: {clip(alias)}",
                          f"{model.where}:{line}"))
    for src, dst, line in model.relations:
        for alias in (src, dst):
            if alias not in model.elements and alias not in model.boundaries:
                out.append(Detail("ELEMENT_UNDEFINED", "error",
                                  f"Relazione verso un elemento non definito: {clip(alias)}",
                                  f"{model.where}:{line}"))
    return out


def components(model: Model) -> list[Element]:
    """Elementi non esterni di tipo container o component; se non ce ne sono, quelli di tipo system."""
    internal = [e for e in model.elements.values() if not e.external]
    found = [e for e in internal if e.kind in ("container", "component")]
    return found or [e for e in internal if e.kind == "system"]


def _cites_below(model: Model) -> set[str]:
    """Gli alias che contengono (a qualunque livello) un elemento che cita requisiti.

    Una sola passata dal basso: da ogni elemento che cita si risale ai genitori e ci si ferma al
    primo gia segnato, cosi ogni elemento si segna una volta (tempo lineare, anche con cicli)."""
    marked: set[str] = set()
    for element in model.elements.values():
        if not element.requirements:
            continue
        parent = element.parent
        while parent and parent not in marked and parent in model.elements:
            marked.add(parent)
            parent = model.elements[parent].parent
    return marked


def trace(doc: Document, model: Model) -> tuple[dict[str, list[str]], list[Detail]]:
    """H10: matrice requisito -> componenti (alias in ordine) e problemi (`REQ_UNCOVERED`,
    `COMPONENT_ORPHAN`; `UNDEFINED_ID` warning per un ID citato da un componente che il documento
    non definisce o ha rimosso, una volta per ID).

    Con problemi di lettura del modello la matrice è vuota; alias duplicati o relazioni verso
    alias non definiti sono riportati ma la matrice si calcola lo stesso."""
    details = check(model)
    if model.problems:
        return {}, details
    active = [r.id for r in doc.requirements if r.active]
    removed = {r.id for r in doc.requirements if not r.active} - set(active)
    comps = components(model)
    matrix: dict[str, dict[str, None]] = {rid: {} for rid in sorted(active)}
    unknown: dict[str, list] = {}
    for comp in comps:
        for rid in comp.requirements:
            if rid in matrix:
                matrix[rid][clip(comp.alias)] = None
            else:
                seen = unknown.setdefault(rid, [comp.alias, 0])
                seen[1] += 1
    cites_below = _cites_below(model)
    details += [Detail("REQ_UNCOVERED", "error", f"Nessun componente cita il requisito {rid}", rid)
                for rid in active if not matrix[rid]]
    details += [Detail("COMPONENT_ORPHAN", "error",
                       f"Il componente {clip(c.alias)} non cita requisiti e non ne contiene che "
                       "li citino", clip(c.alias))
                for c in comps if not c.requirements and c.alias not in cites_below]
    details += [Detail("UNDEFINED_ID", "warning",
                       f"{rid} {'e rimosso' if rid in removed else 'non e definito'} nel documento "
                       f"dei requisiti (citato da {count} componenti)", clip(first))
                for rid, (first, count) in unknown.items()]
    return {rid: sorted(aliases) for rid, aliases in matrix.items() if aliases}, details
