"""Messaggi di commit secondo Conventional Commits 1.0 e versione SemVer successiva (N7).

I messaggi sono testo ostile: si leggono con `git log`, separati da NUL, e nell'uscita entrano
ripuliti e tagliati. Una sola regola per ciò che non si riconosce: il commit è fuori formato
(`COMMIT_INVALID`) e nessuna versione si propone. Vale anche per un tipo fuori dall'elenco
(`feature:`) e per un `BREAKING CHANGE` maiuscolo che non è un footer valido, in qualunque punto del
messaggio: letti alla leggera darebbero una versione troppo bassa. In minuscolo è prosa e non conta.
Due forme automatiche si accettano, solo se esatte: il `Revert "..."` di git, che vale `revert`, e il
prefisso `Merged PR 12: ` di Azure DevOps davanti a una riga valida.

`git` tronca da sé un messaggio che contiene un NUL: il resto non si vede in nessun comando di git e
qui non si conta."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from avt import tools
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import clip

GIT_TIMEOUT_S = 120.0
MAX_REF_CHARS = 1000
MAX_LISTED = 1000
LEVELS = ("none", "patch", "minor", "major")
_LEVEL_OF = {"feat": "minor", "fix": "patch", "perf": "patch", "revert": "patch"}
TYPES = (*_LEVEL_OF, "build", "chore", "ci", "docs", "refactor", "style", "test")

_HEADER = re.compile(r"([A-Za-z][A-Za-z0-9-]{0,30})(?:\(([^()\r\n]{1,100})\))?(!)?: (\S.*)")
_BREAKING = re.compile(r"BREAKING[ -]CHANGE: \S")
_MENTION = re.compile(r"BREAKING[\W_]*CHANGE")  # anche a capo, con `_` o uno spazio unificatore
_BULLET = re.compile(r"[ \t]*(?:[*+-][ \t]+)?")
_AZURE = re.compile(r"Merged PR [0-9]{1,10}: ")
# un `Revert "Revert ...` rimette ciò che era stato tolto: non è una patch e resta fuori formato
_REVERT = re.compile(r'Revert "(?!Revert ")(.+)"')
_REVERTED = re.compile(r"This reverts commit [0-9a-f]{40,64}(?:\.|, reversing)")
_VERSION = re.compile(r"(v?)(0|[1-9][0-9]{0,17})\.(0|[1-9][0-9]{0,17})\.(0|[1-9][0-9]{0,17})")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# Il repository non decide che cosa parte: niente hook, pager, firma con gpg o fsmonitor.
_SAFE = ["git", "--no-pager", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=",
         "-c", "log.showSignature=false", "-c", "safe.bareRepository=explicit"]
_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1",
        **dict.fromkeys(("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                         "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_EXTERNAL_DIFF"))}


@dataclass(frozen=True)
class Commit:
    sha: str
    type: str = ""
    scope: str = ""
    breaking: bool = False
    description: str = ""
    merge: bool = False
    problem: str | None = None
    squashed: bool = False  # nel corpo c'è un `* feat!: ...` che la prima riga non dichiara


# ---------------------------------------------------------------- git
def is_bare(folder: Path) -> bool:
    """Come git: `HEAD` può essere un collegamento a un ramo che non esiste, e con `commondir` gli
    oggetti e i riferimenti stanno altrove."""
    has = {name: os.path.lexists(folder / name) for name in ("HEAD", "commondir", "objects", "refs")}
    return has["HEAD"] and (has["commondir"] or (has["objects"] and has["refs"]))


def _refuse_embedded(root: Path) -> None:
    """Un ramo può contenere un repository bare in una cartella qualunque: git lo troverebbe prima di
    quello del progetto e risponderebbe lui. `safe.bareRepository` lo evita solo da git 2.38."""
    start = Path(root).resolve()
    for folder in (start, *start.parents):
        if (folder / ".git").exists():
            return
        if is_bare(folder):
            raise AvtError("GIT_FAILED", f"Repository git incorporato in {shown(str(folder))}: non è "
                           "quello del progetto")


def git(root: Path, *args: str) -> tools.ToolRun:
    """`git` in sola lettura, senza i programmi che la configurazione del repository può nominare.
    Mancante, tempo scaduto, non avviato o uscita troncata: eccezione. Il codice di uscita lo
    giudica chi chiama."""
    _refuse_embedded(root)
    run = tools.run([*_SAFE, *args], Path(root), GIT_TIMEOUT_S, _ENV)
    if run.missing:
        raise AvtError("GIT_MISSING", "git non è installato.", status="not_run")
    if run.timed_out:
        raise AvtError("TOOL_TIMEOUT", f"git {args[0]} oltre {GIT_TIMEOUT_S:g} secondi")
    if run.returncode is None:
        raise failed(run, args[0])
    if run.truncated:
        raise AvtError("TOOL_ERROR", f"git {args[0]}: uscita oltre "
                       f"{tools.MAX_TOOL_OUTPUT} byte, non affidabile: restringi l'intervallo")
    return run


def failed(run: tools.ToolRun, command: str) -> AvtError:
    return AvtError("GIT_FAILED", f"git {command} non riuscito: {shown(run.stderr.strip())}")


def ask(root: Path, *args: str) -> str:
    run = git(root, *args)
    if run.returncode != 0:
        raise failed(run, args[0])
    return run.stdout


def _resolve(root: Path, ref: str, label: str) -> str:
    if ref and len(ref) <= MAX_REF_CHARS and not ref.startswith("-") and not _CONTROL.search(ref):
        run = git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if run.returncode == 0:
            return run.stdout.strip()
    raise AvtError("BASE_INVALID", f"Riferimento {label} non valido: {shown(ref) or '(vuoto)'}",
                   status="fail")


def read(root: Path, base: str, head: str, *, ancestor: bool = False) -> list[Commit]:
    """I commit di `base..head`, dal più recente. Con `ancestor` la base deve essere un antenato."""
    ask(root, "rev-parse", "--git-dir")  # fuori da un repository: GIT_FAILED, non un riferimento errato
    first, last = _resolve(root, base, "iniziale"), _resolve(root, head, "finale")
    if ancestor and git(root, "merge-base", "--is-ancestor", first, last).returncode != 0:
        raise AvtError("BASE_INVALID", f"{shown(base)} non è un antenato di {shown(head)}: i commit "
                       "dell'altro ramo resterebbero fuori dal calcolo", status="fail")
    out = ask(root, "log", "-z", "--encoding=UTF-8", "--no-color",
              "--format=format:%H%x00%P%x00%B", f"{first}..{last}", "--")
    fields = out.split("\0") if out else []
    if len(fields) % 3:
        raise AvtError("TOOL_ERROR", "uscita di git log non leggibile")
    return [parse(fields[i], fields[i + 2], " " in fields[i + 1]) for i in range(0, len(fields), 3)]


# ---------------------------------------------------------------- formato
def shown(text: str) -> str:
    """Testo di altri per un messaggio: senza credenziali, senza caratteri di controllo, tagliato."""
    text = redact(text[:5000])
    return clip("".join(c if c.isprintable() else "�" for c in text))


def parse(sha: str, message: str, merge: bool = False) -> Commit:
    """Un commit dal suo messaggio; fuori formato -> `problem` con il motivo. Un merge con il
    messaggio di git si ignora: i suoi commit sono già nell'intervallo."""
    lines = message.replace("\r\n", "\n").split("\n")
    lines[0] = _AZURE.sub("", lines[0], count=1) if _AZURE.match(lines[0]) else lines[0]
    match = _HEADER.fullmatch(lines[0])
    breaking = any(_BREAKING.match(line) for line in lines[1:]) or bool(match and match[3])
    hidden = None if breaking else _hidden(lines)
    if (hidden is None and _REVERT.fullmatch(lines[0]) and not _CONTROL.search(lines[0])
            and any(_REVERTED.fullmatch(line) for line in lines[1:])):
        return Commit(sha, "revert", breaking=breaking, description=shown(lines[0]), merge=merge)
    if merge and match is None:
        return Commit(sha, breaking=breaking, description=shown(lines[0]), merge=True, problem=hidden,
                      squashed=not breaking and _squashed(lines))
    problem = hidden or _problem(lines, match)
    if problem:
        return Commit(sha, description=shown(lines[0]), merge=merge, problem=problem)
    kind, scope, _, description = match.groups()
    return Commit(sha, kind.lower(), shown(scope or ""), breaking, shown(description), merge,
                  squashed=not breaking and _squashed(lines))


def _hidden(lines: list[str]) -> str | None:
    """`BREAKING CHANGE` in un commit che non dichiara nessuna modifica incompatibile."""
    text = "\n".join(lines)
    match = _MENTION.search(text)
    if match is None:
        return None
    line = text[text.rfind("\n", 0, match.start()) + 1:].split("\n", 1)[0]
    return ("modifica incompatibile scritta in una forma che gli strumenti non leggono: serve "
            f"`BREAKING CHANGE: <testo>` a inizio riga, trovato `{shown(line)}`")


def _squashed(lines: list[str]) -> bool:
    """Il corpo elenca un commit incompatibile (`* feat!: ...`), come nei merge con squash."""
    found = (_HEADER.fullmatch(line, _BULLET.match(line).end()) for line in lines[1:])
    return any(match and match[3] for match in found)


def _problem(lines: list[str], match: re.Match | None) -> str | None:
    if match is None or _CONTROL.search(lines[0]):
        return f"la prima riga non è `<tipo>(<ambito>)!: <descrizione>`: {shown(lines[0]) or '(vuota)'}"
    if match[1].lower() not in TYPES:
        return f"tipo {shown(match[1])} non previsto (ammessi: {', '.join(TYPES)})"
    if len(lines) > 1 and lines[1].strip():
        return "manca la riga vuota tra la prima riga e il corpo"
    return None


def squash_warnings(found: list[Commit]) -> list[Detail]:
    """Modifiche incompatibili elencate nel corpo e non dichiarate: contano se il livello è più basso."""
    if level(found) == "major":
        return []
    return [Detail("BUMP_UNCERTAIN", "warning", "Il corpo elenca un commit incompatibile (`!`) che la "
                   "prima riga non dichiara: se vale, la versione è troppo bassa", c.sha[:12])
            for c in found if c.squashed]


def problems(commits: list[Commit]) -> list[Detail]:
    return [Detail("COMMIT_INVALID", "error", c.problem, c.sha[:12]) for c in commits if c.problem]


# ---------------------------------------------------------------- versione
def level(commits: list[Commit]) -> str:
    """Il cambio più alto tra i commit: `none`, `patch`, `minor` o `major`."""
    found = ("major" if c.breaking else _LEVEL_OF.get(c.type, "none") for c in commits)
    return max(found, key=LEVELS.index, default="none")


def parse_version(text: str) -> tuple[str, int, int, int] | None:
    match = _VERSION.fullmatch(text)
    return (match[1], int(match[2]), int(match[3]), int(match[4])) if match else None


def version_of(ref: str) -> str | None:
    """La versione scritta nel nome di un tag (`v1.2.3`, `refs/tags/1.2.3`)."""
    name = ref.removeprefix("refs/tags/")
    return name if parse_version(name) else None


def newer_tags(root: Path, version: str, proposed: str) -> list[str]:
    """Avvisi sui tag di versione che smentiscono la proposta: già usata, o superata da un altro."""
    names = ask(root, "for-each-ref", "--format=%(refname:strip=2)", "refs/tags").splitlines()
    tags = {parse_version(name)[1:]: name for name in names if parse_version(name)}
    start, target = parse_version(version)[1:], parse_version(proposed)[1:]
    out = []
    if target != start and target in tags:
        out.append(f"Il tag {tags[target]} esiste già: la versione proposta non è libera")
    last = max(tags, default=start)
    if last > start and last != target:
        out.append(f"Esiste il tag {tags[last]}, più alto di {version}: --from potrebbe non essere "
                   "l'ultimo rilascio")
    return out


def bump(version: str, commits: list[Commit]) -> str:
    """La versione dopo `commits`; la stessa se nessuno cambia il comportamento. Il prefisso `v`
    resta. Prima della 1.0 una modifica incompatibile alza il minor."""
    parsed = parse_version(version)
    if parsed is None:
        raise AvtError("ARGS_INVALID", f"Versione {shown(version) or '(vuota)'} non gestita: serve "
                       "MAJOR.MINOR.PATCH, senza prerelease né build")
    bad = sum(c.problem is not None for c in commits)
    if bad:
        raise AvtError("COMMIT_INVALID", f"{bad} commit fuori formato: nessuna versione proposta",
                       status="fail")
    prefix, major, minor, patch = parsed
    change = level(commits)
    if change == "major" and major > 0:
        major, minor, patch = major + 1, 0, 0
    elif change in ("major", "minor"):
        minor, patch = minor + 1, 0
    elif change == "patch":
        patch += 1
    return f"{prefix}{major}.{minor}.{patch}"


def listed(commits: list[Commit]) -> list[dict]:
    """I commit per le note di rilascio, al massimo `MAX_LISTED`."""
    return [{"sha": c.sha[:12], "type": c.type, "scope": c.scope, "breaking": c.breaking,
             "description": c.description} for c in commits if not c.merge or c.breaking][:MAX_LISTED]
