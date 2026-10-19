"""Controlli sul documento dei requisiti (req-doc.py) e numerazione degli ID (req-id.py)."""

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
