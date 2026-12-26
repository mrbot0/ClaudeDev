"""Diario delle decisioni: raccolta, rilevanza, controllo del riepilogo e conflitti (F13)."""

import json
import re
from datetime import date, datetime
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote

from avt import clock, config, requirements, scheduler
from avt.entries import find_entry, read_entry
from avt.errors import AvtError
from avt.locking import atomic_write_text
from avt.paths import area_path
from avt.result import Detail

# Titoli alla lettera dalla skill decision-journal (sezione 3, 12.2 del documento principale).
SUMMARY_SECTIONS = [
    "Obiettivo del progetto e stato attuale (fase, wave)",
    "Requisiti principali e loro stato",
    "Architettura scelta e perché (con link agli ADR)",
    "Decisioni rilevanti in ordine cronologico, con motivo e alternative",
    "Cosa è cambiato rispetto alle decisioni iniziali",
    "Rischi aperti e problemi noti",
    "Lezioni apprese più importanti",
    "Prossimi passi",
]

IMPACT_RANK = {"low": 0, "medium": 1, "high": 2}
RAW_FILE = "decisioni-raccolte.json"
CHECKED_PREFIXES = ("ADR", "REQ", "NFR", "DEC", "RUL", "LES", "GLES", "RSK", "APR")


# --- raccolta -------------------------------------------------------------

def _json_safe(value):
    if isinstance(value, datetime):
        return clock.iso(value) if value.tzinfo else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return value


def _local_tz():
    return clock.now().tzinfo


def _as_datetime(value) -> datetime | None:
    """Data/ora di `--since`; una data senza ora vale mezzanotte nel fuso di now()."""
    tz = _local_tz()
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=tz)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=tz)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=tz)
    return None


def _created(value) -> datetime | None:
    """`created` di una voce: data e ora con fuso (via clock.parse_iso); se manca, è senza fuso
    o è illeggibile la voce si esclude."""
    if isinstance(value, datetime):
        return value if value.tzinfo is not None and value.utcoffset() is not None else None
    if isinstance(value, str):
        try:
            return clock.parse_iso(value)
        except AvtError:
            return None
    return None


def _entries(root: Path, area: str, types: set[str]):
    d = area_path(root, area)
    if not d.is_dir():
        return
    for path in sorted(d.glob("*.md")):
        meta, _ = read_entry(path)
        if meta.get("type") in types:
            yield meta


def _wanted(meta: dict) -> bool:
    kind = meta.get("type")
    if kind == "approval":
        return meta.get("answer") is not None
    if kind == "lesson":
        return meta.get("status") == "active"
    return True


def collect(root: Path, since: str) -> Path:
    """Scrive stato/decisioni-raccolte.json con le voci create da `since` in poi."""
    start = _as_datetime(since)
    if start is None:
        raise AvtError("ARGS_INVALID", f"data non valida (ISO 8601): {since!r}")
    sources = [("decisioni", {"decision", "ruling"}), ("approvazioni", {"approval"}),
               ("adr", {"adr"}), ("lezioni", {"lesson"}), ("rischi", {"risk"})]
    items = []
    for area, types in sources:
        for meta in _entries(root, area, types):
            created = _created(meta.get("created"))
            if created is not None and created >= start and _wanted(meta):
                items.append((created, str(meta.get("id")), _json_safe(meta)))
    items.sort(key=lambda t: (t[0], t[1]))
    data = {"since": since, "collected": clock.iso(clock.now()), "items": [t[2] for t in items]}
    out = area_path(root, "stato", create=True) / RAW_FILE
    atomic_write_text(out, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return out


# --- rilevanza ------------------------------------------------------------

def _min_impact_rank(root: Path) -> int:
    value = config.load_parameters(root, scheduler.profile(root)).get("decision_journal.min_impact")
    if value not in IMPACT_RANK:
        raise AvtError("CONFIG_INVALID",
                       f"decision_journal.min_impact non valido: {value!r}; atteso uno tra "
                       f"{sorted(IMPACT_RANK)}")
    return IMPACT_RANK[value]


def _filled(value) -> bool:
    if value is None:
        return False
    if isinstance(value, (str, list, dict)):
        return bool(value) and (not isinstance(value, str) or bool(value.strip()))
    return True


def _decision_reasons(item: dict, threshold: int) -> list[str]:
    reasons = []
    impact = item.get("impact")
    if impact in ("high", "medium") and IMPACT_RANK[impact] >= threshold:
        reasons.append(f"impatto {impact}")
    if item.get("reversible") is False:
        reasons.append("irreversibile")
    if _filled(item.get("user_approved")):
        reasons.append("approvata dall'utente")
    if _filled(item.get("supersedes")):
        reasons.append("sostituisce una decisione")
    areas = item.get("areas")
    if isinstance(areas, list) and len(areas) >= 2:
        reasons.append("più aree")
    return reasons


def relevant(root: Path, items: list[dict]) -> list[dict]:
    """Le voci rilevanti, ciascuna con `reasons`. LES e RSK passano come contesto."""
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise AvtError("INPUT_INVALID", "L'input deve essere un elenco di voci (mappe)",
                       status="fail")
    threshold = _min_impact_rank(root)
    out = []
    for item in items:
        kind = item.get("type")
        if kind in ("decision", "ruling"):
            reasons = _decision_reasons(item, threshold)
        elif kind == "approval":
            reasons = ["approvazione con risposta"] if item.get("answer") is not None else []
        elif kind == "adr":
            reasons = ["ADR attivo"] if item.get("status") == "active" else []
        elif kind == "lesson":
            reasons = ["contesto"] if item.get("status") == "active" else []
        elif kind == "risk":
            reasons = ["contesto"]
        else:
            reasons = []
        if reasons:
            out.append({**item, "reasons": reasons})
    return out


# --- controllo del riepilogo ---------------------------------------------

_FENCE = re.compile(r"^\s*(```|~~~)")
_CODE_SPAN = re.compile(r"`+[^`\n]*`+")
_LINK = re.compile(r"\[[^\]\n]*\]\(\s*(?:<([^>\n]*)>|([^)\s]*))[^)\n]*\)")
# `\d` di proposito (T8): un ID con cifre non ASCII risulta inesistente, non ignorato
_ID = re.compile(r"\b(" + "|".join(CHECKED_PREFIXES) + r")-(\d{4,})\b")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")


def _normalize_title(text: str) -> str:
    """Titolo senza numero, senza maiuscole, fino alla prima parentesi o virgola."""
    text = re.sub(r"^\s*\d+\s*[.)]?\s*", "", text).split("(")[0].split(",")[0]
    return re.sub(r"\s+", " ", text).strip().rstrip(".:;,").casefold()


def _prose_lines(text: str):
    """(numero riga, riga) fuori dai blocchi di codice recintati."""
    fenced = False
    for n, line in enumerate(text.splitlines(), 1):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            yield n, line


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def _requirement_ids(root: Path) -> set[str]:
    base = area_path(root, "requisiti")
    found: set[str] = set()
    for path in [base / "requisiti.md", *sorted((base / "versioni").glob("*.md"))]:
        try:
            found |= requirements.defined_ids(requirements.load_path(path, path.name))
        except AvtError:
            continue  # assente, troppo grande o illeggibile: si salta come prima
    return found


def _id_exists(root: Path, entry_id: str, req_ids: set[str]) -> bool:
    if entry_id.startswith(("REQ-", "NFR-")):
        return entry_id in req_ids
    return find_entry(root, entry_id) is not None


def _link_exists(root: Path, base_dir: Path, decoded: str, raw: str) -> bool:
    """Vero se il collegamento è un file esistente dentro la radice.

    Si decodifica prima e si valida poi: percorsi di rete, con lettera di unità, con
    barra rovesciata o fuori dalla radice non toccano mai il file system.
    URL con schema (http, mailto...) non si controllano e valgono come esistenti.
    """
    if re.match(r"^[A-Za-z][A-Za-z0-9+.\-]+:", raw):
        return True
    if ("\\" in decoded or chr(0) in decoded or decoded.startswith("//")
            or PureWindowsPath(decoded).drive or _SCHEME.match(decoded)):
        return False
    base = root if decoded.startswith("/") else base_dir
    candidate = (base / decoded.lstrip("/")).resolve(strict=False)
    if not candidate.is_relative_to(root.resolve()):
        return False
    return candidate.exists()


def check_summary(root: Path, path: Path) -> list[Detail]:
    """Sezioni, ordine, collegamenti e ID del riepilogo. Non segue né apre URL."""
    path = Path(path)
    if not path.is_absolute():
        path = root / path
    where = _rel(root, path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [Detail("SUMMARY_NOT_FOUND", "error", f"Riepilogo assente o illeggibile: {where}",
                       where)]
    out: list[Detail] = []
    lines = list(_prose_lines(text))

    headings: dict[str, int] = {}
    for n, line in lines:
        m = re.match(r"^##\s+(.*?)\s*#*\s*$", line)
        if m:
            headings.setdefault(_normalize_title(m.group(1)), n)
    positions = []
    for title in SUMMARY_SECTIONS:
        pos = headings.get(_normalize_title(title))
        if pos is None:
            out.append(Detail("SECTION_MISSING", "error",
                              f"Sezione mancante: {title.split('(')[0].strip()}", where))
        else:
            positions.append(pos)
    if not out and positions != sorted(positions):
        out.append(Detail("SECTION_ORDER", "error",
                          "Le 8 sezioni non sono nell'ordine previsto", where))

    req_ids = _requirement_ids(root)
    for n, line in lines:
        line = _CODE_SPAN.sub("", line)
        for m in _LINK.finditer(line):
            target = m.group(1) if m.group(1) is not None else m.group(2)
            if not target or target.startswith("#"):
                continue
            clean = unquote(re.split(r"[#?]", target, maxsplit=1)[0])
            if not clean:
                continue
            if not _link_exists(root, path.parent, clean, target):
                out.append(Detail("BROKEN_LINK", "error",
                                  f"Collegamento a un file inesistente: {target}",
                                  f"{where}:{n}"))
        prose = _LINK.sub(lambda m: m.group(0)[:m.group(0).index("](") + 1], line)
        seen = set()
        for m in _ID.finditer(prose):
            entry_id = f"{m.group(1)}-{m.group(2)}"
            if entry_id in seen:
                continue
            seen.add(entry_id)
            if not _id_exists(root, entry_id, req_ids):
                out.append(Detail("BROKEN_LINK", "error", f"ID inesistente: {entry_id}",
                                  f"{where}:{n}"))
    return out


# --- conflitti ------------------------------------------------------------

def _text_of(meta: dict) -> str:
    value = meta.get("decision") if meta.get("type") == "decision" else meta.get("ruling")
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _supersedes(meta: dict) -> set[str]:
    sup = meta.get("supersedes")
    return {str(s) for s in sup} if isinstance(sup, list) else set()


def conflicts(root: Path) -> list[Detail]:
    """Voci DEC/RUL attive con lo stesso `subject`, esito diverso e nessun `supersedes`."""
    by_subject: dict[str, list[dict]] = {}
    for meta in _entries(root, "decisioni", {"decision", "ruling"}):
        subject = meta.get("subject")
        if meta.get("status") == "active" and isinstance(subject, str) and subject.strip():
            by_subject.setdefault(subject.strip(), []).append(meta)
    out = []
    for subject, group in sorted(by_subject.items()):
        group.sort(key=lambda m: str(m.get("id")))
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if _text_of(a) == _text_of(b):
                    continue
                if str(a.get("id")) in _supersedes(b) or str(b.get("id")) in _supersedes(a):
                    continue
                out.append(Detail(
                    "CONFLICTING_DECISIONS", "error",
                    f"{a.get('id')} e {b.get('id')} decidono diversamente su '{subject}' "
                    "senza che una sostituisca l'altra", f"{a.get('id')},{b.get('id')}"))
    return out
