"""SBOM di un artefatto con syft e vulnerabilità dei suoi componenti con osv-scanner (piano 2D, P10).

Un artefatto è un file del progetto o un'immagine indicata con la sua impronta. L'SBOM si salva con
l'impronta dell'artefatto nel nome: se l'artefatto cambia, quello vecchio non vale più. Accanto si salva
l'impronta dell'SBOM: se qualcuno lo modifica dopo, la scansione lo rifiuta. Gli strumenti
girano in una cartella temporanea: una loro configurazione nel progetto (`.syft.yaml`,
`osv-scanner.toml`) potrebbe escludere componenti o vulnerabilità senza che si veda.

Un inventario vuoto, un componente che il database non può conoscere, la rete o il database assenti
sono `not_run`. Formati e opzioni seguono la documentazione degli strumenti: non sono stati provati
con i programmi veri, quindi ciò che non ha la forma attesa non è mai un esito positivo."""

import hashlib
import json
import math
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from avt import advisories, config, inputs, pkgtools, releases, tools
from avt.errors import AvtError
from avt.locking import atomic_write_text
from avt.result import Detail, Status
from avt.text import cap_details, clip

FOLDER = ".team-memory/stato/sbom"
DIGEST_SUFFIX = ".sha256"  # accanto all'SBOM: la sua impronta alla generazione
FORMATS = {"cyclonedx": ("cyclonedx-json", ".cdx.json"), "spdx": ("spdx-json", ".spdx.json")}
TIMEOUT_S = 900.0
MAX_SBOM_BYTES = 50 * 1024 * 1024
MAX_COMPONENTS = 200_000
BLOCKING_SEVERITY = 7.0  # CVSS: da qui in su, o senza punteggio, blocca
# tipi di purl che OSV conosce: degli altri non può dire nulla
_OSV_TYPES = {"npm", "pypi", "golang", "cargo", "maven", "nuget", "gem", "composer", "hex", "pub", "deb",
              "apk", "rpm", "conan", "cran", "hackage", "swift"}
# distribuzioni coperte da OSV: ecosistemi di https://ossf.github.io/osv-schema/ con lo spazio dei nomi
# che osv.dev e osv-scalibr danno al purl; `rocky`, `sles` e
# `azurelinux` sono i nomi delle distribuzioni stesse, che syft copia nel purl
_DISTRIBUTIONS = {
    "deb": {"debian", "ubuntu", "echo"},
    "apk": {"alpine", "alpaquita", "bellsoft-hardened-containers", "chainguard", "cleanstart", "minimos", "wolfi"},
    "rpm": {"almalinux", "azure-linux", "azurelinux", "mageia", "openeuler", "opensuse", "redhat", "rocky",
            "rocky-linux", "sles", "suse"}}
_NOT_PACKAGES = {"file", "operating-system"}
_IMAGE = re.compile(r"[a-z0-9][a-z0-9._/:-]{0,300}@sha256:([0-9a-f]{64})")
_PURL = re.compile(r"pkg:([A-Za-z0-9.+-]+)/([^@?#\s]+)(?:@([^?#\s]+))?[^\s]*")
_NO_DATABASE = re.compile(r"offline version of the osv database|could not load .{0,60}\bdb\b"
                          r"|unable to fetch .{0,20}osv database|local[ -]database", re.I)
_FILTERED = re.compile(r"filtered (\d{1,9}) [^\n]{0,60}package", re.I)
# la coda del nome di un SBOM di `sbom.py` per un'immagine: impronta, piattaforma, formato
_OF_PLATFORM = re.compile(r"-[0-9a-f]{16}-([a-z0-9]{1,20})-([a-z0-9_]{1,20})(?:-([a-z0-9]{1,10}))?"
                          r"\.(?:cdx|spdx)\.json$")
_OF_FILE = re.compile(r"-[0-9a-f]{16}\.(?:cdx|spdx)\.json$")
_COUNT = re.compile(r"found (\d{1,9}) packages?", re.I)
_ERRORS = {"TOOL_ERROR", "TOOL_TIMEOUT", "SBOM_FAILED"}
_NOT_RUN = {"TOOL_NOT_INSTALLED", "REGISTRY_UNREACHABLE", "NO_PACKAGE_SOURCES", "SBOM_EMPTY",
            "COMPONENT_NOT_CHECKED", "VULN_DB_UNAVAILABLE"}
Answer = tuple[Status, list[Detail], dict]


# ---------------------------------------------------------------- comuni ai controlli dell'artefatto

@dataclass
class Artifact:
    ref: str  # come va scritto negli esiti: percorso con `/` dalla radice, o immagine con impronta
    digest: str
    path: Path | None  # None per un'immagine


def artifact_of(root: Path, arg: str) -> Artifact:
    """Un file del progetto o `nome@sha256:...`. Un'etichetta come `app:1.4.0` si può riscrivere: no."""
    image = _IMAGE.fullmatch(arg)
    if image:
        return Artifact(arg, image[1], None)
    try:
        base, path = inputs.resolve(root, arg, kind="file", label="--artifact",
                                    missing_code="INPUT_NOT_FOUND")
        with open(path, "rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest() if hasattr(
                hashlib, "file_digest") else _digest(handle)
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"--artifact illeggibile: {clip(arg)} ({exc.strerror})",
                       status="fail") from None
    except AvtError as exc:
        raise AvtError(exc.code, f"{exc.message}. Un'immagine si indica con l'impronta: "
                                 "nome@sha256:…", status=exc.status) from None
    return Artifact(path.relative_to(base).as_posix(), digest, path)


def _digest(handle) -> str:  # Python 3.10
    found = hashlib.sha256()
    while chunk := handle.read(1024 * 1024):
        found.update(chunk)
    return found.hexdigest()


def fault(run: tools.ToolRun, name: str, timeout_s: float = TIMEOUT_S) -> Detail | None:
    """Lo strumento non ha dato una risposta: assente, scaduto, interrotto o senza rete."""
    detail = pkgtools.broken(run, name, None, timeout_s)
    if detail is not None and detail.code == "REGISTRY_UNREACHABLE":
        return replace(detail, message=f"{name}: rete non raggiungibile, controllo non eseguito")
    return detail


def verdict(details: list[Detail]) -> Status:
    errors = {d.code for d in details if d.severity == "error"}
    if errors - _ERRORS:
        return Status.FAIL
    if errors:
        return Status.ERROR
    return Status.NOT_RUN if any(d.code in _NOT_RUN for d in details) else Status.PASS


def check_same(root: Path, artifact: Artifact) -> None:
    """Solleva se il file non è più quello di cui si è calcolata l'impronta prima del controllo: non si
    sa quale dei due lo strumento abbia letto."""
    if artifact.path is None:
        return
    try:
        same = artifact_of(root, artifact.ref).digest == artifact.digest
    except AvtError:  # sparito o illeggibile
        same = False
    if not same:
        raise AvtError("INPUT_UNREADABLE", f"{clip(artifact.ref)} è cambiato durante il controllo: l'esito non "
                                           "vale e non si registra, ripeti a compilazione finita")


def recorded(root: Path, name: str, tool: str, version: str | None, artifact: Artifact | str | None,
             work: Callable[[], Answer], **facts) -> Answer:
    """L'esito di `work`, registrato per la checklist se c'è una versione. Si registra anche quando il
    controllo si ferma: altrimenti resterebbe valido un esito vecchio. Non si registra se l'`Artifact` è
    cambiato nel frattempo; un testo, come il nome di un backup, non si confronta. `facts` sono
    `platform` e `signer` di `releases.write_outcome`."""
    if version is not None:
        releases.check_version(version)
    status = Status.ERROR
    try:
        answer = work()
        status = answer[0]
        return answer
    except AvtError as exc:
        status = Status(exc.status)
        raise
    finally:
        if isinstance(artifact, Artifact):
            check_same(root, artifact)
            artifact = artifact.ref
        if version is not None:
            releases.write_outcome(root, name, tool, version, artifact, status, **facts)


# ---------------------------------------------------------------- lettura di un SBOM

@dataclass(frozen=True)
class Component:
    name: str
    purl: str
    checkable: bool  # OSV può cercarlo: tipo e distribuzione conosciuti, versione scritta


def _component(name, purl) -> Component:
    purl = purl if isinstance(purl, str) else ""
    match = _PURL.fullmatch(purl) if len(purl) <= 2000 else None
    kind = match[1].lower() if match else ""
    known = kind in _OSV_TYPES and bool(match[3])
    if known and kind in _DISTRIBUTIONS:
        space, slash, _ = match[2].lower().partition("/")
        known = bool(slash) and space in _DISTRIBUTIONS[kind]
    return Component(clip(name) if isinstance(name, str) else "?", purl, known)


def _spdx_purl(package: dict):
    refs = package.get("externalRefs") or []
    if not isinstance(refs, list):
        raise ValueError("externalRefs non è un elenco")
    return next((r.get("referenceLocator") for r in refs
                 if isinstance(r, dict) and r.get("referenceType") == "purl"), None)


def components(data) -> list[Component]:
    """I pacchetti di un SBOM CycloneDX o SPDX in JSON; `ValueError` se non è un SBOM."""
    if not isinstance(data, dict):
        raise ValueError("serve un oggetto JSON")
    found = []
    if data.get("bomFormat") == "CycloneDX":
        pending = [data.get("components") or []]
        while pending:
            items = pending.pop()
            if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
                raise ValueError("`components` non è un elenco di componenti")
            for item in items:
                if item.get("components"):
                    pending.append(item["components"])
                if item.get("type") not in _NOT_PACKAGES:
                    found.append(_component(item.get("name"), item.get("purl")))
            if len(found) > MAX_COMPONENTS:
                raise ValueError(f"oltre {MAX_COMPONENTS} componenti")
        return found
    if not isinstance(data.get("spdxVersion"), str):
        raise ValueError("non è un SBOM CycloneDX o SPDX in JSON")
    packages = data.get("packages") or []
    if (not isinstance(packages, list) or len(packages) > MAX_COMPONENTS
            or not all(isinstance(p, dict) for p in packages)):
        raise ValueError(f"`packages` non è un elenco di al massimo {MAX_COMPONENTS} pacchetti")
    # il pacchetto radice descrive l'artefatto stesso: non è un componente
    return [_component(p.get("name"), _spdx_purl(p)) for p in packages
            if not str(p.get("SPDXID", "")).startswith("SPDXRef-DocumentRoot")]


def _parse(text: str) -> list[Component]:
    try:
        return components(json.loads(text))
    except RecursionError:
        raise ValueError("troppi livelli") from None


def _read(path: Path) -> str:
    with open(path, "rb") as handle:
        data = handle.read(MAX_SBOM_BYTES + 1)
    if len(data) > MAX_SBOM_BYTES:
        raise ValueError(f"supera {MAX_SBOM_BYTES} byte")
    return data.decode("utf-8")


_EMPTY = Detail("SBOM_EMPTY", "warning", "nessun pacchetto nell'SBOM: non si sa che cosa contiene "
                "l'artefatto, non che è privo di dipendenze")


# ---------------------------------------------------------------- generazione

def sbom_path(artifact: Artifact, fmt: str, platform: str | None = None) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]", "-", artifact.ref.split("@")[0].rsplit("/", 1)[-1])[:80]
    return (f"{FOLDER}/{name.strip('.') or 'artefatto'}-{artifact.digest[:16]}"
            f"{releases.platform_slug(platform)}{FORMATS[fmt][1]}")


def _platform_of(name: str) -> str | None:
    """La piattaforma nel nome di un SBOM; che sia quella vera lo dice l'impronta scritta accanto."""
    match = None if _OF_FILE.search(name) else _OF_PLATFORM.search(name)
    return "/".join(filter(None, match.groups())) if match else None


def _fingerprint(text: str, platform: str | None) -> str:
    """L'impronta di un SBOM e della sua piattaforma: chi rinomina i due file non la cambia."""
    return hashlib.sha256((f"{platform}\n" if platform else "").encode() + text.encode("utf-8")).hexdigest()


def generate(root: Path, artifact: str, fmt: str = "cyclonedx", version: str | None = None,
             platform: str | None = None) -> Answer:
    """`sbom.py`: l'SBOM di `artifact`, salvato in `stato/sbom/`. Con `version` registra `sbom`. Di
    un'immagine si dice la piattaforma: di quelle multi-architettura syft ne sceglie una da solo."""
    root = Path(root)
    ref = artifact_of(root, artifact)
    if (platform is None) != (ref.path is not None):
        raise AvtError("ARGS_INVALID", "--platform serve per un'immagine, per esempio linux/amd64, e non si usa "
                                       "per un file")
    if platform is not None and not releases.PLATFORM.fullmatch(platform):
        raise AvtError("ARGS_INVALID", "--platform: scrivi sistema/architettura in minuscolo, per esempio "
                                       "linux/amd64 o linux/arm/v7")
    return recorded(root, "sbom", "syft", version, ref, lambda: _generate(root, ref, fmt, platform),
                    platform=platform)


def _generate(root: Path, artifact: Artifact, fmt: str, platform: str | None) -> Answer:
    command = tools.plain_command("syft", config.load_project(root), root)
    # SYFT_* cambia che cosa si cerca o si esclude; le credenziali dei registri restano a Docker
    env: dict = {name: None for name in os.environ if name.upper().startswith("SYFT_")}
    env["SYFT_CHECK_FOR_APP_UPDATE"] = "false"
    source = f"file:{artifact.path}" if artifact.path else f"registry:{artifact.ref}"
    extra = {"artifact": clip(artifact.ref, 500), "sha256": artifact.digest, "components": 0}

    if platform:
        extra["platform"] = platform

    def failed(reason: str) -> Answer:
        return Status.ERROR, [Detail("SBOM_FAILED", "error", f"syft: {reason}")], extra

    with tempfile.TemporaryDirectory(prefix="avt-sbom-", ignore_cleanup_errors=True) as temp:
        work = Path(temp)
        run = tools.run([*command, "scan", source, "-o", f"{FORMATS[fmt][0]}=sbom.json",
                         *(["--platform", platform] if platform else [])], work, TIMEOUT_S, env)
        detail = fault(run, "syft")
        if detail is not None:
            return verdict([detail]), [detail], extra
        if run.returncode:
            return failed(f"uscita {run.returncode}: {pkgtools.tail(run)}")
        try:
            text = _read(work / "sbom.json")
            found = _parse(text)
        except (OSError, ValueError) as exc:  # anche JSON o UTF-8 non validi
            return failed(f"SBOM assente o non leggibile ({clip(_why(exc))})")
    if not found:
        return Status.NOT_RUN, [_EMPTY], extra
    check_same(root, artifact)  # l'SBOM porta nel nome l'impronta di prima
    rel = sbom_path(artifact, fmt, platform)
    for name, content in ((rel, text), (rel + DIGEST_SUFFIX, _fingerprint(text, platform) + "\n")):
        try:  # un collegamento in un segmento del percorso si rifiuta prima di scrivere
            inputs.resolve(root, name, kind="file", label=name, missing_code="INPUT_NOT_FOUND")
        except AvtError as exc:
            if exc.code != "INPUT_NOT_FOUND":
                raise
        atomic_write_text(root / name, content)
    return Status.PASS, [], {**extra, "components": len(found), "sbom": rel}


def _why(exc: Exception) -> str:
    """Il motivo, senza il testo del file: gli errori di JSON e di UTF-8 possono ripeterlo."""
    if isinstance(exc, (OSError, json.JSONDecodeError, UnicodeDecodeError)):
        return type(exc).__name__
    return str(exc)


# ---------------------------------------------------------------- vulnerabilità

def scan(root: Path, sbom: str, artifact: str | None = None, version: str | None = None) -> Answer:
    """`sbom-scan.py`: vulnerabilità note dei componenti di `sbom`. Con `artifact` e `version`
    pretende che l'SBOM sia quello dell'artefatto di adesso e registra `sbom-scan`. Di un'immagine
    l'esito è per la piattaforma dell'SBOM registrato: se il nome non ne dice una, l'SBOM non è suo e
    non c'è un esito da scrivere."""
    root = Path(root)
    if (artifact is None) != (version is None):
        raise AvtError("ARGS_INVALID", "--artifact e --version vanno insieme")
    ref = artifact_of(root, artifact) if artifact is not None else None
    image = ref is not None and ref.path is None
    platform = _platform_of(Path(sbom).name) if ref is None or image else None
    if image and platform is None:
        releases.check_version(version)
        raise AvtError("SBOM_MISMATCH", f"{clip(sbom)} non è un SBOM di sbom.py per una piattaforma di "
                                        f"{clip(ref.ref)}: generalo con --platform", status="fail")

    def work() -> Answer:
        base, path = inputs.resolve(root, sbom, kind="file", label="--sbom", missing_code="SBOM_MISSING")
        rel = path.relative_to(base).as_posix()
        if ref is not None and rel not in [sbom_path(ref, fmt, platform) for fmt in FORMATS]:
            raise AvtError("SBOM_MISMATCH", f"{clip(rel)} non è l'SBOM di {clip(ref.ref)} com'è adesso: "
                                            "rigeneralo con sbom.py", status="fail")
        return _scan(root, path, rel, ref is not None, platform)

    return recorded(root, "sbom-scan", "osv-scanner", version, ref, work, platform=platform)


def _check_unchanged(root: Path, rel: str, text: str, required: bool, platform: str | None) -> None:
    """L'SBOM è quello scritto da `sbom.py`. Senza `required` un SBOM di altra origine è ammesso."""
    try:
        wanted = inputs.read_text(root, rel + DIGEST_SUFFIX, label="impronta dell'SBOM",
                                  missing_code="INPUT_NOT_FOUND")[1].strip()
    except AvtError as exc:
        if exc.code != "INPUT_NOT_FOUND":
            raise
        if not required:
            return
        wanted = None
    if wanted != _fingerprint(text, platform):
        raise AvtError("SBOM_MISMATCH", f"{clip(rel)} non è più quello generato"
                       f"{'' if wanted else ' (manca la sua impronta)'}: rigeneralo con sbom.py", status="fail")


def _scan(root: Path, path: Path, rel: str, required: bool, platform: str | None) -> Answer:
    extra: dict = {"sbom": clip(rel), "components": 0, "checked": 0, "vulnerable": []}
    if platform:
        extra["platform"] = platform
    try:
        text = _read(path)
        _check_unchanged(root, rel, text, required, platform)
        found = _parse(text)
    except (OSError, ValueError) as exc:
        raise AvtError("INPUT_INVALID", f"--sbom non leggibile: {clip(_why(exc))}", status="fail") from None
    wanted = {c.purl for c in found if c.checkable}
    unknown = sorted({c.name for c in found if not c.checkable})
    extra.update(components=len(found), checked=len(wanted))
    details = [] if found else [_EMPTY]
    if unknown:
        details.append(Detail(
            "COMPONENT_NOT_CHECKED", "warning", f"{len(unknown)} componenti senza versione, senza purl o "
            f"di un tipo o una distribuzione che OSV non copre: {clip(', '.join(unknown[:10]))}", clip(rel)))
    if wanted:
        own, extra["vulnerable"] = _osv(root, text, len(wanted), clip(rel))
        details += own
    return verdict(details), cap_details(details), extra


def _osv(root: Path, text: str, wanted: int, where: str) -> tuple[list[Detail], list[dict]]:
    command = tools.plain_command("osv-scanner", config.load_project(root), root)
    # osv-scanner riconosce il formato dal nome del file
    name = "sbom.cdx.json" if '"bomFormat"' in text else "sbom.spdx.json"
    with tempfile.TemporaryDirectory(prefix="avt-osv-", ignore_cleanup_errors=True) as temp:
        (Path(temp) / name).write_text(text, encoding="utf-8", newline="")
        run = tools.run([*command, "scan", "source", "--format", "json", "-L", name], Path(temp), TIMEOUT_S,
                        {n: None for n in os.environ if n.upper().startswith("OSV_SCANNER_")})
    details, found = advisories._judge(run, where)
    if any(d.code == "REGISTRY_UNREACHABLE" for d in details):
        details = [fault(run, "osv-scanner")]
    if found:  # la gravità decide se blocca: `_judge` le segna tutte come errori
        details = [replace(d, severity=_level(v["severity"])) for d, v in zip(details, found)]
    # a prescindere dall'uscita: uno strumento che non ha interrogato OSV non ha controllato nulla
    if not run.missing and _NO_DATABASE.search(run.stderr):
        gap = Detail("VULN_DB_UNAVAILABLE", "warning", "osv-scanner non ha il database delle "
                     "vulnerabilità: controllo non eseguito", where)
        return (details if found else []) + [gap], found
    if run.returncode == 0 and pkgtools._NETWORK.search(run.stderr):
        details.append(Detail("REGISTRY_UNREACHABLE", "warning", "osv-scanner: rete non raggiungibile, "
                              "controllo non eseguito", where))
    if len(details) == len(found):  # l'elenco è leggibile: resta da sapere se è completo
        filtered = sum(int(n) for n in _FILTERED.findall(run.stderr))
        if filtered:
            details.append(Detail("COMPONENT_NOT_CHECKED", "warning", f"osv-scanner ha escluso {filtered} "
                                  "pacchetti dalla ricerca", where))
        counted = sum(int(n) for n in _COUNT.findall(run.stderr))
        if counted < wanted:
            details.append(Detail("COMPONENT_NOT_CHECKED", "warning", f"osv-scanner dichiara {counted} "
                                  f"pacchetti letti, l'SBOM ne ha {wanted}: esito non provato", where))
    return details, found[:1000]


def _level(severity: str) -> str:
    try:
        score = float(severity)
    except ValueError:
        return "error"
    return "warning" if math.isfinite(score) and score < BLOCKING_SEVERITY else "error"
