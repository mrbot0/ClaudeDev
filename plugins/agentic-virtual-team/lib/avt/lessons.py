"""Lezioni (00 §3.3): ricerca, aggiunta, deduplicazione e candidate alla promozione (F12)."""
import re
from pathlib import Path

from avt import agents, clock, config, entries, ids, paths, scheduler
from avt.errors import AvtError
from avt.result import Detail

LESSON_STATUSES = ("proposed", "active", "obsolete")
# Campi che assegna il sistema: se presenti nell'input vengono sovrascritti.
_SYSTEM_FIELDS = ("id", "created", "schema_version", "type")
_WORD = re.compile(r"[^\W\d_]{3,}")


class LessonRejected(Exception):
    """Lezione non registrata: porta i rilievi da riportare nel risultato."""

    def __init__(self, summary: str, details: list[Detail]):
        super().__init__(summary)
        self.summary = summary
        self.details = details


def scan_entries(directory: Path):
    """Voci leggibili di una cartella e avvisi per quelle illeggibili."""
    found, warnings = [], []
    if directory.is_dir():
        for f in sorted(directory.glob("*.md")):
            if f.name.startswith("_"):
                continue
            try:
                meta, _ = entries.read_entry(f)
            except AvtError as exc:
                warnings.append(Detail(exc.code, "warning", exc.message, str(f)))
                continue
            found.append((f, meta))
    return found, warnings


def _parameters(root: Path) -> dict:
    return config.load_parameters(root, scheduler.profile(root))


def _active_lessons(root: Path, general: bool | None = None):
    """Lezioni attive (progetto e/o generali) e avvisi di lettura."""
    metas, warnings = [], []
    for is_general in (False, True):
        if general is not None and general != is_general:
            continue
        found, warn = scan_entries(paths.area_path(root, "lezioni", general=is_general))
        warnings += warn
        metas += [m for _, m in found
                  if m.get("type") == "lesson" and m.get("status") == "active"]
    return metas, warnings


def query(root: Path, agent: str, techs: set[str]) -> tuple[list[dict], list[Detail]]:
    """Lezioni attive per l'agente o per una delle tecnologie, dalla più affidabile."""
    agents.require_agent(agent)
    metas, warnings = _active_lessons(root)
    items = []
    for meta in metas:
        ag, tags = meta.get("agents") or [], meta.get("tags") or []
        if agent in ag or techs & set(tags):
            items.append(entries._plain(meta))  # noqa: SLF001
    items.sort(key=lambda m: m.get("confidence") or 0, reverse=True)
    return items, warnings


def add(root: Path, data: dict) -> str:
    """Valida e scrive una lezione; restituisce l'ID assegnato (F12)."""
    meta = {k: v for k, v in data.items() if k not in _SYSTEM_FIELDS}
    meta.update(schema_version=1, type="lesson", created=clock.iso(clock.now()))
    meta.setdefault("level", "project")
    general = meta["level"] == "general"
    if general:
        meta["status"] = "proposed"  # la rende active solo l'approvazione dell'utente
    else:
        meta.setdefault("status", "active")
        if meta["status"] not in LESSON_STATUSES:
            raise LessonRejected("Lezione non valida: nulla scritto", [Detail(
                "SCHEMA_INVALID", "error",
                f"Campo 'status': valore non ammesso {meta['status']!r}; "
                f"attesi: {list(LESSON_STATUSES)}", "status")])
    prefix = "GLES" if general else "LES"
    problems = entries.validate_entry(dict(meta, id=f"{prefix}-0000"), root)
    if problems:
        raise LessonRejected("Lezione non valida: nulla scritto", problems)
    minimum = float(_parameters(root)["lessons.min_confidence"])
    if meta["confidence"] < minimum:
        raise LessonRejected("Lezione non registrata: affidabilità insufficiente", [Detail(
            "CONFIDENCE_TOO_LOW", "error",
            f"confidence {meta['confidence']} sotto il minimo {minimum}", "confidence")])
    entry_id = ids.next_id(prefix, root)
    target = paths.area_path(root, "lezioni", general=general, create=True) / f"{entry_id}.md"
    entries.write_entry(target, dict(meta, id=entry_id))
    return entry_id


def _words(meta: dict) -> set[str]:
    text = f"{meta.get('rule') or ''} {meta.get('root_cause') or ''}".lower()
    return set(_WORD.findall(text))


def jaccard(a: set[str], b: set[str]) -> float:
    """Somiglianza di Jaccard |a∩b| / |a∪b|; 0.0 se entrambi gli insiemi sono vuoti."""
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def dedupe(root: Path, threshold: float | None) -> list[dict]:
    """Coppie di lezioni attive con somiglianza di Jaccard >= soglia."""
    if threshold is None:
        threshold = float(_parameters(root)["lessons.similarity_threshold"])
    metas, _ = _active_lessons(root)
    metas = sorted((m for m in metas if m.get("id")), key=lambda m: str(m["id"]))
    words = [_words(m) for m in metas]
    pairs = []
    for i in range(len(metas)):
        for j in range(i + 1, len(metas)):
            if not (words[i] or words[j]):
                continue
            sim = jaccard(words[i], words[j])
            if sim >= threshold:
                pairs.append({"a": metas[i]["id"], "b": metas[j]["id"],
                              "similarity": round(sim, 4)})
    return pairs


def promote_candidates(root: Path) -> list[dict]:
    """Lezioni attive di progetto viste in almeno `lessons.promotion_min_projects` progetti."""
    minimum = int(_parameters(root)["lessons.promotion_min_projects"])
    metas, _ = _active_lessons(root, general=False)
    out = []
    for meta in metas:
        seen = meta.get("projects_seen")
        if isinstance(seen, list) and len(seen) >= minimum:
            out.append(entries._plain(meta))  # noqa: SLF001
    return out
