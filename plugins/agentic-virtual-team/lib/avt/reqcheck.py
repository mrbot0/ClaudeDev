"""Controlli sul documento dei requisiti (req-doc.py), ID, versioni (req-diff.py) e lessico (req-lint.py)."""

import heapq
import math
import re
from functools import lru_cache
from pathlib import Path

from avt import ids, lessons, requirements
from avt.errors import AvtError
from avt.paths import area_path
from avt.requirements import REQUIRED_SECTIONS, Document, norm
from avt.result import Detail

_MEASURE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|[^\W\d_]+(?:/[^\W\d_]+)?)")
_PREFIXES = ("REQ", "NFR")


def validate(doc: Document) -> list[Detail]:
    """Problemi del documento secondo 00 §4.2; ogni problema è un rilievo da correggere."""
    out: list[Detail] = []
    names = [norm(title) for title, _ in doc.sections]
    required = [norm(title) for title in REQUIRED_SECTIONS]
    missing = [title for title, key in zip(REQUIRED_SECTIONS, required) if key not in names]
    for title in missing:
        out.append(Detail("SECTION_MISSING", "error", f"Sezione obbligatoria assente: {title}",
                          doc.where))
    if not missing:
        order = [key for key in dict.fromkeys(names) if key in required]
        if order != required:
            out.append(Detail("SECTION_ORDER", "error",
                              "Le sezioni obbligatorie non sono nell'ordine di 00 §4.1", doc.where))
    out.extend(doc.problems)
    seen: set[str] = set()
    for req in doc.requirements:
        where = f"{doc.where}:{req.line}"
        if req.id in seen:
            out.append(Detail("ID_DUPLICATE", "error", f"{req.id} è definito più di una volta", where))
        seen.add(req.id)
        if not req.active:
            continue
        if req.kind == "REQ":
            if not req.item_list("Criteri di accettazione"):
                out.append(Detail("NO_ACCEPTANCE_CRITERIA", "error",
                                  f"{req.id} non ha criteri di accettazione", where))
            continue
        if not _MEASURE.search(req.field("Misura")):
            out.append(Detail("NFR_NOT_MEASURABLE", "error",
                              f"{req.id}: la Misura non contiene un numero con la sua unità", where))
        if not (req.field("Come si verifica").strip() or req.item_list("Come si verifica")):
            out.append(Detail("NFR_NO_VERIFICATION", "error",
                              f"{req.id}: manca «Come si verifica»", where))
    return out


def next_requirement_id(root: Path, prefix: str) -> str:
    """Prossimo REQ/NFR: il contatore supera anche gli ID scritti a mano in requisiti.md."""
    if prefix not in _PREFIXES:
        raise AvtError("ARGS_INVALID", f"Prefisso non valido: {prefix!r} (ammessi REQ e NFR)")
    document = area_path(root, "requisiti") / "requisiti.md"

    def handwritten_max() -> int:
        if not document.is_file():
            return 0
        try:
            doc = requirements.load_path(document, document.name)
        except AvtError as exc:
            # un documento illeggibile o troppo grande è un guasto di stato (error), non un rifiuto
            raise AvtError(exc.code, exc.message, status="error") from exc
        return max((int(r.id[4:]) for r in doc.requirements if r.kind == prefix), default=0)

    return ids.next_id(prefix, root, handwritten_max)


def resolve_version(root: Path, arg: str) -> str:
    """Argomento di req-diff: `N` (versioni/vN.md), `corrente` (requisiti.md) o un percorso."""
    base = area_path(root, "requisiti")
    if len(arg) <= 9 and re.fullmatch(r"[0-9]+", arg):  # un numero piu lungo e un percorso
        return str(base / "versioni" / f"v{int(arg)}.md")
    if arg == "corrente":
        return str(base / "requisiti.md")
    return arg


def _squash(text: str) -> str:
    return " ".join(text.split())


def _field_state(req: requirements.Requirement):
    """Per ogni etichetta (senza maiuscole) il testo compresso e le voci compresse."""
    labels: dict[str, str] = {}
    fields: dict[str, str] = {}
    items: dict[str, list[str]] = {}
    for label, value in req.fields.items():  # come `req.field`: vince la prima etichetta
        fields.setdefault(label.casefold(), value)
    for label, value in req.items.items():
        items.setdefault(label.casefold(), value)
    for label in (*req.fields, *req.items):
        labels.setdefault(label.casefold(), label)
    return {key: (_squash(fields.get(key, "")), tuple(_squash(i) for i in items.get(key, ())))
            for key in labels}, labels


def _changed(old: requirements.Requirement, new: requirements.Requirement) -> list[str]:
    changed = ["titolo"] if _squash(old.title) != _squash(new.title) else []
    (old_state, old_labels), (new_state, new_labels) = _field_state(old), _field_state(new)
    empty = ("", ())
    for key in dict.fromkeys((*new_state, *old_state)):
        if old_state.get(key, empty) != new_state.get(key, empty):
            changed.append(new_labels.get(key) or old_labels[key])
    return changed


def diff(old: Document, new: Document) -> dict:
    """Requisiti attivi aggiunti, tolti (assenti o passati a `rimosso`) o con campi cambiati."""
    def active(doc: Document) -> dict[str, requirements.Requirement]:
        found: dict[str, requirements.Requirement] = {}
        for req in doc.requirements:
            if req.active:
                found.setdefault(req.id, req)
        return found

    before, after = active(old), active(new)
    modified = []
    for req_id in sorted(before.keys() & after.keys()):
        fields = _changed(before[req_id], after[req_id])
        if fields:
            modified.append({"id": req_id, "fields": fields})
    return {"added": sorted(after.keys() - before.keys()),
            "removed": sorted(before.keys() - after.keys()), "modified": modified}


WEAK_VERBS = ("dovrebbe", "dovrebbero", "potrebbe", "potrebbero", "sarebbe",
              "should", "could", "might", "may")
TBD_MARKERS = ("TBD", "TODO", "da definire", "???", "XXX")

_LINT_FIELDS = ("descrizione", "criteri di accettazione", "misura", "come si verifica")
_COMPARISON = re.compile(
    r"[≤≥<>=]|(?<!\w)(?:entro|al massimo|almeno|meno di|più di|within|at most|at least"
    r"|less than|more than)(?!\w)", re.I)
_NUMBER = re.compile(r"(?<!\w)\d+(?:[.,]\d+)?")
# ogni ramo è ancorato a sinistra (nessuna nuova scansione a ogni posizione) e le cifre sono limitate
_NOT_A_NUMBER = re.compile(
    r"(?<![\w-])[A-Z]{1,10}-\d{1,10}|(?<!\d)\d{1,2}/\d{1,2}/\d{2,4}"
    r"|(?<!\d)\d{4}-\d{2}-\d{2}(?:T[\d:.+Z-]{0,40})?|(?<!\w)\d{1,10}°")
_ANNOTATION = re.compile(r"\s*\([^)]*\)\s*$")
_QUOTE = 80
_LISTED_NUMBERS = 10
_CODES = (("TBD_FOUND", "Segnaposto"), ("WEAK_VERB", "Verbo debole"),
          ("AMBIGUOUS_TERM", "Termine ambiguo"))


def _alternation(words) -> str:
    parts = [r"\s+".join(re.escape(w) for w in word.split())
             for word in sorted(set(words), key=len, reverse=True)]
    return "|".join(parts)


@lru_cache(maxsize=32)
def _word_regex(lexicon_words: tuple[str, ...]) -> re.Pattern:
    """Una sola alternazione con un gruppo per codice, in ordine TBD, WEAK, AMBIGUOUS: il
    motore sceglie un solo codice per parola, in tempo lineare. Senza maiuscole, con confini
    validi anche per lettere accentate e per voci come `ecc.`, `e/o`, `???`."""
    groups = [("tbd", TBD_MARKERS), ("weak", WEAK_VERBS), ("amb", lexicon_words)]
    body = "|".join(f"(?P<{name}>{_alternation(words)})" for name, words in groups if words)
    return re.compile(r"(?<!\w)(?:" + body + r")(?!\w)", re.I)


def _lexicon_words(lexicon: list[str]) -> tuple[str, ...]:
    """Voci del lessico senza l'annotazione tra parentesi e senza quelle già coperte da
    `TBD_FOUND` o `WEAK_VERB`."""
    taken = {w.casefold() for w in (*TBD_MARKERS, *WEAK_VERBS)}
    words = []
    for entry in lexicon:
        if not isinstance(entry, str):
            continue
        word = _ANNOTATION.sub("", entry).strip()
        if word and word.casefold() not in taken:
            words.append(word)
    return tuple(words)


def _quote(text: str) -> str:
    text = " ".join(text[:4 * _QUOTE].split())
    return text if len(text) <= _QUOTE else text[:_QUOTE - 1] + "…"


def _requirement_texts(doc: Document, labels: tuple[str, ...] | None = None):
    """(riga, testo, etichetta in minuscolo) dei campi e delle voci dei requisiti non `rimossi`
    (dai dati del parser: riga di ogni campo e di ogni voce); `labels` limita le etichette."""
    for req in doc.requirements:
        if not req.active:
            continue
        for label, value in req.fields.items():
            key = label.casefold()
            if (labels is None or key in labels) and value.strip():
                yield req.field_lines.get(label, req.line), value, key
        for label, entries in req.items.items():
            key = label.casefold()
            if labels is None or key in labels:
                lines = req.item_lines.get(label, [])
                for index, entry in enumerate(entries):
                    yield (lines[index] if index < len(lines) else req.line), entry, key


def _scenario_lines(doc: Document):
    """(riga, testo) del corpo di `Scenari`, senza titoli e senza blocchi di codice."""
    fenced = False
    for number, line in requirements.section_text(doc, "Scenari"):
        if requirements._FENCE.match(line):
            fenced = not fenced
        elif line.strip() and not fenced and not requirements._HEADING.match(line):
            yield number, line


def _checked_lines(doc: Document):
    """(riga, testo, è la Misura) delle parti da controllare: i campi `Descrizione`,
    `Criteri di accettazione`, `Misura`, `Come si verifica` dei requisiti non `rimossi`
    e il testo di `Scenari`."""
    for number, text, key in _requirement_texts(doc, _LINT_FIELDS):
        yield number, text, key == "misura"
    for number, line in _scenario_lines(doc):
        yield number, line, False


def _numbers_without_unit(text: str) -> list[str]:
    masked = _NOT_A_NUMBER.sub(lambda m: " " * len(m.group()), text)
    return [m.group() for m in _NUMBER.finditer(masked) if not _MEASURE.match(masked, m.start())]


def lint(doc: Document, lexicon: list[str]) -> list[Detail]:
    """Segnaposto, verbi deboli, parole ambigue e numeri senza unità (H5); una parola, un codice."""
    regex = _word_regex(_lexicon_words(lexicon))
    out: list[Detail] = []
    for number, text, is_measure in _checked_lines(doc):
        where, seen = f"{doc.where}:{number}", set()
        for match in regex.finditer(text):
            code, label = _CODES[("tbd", "weak", "amb").index(match.lastgroup)]
            key = (code, match.group().casefold())
            if key in seen:
                continue
            seen.add(key)
            out.append(Detail(code, "error", f"{label} «{match.group()}»: {_quote(text)}", where))
        if is_measure or _COMPARISON.search(text):
            bare = _numbers_without_unit(text)
            if bare:
                listed = ", ".join(bare[:_LISTED_NUMBERS]) + (", …" if len(bare) > _LISTED_NUMBERS else "")
                out.append(Detail("NUMBER_WITHOUT_UNIT", "error",
                                  f"Numero senza unità ({listed}): {_quote(text)}", where))
    return out


BASE_CATEGORIES = ("prestazioni", "sicurezza", "disponibilità", "usabilità", "manutenibilità")
TAG_CATEGORIES = {"pii": ("privacy", "conformità"),
                  "payments": ("sicurezza", "conformità", "disponibilità"),
                  "security": ("sicurezza",), "hot_path": ("prestazioni",),
                  "ui": ("accessibilità", "usabilità"), "porting": ("portabilità",)}


def coverage(doc: Document, tags: list[str]) -> tuple[dict, list[Detail]]:
    """Categorie di NFR richieste (di base e per tag) e quali nessun NFR non `rimosso` copre (H6)."""
    wanted = [tag.strip().casefold() for tag in tags if tag.strip()]
    unknown = [tag for tag in wanted if tag not in TAG_CATEGORIES]
    if unknown:
        raise AvtError("ARGS_INVALID", f"Tag sconosciuto: {', '.join(unknown)} "
                       f"(ammessi {', '.join(TAG_CATEGORIES)})")
    required = list(dict.fromkeys(
        (*BASE_CATEGORIES, *(c for tag in wanted for c in TAG_CATEGORIES[tag]))))
    present = {_squash(r.field("Categoria")).casefold()
               for r in doc.requirements if r.kind == "NFR" and r.active}
    covered = [c for c in required if c in present]
    missing = [c for c in required if c not in present]
    found = [Detail("NFR_CATEGORY_MISSING", "error",
                    f"Nessun requisito non funzionale di categoria «{c}»", c) for c in missing]
    return {"required": required, "covered": covered, "missing": missing}, found


_ID_CITATION = re.compile(r"(?<![\w-])(?:REQ|NFR)-\d{1,10}(?!\w)")
# Corsivo alla CommonMark: l'apertura è seguita e la chiusura preceduta da un carattere che non è
# spazio né delimitatore (`2 * 3 * 4` e `x _ y _ z` non sono corsivi). Ogni regex parte solo da un
# delimitatore non preceduto da altri e si ferma al primo delimitatore uguale sulla riga: tempo lineare.
_ITALIC = (re.compile(r"(?<![*\w])\*(?![\s*])([^*\n]*?[^\s*])\*(?![*\w])"),
           re.compile(r"(?<![_\w])_(?![\s_])([^_\n]*?[^\s_])_(?![_\w])"))
_CODE_SPAN = re.compile(r"`[^`\n]*`")


def _no_code(text: str) -> str:
    """Il testo con i frammenti di codice in linea (`...`) sostituiti da spazi."""
    return _CODE_SPAN.sub(lambda m: " " * len(m.group()), text)


def refs(doc: Document) -> list[Detail]:
    """ID citati e non definiti; termini in corsivo (`*x*`, `_x_`) assenti dal glossario (H7).
    Gli ID si cercano nel testo fuori dai titoli, dai blocchi di codice e dal codice in linea; i
    termini nei campi descrittivi dei requisiti non `rimossi` e negli `Scenari`, senza codice in linea."""
    out: list[Detail] = []
    defined = requirements.defined_ids(doc)
    fenced = False
    for number, line in enumerate(doc.lines, start=1):
        if requirements._FENCE.match(line):
            fenced = not fenced
            continue
        heading = requirements._HEADING.match(line)
        if fenced or (heading and requirements._LOOKS_LIKE_ID.match(heading.group(2).lstrip("*_` "))):
            continue
        for cited in dict.fromkeys(m.group() for m in _ID_CITATION.finditer(_no_code(line))):
            if cited not in defined:
                out.append(Detail("UNDEFINED_ID", "error",
                                  f"{cited} è citato ma il documento non lo definisce",
                                  f"{doc.where}:{number}"))
    glossary = {_squash(term).casefold() for term in doc.glossary}
    texts = [(n, t) for n, t, _ in _requirement_texts(doc, _LINT_FIELDS)]
    for number, text in sorted([*texts, *_scenario_lines(doc)], key=lambda item: item[0]):
        found = sorted((m.start(), _squash(m.group(1))) for regex in _ITALIC
                       for m in regex.finditer(_no_code(text)))
        seen: set[str] = set()
        for _, term in found:
            key = term.casefold()
            if not term or key in glossary or key in seen:
                continue
            seen.add(key)
            out.append(Detail("UNDEFINED_TERM", "error",
                              f"Il termine «{term}» è in corsivo ma non è nel Glossario",
                              f"{doc.where}:{number}"))
    return out


def _dup_words(req: requirements.Requirement) -> frozenset[str]:
    """Parole (minuscole, almeno 3 lettere) di titolo + Descrizione + criteri (REQ) o titolo + Misura (NFR)."""
    if req.kind == "REQ":
        parts = [req.title, req.field("Descrizione"), *req.item_list("Criteri di accettazione")]
    else:
        parts = [req.title, req.field("Misura")]
    return frozenset(lessons._WORD.findall(" ".join(parts).lower()))  # noqa: SLF001


def _similar_pairs(sets: list[frozenset[str]], threshold: float):
    """Genera (i, j, somiglianza) con i < j e Jaccard >= soglia (senza ordine e senza tenerle in
    memoria), senza confrontare tutte le coppie.
    Filtro per dimensione (Jaccard <= min/max) e per prefisso: due insiemi con Jaccard >= t
    condividono una parola tra le prime `n - ceil(t·n) + 1` di ciascuno, ordinando le parole
    dalla più rara; si verificano solo le coppie che condividono una di queste parole."""
    frequency: dict[str, int] = {}
    for words in sets:
        for word in words:
            frequency[word] = frequency.get(word, 0) + 1
    order = sorted((i for i, w in enumerate(sets) if w), key=lambda i: (len(sets[i]), i))
    index: dict[str, list[int]] = {}
    for i in order:
        size = len(sets[i])
        ranked = sorted(sets[i], key=lambda w: (frequency[w], w))
        prefix = ranked[:size - math.ceil(threshold * size - 1e-9) + 1]
        candidates: set[int] = set()
        for word in prefix:
            for j in index.get(word, ()):
                if len(sets[j]) >= threshold * size - 1e-9:
                    candidates.add(j)
        for j in candidates:
            similarity = lessons.jaccard(sets[i], sets[j])
            if similarity >= threshold:
                yield min(i, j), max(i, j), similarity
        for word in prefix:
            index.setdefault(word, []).append(i)


MAX_DUPLICATE_PAIRS = 100


def duplicate_pairs(doc: Document, threshold: float) -> tuple[list[Detail], int]:
    """Come `duplicates`, con il numero totale di coppie: i rilievi sono al più `MAX_DUPLICATE_PAIRS`
    (le prime in ordine di documento) più un rilievo di riepilogo; le altre coppie si contano e basta."""
    if not 0 < threshold <= 1:
        raise AvtError("ARGS_INVALID", f"Soglia {threshold!r} fuori da (0, 1]")
    shown: list[Detail] = []
    total = 0
    for kind in _PREFIXES:
        first: dict[str, requirements.Requirement] = {}
        for r in doc.requirements:  # un ID ripetuto si confronta una volta (ID_DUPLICATE e di req-doc)
            if r.kind == kind:
                first.setdefault(r.id, r)
        reqs = [r for r in first.values() if r.active]
        count = 0
        best: list[tuple[int, int, float]] = []  # heap dei più grandi (i, j) per tenere i più piccoli
        for i, j, similarity in _similar_pairs([_dup_words(r) for r in reqs], threshold):
            count += 1
            item = (-i, -j, similarity)
            if len(best) < MAX_DUPLICATE_PAIRS:
                heapq.heappush(best, item)
            elif item > best[0]:
                heapq.heapreplace(best, item)
        total += count
        for neg_i, neg_j, similarity in sorted(best, reverse=True):
            i, j = -neg_i, -neg_j
            if len(shown) < MAX_DUPLICATE_PAIRS:
                shown.append(Detail("NEAR_DUPLICATE", "error",
                                    f"{reqs[i].id} e {reqs[j].id} sono quasi uguali "
                                    f"(somiglianza {similarity:.2f} ≥ {threshold:g})",
                                    f"{reqs[i].id},{reqs[j].id}"))
    if total > len(shown):
        shown.append(Detail("NEAR_DUPLICATE", "error", f"... altre {total - len(shown)} coppie omesse",
                            doc.where))
    return shown, total


def duplicates(doc: Document, threshold: float) -> list[Detail]:
    """Coppie di REQ (o di NFR) non `rimossi` con somiglianza di Jaccard >= soglia (H8), al più
    `MAX_DUPLICATE_PAIRS` più un riepilogo."""
    return duplicate_pairs(doc, threshold)[0]
