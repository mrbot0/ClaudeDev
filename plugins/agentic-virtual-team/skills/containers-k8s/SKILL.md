---
name: containers-k8s
description: Method for Agentic Virtual Team container images, Kubernetes manifests and Helm charts - multi-stage builds, bases pinned by digest, non-root users, resource requests and limits, probes, security contexts, network policies and per-environment values - with a policy check on every container and adapters for hadolint, kubeconform and helm lint.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# containers-k8s

## Quando usare questa skill

Quando scrivi o modifichi un Dockerfile, un manifest Kubernetes o un chart Helm. La precarica `ContainerOrchestration`. Il flusso del task è in `dev-tracking`.

## Dockerfile

- **Più stadi**: compilatori e dipendenze di sviluppo restano nello stadio di costruzione.
- **Base minima fissata per impronta**, con l'etichetta accanto per chi legge. L'impronta va aggiornata: chi lo fa (Renovate, Dependabot, una persona) sta scritto nel report, altrimenti la base invecchia con le sue vulnerabilità.
- **Utente non root con UID numerico**: `USER app` non basta a `runAsNonRoot`, perché Kubernetes non può verificare un nome.
- **Nessun segreto negli strati**: `ARG` ed `ENV` restano nell'immagine anche se cancellati dopo. Usa `RUN --mount=type=secret`.
- Prima lockfile e installazione, poi il codice. `.dockerignore` con `.git`, `.env`, `node_modules`.
- Forma a lista per `ENTRYPOINT`: con la forma a testo il processo non riceve `SIGTERM` e ogni rilascio aspetta la chiusura forzata.

```dockerfile
FROM python:3.12-slim@sha256:<impronta> AS build
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --locked --no-dev
COPY src ./src

FROM python:3.12-slim@sha256:<impronta>
WORKDIR /app
COPY --from=build /app /app
USER 10001
ENTRYPOINT ["/app/.venv/bin/python", "-m", "src.main"]
```

## Kubernetes

| Voce | Regola |
|---|---|
| Risorse | richieste di CPU e memoria e limite di memoria su ogni contenitore, anche di inizializzazione. Il limite di CPU è facoltativo: rallenta il contenitore anche con CPU libera |
| Sonde | `readinessProbe` controlla che il pod possa servire; `livenessProbe` solo che il processo non sia bloccato. **Mai il database nella `livenessProbe`**: un suo guasto riavvierebbe tutti i pod. Avvio lento: `startupProbe` |
| Sicurezza | `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `capabilities: {drop: [ALL]}`, `seccompProfile: {type: RuntimeDefault}` |
| Immagini | versione completa o impronta. Mai `latest`, nemmeno in staging |
| Rete | una `NetworkPolicy` che nega tutto in ingresso e una per ogni flusso previsto. Vale solo se il plugin di rete la applica: verificalo |
| Segreti | da un deposito esterno (External Secrets, CSI). Un `Secret` nel repository è in chiaro: base64 non cifra |
| Disponibilità | in produzione almeno 2 repliche, un `PodDisruptionBudget` che lasci spostare almeno un pod, `topologySpreadConstraints` |
| Identità | un `ServiceAccount` per servizio e `automountServiceAccountToken: false` se non chiama l'API |

```yaml
apiVersion: apps/v1
kind: Deployment
metadata: {name: api, labels: {app: api}}
spec:
  replicas: 2
  selector: {matchLabels: {app: api}}
  template:
    metadata: {labels: {app: api}}
    spec:
      serviceAccountName: api
      automountServiceAccountToken: false
      securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector: {matchLabels: {app: api}}
      containers:
        - name: api
          image: registry.example.com/api:1.8.2
          env:
            - name: DB_PASSWORD
              valueFrom: {secretKeyRef: {name: api-db, key: password}}
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
          resources: {requests: {cpu: 100m, memory: 128Mi}, limits: {memory: 256Mi}}
          readinessProbe: {httpGet: {path: /pronto, port: 8080}}
          livenessProbe: {httpGet: {path: /vivo, port: 8080}}
```

I numeri delle risorse vengono da una misura o dagli NFR. Se non ci sono, scrivi "stima" nel report.

**Un contenitore privilegiato** (o `hostPath`, `hostNetwork`, capacità oltre quelle di base) si usa solo con un motivo approvato dall'utente: chiudi con `NEEDS_CONTEXT`, che cosa serve e l'alternativa. Con l'approvazione lo script resta `fail`: riporta l'ID `APR` nel report, non cercare una forma che lo script non vede.

## Helm

- `values.yaml` contiene valori sicuri per lo sviluppo; un file per ambiente (`values-staging.yaml`, `values-prod.yaml`) solo con le differenze. Nessun segreto nei valori.
- Un valore obbligatorio usa `required`: meglio un errore di Helm che un'immagine senza etichetta.
- Le dipendenze del chart si fissano con `Chart.lock`.
- **Un modello non è un manifest**: le regole si controllano sull'uscita espansa, per ogni ambiente.

```
helm template <rilascio> <chart> --values <chart>/values-prod.yaml > <cartella di lavoro>/prod.yaml
```

La cartella di lavoro sta dentro il progetto ed è ignorata da git. Non applicare nulla con `helm upgrade` o `kubectl apply`: il rilascio è di `DeploymentOrchestrator`, e in produzione serve l'approvazione registrata.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/containers-k8s/scripts/k8s-policy.py" --root "${CLAUDE_PROJECT_DIR}" --manifests <file o cartella>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/containers-k8s/scripts/manifest-lint.py" --root "${CLAUDE_PROJECT_DIR}" --path <file o cartella> [--values <chart>/values-prod.yaml]
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `k8s-policy.py --manifests M` | regole su ogni contenitore di ogni documento | `RUNS_AS_ROOT`, `NO_RESOURCE_LIMITS`, `NO_PROBES`, `PRIVILEGED`, `LATEST_TAG`, `PLAINTEXT_SECRET`, `INPUT_INVALID` (`fail`); `MANIFEST_NOT_EVALUATED` (avviso, `not_run`) |
| `manifest-lint.py --path P [--values F]` | kubeconform sui manifest, `helm lint` sui chart, hadolint sui Dockerfile | `LINT_ERROR` (`fail`; avviso per i consigli di helm); `TOOL_NOT_INSTALLED`, `TOOL_NOT_CONFIGURED`, `MANIFEST_NOT_EVALUATED` (avviso, `not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT`, `CONFIG_INVALID` (`error`) |

Comuni: `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `NO_FILES`, `FILE_SKIPPED` (avviso, `not_run`).

**`k8s-policy.py`**
- Legge i `.yaml`, `.yml` e `.json` di una cartella, anche con più documenti, alias e `kind: List`. Un `.json` senza `apiVersion` né `kind` (`package.json`) si salta.
- Guarda contenitori normali, di inizializzazione ed effimeri. Le sonde si chiedono solo ai contenitori normali dei carichi che restano accesi; agli effimeri non si chiedono risorse, che l'API non ammette.
- Non conosce l'utente scritto nell'immagine: senza `runAsNonRoot: true` o un `runAsUser` diverso da zero è `RUNS_AS_ROOT`.
- `MANIFEST_NOT_EVALUATED`: tipi che non conosce (risorse di un operatore, `Rollout` di Argo, `Service` di Knative), modelli con `{{`, immagini calcolate (`${IMMAGINE}`), file che non sono manifest. Un modello Helm va espanso; per il resto fai la tabella qui sopra a mano e scrivilo.
- `PRIVILEGED`: `privileged`, `allowPrivilegeEscalation: true`, risorse e porte del nodo (`hostNetwork`, `hostPID`, `hostIPC`, `hostPort`), `hostPath` anche in un `PersistentVolume`, `procMount`, `hostProcess`, `seccompProfile: Unconfined`, capacità oltre quelle di base.
- `PLAINTEXT_SECRET`: variabili, argomenti e comandi dei contenitori, annotazioni, ogni voce di `Secret`, e in un `ConfigMap` anche i file `.yaml` o `.properties`. Il criterio è quello di `ci-pipeline`: un nome che finisce con una parola da segreto. Un nome che finisce in `secret` (`auth-secret`, `existingSecret`), o `secretKey` di External Secrets, di solito dice quale `Secret` si usa: se il valore ha la forma di un nome Kubernetes è `MANIFEST_NOT_EVALUATED`, e lo verifichi tu. I valori cifrati da SOPS (`ENC[AES256_GCM,…]`) e da Sealed Secrets non sono in chiaro.
- **Non controlla**: `allowPrivilegeEscalation` assente (vale vero: scrivi `false`), `capabilities.drop`, `readOnlyRootFilesystem`, `seccompProfile` assente, AppArmor, SELinux, `sysctls`, `NetworkPolicy`, repliche, permessi RBAC, contenuto delle sonde. Restano nella checklist. Con Kustomize un `kustomization.yaml` non è un manifest: controlla l'uscita di `kubectl kustomize <cartella>`, non i pezzi.

**`manifest-lint.py`**
- kubeconform prende gli schemi dalla rete, quindi parte solo se `project.yaml` dice da dove. `schemas` è una cartella con la struttura di `kubernetes-json-schema`; con `network: true` scarica da GitHub e serve il sì dell'utente.

```yaml
checks:
  kubeconform: {schemas: strumenti/schemi-k8s, version: "1.31.0"}
```

- Uno schema che manca (risorse di un operatore) è `MANIFEST_NOT_EVALUATED`, non un successo.
- `helm lint` controlla il chart, non le regole di sicurezza: dopo serve comunque `k8s-policy.py` sull'uscita espansa. Ripeti con `--values` di ogni ambiente.
- hadolint gira come in `review-cicd`, senza le configurazioni del progetto.

`not_run` ed `error` non sono un successo: scrivi nel report lo strumento mancante e i file non controllati, e fai la checklist lo stesso.
