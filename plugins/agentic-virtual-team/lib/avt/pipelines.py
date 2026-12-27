"""Pipeline di GitHub Actions, GitLab CI, Azure Pipelines e Bitbucket (P7 del piano 2D).

`secret_refs` cerca segreti in chiaro, nomi di segreti non documentati e lavori di produzione senza
approvazione. `lint` usa actionlint (tramite `cicd.check`) per GitHub e, per tutte, un controllo di
struttura che per le altre tre si dichiara parziale. `dryrun` avvia solo la prova a secco dichiarata nel
progetto. Nessuno esegue i passi della pipeline.

Approvazione. Quali lavori rilasciano in produzione lo dice `checks.pipelines` di `project.yaml`: dal testo
non si capisce con certezza. Su quelli si accetta una sola forma di approvazione per piattaforma, scritta
sul lavoro; ogni aggiunta che può cambiarla è `APPROVAL_NOT_VERIFIABLE`. Un lavoro che la voce non cita è
`JOB_NOT_CLASSIFIED`, qualunque cosa faccia: così uno aggiunto dopo si vede sempre."""
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from avt import cicd, inputs, plainsecrets, sast, tools, yamldocs
from avt.checks import is_inside
from avt.checks_target import looks_like_production
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

PLATFORMS = ("github", "gitlab", "azure", "bitbucket")
DEFAULT_DOCS = "docs/pipeline.md"
DRYRUN_TIMEOUT_S = 600.0
MAX_EXTENDS = 10  # oltre, GitLab rifiuta il file
_MAX_JOBS_SHOWN = 1000
_OUTPUT_TAIL = 1500

_COMPUTED = re.compile(r"\$[\w{(\[]|\{\{")
# gli ambienti di anteprima, uno per ramo: ciò che segue la barra non può farne la produzione
_PREVIEW = re.compile(r"(?:review|preview)/")
# la sola approvazione che si accetta, per piattaforma
_FORM = {"github": "`environment: production` sul lavoro",
         "gitlab": "`when: manual` sul lavoro, da solo o in `rules` con una sola regola `if`",
         "azure": "`dependsOn` verso un lavoro `pool: server` con `ManualValidation` e `onTimeout: reject`",
         "bitbucket": "`trigger: manual` sul passo"}


# ---------------------------------------------------------------- file
def platform_of(rel: str) -> str | None:
    """La piattaforma dal percorso. Un nome diverso si dichiara con `--platform`."""
    path = PurePosixPath(rel)
    name, parts = path.name.lower(), [p.lower() for p in path.parts[:-1]]
    if path.suffix.lower() not in (".yml", ".yaml"):
        return None
    if parts[-2:] == [".github", "workflows"] or name in ("action.yml", "action.yaml"):
        return "github"
    if name.startswith(".gitlab-ci") or name.endswith((".gitlab-ci.yml", ".gitlab-ci.yaml")) or ".gitlab" in parts:
        return "gitlab"
    if name.startswith("azure-pipelines") or {".azure-pipelines", ".azuredevops", "azure-pipelines"} & set(parts):
        return "azure"
    if name.startswith("bitbucket-pipelines"):
        return "bitbucket"
    return None


def _is_action(rel: str) -> bool:
    """Un'azione composita. Nella cartella dei flussi ogni file è un flusso, comunque si chiami."""
    path = PurePosixPath(rel.lower())
    return path.name in ("action.yml", "action.yaml") and path.parts[-3:-1] != (".github", "workflows")


def _list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


# ---------------------------------------------------------------- giudizio
@dataclass
class Job:
    """Un lavoro da classificare. `gate`: `ok` = approvazione nella forma prevista, altrimenti perché non si
    può provare, vuoto = nessuna. `note`: che cosa il file non mostra."""
    name: str
    env: object = None
    gate: str = ""
    note: str = ""


def _unread(name: str) -> Job:
    """Ciò che sta al posto di un lavoro e non si sa leggere: si classifica, non si salta."""
    return Job(name, gate="qui il file non si sa leggere", note="non si sa leggere")


class _File:
    def __init__(self, rel: str, platform: str, details: CappedDetails):
        self.rel, self.platform, self.details = rel, platform, details

    def add(self, code: str, message: str, where: str = "", severity: str = "warning") -> None:
        self.details.add(Detail(code, severity, message, clip(f"{self.rel}{where}")))

    def unknown(self, message: str, where: str = "") -> None:
        self.add("PIPELINE_NOT_EVALUATED", message, where)

    def judge(self, jobs: list[Job], declared: dict | None) -> dict[str, str]:
        """{lavoro: `production`, `other` o `?` (da classificare)}."""
        names: set[str] = set()
        repeated: dict[str, int] = {}
        for job in jobs:
            name = job.name
            while job.name in names:
                repeated[name] = repeated.get(name, 1) + 1
                job.name = f"{name}#{repeated[name]}"
            names.add(job.name)
        production, other = (set((declared or {}).get(k) or ()) for k in ("production", "other"))
        for name in sorted(production & other):
            self.add("CONFIG_INVALID", "checks.pipelines: lavoro in tutte e due le liste", f":{clip(name, 80)}", "error")
        for name in sorted((production | other) - names):
            self.add("CONFIG_INVALID", "checks.pipelines: lavoro che il file non ha", f":{clip(name, 80)}", "error")
        out = {}
        for job in jobs:
            where, named = f":{clip(redact(job.name), 80)}", isinstance(job.env, str) and looks_like_production(job.env)
            if job.name in other:
                out[job.name] = "other"
                if named:
                    self.add("JOB_MISCLASSIFIED", "Dichiarato in `other`, ma il suo ambiente è di produzione", where, "error")
                elif isinstance(job.env, yamldocs.Reference) or (
                        _COMPUTED.search(str(job.env)) and not _PREVIEW.match(str(job.env))):
                    self.unknown("Dichiarato in `other`, ma il suo ambiente si calcola: può essere la produzione", where)
                continue
            out[job.name] = "production" if job.name in production else "?"
            if out[job.name] == "?" and not named:
                continue
            if not job.gate:
                self.add("PROD_WITHOUT_APPROVAL_GATE", f"Produzione senza approvazione: serve {_FORM[self.platform]}",
                         where, "error")
            elif job.gate != "ok":
                self.add("APPROVAL_NOT_VERIFIABLE", f"L'approvazione non si può provare: {job.gate}", where)
        missing = [job.name + (f" ({job.note})" if job.note else "") for job in jobs if out[job.name] == "?"]
        if missing:
            self.add("JOB_NOT_CLASSIFIED", "Lavori da classificare in checks.pipelines: "
                     + clip(redact(", ".join(missing)[:2000]), 1000))
        return out


def _env_name(value):
    return value.get("name") if isinstance(value, dict) else value


# ---------------------------------------------------------------- GitHub Actions
def _github(rel: str, data: dict) -> list[Job]:
    if _is_action(rel):
        return [Job("runs", gate="decide il flusso che chiama l'azione")]
    if not isinstance(data.get("jobs") or {}, dict):
        return [_unread("jobs")]
    every = {str(name): job for name, job in _dict(data.get("jobs")).items()}
    jobs = {name: job for name, job in every.items() if isinstance(job, dict)}
    out = [_unread(name) for name in every if name not in jobs]
    for name, job in jobs.items():
        env = _env_name(job.get("environment"))
        before = [jobs[n] for n in map(str, _list(job.get("needs"))) if n in jobs]
        gate = "il file ha solo il nome dell'ambiente, la protezione sta nelle impostazioni" if env else \
            "sta nel flusso chiamato" if "uses" in job else \
            "sta su un altro lavoro" if any("environment" in b for b in before) else ""
        out.append(Job(name, env, gate, "chiama un altro flusso" if "uses" in job else ""))
    return out


# ---------------------------------------------------------------- GitLab CI
_GITLAB_GLOBAL = {"default", "include", "stages", "variables", "workflow", "image", "services", "before_script",
                  "after_script", "cache"}


def gitlab_jobs(data: dict) -> tuple[dict[str, dict], set[str]]:
    """(lavori con `extends` risolto dentro il file, nomi di quelli con un `extends` non risolto)."""
    raw = {str(k): v for k, v in data.items() if isinstance(v, dict) and k not in _GITLAB_GLOBAL}
    done: dict[str, dict] = {}
    partial: set[str] = set()
    budget = [200_000]

    def merge(base: dict, over: dict) -> dict:
        budget[0] -= len(base) + len(over)
        if budget[0] < 0:
            raise AvtError("INPUT_TOO_LARGE", "Troppe chiavi unite da `extends`", "fail")
        out = dict(base)
        for key, value in over.items():
            old = out.get(key)
            out[key] = merge(old, value) if isinstance(old, dict) and isinstance(value, dict) else value
        return out

    def resolve(name: str, depth: int) -> dict:
        if name in done:
            return done[name]
        job, base = raw[name], {}
        for parent in _list(job.get("extends")):
            if not isinstance(parent, str) or parent not in raw or depth >= MAX_EXTENDS:
                partial.add(name)
                continue
            base = merge(base, resolve(parent, depth + 1))
            if parent in partial:
                partial.add(name)
        done[name] = merge(base, job) if base else job
        return done[name]

    return {name: resolve(name, 0) for name in raw if not name.startswith(".")}, partial


def _gitlab_manual(job: dict) -> bool:
    return job.get("when") == "manual" or any(_dict(r).get("when") == "manual" for r in _list(job.get("rules")))


def _gitlab_canonical(job: dict) -> bool:
    """`when: manual` sul lavoro, oppure nella sola regola di `rules`; niente che possa cambiarlo.
    `allow_failure: false` accanto al primo rende il clic obbligatorio anche per le fasi dopo: è ammesso."""
    rules, others = job.get("rules"), {"extends", "only", "except", "allow_failure"} & set(job)
    if "rules" not in job:
        return job.get("when") == "manual" and (
            not others or others == {"allow_failure"} and job["allow_failure"] is False)
    return (isinstance(rules, list) and len(rules) == 1 and isinstance(rules[0], dict) and set(rules[0]) == {"if", "when"}
            and rules[0]["when"] == "manual" and "when" not in job and not others)


def _gitlab(_: str, data: dict) -> list[Job]:
    jobs, partial = gitlab_jobs(data)
    manual = {name for name, job in jobs.items() if _gitlab_manual(job)}
    # un lavoro manuale ferma le fasi dopo solo se non è facoltativo: con `rules` è il caso predefinito
    blocking = any(jobs[n].get("allow_failure", "rules" not in jobs[n]) is False for n in manual)
    out = [Job("include", gate="sta in altri file", note="i lavori degli altri file non si vedono")] \
        if "include" in data else []
    out += [_unread(str(k)) for k, v in data.items()
            if not isinstance(v, dict) and k not in _GITLAB_GLOBAL and not str(k).startswith(".")]
    stops = {str(_dict(job.get("environment")).get("on_stop")) for job in jobs.values()}
    for name, job in jobs.items():
        needs = {str(n.get("job")) if isinstance(n, dict) else str(n) for n in _list(job.get("needs"))}
        if name in manual and (name in stops or _dict(job.get("environment")).get("action") == "stop"):
            gate = "chiude un ambiente: GitLab lo avvia da solo alla scadenza"
        elif _gitlab_canonical(job):
            gate = "`include` può cambiare il lavoro" if "include" in data else "ok"
        elif name in manual:
            gate = "`when: manual` non è nella forma prevista, qualcosa può cambiarlo"
        elif name in partial or any(isinstance(r, yamldocs.Reference) for r in _list(job.get("rules"))):
            gate = "le regole stanno in una parte che il file non mostra"
        else:
            gate = "sta su un altro lavoro" if needs & manual or blocking and "needs" not in job else ""
        out.append(Job(name, _env_name(job.get("environment")), gate,
                       "avvia un'altra pipeline" if "trigger" in job else
                       "`extends` non risolto nel file" if name in partial else ""))
    return out


# ---------------------------------------------------------------- Azure Pipelines
def _azure_items(value) -> tuple[list[dict], bool]:
    """(voci di un elenco, con quelle sotto `${{ if }}` come se ci fossero sempre; se ce n'erano).
    Ciò che non è una mappa (`${{ parameters.x }}`) vale come un modello: il contenuto sta altrove."""
    out, stack, seen, dynamic = [], list(reversed(_list(value))), set(), False
    while stack:
        item = stack.pop()
        if not isinstance(item, dict):
            out.append({"template": item if isinstance(item, str) else "voce non leggibile"})
            continue
        if id(item) in seen:
            continue
        seen.add(id(item))
        keys = _azure_calculated(item)
        for key in reversed(keys):
            dynamic = True
            stack.extend(reversed(_list(item[key])))
        if len(keys) < len(item):
            out.append({k: v for k, v in item.items() if k not in keys} if keys else item)
    return out, dynamic


def _azure_calculated(data: dict) -> list[str]:
    return [k for k in data if isinstance(k, str) and k.lstrip().startswith("${{")]


def _azure_asks(job: dict) -> bool:
    return any(str(_dict(s).get("task")).lower().startswith("manualvalidation@") for s in _list(job.get("steps")))


def _azure_canonical(job: dict) -> bool:
    steps = _list(job.get("steps"))
    return (set(job) <= {"job", "displayName", "pool", "timeoutInMinutes", "steps"} and job.get("pool") == "server"
            and len(steps) == 1 and set(_dict(steps[0])) <= {"task", "displayName", "timeoutInMinutes", "inputs"}
            and _dict(_dict(steps[0]).get("inputs")).get("onTimeout") == "reject")


def _azure(_: str, data: dict) -> list[Job]:
    out = [Job("extends", gate="sta in un altro file", note="fasi e passi stanno in un altro file")] \
        if "extends" in data else []
    calculated = _azure_calculated(data)
    out += map(_unread, calculated)
    stages, dynamic = _azure_items(data.get("stages"))
    dynamic |= "extends" in data or bool(calculated)
    stages += [{"jobs": data["jobs"]}] if "jobs" in data else []
    stages += [{"jobs": [{"job": "steps", "steps": data["steps"]}]}] if "steps" in data else []
    groups = [(stage, *_azure_items(stage.get("jobs"))) for stage in stages]
    asked = any(_azure_asks(job) for _, jobs, _ in groups for job in jobs)
    for stage, jobs, mixed in groups:
        prefix = f"{stage['stage']}/" if stage.get("stage") else ""
        if "template" in stage:
            out.append(Job(str(stage["template"]), gate="sta nel modello", note="il contenuto non sta qui"))
        elif not jobs:
            out.append(_unread(str(stage.get("stage") or "fase")))
        by_name: dict[str, list[dict]] = {}
        used: dict[str, int] = {}
        for job in jobs:
            by_name.setdefault(str(job.get("job") or job.get("deployment")), []).append(job)
            for need in set(map(str, _list(job.get("dependsOn")))):
                used[need] = used.get(need, 0) + 1
        asking = {name for name, same in by_name.items() if any(map(_azure_asks, same))}
        for job in jobs:
            name = str(job.get("job") or job.get("deployment") or job.get("template") or "job")
            asks = [n for n in map(str, _list(job.get("dependsOn"))) if n in asking]
            if len(asks) == 1 and len(by_name[asks[0]]) == 1 and _azure_canonical(by_name[asks[0]][0]) \
                    and used[asks[0]] == 1 and "condition" not in job and not (dynamic or mixed):
                gate = "ok"
            elif asks or asked:
                gate = "la convalida c'è, ma con condizioni, altri lavori o in una forma che può non fermare questo"
            elif "deployment" in job and "environment" in job:
                gate = "il file ha solo il nome dell'ambiente, la protezione sta nelle impostazioni"
            else:
                gate = "sta nella fase o nel modello" if stage.get("trigger") == "manual" or "template" in job else ""
            out.append(Job(prefix + name, _env_name(job.get("environment")), gate,
                           "il contenuto non sta qui" if "template" in job else ""))
    return out


# ---------------------------------------------------------------- Bitbucket
def _bitbucket_steps(item) -> tuple[list[dict | None], dict]:
    """(passi di una voce, `None` se non si legge; `stage` o `parallel` che li contiene)."""
    kind = next(iter(item)) if isinstance(item, dict) and len(item) == 1 else ""
    if kind == "variables":  # quelle chieste all'avvio di una pipeline `custom`
        return [], {}
    inner, group = [item], {}
    if kind in ("stage", "parallel"):
        group = item[kind] if isinstance(item[kind], dict) else {"steps": item[kind]}
        inner = _list(group.get("steps")) or [None]
    return [i["step"] if isinstance(i, dict) and len(i) == 1 and isinstance(i.get("step"), dict) else None
            for i in inner], group


def _bitbucket(_: str, data: dict) -> list[Job]:
    lists: list[tuple[str, object]] = []
    for kind, value in _dict(data.get("pipelines")).items():
        if isinstance(value, dict) and "import" not in value:
            lists += [(f"{kind}/{name}", items) for name, items in value.items()]
        else:
            lists.append((str(kind), value))
    out = []
    for name, items in lists:
        if not isinstance(items, list):
            out.append(Job(name, gate="i passi non stanno qui", note="i passi non stanno qui"))
            continue
        asked = name.startswith("custom/")  # parte a mano, ma anche da una pianificazione o dall'API
        for index, item in enumerate(items, 1):
            steps, group = _bitbucket_steps(item)
            for number, step in enumerate(steps, 1):
                if step is None:
                    out.append(_unread(f"{name}/{index}.{number}"))
                    continue
                manual = step.get("trigger") == "manual"
                asked |= manual or group.get("trigger") == "manual"
                gate = "ok" if manual and not group and "condition" not in step and step.get("type") != "pipeline" else \
                    "l'avvio a mano non è sul passo, o qualcosa può cambiarlo" if asked else ""
                label = step["name"] if isinstance(step.get("name"), str) else f"{index}.{number}"
                out.append(Job(f"{name}/{label}", step.get("deployment", group.get("deployment")), gate,
                               "avvia un'altra pipeline" if step.get("type") == "pipeline" else ""))
    return out


_READERS = {"github": _github, "gitlab": _gitlab, "azure": _azure, "bitbucket": _bitbucket}


def _classified(project: dict) -> dict[str, dict]:
    raw = _dict(project.get("checks")).get("pipelines")
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not all(
            isinstance(v, dict) and not set(v) - {"production", "other"}
            and all(isinstance(names, list) and all(isinstance(n, str) for n in names) for names in v.values())
            for v in raw.values()):
        raise AvtError("CONFIG_INVALID", "checks.pipelines: serve {\"<file>\": {production: [lavori], other: [lavori]}}")
    return raw


# ---------------------------------------------------------------- nomi dei segreti
_GH_SECRET = re.compile(r"\bsecrets\s{0,3}(?:\.\s{0,3}([A-Za-z_]\w{0,199})|\[\s{0,3}'([A-Za-z_]\w{0,199})'\s{0,3}\])")
_GH_EXPRESSION = re.compile(r"\$\{\{((?:'[^']*'|[^'}]|\}(?!\}))*)(\}\})?")
_GH_CONTEXT = re.compile(r"(?<![\w.-])secrets(?![\w-])", re.I)
_SHELL = re.compile(r"\$(?:env:)?\{?([A-Za-z_]\w{0,199})")
_MACRO = re.compile(r"\$\(([A-Za-z_][\w.-]{0,199})\)")
# un nome assegnato nello script è locale; `-e X=$X` invece lo riceve da fuori
_SET = re.compile(r"(?:^|[\s;&'\"])\$?([A-Za-z_]\w{0,199})\s{0,3}=(?!=|[\"']?\$\{?\1\b)", re.M)
_OWN = ("CI_", "GITLAB_", "BITBUCKET_")  # variabili della piattaforma
_DOCUMENTED = re.compile(r"`([A-Za-z_][\w.-]{0,199})`")


def _names(platform: str, text: str, values: list) -> set[str]:
    """I nomi dei segreti usati. Solo per GitHub la sintassi li distingue dalle altre variabili; per le
    altre piattaforme decide il nome."""
    if platform == "github":
        return {(a or b).upper() for match in _expressions(values)
                for a, b in _GH_SECRET.findall(match[1])} - {"GITHUB_TOKEN"}
    if platform == "azure":
        return {n for n in _MACRO.findall(text) if "." not in n and plainsecrets.names_secret(n)}
    own = set(_SET.findall(text))
    for data in values:
        for block in [data, *data.values()] if isinstance(data, dict) else []:
            for key in ("variables", "id_tokens", "secrets"):
                own |= set(map(str, _dict(_dict(block).get(key))))
    return {n for n in _SHELL.findall(text) if plainsecrets.names_secret(n) and not n.startswith(_OWN)} - own


def _expressions(values: list):
    """Le espressioni `${{ … }}` di chiavi e valori letti dal YAML: un `}}` dentro un testo tra apici non
    chiude, e nel file grezzo gli apici possono essere raddoppiati. Senza chiusura, il gruppo 2 è vuoto."""
    stack, seen = list(values), set()
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            yield from _GH_EXPRESSION.finditer(item)
        elif isinstance(item, (dict, list)) and id(item) not in seen:  # un'ancora ripetuta si legge una volta
            seen.add(id(item))
            stack.extend(item)
            if isinstance(item, dict):
                stack.extend(item.values())


def _all_secrets(values: list) -> bool:
    """Vero se un flusso GitHub passa segreti senza dirne il nome: `secrets: inherit`, `toJSON(secrets)`,
    `secrets[...]` con un indice calcolato."""
    if any(str(_dict(job).get("secrets")).strip().casefold() == "inherit"
           for data in values if isinstance(data, dict) for job in _dict(data.get("jobs")).values()):
        return True
    return any(not match[2] or _GH_CONTEXT.search(re.sub(r"'[^']*'", "''", _GH_SECRET.sub("", match[1])))
               for match in _expressions(values))


def _documented(root: Path, docs: str) -> set[str] | None:
    try:
        text = inputs.read_text(root, docs, label="--docs", missing_code="INPUT_NOT_FOUND")[1]
    except AvtError as exc:
        if exc.code != "INPUT_NOT_FOUND":
            raise
        return None
    return {name.upper() for name in _DOCUMENTED.findall(text)}


# ---------------------------------------------------------------- controlli
def _targets(root: Path, arg: str, platform: str | None, details: CappedDetails) -> tuple[Path, dict[str, str]]:
    """(radice, {file: piattaforma})."""
    root, files, single = yamldocs.collect(root, arg, lambda rel: platform_of(rel) is not None, details)
    out = {rel: (platform if single and platform else platform_of(rel)) for rel in files}
    if platform:
        out = {rel: found for rel, found in out.items() if found == platform}
    if not out:
        details.add(Detail("NO_FILES", "warning", "Nessuna pipeline riconosciuta dal percorso", clip(arg)))
    for rel in [rel for rel, found in out.items() if found is None]:
        details.add(Detail("FILE_UNSUPPORTED", "warning", "Piattaforma non riconosciuta dal nome del file: "
                           "indica --platform", clip(rel)))
        del out[rel]
    return root, out


def _load(root: Path, rel: str, scan=None, platform: str = "") -> tuple[str, list, object]:
    text = yamldocs.read(root, rel)
    values, found = yamldocs.load(text, (lambda nodes: scan(text, nodes)) if scan else None)
    if not values or not all(isinstance(v, dict) for v in values):
        raise AvtError("INPUT_INVALID", "Il file deve contenere una mappa", "fail")
    if platform == "gitlab" and len(values) > 1 and set(values[0]) == {"spec"}:
        del values[0]  # l'intestazione; altrove `spec` è un lavoro
    return text, values, found


def _status(details: CappedDetails) -> str:
    """Ogni avviso di questi controlli dice che qualcosa non è stato provato: niente `pass`."""
    return "fail" if details.error_total else "not_run" if details.total else "pass"


def secret_refs(root: Path, arg: str, platform: str | None = None, docs: str = DEFAULT_DOCS
                ) -> tuple[str, list[Detail], dict]:
    details = CappedDetails()
    root, files = _targets(Path(root), arg, platform, details)
    classified = _classified(sast._project(root))
    documented = _documented(root, docs)
    names: set[str] = set()
    shown: dict[str, dict[str, str]] = {}
    for rel, kind in files.items():
        file = _File(rel, kind, details)
        try:
            text, values, found = _load(root, rel, plainsecrets.scan, kind)
            for item in found:
                if item.sure:
                    file.add("PLAINTEXT_SECRET", f"Segreto scritto nel file ({clip(redact(item.name), 80)}): va nel "
                             "deposito dei segreti, e va revocato", f":{item.line}", "error")
                else:
                    file.unknown(f"«{clip(redact(item.name), 80)}» può contenere un segreto: verifica che sia solo "
                                 "un nome o un riferimento", f":{item.line}")
            if kind == "github" and _all_secrets(values):
                file.unknown("Usa segreti senza dirne il nome (tutti insieme, o con un indice calcolato): non si sa quali servono")
            used = _names(kind, text, values)
            names |= used
            if used and documented is None:
                file.unknown(f"Segreti usati ma manca il documento che li elenca: {clip(docs)}")
            for name in sorted(n for n in used if documented is not None and n.upper() not in documented):
                file.add("UNKNOWN_SECRET_REF", f"Segreto non elencato in {clip(docs)}: {clip(name)}", severity="error")
            jobs = []
            for data in values:
                read = _READERS[kind](rel, data)
                if not read and data.get("jobs") != {}:
                    file.unknown("Nessun lavoro riconosciuto")
                jobs += read
            judged = file.judge(jobs, classified.get(rel))
            shown[rel] = {clip(redact(n), 200): c for n, c in list(judged.items())[:_MAX_JOBS_SHOWN]}
        except AvtError as exc:
            file.add(exc.code, exc.message, severity="error")
    status, found = _status(details), details.result()
    if status == "fail" and all(d.code == "CONFIG_INVALID" for d in found if d.severity == "error"):
        status = "error"
    return status, found, {"files": files, "secrets": sorted(names)[:1000], "jobs": shown}


# ---------------------------------------------------------------- struttura
def _structure(file: _File, data: dict) -> None:
    def wrong(message: str, where: str = "") -> None:
        file.add("LINT_ERROR", message, where and f":{clip(where, 80)}", "error")

    if file.platform == "github":
        if _is_action(file.rel):
            if not isinstance(data.get("runs"), dict):
                wrong("Manca `runs`")
            return
        if True not in data and "on" not in data:  # YAML 1.1 legge `on` come vero
            wrong("Manca `on`: il flusso non parte mai")
        jobs = _dict(data.get("jobs"))
        if not jobs:
            wrong("Manca `jobs`")
        for name, job in jobs.items():
            name, job = str(name), _dict(job)
            if "uses" not in job and not ("runs-on" in job and job.get("steps")):
                wrong("Servono `runs-on` e `steps`, oppure `uses`", name)
            for need in map(str, _list(job.get("needs"))):
                if need not in jobs:
                    wrong(f"`needs` cita un lavoro che non esiste: {clip(need, 80)}", name)
    elif file.platform == "gitlab":
        jobs, unresolved = gitlab_jobs(data)
        partial = "include" in data or bool(unresolved)
        stages = {str(s) for s in _list(data.get("stages"))} or {"build", "test", "deploy"}
        if not jobs and not partial:
            wrong("Nessun lavoro")
        for name, job in jobs.items():
            if partial:
                break
            if not {"script", "run", "trigger"} & set(job):
                wrong("Serve `script`, `run` o `trigger`", name)
            if str(job.get("stage", "test")) not in stages | {".pre", ".post"}:
                wrong(f"Fase non elencata in `stages`: {clip(str(job.get('stage', 'test')), 80)}", name)
            if "rules" in job and {"only", "except"} & set(job):
                wrong("`rules` non si usa insieme a `only` o `except`", name)
            for need in _list(job.get("needs")):
                need = need if isinstance(need, str) else None if {"pipeline", "project"} & set(_dict(need)) \
                    or _dict(need).get("optional") else _dict(need).get("job")
                if need is not None and str(need) not in jobs:
                    wrong(f"`needs` cita un lavoro che non esiste: {clip(str(need), 80)}", name)
    elif file.platform == "azure":
        if not {"stages", "jobs", "steps", "extends"} & set(data) and not _azure_calculated(data):
            wrong("Manca `stages`, `jobs`, `steps` o `extends`")
        stages, dynamic = _azure_items(data.get("stages"))
        groups = [("stage", stages, dynamic), *(("job", *_azure_items(s.get("jobs"))) for s in [data, *stages])]
        if any(mixed or any("template" in i for i in items) for _, items, mixed in groups):
            return
        for key, items, _ in groups:
            names = {str(i.get(key) or i.get("deployment")) for i in items}
            for item in items:
                for need in map(str, _list(item.get("dependsOn"))):
                    if need not in names and not _COMPUTED.search(need):
                        wrong(f"`dependsOn` cita una voce che non esiste: {clip(need, 80)}",
                              str(item.get(key) or item.get("deployment")))
    else:
        if not _dict(data.get("pipelines")):
            wrong("Manca `pipelines`")
        for kind, value in _dict(data.get("pipelines")).items():
            for steps in value.values() if isinstance(value, dict) else [value]:
                for item in _list(steps):
                    for step in _bitbucket_steps(item)[0]:
                        if step and not step.get("script") and step.get("type") != "pipeline":
                            wrong("Passo senza `script`", str(kind))


def as_lint(details: list[Detail]) -> list[Detail]:
    """I rilievi di `cicd.check` con il codice di questi controlli."""
    return [Detail("LINT_ERROR", d.severity, d.message, d.where) if d.code == "CHECK_FAILED" else d for d in details]


def worst(*states: str) -> str:
    return next((s for s in ("fail", "error", "not_run") if s in states), "pass")


def lint(root: Path, arg: str, platform: str | None = None) -> tuple[str, list[Detail], dict]:
    details = CappedDetails()
    root, files = _targets(Path(root), arg, platform, details)
    workflows = []
    for rel, kind in files.items():
        file = _File(rel, kind, details)
        try:
            for data in _load(root, rel, platform=kind)[1]:
                _structure(file, data)
        except AvtError as exc:
            file.add("LINT_ERROR" if exc.code == "INPUT_INVALID" else exc.code, exc.message, severity="error")
            continue
        if kind == "github" and cicd.kind_of(rel, "") == "workflow":
            workflows.append(rel)
        else:
            file.unknown("Controllata solo la struttura YAML: nessuno strumento verifica chiavi e valori")
    status, extra = _status(details), {"files": files, "tools": {}}
    if workflows:
        state, found, more = cicd.check(root, workflows)
        details.extend(as_lint(found))
        status, extra["tools"] = worst(status, state), more["tools"]
    return status, details.result(), extra


# ---------------------------------------------------------------- prova a secco
# Le sole righe di comando ammesse, per intero: un'opzione in più o in un altro ordine può far eseguire i
# passi (`act -n=false`). Forme prese dal codice e dalla documentazione dei due programmi, mai provate.
# `gitlab-ci-local` non è ammesso in nessuna forma: valuta le espressioni `rules:if` del file come codice.
_DRY_FORMS = {
    "github": (("act", "-n", "-W", "{file}"), ("act", "--dryrun", "-W", "{file}")),
    "gitlab": (("glab", "ci", "lint", "{file}"),)}
# file del progetto da cui il programma prende altre opzioni: `--bug-report` in `.actrc` esce con 0 senza provare
_OPTION_FILES = {"act": ".actrc"}


_HOME = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_CONFIG_DIRS", "XDG_DATA_HOME",
         "XDG_CACHE_HOME", "XDG_STATE_HOME")


def _dry_env(program: str, home: Path) -> dict[str, str | None]:
    """Senza le opzioni che `act` legge dalla cartella dell'utente. glab la tiene: lì c'è
    l'accesso a GitLab."""
    if program not in _OPTION_FILES:
        return {}
    for name in ("act/actrc", ".actrc"):  # vuoti ma presenti: senza, `act` fa una domanda e si ferma
        (home / name).parent.mkdir(exist_ok=True)
        (home / name).touch()
    return dict.fromkeys(_HOME, str(home))


def _without_push(root: Path, rel: str) -> bool:
    """Con più eventi `act` prova `push`: se il flusso non ce l'ha non trova lavori ed esce con un errore."""
    try:
        events = [e for data in _load(root, rel)[1] for e in _list(data.get(True, data.get("on")))]
    except AvtError:
        return False  # lo dirà `act`
    names = [str(n) for e in events for n in (e if isinstance(e, dict) else [e])]
    return len(names) > 1 and "push" not in names


def _dry_refusal(root: Path, kind: str, argv: list[str], rel: str) -> str | None:
    """Perché il comando dichiarato non si avvia; `None` se è una prova a secco nota."""
    if tuple(argv) not in _DRY_FORMS.get(kind, ()):
        return "Il comando dichiarato non è una prova a secco nota"
    if rel.startswith("-"):
        return "Il nome del file sembra un'opzione"
    if argv[0] == "act" and _without_push(root, rel):
        return "Il flusso ha più eventi e nessuno è `push`, il solo che `act` prova"
    options = _OPTION_FILES.get(argv[0])
    if options and os.path.lexists(root / options):
        return f"`{options}` nel progetto aggiunge opzioni al comando"
    program = tools.resolve(argv[0], root)
    if program and (is_inside(Path(program), root) or is_inside(Path(os.path.realpath(program)),
                                                                Path(os.path.realpath(root)))):
        return "Il programma trovato nel PATH sta nella cartella del progetto"
    return None


def _dryrun_commands(project: dict) -> dict[str, list[str]]:
    raw = _dict(project.get("checks")).get("pipeline_dryrun")
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - set(PLATFORMS) or not all(
            isinstance(v, list) and v and all(isinstance(a, str) and a and "\x00" not in a for a in v)
            and v[1:].count("{file}") == 1 and v[0] != "{file}" for v in raw.values()):
        raise AvtError("CONFIG_INVALID", "checks.pipeline_dryrun: serve una mappa piattaforma -> comando, scritto come "
                       "lista di testi con \"{file}\" una volta, per esempio {gitlab: [glab, ci, lint, \"{file}\"]}")
    return raw


def dryrun(root: Path, arg: str, platform: str | None = None) -> tuple[str, list[Detail], dict]:
    details = CappedDetails()
    root, files = _targets(Path(root), arg, platform, details)
    commands = _dryrun_commands(sast._project(root))
    states = ["not_run"] if details.total or not files else []
    for rel, kind in files.items():
        def add(code: str, message: str, severity: str = "error") -> None:
            details.add(Detail(code, severity, message, clip(rel)))

        argv = commands.get(kind)
        refusal = f"Nessuna prova a secco per {kind}" if argv is None else _dry_refusal(root, kind, argv, rel)
        if refusal:
            add("DRYRUN_UNAVAILABLE", f"{refusal}: non viene avviato nulla", "warning")
            states.append("not_run")
            continue
        with tempfile.TemporaryDirectory(prefix="avt-dry-", ignore_cleanup_errors=True) as home:
            run = tools.run([rel if a == "{file}" else a for a in argv], root, DRYRUN_TIMEOUT_S,
                            _dry_env(argv[0], Path(home)))
        if run.missing:
            add("TOOL_NOT_INSTALLED", f"{clip(argv[0])} non installato", "warning")
            states.append("not_run")
        elif run.timed_out:
            add("TOOL_TIMEOUT", f"Oltre {DRYRUN_TIMEOUT_S:g} secondi")
            states.append("error")
        elif run.returncode is None:
            add("TOOL_ERROR", clip(redact(run.stderr)))
            states.append("error")
        elif run.returncode:
            tail = redact(run.stderr.strip() or run.stdout.strip())[-_OUTPUT_TAIL:]
            add("DRYRUN_FAILED", f"Uscita {run.returncode}: {tail or 'nessun messaggio'}")
            states.append("fail")
    return worst(*states), details.result(), {"files": files}
