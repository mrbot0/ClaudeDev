"""`risk.py`: registro dei rischi (`RSK`, 00 §3.11).

Punteggio = probabilità × impatto, da 1 a 25. Conta sempre quello calcolato, non quello scritto. Un
rischio aperto senza descrizione, mitigazione, piano B, responsabile o data di revisione è un errore
in ogni comando."""

import re
from pathlib import Path

from avt import clock, config, entries, paths, staleness
from avt.errors import AvtError
from avt.mdtable import is_empty
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import CappedDetails, clip

_ID = re.compile(r"RSK-\d{4,}", re.ASCII)
_REQUIRED = {"description": "descrizione", "mitigation": "mitigazione", "plan_b": "piano B",
             "owner": "responsabile"}


def _problems(meta: dict, where: str) -> list[Detail]:
    missing = [f"{label} (`{field}`)" for field, label in _REQUIRED.items()
               if not isinstance(meta.get(field), str) or is_empty(meta[field])]
    if staleness.as_date(meta.get("review_by")) is None:
        missing.append("data di revisione (`review_by`)")
    out = []
    if missing:
        out.append(Detail("RISK_INCOMPLETE", "error", f"{meta['id']}: manca {', '.join(missing)}",
                          where))
    return out + [Detail(d.code, d.severity, f"{meta['id']}: {clip(d.message)}", where)
                  for d in entries.validate_entry(meta)]


def _score(meta: dict) -> int | None:
    values = [meta.get("probability"), meta.get("impact")]
    if any(isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 5 for v in values):
        return None
    return values[0] * values[1]


def _load(root: Path, details: CappedDetails) -> list[tuple[str, dict, str]]:
    return staleness.load(root, paths.area_path(root, "rischi"), "risk", details)


def _open(root: Path, details: CappedDetails) -> list[tuple[str, dict]]:
    """I rischi aperti; i loro problemi finiscono in `details`."""
    found = []
    for where, meta, _ in _load(root, details):
        if meta.get("status") not in staleness.CLOSED:
            details.extend(_problems(meta, where))
            found.append((where, meta))
    return found


def _threshold(root: Path) -> int:
    return config.load_parameters(root, config.active_profile(root))["risk.escalation_score"]


def _row(where: str, meta: dict, score: int) -> dict:
    due = staleness.as_date(meta.get("review_by"))
    return {"id": meta["id"], "score": score, "category": clip(meta.get("category"), 40),
            "description": clip(meta.get("description")), "plan_b": clip(meta.get("plan_b")),
            "owner": clip(meta.get("owner"), 60), "review_by": due.isoformat() if due else None,
            "file": where}


def _outcome(details: CappedDetails, count: int) -> str:
    if details.error_total:
        return "fail"
    if not count:
        details.append(Detail("NO_FILES", "warning", "Nessun rischio aperto nel registro"))
        return "not_run"
    return "pass"


def _unwritable(meta: dict, body: str) -> tuple[str, str, str] | None:
    """Perché la voce non si riscrive: gli alias YAML si scrivono per intero."""
    try:
        if entries.fits(meta, body, MAX_INPUT_BYTES):
            return None
    except RecursionError:
        return ("SCHEMA_INVALID", "error", "Il frontmatter contiene un riferimento a sé stesso o è "
                "troppo annidato: file non modificato")
    return ("INPUT_TOO_LARGE", "error", f"La voce riscritta supera {MAX_INPUT_BYTES} byte: file non "
            "modificato")


def score(root: Path, entry_id: str, save: bool = False) -> tuple[str, list[Detail], dict]:
    """Punteggio di un rischio; con `save` lo scrive nella voce, se la voce è valida."""
    if not _ID.fullmatch(entry_id):
        raise AvtError("ARGS_INVALID", f"--id deve essere un rischio RSK-nnnn, non {clip(entry_id)}")
    details = CappedDetails()
    own = CappedDetails()
    match = next(((w, m, b) for w, m, b in _load(root, details) if m["id"] == entry_id), None)
    if match is None:
        own.extend(d for d in details.result() if (d.where or "").endswith(f"/{entry_id}.md"))
        if not own.total:
            own.append(Detail("ID_NOT_FOUND", "error", f"Rischio inesistente: {entry_id}"))
        return "fail", own.result(), {"id": entry_id, "score": None}
    where, meta, body = match
    own.extend(_problems(meta, where))
    value, threshold = _score(meta), _threshold(root)
    saved = False
    if value is not None and meta.get("score") != value:
        if save and not own.error_total:
            changed = {**meta, "score": value, "updated": clock.iso(clock.now())}
            problem = _unwritable(changed, body)
            if problem:
                own.append(Detail(*problem, where))
            else:
                entries.write_entry(root / where, changed, body)
                saved = True
        elif "score" in meta:
            own.append(Detail("SCORE_MISMATCH", "warning", f"{entry_id}: nella voce c'è "
                              f"{clip(meta['score'])}, il punteggio è {value}. Usa --save", where))
    return "fail" if own.error_total else "pass", own.result(), {
        "id": entry_id, "score": value, "threshold": threshold, "saved": saved,
        "above_threshold": value is not None and value >= threshold}


def top(root: Path, min_score: int | None = None) -> tuple[str, list[Detail], dict]:
    """I rischi aperti con punteggio da `min_score` in su (di norma `risk.escalation_score`)."""
    limit = _threshold(root) if min_score is None else min_score
    details = CappedDetails()
    found = _open(root, details)
    rows = [_row(where, meta, value) for where, meta in found
            if (value := _score(meta)) is not None and value >= limit]
    rows.sort(key=lambda r: (-r["score"], r["id"]))
    for row in rows:
        details.append(Detail("ABOVE_THRESHOLD", "warning", f"{row['id']}: punteggio {row['score']}, "
                              f"soglia {limit}. {row['description']}", row["file"]))
    return _outcome(details, len(found)), details.result(), {
        "min_score": limit, "total": len(found), "risks": rows[:details.limit]}


def stale(root: Path) -> tuple[str, list[Detail], dict]:
    """I rischi aperti con la data di revisione passata."""
    details = CappedDetails()
    found, today, overdue = _open(root, details), clock.now().date(), []
    for where, meta in found:
        due = staleness.as_date(meta.get("review_by"))
        if due is not None and due < today:
            details.append(Detail("REVIEW_OVERDUE", "error", f"{meta['id']}: revisione prevista per il "
                                  f"{due}, responsabile {clip(meta.get('owner'), 60)}", where))
            overdue.append(meta["id"])
    return _outcome(details, len(found)), details.result(), {
        "total": len(found), "overdue": overdue[:details.limit]}
