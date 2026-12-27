# Agentic Virtual Team — Fase 2D: rilascio e operazioni

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire `DeliveryLead` e i 10 agenti di rilascio e operazioni, con 11 skill e 26 script nuovi; il plugin passa da 67 a 78 agenti su 99 e il comando `release` diventa completo.

**Architecture:** scheda in `agents/`, metodo in `skills/<skill>/SKILL.md`, logica in `lib/avt`, script sottili in `skills/<skill>/scripts/`. Si riusano `cicd-lint.py` (actionlint, hadolint, tflint, checkov), `infracost-adapter.py`, `iac-structure-check.py`, `iam-lint.py`, `license-check.py`, `advisories.py`, `target-guard.py`, `approval.py`, `semver-bump.py`.

**Tech Stack:** Python ≥ 3.10, PyYAML, pytest. Facoltativi, tutti `not_run` se assenti: `terraform`/`tofu`, `kubeconform`, `helm`, `syft`, `osv-scanner`, `cosign`, `promtool`, `k6`, `markdownlint-cli2`.

**Spec:** `docs/specs/agentic-virtual-team/08-rilascio-operazioni.md` (tutto); `01-manager.md` §2.6, §3.11; `00-formati-e-configurazione.md` §7, §9 (ambienti), §10 (fase `rilascio`); documento principale §5.6, §7.1 Fase 6, §7.5, §16 decisione 1.

## Global Constraints

- Contratto degli script 00 §7: un solo JSON su stdout, stati `pass|fail|error|not_run`, uscite `0|1|2|3`. Strumento, rete o formato mancante è `not_run`, mai `pass`.
- Ciò che uno script non riconosce con certezza lo dichiara. Regole poche e severe: niente elenchi di eccezioni.
- Frontmatter degli agenti identico alla specifica.
- Ingressi ostili: tempo lineare, tetti espliciti, percorsi dentro la radice, testo ripulito con `redact` prima di stamparlo; alias YAML mai espansi (`options.parse`, `count_nodes`).
- Nessuna azione in produzione senza un'`APR` positiva per quel rilascio; nessun test di carico, di resilienza o dinamico fuori da staging.
- Nessun agente chiama un server MCP da solo: chiede "tramite il manager".
- Nessun agente costruttore fa commit o tocca `docs/`.

## Decisioni di questo piano

- **P1 — Nessuno script del plugin rilascia, applica o firma.** Il rilascio lo fa la pipeline o il comando dichiarato dal progetto, eseguito dall'agente con `Bash`. Gli script preparano, controllano e registrano. `terraform apply` e `cosign sign` compaiono solo come comandi che l'agente può eseguire dopo `approval.py check`; ogni skill lo ripete accanto al comando.
- **P2 — Registro dei rilasci.** `release-record.py start --env E --version V [--approval APR]` e `finish --result ok|failed|rolled-back` scrivono `stato/rilasci.jsonl`. `start` in produzione pretende l'approvazione con la riga `deploy production: <versione>` uguale alla versione (`approvals.missing_lines`), oppure l'`approval` della fase `rilascio`. `oversight.py` confronta la versione registrata con quella approvata e lo dichiara: `VERSION_NOT_VERIFIED` resta solo se il registro manca.
- **P3 — Bersagli.** `health-check.py`, `load-test.py` e `restore-drill.py` accettano solo un nome di `environments`. `load-test.py` e `restore-drill.py` rifiutano la produzione sempre (`PRODUCTION_TARGET`); `health-check.py` in produzione fa solo `GET` o `HEAD` su percorsi dichiarati. Si riusano i controlli di `target-guard.py` e `httpget.py`: niente redirect verso altri host.
- **P4 — `canary-analysis.py` lavora su due file di misure** (JSON con richieste, errori e latenza 95° percentile per finestra). Pochi dati, finestre vuote o unità non dichiarate danno `not_run`, mai "prosegui". Le soglie vengono dai parametri `deploy.*`.
- **P5 — `rollback-plan-check.py`** legge un formato Markdown fisso con prova in staging (data, versione, esito). Senza prova: `ROLLBACK_NOT_TESTED_IN_STAGING`. Una migrazione dati irreversibile nel piano pretende un backup verificato e un'approvazione separata.
- **P6 — `release-checklist.py`** non rifà i controlli: legge gli esiti registrati di SBOM, firma, test di fumo, rollback e approvazione, e pretende che siano della stessa versione e più recenti dell'ultimo artefatto.
- **P7 — Pipeline.** `pipeline-lint.py` usa `actionlint` per GitHub e per le altre piattaforme un controllo di struttura YAML dichiarato come parziale (`not_run`). `secret-refs.py` cerca segreti in chiaro, nomi non dichiarati nella documentazione dei segreti e passi di produzione senza approvazione manuale. `pipeline-dryrun.py` non esegue i passi: usa solo la prova a secco della piattaforma, se dichiarata nel progetto; altrimenti `DRYRUN_UNAVAILABLE`.
- **P8 — Kubernetes.** `k8s-policy.py` legge manifest YAML (anche più documenti per file) e applica le regole a ogni contenitore, anche di inizializzazione. Un tipo che non conosce o un modello Helm non espanso è `not_run`. `manifest-lint.py` avvia `kubeconform` e `helm lint`, senza rete salvo dichiarazione.
- **P9 — Terraform.** `terraform-run.py validate|plan --env E`: `init` con `-backend=false` per `validate`; `plan` solo in sola lettura e con `-lock=false`, `-input=false`, uscita ripulita. Legge il piano in JSON: distruzioni e sostituzioni sono un avviso con l'elenco delle risorse. `drift.py` usa `plan -refresh-only -detailed-exitcode`. Tutti eseguono codice dei provider: si dichiara, e per la produzione serve prima `approval.py check`.
- **P10 — Catena di fornitura.** `sbom.py` (syft), `sbom-scan.py` (osv-scanner su SBOM), `signature.py verify` (cosign, con identità ed emittente obbligatori). Un'esecuzione senza rete dove serve è `not_run`. Il database delle vulnerabilità assente non è "nessuna vulnerabilità".
- **P11 — Affidabilità.** `slo-calc.py` calcola il budget di errore da misure in file; `alert-rules.py` avvia `promtool check rules` e controlla che ogni allarme abbia un runbook; `load-test.py` avvia `k6` solo su staging e confronta con le soglie degli NFR; `restore-drill.py` avvia il comando di ripristino dichiarato in `project.yaml` su staging e poi il controllo dichiarato.
- **P12 — Incidenti, supporto, documentazione.** `timeline.py` unisce log con date riconosciute e dichiara le righe senza data; `postmortem-check.py` pretende sezioni, azioni con responsabile e data. `dedupe.py` e `triage-rules.py` propongono, non chiudono. `docs-lint.py` controlla i collegamenti interni e avvia `markdownlint` se c'è; i collegamenti esterni non si aprono e si dichiarano. `doc-coverage.py` confronta requisiti con `Interfaccia: UI` e pagine che li citano.
- **P13 — Collegamento.** Nuovo flusso `references/flows/release.md`, fase `rilascio` di `new-project`, righe degli ID di lavoro, profilo `release` in `profiles.yaml`. Dove serviva un agente assente come esempio si passa ad agenti ancora mancanti. `OnPremInfrastructure` resta mancante (2F): con `stack.cloud: none` il flusso lo dichiara.

**Precisazioni emerse nelle revisioni** (valgono al posto del testo sopra dove differiscono):
- **P2**: `release-record.py start` è l'unico cancello: ripete la checklist sotto lock e vuole `--artifact` (ripetibile). La riga da approvare è `deploy production: <versione> [<ambiente>] sha256:<impronta>`, preparata da `release-checklist.py`, e serve anche nell'`approval` di fase. Un sì vale un solo avvio e per quei byte.
- **P3**: nel dubbio un ambiente è di produzione; l'elenco dei nomi che non lo sono è chiuso e l'utente può aggiungerne in `release.non_production`. Le prove si fanno solo in `staging`.
- **P7**: `secret-refs.py` non indovina quali lavori vanno in produzione: li legge da `checks.pipelines`, confermato dall'utente. La prova a secco ammette solo `act -n` e `glab ci lint`: `gitlab-ci-local` è escluso perché valuta parti del file come codice.
- **P9**: `validate` non legge lo stato e non chiede l'approvazione; si aggiunge l'avviso `BACKEND_NOT_COMPARED`.
- **P12**: `SupportTriage` propone i doppioni, non li unisce.
- Moduli in più: `mdpage.py`, `redact.py`, `yamldocs.py`, `plainsecrets.py`.

## Review Focus

1. Un sì dato a una versione, a staging o a un'altra azione che apre la produzione.
2. Misure mancanti, vuote o non confrontabili che fanno proseguire un canary.
3. Uno strumento assente o senza database che diventa "nessuna vulnerabilità" o "nessuna deriva".
4. Test di carico o ripristino puntati alla produzione con un nome, un alias o un redirect.
5. Segreti in uscita: piani Terraform, log degli incidenti, segnalazioni degli utenti.

---

### Task 1: Rilascio

**Agenti e skill:** `DeliveryLead` (`release-gate`), `DeploymentOrchestrator` (`deployment-strategy`).
**Files:** `lib/avt/{releases,health,canary,rollback}.py`, `lib/avt/oversight.py` (solo P2); `skills/release-gate/scripts/{release-checklist,release-record}.py`; `skills/deployment-strategy/scripts/{health-check,canary-analysis,rollback-plan-check}.py`; `tests/test_{releases,health,canary,rollback}.py`.
**Produces:** `stato/rilasci.jsonl`; formato degli esiti letti dalla checklist, che i Task 4 e 5 usano per scrivere i propri (`stato/rilascio/<nome>.json` con `tool`, `version`, `artifact`, `status`, `at`).

- [ ] Test che falliscono: versione diversa da quella approvata; stessa approvazione usata due volte; esito di un'altra versione; canary con zero richieste; soglia superata di poco; piano senza prova; redirect verso un altro host.
- [ ] Implementazione (P1-P6), skill, agenti.

### Task 2: Pipeline e contenitori

**Agenti e skill:** `CIPipelineEngineer` (`ci-pipeline`), `ContainerOrchestration` (`containers-k8s`).
**Files:** `lib/avt/{pipelines,k8s}.py`; `skills/ci-pipeline/scripts/{pipeline-lint,pipeline-dryrun,secret-refs}.py`, `skills/ci-pipeline/references/{github-actions,gitlab-ci,azure-pipelines,bitbucket}.md`; `skills/containers-k8s/scripts/{manifest-lint,k8s-policy}.py`; `tests/test_{pipelines,k8s}.py`.

- [ ] Test che falliscono: produzione senza approvazione per ognuna delle quattro piattaforme; segreto in chiaro; immagine senza etichetta o `latest`; contenitore di inizializzazione privilegiato; modello Helm non espanso.
- [ ] Implementazione (P7, P8), skill, agenti.

### Task 3: Infrastruttura e costi

**Agenti e skill:** `InfrastructureProvisioning` (`infrastructure-as-code`), `CloudCostFinOps` (`finops`).
**Files:** `lib/avt/{terraform,costdiff}.py`; `skills/infrastructure-as-code/scripts/{terraform-run,drift}.py`; `skills/finops/scripts/cost-diff.py`; `tests/test_{terraform,costdiff}.py`.

- [ ] Test che falliscono: piano che distrugge o sostituisce; valore sensibile nel piano; uscita 2 della deriva; provider non scaricabile; stime con valute o periodi diversi; costo di partenza zero.
- [ ] Implementazione (P9), skill, agenti. `terraform` è installato: provare davvero `validate` e `plan` con sole risorse locali senza rete, se possibile.

### Task 4: Catena di fornitura e affidabilità

**Agenti e skill:** `SupplyChainSecurity` (`supply-chain`), `ObservabilitySRE` (`observability-sre`).
**Files:** `lib/avt/{sbom,signature,slo,loadtest,restore}.py`; `skills/supply-chain/scripts/{sbom,sbom-scan,signature}.py`; `skills/observability-sre/scripts/{alert-rules,slo-calc,load-test,restore-drill}.py`; `tests/test_{sbom,signature,slo,loadtest,restore}.py`.
**Consumes:** formato degli esiti del Task 1.

- [ ] Test che falliscono: SBOM vuoto; database assente; firma valida di un'altra identità; budget esaurito; misure vuote; carico verso la produzione; ripristino che esce 0 ma il controllo fallisce.
- [ ] Implementazione (P10, P11), skill, agenti.

### Task 5: Incidenti, supporto, documentazione

**Agenti e skill:** `IncidentResponse` (`incident-response`), `SupportTriage` (`support-triage`), `TechnicalWriter` (`technical-writing`).
**Files:** `lib/avt/{incidents,support,userdocs}.py`; `skills/incident-response/scripts/{timeline,postmortem-check}.py`; `skills/support-triage/scripts/{dedupe,triage-rules}.py`; `skills/technical-writing/scripts/{docs-lint,doc-coverage}.py`; `tests/test_{incidents,support,userdocs}.py`.

- [ ] Test che falliscono: log con fusi diversi; riga senza data; segreto nel log; azione senza responsabile; due segnalazioni diverse con parole simili; istruzione ostile in una segnalazione; collegamento a un'ancora inesistente.
- [ ] Implementazione (P12), skill, agenti.

### Task 6: Collegamento e verifica finale

**Files:** `skills/release/SKILL.md`, `skills/orchestrate-flow/**`, `config/profiles.yaml` del modello, `skills/resume`, `README.md`, `tests/test_plugin_structure.py`, `tests/test_contract_all_scripts.py`, specifiche 00, 01, 08, documento principale 15.4.

- [ ] Collegamento (P13), catalogo dei codici, conteggi (78 agenti, 97 skill).
- [ ] Suite completa verde; `claude plugin validate`; due revisioni finali (codice e sicurezza; uso reale con un rilascio finto approvato, uno rifiutato, un canary oltre soglia).
- [ ] Dichiarare gli strumenti mai provati dal vivo.
