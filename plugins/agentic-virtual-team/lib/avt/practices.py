"""Catalogo delle buone pratiche e brief per linguaggio di inizio wave (K12 del piano 1C-4).

Il catalogo unisce `conoscenza/buone-pratiche/BPR-*.md` del progetto e `buone-pratiche/BPR-*.md`
della memoria generale: a parità di ID vince il progetto. Ogni voce si legge con i guardiani
(collegamenti, dimensione, alias YAML a cascata) e ne restano solo i campi usati, tagliati.
La prova delle regole Semgrep delle pratiche è in `avt.practice_rules`."""

import os
import re
import stat
from pathlib import Path

from avt import checks, config, inputs, paths, scheduler, waves
from avt.entries import read_entry
from avt.errors import AvtError
from avt.links import is_link, is_link_info
from avt.locking import atomic_write_text, file_lock
from avt.options import MAX_NODES, count_nodes
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import cap_details, clip

LANG = re.compile(r"[a-z0-9+#-]{1,30}")
BPR_FILE = re.compile(r"BPR-([0-9]{4,})\.md")  # solo cifre ASCII
SEVERITY_ORDER = {"critical": 0, "important": 1, "minor": 2}
MAX_CATALOG_FILES = 5000  # per cartella: oltre si avvisa e il resto non si legge
MAX_SCAN_BYTES = 50 * 1024 * 1024  # byte letti in tutto da una scansione (come K11)
MAX_APPLIES_TO = 50
MAX_EXAMPLE_CHARS = 2000
MAX_RULE_PATH = 500
MAX_BRIEF_PRACTICES = 100
MAX_BRIEF_LESSONS = 50
MAX_BRIEF_TASKS = 50
BRIEF_AGENT = "BestPracticeIdiomatic"


# ---------------------------------------------------------------- catalogo

def _project_folder(root: Path) -> Path:
    return paths.area_path(root, "conoscenza") / "buone-pratiche"


def _general_folder(root: Path) -> Path:
    return paths.area_path(root, "buone-pratiche", general=True)


def _has_link(root: Path, path: Path) -> bool:
    """Un collegamento in un qualsiasi tratto tra `root` (esclusa) e `path`."""
    cur = root
    for part in path.relative_to(root).parts:
        cur = cur / part
        if is_link(cur):
            return True
    return False


def _strings(value, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str):
            out.append(clip(item.strip().lower(), 100))
            if len(out) >= limit:
                break
    return out


def _text(value, limit: int = 200) -> str | None:
    return clip(value, limit) if isinstance(value, str) else None


def _entry_files(folder: Path) -> tuple[list[tuple[int, str]], bool]:
    """(numero, nome) dei file `BPR-n.md` della cartella, al massimo `MAX_CATALOG_FILES`;
    il secondo valore dice se ce n'erano altri."""
    found: list[tuple[int, str]] = []
    with os.scandir(folder) as it:
        for item in it:
            m = BPR_FILE.fullmatch(item.name)
            if not m:
                continue
            if len(found) >= MAX_CATALOG_FILES:
                return sorted(found), True
            found.append((int(m.group(1)), item.name))
    return sorted(found), False


class _Budget:
    """Byte ancora leggibili in una scansione (`MAX_SCAN_BYTES`, letto alla creazione)."""

    def __init__(self):
        self.left = MAX_SCAN_BYTES
        self.exhausted = False

    def take(self, path: Path) -> bool:
        """Scala la dimensione del file; `False` (e niente lettura) se il budget non basta.
        Un file che qui non si legge passa: lo rifiuta poi `_guarded_entry`."""
        try:
            size = os.lstat(path).st_size
        except OSError:
            return True
        if size > self.left:
            self.exhausted = True
            return False
        self.left -= size
        return True


def _guarded_entry(path: Path) -> tuple[dict, str]:
    """(frontmatter, corpo) di una voce del catalogo con i guardiani; i problemi sono
    `AvtError`."""
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise AvtError("PRACTICE_UNREADABLE", f"illeggibile ({exc.strerror})") from None
    if is_link_info(info):
        raise AvtError("PRACTICE_UNREADABLE", "è un collegamento: non si segue")
    if not stat.S_ISREG(info.st_mode):  # una FIFO bloccherebbe la lettura
        raise AvtError("PRACTICE_UNREADABLE", "non è un file regolare: non si legge")
    if info.st_size > MAX_INPUT_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"supera {MAX_INPUT_BYTES} byte: non viene letta")
    try:
        meta, body = read_entry(path)
    except AvtError as exc:
        raise AvtError("PRACTICE_UNREADABLE", clip(exc.message)) from None
    if count_nodes(meta, MAX_NODES) > MAX_NODES:
        raise AvtError("PRACTICE_UNREADABLE",
                       f"il frontmatter supera {MAX_NODES} nodi (alias a cascata?)")
    return meta, body


def _read_practice(path: Path) -> dict:
    """Una voce del catalogo con i guardiani; i problemi sono `AvtError`."""
    meta, _ = _guarded_entry(path)
    if meta.get("type") != "practice":
        raise AvtError("PRACTICE_INVALID", "il campo 'type' deve essere 'practice'")
    if meta.get("id") != path.stem:
        raise AvtError("PRACTICE_INVALID", f"l'id nel frontmatter non è {path.stem}")
    return {
        "id": path.stem,
        "path": str(path),
        "title": _text(meta.get("title")) or "",
        "applies_to": _strings(meta.get("applies_to"), MAX_APPLIES_TO),
        "severity": _text(meta.get("severity"), 30),
        "rationale": _text(meta.get("rationale")),
        "example_good": _text(meta.get("example_good"), MAX_EXAMPLE_CHARS),
        "example_bad": _text(meta.get("example_bad"), MAX_EXAMPLE_CHARS),
        "check": _text(meta.get("check"), 30),
        # oltre MAX_RULE_PATH il testo tagliato resta più lungo del tetto: `rule_path` lo rifiuta
        "rule_file": _text(meta.get("rule_file"), MAX_RULE_PATH + 1),
        "rule_tested": meta.get("rule_tested") is True,
        "source": _text(meta.get("source")),
    }


def _scan(folder: Path, seen: dict[str, dict], details: list[Detail],
          budget: _Budget) -> bool:
    """Legge le voci di `folder` in `seen`; `False` se la cartella stessa è illeggibile."""
    try:
        files, more = _entry_files(folder)
    except OSError as exc:
        details.append(Detail("PRACTICE_UNREADABLE", "warning",
                              f"Catalogo illeggibile ({exc.strerror})", clip(str(folder))))
        return False
    if more:
        details.append(Detail("CATALOG_TRUNCATED", "warning",
                              f"Più di {MAX_CATALOG_FILES} voci in {clip(str(folder))}: "
                              f"lette solo le prime {MAX_CATALOG_FILES}", clip(str(folder))))
    for _, name in files:
        stem = name[:-3]
        if stem in seen:  # già dal progetto
            continue
        if budget.exhausted or not budget.take(folder / name):
            details.append(Detail("CATALOG_TRUNCATED", "warning",
                                  f"Letti già {MAX_SCAN_BYTES} byte di catalogo: le voci da "
                                  f"{name} in poi ({clip(str(folder))}) non si leggono", name))
            break
        try:
            seen[stem] = _read_practice(folder / name)
        except AvtError as exc:
            details.append(Detail(exc.code, "warning",
                                  f"Pratica saltata ({clip(str(folder))}): {exc.message}", name))
    return True


def catalog(root: Path) -> tuple[list[dict], list[Detail]]:
    """Le pratiche del catalogo in ordine di ID (K12); nessuna cartella, o nessuna utilizzabile
    → `CATALOG_MISSING`."""
    items, details, state = catalog_report(root)
    if state == "missing":
        raise AvtError("CATALOG_MISSING",
                       "Catalogo delle buone pratiche assente: nessuna cartella "
                       "conoscenza/buone-pratiche nel progetto né buone-pratiche nella "
                       "memoria generale", status="fail")
    if state == "refused":
        refused = "; ".join(f"{d.where}: {d.message}" for d in details[:2])
        raise AvtError("CATALOG_MISSING",
                       f"Catalogo delle buone pratiche non utilizzabile: ogni cartella è stata "
                       f"rifiutata ({clip(refused, 400)})", status="fail")
    return items, details


def catalog_report(root: Path) -> tuple[list[dict], list[Detail], str]:
    """Come `catalog`, senza eccezioni per il catalogo assente o rifiutato: (pratiche,
    dettagli, stato) con stato `ok`, `missing` (nessuna cartella) o `refused` (cartelle
    presenti ma nessuna utilizzabile; i dettagli dicono perché)."""
    root = Path(root)
    details: list[Detail] = []
    folders = []
    project = _project_folder(root)
    if project.is_dir() or is_link(project):
        if _has_link(root, project):
            details.append(Detail("PRACTICE_UNREADABLE", "warning",
                                  "Catalogo di progetto saltato: il percorso passa da un "
                                  "collegamento", clip(str(project))))
        else:
            folders.append(project)
    general = _general_folder(root)
    if general.is_dir() or is_link(general):
        if is_link(general):
            details.append(Detail("PRACTICE_UNREADABLE", "warning",
                                  "Catalogo generale saltato: è un collegamento",
                                  clip(str(general))))
        else:
            folders.append(general)
    if not folders and not details:
        return [], [], "missing"
    seen: dict[str, dict] = {}
    budget = _Budget()
    usable = sum(_scan(folder, seen, details, budget) for folder in folders)
    if not usable:
        return [], cap_details(details), "refused"
    items = sorted(seen.values(), key=lambda p: int(p["id"][4:]))
    return items, cap_details(details), "ok"


# ---------------------------------------------------------------- brief

def check_wave(value: str) -> str:
    if not isinstance(value, str) or not waves.WAVE_ID.fullmatch(value):
        raise AvtError("ARGS_INVALID", f"Wave non valida (attesa Wnn): {clip(value)!r}")
    return value


def check_lang(value: str) -> str:
    if not isinstance(value, str) or not LANG.fullmatch(value):
        raise AvtError("ARGS_INVALID",
                       f"Linguaggio non valido (atteso [a-z0-9+#-], 1-30 caratteri): "
                       f"{clip(value)!r}")
    return value


def _frameworks(root: Path) -> set[str]:
    if not (paths.area_path(root, "config") / "project.yaml").is_file():
        return set()
    stack = config.load_project(root).get("stack")
    return set(_strings(stack.get("frameworks") if isinstance(stack, dict) else None, 100))


def _one_line(value) -> str:
    return clip(" ".join(value.split())) if isinstance(value, str) else ""


def _code_block(text: str | None, lang: str) -> list[str]:
    if not text:
        return ["_(nessun esempio nel catalogo)_"]
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return [f"{fence}{lang}", text.rstrip("\n"), fence]


_LESSON_FILE = re.compile(r"G?LES-([0-9]{4,})\.md")


def _lesson_folders(root: Path) -> tuple[list[Path], list[Detail]]:
    """Cartelle delle lezioni (progetto, poi generale) da leggere; le rifiutate sono avvisi."""
    folders, details = [], []
    project = paths.area_path(root, "lezioni")
    if project.is_dir() or is_link(project):
        if _has_link(root, project):
            details.append(Detail("LESSONS_UNREADABLE", "warning",
                                  "Lezioni di progetto saltate: il percorso passa da un "
                                  "collegamento", clip(str(project))))
        else:
            folders.append(project)
    general = paths.area_path(root, "lezioni", general=True)
    if is_link(general):
        details.append(Detail("LESSONS_UNREADABLE", "warning",
                              "Lezioni generali saltate: la cartella è un collegamento",
                              clip(str(general))))
    elif general.is_dir():
        folders.append(general)
    return folders, details


def _lesson_names(folder: Path) -> tuple[list[str], bool]:
    """Nomi `LES-n.md` / `GLES-n.md` in ordine di numero, al massimo `MAX_CATALOG_FILES`."""
    found: list[tuple[int, str]] = []
    more = False
    with os.scandir(folder) as it:
        for item in it:
            m = _LESSON_FILE.fullmatch(item.name)
            if not m:
                continue
            if len(found) >= MAX_CATALOG_FILES:
                more = True
                break
            found.append((int(m.group(1)), item.name))
    return [name for _, name in sorted(found)], more


def _linked_lessons(root: Path, lang: str) -> tuple[list[dict], list[Detail]]:
    """Lezioni attive (progetto, poi generali) con `lang` tra le tecnologie (`tags`), lette
    con gli stessi guardiani del catalogo; ci si ferma a `MAX_BRIEF_LESSONS`."""
    folders, details = _lesson_folders(root)
    linked: list[dict] = []
    budget = _Budget()
    for folder in folders:
        try:
            names, more = _lesson_names(folder)
        except OSError as exc:
            details.append(Detail("LESSONS_UNREADABLE", "warning",
                                  f"Cartella delle lezioni illeggibile ({exc.strerror})",
                                  clip(str(folder))))
            continue
        if more:
            details.append(Detail("LESSONS_UNREADABLE", "warning",
                                  f"Più di {MAX_CATALOG_FILES} lezioni in {clip(str(folder))}: "
                                  f"lette solo le prime", clip(str(folder))))
        for name in names:
            if len(linked) >= MAX_BRIEF_LESSONS:
                return linked, details
            if budget.exhausted or not budget.take(folder / name):
                details.append(Detail("LESSONS_UNREADABLE", "warning",
                                      f"Letti già {MAX_SCAN_BYTES} byte di lezioni: le altre "
                                      f"non si leggono", name))
                return linked, details
            try:
                meta, _ = _guarded_entry(folder / name)
            except AvtError as exc:
                details.append(Detail("LESSONS_UNREADABLE", "warning",
                                      f"Lezione saltata ({clip(str(folder))}): {exc.message}",
                                      name))
                continue
            tags = meta.get("tags")
            if (meta.get("type") == "lesson" and meta.get("status") == "active"
                    and isinstance(tags, list) and lang in tags):
                linked.append({"id": _text(meta.get("id"), 30) or name[:-3],
                               "rule": _text(meta.get("rule"))})
    return linked, details


def _wave_tasks(wave: waves.Wave, lang: str) -> list[str]:
    return [t.id for t in wave.tasks.values()
            if any(checks.language_of(f) == lang for f in t.files)]


def _render(wave_id: str, lang: str, frameworks: set[str], selected: list[dict],
            total: int, linked: list[dict], tasks: list[str]) -> str:
    out = [f"# Buone pratiche {lang} — wave {wave_id}", ""]
    scope = f"linguaggio {lang}"
    if frameworks:
        scope += f", framework {', '.join(sorted(frameworks))}"
    out.append(f"Pratiche del catalogo pertinenti: {total} ({scope}).")
    if tasks:
        shown = ", ".join(tasks[:MAX_BRIEF_TASKS])
        more = f" e altri {len(tasks) - MAX_BRIEF_TASKS}" if len(tasks) > MAX_BRIEF_TASKS else ""
        out.append(f"Task della wave con file {lang}: {shown}{more}.")
    out += ["", "## Pratiche", ""]
    if not selected:
        out += [f"Nessuna pratica del catalogo per {lang}.", ""]
    for p in selected:
        out.append(f"### {p['id']} — {_one_line(p['title'])}")
        out.append(f"Gravità: {_one_line(p['severity']) or '-'} · "
                   f"Verifica: {_one_line(p['check']) or '-'}")
        if p["check"] == "mechanical" and p["rule_file"]:
            out.append(f"Regola: {_one_line(p['rule_file'])}")
        out += [f"Motivo: {_one_line(p['rationale']) or '-'}", "", "Giusto:"]
        out += _code_block(p["example_good"], lang)
        out += ["", "Sbagliato:"]
        out += _code_block(p["example_bad"], lang)
        out.append("")
    if total > len(selected):
        out += [f"Altre {total - len(selected)} pratiche omesse (tetto "
                f"{MAX_BRIEF_PRACTICES}).", ""]
    out += ["## Lezioni collegate", ""]
    if not linked:
        out.append("- nessuna")
    for m in linked[:MAX_BRIEF_LESSONS]:
        out.append(f"- {_one_line(m.get('id')) or '?'}: {_one_line(m.get('rule')) or '-'}")
    return "\n".join(out).rstrip("\n") + "\n"


def brief(root: Path, wave: str, lang: str) -> tuple[Path, list[Detail]]:
    """Scrive `stato/wave/<W>-buone-pratiche-<L>.md` (K12) e ne restituisce il percorso."""
    out, _, details = write_brief(root, wave, lang)
    return out, details


def write_brief(root: Path, wave: str, lang: str) -> tuple[Path, list[str], list[Detail]]:
    """Come `brief`, con in più gli ID delle pratiche scritte, presi dalla selezione (mai dal
    testo scritto, che contiene gli esempi del catalogo)."""
    root = Path(root)
    check_wave(wave)
    check_lang(lang)
    parsed = waves.parse_wave(waves.find_wave(root, wave))
    practices, details = catalog(root)
    frameworks = _frameworks(root)
    keys = {lang} | frameworks
    chosen = [p for p in practices if keys.intersection(p["applies_to"])]
    chosen.sort(key=lambda p: (SEVERITY_ORDER.get(p["severity"], len(SEVERITY_ORDER)),
                               int(p["id"][4:])))
    if not chosen:
        details.append(Detail("NO_PRACTICES_FOR_LANG", "warning",
                              f"Nessuna pratica del catalogo per {lang}: il brief contiene "
                              f"solo le lezioni"))
    elif len(chosen) > MAX_BRIEF_PRACTICES:
        details.append(Detail("PRACTICES_TRUNCATED", "warning",
                              f"{len(chosen)} pratiche pertinenti: nel brief solo le prime "
                              f"{MAX_BRIEF_PRACTICES}"))
    linked, lesson_warnings = _linked_lessons(root, lang)
    details += lesson_warnings
    selected = chosen[:MAX_BRIEF_PRACTICES]
    text = _render(wave, lang, frameworks, selected, len(chosen), linked,
                   _wave_tasks(parsed, lang))
    target = paths.area_path(root, "wave") / f"{wave}-buone-pratiche-{lang}.md"
    if _has_link(root, target):
        raise AvtError("OUTPUT_INVALID",
                       "Il percorso del brief passa da un collegamento: nulla scritto")
    target.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(target):
        atomic_write_text(target, text)
    return target, [p["id"] for p in selected], cap_details(details)


# ---------------------------------------------------------------- lunghezza

def input_path(root: Path, arg: str) -> Path:
    """Un file dentro la radice, senza collegamenti e al massimo `MAX_INPUT_BYTES`."""
    _, candidate = inputs.resolve(root, arg, kind="file", label="File",
                                  missing_code="INPUT_NOT_FOUND")
    if candidate.stat().st_size > MAX_INPUT_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"{clip(arg)} supera {MAX_INPUT_BYTES} byte: "
                       f"non viene letto", status="fail")
    return candidate


def count_lines(path: Path) -> int:
    """Righe non vuote del file, lette una alla volta."""
    path = Path(path)
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"{path.name} supera {MAX_INPUT_BYTES} byte: "
                       f"non viene letto", status="fail")
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return sum(1 for line in f if line.strip())
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"{path.name} illeggibile ({exc.strerror})",
                       status="fail") from None


def brief_size(path: Path, max_lines: int) -> list[Detail]:
    """`BRIEF_TOO_LONG` se le righe non vuote superano `max_lines`."""
    return size_details(count_lines(path), max_lines, Path(path).name)


def size_details(lines: int, max_lines: int, where: str) -> list[Detail]:
    """`BRIEF_TOO_LONG` per `lines` righe non vuote già contate."""
    if lines > max_lines:
        return [Detail("BRIEF_TOO_LONG", "error",
                       f"Il brief ha {lines} righe non vuote: il massimo è {max_lines}",
                       clip(where))]
    return []


def max_lines(root: Path) -> int:
    """`practice_brief.max_lines` dei parametri calibrati, intero >= 1."""
    value = config.load_parameters(root, scheduler.profile(root)).get("practice_brief.max_lines")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise AvtError("PARAMETER_INVALID",
                       f"practice_brief.max_lines deve essere un intero >= 1, non {clip(value)}")
    return value
