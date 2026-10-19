"""Controlli sul documento dei requisiti (req-doc.py), ID, versioni (req-diff.py) e lessico (req-lint.py)."""

import re
from functools import lru_cache
from pathlib import Path

from avt import ids, requirements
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
    if re.fullmatch(r"[0-9]+", arg):
        return str(base / "versioni" / f"v{int(arg)}.md")
    if arg == "corrente":
        return str(base / "requisiti.md")
    return arg


def _squash(text: str) -> str:
    return " ".join(text.split())


def _field_state(req: requirements.Requirement):
    """Per ogni etichetta (senza maiuscole) il testo compresso e le voci compresse."""
    labels: dict[str, str] = {}
    for label in (*req.fields, *req.items):
        labels.setdefault(label.casefold(), label)
    return {key: (_squash(req.field(label)), tuple(_squash(i) for i in req.item_list(label)))
            for key, label in labels.items()}, labels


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


def _checked_lines(doc: Document):
    """(riga, testo, è la Misura) delle parti da controllare: i campi `Descrizione`,
    `Criteri di accettazione`, `Misura`, `Come si verifica` dei requisiti non `rimossi`
    (dai dati del parser: riga di ogni campo e di ogni voce) e il testo di `Scenari`."""
    for req in doc.requirements:
        if not req.active:
            continue
        for label, value in req.fields.items():
            key = label.casefold()
            if key in _LINT_FIELDS and value.strip():
                yield req.field_lines.get(label, req.line), value, key == "misura"
        for label, entries in req.items.items():
            key = label.casefold()
            if key in _LINT_FIELDS:
                lines = req.item_lines.get(label, [])
                for index, entry in enumerate(entries):
                    yield (lines[index] if index < len(lines) else req.line), entry, key == "misura"
    fenced = False
    for number, line in requirements.section_text(doc, "Scenari"):
        if requirements._FENCE.match(line):
            fenced = not fenced
        elif line.strip() and not fenced and not requirements._HEADING.match(line):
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
