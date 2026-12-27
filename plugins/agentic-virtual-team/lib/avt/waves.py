"""File di wave (`docs/waves/wave-*.md`): lettura di task, file e interfacce, sezione 5 del file 00."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from avt.entries import read_entry
from avt.errors import AvtError
from avt.text import clip

WAVE_ID = re.compile(r"^W\d{2,}$", re.ASCII)
TASK_TITLE = re.compile(r"^###\s+(W[0-9]{2,}-T[0-9]{2,})\s*[:\-–—]\s*(.+?)\s*$")
_SECTION_TITLE = re.compile(r"^##(?!#)\s+(.+?)\s*$")
_ANY_HEADING = re.compile(r"^#{2,3}(?!#)\s")
# `\d` di proposito (T8): un ID con cifre non ASCII si deve vedere, per rifiutarlo
_TASK_ID_HEADING = re.compile(r"^###(?!#)\s.*\bW\d{2,}-T\d{2,}\b")
_FIELD_LINE = re.compile(r"^(\s*)[-*]\s+\*\*(.+?):\*\*\s*(.*)$")
_BULLET = re.compile(r"^(\s*)[-*]\s+(.*)$")
_IFACE_ITEM = re.compile(r"^(Usa|Produce):\s*(.*)$")
_FILE_TOKEN = re.compile(r"`([^`]+)`|\b(crea|modifica|test)\b", re.IGNORECASE)
# `\d` di proposito (T8): un requisito con cifre non ASCII resta citato, e nessun test lo copre
_REQ_ID = re.compile(r"\b(?:REQ|NFR)-\d{4}\b")
_REQUIRED_FIELDS = ("Agente", "File", "Interfacce", "Requisiti")
_RECEIVES = "Riceve dalle wave precedenti"
_NO_INTERFACE = ("nessuna", "nessuno", "-")
_KEYWORD_GROUP = {"crea": "creates", "modifica": "modifies", "test": "tests"}


@dataclass
class Task:
    id: str
    title: str
    agent: str | None = None
    creates: list[str] = field(default_factory=list)
    modifies: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    uses: list[str] = field(default_factory=list)
    produces: list[str] = field(default_factory=list)
    requirements: list[str] = field(default_factory=list)
    text: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def files(self) -> list[str]:
        """crea + modifica + test, senza duplicati, nell'ordine."""
        return list(dict.fromkeys(self.creates + self.modifies + self.tests))


@dataclass
class Wave:
    path: Path
    meta: dict
    id: str
    sections: dict[str, str] = field(default_factory=dict)
    receives: list[str] = field(default_factory=list)
    tasks: dict[str, Task] = field(default_factory=dict)


def _invalid(message: str) -> AvtError:
    return AvtError("WAVE_INVALID", message, status="fail")


def _read(path: Path) -> tuple[dict, str]:
    try:
        return read_entry(path)
    except AvtError as exc:
        raise _invalid(f"{path}: {exc.message}") from None


def _split_top_level(text: str) -> list[str]:
    """Divide sulle virgole fuori da parentesi, quadre e backtick."""
    items, depth, in_code, start = [], 0, False, 0
    for i, ch in enumerate(text):
        if ch == "`":
            in_code = not in_code
        elif in_code:
            continue
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            items.append(text[start:i])
            start = i + 1
    items.append(text[start:])
    return [s.strip() for s in items if s.strip()]


def _parse_files(value: str, task: Task) -> None:
    group = None
    for m in _FILE_TOKEN.finditer(value):
        if m.group(2):
            group = _KEYWORD_GROUP[m.group(2).lower()]
        elif group:
            getattr(task, group).append(m.group(1))


def _parse_task(task_id: str, title: str, lines: list[str]) -> Task:
    task = Task(id=task_id, title=title, text="\n".join(lines).rstrip())
    seen: set[str] = set()
    file_without_paths = False
    iface_indent = None  # indentazione del punto elenco "Interfacce:" quando è aperto
    kind = None  # "uses" | "produces" della voce "Usa:"/"Produce:" corrente
    kind_indent = 0
    for line in lines[1:]:
        if not line.strip():
            continue
        bullet = _BULLET.match(line)
        if iface_indent is not None:
            if bullet and len(bullet.group(1)) > iface_indent:
                indent, content = len(bullet.group(1)), bullet.group(2).strip()
                item = _IFACE_ITEM.match(content)
                if item:
                    kind = "uses" if item.group(1) == "Usa" else "produces"
                    kind_indent = indent
                    getattr(task, kind).extend(v for v in _split_top_level(item.group(2))
                                               if v.strip("`. ").casefold() not in _NO_INTERFACE)
                elif kind and indent > kind_indent:
                    getattr(task, kind).append(content)
                continue
            iface_indent = None
        fm = _FIELD_LINE.match(line)
        if not fm:
            continue
        name, value = fm.group(2), fm.group(3)
        seen.add(name)
        if name == "Agente":
            task.agent = value.split("·")[0].strip() or None
        elif name == "File":
            before = len(task.files)
            _parse_files(value, task)
            if len(task.files) == before:
                file_without_paths = True
        elif name == "Requisiti":
            task.requirements = _REQ_ID.findall(value)
        elif name == "Interfacce":
            iface_indent, kind = len(fm.group(1)), None
    task.problems = [f"campo {f} mancante" for f in _REQUIRED_FIELDS if f not in seen]
    if file_without_paths:
        task.problems.append("campo File senza percorsi")
    return task


def parse_wave(path: Path) -> Wave:
    """Legge un file di wave. Lancia WAVE_INVALID (fail) se non è una wave valida."""
    path = Path(path)
    meta, body = _read(path)
    if meta.get("type") != "wave":
        raise _invalid(f"{path}: il campo 'type' deve essere 'wave'")
    wave_id = meta.get("id")
    if not isinstance(wave_id, str) or not WAVE_ID.match(wave_id):
        raise _invalid(f"{path}: il campo 'id' deve avere la forma Wnn")
    requirements = meta.get("requirements")
    if requirements is not None and not isinstance(requirements, list):
        raise _invalid(f"{path}: il campo 'requirements' deve essere un elenco, "
                       f"non {type(requirements).__name__}")
    wave = Wave(path=path, meta=meta, id=wave_id)

    section: str | None = None
    section_lines: list[str] = []
    task: tuple[str, str] | None = None
    task_lines: list[str] = []

    def close_section() -> None:
        if section is not None:
            wave.sections[section] = "\n".join(section_lines).strip()

    def close_task() -> None:
        if task is None:
            return
        parsed = _parse_task(task[0], task[1], task_lines)
        if task[0] in wave.tasks:
            wave.tasks[task[0]].problems.append(f"task {task[0]} duplicato")
        else:
            wave.tasks[task[0]] = parsed

    for line in body.splitlines():
        title = TASK_TITLE.match(line)
        if title is None and _TASK_ID_HEADING.match(line):
            raise _invalid(f"{path}: titolo di task non valido {clip(line.strip())!r}: "
                           f"atteso '### Wnn-Tnn — Titolo' (separatore : - – —)")
        sec = _SECTION_TITLE.match(line)
        if title or sec:
            close_section()
            close_task()
            section = sec.group(1) if sec else None
            section_lines = []
            task = (title.group(1), title.group(2)) if title else None
            task_lines = [line] if title else []
        elif task is not None:
            if _ANY_HEADING.match(line):  # altro `###`: il task finisce, il testo non è di nessuna sezione
                close_task()
                task, task_lines = None, []
            else:
                task_lines.append(line)
        elif section is not None:
            section_lines.append(line)
    close_section()
    close_task()

    wave.receives = [
        m.group(2).strip()
        for m in map(_BULLET.match, wave.sections.get(_RECEIVES, "").splitlines())
        if m
    ]
    return wave


def porting_agents(wave: Wave) -> list[str]:
    """Gli agenti di porting dei task, comunque sia scritto il campo (`` `CodePorting` ``, `CodePorting (opus)`)."""
    text = " ".join(t.agent or "" for t in wave.tasks.values()).casefold()
    return [name for name in ("CodePorting", "PlatformPorting", "DatabasePorting") if name.casefold() in text]


def port_problem(wave: Wave, port: bool) -> str | None:
    """Nel flusso `port` ogni wave dichiara in `port_modules` i moduli che porta, con i nomi di
    `porting.modules`: senza, nessun gate saprebbe quali confronti pretendere."""
    raw = wave.meta.get("port_modules")
    if raw is None:
        return ("manca port_modules: elenca i moduli che la wave porta, con i nomi di porting.modules, "
                "oppure scrivi [] se non ne porta") if port else None
    if not isinstance(raw, list) or not all(isinstance(m, str) and m.strip() for m in raw):
        return "port_modules deve essere un elenco di nomi di modulo"
    if not raw and "CodePorting" in porting_agents(wave):
        return ("port_modules è vuoto ma un task è di CodePorting: elenca il modulo che porta. Se il task scrive solo "
                "test o impalcature, assegnalo allo sviluppatore dell'area")
    return None


def find_wave(root: Path, wave_id: str) -> Path:
    """Il file `docs/waves/wave-*.md` con `id` uguale a `wave_id`."""
    found = []
    unreadable = []
    for path in sorted((Path(root) / "docs" / "waves").glob("wave-*.md")):
        try:
            meta, _ = read_entry(path)
        except AvtError:
            unreadable.append(path.name)
            continue
        if meta.get("type") == "wave" and meta.get("id") == wave_id:
            found.append(path)
    if not found and unreadable:
        raise _invalid(f"Wave {wave_id} non trovata e file illeggibili: {', '.join(unreadable)}")
    if not found:
        raise AvtError("WAVE_NOT_FOUND", f"Nessun file di wave per {wave_id}", status="fail")
    if len(found) > 1:
        names = ", ".join(p.name for p in found)
        raise _invalid(f"Più file dichiarano la wave {wave_id}: {names}")
    return found[0]


def parse_index(root: Path, folder: Path | None = None) -> dict:
    """Frontmatter di `00-indice.md` in `folder` (predefinita `docs/waves` sotto la radice);
    `{}` se il file non c'è."""
    path = (Path(folder) if folder is not None else Path(root) / "docs" / "waves") / "00-indice.md"
    if not path.is_file():
        return {}
    meta, _ = _read(path)
    return meta
