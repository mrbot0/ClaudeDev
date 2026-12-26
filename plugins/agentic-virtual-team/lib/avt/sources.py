"""Fonti normalizzate (SRC): ancore, citazioni, manifest e impronte (decisione F5)."""
import contextlib
import hashlib
import html
import json
import re
from pathlib import Path

from avt.entries import read_entry
from avt.errors import AvtError
from avt.ids import ID_PATTERN
from avt.locking import atomic_write_text, file_lock
from avt.paths import area_path, team_memory

CITATION_RE = re.compile(r"\[S:([^\]\n]*)\]")
ANCHOR_LINE_RE = re.compile(r'<a id="([^"]*)"></a>\Z')
UNRECOGNIZED = ""  # primo elemento delle coppie di parse_citations per una forma non valida

_PART_RE = re.compile(r"(SRC-[0-9]{4,})\s+(\S.*)\Z")
_UNIT_RE = re.compile(r"(p|slide|par)\.?\s*(\d+)\Z", re.IGNORECASE)
_BLOCK = 1024 * 1024


def anchor_line(anchor: str) -> str:
    """Riga di ancora del corpo: `<a id="X"></a>`."""
    return f'<a id="{html.escape(anchor, quote=True)}"></a>'


def normalize_anchor(raw: str) -> str:
    """`p.12` → `p12`, `slide 4` → `slide4`, `par 3` → `par3`; le altre (`Costi!B7`) restano."""
    text = raw.strip()
    m = _UNIT_RE.fullmatch(text)
    if m:
        return f"{m.group(1).lower()}{m.group(2)}"
    return text


def parse_citations(line: str) -> list[tuple[str, str]]:
    """Coppie `(SRC-nnnn, ancora normalizzata)` delle citazioni `[S:...]` di una riga.

    Più citazioni nella stessa parentesi si separano con `;`. Una parte che non rispetta
    la grammatica (`SRC-nnnn <ancora>`) dà `(UNRECOGNIZED, <testo della parte>)`: chi
    controlla le citazioni la segnala, non la ignora.
    """
    out: list[tuple[str, str]] = []
    for m in CITATION_RE.finditer(line):
        for part in m.group(1).split(";"):
            text = part.strip()
            pm = _PART_RE.fullmatch(text)
            if pm:
                out.append((pm.group(1), normalize_anchor(pm.group(2))))
            else:
                out.append((UNRECOGNIZED, text))
    return out


def anchors(body: str) -> dict[str, tuple[int, int]]:
    """Ancora → (inizio, fine esclusa) del suo testo, come indici di `body.split("\\n")`.

    Il testo va dalla riga dopo l'ancora (saltando le ancore consecutive, che condividono
    lo stesso testo, come le celle di una riga di tabella) fino all'ancora successiva.
    Se un'ancora compare due volte vale la prima.
    """
    lines = body.split("\n")
    marks = [(i, html.unescape(m.group(1))) for i, line in enumerate(lines)
             if (m := ANCHOR_LINE_RE.match(line))]
    out: dict[str, tuple[int, int]] = {}
    k = 0
    while k < len(marks):
        group = [marks[k]]
        while k + len(group) < len(marks) and marks[k + len(group)][0] == group[-1][0] + 1:
            group.append(marks[k + len(group)])
        start = group[-1][0] + 1
        nxt = k + len(group)
        end = marks[nxt][0] if nxt < len(marks) else len(lines)
        for _, name in group:
            out.setdefault(name, (start, end))
        k = nxt
    return out


def sha256_file(path: Path) -> str:
    """Impronta SHA-256 di un file, letto a blocchi di 1 MB."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_BLOCK):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_path(root: Path) -> Path:
    return team_memory(root) / "contesto" / "manifest.json"


def _empty_manifest() -> dict:
    return {"schema_version": 1, "sources": []}


def _read_manifest(path: Path) -> dict:
    if not path.exists():
        return _empty_manifest()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AvtError("STATE_CORRUPT", f"Manifest delle fonti illeggibile: {path} ({exc})")
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list) or not all(
            isinstance(e, dict) for e in data["sources"]):
        raise AvtError("STATE_CORRUPT", f"Manifest delle fonti non valido: {path}")
    return data


def _write_manifest(path: Path, data: dict) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def load_manifest(root: Path) -> dict:
    """`contesto/manifest.json` (vuoto se non esiste ancora)."""
    return _read_manifest(manifest_path(root))


def save_manifest(root: Path, data: dict) -> None:
    """Scrive il manifest sotto lock."""
    path = manifest_path(root)
    with file_lock(path):
        _write_manifest(path, data)


@contextlib.contextmanager
def manifest_transaction(root: Path):
    """Lettura e riscrittura del manifest sotto un solo lock (si scrive solo se non ci sono errori)."""
    path = manifest_path(root)
    with file_lock(path):
        data = _read_manifest(path)
        yield data
        _write_manifest(path, data)


def source_path(root: Path, src_id: str) -> Path | None:
    """Percorso di `contesto/fonti/SRC-nnnn.md` (None se l'ID non ha la forma giusta)."""
    m = ID_PATTERN.match(src_id) if isinstance(src_id, str) else None
    if not m or m.group(1) != "SRC":
        return None
    return area_path(root, "fonti") / f"{src_id}.md"


def read_source(root: Path, src_id: str) -> tuple[dict, str] | None:
    """(frontmatter, corpo) della fonte; None se non esiste."""
    path = source_path(root, src_id)
    if path is None or not path.is_file():
        return None
    return read_entry(path)


def active_sources(root: Path) -> list[tuple[str, dict, str]]:
    """(ID, frontmatter, corpo) delle fonti con `status: active`, in ordine di ID."""
    folder = area_path(root, "fonti")
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("SRC-*.md")):
        meta, body = read_entry(path)
        if meta.get("status") == "active":
            out.append((path.stem, meta, body))
    return out
