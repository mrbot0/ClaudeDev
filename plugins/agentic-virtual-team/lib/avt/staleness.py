"""`staleness.py`: voci di conoscenza esterna (`KNW`) da ricontrollare (P4).

Una voce è scaduta se è passata `expires`, se `checked` è più vecchia dell'età massima (vince la più
severa) o se una delle due non è una data. `expires` può mancare: conta l'età. Non modifica nulla."""

import os
from datetime import date, datetime, timedelta
from pathlib import Path

from avt import clock, config, entries, paths
from avt.errors import AvtError
from avt.links import is_link
from avt.options import MAX_NODES
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

MAX_ENTRIES = 10_000
CLOSED = ("obsolete", "superseded", "rejected")


def load(base: Path, folder: Path, kind: str, details) -> list[tuple[str, dict, str]]:
    """Le voci di tipo `kind` in `folder` (sotto `base`): (percorso, campi, corpo).
    Una voce in una sottocartella non si legge e si segnala con un avviso. Ogni file che non si legge
    o non è di quel tipo è un errore in `details`: una voce non letta non è una voce a posto.
    `where` è relativo a `base`."""
    if not folder.is_dir():
        return []
    if is_link(folder):
        raise AvtError("INPUT_UNREADABLE", f"La cartella è un collegamento: {folder.name}",
                       status="fail")
    skipped: list[Detail] = []
    files, truncated = bounded_walk(
        base, folder, accept=lambda n: n.lower().endswith(".md") and not n.startswith("_"),
        max_entries=MAX_ENTRIES, skipped=skipped)
    for item in skipped:
        entry = (item.where or "").lower().endswith(".md")
        details.append(Detail(item.code, "error" if entry else "warning", item.message, item.where))
    if truncated:
        details.append(Detail("WALK_TRUNCATED", "error", f"Oltre {MAX_ENTRIES} voci: le altre non "
                              "sono state lette", folder.relative_to(base).as_posix()))
    found = []
    for path, info in files:
        where = path.relative_to(base).as_posix()
        if path.parent != folder:
            details.append(Detail("FILE_SKIPPED", "warning", "Voce in una sottocartella: non letta, "
                                  "spostala nella cartella principale", where))
            continue
        if info.st_size > MAX_INPUT_BYTES:
            details.append(Detail("INPUT_TOO_LARGE", "error",
                                  f"Oltre {MAX_INPUT_BYTES} byte: non letta", where))
            continue
        try:
            meta, body = entries.read_entry(path)
        except AvtError as exc:
            details.append(Detail(exc.code, "error", clip(exc.message), where))
            continue
        except (ValueError, ArithmeticError, LookupError, TypeError, AttributeError):
            details.append(Detail("SCHEMA_INVALID", "error",
                                  "Un valore del frontmatter non è valido", where))
            continue
        if entries.too_many_nodes(meta):
            details.append(Detail("INPUT_TOO_LARGE", "error", f"Il frontmatter supera {MAX_NODES} nodi "
                                  "(alias a cascata?): voce non letta", where))
            continue
        if meta.get("type") != kind or meta.get("id") != path.stem:
            details.append(Detail("SCHEMA_INVALID", "error",
                                  f"Serve `type: {kind}` e un `id` uguale al nome del file", where))
            continue
        found.append((where, meta, body))
    return found


def as_date(value) -> date | None:
    """Una data YAML o ISO 8601, `None` se non lo è."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(value.strip()).date() if (
            isinstance(value, str) and len(value.strip()) >= 10) else None
    except ValueError:
        return None


def _reason(meta: dict, today: date, max_age: int) -> str | None:
    checked, expires = as_date(meta.get("checked")), as_date(meta.get("expires"))
    if checked is None:
        return "manca una data `checked` valida"
    if checked > today:
        return f"`checked` è nel futuro ({checked})"
    if meta.get("expires") is not None and expires is None:
        return "`expires` non è una data"
    if expires is not None and expires < today:
        return f"scaduta il {expires}"
    if checked < today - timedelta(days=max_age):
        return f"controllata il {checked}, oltre {max_age} giorni fa"
    return None


def check(root: Path, max_age_days: int | None = None) -> tuple[str, list[Detail], dict]:
    """Voci della memoria generale e della copia di progetto."""
    if max_age_days is None:
        max_age_days = config.load_parameters(root, config.active_profile(root))[
            "knowledge.max_age_days"]
    details = CappedDetails()
    today = clock.now().date()
    items, count = [], 0
    general = Path(os.path.abspath(paths.general_memory()))
    for level, base, folder in (
            ("general", general, general / paths.GENERAL_AREAS["conoscenza"]),
            ("project", root, paths.area_path(root, "conoscenza"))):
        for where, meta, _ in load(base, folder, "knowledge", details):
            if meta.get("status") in CLOSED:
                continue
            count += 1
            reason = _reason(meta, today, max_age_days)
            if reason is None:
                continue
            subject = clip(meta.get("subject"), 100)
            details.append(Detail("STALE_ENTRIES", "error", f"{meta['id']} ({subject}): {reason}",
                                  where))
            items.append({"id": meta["id"], "level": level, "subject": subject,
                          "kind": clip(meta.get("kind"), 40), "reason": reason})
    extra = {"checked": count, "max_age_days": max_age_days, "items": items[:details.limit]}
    if details.error_total:
        return "fail", details.result(), extra
    if not count:
        details.append(Detail("NO_FILES", "warning", "Nessuna voce di conoscenza da controllare"))
    return "pass" if count else "not_run", details.result(), extra
