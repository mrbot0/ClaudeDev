"""`k8s-policy.py` e `manifest-lint.py` (P8), con strumenti finti."""
import json
from pathlib import Path

import pytest
from fakes import FakeRunner

from avt import k8s, tools
from avt.errors import AvtError

POLICY = "skills/containers-k8s/scripts/k8s-policy.py"
LINT = "skills/containers-k8s/scripts/manifest-lint.py"
GOOD = """\
apiVersion: apps/v1
kind: Deployment
metadata: {name: web}
spec:
  template:
    spec:
      securityContext: {runAsNonRoot: true}
      containers:
        - name: web
          image: registry:5000/web:1.2
          resources: &r {requests: {cpu: 100m, memory: 64Mi}, limits: {memory: 64Mi}}
          livenessProbe: {httpGet: {path: /, port: 80}}
          readinessProbe: {httpGet: {path: /, port: 80}}
"""
INIT = "      initContainers:\n        - {name: init, image: 'a:1', resources: *r%s}\n"


def put(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return rel


def codes(root, text, rel="k8s/web.yaml"):
    put(root, rel, text)
    status, details, _ = k8s.policy(root, rel)
    return status, [d.code for d in details]


def test_good_manifest(project_root):
    assert codes(project_root, GOOD) == ("pass", [])
    assert codes(project_root, GOOD + INIT % "") == ("pass", [])


@pytest.mark.parametrize("old,new,code", [
    ("{runAsNonRoot: true}", "{}", "RUNS_AS_ROOT"),
    ("{runAsNonRoot: true}", "{runAsNonRoot: true, runAsUser: 0}", "RUNS_AS_ROOT"),
    ("name: web\n          image", "name: web\n          securityContext: {runAsNonRoot: false}\n          image",
     "RUNS_AS_ROOT"),
    ("limits: {memory: 64Mi}", "limits: {}", "NO_RESOURCE_LIMITS"),
    ("cpu: 100m, ", "", "NO_RESOURCE_LIMITS"),
    ("livenessProbe: {httpGet: {path: /, port: 80}}", "livenessProbe: {}", "NO_PROBES"),
    ("web:1.2", "web:latest", "LATEST_TAG"), ("web:1.2", "web", "LATEST_TAG"),
    ("web:1.2", "web:1.2@sha256:abc", "LATEST_TAG"),
    ("{runAsNonRoot: true}", "{runAsNonRoot: true}\n      hostNetwork: true", "PRIVILEGED"),
    ("{runAsNonRoot: true}", "{runAsNonRoot: true}\n      volumes: [{name: a, hostPath: {path: /}}]", "PRIVILEGED"),
    ("name: web\n          image", "name: web\n          securityContext: {allowPrivilegeEscalation: true}\n          image", "PRIVILEGED"),
    ("name: web\n          image", "name: web\n          securityContext: {procMount: Unmasked}\n          image", "PRIVILEGED"),
    ("name: web\n          image", "name: web\n          securityContext: {windowsOptions: {hostProcess: true}}\n          image", "PRIVILEGED"),
    ("name: web\n          image", "name: web\n          securityContext: {seccompProfile: {type: Unconfined}}\n          image", "PRIVILEGED"),
    ("name: web\n          image", "name: web\n          ports: [{containerPort: 80, hostPort: 80}]\n          image", "PRIVILEGED"),
    ("{runAsNonRoot: true}", "{runAsNonRoot: true}\n      hostPID: true", "PRIVILEGED"),
    ("{runAsNonRoot: true}", "{runAsNonRoot: true}\n      hostIPC: true", "PRIVILEGED"),
    ("{runAsNonRoot: true}", "{runAsNonRoot: true, seccompProfile: {type: Unconfined}}", "PRIVILEGED"),
    ("{runAsNonRoot: true}", "{runAsNonRoot: true, windowsOptions: {hostProcess: true}}", "PRIVILEGED"),
    ("limits: {memory: 64Mi}", "limits: {memory: '0'}", "NO_RESOURCE_LIMITS"),
    ("limits: {memory: 64Mi}", "limits: {memory: 0Mi}", "NO_RESOURCE_LIMITS"),
    ("livenessProbe: {httpGet: {path: /, port: 80}}\n", "\n", "NO_PROBES"),
    ("name: web\n          image", "name: web\n          securityContext: {privileged: true}\n          image",
     "PRIVILEGED"),
    ("name: web\n          image", "name: web\n          securityContext: {capabilities: {add: [SYS_ADMIN]}}\n"
     "          image", "PRIVILEGED")])
def test_rules(project_root, old, new, code):
    assert old in GOOD
    assert codes(project_root, GOOD.replace(old, new, 1)) == ("fail", [code])


def test_baseline_is_not_privileged(project_root):
    more = ("name: web\n          securityContext: {privileged: false, procMount: Default, capabilities: {add: [CHOWN]},"
            " seccompProfile: {type: RuntimeDefault}}\n          ports: [{containerPort: 80}]\n          image")
    assert codes(project_root, GOOD.replace("name: web\n          image", more)) == ("pass", [])


def test_digest(project_root):
    assert codes(project_root, GOOD.replace("web:1.2", "web@sha256:" + "a" * 64)) == ("pass", [])


@pytest.mark.parametrize("extra,code", [(", securityContext: {privileged: true}", "PRIVILEGED"),
                                        (", securityContext: {runAsUser: 0}", "RUNS_AS_ROOT")])
def test_init_and_ephemeral_containers(project_root, extra, code):
    assert codes(project_root, GOOD + INIT % extra) == ("fail", [code])
    ephemeral = (INIT % extra).replace("initContainers", "ephemeralContainers").replace(", resources: *r", "")
    assert codes(project_root, GOOD + ephemeral) == ("fail", [code])
    assert codes(project_root, GOOD + (INIT % "").replace("'a:1'", "a")) == ("fail", ["LATEST_TAG"])


def test_many_documents_lists_and_jobs(project_root):
    bad = GOOD.replace("web:1.2", "web")
    assert codes(project_root, GOOD + "---\n" + bad + "---\n") == ("fail", ["LATEST_TAG"])
    pod = ("{apiVersion: v1, kind: Pod, metadata: {name: p}, spec: {containers: [{name: a, image: a,"
           " securityContext: {runAsUser: 5}, resources: {limits: {cpu: 1, memory: 1Mi}}}], restartPolicy: Never}}")
    assert codes(project_root, "apiVersion: v1\nkind: List\nitems:\n- " + pod) == ("fail", ["LATEST_TAG"])
    cron = ("apiVersion: batch/v1\nkind: CronJob\nmetadata: {name: c}\nspec: {jobTemplate: {spec: {template: {spec: "
            "{containers: [{name: a, image: 'a:1', securityContext: {privileged: true, runAsUser: 5},"
            " resources: {limits: {cpu: 1, memory: 1Mi}}}]}}}}}\n")
    assert codes(project_root, cron) == ("fail", ["PRIVILEGED"])
    # le sonde si chiedono a ciò che resta acceso, non a un lavoro né a un'inizializzazione
    assert codes(project_root, cron.replace("privileged: true, ", "")) == ("pass", [])
    volume = "apiVersion: v1\nkind: PersistentVolume\nmetadata: {name: a}\nspec: {%s: {path: /}}\n"
    assert codes(project_root, volume % "hostPath") == ("fail", ["PRIVILEGED"])
    assert codes(project_root, volume % "nfs") == ("pass", [])
    route = "apiVersion: gateway.networking.k8s.io/v1\nkind: HTTPRoute\nmetadata: {name: a}\n"
    assert codes(project_root, "# x\n---\n" + route + "---\n# fine\n") == ("pass", [])


@pytest.mark.parametrize("text", [
    "apiVersion: argoproj.io/v1alpha1\nkind: Rollout\nmetadata: {name: a}\n",
    "apiVersion: serving.knative.dev/v1\nkind: Service\nmetadata: {name: a}\n",
    "apiVersion: v1\nkind: List\nitems: []\n", "apiVersion: apps/v1\nkind: DeploymentList\nitems: []\n", "---\n---\n",
    GOOD + "      initContainers: {name: i, image: 'a:latest', securityContext: {privileged: true}}\n",
    GOOD + "      ephemeralContainers: x\n", GOOD + "      volumes: {name: a, hostPath: {path: /}}\n",
    "resources: [a.yaml]\n", "replicas: 2\n", "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: a}\n",
    GOOD.replace("registry:5000/web:1.2", "'{{ .Values.image }}'"),
    "{{- if .Values.on }}\n" + GOOD + "{{- end }}\n", GOOD.replace("registry:5000/web:1.2", "${IMAGE}")])
def test_not_evaluated_is_never_pass(project_root, text):
    assert codes(project_root, text) == ("not_run", ["MANIFEST_NOT_EVALUATED"])


def test_plaintext_secret(project_root):
    secret = "apiVersion: v1\nkind: Secret\nmetadata: {name: a}\ndata: {db: aHVudGVyMg==}\n"
    status, details, _ = k8s.policy(project_root, put(project_root, "s.yaml", secret))
    assert status == "fail" and details[0].code == "PLAINTEXT_SECRET" and "aHVud" not in details[0].message
    env = GOOD.replace("name: web\n          image",
                       "name: web\n          env: [{name: DB_PASSWORD, value: Zx81hunter2}]\n          image")
    assert codes(project_root, env) == ("fail", ["PLAINTEXT_SECRET"])
    ref = env.replace("value: Zx81hunter2", "valueFrom: {secretKeyRef: {name: a, key: password}}")
    assert codes(project_root, ref) == ("pass", [])


S = "Zx81hunter2"


@pytest.mark.parametrize("line", [
    f"args: ['--password', '{S}']", f"args: ['--password={S}']", f"command: [sh, -c, 'export TOKEN={S}; x']"])
def test_secret_in_a_command(project_root, line):
    text = GOOD.replace("name: web\n          image", f"name: web\n          {line}\n          image")
    assert codes(project_root, text) == ("fail", ["PLAINTEXT_SECRET"])


@pytest.mark.parametrize("kind,body,expected", [
    ("ConfigMap", f"data: {{db.password: {S}}}", "fail"), ("ConfigMap", f"data:\n  a.properties: |\n    a=1\n    db.password={S}", "fail"),
    ("ConfigMap", "data:\n  app.yaml: |\n    db:\n      password: correcthorse", "fail"),
    ("ConfigMap", "data:\n  app.yaml: |\n    db:\n      password: ${DB_PASSWORD}\n      token_ttl: 60s", "pass"),
    ("ConfigMap", "data:\n  app.yaml: |\n    password: abc${DB}", "not_run"),
    ("ConfigMap", "data: {MAX_TOKENS: '4096', TOKEN_TTL: 60s}", "pass"),
    ("Secret", "type: Opaque", "pass"), ("Secret", "stringData: {a: '${A}'}", "pass"),
    ("Secret", "stringData: {a: '${A}', b: '12345678'}", "fail"), ("Secret", "stringData: {a: 'x-${A}'}", "not_run"),
    ("Secret", "stringData:\n  app.yaml: |\n    host: ${HOST}\n    password: correcthorse", "fail"),
    ("Secret", "data: {a: [b]}", "not_run")])
def test_every_entry_is_judged_alone(project_root, kind, body, expected):
    text = f"apiVersion: v1\nkind: {kind}\nmetadata: {{name: a}}\n{body}\n"
    status, details, _ = k8s.policy(project_root, put(project_root, "a.yaml", text))
    assert status == expected and not any(S in d.message or "horse" in d.message for d in details)


@pytest.mark.parametrize("note", [f"{{db-password: {S}}}", f"{{a: '{{\"password\":\"{S}\"}}'}}"])
def test_secret_in_an_annotation(project_root, note):
    assert codes(project_root, GOOD.replace("{name: web}", f"{{name: web, annotations: {note}}}", 1)) == (
        "fail", ["PLAINTEXT_SECRET"])


def _other(kind, spec):
    return f"apiVersion: example.com/v1\nkind: {kind}\nmetadata: {{name: a}}\nspec: {spec}\n"


@pytest.mark.parametrize("text,leak", [
    (_other("ExternalSecret", "{data: [{secretKey: password, remoteRef: {key: prod/db, property: password}}]}"), False),
    (_other("ExternalSecret", f"{{data: [{{secretKey: {S}}}]}}"), True),
    (_other("SealedSecret", "{encryptedData: {password: AgBy3i4OJSWK81PiTySSx}}"), False),
    (_other("SealedSecret", f"{{encryptedData: {{password: {S}}}}}"), True),
    (_other("SealedSecret", "{altro: {password: AgBy3i4OJSWK81PiTySSx}}"), True)])
def test_encrypted_and_external_secrets_are_not_leaks(project_root, text, leak):
    """I depositi che la skill raccomanda. Il tipo resta sconosciuto, quindi mai `pass`."""
    status, found = codes(project_root, text)
    assert status == ("fail" if leak else "not_run") and ("PLAINTEXT_SECRET" in found) is leak


def test_secret_encrypted_by_sops(project_root):
    text = "apiVersion: v1\nkind: Secret\nmetadata: {name: a}\nstringData: {password: '%s'}\n"
    assert codes(project_root, text % "ENC[AES256_GCM,data:abc,iv:x,tag:y,type:str]")[0] == "pass"
    assert codes(project_root, text % f"ENC[AES256_GCM,data:abc] {S}")[0] == "fail"


INGRESS = "apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: a\n  annotations:\n    nginx.ingress.kubernetes.io/"


@pytest.mark.parametrize("text,expected", [
    (INGRESS + "auth-secret: basic-auth\n", "not_run"), (INGRESS + "auth-tls-secret: default/ca-secret\n", "not_run"),
    (INGRESS + f"auth-secret: {S}\n", "fail"), (INGRESS + f"auth-secret: default/{S}\n", "fail"),
    (INGRESS + "auth-token: basic-auth\n", "fail"),
    (GOOD.replace("name: web\n          image", "name: web\n          args: ['--auth-secret=db-auth']\n          image"), "not_run"),
    *((f"apiVersion: v1\nkind: ConfigMap\nmetadata: {{name: a}}\ndata:\n  a.yaml: |\n    {line}\n", expected) for line, expected in (
        ("existingSecret: db-auth", "not_run"), (f"clientSecret: {S}", "fail"), ("sonar.projectKey=acme", "pass"),
        ("ssl_certificate_key /etc/ssl/a.key;", "pass")))])
def test_the_name_of_a_secret_is_not_its_value(project_root, text, expected):
    """Un nome che finisce in `secret` di solito indica un oggetto `Secret`."""
    codes_seen = {"fail": ["PLAINTEXT_SECRET"], "not_run": ["MANIFEST_NOT_EVALUATED"], "pass": []}[expected]
    status, found = codes(project_root, text)
    assert status == expected and sorted(set(found)) == codes_seen


def test_the_manifest_of_the_skill_passes(project_root):
    page = (Path(__file__).parents[1] / "skills/containers-k8s/SKILL.md").read_text(encoding="utf-8")
    text = page.split("```yaml\n", 1)[1].split("```", 1)[0]
    assert "topologySpreadConstraints" in text and "secretKeyRef" in text
    assert codes(project_root, text) == ("pass", [])


def test_inputs(project_root):
    for text, code in (("a: [", "INPUT_INVALID"), (GOOD + "kind: Pod\n", "INPUT_INVALID")):
        assert codes(project_root, text) == ("fail", [code])
    (project_root / "vuota").mkdir()
    assert k8s.policy(project_root, "vuota")[0] == "not_run"
    assert codes(project_root, "", "vuoto.yaml") == ("not_run", ["MANIFEST_NOT_EVALUATED"])
    for path, code in (("manca", "INPUT_NOT_FOUND"), ("..", "INPUT_OUTSIDE_ROOT")):
        with pytest.raises(AvtError) as error:
            k8s.policy(project_root, path)
        assert error.value.code == code


# ---------------------------------------------------------------- strumenti
def kubeconform(*resources):
    return json.dumps({"resources": [
        {"filename": f, "kind": "Deployment", "name": "web", "version": "apps/v1", "status": s, "msg": m}
        for f, s, m in resources], "summary": {}})


def configure(root, text):
    put(root, ".team-memory/config/project.yaml", "schema_version: 1\nchecks: {kubeconform: " + text + "}\n")


def test_kubeconform_needs_a_declared_source(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch)
    put(project_root, "k8s/web.yaml", GOOD)
    status, details, _ = k8s.lint(project_root, "k8s")
    assert status == "not_run" and [d.code for d in details] == ["TOOL_NOT_CONFIGURED"] and not fake.calls


def test_kubeconform(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch)
    put(project_root, "k8s/web.yaml", GOOD)
    (project_root / "schemi").mkdir()
    configure(project_root, "{schemas: schemi, version: '1.31.0'}")
    assert [d.code for d in k8s.lint(project_root, "k8s")[1]] == ["TOOL_NOT_INSTALLED"]
    fake.set("kubeconform", stdout=kubeconform(("k8s/web.yaml", "statusValid", "")))
    assert k8s.lint(project_root, "k8s")[0] == "pass"
    argv = fake.argvs("kubeconform")[-1]
    assert argv[argv.index("-schema-location") + 1].endswith("schemi") and argv[-1] == "k8s/web.yaml"
    fake.set("kubeconform", 1, kubeconform(("k8s/web.yaml", "statusInvalid", "replicas: atteso integer")))
    status, details, _ = k8s.lint(project_root, "k8s")
    assert status == "fail" and details[0].code == "LINT_ERROR" and "replicas" in details[0].message
    fake.set("kubeconform", 1, kubeconform(("k8s/web.yaml", "statusError", "could not find schema for X")))
    assert k8s.lint(project_root, "k8s")[0] == "not_run"
    fake.set("kubeconform", 0, kubeconform())  # un file che lo strumento non cita non è controllato
    assert k8s.lint(project_root, "k8s")[0] == "not_run"
    empty = ("k8s/web.yaml", "", "")  # un documento vuoto fra due `---`
    fake.set("kubeconform", stdout=kubeconform(("k8s/web.yaml", "statusValid", ""), empty))
    assert k8s.lint(project_root, "k8s")[0] == "pass"
    fake.set("kubeconform", stdout=kubeconform(empty))
    assert k8s.lint(project_root, "k8s")[0] == "not_run"
    for spec in ({"returncode": 1, "stdout": ""}, {"returncode": 0, "stdout": "[]"}, {"timed_out": True}):
        fake.set("kubeconform", **spec)
        assert k8s.lint(project_root, "k8s")[0] == "error"


def test_kustomization_is_not_a_manifest(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("kubeconform")
    put(project_root, "k8s/kustomization.yaml", "resources: [a.yaml]\n")
    configure(project_root, "{network: true}")
    status, details, _ = k8s.lint(project_root, "k8s")
    assert status == "not_run" and [d.code for d in details] == ["MANIFEST_NOT_EVALUATED"] and not fake.calls


def test_tools_environment(project_root, monkeypatch):
    """Senza `network: true` la rete è chiusa, e nessuna opzione arriva dall'ambiente dell'utente."""
    seen = []

    def run(argv, cwd, timeout, env=None):
        seen.append((argv, env))
        return tools.ToolRun("x", argv, 0, kubeconform(("k8s/web.yaml", "statusValid", "")), "", False, False, False, 1)
    monkeypatch.setattr(tools, "run", run)
    monkeypatch.setenv("HELM_NAMESPACE", "x")
    monkeypatch.setenv("KUBECONFIG", "x")
    put(project_root, "k8s/web.yaml", GOOD)
    (project_root / "schemi").mkdir()
    for config, closed in (("{schemas: schemi}", True), ("{network: true}", False)):
        configure(project_root, config)
        assert k8s.lint(project_root, "k8s")[0] == "pass"
        argv, env = seen[-1]
        assert ("HTTPS_PROXY" in env) is closed and "-strict" in argv and "-verbose" in argv
        assert env["HELM_NAMESPACE"] is None and env["KUBECONFIG"] is None


@pytest.mark.parametrize("value", ["x", "{schemas: ../fuori}", "{schemas: 'https://x'}", "{network: si}", "{altro: 1}"])
def test_kubeconform_bad_config(project_root, value):
    put(project_root, "k8s/web.yaml", GOOD)
    configure(project_root, value)
    with pytest.raises(AvtError) as error:
        k8s.lint(project_root, "k8s")
    assert error.value.code == "CONFIG_INVALID"


def test_helm(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch)
    put(project_root, "chart/Chart.yaml", "apiVersion: v2\nname: a\nversion: 1.0.0\n")
    put(project_root, "chart/values.yaml", "a: 1\n")
    put(project_root, "chart/templates/web.yaml", "{{ x }}\n")
    assert [d.code for d in k8s.lint(project_root, "chart")[1]] == ["TOOL_NOT_INSTALLED"]
    fake.set("helm", stdout="==> Linting chart\n[INFO] Chart.yaml: icon is recommended\n")
    assert k8s.lint(project_root, "chart", ["chart/values.yaml"])[0] == "pass"
    assert fake.argvs("helm")[-1] == ["helm", "lint", "chart", "--values", "chart/values.yaml"]
    fake.set("helm", 1, "[ERROR] templates/: parse error password=Zx81hunter2\n")
    status, details, _ = k8s.lint(project_root, "chart")
    assert status == "fail" and details[0].code == "LINT_ERROR" and "Zx81" not in details[0].message
    fake.set("helm", 1, "boh")
    assert k8s.lint(project_root, "chart")[0] == "error"


def test_dockerfile_goes_to_hadolint(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch)
    put(project_root, "app/Dockerfile", "FROM a\n")
    fake.set("hadolint", 1, json.dumps([{"file": "d0/Dockerfile", "code": "DL3006", "line": 1, "level": "warning",
                                         "message": "tag"}]))
    status, details, _ = k8s.lint(project_root, "app")
    assert status == "fail" and details[0].code == "LINT_ERROR"
    assert k8s.lint(project_root, "app/Dockerfile")[0] == "fail"


def test_cli(project_root, run_script):
    put(project_root, "k8s/web.yaml", GOOD)
    assert run_script(POLICY, "--root", str(project_root), "--manifests", "k8s")[0] == 0
    code, data = run_script(LINT, "--root", str(project_root), "--path", "k8s")
    assert code == 3 and data["details"][0]["code"] == "TOOL_NOT_CONFIGURED"


@pytest.mark.parametrize("own,pod,code", [
    ("seccompProfile: null", "seccompProfile: {type: Unconfined}", "PRIVILEGED"),
    ("runAsUser: null", "runAsUser: 0", "RUNS_AS_ROOT")])
def test_null_in_a_container_inherits_from_the_pod(project_root, own, pod, code):
    text = ("apiVersion: v1\nkind: Pod\nmetadata: {name: a}\nspec:\n  securityContext: {runAsNonRoot: true, %s}\n"
            "  containers: [{name: a, image: 'a:1', securityContext: {%s}}]\n")
    assert code in codes(project_root, text % (pod, own))[1]
    assert code not in codes(project_root, text % ("fsGroup: 1", own))[1]


@pytest.mark.parametrize("indent", [None, 2, "\t"])
def test_json_manifests_of_a_folder_are_read(project_root, indent):
    put(project_root, "k8s/web.yaml", GOOD)
    put(project_root, "k8s/package.json", '{"name": "x", "token": "Zx81hunter2"}')
    assert k8s.policy(project_root, "k8s")[0] == "pass"
    put(project_root, "k8s/pod.json", json.dumps({"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "a"}, "spec": {
        "hostNetwork": True, "containers": [{"name": "a", "image": "a:1"}]}}, indent=indent))
    status, details, extra = k8s.policy(project_root, "k8s")
    assert status == "fail" and extra["files"] == 2 and "PRIVILEGED" in [d.code for d in details]
    put(project_root, "k8s/pod.json", "{non è json")
    assert k8s.policy(project_root, "k8s")[0] != "pass"


def test_an_invalid_digest_does_not_show_credentials(project_root):
    image = "https://me:Zx81hunter2@r.example.com/a@sha256:abc"
    put(project_root, "k8s/web.yaml", f"apiVersion: v1\nkind: Pod\nmetadata: {{name: a}}\nspec: {{containers: [{{name: a, image: '{image}'}}]}}\n")
    details = k8s.policy(project_root, "k8s/web.yaml")[1]
    assert "LATEST_TAG" in [d.code for d in details] and "Zx81hunter2" not in str(details)
