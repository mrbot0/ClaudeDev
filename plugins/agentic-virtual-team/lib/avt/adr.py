"""ADR (decisioni di architettura): creazione, elenco, attivazione e sostituzione (H11)."""

import re
from pathlib import Path

from avt import approvals, clock, links
from avt.entries import EntryTooLarge, read_entry, render_entry, validate_entry, write_entry
from avt.errors import AvtError
from avt.ids import ID_PATTERN, next_id
from avt.locking import atomic_write_text, file_lock
from avt.paths import area_path
from avt.options import MAX_NODES, count_nodes
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import clip

AUTHOR = "ArchitectureModeling"
SECTIONS = ("Contesto", "Decisione", "Alternative considerate", "Conseguenze")
_REQUIREMENT = re.compile(r"(?:REQ|NFR)-\d{4}\Z", re.ASCII)
_TITLE = re.compile(r"#\s+ADR-\d+\s+[—–-]\s+(.*\S)\s*\Z")
_ADR_FILE = re.compile(r"(ADR)-(\d{4,})\.md\Z", re.ASCII)
_ANY_DIGITS = re.compile(r"ADR-\d+\.md\Z")  # anche cifre non ASCII, per segnalarle


def _foreign_digits(name: str) -> bool:
    """`ADR-<cifre>.md` con almeno una cifra non ASCII: non e un ID, ma non deve sparire (T8)."""
    return _ANY_DIGITS.fullmatch(name) is not None and not name.isascii()


def check_id(value: str) -> str:
    """L'ID di un ADR (`ADR-nnnn`); altrimenti ARGS_INVALID, prima di qualsiasi percorso."""
    m = ID_PATTERN.fullmatch(value) if isinstance(value, str) else None
    if not m or m.group(1) != "ADR":
        raise AvtError("ARGS_INVALID", f"Non è un ID di ADR (ADR-nnnn): {value!r}")
    return value


def _adr_files(folder: Path) -> list[tuple[int, Path]]:
    """I file `ADR-nnnn.md` della cartella, collegamenti compresi (chi legge li scarta)."""
    if not folder.is_dir():
        return []
    found = []
    for path in folder.iterdir():
        m = _ADR_FILE.fullmatch(path.name)
        if m and (links.is_link(path) or path.is_file()):
            found.append((int(m.group(2)), path))
    return sorted(found)


def _highest(folder: Path) -> int:
    files = _adr_files(folder)
    return files[-1][0] if files else 0


def _requirements(raw: str | None) -> list[str]:
    if raw is None or not raw.strip():
        return []
    out: list[str] = []
    for token in raw.split(","):
        token = token.strip()
        if not _REQUIREMENT.match(token):
            raise AvtError("ARGS_INVALID",
                           f"--requirements: ID non valido {token!r} (atteso REQ-nnnn o NFR-nnnn)")
        if token not in out:
            out.append(token)
    return out


def new(root: Path, title: str, requirements: list[str] | str | None = None) -> str:
    """Crea `ADR-nnnn.md` in stato `proposed`; gli argomenti si controllano prima di `next_id`."""
    title = (title or "").strip()
    if not title:
        raise AvtError("ARGS_INVALID", "Il titolo è vuoto (--title).")
    if re.search(r"[\r\n]", title):
        raise AvtError("ARGS_INVALID", "Il titolo deve stare su una riga.")
    if isinstance(requirements, str) or requirements is None:
        requirements = _requirements(requirements)
    else:
        requirements = _requirements(",".join(requirements))
    folder = area_path(root, "adr", create=True)
    adr_id = next_id("ADR", root, floor=lambda: _highest(folder))
    meta = {"schema_version": 1, "id": adr_id, "type": "adr", "level": "project",
            "author": AUTHOR, "created": clock.iso(clock.now()), "status": "proposed",
            "requirements": requirements}
    problems = validate_entry(meta)
    if problems:
        raise AvtError("SCHEMA_INVALID", problems[0].message)
    body = f"# {adr_id} — {title}\n\n" + "\n\n".join(f"## {s}" for s in SECTIONS) + "\n"
    write_entry(folder / f"{adr_id}.md", meta, body)
    return adr_id


def _title(body: str) -> str:
    for line in body.splitlines():
        if line.startswith("#"):
            m = _TITLE.match(line)
            return m.group(1) if m else ""
    return ""


def _id_list(value) -> list[str]:
    """Gli ID validi della lista, una volta ciascuno (gli alias YAML non moltiplicano l'uscita)."""
    if not isinstance(value, list):
        return []
    out: dict[str, None] = {}
    for v in value:
        if isinstance(v, str) and ID_PATTERN.fullmatch(v):
            out[v] = None
    return list(out)


def _text(value) -> str | None:
    return clip(value) if isinstance(value, str) else None


def _check_size(path: Path) -> None:
    """Un ADR oltre `MAX_INPUT_BYTES` non si legge (INPUT_TOO_LARGE)."""
    try:
        size = path.stat().st_size
    except OSError:
        return
    if size > MAX_INPUT_BYTES:
        raise AvtError("INPUT_TOO_LARGE",
                       f"{path.name} supera {MAX_INPUT_BYTES} byte: non viene letto", "fail")


def list_adrs(root: Path) -> tuple[list[dict], list[Detail]]:
    """Gli ADR in ordine di ID; un file illeggibile è un `ADR_UNREADABLE` (warning)."""
    folder = area_path(root, "adr")
    adrs: list[dict] = []
    details: list[Detail] = []
    for _, path in _adr_files(folder):
        adr_id = path.stem
        if links.is_link(path):
            details.append(Detail("ADR_UNREADABLE", "warning",
                                  "ADR saltato: e un collegamento simbolico o una giunzione",
                                  path.name))
            continue
        try:
            _check_size(path)
            meta, body = read_entry(path)
            if meta.get("id") != adr_id:
                raise AvtError("SCHEMA_INVALID", f"L'id nel frontmatter non è {adr_id}")
        except (AvtError, UnicodeError) as exc:
            details.append(Detail("ADR_UNREADABLE", "warning",
                                  f"ADR illeggibile: {exc}", path.name))
            continue
        adrs.append({"id": adr_id, "status": _text(meta.get("status")),
                     "title": clip(_title(body)),
                     "requirements": _id_list(meta.get("requirements")),
                     "supersedes": _id_list(meta.get("supersedes")),
                     "superseded_by": _text(meta.get("superseded_by"))})
    if folder.is_dir():
        details.extend(Detail("ADR_UNREADABLE", "warning",
                              "ADR saltato: il numero ha cifre non ASCII, rinominare il file",
                              name)
                       for name in sorted(p.name for p in folder.iterdir())
                       if _foreign_digits(name))
    return adrs, details


def _load(folder: Path, adr_id: str) -> tuple[Path, dict, str]:
    path = folder / f"{adr_id}.md"
    if links.is_link(path):
        raise AvtError("ADR_UNREADABLE",
                       f"{adr_id}.md e un collegamento simbolico o una giunzione: non si segue")
    if not path.is_file():
        raise AvtError("ADR_NOT_FOUND", f"ADR inesistente: {adr_id}", "fail")
    _check_size(path)
    try:
        meta, body = read_entry(path)
    except (AvtError, UnicodeError) as exc:
        raise AvtError("ADR_UNREADABLE", f"ADR illeggibile: {adr_id} ({exc})") from None
    if count_nodes(meta, MAX_NODES) > MAX_NODES:
        raise AvtError("ADR_UNREADABLE",
                       f"Il frontmatter di {adr_id}.md supera {MAX_NODES} nodi (alias a cascata?)")
    if meta.get("id") != adr_id:
        raise AvtError("ADR_UNREADABLE", f"L'id nel frontmatter di {adr_id}.md non coincide")
    return path, meta, body


def _check_writable(meta: dict, body: str, root: Path) -> None:
    """La voce riscritta è valida e non supera `MAX_INPUT_BYTES`; altrimenti nessuna scrittura."""
    problems = validate_entry(meta, root)
    if problems:
        raise AvtError("ADR_UNREADABLE", problems[0].message)
    try:
        if len(render_entry(meta, body, MAX_INPUT_BYTES).encode("utf-8")) > MAX_INPUT_BYTES:
            raise EntryTooLarge
    except EntryTooLarge:
        raise AvtError("INPUT_TOO_LARGE",
                       f"La voce riscritta supera {MAX_INPUT_BYTES} byte: nessun file modificato",
                       "fail") from None


def activate(root: Path, adr_id: str, approval_id: str) -> None:
    """`adr_id` passa da `proposed` ad `active`, con l'approvazione dell'utente in `user_approved`."""
    check_id(adr_id)
    folder = area_path(root, "adr")
    if not folder.is_dir():
        raise AvtError("ADR_NOT_FOUND", f"ADR inesistente: {adr_id}", "fail")
    with file_lock(folder / ".adr"):
        path, meta, body = _load(folder, adr_id)
        status = meta.get("status")
        if status == "superseded":
            raise AvtError("ADR_ALREADY_SUPERSEDED", f"{adr_id} è già sostituito.", "fail")
        if status != "proposed":
            raise AvtError("ADR_ACTIVE_IMMUTABLE",
                           f"{adr_id} è {clip(status)!r}: si attiva solo un ADR proposed.", "fail")
        approvals.require_approved(root, approval_id)
        updated = {**meta, "status": "active", "user_approved": approval_id}
        _check_writable(updated, body, root)
        write_entry(path, updated, body)


def supersede(root: Path, old: str, new: str) -> None:
    """`old` diventa `superseded` (con `superseded_by`), `new` riceve `supersedes` (H11)."""
    check_id(old)
    check_id(new)
    if old == new:
        raise AvtError("ARGS_INVALID", "Un ADR non può sostituire sé stesso.")
    folder = area_path(root, "adr")
    if not folder.is_dir():
        raise AvtError("ADR_NOT_FOUND", f"ADR inesistente: {old}", "fail")
    with file_lock(folder / ".adr"):
        old_path, old_meta, old_body = _load(folder, old)
        new_path, new_meta, new_body = _load(folder, new)
        if old_meta.get("status") == "superseded":
            raise AvtError("ADR_ALREADY_SUPERSEDED", f"{old} è già sostituito.", "fail")
        if new_meta.get("status") != "proposed":
            raise AvtError("ADR_ACTIVE_IMMUTABLE",
                           f"{new} è {clip(new_meta.get('status'))!r}: un ADR approvato non si modifica.",
                           "fail")
        previous = new_meta.get("supersedes")
        if previous is not None and not isinstance(previous, list):
            raise AvtError("ADR_UNREADABLE", f"Il campo 'supersedes' di {new} non è una lista.")
        old_updated = {**old_meta, "status": "superseded", "superseded_by": new}
        new_updated = {**new_meta,
                       "supersedes": [*(previous or []), *([] if old in (previous or []) else [old])]}
        _check_writable(old_updated, old_body, root)
        _check_writable(new_updated, new_body, root)
        original = old_path.read_text(encoding="utf-8")
        write_entry(old_path, old_updated, old_body)
        try:
            write_entry(new_path, new_updated, new_body)
        except BaseException:
            atomic_write_text(old_path, original)  # nessuna sostituzione a metà
            raise
