"""Adattatore di actionlint, hadolint, tflint e checkov (N6 del piano 2B).

Ogni file va allo strumento del suo tipo. Come per Semgrep (`avt.sast`) si lavora su copie in una
cartella temporanea: ogni cartella del progetto diventa `d0`, `d1`..., quindi nessuna configurazione
del progetto si trova accanto ai file e nessun nome di cartella fa saltare un file. Il codice in
revisione non zittisce i risultati: i commenti di esclusione di checkov e tflint si spezzano nella
copia, senza cambiare le righe; quelli di hadolint si spengono con un'opzione.

Nessuna rete: checkov non scarica nulla (`--skip-download`, moduli esterni spenti), le variabili che
portano chiavi o indirizzi si tolgono e ogni richiesta finirebbe su un proxy inesistente.
actionlint non lancia shellcheck e pyflakes: il loro esito dipenderebbe da ciò che c'è sulla
macchina e shellcheck legge una configurazione propria.

Formati e opzioni seguono la documentazione nota degli strumenti e non sono ancora stati provati con
i programmi veri: ciò che non ha la forma attesa è un errore, mai un esito positivo."""

import json
import os
import re
import site
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from avt import inputs, sast, tools
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.redact import redact
from avt.result import Detail
from avt.text import cap_details, clip

MAX_FILES = 1000
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_FINDINGS = 1000
TIMEOUT_S = 600.0
TOOLS_OF = {"workflow": ("actionlint",), "dockerfile": ("hadolint",),
            "terraform": ("tflint", "checkov"), "kubernetes": ("checkov",)}

_DOCKER = re.compile(r"(?:docker|container)file(?:\..+)?|.+\.(?:docker|container)file", re.I)
_KIND = re.compile(r"^kind:", re.M)
_API = re.compile(r"^apiVersion:", re.M)
_RESOURCE = re.compile(r'(?:^|\*/|\})[ \t\ufeff]*resource(?:[ \t]*"|[ \t]+[A-Za-z_])', re.M)
_SILENCERS = re.compile(r"(checkov|bridgecrew|cortex)((?:\.io)?)[:/](?=skip)|(tflint)-(?=ignore)", re.I)
_ENV_PREFIXES = ("HADOLINT_", "TFLINT_", "TF_", "CKV_", "CHECKOV_", "BC_", "BRIDGECREW_", "PRISMA_")
_ENV_NAMES = ("LOG_LEVEL", "DOWNLOAD_EXTERNAL_MODULES", "GITHUB_PAT", "NO_PROXY")
_DEAD_PROXY = "http://127.0.0.1:9"


def kind_of(rel: str, text: str) -> str | None:
    """Tipo di file, `None` se nessuno strumento lo controlla. Un modello Helm non è ancora YAML."""
    path = PurePosixPath(rel)
    name, suffix = path.name, path.suffix.lower()
    if name.startswith("."):
        return None
    if _DOCKER.fullmatch(name):
        return None if suffix == ".dockerignore" else "dockerfile"
    if suffix == ".tf":
        return "terraform"
    if suffix in (".yml", ".yaml"):
        if path.parts[:-1] == (".github", "workflows"):
            return "workflow"
        if "{{" not in text and _KIND.search(text) and _API.search(text):
            return "kubernetes"
    return None


@dataclass
class _Group:
    """I file di un tipo. `names` lega il percorso nella copia a quello nel progetto."""
    files: dict[str, str] = field(default_factory=dict)  # percorso nel progetto -> testo
    context: dict[str, str] = field(default_factory=dict)  # file accanto, letti e non giudicati
    names: dict[str, str] = field(default_factory=dict)


class _Fault(Exception):
    """Uno strumento che non ha dato un esito leggibile."""

    def __init__(self, message: str, code: str = "TOOL_ERROR"):
        super().__init__(message)
        self.detail = Detail(code, "error", clip(redact(message)))


class _Missing(Exception):
    """Strumento non installato."""


class _Run:
    """Lo stato di un controllo: risultati, strumenti, file rimasti senza controllo."""

    def __init__(self, root: Path, project: dict, base: Path):
        self.root, self.project, self.base = root, project, base
        self.deadline = time.monotonic() + TIMEOUT_S
        self.findings: list[dict] = []
        self.details: list[Detail] = []
        self.others = self.total = 0
        self.unchecked: dict[str, None] = {}
        self.tools: dict[str, str] = {}
        self.home = base / "home"
        self.config = base / "config"
        self.plugins = base / "plugins"
        for folder in (self.home, self.config, self.plugins):
            folder.mkdir()

    def env(self) -> dict[str, str | None]:
        out: dict[str, str | None] = {name: None for name in os.environ
                                      if name.upper().startswith(_ENV_PREFIXES)}
        out.update(dict.fromkeys(_ENV_NAMES))
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            out[name] = _DEAD_PROXY
            if os.name != "nt":  # su Windows i nomi non distinguono le maiuscole
                out[name.lower()] = _DEAD_PROXY
        if os.name != "nt":
            out["no_proxy"] = None
        return out

    def config_file(self, name: str, text: str) -> str:
        path = self.config / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def launch_all(self, tool: str, args: list[str], names, cwd: Path, codes: tuple[int, ...]):
        """Un risultato di `launch` per volta, con i `names` divisi in comandi entro il limite di
        lunghezza della riga."""
        command = tools.plain_command(tool, self.project, self.root)
        try:
            groups = tools.batches(command + args, list(names), cwd=cwd)
        except AvtError as exc:
            raise _Fault(f"{tool} non avviato: {exc.message}") from exc
        for argv in groups:
            yield self.launch(tool, argv[len(command):], cwd, codes)

    def launch(self, tool: str, args: list[str], cwd: Path, codes: tuple[int, ...], **env):
        """Il JSON stampato da `tool`; ogni altra cosa è un `_Fault`."""
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise _Fault(f"{tool}: tempo finito prima dell'avvio", "TOOL_TIMEOUT")
        command = tools.plain_command(tool, self.project, self.root)
        try:
            run = tools.run(command + args, cwd, left, {**self.env(), **env})
        except AvtError as exc:
            raise _Fault(f"{tool} non avviato: {exc.message}") from exc
        if run.missing:
            raise _Missing(tool)
        if run.timed_out:
            raise _Fault(f"{tool} oltre il tempo massimo di {TIMEOUT_S:g} secondi", "TOOL_TIMEOUT")
        said = run.stderr.strip() or run.stdout.strip() or "nessun messaggio"
        if run.returncode not in codes:
            raise _Fault(f"{tool} uscito con {run.returncode}: {said}")
        if run.truncated:
            raise _Fault(f"uscita di {tool} oltre {tools.MAX_TOOL_OUTPUT} byte: controlla meno file "
                         "per volta")
        try:
            return json.loads(run.stdout), run.returncode
        except (ValueError, RecursionError) as exc:
            raise _Fault(f"uscita di {tool} non leggibile come JSON (uscita {run.returncode}): "
                         f"{said}") from exc

    def add(self, tool: str, group: _Group, raw, rule, line, severity: str, text) -> None:
        name = raw.replace("\\", "/").lstrip("/") if isinstance(raw, str) else ""
        rel = group.names.get(name.removeprefix("./"))
        if rel is None:
            raise _Fault(f"{tool}: risultato per un file non richiesto: {name or '?'}")
        if rel not in group.files:  # un file accanto, copiato solo per il contesto
            self.others += 1
            return
        self.total += 1
        if len(self.findings) >= MAX_FINDINGS:
            return
        rule = clip(rule if isinstance(rule, str) and rule else "?", 100)
        line = sast._line(line)
        self.findings.append({"tool": tool, "rule": rule, "file": rel, "line": line,
                              "severity": severity})
        text = clip(redact(text[:5000])) if isinstance(text, str) else "nessun messaggio"
        self.details.append(Detail("CHECK_FAILED", "error", f"{tool} {rule}: {text}",
                                   f"{clip(rel)}:{line}" if line else clip(rel)))

    def skip(self, rel: str, code: str, reason: str) -> None:
        self.unchecked[rel] = None
        self.details.append(Detail(code, "warning", reason, clip(rel)))


# ---------------------------------------------------------------- strumenti
def _items(value, what: str) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise _Fault(f"uscita di {what} senza l'elenco atteso")
    return value


def _coherent(tool: str, code: int, found: int) -> None:
    if code and not found:
        raise _Fault(f"{tool} uscito con {code} senza risultati")


def _actionlint(run: _Run, group: _Group, work: Path) -> None:
    config = run.config_file("actionlint.yaml", "self-hosted-runner:\n  labels: []\n")
    args = ["-no-color", "-shellcheck=", "-pyflakes=", "-config-file", config, "-format", "{{json .}}"]
    for data, code in run.launch_all("actionlint", args, group.names, work, (0, 1)):
        items = _items(data, "actionlint")
        _coherent("actionlint", code, len(items))
        for item in items:
            run.add("actionlint", group, item.get("filepath"), item.get("kind"), item.get("line"),
                    "important", item.get("message"))


def _hadolint(run: _Run, group: _Group, work: Path) -> None:
    config = run.config_file("hadolint.yaml", "ignored: []\n")
    args = ["--no-color", "--disable-ignore-pragma", "--config", config, "--format", "json"]
    for data, code in run.launch_all("hadolint", args, group.names, work, (0, 1)):
        items = _items(data, "hadolint")
        _coherent("hadolint", code, len(items))
        for item in items:
            run.add("hadolint", group, item.get("file"), item.get("code"), item.get("line"),
                    "important" if item.get("level") == "error" else "minor", item.get("message"))


def _tflint(run: _Run, group: _Group, work: Path) -> None:
    """Una cartella per volta: tflint esamina un modulo, non un file. L'unico insieme di regole è
    quello incluso nel programma: la cartella dei plugin è vuota."""
    config = run.config_file("tflint.hcl", 'plugin "terraform" {\n  enabled = true\n'
                             '  preset  = "recommended"\n}\n')
    for folder in dict.fromkeys(name.split("/")[0] for name in group.names):
        data, code = run.launch("tflint", ["--format=json", "--no-color", f"--config={config}",
                                           "--call-module-type=none"], work / folder, (0, 2),
                                TFLINT_PLUGIN_DIR=str(run.plugins))
        data = data if isinstance(data, dict) else {}
        issues, errors = _items(data.get("issues"), "tflint"), _items(data.get("errors"), "tflint")
        if errors:
            raise _Fault(f"tflint non ha letto tutto: {errors[0].get('message')}")
        _coherent("tflint", code, len(issues))
        for item in issues:
            rule = item.get("rule") if isinstance(item.get("rule"), dict) else {}
            place = item.get("range") if isinstance(item.get("range"), dict) else {}
            start = place.get("start") if isinstance(place.get("start"), dict) else {}
            run.add("tflint", group, f"{folder}/{place.get('filename')}", rule.get("name"),
                    start.get("line"), "important" if rule.get("severity") == "error" else "minor",
                    item.get("message"))


def _checkov(run: _Run, group: _Group, work: Path, framework: str) -> set[str]:
    """I file (nella copia) in cui checkov ha esaminato almeno una risorsa."""
    base = os.environ.get("PYTHONUSERBASE") or site.getuserbase()  # checkov installato con --user
    data, code = run.launch(
        "checkov", ["--directory", ".", "--framework", framework, "--output", "json", "--compact",
                    "--skip-download"], work, (0, 1),
        HOME=str(run.home), USERPROFILE=str(run.home), PYTHONUSERBASE=base)
    if not isinstance(data, dict):
        raise _Fault("uscita di checkov senza la forma attesa")
    if "results" not in data:  # nessuna risorsa: solo il riepilogo
        if data.get("resource_count") != 0 or data.get("parsing_errors") != 0:
            raise _Fault("checkov non ha letto tutti i file")
        _coherent("checkov", code, 0)
        return set()
    results = data["results"] if isinstance(data["results"], dict) else {}
    failed, passed, skipped = (_items(results.get(f"{name}_checks"), "checkov")
                               for name in ("failed", "passed", "skipped"))
    errors = results.get("parsing_errors")
    if not isinstance(errors, list) or errors:
        raise _Fault(f"checkov non ha letto tutti i file: {errors[0] if errors else '?'}")
    _coherent("checkov", code, len(failed))
    for item, text in [(i, i.get("check_name")) for i in failed] + [
            (i, "controllo disattivato nel codice") for i in skipped]:
        lines = item.get("file_line_range")
        run.add("checkov", group, item.get("file_path"), item.get("check_id"),
                lines[0] if isinstance(lines, list) and lines else None, "important", text)
    return {str(i.get("file_path")).replace("\\", "/").lstrip("/") for i in failed + passed + skipped}


# ---------------------------------------------------------------- controllo
def _read(root: Path, files: list[str], run: _Run) -> dict[str, _Group]:
    groups: dict[str, _Group] = {}
    names = dict.fromkeys(_real(*inputs.resolve(root, f, kind="file", label="File",
                                                missing_code="INPUT_NOT_FOUND")) for f in files)
    if len(names) > MAX_FILES:
        raise AvtError("INPUT_TOO_LARGE", f"Oltre {MAX_FILES} file: dividili in più comandi", "fail")
    size = 0
    for rel in names:
        text = _text(root, rel)
        size += len(text)
        if size > MAX_TOTAL_BYTES:
            raise AvtError("INPUT_TOO_LARGE", f"Oltre {MAX_TOTAL_BYTES} caratteri in tutto: dividi i "
                           "file in più comandi", "fail")
        kind = kind_of(rel, text)
        if kind is None:
            run.skip(rel, "FILE_UNSUPPORTED", "Nessuno strumento controlla questo tipo di file: usa la "
                     "checklist")
        else:
            groups.setdefault(kind, _Group()).files[rel] = text
    if "terraform" in groups:
        _add_context(root, groups["terraform"], run, size)
    return groups


def _real(root: Path, path: Path) -> str:
    """Il percorso com'è scritto sul disco: Windows trova `MAIN.tf` anche se il file è `main.tf`."""
    return rel_posix(Path(os.path.realpath(root)), Path(os.path.realpath(path)))


def _text(root: Path, rel: str) -> str:
    return inputs.read_text(root, rel, label="File", missing_code="INPUT_NOT_FOUND", errors="strict",
                            raw_newlines=True)[1]


def _add_context(root: Path, group: _Group, run: _Run, size: int) -> None:
    """Un modulo Terraform è una cartella: gli altri `.tf` servono a risolvere le variabili."""
    for folder in dict.fromkeys(PurePosixPath(rel).parent for rel in group.files):
        with os.scandir(root / folder) as entries:
            found = sorted(e.name for e in entries if e.name.endswith(".tf") and e.name[0] != ".")
        for rel in ((folder / name).as_posix() for name in found):
            if rel in group.files:
                continue
            try:
                text = _text(root, rel)
            except AvtError as exc:
                run.skip(rel, "FILE_SKIPPED", f"File del modulo non letto: {exc.message}")
                continue
            size += len(text)
            if size > MAX_TOTAL_BYTES or len(group.context) >= MAX_FILES:
                run.skip(rel, "FILE_SKIPPED", "File del modulo non letto: oltre i tetti")
                return
            group.context[rel] = text


def _copy(group: _Group, work: Path) -> None:
    work.mkdir()
    folders: dict[str, str] = {}
    for rel, text in {**group.files, **group.context}.items():
        path = PurePosixPath(rel)
        folder = folders.setdefault(str(path.parent), f"d{len(folders)}")
        (work / folder).mkdir(exist_ok=True)
        text = _SILENCERS.sub(lambda m: f"{m[1]}{m[2]}_" if m[1] else f"{m[3]}_", text)
        with open(work / folder / path.name, "x", encoding="utf-8", newline="") as handle:
            handle.write(text)
        group.names[f"{folder}/{path.name}"] = rel


def _one(run: _Run, tool: str, kind: str, group: _Group, work: Path) -> None:
    try:
        if tool == "checkov":
            seen = _checkov(run, group, work, kind)
            for name, rel in group.names.items():  # ha una risorsa e checkov non la cita: saltato
                text = group.files.get(rel)
                if name not in seen and text is not None and (
                        kind == "kubernetes" or _RESOURCE.search(text)):
                    run.skip(rel, "FILE_SKIPPED", "checkov non ha esaminato nessuna risorsa di questo "
                             "file")
        else:
            {"actionlint": _actionlint, "hadolint": _hadolint, "tflint": _tflint}[tool](
                run, group, work)
        state = "done"
    except _Missing:
        state = "not_run"
        run.details.append(Detail("TOOL_NOT_INSTALLED", "warning",
                                  f"{tool} non installato: {len(group.files)} file non controllati"))
    except _Fault as fault:
        state = "error"
        run.details.append(fault.detail)
    if state != "done":
        run.unchecked.update(dict.fromkeys(group.files))
    if state != "done" or tool not in run.tools:
        run.tools[tool] = state


def check(root: Path, files: list[str]) -> tuple[str, list[Detail], dict]:
    """Esito, dettagli ed extra. `fail` se c'è un risultato, altrimenti `error` se uno strumento si è
    guastato, `not_run` se un file è rimasto senza controllo, `pass` solo se nulla è mancato."""
    root = Path(root)
    with tempfile.TemporaryDirectory(prefix="avt-cicd-", ignore_cleanup_errors=True) as tmp:
        run = _Run(root, sast._project(root), Path(tmp).resolve())
        groups = _read(root, files, run)
        for kind, names in TOOLS_OF.items():
            if kind in groups:
                work = run.base / kind
                _copy(groups[kind], work)
                for tool in names:
                    _one(run, tool, kind, groups[kind], work)
    if not files:
        run.details.append(Detail("NO_FILES", "warning", "Nessun file da controllare"))
    if run.total > len(run.findings):
        run.details.append(Detail("DETAILS_TRUNCATED", "error", f"Mostrati {len(run.findings)} "
                                  f"risultati su {run.total}"))
    status = ("fail" if run.total else "error" if "error" in run.tools.values()
              else "not_run" if run.unchecked or not files else "pass")
    return status, cap_details(run.details), {
        "files": sum(len(g.files) for g in groups.values()), "tools": run.tools,
        "unchecked": [clip(rel) for rel in run.unchecked], "findings": run.findings,
        "findings_total": run.total, "other_files_findings": run.others}
