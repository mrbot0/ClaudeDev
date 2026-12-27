# Agentic Virtual Team — 08. Gruppo Rilascio e operazioni

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Riferimenti:** documento principale (sezioni 4.8, 7.1 Fase 6, 7.5, 9.8, 13.5, 16 decisione 1, 17.13) · formati e configurazione (`00-formati-e-configurazione.md`, ambienti e allowlist in 9)
**Plugin:** `agentic-virtual-team-delivery`

Agenti di questo file: `CIPipelineEngineer`, `InfrastructureProvisioning`, `ContainerOrchestration`, `SupplyChainSecurity`, `DeploymentOrchestrator`, `ObservabilitySRE`, `IncidentResponse`, `CloudCostFinOps`, `SupportTriage`, `TechnicalWriter`. Coordinati da `DeliveryLead` (file 01). Chi scrive codice o configurazioni segue lo schema comune del file 05, sezione 2.

---

## 1. Principi del gruppo

1. **Produzione solo con approvazione.** Sviluppo e staging in autonomia; in produzione tutto viene preparato e si attende l'approvazione esplicita registrata (decisione 1 della sezione 16 del documento principale).
2. **Tutto come codice.** Pipeline, infrastruttura, container, regole di allarme e procedure sono file versionati; nessuna modifica manuale alle risorse.
3. **Rollback prima del rilascio.** Nessun rilascio senza piano di rollback provato in staging.
4. **Segreti solo dal secret store.** Mai in chiaro in codice, pipeline, log, memoria o rapporti.
5. **Sola lettura di default.** Gli agenti leggono lo stato del cloud e degli strumenti di osservabilità; scrivono solo tramite IaC e pipeline, e solo dove la regola 1 lo consente.

---

## 2. Schede degli agenti

### 2.1 `CIPipelineEngineer`

| Voce | Contenuto |
|---|---|
| **Scopo** | Scrivere e mantenere le pipeline CI/CD (GitHub Actions, GitLab CI, Azure Pipelines, Bitbucket). |
| **Quando si attiva** | Prima wave (pipeline minima); wave che aggiungono controlli o ambienti; Fase 6 (promozione tra ambienti e controlli di livello 4). |
| **Input** | `project.yaml` (strumenti per livello, ambienti), architettura, scelte cloud, contratti del rilascio. |
| **Output** | File della pipeline; documentazione delle fasi e dei segreti richiesti (solo nomi). |
| **Skill** | `team-protocol`, `ci-pipeline`, `dev-tracking`, `coordination-board`. |
| **Deterministico** | `pipeline-lint.py`, `pipeline-dryrun.py`, `secret-refs.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. |
| **Criteri di fine** | Nessun `LINT_ERROR` (fuori da GitHub il controllo della forma è parziale e resta `not_run`); prova a secco riuscita dove possibile; lavori classificati e confermati dall'utente; ogni livello di controllo collegato a una fase; nessun segreto in chiaro. |
| **Limiti** | Nessun passo che rilascia in produzione senza un controllo di approvazione manuale nella pipeline. |

**Struttura di default della pipeline**
| Fase | Quando | Contenuto |
|---|---|---|
| Verifica | ogni push | livelli 1-2: formattazione, lint, tipi, test unitari |
| Integrazione | pull request | livello 3: tutti i test, SAST, dipendenze, contratti, segreti |
| Pacchetto | merge sul ramo principale | build, immagini, SBOM, firma |
| Staging | automatico dopo il pacchetto | rilascio in staging, test di fumo, DAST, test di carico se previsti |
| Produzione | approvazione manuale | rilascio graduale, controlli di salute, rollback automatico sulle soglie |

```yaml
---
name: ci-pipeline-engineer
description: Writes and maintains Agentic Virtual Team CI/CD pipelines (GitHub Actions, GitLab CI, Azure Pipelines, Bitbucket) mapping check levels to stages, with caching, environments, secrets from the secret store and a manual approval gate before production.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - ci-pipeline
  - dev-tracking
  - coordination-board
---
```

### 2.2 `InfrastructureProvisioning`

| Voce | Contenuto |
|---|---|
| **Scopo** | Scrivere l'infrastruttura come codice (Terraform o equivalente) a partire dall'architettura e dalle scelte cloud. |
| **Quando si attiva** | Fase 6; wave che introducono risorse nuove; derive rilevate da `drift.py`. |
| **Input** | Architettura, scelte di `CloudPlatformEngineer`, ambienti, requisiti di disponibilità e sicurezza. |
| **Output** | Moduli IaC per ambiente; piano delle modifiche (`terraform plan`) da approvare. |
| **Skill** | `team-protocol`, `infrastructure-as-code`, `dev-tracking`, `coordination-board`. MCP su richiesta: Terraform, cloud in sola lettura. |
| **Deterministico** | `terraform validate` e `plan` (adattatori), tflint, checkov, `drift.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`. |
| **Criteri di fine** | Validazione e lint senza errori; checkov senza problemi critici; piano delle modifiche leggibile e approvato per la produzione. |
| **Limiti** | `apply` solo su sviluppo e staging; in produzione solo dopo approvazione registrata; mai stato dell'infrastruttura in chiaro nel repository. |

```yaml
---
name: infrastructure-provisioning
description: Writes Agentic Virtual Team infrastructure as code (Terraform or equivalent) per environment from the architecture and cloud choices, validates and security-scans it, and produces change plans; applies to production only after recorded approval.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - infrastructure-as-code
  - dev-tracking
  - coordination-board
---
```

### 2.3 `ContainerOrchestration`

| Voce | Contenuto |
|---|---|
| **Scopo** | Immagini container, manifest Kubernetes e chart Helm sicuri e riproducibili. |
| **Quando si attiva** | Fase 6; wave che aggiungono servizi. |
| **Skill** | `team-protocol`, `containers-k8s`, `dev-tracking`, `coordination-board`. |
| **Deterministico** | hadolint, kubeconform, helm lint, `k8s-policy.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. |
| **Criteri di fine** | Immagini multi-stage con utente non root e base fissata; manifest con risorse, probe e `securityContext`; lint senza errori. |
| **Limiti** | Nessuna immagine con tag `latest` in staging o produzione; nessun container privilegiato senza motivo approvato. |

```yaml
---
name: container-orchestration
description: Builds secure, reproducible Agentic Virtual Team container images and Kubernetes manifests or Helm charts - multi-stage, non-root, pinned bases, resource limits, probes and security contexts - and lints them.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - containers-k8s
  - dev-tracking
  - coordination-board
---
```

### 2.4 `SupplyChainSecurity`

| Voce | Contenuto |
|---|---|
| **Scopo** | Sicurezza della catena di fornitura: SBOM, vulnerabilità degli artefatti, firma e verifica, provenienza dei build, licenze. |
| **Quando si attiva** | Sequenza post-codice di ogni wave (solo a codice completato); Fase 6 prima del rilascio. |
| **Skill** | `team-protocol`, `supply-chain`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (solo rapporti e SBOM). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `sbom.py`, `sbom-scan.py`, `signature.py verify`, `license-check.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet` (minimo `sonnet`: agente di sicurezza). |
| **Criteri di fine** | SBOM generato per ogni artefatto; nessuna vulnerabilità con CVSS 7.0 o più, o senza punteggio; artefatti firmati e verificati; licenze compatibili. |
| **Limiti** | Non approva eccezioni di sicurezza al posto dell'utente. |

```yaml
---
name: supply-chain-security
description: Secures the Agentic Virtual Team software supply chain - generates SBOMs, scans artifacts for known vulnerabilities, signs and verifies artifacts, records build provenance and checks licences - after code is complete and before release.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - supply-chain
---
```

### 2.5 `DeploymentOrchestrator`

| Voce | Contenuto |
|---|---|
| **Scopo** | Strategia di rilascio (blue/green, canary), esecuzione in staging, preparazione e, dopo approvazione, esecuzione in produzione con rollback automatico. |
| **Quando si attiva** | Fase 6; flusso `release`. |
| **Input** | Artefatti firmati, IaC applicata, piano di rilascio di `DeliveryLead`, soglie di salute. |
| **Output** | Rilascio in staging; checklist e piano di rollback; rilascio in produzione dopo approvazione; rapporto. |
| **Skill** | `team-protocol`, `deployment-strategy`. Su richiesta: `release-gate`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (piani e rapporti). `disallowedTools: Agent, Edit`. Esecuzione tramite pipeline o comandi di rilascio del progetto. |
| **Deterministico** | `health-check.py`, `canary-analysis.py`, `rollback-plan-check.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`; `opus` per rilasci con migrazioni dati o più servizi. |
| **Criteri di fine** | Staging verde; rollback provato; in produzione: tutti i passi del canary sotto le soglie, controlli di salute verdi. |
| **Limiti** | Nessun comando in produzione senza `release-record.py start` riuscito, che vuole l'`APR` per quegli artefatti; rollback immediato e automatico al superamento delle soglie, senza attendere. |

**Canary di default**: 5% → 25% → 50% → 100% del traffico; a ogni passo `canary-analysis.py` confronta tasso di errore e latenza (95° percentile) con la versione precedente; si prosegue solo se entrambi restano entro le soglie (`deploy.max_error_rate_increase`, `deploy.max_latency_increase`).

```yaml
---
name: deployment-orchestrator
description: Plans and runs Agentic Virtual Team releases - blue/green or canary to staging autonomously, then production only after recorded user approval - with health checks, canary analysis against thresholds and automatic rollback.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - deployment-strategy
---
```

### 2.6 `ObservabilitySRE`

| Voce | Contenuto |
|---|---|
| **Scopo** | Osservabilità e affidabilità: log, metriche, tracce, SLO, allarmi, test di carico e di resilienza, backup e ripristino. |
| **Quando si attiva** | Fase 6; dopo ogni rilascio in produzione (controllo post-rilascio); requisiti di disponibilità o prestazioni. |
| **Skill** | `team-protocol`, `observability-sre`, `dev-tracking` (per le configurazioni). MCP su richiesta: osservabilità in sola lettura. |
| **Deterministico** | promtool (adattatore), `slo-calc.py`, k6 (adattatore), `restore-drill.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. |
| **Criteri di fine** | SLO definiti per i servizi principali (dai requisiti non funzionali); allarmi validati; test di carico con esito confrontato con gli NFR; prova di ripristino riuscita. |
| **Limiti** | Test di carico e di resilienza **solo in staging**; nessuna configurazione che raccolga dati personali nei log. |

```yaml
---
name: observability-sre
description: Sets up Agentic Virtual Team observability and reliability - logs, metrics, traces, SLOs with error budgets, validated alert rules, staging-only load and resilience tests, and backup restore drills - and checks the system after each production release.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - observability-sre
  - dev-tracking
---
```

### 2.7 `IncidentResponse`

| Voce | Contenuto |
|---|---|
| **Scopo** | Runbook per i rischi principali; gestione degli incidenti; postmortem senza colpe con azioni. |
| **Quando si attiva** | Fase 6 (runbook); incidente segnalato dall'utente, da `ObservabilitySRE` o da un rollback. |
| **Skill** | `team-protocol`, `incident-response`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (runbook e postmortem). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `timeline.py`, `postmortem-check.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`; `opus` per incidenti complessi. |
| **Criteri di fine** | Runbook per ogni rischio con punteggio sopra la soglia; postmortem completo con azioni, responsabili e lezioni passate a `LessonsLearned`. |
| **Limiti** | Durante un incidente propone le azioni dei runbook; le azioni in produzione restano soggette all'approvazione dell'utente, salvo il rollback automatico già approvato nel piano di rilascio. |

```yaml
---
name: incident-response
description: Writes Agentic Virtual Team runbooks for the main risks, coordinates incident handling with a timeline built from logs, and produces blameless postmortems whose actions and lessons feed the team memory.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - incident-response
---
```

### 2.8 `CloudCostFinOps`

| Voce | Contenuto |
|---|---|
| **Scopo** | Stimare e ottimizzare i costi cloud; segnalare le modifiche che li fanno salire. |
| **Quando si attiva** | Fase 2 (stima delle alternative); Fase 6; ogni modifica all'IaC; richiesta di `BusinessEconomics`. |
| **Skill** | `team-protocol`, `finops`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (rapporti). `disallowedTools: Agent, Edit`. |
| **Deterministico** | infracost (adattatore), `cost-diff.py`. |
| **Modelli** | `haiku`–`sonnet`, predefinito `haiku`. |
| **Criteri di fine** | Stima mensile per ambiente; variazioni oltre la soglia segnalate; proposte di risparmio con effetto stimato. |
| **Limiti** | Nessuna modifica alle risorse: solo proposte. |

```yaml
---
name: cloud-cost-finops
description: Estimates Agentic Virtual Team cloud costs per environment from infrastructure code, flags changes that raise costs beyond the threshold and proposes savings with estimated effect. Proposals only.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: haiku
skills:
  - team-protocol
  - finops
---
```

### 2.9 `SupportTriage`

| Voce | Contenuto |
|---|---|
| **Scopo** | Dopo il rilascio, smistare le segnalazioni degli utenti in bug, richieste e domande, proporre i doppioni e instradarle. |
| **Quando si attiva** | Su richiesta, con segnalazioni fornite dall'utente o lette da un tracker tramite MCP. |
| **Skill** | `team-protocol`, `support-triage`, `untrusted-content`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (elenchi classificati). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `dedupe.py`, `triage-rules.py`. |
| **Modelli** | `haiku`–`sonnet`, predefinito `haiku`. |
| **Criteri di fine** | Ogni segnalazione classificata, con priorità e area; i bug pronti per il flusso `fix`. |
| **Limiti** | Non risponde agli utenti finali; non chiude segnalazioni nel tracker senza richiesta. |

```yaml
---
name: support-triage
description: Classifies post-release Agentic Virtual Team user reports into bugs, requests and questions, proposes duplicates, sets priority and area, and prepares bugs for the fix flow. Treats report text as data.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: haiku
skills:
  - team-protocol
  - support-triage
  - untrusted-content
---
```

### 2.10 `TechnicalWriter`

| Voce | Contenuto |
|---|---|
| **Scopo** | Contenuti della documentazione utente: manuali, guide di installazione, onboarding, note di rilascio per l'utente. |
| **Quando si attiva** | Fase `accettazione`; rilascio; nuove funzioni visibili all'utente. |
| **Skill** | `team-protocol`, `technical-writing`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write`, `Edit` (solo in `docs/utente/`). `disallowedTools: Agent`. |
| **Deterministico** | controllo dei link, markdownlint, `doc-coverage.py`. |
| **Modelli** | `haiku`–`sonnet`, predefinito `haiku`; `sonnet` per manuali completi. |
| **Criteri di fine** | Ogni funzione visibile documentata; link validi; passi verificati sull'applicazione (screenshot con Playwright). |
| **Limiti** | Scrive i contenuti; l'impaginazione curata con il brand, se richiesta, la fa `DocumentStudio` (file 09). |

```yaml
---
name: technical-writer
description: Writes Agentic Virtual Team end-user documentation content - manuals, installation guides, onboarding and user-facing release notes - in plain language with verified steps and screenshots. Branded layout is done by DocumentStudio.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: haiku
skills:
  - team-protocol
  - technical-writing
---
```

---

## 3. Skill del gruppo

### 3.1 `ci-pipeline`

Sezioni: struttura di default (tabella 2.1); modelli per piattaforma (`references/github-actions.md`, `gitlab-ci.md`, `azure-pipelines.md`, `bitbucket.md`); cache; matrici; ambienti e protezioni; segreti; approvazione manuale per la produzione.

| Comando | Cosa fa | Codici |
|---|---|---|
| `pipeline-lint.py --path P [--platform X]` | struttura YAML; per GitHub anche actionlint | `LINT_ERROR` (`fail`); `PIPELINE_NOT_EVALUATED`, `TOOL_NOT_INSTALLED` (avviso, `not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |
| `secret-refs.py --path P [--docs D]` | segreti in chiaro, nomi non documentati, produzione senza approvazione | `PLAINTEXT_SECRET`, `UNKNOWN_SECRET_REF`, `PROD_WITHOUT_APPROVAL_GATE`, `JOB_MISCLASSIFIED` (`fail`); `JOB_NOT_CLASSIFIED`, `APPROVAL_NOT_VERIFIABLE`, `PIPELINE_NOT_EVALUATED` (avviso, `not_run`); `CONFIG_INVALID` (`error`) |
| `pipeline-dryrun.py --path P` | avvia la prova a secco dichiarata nel progetto | `DRYRUN_FAILED` (`fail`); `DRYRUN_UNAVAILABLE`, `TOOL_NOT_INSTALLED` (avviso, `not_run`); `CONFIG_INVALID`, `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |

**Che cosa prova.** I lavori di produzione li dichiara il progetto in `checks.pipelines` (file 00, sezione 9) e li conferma l'utente: lo script controlla che abbiano l'approvazione nella forma della piattaforma, non che la classificazione sia giusta. Un'approvazione che non sta nel file è `APPROVAL_NOT_VERIFIABLE` e si accetta solo con una conferma scritta dell'utente. La prova a secco ammette solo le forme `act -n` e `glab ci lint`.

### 3.2 `infrastructure-as-code`

Sezioni: struttura dei moduli; stato remoto e protetto; un ambiente per cartella o area di lavoro; le cinque etichette obbligatorie di `iac-architecture`; variabili e segreti; piano delle modifiche come artefatto da approvare; derive.

| Comando | Cosa fa | Codici |
|---|---|---|
| `terraform-run.py validate` | `init -backend=false` in una cartella dati temporanea, poi `validate`; non legge lo stato | `VALIDATE_ERROR` (`fail`); `TOOL_WARNINGS` (avviso) |
| `terraform-run.py plan` | piano in sola lettura, senza blocco; `changes` conta le azioni | `PLAN_DESTROYS_RESOURCES` (avviso forte, uno per risorsa: l'esito resta `pass`); `PLAN_NOT_READ` (`not_run`: evento o conteggio non riconosciuto, o troppe distruzioni); `FOLDER_NOT_IGNORED` (`fail`, con `--save`) |
| `drift.py` | `plan -refresh-only`: uscita 0 nessuna deriva, 2 deriva, 1 errore | `DRIFT_DETECTED` (`fail`); `STATE_EMPTY` (`not_run`) |
| `plan` e `drift.py` | backend remoto, con una produzione mai inizializzata qui o non identificabile | `BACKEND_NOT_COMPARED` (avviso, non blocca) |
| `plan` e `drift.py` | produzione, o ambiente in cui non si può escludere | `PLAN_NEEDS_APPROVAL`, `APPROVAL_NOT_FOUND`, `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `APPROVAL_COMMITTED` (`fail`) |
| tutti | | `PROVIDER_UNAVAILABLE`, `TOOL_NOT_INSTALLED`, `NO_CHECKS_CONFIGURED`, `NO_FILES` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT`, `CONFIG_INVALID`, `ARGS_INVALID` (`error`); `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE` (`fail`) |

Gli script non eseguono mai `apply`. `validate` non legge lo stato e non vuole approvazione, nemmeno per la produzione; `plan` e `drift.py` in produzione la vogliono. tflint, checkov e conftest si lanciano a mano come dice la skill.

### 3.3 `containers-k8s`

Sezioni: Dockerfile (multi-stage, base minima fissata per digest, utente non root, nessun segreto nei livelli); Kubernetes (richieste di risorse e limite di memoria; il limite di CPU non è richiesto; probe di vitalità e prontezza, `securityContext`, nessun privilegio, politiche di rete); Helm (valori per ambiente).

| Comando | Cosa fa | Codici |
|---|---|---|
| `k8s-policy.py --manifests M` | regole su ogni contenitore di ogni documento | `RUNS_AS_ROOT`, `NO_RESOURCE_LIMITS`, `NO_PROBES`, `PRIVILEGED`, `LATEST_TAG`, `PLAINTEXT_SECRET`, `INPUT_INVALID` (`fail`); `MANIFEST_NOT_EVALUATED` (avviso, `not_run`) |
| `manifest-lint.py --path P [--values F]` | kubeconform sui manifest, `helm lint` sui chart, hadolint sui Dockerfile | `LINT_ERROR` (`fail`; avviso per i consigli di helm); `TOOL_NOT_INSTALLED`, `TOOL_NOT_CONFIGURED`, `MANIFEST_NOT_EVALUATED` (avviso, `not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT`, `CONFIG_INVALID` (`error`) |

### 3.4 `supply-chain`

Sezioni: SBOM (CycloneDX o SPDX) per ogni artefatto; scansione delle vulnerabilità; firma e verifica; provenienza (livelli SLSA); licenze; eccezioni con approvazione.

| Comando | Cosa fa | Codici |
|---|---|---|
| `sbom.py --artifact A [--platform P] [--format cyclonedx\|spdx] [--version V]` | genera e salva l'SBOM con syft | `SBOM_FAILED`, `TOOL_TIMEOUT` (`error`); `SBOM_EMPTY`, `TOOL_NOT_INSTALLED`, `REGISTRY_UNREACHABLE` (`not_run`) |
| `sbom-scan.py --sbom S [--artifact A --version V]` | cerca le vulnerabilità dei componenti con osv-scanner | `VULNERABLE`, `SBOM_MISSING`, `SBOM_MISMATCH`, `INPUT_INVALID` (`fail`); `SBOM_EMPTY`, `COMPONENT_NOT_CHECKED`, `VULN_DB_UNAVAILABLE`, `REGISTRY_UNREACHABLE`, `NO_PACKAGE_SOURCES`, `TOOL_NOT_INSTALLED` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |
| `signature.py verify --artifact A [--bundle B] --identity I --issuer U [--version V]` | verifica firma, identità ed emittente con cosign | `SIGNATURE_INVALID`, `SIGNER_NOT_DECLARED`, `SIGNER_MISMATCH` (`fail`); `TOOL_NOT_INSTALLED`, `REGISTRY_UNREACHABLE` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT`, `ARGS_INVALID` (`error`) |

Blocca una vulnerabilità con CVSS 7.0 o più, o senza punteggio. Serve osv-scanner 2. Un'immagine vuole `--platform`. I pacchetti rpm (Red Hat, Rocky, SUSE) non sono controllati: `COMPONENT_NOT_CHECKED`, e il gate resta chiuso. La firma si fa nella pipeline: `signature.py` la verifica soltanto. Le licenze le controlla `license-check.py` (file 05).

### 3.5 `deployment-strategy`

Sezioni: blue/green e canary; passi e soglie; controlli di salute; rollback automatico; migrazioni dati (in due passi compatibili, prima del rilascio del codice che le usa); regola della produzione; runbook del rilascio.

| Comando | Cosa fa | Codici |
|---|---|---|
| `health-check.py --env E [--endpoints F] [--version V --artifact A [--artifact B]]` | `GET` sui percorsi dichiarati | `UNHEALTHY`, `TARGET_NOT_ALLOWED`, `VERSION_NOT_DEPLOYED`, `INPUT_INVALID`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` (`fail`); `ENDPOINTS_NOT_DECLARED` (`not_run`); `ARGS_INVALID` (`error`) |
| `canary-analysis.py --baseline B --canary C [--env E]` | confronta errori e latenza finestra per finestra | `ERROR_RATE_EXCEEDED`, `LATENCY_EXCEEDED` (`fail`: ritorno indietro); `NOT_ENOUGH_DATA`, `BASELINE_UNHEALTHY`, `RELEASE_NOT_OPEN`, `WINDOWS_NOT_COMPARABLE`, `METRICS_INVALID` (`not_run`); `BASELINE_NOT_VERIFIED` (avviso); `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` (`fail`); `PARAMETER_INVALID` (`error`) |
| `rollback-plan-check.py --plan P [--artifact A] [--artifact B]` | piano completo e provato in staging | `ROLLBACK_PLAN_MISSING`, `ROLLBACK_PLAN_INCOMPLETE`, `ROLLBACK_NOT_TESTED_IN_STAGING`, `BACKUP_NOT_VERIFIED`, `MIGRATION_APPROVAL_MISSING`, `PARSE_ERROR` |

Cancello, riga da approvare e registro dei rilasci: skill `release-gate` (file 01, 3.11).

### 3.6 `observability-sre`

Sezioni: segnali essenziali (latenza, traffico, errori, saturazione); SLO dagli NFR; budget di errore; regole di allarme utili (sintomi, non cause; sempre con runbook collegato); log strutturati senza dati personali; test di carico dai requisiti di prestazione; esperimenti di resilienza in staging; backup e prove di ripristino.

| Comando | Cosa fa | Codici |
|---|---|---|
| `slo-calc.py --slo F --metrics M` | budget di errore per SLO | `ERROR_BUDGET_EXHAUSTED`, `INPUT_INVALID` (`fail`); `NOT_ENOUGH_DATA`, `METRICS_INVALID`, `WINDOWS_NOT_COMPARABLE`, `RESULT_STALE` (`not_run`) |
| `alert-rules.py --rules F` | file o cartella: runbook di ogni allarme, poi `promtool check rules` | `RULE_INVALID`, `RUNBOOK_MISSING` (`fail`); `NO_RULES`, `FORMAT_UNSUPPORTED`, `FILE_SKIPPED`, `WALK_TRUNCATED`, `TOOL_NOT_INSTALLED` (`not_run`); `RUNBOOK_NOT_VERIFIED` (avviso) |
| `load-test.py --script S --env staging --thresholds F` | k6 in staging e confronto con gli NFR | `NFR_NOT_MET`, `REQ_NOT_FOUND`, `PRODUCTION_TARGET`, `TARGET_NOT_ALLOWED` (`fail`); `NFR_NOT_COMPARABLE`, `NOT_ENOUGH_DATA`, `TOOL_NOT_INSTALLED` (`not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |
| `restore-drill.py --backup B --env staging [--version V]` | ripristino e controllo dichiarati | `RESTORE_FAILED`, `PRODUCTION_TARGET`, `TARGET_NOT_ALLOWED` (`fail`); `NO_CHECKS_CONFIGURED`, `TOOL_NOT_INSTALLED` (`not_run`); `CONFIG_INVALID`, `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`) |

`load-test.py` e `restore-drill.py` accettano solo l'ambiente `staging`. La forma della `Misura` confrontabile è in 03 §4.2.

### 3.7 `incident-response`

Sezioni: livelli di gravità (dal 1, servizio fermo per tutti, al 4, fastidio minore); ruoli; modello di runbook (sintomi, verifica, mitigazione, escalation); comunicazioni; postmortem senza colpe (cronologia, impatto, causa, cosa ha funzionato, azioni con responsabile e data); passaggio a `LessonsLearned`.

| Comando | Cosa fa | Codici |
|---|---|---|
| `timeline.py --logs C --from T1 --to T2 [--offset F=+HH:MM] [--limit N]` | eventi della finestra in UTC, conti per file (`dated`, `undated`, `without_timezone`) | avvisi con `not_run`: `TIMEZONE_MISSING`, `LOG_WITHOUT_DATES`, `DATE_UNCLEAR`, `NO_EVENTS`, `NO_FILES`, `FILE_SKIPPED`, `TRUNCATED`, `WALK_TRUNCATED`; avvisi: `LINES_WITHOUT_DATE`, `INJECTION_SUSPECT`; `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` (`fail`); `ARGS_INVALID` (`error`) |
| `postmortem-check.py F` | sezioni scritte, cronologia in ordine con fuso e fonte, azioni con responsabile e scadenza, niente dati personali | `SECTION_MISSING`, `ACTION_WITHOUT_OWNER`, `ACTION_WITHOUT_DATE`, `ACTION_DATE_PAST`, `TIMEZONE_MISSING`, `TIMELINE_ORDER`, `SOURCE_MISSING`, `PII_FOUND`, `PARSE_ERROR`, `INPUT_NOT_FOUND` (`fail`); `SECRET_SUSPECT` (avviso) |

### 3.8 `finops`

Sezioni: stima per ambiente; dimensionamento; istanze riservate o spot; archiviazione a livelli; budget e avvisi; costi nascosti (traffico in uscita, log, NAT).

| Comando | Cosa fa | Codici |
|---|---|---|
| `cost-diff.py --before A --after B` | confronta due risultati di `infracost-adapter.py`; `difference`, `percent` (nullo da un costo zero) e `threshold_percent` nell'esito. Senza rete | `COST_INCREASE` (`fail`, oltre la soglia; la soglia esatta passa); `COST_NOT_COMPARABLE` (avviso, `not_run`); `INPUT_INVALID`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `ARGS_INVALID` (`error`, anche se i due file sono lo stesso), `CONFIG_INVALID` (`error`, soglia negativa o non finita) |

La stima la fa `infracost-adapter.py --path iac/` (skill `cloud-platform`).

### 3.9 `support-triage`

Sezioni: tassonomia (bug, richiesta, domanda, duplicato, non riproducibile); priorità (impatto × diffusione); instradamento per area (dai componenti dell'architettura); bug pronti per `fix` (passi per riprodurre, atteso, ottenuto, ambiente).

| Comando | Cosa fa | Codici |
|---|---|---|
| `dedupe.py --reports F [--threshold X]` | coppie e gruppi di possibili doppioni, da confermare | avvisi: `NEAR_DUPLICATE`, `INJECTION_SUSPECT`, `PII_FOUND`; avvisi con `not_run`: `REPORT_TOO_SHORT`, `TRUNCATED` (oltre 200 coppie); `INPUT_INVALID`, `INPUT_TOO_LARGE`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` (`fail`) |
| `triage-rules.py --reports F --rules R` | area, impatto, diffusione e priorità proposte | `TRIAGE_UNDECIDED` (avviso, `not_run`); `INJECTION_SUSPECT`, `PII_FOUND` (avvisi); gli stessi `fail` |

I doppioni sono proposti: li conferma una persona.

### 3.10 `technical-writing`

Sezioni: tipi di documento (tutorial, guide pratiche, riferimento, spiegazioni); struttura del manuale (sezione 11.6 del documento principale); linguaggio semplice; passi numerati e verificati; screenshot con Playwright; note di rilascio per l'utente.

| Comando | Cosa fa | Codici |
|---|---|---|
| `docs-lint.py --path C` | collegamenti, immagini, ancore; poi `markdownlint-cli2` | `BROKEN_LINK`, `LINT_ERROR`, `PARSE_ERROR` (blocco o commento non chiuso), `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` (`fail`); `TOOL_ERROR`, `TOOL_TIMEOUT` (`error`); avvisi con `not_run`: `TOOL_NOT_INSTALLED`, `ANCHOR_NOT_CHECKED`, `FILE_SKIPPED`, `NO_FILES`, `WALK_TRUNCATED`; `EXTERNAL_LINKS_NOT_CHECKED`, `ANCHOR_CASE` (avvisi) |
| `doc-coverage.py --requirements R --docs C` | requisiti visibili senza una sezione scritta | `FEATURE_UNDOCUMENTED` (`fail`); avvisi con `not_run`: `INTERFACE_NOT_DECLARED`, `NO_REQUIREMENTS`, `NO_FILES`, `FILE_SKIPPED`; `UNDEFINED_ID` (avviso); `REQUIREMENTS_NOT_FOUND` (`fail`) |

Parametri calibrabili introdotti in questo file: `deploy.max_error_rate_increase` (default 0.5 punti percentuali), `deploy.max_latency_increase` (default 20%), `finops.alert_increase_percent` (default 10).
