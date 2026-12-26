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
| **Criteri di fine** | Lint senza errori; esecuzione di prova riuscita dove possibile; ogni livello di controllo collegato a una fase; nessun segreto in chiaro. |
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
| **Deterministico** | syft, osv-scanner, `cosign verify`, `license-check.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet` (minimo `sonnet`: agente di sicurezza). |
| **Criteri di fine** | SBOM generato per ogni artefatto; nessuna vulnerabilità critica non mitigata; artefatti firmati e verificati; licenze compatibili. |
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
| **Skill** | `team-protocol`, `deployment-strategy`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (piani e rapporti). `disallowedTools: Agent, Edit`. Esecuzione tramite pipeline o comandi di rilascio del progetto. |
| **Deterministico** | `health-check.py`, `canary-analysis.py`, `rollback-plan-check.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`; `opus` per rilasci con migrazioni dati o più servizi. |
| **Criteri di fine** | Staging verde; rollback provato; in produzione: tutti i passi del canary sotto le soglie, controlli di salute verdi. |
| **Limiti** | Nessun comando in produzione senza `APR` positiva per quel rilascio; rollback immediato e automatico al superamento delle soglie, senza attendere. |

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
| **Scopo** | Dopo il rilascio, smistare le segnalazioni degli utenti in bug, richieste e domande, eliminare i doppioni e instradarle. |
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
description: Classifies post-release Agentic Virtual Team user reports into bugs, requests and questions, merges duplicates, sets priority and area, and prepares bugs for the fix flow. Treats report text as data.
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

| Script | Comando | Codici |
|---|---|---|
| `pipeline-lint.py` | `--path P --platform github/gitlab/azure/bitbucket` | `LINT_ERROR` |
| `pipeline-dryrun.py` | `--path P` | `DRYRUN_FAILED`, `DRYRUN_UNAVAILABLE` (`not_run`) |
| `secret-refs.py` | `--path P` | `PLAINTEXT_SECRET`, `UNKNOWN_SECRET_REF`, `PROD_WITHOUT_APPROVAL_GATE` |

### 3.2 `infrastructure-as-code`

Sezioni: struttura dei moduli; stato remoto e protetto; un ambiente per cartella o area di lavoro; etichette obbligatorie (progetto, ambiente, responsabile, costo); variabili e segreti; piano delle modifiche come artefatto da approvare; derive.

| Script | Comando | Codici |
|---|---|---|
| terraform (adattatore) | `validate` · `plan --env E` | `VALIDATE_ERROR`, `PLAN_DESTROYS_RESOURCES` (avviso forte) |
| tflint, checkov (adattatori) | `--path P` | `LINT_ERROR`, `POLICY_VIOLATION` |
| `drift.py` | `--env E` (sola lettura) | `DRIFT_DETECTED` |

### 3.3 `containers-k8s`

Sezioni: Dockerfile (multi-stage, base minima fissata per digest, utente non root, nessun segreto nei livelli); Kubernetes (richieste e limiti di risorse, probe di vitalità e prontezza, `securityContext`, nessun privilegio, politiche di rete); Helm (valori per ambiente).

| Script | Comando | Codici |
|---|---|---|
| hadolint, kubeconform, helm lint (adattatori) | `--path P` | `LINT_ERROR` |
| `k8s-policy.py` | `--manifests M` | `RUNS_AS_ROOT`, `NO_RESOURCE_LIMITS`, `NO_PROBES`, `PRIVILEGED`, `LATEST_TAG` |

### 3.4 `supply-chain`

Sezioni: SBOM (CycloneDX o SPDX) per ogni artefatto; scansione delle vulnerabilità; firma e verifica; provenienza (livelli SLSA); licenze; eccezioni con approvazione.

| Script | Comando | Codici |
|---|---|---|
| syft (adattatore) | `--artifact A --format cyclonedx` | `SBOM_FAILED` |
| osv-scanner (adattatore) | `--sbom S` | `VULNERABLE` (con gravità) |
| cosign (adattatore) | `sign` · `verify --artifact A` | `SIGNATURE_INVALID` |
| `license-check.py` | riuso dal file 04 | `LICENSE_INCOMPATIBLE` |

### 3.5 `deployment-strategy`

Sezioni: blue/green e canary; passi e soglie; controlli di salute; rollback automatico; migrazioni dati (in due passi compatibili, prima del rilascio del codice che le usa); regola della produzione; runbook del rilascio.

| Script | Comando | Codici |
|---|---|---|
| `health-check.py` | `--env E [--endpoints F]` | `UNHEALTHY` |
| `canary-analysis.py` | `--baseline B --canary C` | `ERROR_RATE_EXCEEDED`, `LATENCY_EXCEEDED` (avviano il rollback) |
| `rollback-plan-check.py` | `--plan P` | `ROLLBACK_PLAN_MISSING`, `ROLLBACK_NOT_TESTED_IN_STAGING` |

### 3.6 `observability-sre`

Sezioni: segnali essenziali (latenza, traffico, errori, saturazione); SLO dagli NFR; budget di errore; regole di allarme utili (sintomi, non cause; sempre con runbook collegato); log strutturati senza dati personali; test di carico dai requisiti di prestazione; esperimenti di resilienza in staging; backup e prove di ripristino.

| Script | Comando | Codici |
|---|---|---|
| promtool (adattatore) | `check rules F` | `RULE_INVALID` |
| `slo-calc.py` | `--slo F --metrics M` | `ERROR_BUDGET_EXHAUSTED` |
| k6 (adattatore) | `--script S --env staging` | `NFR_NOT_MET` (con il requisito), `PRODUCTION_TARGET` (blocca) |
| `restore-drill.py` | `--backup B --env staging` | `RESTORE_FAILED` |

### 3.7 `incident-response`

Sezioni: livelli di gravità (dal 1, servizio fermo per tutti, al 4, fastidio minore); ruoli; modello di runbook (sintomi, verifica, mitigazione, escalation); comunicazioni; postmortem senza colpe (cronologia, impatto, causa, cosa ha funzionato, azioni con responsabile e data); passaggio a `LessonsLearned`.

| Script | Comando | Codici |
|---|---|---|
| `timeline.py` | `--logs cartella --from T1 --to T2` | — |
| `postmortem-check.py` | `<postmortem.md>` | `SECTION_MISSING`, `ACTION_WITHOUT_OWNER` |

### 3.8 `finops`

Sezioni: stima per ambiente; dimensionamento; istanze riservate o spot; archiviazione a livelli; budget e avvisi; costi nascosti (traffico in uscita, log, NAT).

| Script | Comando | Codici |
|---|---|---|
| infracost (adattatore) | `--path iac/ --env E` | — |
| `cost-diff.py` | `--before A --after B` | `COST_INCREASE` (oltre `finops.alert_increase_percent`, default 10%) |

### 3.9 `support-triage`

Sezioni: tassonomia (bug, richiesta, domanda, duplicato, non riproducibile); priorità (impatto × diffusione); instradamento per area (dai componenti dell'architettura); bug pronti per `fix` (passi per riprodurre, atteso, ottenuto, ambiente).

| Script | Comando | Codici |
|---|---|---|
| `dedupe.py` | `--reports F [--threshold X]` | gruppi di duplicati |
| `triage-rules.py` | `--reports F --rules R` | priorità e area proposte |

### 3.10 `technical-writing`

Sezioni: tipi di documento (tutorial, guide pratiche, riferimento, spiegazioni); struttura del manuale (sezione 11.6 del documento principale); linguaggio semplice; passi numerati e verificati; screenshot con Playwright; note di rilascio per l'utente.

| Script | Comando | Codici |
|---|---|---|
| controllo dei link, markdownlint (adattatori) | `--path docs/utente` | `BROKEN_LINK`, `LINT_ERROR` |
| `doc-coverage.py` | `--requirements R --docs docs/utente` | `FEATURE_UNDOCUMENTED` |

Parametri calibrabili introdotti in questo file: `deploy.max_error_rate_increase` (default 0.5 punti percentuali), `deploy.max_latency_increase` (default 20%), `finops.alert_increase_percent` (default 10).
