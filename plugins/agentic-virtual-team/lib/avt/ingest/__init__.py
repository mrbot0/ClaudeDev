"""Lettura dei documenti in fonti normalizzate `SRC` (decisioni F5, F6, F7).

`convert` sceglie il convertitore per estensione; `ingest_paths` gestisce il lotto: impronte,
archivi ZIP, versioni nuove, scansione del testo sospetto e manifest.
"""
import hashlib
import os
import re
import stat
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
MAX_FILE_BYTES = 50 * 1024 * 1024  # un file singolo (non archivio) oltre questa soglia non si legge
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


def format_of(name: str) -> str:
    """Valore di `format` per un nome di file (estensione se il formato non è noto)."""
    ext = Path(name).suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext == ".zip":
        return "zip"
    fmt, _ = _converters().get(ext, (None, None))
    return fmt or ext.lstrip(".") or "sconosciuto"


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

def _label(root: Path, path: Path, resolve: bool = True) -> str:
    path = path.resolve() if resolve else Path(os.path.abspath(path))
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _is_link(path: Path) -> bool:
    """Collegamento simbolico o giunzione di Windows (Path.is_junction c'è solo da Python 3.12)."""
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if is_junction is not None:
        return is_junction()
    try:
        info = _lstat(path)
    except OSError:
        return False
    # solo le giunzioni (mount point): i file di OneDrive o deduplicati sono punti di
    # reparse con altri tag e si leggono come file normali
    reparse = getattr(info, "st_file_attributes", 0) & getattr(
        stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(reparse) and getattr(info, "st_reparse_tag", 0) == getattr(
        stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)


def _lstat(path: Path):
    return os.lstat(path)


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
        # impronte delle fonti attive: il manifest si legge una volta per lotto e si
        # ricontrolla sotto lock solo quando si scrive
        self.active = {e.get("sha256") for e in sources.load_manifest(root)["sources"]
                       if e.get("status") == "active"}

    def detail(self, code: str, severity: str, message: str, where: str | None) -> None:
        self.report["details"].append(Detail(code, severity, message, where))

    def skip_link(self, path: Path) -> None:
        label = _label(self.root, path, resolve=False)
        self.detail("SYMLINK_SKIPPED", "warning", "Collegamento simbolico non seguito", label)
        self.report["skipped"].append(label)

    def expand(self, paths: list[Path]) -> list[Path]:
        """File da leggere, in ordine di percorso; nelle cartelle i collegamenti non si seguono."""
        memory = team_memory(self.root).resolve()
        found: dict[str, Path] = {}
        for raw in paths:
            path = Path(raw)
            if not path.is_absolute():
                path = self.root / path
            if not path.exists():
                raise AvtError("PATH_NOT_FOUND", f"Il percorso non esiste: {raw}", "fail")
            files = self._walk(path) if path.is_dir() else [path.resolve()]
            for file in files:
                if not file.is_relative_to(memory):
                    found.setdefault(file.as_posix(), file)
        return [found[k] for k in sorted(found)]

    def _walk(self, folder: Path) -> list[Path]:
        base = folder.resolve()
        out = []
        for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
            here = Path(dirpath)
            for name in sorted(dirnames):
                if _is_link(here / name):
                    self.skip_link(here / name)
            dirnames[:] = sorted(n for n in dirnames if not _is_link(here / n))
            for name in sorted(filenames):
                path = here / name
                if _is_link(path):
                    self.skip_link(path)
                    continue
                resolved = path.resolve()
                if not resolved.is_relative_to(base):  # uscita dalla cartella per altre vie
                    self.skip_link(path)
                elif resolved.is_file():
                    out.append(resolved)
        return out

    # un file (anche estratto da un archivio): True se è diventato una fonte
    def file(self, path: Path, label: str, name: str, depth: int, budget: _Budget | None) -> bool:
        try:
            sha = sources.sha256_file(path)
            size = path.stat().st_size
        except OSError as exc:
            # impronta del percorso, marcata "path:", al posto di quella del contenuto
            sha = "path:" + hashlib.sha256(label.encode("utf-8")).hexdigest()
            conv = _unreadable(format_of(name), name, "FILE_DAMAGED", "file non leggibile",
                               f"File non leggibile ({type(exc).__name__})")
            return self.create(conv, label, name, sha, member=depth > 0)
        if sha in self.active:
            self.report["skipped"].append(label)
            return False
        if Path(name).suffix.lower() == ".zip":
            return self.archive(path, label, name, depth, sha, budget or _Budget())
        if size > MAX_FILE_BYTES:
            conv = _unreadable(format_of(name), name, "FILE_TOO_LARGE", "file troppo grande",
                               f"File oltre {MAX_FILE_BYTES // 2**20} MB: non letto")
        else:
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
        path = None
        try:
            with sources.manifest_transaction(self.root) as manifest:
                if any(e.get("sha256") == sha and e.get("status") == "active"
                       for e in manifest["sources"]):  # letto nel frattempo da un'altra istanza
                    self.report["skipped"].append(label)
                    return False
                src_id = next_id("SRC", self.root)
                meta["id"] = src_id
                # una versione nuova sostituisce la fonte attiva con lo stesso percorso
                # originale (regola S4) e le letture non attive dello stesso contenuto
                old = [e for e in manifest["sources"] if e.get("status") != "superseded" and (
                    (e.get("status") == "active" and e.get("original_path") == label)
                    or e.get("sha256") == sha)]
                if old:
                    meta["supersedes"] = [e["id"] for e in old]
                problems = validate_entry(meta, self.root)
                if problems:
                    raise AvtError("SCHEMA_INVALID", "; ".join(d.message for d in problems))
                path = area_path(self.root, "fonti", create=True) / f"{src_id}.md"
                write_entry(path, meta, body)
                for entry in old:
                    entry["status"] = "superseded"
                    self.active.discard(entry.get("sha256"))
                manifest["sources"].append({
                    "id": src_id, "original_name": name, "original_path": label, "sha256": sha,
                    "format": meta["format"], "read_at": meta["created"], "status": status,
                    "completeness": {"pages_total": conv.pages_total,
                                     "pages_extracted": conv.pages_extracted,
                                     "empty_ratio": None},
                })
        except BaseException:
            if path is not None:  # manifest non scritto: niente fonte orfana
                path.unlink(missing_ok=True)
            raise
        # dopo il manifest: il frontmatter delle fonti sostituite (una rotta non ferma il lotto)
        for entry in old:
            self._supersede(entry, src_id)
        if status == "active":
            self.active.add(sha)
        self.report["created"].append(src_id)
        if status == "unreadable":
            self.report["unreadable"].append({"path": label, "reason": conv.unreadable_reason})
        for d in conv.details:
            self.detail(d.code, d.severity, d.message, d.where or label)
        self._findings(path, body, findings, moved, hidden, label)
        return True

    def _supersede(self, entry: dict, new_id: str) -> None:
        self.report["superseded"].append(entry.get("id"))
        old_path = sources.source_path(self.root, entry.get("id"))
        if old_path is None or not old_path.is_file():
            return
        try:
            meta, body = read_entry(old_path)
            meta.update(status="superseded", superseded_by=new_id,
                        updated=clock.iso(clock.now()))
            write_entry(old_path, meta, body)
        except (AvtError, OSError) as exc:
            self.detail("STATE_CORRUPT", "warning",
                        f"Fonte sostituita ({entry.get('id')}) non aggiornabile: "
                        f"{getattr(exc, 'code', type(exc).__name__)}; il manifest è aggiornato",
                        _label(self.root, old_path))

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
    files = batch.expand(paths)
    done = 0
    for index, path in enumerate(files):
        if group_size is not None and done >= group_size:
            batch.report["remaining"] = [_label(root, p) for p in files[index:]]
            break
        label = _label(root, path)
        try:
            if batch.file(path, label, path.name, 0, None):
                done += 1
        except Exception as exc:  # noqa: BLE001 - guasto di stato: il lotto continua e lo dichiara
            traceback.print_exc(file=sys.stderr)
            batch.detail("INGEST_ERROR", "error",
                         f"Fonte non scritta ({getattr(exc, 'code', type(exc).__name__)}): "
                         "le fonti già create restano valide", label)
    return batch.report


def overall_status(report: dict) -> Status:
    """`error` se una fonte non si è potuta scrivere; `not_run` se nessuna fonte è stata
    convertita per librerie mancanti; altrimenti `pass`."""
    if any(d.code == "INGEST_ERROR" for d in report["details"]):
        return Status.ERROR
    missing = sum(1 for d in report["details"] if d.code == "LIB_MISSING")
    if report["created"] and missing >= len(report["created"]):
        return Status.NOT_RUN
    return Status.PASS
