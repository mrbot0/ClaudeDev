"""Approvazioni e notifiche (`APR`) in stato/approvazioni/, formato 3.10 del file 00."""

import os
import re
from collections.abc import Callable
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
_ACTION = (
    r"(?:budget run|flow resume|accept risk|accept difference|skip equivalence|deploy production|zap [a-z]+|git push"
    r"|pr (?:create|comment|review|label|merge)|terraform (?:plan|apply)|config (?:check|apply)|irreversible migration): *\S.*"
    r"|(?:npm|python|cargo|go): \S+ \S+ -> \S.*")  # aggiornamento major di deps-update.py
_ACTION_LINE = re.compile(_ACTION, re.IGNORECASE)
_ACTION_INSIDE = re.compile(rf"[\s\"'`«(](?:{_ACTION})", re.IGNORECASE)
_WINDOW = re.compile(r".* window:([^\s/]+)/([^\s/]+)")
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


def deploy_lines(meta: dict) -> list[str]:
    """Le righe della domanda che chiedono la produzione, comunque siano scritte le maiuscole."""
    return [line for line in question_lines(meta) if DEPLOY_LINE.fullmatch(line.lower())]


def _check_kind(meta: dict) -> None:
    """Un'`approval` chiude solo la sua fase: il sì a un'azione si chiede con un'`action`."""
    release = meta["phase"] in GATE_PHASES["rilascio"]
    for line in question_lines(meta):
        if _ACTION_LINE.fullmatch(line) and not (release and DEPLOY_LINE.fullmatch(line)):
            raise _fail("SCHEMA_INVALID", f"Campo 'kind': la riga `{clip(line)}` autorizza un'azione e "
                        "un'`approval` chiude solo la sua fase: serve una voce a parte, `--kind action`")


def _check_action(meta: dict, body: str) -> None:
    """La riga di un'azione conta solo da sola in `question`: altrove il sì dell'utente non varrebbe, e lo si
    saprebbe dopo averglielo chiesto."""
    asked = question_lines(meta)
    lines = [line for line in asked if _ACTION_LINE.fullmatch(line)]
    if not lines:
        lost = [row for row in (text.strip().strip("`") for text in body.splitlines()) if _ACTION_LINE.fullmatch(row)]
        lost += [line for line in asked if _ACTION_INSIDE.search(line)]
        if lost:
            raise _fail("SCHEMA_INVALID", f"Campo 'question': la riga da autorizzare (`{clip(lost[0])}`) vale solo da sola su "
                        "una riga di `question`, scritto con `question: |`: non nel testo, né in fondo a una frase")
    for line in lines:
        if window(line) == ():
            raise _fail("SCHEMA_INVALID", "Campo 'question': in fondo a `config apply:` serve ` window:<inizio>/<fine>`, due "
                        "orari ISO 8601 con il fuso, il primo prima del secondo")


def window(line: str) -> tuple[datetime, datetime] | tuple[()] | None:
    """La finestra di una riga `config apply:`, `()` se manca o non si legge, `None` per le altre azioni."""
    if not line.lower().startswith("config apply:"):
        return None
    found = _WINDOW.fullmatch(line)
    try:
        start, end = (clock.parse_iso(text) for text in found.groups()) if found else (None, None)
    except AvtError:
        return ()
    return (start, end) if start and start < end else ()


def check_window(line: str) -> None:
    """Il sì ad applicare vale solo negli orari che l'utente ha letto: fuori è `OUTSIDE_WINDOW`."""
    found = window(line)
    if found is None:
        return
    now = clock.now()
    if found and found[0] <= now < found[1]:
        return
    raise _fail("OUTSIDE_WINDOW", "La riga non dice una finestra leggibile: serve un sì nuovo" if not found else
                f"La finestra approvata non è ancora aperta: comincia alle {clock.iso(found[0])}, ora sono le {clock.iso(now)}"
                if now < found[0] else
                f"La finestra approvata è passata: finiva alle {clock.iso(found[1])}, ora sono le {clock.iso(now)}. Serve un sì nuovo")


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
    if kind == "action":
        _check_action(meta, body)
    if len(deploy_lines(meta)) > 1:
        raise _fail("SCHEMA_INVALID", "Campo 'question': una sola riga `deploy production:` per domanda, "
                    "ogni rilascio vuole il suo sì")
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
                  kinds: tuple[str, ...] = ("action",), lasting: bool = False) -> list[str]:
    """Le `lines` che la domanda di `approval_id` non contiene, ognuna da sola e identica: un sì vale
    solo per l'azione scritta nella domanda. Solleva se la risposta non è `approve`. Un'azione si fa una
    volta e vuole un sì recente; `lasting` è per un'accettazione che si ricontrolla nel tempo e vale anche
    dopo un commit, perché la riga porta l'impronta esatta di ciò che si accetta."""
    require_approved(root, approval_id, answer="approve", kinds=kinds)
    approved = set(question_lines(_read(_path(root, approval_id))[0]))
    missing = [line for line in lines if line not in approved]
    if not missing and not lasting:
        require_fresh(root, approval_id)
    return missing


def asks_deploy(root: Path, approval_id: str) -> bool:
    """La domanda di `approval_id` chiede anche un rilascio in produzione."""
    return bool(deploy_lines(_read(_path(root, approval_id))[0]))


def used(root: Path, approval_id: str) -> str | None:
    """Per che cosa è già servito quel sì, None se è ancora da usare."""
    found = _read(_path(root, approval_id))[0].get("used")
    return None if found is None else str(found)


def mark_used(root: Path, approval_id: str, what: str) -> None:
    """Scrive nella voce che il sì è servito per `what`: resta anche se si perde il registro di chi
    l'ha usato. Un sì già usato è `APPROVAL_STALE`."""
    path = _path(root, approval_id)
    with file_lock(path):
        meta, body = _read(path)
        if meta.get("used") is not None:
            raise _fail("APPROVAL_STALE", f"{approval_id} è già servita: {clip(meta['used'])}")
        write_entry(path, {**meta, "used": what}, body)


def of_run(root: Path, since: datetime | None) -> list[dict]:
    """Le voci create da `since` in poi (l'esecuzione corrente), in ordine di ID."""
    return sorted((m for m in _all(root) if clock.at_or_after(m.get("created"), since)),
                  key=lambda m: (len(str(m.get("id"))), str(m.get("id"))))


def asks_production(meta: dict) -> bool:
    """La richiesta riguarda la produzione: il gate della fase di rilascio, o un'`action` con la riga."""
    if meta.get("kind") == "approval":
        return meta.get("phase") in GATE_PHASES["rilascio"]
    return meta.get("kind") == "action" and bool(deploy_lines(meta))


def _moment(meta: dict, name: str) -> datetime:
    value = meta.get(name)
    try:
        return clock.parse_iso(value.isoformat() if isinstance(value, datetime) else str(value))
    except AvtError:
        raise AvtError("STATE_CORRUPT", f"{meta.get('id')}: contenuto non valido") from None


def is_positive(root: Path, meta: dict, exact: bool = False) -> bool:
    """Un sì: `approve` per un'`action` o con `exact`, ogni opzione tranne `reject` per il gate di una
    fase."""
    kind = str(meta.get("kind"))
    try:
        require_approved(root, str(meta.get("id")), kinds=(kind,),
                         answer="approve" if exact or kind == "action" else None)
    except AvtError as exc:
        if exc.code in ("APPROVAL_NOT_FOUND", "APPROVAL_PENDING", "APPROVAL_NEGATIVE"):
            return False
        raise
    return True


def granted(root: Path, metas: list[dict], counts: Callable[[dict], bool], moment: datetime,
            exact: bool = False) -> list[dict]:
    """Le richieste di `metas` che `counts` con un sì già dato a `moment`, dalla più vecchia: la regola
    unica del gate e della supervisione. Una richiesta respinta o ancora senza risposta annulla quelle
    prima: se è l'ultima, la lista è vuota. Con `exact` è un sì solo `approve`."""
    out: list[dict] = []
    for meta in metas:
        if counts(meta) and _moment(meta, "created") <= moment:
            yes = is_positive(root, meta, exact) and _moment(meta, "answered_at") <= moment
            out = [*out, meta] if yes else []
    return out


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
