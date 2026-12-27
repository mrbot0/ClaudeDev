"""Manifest Kubernetes e chart Helm (P8 del piano 2D).

`policy` applica le regole a ogni contenitore dei manifest YAML: normali, di inizializzazione, effimeri.
Un tipo sconosciuto, un modello Helm non espanso o un documento che non è un manifest si dichiara
(`MANIFEST_NOT_EVALUATED`): mai `pass`. `lint` avvia kubeconform, `helm lint` e hadolint (tramite
`cicd.check`). kubeconform scarica gli schemi dalla rete: parte solo se `checks.kubeconform` di
`project.yaml` indica una cartella di schemi o permette la rete.

Opzioni e formati di kubeconform e helm seguono la documentazione nota e non sono stati provati con i
programmi veri: un'uscita senza la forma attesa è un errore, mai un esito positivo."""
import json
import os
import re
import tempfile
import time
from pathlib import Path, PurePosixPath

from avt import cicd, inputs, plainsecrets, sast, tools, yamldocs
from avt.errors import AvtError
from avt.pipelines import as_lint, worst
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

TIMEOUT_S = 300.0
_DEAD_PROXY = "http://127.0.0.1:9"
_CONTAINERS = ("containers", "initContainers", "ephemeralContainers")
# dove sta la specifica del pod
_POD = {("", "Pod"): ("spec",), ("", "PodTemplate"): ("template", "spec"),
        ("", "ReplicationController"): ("spec", "template", "spec"),
        **{("apps", k): ("spec", "template", "spec") for k in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet")},
        ("batch", "Job"): ("spec", "template", "spec"),
        ("batch", "CronJob"): ("spec", "jobTemplate", "spec", "template", "spec")}
_SHORT_LIVED = {("batch", "Job"), ("batch", "CronJob"), ("", "PodTemplate")}
# tipi senza contenitori
_PLAIN = {"": {"ConfigMap", "Secret", "Service", "ServiceAccount", "Namespace", "PersistentVolume",
               "PersistentVolumeClaim", "ResourceQuota", "LimitRange", "Endpoints"},
          "networking.k8s.io": {"Ingress", "IngressClass", "NetworkPolicy"},
          "rbac.authorization.k8s.io": {"Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding"},
          "gateway.networking.k8s.io": {"Gateway", "GatewayClass", "HTTPRoute", "GRPCRoute", "TLSRoute", "TCPRoute",
                                        "UDPRoute", "ReferenceGrant", "BackendTLSPolicy"},
          "autoscaling": {"HorizontalPodAutoscaler"}, "policy": {"PodDisruptionBudget"},
          "storage.k8s.io": {"StorageClass"}, "scheduling.k8s.io": {"PriorityClass"},
          "apiextensions.k8s.io": {"CustomResourceDefinition"}}
# capacità ammesse dal livello `baseline` dei Pod Security Standards
_BASELINE = {"AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "MKNOD", "NET_BIND_SERVICE", "SETFCAP",
             "SETGID", "SETPCAP", "SETUID", "SYS_CHROOT"}
_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}")
_CALCULATED = re.compile(r"\{\{|\$[({]")
_ZERO = re.compile(r"0+(?:\.0*)?[A-Za-z]{0,2}")
_MAX_LISTS = 10


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


class _File:
    def __init__(self, rel: str, details: CappedDetails):
        self.rel, self.details, self.containers = rel, details, 0

    def add(self, code: str, message: str, where: str = "", severity: str = "error") -> None:
        self.details.add(Detail(code, severity, message, clip(f"{self.rel}{where}")))

    def unknown(self, message: str, where: str = "") -> None:
        self.add("MANIFEST_NOT_EVALUATED", message, where, "warning")

    # ------------------------------------------------ documenti
    def document(self, data, depth: int = 0) -> None:
        if not isinstance(data, dict) or not isinstance(data.get("kind"), str) \
                or not isinstance(data.get("apiVersion"), str):
            return self.unknown("Non è un manifest: mancano `apiVersion` o `kind`")
        kind, group = data["kind"], data["apiVersion"].rpartition("/")[0]
        if group == "" and kind == "List" and _list(data.get("items")) and depth < _MAX_LISTS:
            for item in data["items"]:
                self.document(item, depth + 1)
            return None
        where = f":{clip(kind, 60)}/{clip(_dict(data.get('metadata')).get('name', '?'), 80)}"
        if (group, kind) in _POD:
            spec = data
            for key in _POD[group, kind]:
                spec = _dict(spec).get(key)
            long_lived = (group, kind) not in _SHORT_LIVED and _dict(spec).get("restartPolicy", "Always") == "Always"
            return self.pod(_dict(spec), where, long_lived)
        if kind not in _PLAIN.get(group, ()):
            return self.unknown(f"Tipo sconosciuto: {clip(data['apiVersion'], 80)} {clip(kind, 60)}", where)
        if (group, kind) == ("", "PersistentVolume") and "hostPath" in _dict(data.get("spec")):
            self.add("PRIVILEGED", "Volume `hostPath`: apre una cartella del nodo", where)
        if (group, kind) in (("", "Secret"), ("", "ConfigMap")):
            for key in ("data", "stringData"):
                for name, value in _dict(data.get(key)).items():
                    self.entry(kind == "Secret", value, f"{where}/{clip(redact(str(name)), 80)}")
        return None

    def entry(self, secret: bool, value, where: str) -> None:
        """Una voce di `Secret` o `ConfigMap`: un valore, o il testo di un file di configurazione."""
        if not isinstance(value, str):
            return self.unknown("Voce non leggibile", where) if secret and value is not None else None
        found = [f.sure for f in plainsecrets.in_script(value, True, plainsecrets.declared(value), True)] \
            if "\n" in value or not secret else []
        whole = plainsecrets.literal(value) if secret else False
        if whole or True in found:
            self.add("PLAINTEXT_SECRET", f"`{'Secret' if secret else 'ConfigMap'}` con un segreto scritto nel file (base64 "
                     "non è cifratura): usa il deposito dei segreti, e revoca il valore", where)
        elif whole is None or found:
            self.unknown("Può contenere un segreto: verifica che sia solo un nome o un riferimento", where)
        return None

    def pod(self, spec: dict, where: str, long_lived: bool) -> None:
        if not _list(spec.get("containers")):
            return self.unknown("Nessun contenitore dove dovrebbe essere", where)
        for key in ("hostNetwork", "hostPID", "hostIPC"):
            if spec.get(key) not in (None, False):
                self.add("PRIVILEGED", f"`{key}`: il pod usa le risorse del nodo", where)
        for key in ("volumes", "initContainers", "ephemeralContainers"):
            if not isinstance(spec.get(key, []), (list, type(None))):
                self.unknown(f"`{key}` non è un elenco", where)
        for volume in _list(spec.get("volumes")):
            if "hostPath" in _dict(volume):
                self.add("PRIVILEGED", f"Volume `hostPath` {clip(volume.get('name', '?'), 80)}: apre una cartella del "
                         "nodo", where)
        for group in _CONTAINERS:
            for index, container in enumerate(_list(spec.get(group))):
                place = f"{where}/{clip(_dict(container).get('name', index), 80)}"
                if isinstance(container, dict):
                    self.containers += 1
                    self.container(spec, container, group, place, long_lived)
                else:
                    self.unknown("Contenitore non leggibile", place)
        return None

    # ------------------------------------------------ regole
    def container(self, pod: dict, box: dict, group: str, where: str, long_lived: bool) -> None:
        own, shared = _dict(box.get("securityContext")), _dict(pod.get("securityContext"))
        self.privileges(own, shared, where)
        if any(_dict(p).get("hostPort") not in (None, 0) for p in _list(box.get("ports"))):
            self.add("PRIVILEGED", "`hostPort`: apre una porta del nodo", where)
        user, non_root = _inherited(own, shared, "runAsUser"), _inherited(own, shared, "runAsNonRoot")
        numeric = isinstance(user, int) and not isinstance(user, bool)
        if numeric and user == 0:
            self.add("RUNS_AS_ROOT", "`runAsUser: 0`", where)
        elif not (numeric and user > 0) and non_root is not True:
            self.add("RUNS_AS_ROOT", "Niente esclude l'utente root: serve `runAsNonRoot: true`", where)
        self.image(box.get("image"), where)
        if group == "ephemeralContainers":  # l'API non ammette risorse né sonde
            return
        missing = self.missing_resources(_dict(box.get("resources")), _dict(pod.get("resources")))
        if missing:
            self.add("NO_RESOURCE_LIMITS", f"Mancano {', '.join(missing)}", where)
        if long_lived and group == "containers":
            probes = [p for p in ("livenessProbe", "readinessProbe") if not box.get(p)]
            if probes:
                self.add("NO_PROBES", f"Mancano {', '.join(probes)}", where)

    def privileges(self, own: dict, shared: dict, where: str) -> None:
        for key in ("privileged", "allowPrivilegeEscalation"):
            if own.get(key) not in (None, False):
                self.add("PRIVILEGED", f"`{key}` attivo", where)
        if own.get("procMount") not in (None, "Default"):
            self.add("PRIVILEGED", "`procMount` diverso da `Default`", where)
        if _dict(_inherited(own, shared, "seccompProfile")).get("type") == "Unconfined":
            self.add("PRIVILEGED", "`seccompProfile: Unconfined`", where)
        if any(_dict(c.get("windowsOptions")).get("hostProcess") not in (None, False) for c in (own, shared)):
            self.add("PRIVILEGED", "`hostProcess` attivo", where)
        added = [str(c).upper().removeprefix("CAP_") for c in _list(_dict(own.get("capabilities")).get("add"))
                 if isinstance(c, str)]
        extra = [c for c in added if c not in _BASELINE]
        if extra:
            self.add("PRIVILEGED", f"Capacità oltre quelle ammesse: {clip(', '.join(extra))}", where)

    def image(self, image, where: str) -> None:
        if isinstance(image, str) and _CALCULATED.search(image):
            return self.unknown("Immagine calcolata altrove", where)
        if not isinstance(image, str) or not image.strip():
            return self.add("LATEST_TAG", "Immagine assente", where)
        name, at, _ = image.strip().partition("@")
        if at:
            if not _DIGEST.fullmatch(image.strip()[len(name):]):
                self.add("LATEST_TAG", f"Impronta non valida: {clip(redact(image))}", where)
            return None
        tag = name.rpartition("/")[2].partition(":")[2]
        if not tag or tag.casefold().startswith("latest"):
            self.add("LATEST_TAG", f"Immagine senza versione fissata: {clip(redact(image))}", where)
        return None

    @staticmethod
    def missing_resources(own: dict, pod: dict) -> list[str]:
        """Senza richiesta Kubernetes usa il limite. Il limite di CPU non si pretende: rallenta il
        contenitore anche con CPU libera."""
        def has(kind: str, name: str) -> bool:
            values = [_dict(r.get(kind)).get(name) for r in (own, pod)]
            return any(v not in (None, "") and not _ZERO.fullmatch(str(v)) for v in values)
        out = [f"requests.{n}" for n in ("cpu", "memory") if not has("requests", n) and not has("limits", n)]
        return out + ([] if has("limits", "memory") else ["limits.memory"])


def _is_kustomization(rel: str) -> bool:
    return PurePosixPath(rel).name.lower() in ("kustomization.yaml", "kustomization.yml")


def _inherited(own: dict, shared: dict, key: str):
    """Il valore del contenitore o, se manca o è nullo, quello del pod: per Kubernetes `null` è assente."""
    return shared.get(key) if own.get(key) is None else own[key]


def _is_manifest_name(rel: str) -> bool:
    return PurePosixPath(rel).suffix.lower() in (".yaml", ".yml", ".json")


def _manifests_only(root: Path, files: dict[str, Path], named: bool) -> dict[str, Path]:
    """I file di una cartella senza i `.json` che non sono di Kubernetes (`package.json`, schemi). Uno che
    non si legge resta, così viene dichiarato."""
    def foreign(rel: str) -> bool:
        if named or PurePosixPath(rel).suffix.lower() != ".json":
            return False
        try:
            data = json.loads(yamldocs.read(root, rel))
        except (AvtError, ValueError, RecursionError):
            return False
        return not (isinstance(data, dict) and {"apiVersion", "kind"} & set(data))
    return {rel: path for rel, path in files.items() if not foreign(rel)}


def policy(root: Path, arg: str) -> tuple[str, list[Detail], dict]:
    details = CappedDetails()
    root, files, named = yamldocs.collect(Path(root), arg, _is_manifest_name, details, "--manifests")
    files = _manifests_only(root, files, named)
    containers = 0
    for rel in files:
        file = _File(rel, details)
        template = False
        try:
            text = yamldocs.read(root, rel)
            if PurePosixPath(rel).suffix.lower() == ".json":
                text = text.replace("\t", " ")  # in JSON sono solo rientri, ma il lettore YAML li rifiuta
            template = "{{" in text
            values, found = yamldocs.load(text, lambda nodes, text=text: plainsecrets.scan(text, nodes, True))
        except AvtError as exc:
            if template and exc.code == "INPUT_INVALID":
                file.unknown("Modello Helm non espanso: controlla l'uscita di `helm template`")
            else:
                file.add(exc.code, exc.message)
            continue
        if not values:
            file.unknown("Nessun documento")
        before = details.total
        for item in found:
            if item.sure:
                file.add("PLAINTEXT_SECRET", f"Segreto scritto nel file ({clip(redact(item.name), 80)})", f":{item.line}")
            else:
                file.unknown(f"«{clip(redact(item.name), 80)}» può contenere un segreto: verifica che sia solo un nome o un "
                             "riferimento", f":{item.line}")
        for value in values:
            file.document(value)
        containers += file.containers
        if template and details.total == before:
            file.unknown("Contiene `{{`: forse un modello non espanso")
    if not files:
        details.add(Detail("NO_FILES", "warning", "Nessun manifest", clip(arg)))
    status = "fail" if details.error_total else "not_run" if details.total else "pass"
    return status, details.result(), {"files": len(files), "containers": containers}


# ---------------------------------------------------------------- strumenti
_VERSION = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")


def _kubeconform_options(root: Path, project: dict) -> tuple[list[str], bool] | None:
    """(opzioni, rete ammessa); `None` se il progetto non dice da dove prendere gli schemi."""
    raw = _dict(project.get("checks")).get("kubeconform")
    if raw is None:
        return None
    bad = AvtError("CONFIG_INVALID", "checks.kubeconform: serve {schemas: <cartella del progetto>} oppure {network: true}, "
                   "e facoltativa version: \"1.31.0\"")
    if not isinstance(raw, dict) or set(raw) - {"schemas", "network", "version"} \
            or not isinstance(raw.get("network", False), bool):
        raise bad
    options: list[str] = []
    if "version" in raw:
        if not isinstance(raw["version"], str) or not _VERSION.fullmatch(raw["version"]):
            raise bad
        options += ["-kubernetes-version", raw["version"]]
    if "schemas" in raw:
        if not isinstance(raw["schemas"], str) or ":" in raw["schemas"]:
            raise bad
        try:
            folder = inputs.resolve(root, raw["schemas"], kind="dir", label="checks.kubeconform.schemas",
                                    missing_code="CONFIG_INVALID")[1]
        except AvtError as exc:
            raise AvtError("CONFIG_INVALID", exc.message) from exc
        options += ["-schema-location", str(folder)]
    elif not raw.get("network"):
        return None
    return options, bool(raw.get("network"))


class _Tools:
    def __init__(self, root: Path, project: dict, details: CappedDetails, home: Path):
        self.root, self.project, self.details, self.home = root, project, details, home
        self.states: dict[str, str] = {}
        self.deadline = time.monotonic() + TIMEOUT_S

    def report(self, code: str, message: str, where: str = "", severity: str = "error") -> None:
        self.details.add(Detail(code, severity, clip(redact(message), 500), clip(where) or None))

    def end(self, tool: str, state: str) -> None:
        self.states[tool] = worst(self.states.get(tool, "pass"), state)

    def launch(self, tool: str, args: list[str], network: bool) -> tools.ToolRun | None:
        env: dict[str, str | None] = {n: None for n in os.environ if n.upper().startswith(("HELM_", "KUBE"))}
        env.update({f"HELM_{n}_HOME": str(self.home / n.lower()) for n in ("CONFIG", "CACHE", "DATA")})
        if not network:
            env.update(dict.fromkeys(("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"), _DEAD_PROXY), NO_PROXY=None)
            if os.name != "nt":
                env.update(dict.fromkeys(("http_proxy", "https_proxy", "all_proxy"), _DEAD_PROXY), no_proxy=None)
        command = tools.plain_command(tool, self.project, self.root)
        run = tools.run(command + args, self.root, max(self.deadline - time.monotonic(), 1.0), env)
        if run.missing:
            self.report("TOOL_NOT_INSTALLED", f"{tool} non installato", severity="warning")
            self.end(tool, "not_run")
        elif run.timed_out:
            self.report("TOOL_TIMEOUT", f"{tool} oltre {TIMEOUT_S:g} secondi")
            self.end(tool, "error")
        elif run.returncode not in (0, 1) or run.truncated:
            self.report("TOOL_ERROR", f"{tool} uscito con {run.returncode}: {(run.stderr or run.stdout)[:2000]}")
            self.end(tool, "error")
        else:
            return run
        return None

    def kubeconform(self, files: list[str]) -> None:
        options = _kubeconform_options(self.root, self.project)
        if options is None:
            self.report("TOOL_NOT_CONFIGURED", "kubeconform prende gli schemi dalla rete: indica `checks.kubeconform` "
                        "in project.yaml", severity="warning")
            return self.end("kubeconform", "not_run")
        args = ["-output", "json", "-verbose", "-strict", *options[0]]
        command = tools.plain_command("kubeconform", self.project, self.root)
        for argv in tools.batches(command + args, files, cwd=self.root):
            run = self.launch("kubeconform", argv[len(command):], options[1])
            if run is None:
                return None
            self.schemas(run, argv[len(command) + len(args):])
        return None

    def schemas(self, run: tools.ToolRun, files: list[str]) -> None:
        try:
            data = json.loads(run.stdout)
            rows = data["resources"]
            if not all(isinstance(r["filename"], str) and isinstance(r["status"], str) for r in rows):
                raise TypeError
        except (ValueError, RecursionError, KeyError, TypeError):
            self.report("TOOL_ERROR", f"uscita di kubeconform senza la forma attesa: {run.stderr[:2000]}")
            return self.end("kubeconform", "error")
        seen, state = set(), "pass"
        for row in rows:
            rel, status = row["filename"].replace("\\", "/").removeprefix("./"), row["status"]
            message = f"kubeconform {clip(row.get('kind'), 60)}/{clip(row.get('name'), 80)}: {clip(row.get('msg'), 2000)}"
            if status in ("", "statusEmpty"):  # un documento senza contenuto, fra due `---`
                continue
            seen.add(rel)
            if status == "statusValid":
                continue
            if status == "statusInvalid" or status == "statusError" and "could not find schema" not in message:
                self.report("LINT_ERROR", message, rel)
                state = "fail"
            else:
                self.report("MANIFEST_NOT_EVALUATED", message, rel, "warning")
                state = worst(state, "not_run")
        for rel in files:
            if rel.removeprefix("./") not in seen:
                self.report("MANIFEST_NOT_EVALUATED", "kubeconform non cita questo file", rel, "warning")
                state = worst(state, "not_run")
        if run.returncode and state == "pass":
            self.report("TOOL_ERROR", "kubeconform uscito con 1 senza risultati")
            state = "error"
        return self.end("kubeconform", state)

    def helm(self, chart: str, values: list[str]) -> None:
        args = ["lint", chart]
        for name in values:
            args += ["--values", name]
        run = self.launch("helm", args, False)
        if run is None:
            return None
        found = re.findall(r"^\[(ERROR|WARNING)\][ \t]*(.{0,2000})", f"{run.stdout}\n{run.stderr}", re.M)
        for level, message in found:
            self.report("LINT_ERROR", f"helm {message}", chart, "error" if level == "ERROR" else "warning")
        failed = any(level == "ERROR" for level, _ in found)
        if run.returncode and not failed:
            self.report("TOOL_ERROR", f"helm lint uscito con 1: {(run.stderr or run.stdout)[:2000]}", chart)
        return self.end("helm", "fail" if failed else "error" if run.returncode else "pass")


def lint(root: Path, arg: str, values: list[str] | None = None) -> tuple[str, list[Detail], dict]:
    details = CappedDetails()
    root, files, named = yamldocs.collect(
        Path(root), arg, lambda rel: _is_manifest_name(rel) or cicd.kind_of(rel, "") == "dockerfile", details)
    files = _manifests_only(root, files, named)
    skipped = bool(details.total)
    values = [_argument(root, name) for name in values or []]
    charts = [str(PurePosixPath(rel).parent) for rel in files if PurePosixPath(rel).name == "Chart.yaml"]
    inside = tuple(f"{chart}/" if chart != "." else "" for chart in charts)
    dockerfiles = [rel for rel in files if cicd.kind_of(rel, "") == "dockerfile"]
    manifests, states = [], ["not_run"] if skipped or not files else []
    for rel in files:
        if rel in dockerfiles or inside and rel.startswith(inside):
            continue
        kustomize = _is_kustomization(rel)
        if kustomize or "{{" in yamldocs.read(root, rel):
            details.add(Detail("MANIFEST_NOT_EVALUATED", "warning", "Non è un manifest: controlla l'uscita di "
                               "`kubectl kustomize`" if kustomize else "Contiene `{{`: forse un modello non espanso",
                               clip(rel)))
            states.append("not_run")
        else:
            manifests.append(f"./{rel}" if rel.startswith("-") else rel)
    with tempfile.TemporaryDirectory(prefix="avt-k8s-", ignore_cleanup_errors=True) as home:
        run = _Tools(root, sast._project(root), details, Path(home))
        if manifests:
            run.kubeconform(manifests)
        for chart in charts:  # un chart dentro `charts/` lo controlla quello che lo contiene
            if not any(chart != other and chart.startswith(f"{other}/") for other in charts):
                run.helm(f"./{chart}" if chart.startswith("-") else chart, values)
    if dockerfiles:
        state, found, more = cicd.check(root, dockerfiles)
        details.extend(as_lint(found))
        run.states["hadolint"] = state
    if not files:
        details.add(Detail("NO_FILES", "warning", "Nessun manifest, chart o Dockerfile", clip(arg)))
    return worst(*states, *run.states.values()), details.result(), {"files": len(files), "tools": run.states}


def _argument(root: Path, name: str) -> str:
    root, path = inputs.resolve(root, name, kind="file", label="--values", missing_code="INPUT_NOT_FOUND")
    rel = path.relative_to(root).as_posix()
    return f"./{rel}" if rel.startswith("-") else rel
