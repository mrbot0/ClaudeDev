"""Approvazioni e notifiche (`APR`) in stato/approvazioni/, formato 3.10 del file 00."""

import os
import re
from datetime import datetime
from pathlib import Path

from avt import clock, commits
from avt.entries import APPROVAL_KINDS, read_entry, validate_entry, write_entry
from avt.errors import AvtError
from avt.ids import ID_PATTERN, next_id
from avt.locking import file_lock
from avt.paths import area_path
from avt.text import clip

PHASES = ("contesto", "requisiti", "architettura", "piano", "sviluppo",
          "revisione", "accettazione", "rilascio", "rilascio-produzione", "business")
REJECT = "reject"  # `id` dell'opzione di rifiuto, obbligatoria in ogni approvazione
DECISIONS = ("approval", "action")  # `action`: il sì a una sola azione, non chiude la fase
# le `approval` che contano per il gate di una fase, se non sono solo le sue
GATE_PHASES = {"rilascio": ("rilascio", "rilascio-produzione")}
# Righe di una domanda che autorizzano un'azione: valgono solo in un'`action`. `deploy production:` sta
# anche nell'`approval` del rilascio, che è il sì alla produzione.
BUDGET_LINE = re.compile(r"budget run: ([0-9]{1,15})")
DEPLOY_LINE = re.compile(r"deploy production: \S.*")
RESUME_PREFIX = "flow resume: "
_ACTION_LINE = re.compile(
    r"(?:budget run|flow resume|accept risk|deploy production|zap [a-z]+|git push"
    r"|pr (?:create|comment|review|label|merge)): *\S.*"
    r"|(?:npm|python|cargo|go): \S+ \S+ -> \S.*", re.IGNORECASE)  # aggiornamento major di deps-update.py
_PLACEHOLDER_ID = "APR-0000"


def _fail(code: str, message: str) -> AvtError:
    return AvtError(code, message, status="fail")


def _check_options(meta: dict) -> None:
    """Opzioni complete e distinte e raccomandazione tra queste; una decisione ha anche `reject`."""
    options = meta.get("options")
    if not isinstance(options, list) or len(options) < 2:
        raise _fail("SCHEMA_INVALID", "Campo 'options': servono almeno 2 opzioni")
    ids = []
    for opt in options:
        if not isinstance(opt, dict):
            raise _fail("SCHEMA_INVALID", "Campo 'options': ogni opzione deve essere una mappa")
        for key in ("id", "label", "consequences"):
            value = opt.get(key)
            if value is None or not str(value).strip():
                raise _fail("SCHEMA_INVALID", f"Campo 'options': manca '{key}' in un'opzione")
        ids.append(str(opt["id"]))
    if len(set(ids)) != len(ids):
        raise _fail("SCHEMA_INVALID", "Campo 'options': id duplicati")
    if meta["kind"] in DECISIONS and REJECT not in ids:
        raise _fail("SCHEMA_INVALID",
                    f"Campo 'options': manca l'opzione di rifiuto con `id: {REJECT}`")
    rec = meta.get("recommendation")
    if rec is None or str(rec) not in ids:
        raise _fail("SCHEMA_INVALID", f"Campo 'recommendation': deve essere uno tra {ids}")


def question_lines(meta: dict) -> list[str]:
    """Le righe della domanda, senza spazi ai lati."""
    return [row.strip() for row in str(meta.get("question") or "").splitlines()]


def _check_kind(meta: dict) -> None:
    """Un'`approval` chiude solo la sua fase: il sì a un'azione si chiede con un'`action`."""
    release = meta["phase"] in GATE_PHASES["rilascio"]
    for line in question_lines(meta):
        if _ACTION_LINE.fullmatch(line) and not (release and DEPLOY_LINE.fullmatch(line)):
            raise _fail("SCHEMA_INVALID", f"Campo 'kind': la riga `{clip(line)}` autorizza un'azione e "
                        "un'`approval` chiude solo la sua fase: serve una voce a parte, `--kind action`")


def _read(path: Path) -> tuple[dict, str]:
    try:
        return read_entry(path)
    except AvtError as exc:
        raise _fail(exc.code, exc.message) from None


def create(root: Path, phase: str, kind: str, message_file: Path,
           requested_by: str = "EngineeringManager",
           prepared_by: str = "ProjectReporter") -> str:
    """Crea un'approvazione o una notifica; restituisce l'ID `APR-nnnn`."""
    if phase not in PHASES:
        raise _fail("PHASE_UNKNOWN", f"Fase sconosciuta: {phase!r}; attese: {list(PHASES)}")
    if kind not in APPROVAL_KINDS:
        raise _fail("SCHEMA_INVALID", f"Campo 'kind': valore non ammesso {kind!r}")
    msg, body = _read(Path(message_file))
    meta = {
        "schema_version": 1, "id": _PLACEHOLDER_ID, "type": "approval", "level": "project",
        "author": requested_by, "created": clock.iso(clock.now()), "status": "pending",
        "kind": kind, "phase": phase, "question": msg.get("question"),
        "options": msg.get("options"), "recommendation": msg.get("recommendation"),
        "requested_by": requested_by, "prepared_by": prepared_by,
        "answer": None, "answered_at": None, "notes": None,
    }
    problems = validate_entry(meta, root)
    if problems:
        raise _fail("SCHEMA_INVALID", "; ".join(d.message for d in problems))
    if kind in DECISIONS or meta["options"] is not None:
        _check_options(meta)
    if kind == "approval":
        _check_kind(meta)
    apr_id = next_id("APR", root)
    meta["id"] = apr_id
    write_entry(area_path(root, "approvazioni", create=True) / f"{apr_id}.md", meta, body)
    return apr_id


def _path(root: Path, approval_id: str) -> Path:
    if not isinstance(approval_id, str) or not ID_PATTERN.match(approval_id) \
            or not approval_id.startswith("APR-"):
        raise _fail("APPROVAL_NOT_FOUND", f"Approvazione inesistente: {approval_id}")
    path = area_path(root, "approvazioni") / f"{approval_id}.md"
    if not path.is_file():
        raise _fail("APPROVAL_NOT_FOUND", f"Approvazione inesistente: {approval_id}")
    return path


def record(root: Path, approval_id: str, answer: str, notes: str | None = None) -> dict:
    """Registra la risposta dell'utente; restituisce un riepilogo."""
    path = _path(root, approval_id)
    with file_lock(path):
        meta, body = _read(path)
        if meta.get("answer") is not None:
            raise _fail("ALREADY_ANSWERED",
                        f"{approval_id} ha già la risposta {meta['answer']!r}")
        if not isinstance(answer, str) or not answer.strip():
            raise _fail("OPTION_UNKNOWN", "Risposta vuota")
        if meta.get("kind") in DECISIONS:
            ids = [str(o.get("id")) for o in meta.get("options") or [] if isinstance(o, dict)]
            if answer not in ids:
                raise _fail("OPTION_UNKNOWN", f"Opzione {answer!r} sconosciuta; attese: {ids}")
        answered_at = clock.iso(clock.now())
        meta.update(answer=answer, answered_at=answered_at, notes=notes, status="answered")
        write_entry(path, meta, body)
    return {"id": approval_id, "phase": meta.get("phase"), "answer": answer,
            "answered_at": answered_at}


def _all(root: Path):
    d = area_path(root, "approvazioni")
    if not d.is_dir():
        return
    for path in sorted(d.glob("APR-*.md")):
        meta, _ = _read(path)
        yield meta


def pending(root: Path) -> list[dict]:
    """Approvazioni senza risposta, per data e ID."""
    out = [{"id": m.get("id"), "phase": m.get("phase"), "kind": m.get("kind"),
            "question": m.get("question"), "created": m.get("created")}
           for m in _all(root) if m.get("answer") is None]
    return sorted(out, key=lambda p: (str(p["created"]), str(p["id"])))


def is_approved(root: Path, phase: str) -> bool:
    """Esiste un'approvazione (kind approval) della fase con risposta diversa da 'reject'."""
    return any(m.get("kind") == "approval" and m.get("phase") == phase
               and m.get("answer") is not None and m.get("answer") != REJECT
               for m in _all(root))


def require_approved(root: Path, approval_id: str, *, answer: str | None = None,
                     kinds: tuple[str, ...] = ("approval",)) -> None:
    """Solleva se `approval_id` non è una decisione dell'utente (kind approval o action) con risposta
    diversa dal rifiuto; con `answer` vale solo quella risposta (operazioni rischiose)."""
    meta, _ = _read(_path(root, approval_id))
    if meta.get("kind") not in kinds:  # il sì a una sola azione vale solo dove chi chiama lo accetta
        raise _fail("APPROVAL_NOT_FOUND",
                    f"{approval_id} non è un'approvazione di tipo {' o '.join(kinds)}")
    if meta.get("answer") is None:
        raise _fail("APPROVAL_PENDING", f"{approval_id} è in attesa di risposta")
    if meta["answer"] == REJECT:
        raise _fail("APPROVAL_NEGATIVE", f"{approval_id}: l'utente ha respinto la richiesta")
    if answer is not None and meta["answer"] != answer:
        raise _fail("APPROVAL_NEGATIVE", f"{approval_id}: serve la risposta {answer!r}, l'utente "
                    f"ha scelto {meta['answer']!r}")


def missing_lines(root: Path, approval_id: str, lines: list[str],
                  kinds: tuple[str, ...] = ("action",)) -> list[str]:
    """Le `lines` che la domanda di `approval_id` non contiene, ognuna da sola e identica: un sì vale
    solo per l'azione scritta nella domanda. Solleva se la risposta non è `approve`."""
    require_approved(root, approval_id, answer="approve", kinds=kinds)
    approved = set(question_lines(_read(_path(root, approval_id))[0]))
    missing = [line for line in lines if line not in approved]
    if not missing:
        require_fresh(root, approval_id)
    return missing


def _same_file(one: Path, two: Path) -> bool:
    try:
        return os.path.samefile(one, two)
    except OSError:
        return False


def require_fresh(root: Path, approval_id: str) -> None:
    """Solleva se la voce `approval_id` è già in `HEAD` o nell'indice, con o senza risposta:
    `.team-memory/` è versionata e un ramo altrui può contenere una voce già approvata. Il contenuto
    non si guarda: git può convertirlo quando lo scrive su disco, e due letture dello stesso testo
    potrebbero non dire la stessa cosa. Risponde solo il repository del progetto: fuori da un
    repository, o con un altro dentro la memoria, `GIT_FAILED`."""
    root, path = Path(root).resolve(), _path(root, approval_id).resolve()
    top = Path(commits.ask(root, "rev-parse", "--show-toplevel").rstrip("\r\n")).resolve()
    inner = [folder for folder in path.parents if folder != root and folder.is_relative_to(root)]
    if not (root.is_relative_to(top) and path.is_relative_to(root)) or any(
            commits.is_bare(folder) or (folder / ".git").exists() for folder in inner):
        raise AvtError("GIT_FAILED", f"{approval_id}: la voce non sta nel repository del progetto, o la "
                       "memoria contiene un altro repository: non si può dire se il sì è nuovo")
    # `icase`: su Windows `apr-0001.md` nel commit è lo stesso file. Un nome breve 8.3 nel percorso
    # (`TEAM-M~1/…`) per git è un altro percorso, ma sul disco è questa voce: si confronta il file.
    # Conta la presenza nel disco della voce, quindi un alias che non esiste più non la tocca.
    exact = f":(top,icase,literal){path.relative_to(top).as_posix()}"
    alias = [f":(top,icase,glob)**/{path.name}", ":(top)*~*"]
    born = commits.git(top, "rev-parse", "--verify", "--quiet", "HEAD").returncode == 0
    listing = ["ls-files", "--cached", "-z", *(["--with-tree=HEAD"] if born else []), "--"]
    others = commits.ask(top, *listing, *alias).split("\0")
    if commits.ask(top, *listing, exact) or any(_same_file(top / name, path) for name in others if name):
        raise _fail("APPROVAL_COMMITTED", f"{approval_id} è già in un commit o nell'indice di git e può "
                    "venire da un altro ramo: serve un'approvazione nuova, usata prima di salvarla")


def latest(root: Path, phase: str, kind: str = "approval",
           since: datetime | None = None) -> dict | None:
    """L'`APR` della fase e del tipo con ID più alto (frontmatter), oppure None. Per `rilascio`
    contano anche quelle di `rilascio-produzione`: sono lo stesso gate.

    Con `since` contano solo le `APR` con `created` non precedente (esecuzione corrente).
    """
    phases = GATE_PHASES.get(phase, (phase,))
    found = [m for m in _all(root) if m.get("phase") in phases and m.get("kind") == kind
             and clock.at_or_after(m.get("created"), since)]
    return max(found, key=lambda m: str(m.get("id")), default=None)
