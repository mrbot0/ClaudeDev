"""Catalogo delle buone pratiche e brief per linguaggio di inizio wave (K12 del piano 1C-4).

Il catalogo unisce `conoscenza/buone-pratiche/BPR-*.md` del progetto e `buone-pratiche/BPR-*.md`
della memoria generale: a parità di ID vince il progetto. Ogni voce si legge con i guardiani
(collegamenti, dimensione, alias YAML a cascata) e ne restano solo i campi usati, tagliati."""

import json
import os
import re
import stat
import tempfile
from pathlib import Path

from avt import checks, config, lessons, paths, scheduler, tools, waves
from avt.entries import EntryTooLarge, read_entry, render_entry
from avt.errors import AvtError
from avt.links import is_link, is_link_info
from avt.locking import atomic_write_text, file_lock
from avt.options import MAX_NODES, count_nodes
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import cap_details, clip

LANG = re.compile(r"[a-z0-9+#-]{1,30}")
BPR_FILE = re.compile(r"BPR-(\d{4,})\.md")
SEVERITY_ORDER = {"critical": 0, "important": 1, "minor": 2}
MAX_CATALOG_FILES = 5000  # per cartella: oltre si avvisa e il resto non si legge
MAX_APPLIES_TO = 50
MAX_EXAMPLE_CHARS = 2000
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


def _guarded_entry(path: Path) -> tuple[dict, str]:
    """(frontmatter, corpo) di una voce del catalogo con i guardiani; i problemi sono
    `AvtError`."""
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise AvtError("PRACTICE_UNREADABLE", f"illeggibile ({exc.strerror})") from None
    if is_link_info(info):
        raise AvtError("PRACTICE_UNREADABLE", "è un collegamento: non si segue")
    if info.st_size > MAX_INPUT_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"supera {MAX_INPUT_BYTES} byte: non viene letta")
    try:
        meta, body = read_entry(path)
    except (UnicodeError, RecursionError):
        raise AvtError("PRACTICE_UNREADABLE", "testo o frontmatter illeggibile") from None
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
        "rule_file": _text(meta.get("rule_file")),
        "rule_tested": meta.get("rule_tested") is True,
        "source": _text(meta.get("source")),
    }


def _scan(folder: Path, seen: dict[str, dict], details: list[Detail]) -> None:
    try:
        files, more = _entry_files(folder)
    except OSError as exc:
        details.append(Detail("PRACTICE_UNREADABLE", "warning",
                              f"Catalogo illeggibile ({exc.strerror})", clip(str(folder))))
        return
    if more:
        details.append(Detail("CATALOG_TRUNCATED", "warning",
                              f"Più di {MAX_CATALOG_FILES} voci in {clip(str(folder))}: "
                              f"lette solo le prime {MAX_CATALOG_FILES}", clip(str(folder))))
    for _, name in files:
        stem = name[:-3]
        if stem in seen:  # già dal progetto
            continue
        try:
            seen[stem] = _read_practice(folder / name)
        except AvtError as exc:
            details.append(Detail(exc.code, "warning",
                                  f"Pratica saltata ({clip(str(folder))}): {exc.message}", name))


def catalog(root: Path) -> tuple[list[dict], list[Detail]]:
    """Le pratiche del catalogo in ordine di ID (K12); nessuna cartella → `CATALOG_MISSING`."""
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
        raise AvtError("CATALOG_MISSING",
                       "Catalogo delle buone pratiche assente: nessuna cartella "
                       "conoscenza/buone-pratiche nel progetto né buone-pratiche nella "
                       "memoria generale", status="fail")
    seen: dict[str, dict] = {}
    for folder in folders:
        _scan(folder, seen, details)
    items = sorted(seen.values(), key=lambda p: int(p["id"][4:]))
    return items, cap_details(details)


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


def _linked_lessons(root: Path, lang: str) -> tuple[list[dict], list[Detail]]:
    """Lezioni attive con `lang` tra le tecnologie (`tags`), via `lessons.query`."""
    try:
        found, warnings = lessons.query(root, BRIEF_AGENT, {lang})
    except (TypeError, RecursionError):
        return [], [Detail("LESSONS_UNREADABLE", "warning",
                           "Lezioni non lette: una voce ha campi di tipo non valido")]
    linked = [m for m in found
              if isinstance(m.get("tags"), list) and lang in m["tags"]]
    linked.sort(key=lambda m: str(m.get("id")))
    return linked, warnings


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


_BRIEF_ID = re.compile(r"^### (BPR-\d{4,}) — ", re.MULTILINE)


def brief_ids(text: str) -> list[str]:
    """Gli ID delle pratiche di un brief scritto da `brief`, nell'ordine del brief."""
    return _BRIEF_ID.findall(text)


def brief(root: Path, wave: str, lang: str) -> tuple[Path, list[Detail]]:
    """Scrive `stato/wave/<W>-buone-pratiche-<L>.md` (K12) e ne restituisce il percorso."""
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
    text = _render(wave, lang, frameworks, chosen[:MAX_BRIEF_PRACTICES], len(chosen), linked,
                   _wave_tasks(parsed, lang))
    target = paths.area_path(root, "wave") / f"{wave}-buone-pratiche-{lang}.md"
    if _has_link(root, target):
        raise AvtError("OUTPUT_INVALID",
                       "Il percorso del brief passa da un collegamento: nulla scritto")
    target.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(target):
        atomic_write_text(target, text)
    return target, cap_details(details)


# ---------------------------------------------------------------- lunghezza

def input_path(root: Path, arg: str) -> Path:
    """Un file dentro la radice, senza collegamenti e al massimo `MAX_INPUT_BYTES`."""
    root = Path(os.path.normpath(Path(root)))
    path = Path(arg)
    candidate = Path(os.path.normpath(path if path.is_absolute() else root / path))
    if not candidate.is_relative_to(root):
        raise AvtError("INPUT_OUTSIDE_ROOT",
                       f"Il file deve stare dentro la radice del progetto: {clip(arg)}",
                       status="fail")
    if _has_link(root, candidate):
        raise AvtError("INPUT_UNREADABLE", f"Il file non può essere un collegamento: {clip(arg)}",
                       status="fail")
    if not candidate.is_file():
        raise AvtError("INPUT_NOT_FOUND", f"File non trovato: {clip(arg)}", status="fail")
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
    lines = count_lines(path)
    if lines > max_lines:
        return [Detail("BRIEF_TOO_LONG", "error",
                       f"Il brief ha {lines} righe non vuote: il massimo è {max_lines}",
                       clip(Path(path).name))]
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


# ---------------------------------------------------------------- prova della regola

BPR_ID = re.compile(r"BPR-\d{4,}")
RULE_TIMEOUT_S = 120.0
MAX_RULE_PATH = 500
# estensione dei file d'esempio per il primo linguaggio noto di `applies_to`
RULE_EXTENSIONS = {
    "python": ".py", "typescript": ".ts", "javascript": ".js", "go": ".go", "rust": ".rs",
    "java": ".java", "kotlin": ".kt", "c#": ".cs", "csharp": ".cs", "c": ".c", "c++": ".cpp",
    "cpp": ".cpp", "ruby": ".rb", "php": ".php", "swift": ".swift", "scala": ".scala",
    "bash": ".sh", "shell": ".sh", "terraform": ".tf", "hcl": ".tf", "yaml": ".yaml",
    "json": ".json", "solidity": ".sol", "lua": ".lua", "elixir": ".ex", "ocaml": ".ml",
}
# niente rete: metriche e controllo della versione spenti anche dall'ambiente
SEMGREP_ENV = {"SEMGREP_SEND_METRICS": "off", "SEMGREP_ENABLE_VERSION_CHECK": "0"}


def check_bpr(value: str) -> str:
    if not isinstance(value, str) or not BPR_ID.fullmatch(value):
        raise AvtError("ARGS_INVALID",
                       f"Pratica non valida (attesa BPR-nnnn): {clip(value)!r}")
    return value


def _not_applicable(message: str) -> AvtError:
    return AvtError("RULE_NOT_APPLICABLE", message, status="fail")


def _rule_invalid(message: str) -> AvtError:
    return AvtError("RULE_FILE_INVALID", message, status="fail")


def _too_large(what: str) -> AvtError:
    return AvtError("INPUT_TOO_LARGE", f"{what} supera {MAX_INPUT_BYTES} byte: non viene letto",
                    status="fail")


def _rule_path(folder: Path, raw) -> Path:
    """`rule_file` dentro la cartella del catalogo della pratica, file regolare, nessun
    collegamento lungo il percorso, al massimo `MAX_INPUT_BYTES`."""
    if not isinstance(raw, str) or len(raw) > MAX_RULE_PATH or "\x00" in raw:
        raise _rule_invalid("rule_file deve essere un percorso di testo (al massimo "
                            f"{MAX_RULE_PATH} caratteri)")
    folder = Path(os.path.normpath(folder))
    given = Path(raw.strip())
    candidate = Path(os.path.normpath(given if given.is_absolute() else folder / given))
    if candidate == folder or not candidate.is_relative_to(folder):
        raise _rule_invalid(f"rule_file deve stare dentro la cartella del catalogo: {clip(raw)}")
    if _has_link(folder, candidate):
        raise _rule_invalid(f"rule_file passa da un collegamento: {clip(raw)}")
    try:
        info = os.lstat(candidate)
    except OSError:
        raise _rule_invalid(f"rule_file non trovato: {clip(raw)}") from None
    if not stat.S_ISREG(info.st_mode):
        raise _rule_invalid(f"rule_file non è un file regolare: {clip(raw)}")
    if info.st_size > MAX_INPUT_BYTES:
        raise _too_large("rule_file")
    return candidate


def _read_rule(path: Path) -> bytes:
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_INPUT_BYTES + 1)
    except OSError as exc:
        raise _rule_invalid(f"rule_file illeggibile ({exc.strerror})") from None
    if len(data) > MAX_INPUT_BYTES:
        raise _too_large("rule_file")
    return data


def _extension(applies_to: list[str]) -> str:
    for item in applies_to:
        if item in RULE_EXTENSIONS:
            return RULE_EXTENSIONS[item]
    raise _not_applicable("applies_to non nomina un linguaggio noto: non si sa con quale "
                          "estensione provare gli esempi")


def _example(meta: dict, field: str) -> str:
    value = meta.get(field)
    if not isinstance(value, str) or not value.strip():
        raise _not_applicable(f"{field} assente o vuoto: la regola non si può provare")
    return value


def _semgrep_command(root: Path) -> list[str]:
    project = None
    if (paths.area_path(root, "config") / "project.yaml").is_file():
        project = config.load_project(root)
    return tools.declared_command("semgrep", project) or ["semgrep"]


def _tool_error(message: str) -> AvtError:
    return AvtError("TOOL_ERROR", clip(message), status="error")


def _match_counts(run: "tools.ToolRun", good: str, bad: str) -> tuple[int, int]:
    """Risultati di Semgrep sul file giusto e su quello sbagliato; ogni anomalia è `error`."""
    if run.timed_out:
        raise AvtError("TOOL_TIMEOUT", f"semgrep oltre {RULE_TIMEOUT_S:g} secondi",
                       status="error")
    if run.returncode is None:
        raise _tool_error(f"semgrep non avviato: {run.stderr.strip() or 'motivo ignoto'}")
    if run.returncode != 0:
        raise _tool_error(f"semgrep uscito con {run.returncode}: "
                          f"{run.stderr.strip() or run.stdout.strip() or 'nessun messaggio'}")
    if run.truncated:
        raise _tool_error("uscita di semgrep oltre il tetto: risultato non affidabile")
    try:
        data = json.loads(run.stdout)
    except (ValueError, RecursionError):
        raise _tool_error("uscita di semgrep non leggibile come JSON") from None
    results = data.get("results") if isinstance(data, dict) else None
    errors = data.get("errors", []) if isinstance(data, dict) else None
    if not isinstance(results, list) or not isinstance(errors, list):
        raise _tool_error("uscita di semgrep senza 'results' o 'errors' validi")
    serious = [e for e in errors if not (isinstance(e, dict) and e.get("level") == "warn")]
    if serious:
        first = serious[0]
        text = first.get("message") if isinstance(first, dict) else first
        raise _tool_error(f"semgrep ha segnalato {len(serious)} errori: {clip(text)}")
    counts = {good: 0, bad: 0}
    for item in results:
        where = item.get("path") if isinstance(item, dict) else None
        name = Path(where).name if isinstance(where, str) else None
        if name in counts:
            counts[name] += 1
    return counts[good], counts[bad]


def _store_tested(path: Path, bpr_id: str, rule_file: str, value: bool) -> None:
    """`rule_tested` nella voce, sotto lock e con la voce riletta (stessa pratica, stessa
    regola: altrimenti l'esito non vale e nulla si scrive)."""
    with file_lock(path):
        meta, body = _guarded_entry(path)
        if (meta.get("id") != bpr_id or meta.get("type") != "practice"
                or meta.get("rule_file") != rule_file):
            raise AvtError("PRACTICE_INVALID", f"{bpr_id} è cambiata durante la prova")
        meta["rule_tested"] = value
        try:
            text = render_entry(meta, body, MAX_INPUT_BYTES)
        except EntryTooLarge:
            text = None
        if text is None or len(text.encode("utf-8")) > MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE", f"{bpr_id} supererebbe {MAX_INPUT_BYTES} byte: "
                           f"non viene riscritta")
        atomic_write_text(path, text)


def test_rule(root: Path, bpr_id: str) -> tuple[bool | None, list[Detail]]:
    """Prova la regola Semgrep scritta dall'agente in `rule_file` (K12): 0 risultati su
    `example_good`, almeno 1 su `example_bad`. L'esito va in `rule_tested` della voce;
    `None` (e nessuna scrittura) se Semgrep manca. Guasti dello strumento -> `AvtError`
    `error` e la voce non cambia."""
    root = Path(root)
    check_bpr(bpr_id)
    practices, _ = catalog(root)
    practice = next((p for p in practices if p["id"] == bpr_id), None)
    if practice is None:
        raise AvtError("PRACTICE_NOT_FOUND", f"Pratica non trovata nel catalogo: {bpr_id}",
                       status="fail")
    path = Path(practice["path"])
    meta, _ = _guarded_entry(path)
    if meta.get("check") != "mechanical":
        raise _not_applicable(f"{bpr_id} non è una pratica meccanica (check: "
                              f"{clip(meta.get('check'), 30)}): resta di giudizio")
    raw_rule = meta.get("rule_file")
    if raw_rule is None or (isinstance(raw_rule, str) and not raw_rule.strip()):
        raise _not_applicable(f"{bpr_id} non ha rule_file: scrivi prima la regola")
    rule = _rule_path(path.parent, raw_rule)
    ext = _extension(practice["applies_to"])
    good_text, bad_text = _example(meta, "example_good"), _example(meta, "example_bad")
    rule_bytes = _read_rule(rule)
    good, bad = f"good{ext}", f"bad{ext}"
    with tempfile.TemporaryDirectory(prefix="avt-rule-") as tmp:
        work = Path(tmp)
        (work / "rule.yaml").write_bytes(rule_bytes)
        (work / good).write_text(good_text, encoding="utf-8", newline="")
        (work / bad).write_text(bad_text, encoding="utf-8", newline="")
        argv = _semgrep_command(root) + ["scan", "--json", "--metrics=off",
                                         "--disable-version-check", "--config", "rule.yaml",
                                         good, bad]
        run = tools.run(argv, work, RULE_TIMEOUT_S, SEMGREP_ENV)
    if run.missing:
        return None, [Detail("TOOL_NOT_INSTALLED", "warning",
                             "semgrep non installato: la regola non è stata provata e la voce "
                             "non cambia", bpr_id)]
    on_good, on_bad = _match_counts(run, good, bad)
    ok = on_good == 0 and on_bad >= 1
    _store_tested(path, bpr_id, raw_rule, ok)
    if ok:
        return True, []
    return False, [Detail("RULE_TEST_FAILED", "error",
                          f"La regola dà {on_good} risultati sull'esempio giusto (attesi 0) e "
                          f"{on_bad} su quello sbagliato (attesi almeno 1)",
                          clip(str(raw_rule)))]
