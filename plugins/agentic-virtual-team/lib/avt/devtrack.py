"""Scostamenti dal piano e controllo del report di un task (K7 e K8 del piano 1C-4).

`drift` confronta i file cambiati tra due commit (git, via `avt.tools`) con quelli che il task
dichiara nel file di wave. `check_report` controlla le sezioni del report (00 §5.4), lo stato e,
se il registro della wave ha `base` e `commits` del task, che ogni file non dichiarato sia
spiegato nella sezione "Scostamenti dal piano"."""

import os
import re
from pathlib import Path

from avt import ledger, tools
from avt.errors import AvtError
from avt.links import is_link
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import cap_details, clip
from avt.waves import find_wave, parse_wave

REPORT_SECTIONS = ("Stato", "File toccati", "Test", "Scostamenti dal piano", "Decisioni",
                   "Dubbi")
REPORT_STATUSES = ("DONE", "DONE_WITH_CONCERNS", "NEEDS_CONTEXT", "BLOCKED")
IGNORED_PREFIXES = (".team-memory/", "docs/waves/")
MAX_LISTED = 1000
GIT_TIMEOUT_S = 60

_HEX_REF = re.compile(r"[0-9a-fA-F]{7,40}")
_NAME_REF = re.compile(r"[\w./-]{1,100}", re.ASCII)
_DRIFT_SECTION = "Scostamenti dal piano"
_FENCE = re.compile(r"^\s*(```|~~~)")
_H2 = re.compile(r"^##(?!#)\s+(.*?)\s*#*\s*$")
_STATUS = re.compile(r"\b(" + "|".join(REPORT_STATUSES) + r")\b")
_REPORT_NAME = re.compile(r"^(.+)\.report\.md$")
_BASE = re.compile(r"^base=([0-9a-f]{7,40})$")
_COMMITS = re.compile(r"^commits=([0-9a-f]{7,40})(?:\.\.([0-9a-f]{7,40}))?$")


def check_ref(value: str) -> str:
    """Un riferimento git ammesso, altrimenti `ARGS_INVALID`: ora o hash esadecimale di 7-40
    cifre, oppure un nome di 1-100 caratteri `[\\w./-]` senza `..` e senza `-` iniziale."""
    if not isinstance(value, str) or value.startswith("-"):
        raise AvtError("ARGS_INVALID", f"riferimento git non valido: {clip(value)!r}")
    if _HEX_REF.fullmatch(value):
        return value
    if _NAME_REF.fullmatch(value) and ".." not in value:
        return value
    raise AvtError("ARGS_INVALID", f"riferimento git non valido: {clip(value)!r}")


def _norm(path: str) -> str:
    path = path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def _git_changed(root: Path, base: str, head: str) -> list[str]:
    run = tools.run(["git", "-c", "core.quotepath=off", "diff", "--name-only", "--no-renames",
                     "--relative", "-z", base, head, "--"], root, GIT_TIMEOUT_S)
    if run.missing:
        raise AvtError("TOOL_NOT_INSTALLED", "git non e installato", status="not_run")
    if run.timed_out:
        raise AvtError("TOOL_TIMEOUT", f"git ha superato {GIT_TIMEOUT_S} secondi")
    if run.returncode != 0:
        raise AvtError("GIT_FAILED", f"git diff non riuscito: {clip(run.stderr.strip())}")
    if run.truncated:
        raise AvtError("TOOL_ERROR", "elenco dei file cambiati troppo lungo: uscita troncata")
    return sorted({_norm(p) for p in run.stdout.split("\0") if p.strip()})


def _is_declared(path: str, declared: set[str], folders: tuple[str, ...]) -> bool:
    return path in declared or path.startswith(folders)


def drift(root: Path, task: str, base: str, head: str) -> tuple[dict, list[Detail]]:
    """File cambiati tra `base` e `head` contro quelli dichiarati dal task.

    `UNDECLARED_FILE` (errore) per ogni cambiato non dichiarato, salvo sotto `.team-memory/` e
    `docs/waves/`; `DECLARED_NOT_TOUCHED` (avviso) per ogni dichiarato non cambiato. Un
    dichiarato che finisce con `/` vale come cartella."""
    extra, details, _ = _drift_full(root, task, base, head)
    return extra, cap_details(details)


def _drift_full(root: Path, task: str, base: str, head: str
                ) -> tuple[dict, list[Detail], list[str]]:
    """Come `drift`, ma senza tetto sui dettagli; il terzo valore e l'elenco intero dei non
    dichiarati."""
    root = Path(root)
    check_ref(base)
    check_ref(head)
    wave_id = ledger.wave_of(task)
    wave = parse_wave(find_wave(root, wave_id))
    spec = wave.tasks.get(task)
    if spec is None:
        raise AvtError("TASK_NOT_FOUND", f"Task {task} assente nella wave {wave_id}",
                       status="fail")
    declared = sorted({_norm(p) for p in spec.files if _norm(p)})
    declared_set = set(declared)
    folders = tuple(p for p in declared if p.endswith("/"))
    changed = _git_changed(root, base, head)
    changed_set = set(changed)
    undeclared = [p for p in changed
                  if not p.startswith(IGNORED_PREFIXES)
                  and not _is_declared(p, declared_set, folders)]
    untouched = [p for p in declared
                 if p not in changed_set and not any(c.startswith(p) for c in changed
                                                     if p.endswith("/"))]
    details = [Detail("UNDECLARED_FILE", "error",
                      f"File toccato ma non dichiarato dal task {task}", clip(p))
               for p in undeclared]
    details += [Detail("DECLARED_NOT_TOUCHED", "warning",
                       f"File dichiarato dal task {task} ma non toccato", clip(p))
                for p in untouched]
    extra = {"changed": changed[:MAX_LISTED], "declared": declared[:MAX_LISTED],
             "undeclared": undeclared[:MAX_LISTED], "untouched": untouched[:MAX_LISTED]}
    return extra, details, undeclared


# ---------------------------------------------------------------- report

def _read_report(root: Path, path: Path) -> tuple[str | None, Detail | None]:
    root = Path(os.path.normpath(Path(root)))
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = root / candidate
    candidate = Path(os.path.normpath(candidate))
    if not candidate.is_relative_to(root):
        resolved = candidate.resolve(strict=False)
        root_resolved = root.resolve()
        if not resolved.is_relative_to(root_resolved):
            return None, Detail("INPUT_OUTSIDE_ROOT", "error",
                                "Il report deve stare dentro la radice del progetto",
                                clip(str(path)))
        candidate, root = resolved, root_resolved
    where = clip(candidate.relative_to(root).as_posix())
    cur = root
    for part in candidate.relative_to(root).parts:
        cur = cur / part
        if is_link(cur):
            return None, Detail("INPUT_UNREADABLE", "error",
                                "Il report non puo essere un collegamento simbolico", where)
    if not candidate.is_file():
        return None, Detail("REPORT_NOT_FOUND", "error", f"Report non trovato: {where}", where)
    try:
        size = candidate.stat().st_size
        if size > MAX_INPUT_BYTES:
            return None, Detail("INPUT_TOO_LARGE", "error",
                                f"Il report supera {MAX_INPUT_BYTES} byte: non viene letto",
                                where)
        return candidate.read_text(encoding="utf-8-sig"), None
    except (OSError, UnicodeDecodeError):
        return None, Detail("INPUT_UNREADABLE", "error", f"Report illeggibile: {where}", where)


def _normalize_title(title: str) -> str:
    title = re.sub(r"^\d+[.)]\s*", "", title.strip().strip("*_` "))
    return title.rstrip(":").strip().casefold()


def _sections(text: str) -> dict[str, tuple[int, str]]:
    """Titolo normalizzato -> (posizione, testo) della prima sezione `## ` con quel titolo;
    i titoli dentro i blocchi di codice non contano."""
    found: dict[str, tuple[int, str]] = {}
    current: str | None = None
    lines: list[str] = []
    in_fence = False

    def close() -> None:
        if current is not None and current not in found:
            found[current] = (len(found), "\n".join(lines))

    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else _H2.match(line)
        if heading:
            close()
            current, lines = _normalize_title(heading.group(1)), []
        elif current is not None:
            lines.append(line)
    close()
    return found


def _mentions(section_text: str, path: str) -> bool:
    text = section_text.replace("\\", "/")
    text = re.sub(r"(?<![\w.])\./", "", text)
    pattern = r"(?<![\w./-])" + re.escape(path) + r"(?![\w/-]|\.\w)"
    return re.search(pattern, text) is not None


def _ledger_range(root: Path, task: str) -> tuple[str, str]:
    """(base, head) della stessa esecuzione: l'ultimo `finish` con `commits=` e l'ultimo `start`
    che lo precede (con `base=`)."""
    base: str | None = None
    pair: tuple[str | None, str] | None = None
    for row in ledger.read(root, ledger.wave_of(task)):
        if row["task"] != task:
            continue
        if row["event"] == "start":
            base = next((m.group(1) for m in map(_BASE.match, row["fields"]) if m), None)
        elif row["event"] == "finish":
            for field in row["fields"]:
                m = _COMMITS.match(field)
                if m:
                    pair = (base, m.group(2) or m.group(1))
    if pair is None:
        raise AvtError("DRIFT_COMMITS_MISSING", f"nel registro mancano i commit di {task}")
    if pair[0] is None:
        raise AvtError("DRIFT_BASE_MISSING", f"nel registro manca la base di {task}")
    return pair[0], pair[1]


_CANNOT_KNOW = {"REPORT_NAME", "TASK_ID_INVALID", "DRIFT_BASE_MISSING", "DRIFT_COMMITS_MISSING",
                "TOOL_NOT_INSTALLED"}


def _drift_details(root: Path, path: Path, drift_text: str) -> list[Detail]:
    match = _REPORT_NAME.match(path.name)
    try:
        if not match:
            raise AvtError("REPORT_NAME", "il nome del file non e <task>.report.md")
        task = match.group(1)
        base, head = _ledger_range(root, task)
        _, _, undeclared = _drift_full(root, task, base, head)
    except AvtError as exc:
        if exc.code in _CANNOT_KNOW:
            return [Detail("DRIFT_NOT_CHECKED", "warning",
                           f"Scostamenti non verificati ({exc.code}): {clip(exc.message)}")]
        return [Detail("DRIFT_CHECK_FAILED", "error",
                       f"Controllo degli scostamenti non riuscito ({exc.code}): "
                       f"{clip(exc.message)}")]
    return [Detail("DRIFT_NOT_EXPLAINED", "error",
                   "File non dichiarato dal task e non spiegato in 'Scostamenti dal piano'",
                   clip(p))
            for p in undeclared if not _mentions(drift_text, p)]


def check_report(root: Path, path: Path) -> list[Detail]:
    """Sezioni, ordine, stato e scostamenti spiegati di un report di task."""
    root = Path(root)
    text, problem = _read_report(root, Path(path))
    if problem is not None:
        return [problem]
    found = _sections(text)
    details: list[Detail] = []
    positions = []
    for title in REPORT_SECTIONS:
        entry = found.get(_normalize_title(title))
        if entry is None:
            details.append(Detail("SECTION_MISSING", "error", f"Sezione mancante: {title}"))
        else:
            positions.append(entry[0])
    if positions != sorted(positions):
        details.append(Detail("SECTION_ORDER", "error",
                              "Sezioni nell'ordine sbagliato (atteso: "
                              + ", ".join(REPORT_SECTIONS) + ")"))
    state = found.get(_normalize_title("Stato"))
    if state is not None and len(_STATUS.findall(state[1])) != 1:
        details.append(Detail("STATUS_INVALID", "error",
                              "Stato non valido: atteso uno solo tra " + ", ".join(REPORT_STATUSES)))
    drift_section = found.get(_normalize_title(_DRIFT_SECTION))
    candidate = Path(path) if Path(path).is_absolute() else root / path
    details += _drift_details(root, candidate, drift_section[1] if drift_section else "")
    return cap_details(details)
