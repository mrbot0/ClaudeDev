"""Lettura dei documenti in fonti normalizzate `SRC` (decisioni F5, F6, F7).

`convert` sceglie il convertitore per estensione; `ingest_paths` gestisce il lotto: impronte,
archivi ZIP, versioni nuove, scansione del testo sospetto e manifest.
"""
import re
import sys
import tempfile
import traceback
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from avt import clock, injection, sources
from avt.entries import read_entry, validate_entry, write_entry
from avt.errors import AvtError
from avt.ids import next_id
from avt.paths import area_path, team_memory
from avt.result import Detail, Status

MARKER = "> [!avviso] testo sospetto segnalato da injection-scan"
AUTHOR = "DocumentIngestion"
ZIP_MAX_FILES = 200
ZIP_MAX_BYTES = 100 * 1024 * 1024
ZIP_MAX_DEPTH = 2
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
_CHUNK = 1024 * 1024
_SUFFIX = re.compile(r"\.[A-Za-z0-9]{1,10}\Z")


@dataclass
class Converted:
    format: str
    pages_total: int = 0
    pages_extracted: int = 0
    body: str = ""
    ocr_pages: list = field(default_factory=list)
    vision_pages: list = field(default_factory=list)
    unreadable_reason: str | None = None
    details: list[Detail] = field(default_factory=list)
    hidden_text: str = ""  # testo che non entra nel corpo ma va controllato (commenti HTML)


class Unreadable(Exception):
    """Caso previsto di file non leggibile: codice del Detail e motivo per la fonte."""

    def __init__(self, code: str, reason: str, message: str):
        super().__init__(message)
        self.code, self.reason, self.message = code, reason, message


def _unreadable(fmt: str, title: str, code: str, reason: str, message: str) -> Converted:
    from avt.ingest.text import title_lines
    body = "\n".join(title_lines(title) + [f"Fonte non leggibile: {reason}.", ""])
    return Converted(fmt, body=body, unreadable_reason=reason,
                     details=[Detail(code, "warning", message)])


def _converters() -> dict:
    from avt.ingest import office, optional, text
    return {
        ".md": ("md", lambda p, t: text.convert_plain(p, t, "md")),
        ".txt": ("txt", lambda p, t: text.convert_plain(p, t, "txt")),
        ".csv": ("csv", text.convert_csv),
        ".html": ("html", text.convert_html),
        ".htm": ("html", text.convert_html),
        ".eml": ("eml", text.convert_eml),
        ".docx": ("docx", office.convert_docx),
        ".xlsx": ("xlsx", office.convert_xlsx),
        ".pptx": ("pptx", office.convert_pptx),
        ".pdf": ("pdf", optional.convert_pdf),
        ".xls": ("xls", optional.convert_xls),
        ".msg": ("msg", optional.convert_msg),
    }


def convert(path: Path, name: str | None = None) -> Converted:
    """Converte un file (scelta per estensione); `name` è il titolo, di default il nome del file.

    Gli archivi ZIP li gestisce `ingest_paths`. Non solleva per file illeggibili: restituisce
    una conversione con `unreadable_reason` e il Detail del motivo.
    """
    path = Path(path)
    title = name or path.name
    ext = Path(title).suffix.lower() or path.suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        from avt.ingest.text import title_lines
        return Converted("image", 1, 0, "\n".join(title_lines(title)), vision_pages=[1])
    fmt, handler = _converters().get(ext, (None, None))
    if handler is None:
        return _unreadable(ext.lstrip(".") or "sconosciuto", title, "FORMAT_UNSUPPORTED",
                           "formato non supportato",
                           f"Formato non supportato: {ext or '(senza estensione)'}")
    try:
        return handler(path, title)
    except Unreadable as exc:
        return _unreadable(fmt, title, exc.code, exc.reason, exc.message)
    except Exception as exc:  # noqa: BLE001 - un documento rotto non ferma il lotto
        traceback.print_exc(file=sys.stderr)
        return _unreadable(fmt, title, "FILE_DAMAGED", "file danneggiato",
                           f"File danneggiato o non leggibile ({type(exc).__name__})")


# --- lotto ----------------------------------------------------------------------------------

def _label(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _expand(root: Path, paths: list[Path]) -> list[Path]:
    memory = team_memory(root).resolve()
    found: dict[str, Path] = {}
    for raw in paths:
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        if not path.exists():
            raise AvtError("PATH_NOT_FOUND", f"Il percorso non esiste: {raw}", "fail")
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            resolved = file.resolve()
            if not resolved.is_relative_to(memory):
                found.setdefault(resolved.as_posix(), resolved)
    return [found[k] for k in sorted(found)]


class _Budget:
    """Limiti di un archivio, condivisi con gli archivi annidati."""

    def __init__(self):
        self.files = 0
        self.bytes = 0
        self.stopped = False


class _Batch:
    def __init__(self, root: Path):
        self.root = root
        self.report = {"created": [], "skipped": [], "unreadable": [], "superseded": [],
                       "remaining": [], "details": []}

    def detail(self, code: str, severity: str, message: str, where: str | None) -> None:
        self.report["details"].append(Detail(code, severity, message, where))

    def already_read(self, sha: str, manifest: dict | None = None) -> bool:
        data = manifest if manifest is not None else sources.load_manifest(self.root)
        return any(e.get("sha256") == sha and e.get("status") == "active"
                   for e in data["sources"])

    # un file (anche estratto da un archivio): True se è diventato una fonte
    def file(self, path: Path, label: str, name: str, depth: int, budget: _Budget | None) -> bool:
        sha = sources.sha256_file(path)
        if self.already_read(sha):
            self.report["skipped"].append(label)
            return False
        if Path(name).suffix.lower() == ".zip":
            return self.archive(path, label, name, depth, sha, budget or _Budget())
        conv = convert(path, name)
        return self.create(conv, label, name, sha, member=depth > 0)

    def archive(self, path: Path, label: str, name: str, depth: int, sha: str,
                budget: _Budget) -> bool:
        def refuse(code, reason, message):
            return self.create(_unreadable("zip", name, code, reason, message), label, name, sha,
                               member=depth > 0)

        if depth >= ZIP_MAX_DEPTH:
            self.detail("ARCHIVE_LIMIT", "warning",
                        f"Archivio oltre la profondità {ZIP_MAX_DEPTH}: non letto", label)
            self.report["skipped"].append(label)
            return False
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError):
            return refuse("FILE_DAMAGED", "file danneggiato", "Archivio ZIP non leggibile")
        with zf, tempfile.TemporaryDirectory(prefix="avt-zip-") as tmp:
            members = [i for i in zf.infolist() if not i.is_dir()]
            if any(i.flag_bits & 0x1 for i in members):
                return refuse("PASSWORD_PROTECTED", "protetto da password",
                              "Archivio ZIP cifrato: serve la password")
            work = Path(tmp).resolve()
            created = False
            for index, info in enumerate(members):
                mlabel = f"{label}!/{info.filename}"
                target = self.extract(zf, info, index, work, mlabel, budget)
                if target is not None and self.file(target, mlabel, f"{name}!/{info.filename}",
                                                    depth + 1, budget):
                    created = True
        return created

    def extract(self, zf: zipfile.ZipFile, info: zipfile.ZipInfo, index: int, work: Path,
                label: str, budget: _Budget) -> Path | None:
        """Estrae un membro in `work` con un nome generato; None se rifiutato o oltre i limiti."""
        if budget.stopped:
            self.report["skipped"].append(label)
            return None
        problem = _unsafe_member(info)
        if problem:
            self.detail("ARCHIVE_LIMIT", "warning", f"Membro dell'archivio rifiutato: {problem}",
                        label)
            self.report["skipped"].append(label)
            return None
        if budget.files >= ZIP_MAX_FILES or budget.bytes + info.file_size > ZIP_MAX_BYTES:
            return self._stop(budget, label)
        suffix = _SUFFIX.search(info.filename.replace("\\", "/").rsplit("/", 1)[-1])
        target = (work / f"m{index:05d}{suffix.group(0).lower() if suffix else ''}").resolve()
        if not target.is_relative_to(work) or target.exists():
            self.detail("ARCHIVE_LIMIT", "warning", "Membro dell'archivio rifiutato: percorso",
                        label)
            self.report["skipped"].append(label)
            return None
        written = 0
        try:
            with zf.open(info) as src, open(target, "xb") as dst:
                while chunk := src.read(_CHUNK):
                    written += len(chunk)
                    if budget.bytes + written > ZIP_MAX_BYTES:  # non ci si fida della dimensione dichiarata
                        break
                    dst.write(chunk)
        except Exception as exc:  # noqa: BLE001 - membro rotto o compressione non supportata
            target.unlink(missing_ok=True)
            self.detail("FILE_DAMAGED", "warning",
                        f"Membro dell'archivio non estraibile ({type(exc).__name__})", label)
            self.report["skipped"].append(label)
            return None
        if budget.bytes + written > ZIP_MAX_BYTES:
            target.unlink(missing_ok=True)
            return self._stop(budget, label)
        budget.files += 1
        budget.bytes += written
        return target

    def _stop(self, budget: _Budget, label: str) -> None:
        budget.stopped = True
        self.detail("ARCHIVE_LIMIT", "warning",
                    f"Archivio oltre i limiti ({ZIP_MAX_FILES} file, {ZIP_MAX_BYTES // 2**20} MB "
                    "estratti): i membri restanti non sono stati letti", label)
        self.report["skipped"].append(label)
        return None

    def create(self, conv: Converted, label: str, name: str, sha: str, member: bool) -> bool:
        findings = injection.scan_text(conv.body)
        hidden = injection.scan_text(conv.hidden_text) if conv.hidden_text else []
        body, moved = _mark(conv.body, findings)
        flags = sum(1 for f in findings + hidden if f.kind == "injection")
        status = "unreadable" if conv.unreadable_reason else "active"
        meta = {
            "schema_version": 1, "id": None, "type": "source", "level": "project",
            "author": AUTHOR, "created": clock.iso(clock.now()), "status": status,
            "original_name": name, "original_path": label,
            "format": "zip-member" if member else conv.format, "sha256": sha,
            "pages_total": conv.pages_total, "pages_extracted": conv.pages_extracted,
            "ocr_pages": list(conv.ocr_pages), "vision_pages": list(conv.vision_pages),
            "pii_found": any(f.kind == "pii" for f in findings + hidden),
            "injection_flags": flags, "unreadable_reason": conv.unreadable_reason,
        }
        with sources.manifest_transaction(self.root) as manifest:
            if self.already_read(sha, manifest):  # letto nel frattempo da un'altra istanza
                self.report["skipped"].append(label)
                return False
            src_id = next_id("SRC", self.root)
            meta["id"] = src_id
            old = [e for e in manifest["sources"] if e.get("status") != "superseded" and (
                (e.get("status") == "active" and e.get("original_name") == name)
                or e.get("sha256") == sha)]
            if old:
                meta["supersedes"] = [e["id"] for e in old]
            problems = validate_entry(meta, self.root)
            if problems:
                raise AvtError("SCHEMA_INVALID", "; ".join(d.message for d in problems))
            path = area_path(self.root, "fonti", create=True) / f"{src_id}.md"
            write_entry(path, meta, body)
            for entry in old:
                self._supersede(entry, src_id)
            manifest["sources"].append({
                "id": src_id, "original_name": name, "sha256": sha, "format": meta["format"],
                "read_at": meta["created"], "status": status,
                "completeness": {"pages_total": conv.pages_total,
                                 "pages_extracted": conv.pages_extracted, "empty_ratio": None},
            })
        self.report["created"].append(src_id)
        if status == "unreadable":
            self.report["unreadable"].append({"path": label, "reason": conv.unreadable_reason})
        for d in conv.details:
            self.detail(d.code, d.severity, d.message, d.where or label)
        self._findings(path, body, findings, moved, hidden, label)
        return True

    def _supersede(self, entry: dict, new_id: str) -> None:
        entry["status"] = "superseded"
        old_path = sources.source_path(self.root, entry.get("id"))
        if old_path is not None and old_path.is_file():
            meta, body = read_entry(old_path)
            meta.update(status="superseded", superseded_by=new_id,
                        updated=clock.iso(clock.now()))
            write_entry(old_path, meta, body)
        self.report["superseded"].append(entry.get("id"))

    def _findings(self, path: Path, body: str, findings, moved, hidden, label: str) -> None:
        """Un Detail per rilievo, con il testo già mascherato (mai un dato personale intero)."""
        text = path.read_text(encoding="utf-8")
        offset = text.count("\n") - body.count("\n")  # righe del frontmatter
        where_file = _label(self.root, path)
        for f in findings:
            self._finding(f, f"{where_file}:{offset + moved[f.line]}")
        for f in hidden:
            self._finding(f, f"{label} (commento HTML, non copiato nella fonte)")

    def _finding(self, f, where: str) -> None:
        if f.kind == "injection":
            self.detail("INJECTION_SUSPECT", "warning",
                        f"Testo sospetto ({f.subtype}) marcato nella fonte: {f.excerpt}", where)
        else:
            self.detail("PII_FOUND", "warning", f"Dato personale ({f.subtype}): {f.excerpt}",
                        where)


def _unsafe_member(info: zipfile.ZipInfo) -> str | None:
    name = info.filename.replace("\\", "/")
    if name.startswith("/") or re.match(r"[A-Za-z]:", name):
        return "percorso assoluto"
    if ".." in name.split("/"):
        return "percorso con '..'"
    if (info.external_attr >> 16) & 0o170000 == 0o120000:
        return "collegamento simbolico"
    return None


def _mark(body: str, findings) -> tuple[str, dict[int, int]]:
    """Inserisce MARKER prima di ogni riga con testo sospetto (il testo resta).

    Restituisce il corpo e la mappa riga originale → riga nel corpo marcato (da 1).
    """
    suspicious = {f.line for f in findings if f.kind == "injection"}
    out, moved = [], {}
    for number, line in enumerate(body.split("\n"), 1):
        if number in suspicious:
            out.append(MARKER)
        out.append(line)
        moved[number] = len(out)
    return "\n".join(out), moved


def ingest_paths(root: Path, paths: list[Path], group_size: int | None) -> dict:
    """Converte i file non ancora letti, in ordine di percorso (vedi F6).

    Con `group_size` si ferma dopo quel numero di file convertiti (un archivio conta uno) e
    mette gli altri in `remaining`. Restituisce `created`, `skipped`, `unreadable`,
    `superseded`, `remaining` e `details`.
    """
    root = Path(root).resolve()
    batch = _Batch(root)
    files = _expand(root, paths)
    done = 0
    for index, path in enumerate(files):
        if group_size is not None and done >= group_size:
            batch.report["remaining"] = [_label(root, p) for p in files[index:]]
            break
        if batch.file(path, _label(root, path), path.name, 0, None):
            done += 1
    return batch.report


def overall_status(report: dict) -> Status:
    """`not_run` se nessuna fonte è stata convertita per librerie mancanti, altrimenti `pass`."""
    missing = sum(1 for d in report["details"] if d.code == "LIB_MISSING")
    if report["created"] and missing >= len(report["created"]):
        return Status.NOT_RUN
    return Status.PASS
