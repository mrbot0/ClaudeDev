"""Voci di memoria: frontmatter YAML + corpo, lettura, scrittura e validazione."""

from datetime import date, datetime
from pathlib import Path

import yaml

from avt.clock import iso, parse_iso
from avt.errors import AvtError
from avt.ids import ID_PATTERN
from avt.locking import atomic_write_text
from avt.options import MAX_NODES, PARSE_ERRORS, count_nodes, parse
from avt.paths import AREAS, GENERAL_AREAS, area_path
from avt.result import Detail
from avt.text import clip

TYPES = {
    "decision", "ruling", "lesson", "knowledge", "practice", "source", "context",
    "risk", "board", "finding", "approval", "adr", "browser_limits", "browser_page",
    "browser_procedure", "browser_run",
}

IMPACTS = {"high", "medium", "low"}
SIGNALS = {"test_failure", "review_rejected", "rollback", "incident",
           "late_requirement_defect", "user_correction", "evaluator_anomaly"}
SEVERITIES = {"critical", "important", "minor"}
FINDING_STATUSES = {"open", "addressed", "parked", "rejected", "deferred"}
BOARD_KINDS = {"announce", "claim", "release", "decision_ref", "question", "answer", "sync"}
APPROVAL_KINDS = {"approval", "action", "notification"}
RISK_CATEGORIES = {"technology", "vendor", "schedule", "security", "data", "people", "cost"}


def _split_frontmatter(text: str) -> tuple[str, str] | None:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r\n") == "---":
            return "".join(lines[1:i]), "".join(lines[i + 1:])
    return None


def read_entry(path: Path) -> tuple[dict, str]:
    """Legge una voce: (frontmatter, corpo). Ogni voce illeggibile (non UTF-8, YAML non valido
    o annidato oltre la ricorsione) -> `SCHEMA_INVALID`."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise AvtError("SCHEMA_INVALID", f"Voce illeggibile: {path} ({exc})") from None
    except UnicodeDecodeError as exc:
        raise AvtError("SCHEMA_INVALID", f"Voce non in UTF-8: {path} ({exc.reason})") from None
    if text.startswith("\ufeff"):
        text = text[1:]
    parts = _split_frontmatter(text)
    if parts is None:
        raise AvtError("SCHEMA_INVALID", f"Frontmatter mancante o non chiuso: {path}")
    head, body = parts
    try:
        meta = parse(head)  # come `safe_load`, con un tetto alle chiavi di fusione
    except RecursionError:
        raise AvtError("SCHEMA_INVALID",
                       f"Frontmatter YAML annidato troppo in profondità: {path}") from None
    except PARSE_ERRORS as exc:  # anche un valore impossibile, come la data 2026-02-30
        raise AvtError("SCHEMA_INVALID", f"Frontmatter YAML non valido: {path} ({exc})") from None
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise AvtError("SCHEMA_INVALID", f"Il frontmatter non è una mappa: {path}")
    return meta, body


def _plain(value):
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


class EntryTooLarge(Exception):
    """Il testo della voce supera il tetto durante la scrittura (il dump si ferma subito)."""


class _Capped:
    """Un flusso di testo che si ferma (`EntryTooLarge`) oltre `limit` caratteri."""

    def __init__(self, limit: int | None):
        self.limit, self.size, self.chunks = limit, 0, []

    def write(self, chunk: str) -> None:
        self.size += len(chunk)
        if self.limit is not None and self.size > self.limit:
            raise EntryTooLarge
        self.chunks.append(chunk)


def render_entry(meta: dict, body: str = "", limit: int | None = None) -> str:
    """Il testo di una voce (`---`, YAML, `---`, corpo), com'è scritto da `write_entry`.

    Con `limit` (caratteri, corpo compreso) il dump si ferma con `EntryTooLarge` appena lo
    supera: gli alias YAML si scrivono per intero e una voce piccola puo diventare enorme."""
    out = _Capped(None if limit is None else limit - len(body))
    yaml.safe_dump(_plain(meta), out, allow_unicode=True, sort_keys=False)
    dumped = "".join(out.chunks)
    return f"---\n{dumped}---\n{body}"


def too_many_nodes(meta: dict) -> bool:
    """Il frontmatter supera `MAX_NODES` nodi, alias contati per intero ma mai espansi."""
    return count_nodes(meta, MAX_NODES) > MAX_NODES


def fits(meta: dict, body: str, limit: int) -> bool:
    """La voce scritta da `write_entry` sta in `limit` byte."""
    try:
        return len(render_entry(meta, body, limit).encode("utf-8")) <= limit
    except EntryTooLarge:
        return False


def write_entry(path: Path, meta: dict, body: str = "") -> None:
    """Scrive una voce in modo atomico (`---`, YAML, `---`, corpo)."""
    atomic_write_text(Path(path), render_entry(meta, body))


def _bad(field: str, message: str) -> Detail:
    return Detail("SCHEMA_INVALID", "error", f"Campo '{field}': {message}", field)


def _blank(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _in(value, allowed) -> bool:
    return isinstance(value, str) and value in allowed


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _need(meta: dict, field: str, out: list) -> bool:
    if _blank(meta.get(field)):
        out.append(_bad(field, "obbligatorio e non vuoto"))
        return False
    return True


def _need_enum(meta: dict, field: str, allowed: set, out: list) -> None:
    if _need(meta, field, out) and not _in(meta[field], allowed):
        out.append(_bad(field, f"valore non ammesso {clip(meta[field])!r}; attesi: {sorted(allowed)}"))


def _need_bool(meta: dict, field: str, out: list) -> None:
    if not isinstance(meta.get(field), bool):
        out.append(_bad(field, "deve essere vero/falso"))


def _need_evidence(meta: dict, out: list) -> None:
    if _blank(meta.get("evidence")):
        out.append(Detail("EVIDENCE_MISSING", "error",
                          "Campo 'evidence': prova mancante o vuota", "evidence"))


def _need_scale(meta: dict, field: str, out: list) -> None:
    value = meta.get(field)
    if not _is_int(value) or not 1 <= value <= 5:
        out.append(_bad(field, "intero da 1 a 5"))


def line_problem(meta: dict) -> str | None:
    """Che cosa non va nel campo `line` di un rilievo (None se va bene): serve un intero da 1 in
    su; `null` vale solo per le categorie `*-design`, che non hanno una riga."""
    line = meta.get("line")
    if line is None:
        category = meta.get("category")
        if isinstance(category, str) and category.endswith("-design"):
            return None
        return "manca la riga (ammesso null solo per le categorie *-design)"
    if not _is_int(line) or line < 1:
        return f"serve un intero maggiore o uguale a 1, non {clip(line)!r}"
    return None


def _common(meta: dict, out: list) -> None:
    version = meta.get("schema_version")
    if not _is_int(version) or version != 1:
        out.append(_bad("schema_version", "deve essere 1"))
    entry_id = meta.get("id")
    if not isinstance(entry_id, str) or not ID_PATTERN.match(entry_id):
        out.append(_bad("id", f"formato non valido {clip(entry_id)!r}"))
    if not _in(meta.get("type"), TYPES):
        out.append(_bad("type", f"tipo non ammesso {clip(meta.get('type'))!r}"))
    if meta.get("level") not in ("project", "general"):
        out.append(_bad("level", "deve essere 'project' o 'general'"))
    _need(meta, "author", out)
    created = meta.get("created")
    if isinstance(created, datetime):
        if created.tzinfo is None or created.utcoffset() is None:
            out.append(_bad("created", "data/ora senza fuso orario"))
    elif isinstance(created, str):
        try:
            parse_iso(created)
        except AvtError as exc:
            out.append(_bad("created", exc.message))
    elif isinstance(created, date):
        out.append(_bad("created", "serve data e ora con fuso orario"))
    else:
        out.append(_bad("created", "obbligatorio (ISO 8601 con fuso)"))
    _need(meta, "status", out)


def _specific(meta: dict, out: list) -> None:
    t = meta.get("type")
    if t == "decision":
        for f in ("subject", "decision", "reason"):
            _need(meta, f, out)
        _need_enum(meta, "impact", IMPACTS, out)
        _need_bool(meta, "reversible", out)
    elif t == "ruling":
        for f in ("subject", "conflict", "ruling", "cost_if_wrong"):
            _need(meta, f, out)
        _need_enum(meta, "impact", IMPACTS, out)
        _need_bool(meta, "reversible", out)
    elif t == "lesson":
        _need_enum(meta, "signal", SIGNALS, out)
        for f in ("context", "what_went_wrong", "root_cause", "rule"):
            _need(meta, f, out)
        _need_evidence(meta, out)
        c = meta.get("confidence")
        if isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 <= c <= 1:
            out.append(_bad("confidence", "numero tra 0 e 1"))
    elif t == "finding":
        _need(meta, "reviewer", out)
        _need_enum(meta, "severity", SEVERITIES, out)
        _need(meta, "file", out)
        problem = line_problem(meta)
        if problem:
            out.append(_bad("line", problem))
        _need_evidence(meta, out)
        if not _in(meta.get("status"), FINDING_STATUSES):
            out.append(_bad("status", f"valore non ammesso {clip(meta.get('status'))!r}"))
    elif t == "board":
        _need_enum(meta, "kind", BOARD_KINDS, out)
        _need(meta, "text", out)
    elif t == "approval":
        _need_enum(meta, "kind", APPROVAL_KINDS, out)
        _need(meta, "phase", out)
        _need(meta, "question", out)
    elif t == "risk":
        _need_enum(meta, "category", RISK_CATEGORIES, out)
        _need_scale(meta, "probability", out)
        _need_scale(meta, "impact", out)
    elif t == "knowledge":
        for f in ("kind", "subject", "statement", "source_urls", "checked"):
            _need(meta, f, out)


def validate_entry(meta: dict, root: Path | None = None) -> list[Detail]:
    """Controlla una voce; lista vuota se valida. Non solleva per contenuto non valido."""
    if not isinstance(meta, dict):
        return [_bad("(voce)", "il frontmatter deve essere una mappa")]
    out: list[Detail] = []
    _common(meta, out)
    _specific(meta, out)
    sup = meta.get("supersedes")
    if sup is not None:
        if not isinstance(sup, list):
            out.append(_bad("supersedes", "deve essere una lista di ID"))
        elif root is not None:
            for ref in sup:
                if not isinstance(ref, str) or find_entry(root, ref) is None:
                    out.append(Detail("ID_NOT_FOUND", "error",
                                      f"Voce sostituita inesistente: {clip(ref)}", "supersedes"))
    return out


def find_entry(root: Path, entry_id: str) -> Path | None:
    """Cerca `<ID>.md` nelle aree di progetto e generali (non ricorsivo)."""
    if not isinstance(entry_id, str) or not ID_PATTERN.match(entry_id):
        return None
    name = f"{entry_id}.md"
    dirs = [area_path(root, a) for a in AREAS]
    dirs += [area_path(root, a, general=True) for a in GENERAL_AREAS]
    for d in dirs:
        candidate = d / name
        if candidate.is_file():
            return candidate
    return None
