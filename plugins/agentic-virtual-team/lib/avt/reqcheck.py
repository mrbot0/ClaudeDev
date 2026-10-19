"""Controlli sul documento dei requisiti (req-doc.py), ID (req-id.py) e confronto di versioni (req-diff.py)."""

import re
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
