"""Rilievi di revisione (`rilievi/FND-*.md`, file 00 sezione 3.9)."""
import os
import re
import sys
from pathlib import Path

from . import clock, links, paths
from .entries import (FINDING_STATUSES, SEVERITIES, EntryTooLarge, read_entry, render_entry,
                      validate_entry)
from .errors import AvtError
from .ids import ID_PATTERN, next_id
from .locking import atomic_write_text, file_lock
from .options import MAX_NODES, count_nodes, load_yaml, parse_yaml_map
from .requirements import MAX_INPUT_BYTES
from .result import Detail
from .text import cap_details, clip

BLOCKING_SEVERITIES = ("critical", "important")
MAX_LISTED = 1000
RESOLUTION_REQUIRED = ("parked", "rejected")
_FND_FILE = re.compile(r"FND-(\d{4,})\.md\Z")
_WAVE = re.compile(r"W\d{2,}\Z")
_TASK = re.compile(r"W\d{2,}-(?:T\d{2,}|[a-z][a-z0-9]*(?:-[a-z0-9]+)*)\Z")
_RULING = re.compile(r"\S[^\r\n]*[ \t][—–-][ \t]+\S[^\r\n]*\Z")
_PLACEHOLDER_ID = "FND-0000"
# campi che assegna lo script: chi scrive il rilievo non li decide
_ASSIGNED = ("schema_version", "id", "type", "created")


def load(root: Path) -> list[dict]:
    """Frontmatter di ogni rilievo (con `id` dal nome del file se manca)."""
    out = []
    for path in sorted(paths.area_path(root, "rilievi").glob("FND-*.md")):
        try:
            meta, _ = read_entry(path)
        except AvtError as exc:
            raise AvtError("FINDING_INVALID", f"{path.name}: {exc.message}") from None
        meta.setdefault("id", path.stem)
        out.append(meta)
    return out


def blocking(items: list[dict], wave: str | None = None, task: str | None = None) -> list[dict]:
    """Rilievi bloccanti (E8): aperti, non duplicati, `critical` o `important`."""
    out = []
    for item in items:
        if item.get("status") != "open" or item.get("duplicate_of"):
            continue
        if item.get("severity") not in BLOCKING_SEVERITIES:
            continue
        if wave is not None and not (
                item.get("wave") == wave or str(item.get("task") or "").startswith(f"{wave}-")):
            continue
        if task is not None and item.get("task") != task:
            continue
        out.append(item)
    return out


class InvalidFinding(Exception):
    """Il rilievo non passa i controlli di `check`: nessuna scrittura, nessun ID consumato."""

    def __init__(self, details: list[Detail]):
        super().__init__(f"{len(details)} problemi")
        self.details = details


def _err(code: str, message: str, where: str | None = None) -> Detail:
    return Detail(code, "error", message, where)


def check(meta: dict, root: Path) -> list[Detail]:
    """K5: i controlli di un rilievo; lista vuota se valido. Non solleva per contenuto strano."""
    if not isinstance(meta, dict):
        return [_err("SCHEMA_INVALID", "Il rilievo deve essere una mappa", "(voce)")]
    # prova, posizione e gravità hanno codici propri: le voci generiche dello stesso campo si tolgono
    out = [Detail(d.code, d.severity, clip(d.message, 300), d.where)
           for d in validate_entry(meta, root)
           if d.where not in ("severity", "file", "line", "evidence")]
    evidence = meta.get("evidence")
    if not isinstance(evidence, str) or not evidence.strip():
        out.append(_err("EVIDENCE_MISSING", "Campo 'evidence': prova mancante, vuota o non testo",
                        "evidence"))
    severity = meta.get("severity")
    if not isinstance(severity, str) or severity not in SEVERITIES:
        out.append(_err("SEVERITY_INVALID",
                        f"Gravità non ammessa {clip(severity)!r}; attese: {sorted(SEVERITIES)}",
                        "severity"))
    file = meta.get("file")
    if not isinstance(file, str) or not file.strip():
        out.append(_err("LOCATION_MISSING", "Campo 'file': manca il file del rilievo", "file"))
    line = meta.get("line")
    if line is None:
        category = meta.get("category")
        if not (isinstance(category, str) and category.endswith("-design")):
            out.append(_err("LOCATION_MISSING",
                            "Campo 'line': manca la riga (ammesso null solo per le categorie *-design)",
                            "line"))
    elif isinstance(line, bool) or not isinstance(line, int) or line < 1:
        out.append(_err("LOCATION_MISSING",
                        f"Campo 'line': serve un intero maggiore o uguale a 1, non {clip(line)!r}",
                        "line"))
    return out


def _draft(data: dict, fnd_id: str) -> dict:
    """Il frontmatter completo da un rilievo scritto dal revisore (senza i campi dello script)."""
    if "id" in data:
        raise AvtError("ARGS_INVALID", "Il rilievo non deve avere 'id': lo assegna lo script")
    if data.get("type") not in (None, "finding"):
        raise AvtError("ARGS_INVALID",
                       f"'type' deve essere 'finding', non {clip(data.get('type'))!r}")
    meta = {"schema_version": 1, "id": fnd_id, "type": "finding",
            "level": data.get("level", "project"),
            "author": data.get("author") or data.get("reviewer"),
            "created": clock.iso(clock.now())}
    meta.update({k: v for k, v in data.items() if k not in _ASSIGNED and k not in meta})
    meta.setdefault("status", "open")
    meta.setdefault("resolution", None)
    meta.setdefault("duplicate_of", None)
    return meta


def _too_large(what: str) -> AvtError:
    return AvtError("INPUT_TOO_LARGE", f"{what} supera {MAX_INPUT_BYTES} byte: non viene scritto",
                    "fail")


def _render(meta: dict, body: str = "") -> str:
    try:
        return render_entry(meta, body, MAX_INPUT_BYTES)
    except EntryTooLarge:
        raise _too_large("Il rilievo") from None


def _highest(folder: Path) -> int:
    top = 0
    if folder.is_dir():
        for path in folder.iterdir():
            m = _FND_FILE.fullmatch(path.name)
            if m and (links.is_link(path) or path.is_file()):
                top = max(top, int(m.group(1)))
    return top


def add(root: Path, data: dict) -> str:
    """Registra un rilievo (`status` open se manca) e ne restituisce l'ID.

    Tutti i controlli vengono prima di `next_id`: un rilievo rifiutato non scrive nulla."""
    meta = _draft(data if isinstance(data, dict) else {}, _PLACEHOLDER_ID)
    problems = check(meta, root)
    if problems:
        raise InvalidFinding(problems)
    _render(meta)  # il tetto sul testo scritto (gli alias YAML si espandono)
    folder = paths.area_path(root, "rilievi", create=True)
    with file_lock(folder / ".findings"):
        fnd_id = next_id("FND", root, floor=lambda: _highest(folder))
        meta["id"] = fnd_id
        atomic_write_text(folder / f"{fnd_id}.md", _render(meta))
    return fnd_id


def check_id(value: str) -> str:
    """L'ID di un rilievo (`FND-nnnn`); altrimenti ARGS_INVALID, prima di qualsiasi percorso."""
    m = ID_PATTERN.fullmatch(value) if isinstance(value, str) else None
    if not m or m.group(1) != "FND":
        raise AvtError("ARGS_INVALID", f"Non è un ID di rilievo (FND-nnnn): {clip(value)!r}")
    return value


def check_task(value: str) -> str:
    if not isinstance(value, str) or not _TASK.fullmatch(value):
        raise AvtError("ARGS_INVALID", f"Task non valido (atteso Wnn-Tnn): {clip(value)!r}")
    return value


def check_wave(value: str) -> str:
    if not isinstance(value, str) or not _WAVE.fullmatch(value):
        raise AvtError("ARGS_INVALID", f"Wave non valida (attesa Wnn): {clip(value)!r}")
    return value


def _read_stored(path: Path) -> tuple[dict, str]:
    """Un rilievo su disco, con i guardiani: collegamento, dimensione, alias a cascata."""
    if links.is_link(path):
        raise AvtError("FINDING_INVALID", f"{path.name} è un collegamento: non si segue")
    try:
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"{path.name} supera {MAX_INPUT_BYTES} byte: non viene letto", "fail")
        meta, body = read_entry(path)
    except (OSError, UnicodeError) as exc:
        raise AvtError("FINDING_INVALID", f"{path.name}: illeggibile ({exc})") from None
    except AvtError as exc:
        if exc.code == "INPUT_TOO_LARGE":
            raise
        raise AvtError("FINDING_INVALID", f"{path.name}: {clip(exc.message, 300)}") from None
    if count_nodes(meta, MAX_NODES) > MAX_NODES:
        raise AvtError("FINDING_INVALID",
                       f"Il frontmatter di {path.name} supera {MAX_NODES} nodi (alias a cascata?)")
    meta.setdefault("id", path.stem)
    return meta, body


def read_input(root: Path, arg: str) -> dict:
    """Il rilievo da `validate`/`add`: YAML da file o da stdin (`-`), o una voce `.md` su disco."""
    if arg == "-":
        try:
            raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
            if len(raw) > MAX_INPUT_BYTES:
                raise AvtError("INPUT_TOO_LARGE",
                               f"stdin supera {MAX_INPUT_BYTES} byte: non viene letto", "fail")
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise AvtError("INPUT_INVALID", f"stdin illeggibile ({exc})", "fail") from None
        return parse_yaml_map(text[1:] if text.startswith("\ufeff") else text, "stdin")
    if arg.lower().endswith(".md"):
        path = Path(arg)
        path = path if path.is_absolute() else Path(root) / path
        try:
            inside = Path(os.path.abspath(path)).is_relative_to(Path(os.path.abspath(root)))
        except (OSError, ValueError):
            inside = False
        if not inside:
            raise AvtError("ARGS_INVALID",
                           f"Il percorso deve stare dentro la radice del progetto: {clip(arg)}")
        if not path.is_file() and not links.is_link(path):
            raise AvtError("INPUT_NOT_FOUND", f"File non trovato: {clip(arg)}", "fail")
        try:
            return _read_stored(path)[0]
        except AvtError as exc:
            raise AvtError("INPUT_INVALID" if exc.code == "FINDING_INVALID" else exc.code,
                           exc.message, "fail") from None
    return load_yaml(root, arg)


def validate(root: Path, data: dict) -> list[Detail]:
    """`check` su un rilievo con o senza `id` (una bozza riceve l'ID provvisorio)."""
    if isinstance(data, dict) and "id" not in data:
        data = _draft(data, _PLACEHOLDER_ID)
    return check(data, root)


def _summary(meta: dict) -> dict:
    out = {"id": meta["id"]}
    for key in ("task", "wave", "severity", "category", "file", "reviewer", "status",
                "resolution", "duplicate_of"):
        value = meta.get(key)
        out[key] = clip(value) if isinstance(value, str) else None
    line = meta.get("line")
    out["line"] = line if isinstance(line, int) and not isinstance(line, bool) else None
    return out


def listing(root: Path, task: str, status: str | None = None,
            wave: str | None = None) -> tuple[list[dict], int]:
    """I rilievi del task (al massimo `MAX_LISTED`, in ordine di ID) e il totale vero."""
    found, total, _ = listing_with_skips(root, task, status, wave)
    return found, total


def listing_with_skips(root: Path, task: str, status: str | None = None,
                       wave: str | None = None) -> tuple[list[dict], int, list[Detail]]:
    """Come `listing`, più un `FINDING_SKIPPED` (warning) per ogni file illeggibile saltato."""
    check_task(task)
    if status is not None and status not in FINDING_STATUSES:
        raise AvtError("ARGS_INVALID", f"Stato non ammesso {clip(status)!r}; "
                                       f"attesi: {sorted(FINDING_STATUSES)}")
    if wave is not None:
        check_wave(wave)
    folder = paths.area_path(root, "rilievi")
    found, total, skipped = [], 0, []
    if not folder.is_dir():
        return found, total, skipped
    files = sorted((p for p in folder.iterdir() if _FND_FILE.fullmatch(p.name)),
                   key=lambda p: p.name)
    for path in files:
        try:
            meta, _ = _read_stored(path)
        except AvtError as exc:
            skipped.append(Detail("FINDING_SKIPPED", "warning",
                                  f"Rilievo saltato: {clip(exc.message, 300)}", path.name))
            continue
        if meta.get("task") != task or (status is not None and meta.get("status") != status):
            continue
        if wave is not None and meta.get("wave") != wave:
            continue
        total += 1
        if len(found) < MAX_LISTED:
            found.append(_summary(meta))
    return found, total, cap_details(skipped)


def set_status(root: Path, fnd_id: str, status: str, resolution: str | None = None) -> None:
    """Cambia lo stato di un rilievo; `parked`/`rejected` vogliono `resolution` (formato ruling)."""
    check_id(fnd_id)
    if not isinstance(status, str) or status not in FINDING_STATUSES:
        raise AvtError("ARGS_INVALID", f"Stato non ammesso {clip(status)!r}; "
                                       f"attesi: {sorted(FINDING_STATUSES)}")
    if resolution is not None and not (len(resolution) <= 1000
                                       and not re.search(r"[\r\n]", resolution)
                                       and _RULING.fullmatch(resolution.strip())):
        raise AvtError("ARGS_INVALID",
                       "--resolution deve avere il formato '<decisione> — <motivo>' su una riga "
                       "(al massimo 1000 caratteri)")
    if status in RESOLUTION_REQUIRED and resolution is None:
        raise AvtError("ARGS_INVALID",
                       f"Lo stato '{status}' richiede --resolution '<decisione> — <motivo>'")
    folder = paths.area_path(root, "rilievi")
    path = folder / f"{fnd_id}.md"
    if not folder.is_dir() or not (path.is_file() or links.is_link(path)):
        raise AvtError("FINDING_NOT_FOUND", f"Rilievo inesistente: {fnd_id}", "fail")
    with file_lock(folder / ".findings"):
        meta, body = _read_stored(path)
        if meta.get("duplicate_of"):
            raise AvtError("FINDING_IS_DUPLICATE",
                           f"{fnd_id} è un duplicato di {clip(meta['duplicate_of'])}: "
                           f"si lavora sul rilievo originale", "fail")
        meta["status"] = status
        if resolution is not None:
            meta["resolution"] = resolution.strip()
        elif status not in RESOLUTION_REQUIRED:
            meta["resolution"] = None
        atomic_write_text(path, _render(meta, body))
