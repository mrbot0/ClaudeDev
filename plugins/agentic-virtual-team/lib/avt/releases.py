"""Registro dei rilasci ed esiti dei controlli di rilascio (piano 2D, P1, P2 e P6).

- `stato/rilascio/<nome>/<impronta>.json`: l'ultimo esito di un controllo su un artefatto, scritto da
  chi lo esegue con `write_outcome`. Nel nome del file c'è l'inizio dell'impronta (con tutte le cifre
  Windows supera i 260 caratteri), dentro c'è intera e deve coincidere. I nomi che la checklist conosce
  sono in `OUTCOMES`; `restore-drill` prova il backup. Un artefatto è il suo sha256:
  percorso, nome e data non contano. Per un'immagine gli esiti di `PER_PLATFORM` sono uno per piattaforma,
  che sta anche nel nome del file: la stessa impronta contiene immagini diverse.
- `stato/rilasci.jsonl`: una riga per l'avvio e una per la fine di ogni rilascio.

Il cancello è uno, `_gate`: `checklist` ne è l'anteprima, `start` lo ripete sotto il blocco del registro
e solo se non manca nulla registra l'avvio. Qui non si rilascia nulla: si controlla e si registra.
Gli esiti e il registro sono file del progetto: chi può scriverli a mano può anche falsificarli."""

import contextlib
import hashlib
import json
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from avt import approvals, checks_target, clock, config, flows, inputs, paths
from avt.errors import AvtError
from avt.locking import atomic_write_text, file_lock
from avt.result import Detail, Status
from avt.text import clip

OUTCOME_KEYS = ("tool", "version", "artifact", "status", "at", "digest")
# esito -> codice se manca, codice se non è `pass`
OUTCOMES = {"sbom": ("SBOM_MISSING", "SBOM_MISSING"),
            "sbom-scan": ("SBOM_SCAN_MISSING", "SBOM_SCAN_FAILED"),
            "signature": ("SIGNATURE_INVALID", "SIGNATURE_INVALID"),
            "smoke": ("SMOKE_FAILED", "SMOKE_FAILED"),
            "rollback": ("ROLLBACK_PLAN_MISSING", "ROLLBACK_NOT_TESTED")}
RESTORE = "restore-drill"
# lo strumento che scrive ogni esito: uno scritto da un altro non prova nulla
TOOLS = {"sbom": "syft", "sbom-scan": "osv-scanner", "signature": "cosign", "smoke": "health-check",
         "rollback": "rollback-plan-check", RESTORE: "restore-drill"}
STAGING = "staging"  # l'ambiente delle prove di un rilascio
PER_PLATFORM = ("sbom", "sbom-scan")  # per un'immagine valgono per la sola piattaforma esaminata
BEFORE_STAGING = ("sbom", "sbom-scan", "signature")  # test di fumo e prova del rollback si fanno in staging
RESULTS = ("ok", "failed", "rolled-back")
LOG = ".team-memory/stato/rilasci.jsonl"
MAX_ARTIFACTS = 50
FILE_DIGITS = 32
UNKNOWN_VERSION = "sconosciuta"  # versione di un controllo che non ha potuto leggerla: mai `pass`

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,99}")
_IMAGE = re.compile(r"[a-z0-9][a-z0-9._/:-]{0,300}@sha256:([0-9a-f]{64})")  # come `sbom._IMAGE`
PLATFORM = re.compile(r"[a-z0-9]{1,20}/[a-z0-9_]{1,20}(?:/[a-z0-9]{1,10})?")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_MAX_ARTIFACT_CHARS = 500
# i soli nomi che dicono "non è la produzione": da soli o seguiti da qualcosa che non è una lettera
_TEST_ENV = re.compile(r"(?:development|dev|test|qa|staging|stage|collaudo|preview|pre-?prod|local)"
                       r"((?:[\W\d_].*)?)", re.DOTALL)
_PRODUCTION_WORD = re.compile(r"(?<![a-z])(?:production|produzione|prod|prd|live)(?![a-z])")


def check_version(value) -> str:
    """La versione, se è una sola parola: entra tale e quale nella riga dell'approvazione."""
    if not isinstance(value, str) or not _VERSION.fullmatch(value):
        raise AvtError("ARGS_INVALID", "versione non valida: da 1 a 100 caratteri tra lettere, cifre, "
                                       f"`.`, `+`, `_` e `-`, non {clip(value)}")
    return value


def _corrupt(where: str, why: str) -> AvtError:
    return AvtError("STATE_CORRUPT", f"{where} non è leggibile ({why}): non viene ricreato, va sistemato")


def _read_state(root: Path, rel: str) -> str | None:
    """Il testo di un file di stato, None se non c'è; un collegamento o un file enorme si rifiutano."""
    try:
        return inputs.read_text(root, rel, label=rel, missing_code="INPUT_NOT_FOUND",
                                errors="strict")[1]
    except AvtError as exc:
        if exc.code == "INPUT_NOT_FOUND":
            return None
        raise _corrupt(rel, exc.code) from None


# ---------------------------------------------------------------- artefatti

def _check_artifact(value) -> None:
    if (not isinstance(value, str) or not value.strip() or not value.isprintable()
            or len(value) > _MAX_ARTIFACT_CHARS):
        raise AvtError("ARGS_INVALID", "artefatto non valido: serve il percorso o il riferimento con "
                                       f"`sha256:`, al massimo {_MAX_ARTIFACT_CHARS} caratteri")


def _identify(root: Path, artifact: str) -> dict[str, str]:
    """`{artifact, digest}` di un file del progetto o di un'immagine `nome@sha256:…`. Un'etichetta come
    `app:1.4.0` si può riscrivere: si rifiuta."""
    _check_artifact(artifact)
    image = _IMAGE.fullmatch(artifact)
    if image:
        return {"artifact": artifact, "digest": image[1]}
    try:
        base, path = inputs.resolve(root, artifact, kind="file", label="--artifact",
                                    missing_code="INPUT_NOT_FOUND")
    except AvtError as exc:
        raise AvtError(exc.code, f"{exc.message}. Per un'immagine serve il riferimento con l'impronta: "
                                 "nome@sha256:…", status="fail") from None
    found = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            while chunk := handle.read(1024 * 1024):
                found.update(chunk)
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"--artifact illeggibile: {clip(artifact)} ({exc.strerror})",
                       status="fail") from None
    return {"artifact": path.relative_to(base).as_posix(), "digest": found.hexdigest()}


def identify(root: Path, artifacts: list[str]) -> list[dict[str, str]]:
    """Gli artefatti di un rilascio, uno per impronta."""
    if not artifacts or len(artifacts) > MAX_ARTIFACTS:
        raise AvtError("ARGS_INVALID", f"serve --artifact, da 1 a {MAX_ARTIFACTS} volte")
    found: dict[str, dict] = {}
    for item in artifacts:
        one = _identify(Path(root), item)
        found.setdefault(one["digest"], one)
    return list(found.values())


def release_digest(items: list[dict]) -> str:
    """L'impronta di un rilascio: quella del suo artefatto, o con più artefatti lo sha256 delle loro
    impronte ordinate, una per riga (senza a capo finale)."""
    digests = sorted({item["digest"] for item in items})
    return digests[0] if len(digests) == 1 else hashlib.sha256("\n".join(digests).encode("ascii")).hexdigest()


# ---------------------------------------------------------------- esiti dei controlli

def _folder(name: str) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name) or paths.is_reserved_name(name):
        raise AvtError("ARGS_INVALID", f"nome dell'esito non valido: {clip(name)}")
    return f".team-memory/stato/rilascio/{name}"


def platform_slug(platform: str | None) -> str:
    """La piattaforma in un nome di file: senza `-` nelle sue parti, due piattaforme non si confondono."""
    return "-" + platform.replace("/", "-") if platform else ""


def _stem(digest: str, platform: str | None) -> str:
    """Con la piattaforma si accorcia l'impronta, che dentro è intera: il percorso non deve allungarsi."""
    slug = platform_slug(platform)
    return digest[:max(16, FILE_DIGITS - len(slug))] + slug


def _outcome_rel(name: str, digest: str, platform: str | None = None) -> str:
    return f"{_folder(name)}/{_stem(digest, platform)}.json"


def _named(root: Path, name: str, artifact: str, status: str) -> dict[str, str]:
    """L'artefatto di un esito. Un backup vale per il suo nome, come un file sparito prima di un esito
    negativo: chi registra un errore non deve inciampare in un altro."""
    if name != RESTORE:
        try:
            return _identify(root, artifact)
        except AvtError as exc:
            if exc.status != "fail" or status == Status.PASS.value:
                raise
    return {"artifact": artifact, "digest": hashlib.sha256(str(artifact).encode("utf-8")).hexdigest()}


def write_outcome(root: Path, name: str, tool: str, version: str, artifact: str, status: Status | str,
                  platform: str | None = None, signer: dict[str, str] | None = None) -> Path:
    """Registra l'esito di `tool` per `artifact` alla `version`, al posto del precedente. Si scrive
    anche un esito negativo o `not_run`: altrimenti resterebbe valido quello vecchio. `platform` serve
    per gli esiti `PER_PLATFORM` di un'immagine, `signer` è l'identità verificata in una firma."""
    wanted = name in PER_PLATFORM and isinstance(artifact, str) and is_image(artifact)
    if wanted != (platform is not None) or wanted and not PLATFORM.fullmatch(platform):
        raise AvtError("ARGS_INVALID", f"esito {clip(name)}: la piattaforma serve per un'immagine, e solo per quella")
    return _write_outcome(root, name, tool, version, artifact, status,
                          {"platform": platform, "signer": signer})


def _write_outcome(root: Path, name: str, tool: str, version: str, artifact: str, status: Status | str,
                   more: dict) -> Path:
    try:
        value = Status(status).value
    except ValueError:
        raise AvtError("ARGS_INVALID", f"stato non valido: {clip(status)}") from None
    if not isinstance(tool, str) or not _NAME.fullmatch(tool):
        raise AvtError("ARGS_INVALID", f"nome dello strumento non valido: {clip(tool)}")
    check_version(version)
    root = Path(root)
    _folder(name)
    _check_artifact(artifact)
    found = _named(root, name, artifact, value)
    data = {"tool": tool, "version": version, "artifact": found["artifact"], "status": value,
            "at": clock.iso(clock.now()), "digest": found["digest"]}
    data.update({key: value for key, value in more.items() if value})
    rel = _outcome_rel(name, found["digest"], data.get("platform"))
    _read_state(root, rel)  # un collegamento in un segmento del percorso si rifiuta prima di scrivere
    try:
        atomic_write_text(root / rel, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except OSError as exc:
        with contextlib.suppress(OSError):  # un esito vecchio non deve sopravvivere a uno non scritto
            (root / rel).unlink()
        raise AvtError("STATE_WRITE_FAILED", f"esito `{name}` non registrato, il controllo non vale: {rel} non "
                       f"si può scrivere ({exc.strerror}). Su Windows può essere il percorso del progetto "
                       "troppo lungo") from None
    return root / rel


def write_outcomes(root: Path, name: str, version: str, items: list[dict], status: Status | str,
                   needs: list[dict] | None = None) -> None:
    """L'esito di un controllo che vale per tutti gli artefatti `items`, come li dà `identify`. Uno che
    non si può scrivere non lascia agli altri quello vecchio; un file cambiato nel frattempo non vale.
    `needs` sono i sì da cui dipende, `{approval, line}`: il cancello li ricontrolla."""
    failed = None
    for item in items:
        try:
            same = _named(Path(root), name, item["artifact"], "error")["digest"] == item["digest"]
            _write_outcome(root, name, TOOLS[name], version, item["artifact"], status if same else "error",
                           {"needs": needs})
        except AvtError as exc:
            failed = exc
    if failed:
        raise failed


def _is_signer(value) -> bool:
    return (isinstance(value, dict) and set(value) == {"identity", "issuer"}
            and all(isinstance(v, str) and v.strip() for v in value.values()))


def _load_outcome(root: Path, rel: str, digest: str | None = None) -> dict | None:
    text = _read_state(root, rel)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise _corrupt(rel, "JSON non valido") from None
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) for k in OUTCOME_KEYS):
        raise _corrupt(rel, f"servono {', '.join(OUTCOME_KEYS)}")
    if data["status"] not in [s.value for s in Status]:
        raise _corrupt(rel, "stato sconosciuto")
    platform, signed = data.get("platform"), data.get("signer")
    if platform is not None and not (isinstance(platform, str) and PLATFORM.fullmatch(platform)):
        raise _corrupt(rel, "piattaforma non valida")
    if signed is not None and not _is_signer(signed):
        raise _corrupt(rel, "firmatario non valido")
    if _stem(data["digest"], platform) != Path(rel).stem or digest is not None and data["digest"] != digest:
        raise _corrupt(rel, "è l'esito di un altro artefatto")
    try:
        clock.parse_iso(data["at"])
    except AvtError:
        raise _corrupt(rel, "data non valida") from None
    needs = data.get("needs", [])
    if not isinstance(needs, list) or not all(
            isinstance(n, dict) and set(n) == {"approval", "line"} and all(isinstance(v, str) for v in n.values())
            for n in needs):
        raise _corrupt(rel, "sì richiesti non validi")
    more = {"needs": needs, "platform": platform, "signer": signed}
    return {**{key: data[key] for key in OUTCOME_KEYS}, **{k: v for k, v in more.items() if v}}


def read_outcome(root: Path, name: str, artifact: str | None = None, platform: str | None = None) -> dict | None:
    """L'ultimo esito registrato con quel nome per `artifact` (e `platform`), o per qualunque artefatto se
    non è indicato; None se manca. Un file malformato è `STATE_CORRUPT`, mai un esito assente. A parità di
    data vince quello negativo."""
    root, folder = Path(root), _folder(name)
    if artifact is not None:
        digest = _identify(root, artifact)["digest"]
        return _load_outcome(root, _outcome_rel(name, digest, platform), digest)
    base = root / folder
    names = sorted(p.name for p in base.glob("*.json")) if base.is_dir() else []
    found = [_load_outcome(root, f"{folder}/{file}") for file in names]
    return max(filter(None, found), default=None,
               key=lambda o: (clock.parse_iso(o["at"]), o["status"] != Status.PASS.value))


def _outcome_problem(name: str, outcome: dict | None, version: str) -> tuple[bool, str] | None:
    """(l'esito manca, perché) se `outcome` non prova nulla per questo rilascio, altrimenti None."""
    if outcome is None:
        return True, "nessun esito registrato per questo contenuto"
    if outcome["tool"] != TOOLS[name]:
        return True, f"l'esito è di {clip(outcome['tool'])}, non di {TOOLS[name]}"
    if outcome["version"] == UNKNOWN_VERSION:
        return False, f"l'ultimo controllo si è fermato: `{outcome['status']}`"
    if outcome["version"] != version:
        return True, f"l'esito registrato è della versione {clip(outcome['version'])}, non {version}"
    if clock.parse_iso(outcome["at"]) > clock.now():
        return True, f"l'esito ha una data futura ({outcome['at']})"
    if outcome["status"] != Status.PASS.value:
        return False, f"esito `{outcome['status']}` di {TOOLS[name]}"
    return None


def require_backup(root: Path, version: str) -> None:
    """Una migrazione irreversibile vuole la prova di ripristino del backup: l'ultima registrata, di
    qualunque backup, deve essere riuscita per `version`."""
    problem = _outcome_problem(RESTORE, read_outcome(root, RESTORE), version)
    if problem:
        raise AvtError("BACKUP_NOT_VERIFIED", f"serve la prova di ripristino del backup (`{RESTORE}`) riuscita per "
                       f"la versione {version}: {problem[1]}", status="fail")


# ---------------------------------------------------------------- `release` in project.yaml

def _declared(project: dict, key: str):
    """La voce `key` di `release`, None se non c'è."""
    section = project.get("release")
    if section is None:
        return None
    if not isinstance(section, dict):
        raise AvtError("CONFIG_INVALID", "release deve essere una mappa: platforms, signer, non_production")
    return section.get(key)


def is_image(artifact: str) -> bool:
    return bool(_IMAGE.fullmatch(artifact))


def platforms(project: dict) -> list[str] | None:
    """`release.platforms`: le piattaforme che si rilasciano, None se non sono dichiarate."""
    raw = _declared(project, "platforms")
    if raw is None:
        return None
    if not isinstance(raw, list) or not raw or not all(isinstance(p, str) and PLATFORM.fullmatch(p) for p in raw):
        raise AvtError("CONFIG_INVALID", "release.platforms deve essere una lista non vuota di sistema/architettura in "
                                         "minuscolo, per esempio [linux/amd64, linux/arm64]")
    return list(dict.fromkeys(raw))


def signer(project: dict, version: str) -> dict[str, str] | None:
    """`release.signer`: chi deve aver firmato gli artefatti di `version`, None se non è dichiarato. Il solo
    segnaposto è `{version}` nell'identità, che di solito contiene il tag."""
    raw = _declared(project, "signer")
    if raw is not None and not _is_signer(raw):
        raise AvtError("CONFIG_INVALID", "release.signer deve essere {identity, issuer}: due testi non vuoti")
    return raw and {**raw, "identity": raw["identity"].replace("{version}", version)}


def _declared_tests(project: dict) -> list[str]:
    """`release.non_production`: gli ambienti di prova con un nome che non lo dice."""
    raw = _declared(project, "non_production")
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(name, str) for name in raw):
        raise AvtError("CONFIG_INVALID", "release.non_production deve essere una lista di nomi di environments")
    for name in raw:
        if checks_target.looks_like_production(name) and _PRODUCTION_WORD.search(name.casefold()):
            raise AvtError("CONFIG_INVALID", f"release.non_production: {clip(name)} si chiama come la "
                                             "produzione: cambia il nome dell'ambiente")
    return raw


def production_names(project: dict) -> list[str]:
    """Gli ambienti che per nome sono la produzione. Nel dubbio lo sono: ne resta fuori solo chi ha un
    nome dell'elenco chiuso `_TEST_ENV` o sta in `release.non_production`."""
    envs, declared = project.get("environments"), _declared_tests(project)

    def is_test(name) -> bool:
        match = _TEST_ENV.fullmatch(str(name).strip().casefold())
        return name in declared or bool(match) and not checks_target.looks_like_production(match[1])
    return [str(name) for name in envs if not is_test(name)] if isinstance(envs, dict) else []


def _address(envs: dict, name: str) -> tuple[str, str, int] | None:
    """Schema, host e porta di un ambiente; None se non ha ancora un indirizzo. Uno illeggibile non
    permette di escludere la produzione."""
    value = next((v for k, v in envs.items() if str(k) == name), None)
    if value is None or value == "":
        return None
    endpoint, reason = checks_target.read_endpoint(value)
    if endpoint is None:
        raise AvtError("TARGET_NOT_ALLOWED", f"l'URL di {clip(name)} non è leggibile, impossibile "
                                             f"escludere la produzione: {reason}", status="fail")
    return endpoint


def is_production(project: dict, env: str) -> bool:
    """`env` è la produzione: per nome, o perché ha lo stesso host e porta di una produzione. Un ambiente
    che non sta in `environments` è `ARGS_INVALID`."""
    envs = project.get("environments")
    odd = [name for name in envs if not isinstance(name, str)] if isinstance(envs, dict) else []
    if odd:
        raise AvtError("CONFIG_INVALID", f"environments: il nome {clip(str(odd[0]))} non è testo: scrivilo "
                                         "tra virgolette")
    if not isinstance(env, str) or not isinstance(envs, dict) or env not in envs:
        known = ", ".join(map(str, envs)) if isinstance(envs, dict) else "nessuno"
        raise AvtError("ARGS_INVALID", f"Ambiente sconosciuto: {clip(env)} (environments: {clip(known)})")
    names = production_names(project)
    if env in names:
        return True
    mine = _address(envs, env)
    others = [_address(envs, name) for name in names]
    return mine is not None and any(o is not None and checks_target.same_service(mine, o) for o in others)


def _same_service(project: dict, one: str, two: str) -> bool:
    envs = project["environments"]
    if one == two:
        return True
    a, b = _address(envs, one), _address(envs, two)
    return a is not None and b is not None and checks_target.same_service(a, b)


# ---------------------------------------------------------------- il sì dell'utente

def deploy_line(version: str, digest: str, env: str | None = None) -> str:
    """La riga che la domanda deve contenere, da sola, perché il sì valga per questo rilascio."""
    return f"deploy production: {version}" + (f" {env}" if env else "") + f" sha256:{digest}"


def approval_line(project: dict, env: str, version: str, items: list[dict]) -> str:
    """La riga per rilasciare `version` in `env` con gli artefatti `items`: il sì è per quei byte, una
    ricostruzione ne vuole un altro. Con più ambienti di produzione dice anche quale."""
    several = len({*production_names(project), env}) > 1
    if several and not (env.isprintable() and re.fullmatch(r"\S{1,100}", env)):
        raise AvtError("CONFIG_INVALID", f"environments: {clip(env)} non può stare nella riga "
                                         "dell'approvazione: serve un nome senza spazi")
    return deploy_line(version, release_digest(items), env if several else None)


def line_forms(env: str, version: str, items: list[dict]) -> list[str]:
    """Le due forme della riga per questo rilascio, senza e con l'ambiente."""
    return [deploy_line(version, release_digest(items), name) for name in (None, env)]


def _require_production_yes(root: Path, approval: str | None, line: str, log: list[dict]) -> None:
    """Solleva se `approval` non è il sì dell'utente a questa riga, se è già servito o se non vale più.
    Vale un'`action` o l'`approval` del rilascio: solo in quella `approvals.create` ammette la riga."""
    if not approval:
        raise AvtError("APPROVAL_NOT_FOUND", f"in produzione serve --approval APR-n, con la riga `{line}` "
                                             "nella domanda", status="fail")
    if approvals.missing_lines(root, approval, [line], ("action", "approval")):
        raise AvtError("APPROVAL_MISMATCH", f"{approval} non autorizza questo rilascio: la domanda non "
                       f"contiene, da sola su una riga, `{line}`", status="fail")
    _require_unspent(root, approval, log)
    _require_current(root, approval, approvals.asks_production)


def require_migration_yes(root: Path, approval: str, line: str, log: list[dict] | None = None) -> None:
    """Come per la produzione, il sì a una migrazione irreversibile: un'`action` a parte con la riga.
    Controllarlo non lo consuma, lo consuma il rilascio che parte."""
    if approvals.missing_lines(root, approval, [line]):
        raise AvtError("APPROVAL_MISMATCH", "la domanda non contiene la riga", status="fail")
    if approvals.asks_deploy(root, approval):
        raise AvtError("APPROVAL_MISMATCH", "la stessa domanda chiede anche il rilascio: servono due sì "
                                            "separati", status="fail")
    _require_unspent(root, approval, _read_log(root) if log is None else log)
    _require_current(root, approval,
                     lambda meta: meta.get("kind") == "action" and line in approvals.question_lines(meta))


def _require_unspent(root: Path, approval: str, log: list[dict]) -> None:
    """Il sì non è ancora servito, né secondo la voce né secondo il registro."""
    if approvals.used(root, approval) or any(
            row["event"] == "start" and approval in (row["approval"], *row["migrations"]) for row in log):
        raise AvtError("APPROVAL_STALE", f"{approval} è già servita per un rilascio: un sì vale una "
                                         "volta sola", status="fail")


def _require_current(root: Path, approval: str, counts: Callable[[dict], bool]) -> None:
    """Il sì è del flusso corrente e nessuna richiesta successiva che `counts` è stata respinta o
    attende risposta."""
    since = flows.run_start(root)
    if since is None:
        raise AvtError("FLOW_NOT_RECORDED", f"nessun flusso registrato, impossibile dire se {approval} è di "
                       "adesso: registra il flusso con flow-profile.py, poi serve un sì nuovo", status="fail")
    asked = approvals.of_run(root, since)
    if approval not in [meta["id"] for meta in asked]:
        raise AvtError("APPROVAL_STALE", f"{approval} è di un flusso precedente: serve un sì nuovo",
                       status="fail")
    valid = approvals.granted(root, asked, counts, clock.now(), exact=True)
    if approval not in [meta["id"] for meta in valid]:
        raise AvtError("APPROVAL_STALE", f"dopo {approval} una richiesta per la stessa cosa è stata respinta o "
                       "attende risposta: il sì di prima non vale più", status="fail")


# ---------------------------------------------------------------- registro

def _valid_artifacts(value) -> bool:
    return isinstance(value, list) and bool(value) and all(
        isinstance(item, dict) and isinstance(item.get("artifact"), str)
        and isinstance(item.get("digest"), str) and _DIGEST.fullmatch(item["digest"]) for item in value)


def _valid_row(row) -> bool:
    if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("env", "version", "at")):
        return False
    try:
        clock.parse_iso(row["at"])
    except AvtError:
        return False
    if row.get("event") == "start":
        return (isinstance(row.get("production"), bool) and "approval" in row
                and (row["approval"] is None or isinstance(row["approval"], str))
                and (row.get("approval_line") is None or isinstance(row["approval_line"], str))
                and isinstance(row.get("migrations"), list)
                and all(isinstance(item, str) for item in row["migrations"])
                and _valid_artifacts(row.get("artifacts")))
    return row.get("event") == "finish" and row.get("result") in RESULTS


def _read_log(root: Path) -> list[dict]:
    """Le righe del registro. Una riga illeggibile ferma: potrebbe nascondere un sì già usato."""
    rows = []
    for number, line in enumerate((_read_state(root, LOG) or "").split("\n"), start=1):
        if line.strip():
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                row = None
            if not _valid_row(row):
                raise _corrupt(LOG, f"riga {number}")
            rows.append(row)
    return rows


def _releases(log: list[dict]) -> list[dict]:
    """Gli avvii in ordine, ognuno con la sua fine: `result` e `finished_at` None se non concluso. Un
    `rolled-back` dopo la fine `ok` cambia l'esito dell'ultimo avvio di quell'ambiente."""
    out, last = [], {}
    for row in log:
        if row["event"] == "start":
            item = {key: row[key] for key in ("env", "version", "production", "approval", "migrations",
                                              "artifacts", "at")}
            item.update(approval_line=row.get("approval_line"), result=None, finished_at=None, ends=[])
            out.append(item)
            last[row["env"]] = item
        elif row["env"] in last and (last[row["env"]]["result"] is None or _undoes(row, last[row["env"]])):
            last[row["env"]].update(result=row["result"], finished_at=row["at"])
            last[row["env"]]["ends"].append(row["at"])
    return out


def _undoes(row: dict, release: dict) -> bool:
    """La riga toglie una versione già rilasciata bene."""
    return row["result"] == "rolled-back" and release["result"] == "ok" and row["version"] == release["version"]


def _open(log: list[dict]) -> dict[str, dict]:
    """Ambiente -> avvio non ancora concluso."""
    last = {item["env"]: item for item in _releases(log)}
    return {env: item for env, item in last.items() if item["result"] is None}


def _append(root: Path, log: list[dict], row: dict) -> dict:
    atomic_write_text(root / LOG, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (*log, row)))
    return row


def _lock(root: Path):
    paths.area_path(root, "stato", create=True)
    return file_lock(root / LOG)


def releases(root: Path) -> list[dict] | None:
    """Tutti i rilasci registrati, in ordine: `{env, version, production, approval, approval_line,
    artifacts, at, migrations, result, finished_at, ends}`; `ends` sono le ore della fine e di un
    ritorno indietro successivo. None se il registro non c'è."""
    root = Path(root)
    return None if _read_state(root, LOG) is None else _releases(_read_log(root))


def open_releases(root: Path) -> list[dict]:
    """Gli avvii senza `finish`, anche di ambienti non più dichiarati: `{env, version, at, production}`."""
    return [{key: item[key] for key in ("env", "version", "at", "production")}
            for item in releases(root) or [] if item["result"] is None]


def production_releases(root: Path) -> list[dict] | None:
    """Come `releases`, solo quelli in produzione."""
    found = releases(root)
    return None if found is None else [item for item in found if item["production"]]


def deployed(root: Path, env: str) -> dict | None:
    """Il rilascio che secondo il registro sta in `env`: l'ultimo avviato, se si è concluso bene."""
    found = [item for item in releases(root) or [] if item["env"] == env]
    return found[-1] if found and found[-1]["result"] == "ok" else None


def in_production(root: Path, env: str | None = None) -> tuple[dict | None, str | None]:
    """(rilascio in produzione non concluso, versione che c'era prima secondo il registro). Il primo è
    None anche se ce n'è più di uno e `env` non dice quale."""
    found = production_releases(root) or []
    running = [r for r in found if r["result"] is None and env in (None, r["env"])]
    if len(running) != 1:
        return None, None
    before = [r["version"] for r in found if r["env"] == running[0]["env"] and r["result"] == "ok"]
    return running[0], before[-1] if before else None


def starts(root: Path, env: str, version: str) -> list[tuple[datetime, set[str]]]:
    """Gli avvii di `version` in `env`, in ordine: (ora, impronte degli artefatti)."""
    return [(clock.parse_iso(r["at"]), digests(r["artifacts"])) for r in releases(root) or []
            if (r["env"], r["version"]) == (env, version)]


# ---------------------------------------------------------------- il cancello

SIGNER_HELP = ("dichiara in project.yaml chi deve firmare, `release.signer: {identity, issuer}`: senza, una firma "
               "valida non dice di chi è")
PLATFORMS_HELP = ("dichiara in project.yaml le piattaforme che rilasci, `release.platforms: [linux/amd64]`: ognuna "
                  "contiene pacchetti diversi e vuole i suoi controlli")


def digests(artifacts: list[dict]) -> set[str]:
    return {item["digest"] for item in artifacts}


def _staging_problem(log: list[dict], version: str, artifacts: list[dict]) -> str | None:
    """Perché il registro non dice che questo stesso rilascio è andato bene in staging."""
    tried = [r for r in _releases(log) if r["env"] == STAGING and r["version"] == version]
    if not tried:
        return f"{version} non è mai stata rilasciata in `{STAGING}`"
    if tried[-1]["result"] != "ok":
        return (f"l'ultimo rilascio di {version} in `{STAGING}` "
                + ("non è concluso" if tried[-1]["result"] is None else f"è finito `{tried[-1]['result']}`"))
    if digests(tried[-1]["artifacts"]) != digests(artifacts):
        return f"in `{STAGING}` {version} è stata provata con altri artefatti"
    return None


def _stale_smoke(log: list[dict], version: str, outcome: dict) -> str | None:
    """Il controllo di salute guarda ciò che c'è in quel momento: vale solo dopo l'ultimo rilascio della
    versione in staging."""
    ended = [r["finished_at"] for r in _releases(log)
             if (r["env"], r["version"], r["result"]) == (STAGING, version, "ok")]
    if not ended or clock.parse_iso(outcome["at"]) >= clock.parse_iso(ended[-1]):
        return None
    return (f"il controllo è delle {outcome['at']}, prima della fine dell'ultimo rilascio in `{STAGING}` "
            f"({ended[-1]}): ripeti health-check.py")


def _gate(root: Path, env: str, version: str, items: list[dict], approval: str | None,
          log: list[dict]) -> tuple[list[Detail], dict]:
    """Tutto ciò che manca per rilasciare `version` in `env`. Non rifà i controlli: legge gli esiti."""
    project = config.load_project(root)
    production = is_production(project, env)
    if approval and not production:
        raise AvtError("ARGS_INVALID", "--approval vale solo per la produzione")
    details: list[Detail] = []
    checks: dict[str, str] = {}
    declared, images = signer(project, version), any(is_image(item["artifact"]) for item in items)
    wanted = platforms(project) if images else None
    if images and wanted is None:
        details.append(Detail("PLATFORMS_NOT_DECLARED", "error", PLATFORMS_HELP, "release.platforms"))
    if declared is None:
        details.append(Detail("SIGNER_NOT_DECLARED", "error", SIGNER_HELP, "release.signer"))
    migrations: dict[str, None] = {}  # insieme ordinato

    def verdict(name: str, found: list[Detail]) -> None:
        checks[name] = "fail" if found or name == "signature" and declared is None or (
            name in PER_PLATFORM and images and wanted is None) else "pass"
        details.extend(found)
    for name in OUTCOMES if production else BEFORE_STAGING:
        found, needs = [], {}
        each = [(item, platform) for item in items for platform in (
            wanted or [] if name in PER_PLATFORM and is_image(item["artifact"]) else [None])]
        for item, platform in each:
            outcome = _load_outcome(root, _outcome_rel(name, item["digest"], platform), item["digest"])
            needs.update({(n["approval"], n["line"]): None for n in (outcome or {}).get("needs", [])})
            problem = _outcome_problem(name, outcome, version)
            if name == "signature" and not problem and declared is not None and outcome.get("signer") != declared:
                problem = True, "la firma verificata non è del firmatario dichiarato in release.signer"
            stale = _stale_smoke(log, version, outcome) if name == "smoke" and not problem else None
            if stale:
                problem = False, stale
            if problem:
                found.append(Detail(OUTCOMES[name][0 if problem[0] else 1], "error",
                                    f"{name}{f' {platform}' if platform else ''}: {problem[1]}",
                                    clip(item["artifact"])))
        if needs:  # sì e prova del backup sono di quando si è controllato il piano: si riguardano
            try:
                require_backup(root, version)
            except AvtError as exc:
                if exc.status != "fail":
                    raise
                found.append(Detail(exc.code, "error", exc.message, RESTORE))
        for apr, line in needs:
            migrations[apr] = None
            try:
                require_migration_yes(root, apr, line, log)
            except AvtError as exc:
                if exc.status != "fail":
                    raise
                found.append(Detail("MIGRATION_APPROVAL_MISSING", "error", f"`{clip(line)}`: {exc.code}: "
                                    f"{exc.message}", clip(apr)))
        verdict(name, found)
    if production:
        why = _staging_problem(log, version, items)
        verdict(STAGING, [Detail("VERSION_NOT_DEPLOYED", "error", why, STAGING)] if why else [])
    envs = project["environments"]
    details.extend(
        Detail("RELEASE_OPEN", "error", f"il rilascio di {clip(item['version'])} ({item['at']}) non è concluso: "
               f"registra prima `finish --env {clip(name)}`", clip(name))
        # un ambiente che non è più dichiarato può essere questo, con un altro nome
        for name, item in _open(log).items() if name not in envs or _same_service(project, name, env))
    extra = {"env": env, "version": version, "production": production, "artifacts": items, "checks": checks,
             "migrations": list(migrations), "signer": declared, "platforms": wanted}
    if production:
        line = extra["approval_line"] = approval_line(project, env, version, items)
        try:
            _require_production_yes(root, approval, line, log)
            verdict("approval", [])
        except AvtError as exc:
            if exc.status != "fail":  # git assente o registro illeggibile: non è un no dell'utente
                raise
            verdict("approval", [Detail("PROD_APPROVAL_MISSING", "error", f"{exc.code}: {exc.message}",
                                        approval and clip(approval))])
    return details, extra


def checklist(root: Path, env: str, version: str, artifacts: list[str],
              approval: str | None = None) -> tuple[list[Detail], dict]:
    """L'anteprima del cancello: gli stessi rilievi di `start`, senza registrare nulla."""
    root = Path(root)
    check_version(version)
    return _gate(root, env, version, identify(root, artifacts), approval, _read_log(root))


def start(root: Path, env: str, version: str, artifacts: list[str],
          approval: str | None = None) -> tuple[list[Detail], dict]:
    """Ripete il cancello sotto il blocco del registro. Se non manca nulla registra l'avvio, con gli
    artefatti e le loro impronte, in `extra["release"]`; altrimenti non scrive niente."""
    root = Path(root)
    check_version(version)
    items = identify(root, artifacts)  # prima del blocco, che scade: un artefatto grande si legge piano
    with _lock(root):
        log = _read_log(root)
        details, extra = _gate(root, env, version, items, approval, log)
        if not details:
            at = clock.iso(clock.now())
            # prima i sì: se poi la scrittura fallisce sono spesi, mai usati due volte
            for apr in filter(None, (approval, *extra["migrations"])):
                approvals.mark_used(root, apr, f"{version} in {env}, {at}")
            extra["release"] = _append(root, log, {
                "event": "start", "env": env, "version": version, "production": extra["production"],
                "approval": approval or None, "approval_line": extra.get("approval_line"),
                "migrations": extra["migrations"],
                "artifacts": extra["artifacts"], "at": at})
    return details, extra


def finish(root: Path, result: str, env: str | None = None) -> dict:
    """Registra la fine del rilascio in corso; `env` serve solo se ce n'è più di uno. Senza rilasci in
    corso, `rolled-back` toglie l'ultima versione rilasciata bene: non vuole un sì e non apre nulla."""
    root = Path(root)
    if result not in RESULTS:
        raise AvtError("ARGS_INVALID", f"esito non valido: {clip(result)} (attesi: {', '.join(RESULTS)})")
    with _lock(root):
        log = _read_log(root)
        known = {item["env"]: item for item in _releases(log) if env in (None, item["env"])}
        found_in = {name: item for name, item in known.items() if item["result"] is None}
        what = "rilasci in corso"
        if not found_in and result == "rolled-back":
            found_in = {name: item for name, item in known.items() if item["result"] == "ok"}
            what = "ambienti da cui togliere l'ultima versione"
        if len(found_in) > 1:
            raise AvtError("ARGS_INVALID", f"più {what} ({clip(', '.join(found_in))}): indica --env")
        found = next(iter(found_in.values()), None)
        if found is None:
            raise AvtError("RELEASE_NOT_OPEN", "nessun rilascio in corso"
                           + (f" in {clip(env)}" if env else "")
                           + (", e l'ultimo non è concluso `ok`" if result == "rolled-back" else ""),
                           status="fail")
        return _append(root, log, {"event": "finish", "env": found["env"], "version": found["version"],
                                   "result": result, "at": clock.iso(clock.now())})
