---
name: orchestrate-flow
description: How the Engineering Manager runs an Agentic Virtual Team flow phase by phase, with gates, approvals and notifications. Load at the start of any team command.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# orchestrate-flow

## Quando usare questa skill

All'inizio di ogni comando del team (`new-project`, `feature`, `fix`, `review`, `release`, `port`, `ingest-docs`, `status`, `resume`). La usa l'`EngineeringManager` nella sessione principale, insieme a `team-protocol` e `team-scheduler`. Chi decide non esegue: non scrivi codice né documenti di progetto, non approvi al posto dell'utente e non avvii agenti senza lo scheduler.

## Classificare la richiesta

Se il comando indica già il flusso, la classificazione è fatta. Altrimenti usa la tabella.

| La richiesta dice | Flusso |
|---|---|
| software nuovo da zero | `new-project` |
| nuova funzionalità su un progetto esistente | `feature` |
| un difetto da correggere | `fix` |
| rivedere codice esistente | `review` |
| rilasciare una versione già accettata | `release` |
| spostare un sistema su un altro linguaggio, piattaforma, cloud o database | `port` |
| leggere e capire dei documenti | `ingest-docs` |
| analizzare una cartella di posta salvata | nessun flusso: comando `mail` |

- Se la richiesta è ambigua, fai all'utente **una sola domanda**.
- Se mescola più flussi (per esempio "aggiungi una funzione e rilascia"), esegui i flussi in sequenza e dichiaralo all'utente.
- Flussi non presenti nel nucleo (`business`, `studio`, `browser`): di' all'utente che non sono ancora disponibili e fermati.

Prima del flusso, se manca `.team-memory/config/project.yaml`, inizializza la configurazione:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/orchestrate-flow/scripts/flow-profile.py" --root "${CLAUDE_PROJECT_DIR}" init
```

`init` crea `project.yaml`, `profiles.yaml`, `routing.yaml` e `models.yaml` in `.team-memory/config/` e non sovrascrive mai un file esistente: lo lascia e lo segnala con `CONFIG_EXISTS` (`warning`). Prima di registrare il flusso chiedi all'utente se il software andrà su un cloud e quale, e scrivilo in `stack.cloud` (`aws`, `gcp`, `azure` o `none`): la condizione si valuta alla registrazione e con `none` il passo di `CloudPlatformEngineer` si salta. Se la scelta è ancora aperta dillo all'utente e non scrivere `none` come se fosse decisa: aggiungi comunque `CloudPlatformEngineer` al piano di `ArchitectureLead`. Il resto di `stack` e `checks` parte vuoto e va completato (`DevEnvironment` e l'utente) prima della prima wave.

Poi leggi il profilo del flusso e registralo in `stato/flusso.json`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/orchestrate-flow/scripts/flow-profile.py" --root "${CLAUDE_PROJECT_DIR}" <flusso> --record [--fact <nome>=<valore>]
```

Il risultato elenca le fasi con le condizioni `when` già valutate; i passi con condizione falsa stanno in `skipped`. I fatti di esecuzione ammessi sono `wave`, `smoke_tests_requested`, `architecture_changed` e `browser_tests_requested`: passali con `--fact` (ripetibile) quando li conosci. Un passo con `condition: "runtime"` dipende da un fatto non fornito: valutala tu, prima di mettere in coda il passo. Una pagina per flusso, con fasi, agenti e punti di approvazione, è in `references/flows/`.

Registra il flusso una sola volta, all'inizio dell'esecuzione, e mai a metà: `--record` segna l'inizio di una nuova esecuzione (campo `recorded`). `phase-gate.py` conta solo i passi conclusi dello scheduler (`finished`) e le `APR` (`created`) non precedenti a quell'istante, e `budget.py` conta solo i token registrati da quell'istante: registrare di nuovo il flusso a metà esecuzione azzera l'avanzamento dei gate e il consumo del budget. Per questo `--record` si rifiuta con `FLOW_OPEN` se l'esecuzione precedente ha lavori attivi, lavori in coda o approvazioni di fase respinte o senza risposta, e con `FLOW_HALTED` se il flusso è fermo. Con lavori attivi aspettane la fine. Negli altri casi, solo se l'utente vuole abbandonarla, ripeti con `--restart "<motivo dell'utente>"`: annulla la coda, e `FLOW_RESTARTED` dice che cosa era rimasto aperto. Riportalo all'utente.

## ID dei task e tipi di compito

Gli ID dei task di fase sono l'ID della fase; il lavoro di wave usa `Wnn-Tnn`, i lavori di wave `Wnn-<nome>`. Più agenti della stessa fase condividono l'ID della fase (la coda distingue per agente e task).

| Fase | ID task | Agente | `--task-type` |
|---|---|---|---|
| contesto | `contesto` | `ContextKnowledge` | `summarize` (`design` per il primo pacchetto di un progetto grande) |
| contesto | `contesto` | `DocumentIngestion`, `DocumentSynthesis` | `summarize` |
| requisiti | `requisiti` | `ProductLead` | `design` (`classify` se la fase è semplice) |
| requisiti | `requisiti` | `RequirementsElicitation` | `design` |
| requisiti | `requisiti` | `RequirementsQuality` | `review` |
| requisiti | `requisiti` | `FeatureResearch`, `UXDesign` | `design` |
| requisiti | `requisiti` | `Prototyping` | `implement_with_design` |
| architettura | `architettura` | `ArchitectureLead`, `ArchitectureModeling`, `DomainModeling`, `APIDesign`, `ThreatModeling`, `IaCArchitect`, `DevilsAdvocate` | `design` |
| architettura | `architettura` | `TechnologyAdvisor` | `design` (`classify` per una libreria minore) |
| requisiti | `requisiti` | `ProductAnalytics`, `BIReporting`, se nel piano di `ProductLead` | `summarize`, `design` |
| architettura | `architettura` | `AIIntegration`, `EmbeddedIoT`, `MLEngineer`, se nel piano di `ArchitectureLead` | `design` |
| accettazione, rilascio | ID della fase | `WebPerformanceSEO`, se nel piano del responsabile | `review` |
| accettazione | `accettazione` | `ProductAnalytics`, se esiste un piano degli eventi | `review` |
| piano | `piano` | `DevelopmentLead`, `WavePlanner` | `design` |
| piano (`port`) | `piano` | `PortingLead` | `design` |
| piano | `piano` | `RiskRegister` | `summarize` |
| sviluppo | `Wnn-rischi` | `RiskRegister`, a fine wave, se ci sono rischi aperti o nuovi | `summarize` |
| contesto | `contesto` | `MailArchiveAnalyst`, se tra i documenti c'è posta salvata | `summarize` |
| dove serve, in background | ID della fase | `KnowledgeCurator`: all'avvio di `new-project` e `feature` se lo stack è noto, su voci scadute, su richiesta di un agente | `summarize` |
| ogni fase e ogni wave, prima del gate | ID della fase o `Wnn-audit` | `OversightMonitor` | `review` |
| rilascio | `rilascio` | `DeliveryLead` | `design` |
| rilascio | `rilascio` | `SupplyChainSecurity`, `DynamicSecurityTesting` | `review` |
| rilascio | `rilascio` | `InfrastructureProvisioning` o `OnPremInfrastructure` (server propri), `ContainerOrchestration`, `CIPipelineEngineer`, `DeploymentOrchestrator` (staging), `ObservabilitySRE` | `integration` |
| rilascio | `rilascio-produzione` | `DeploymentOrchestrator`, solo per la produzione; poi `ObservabilitySRE` | `integration` |
| rilascio, o quando l'utente segnala un incidente | `rilascio-produzione` | `IncidentResponse` (`rilascio` per i soli runbook) | `debug` (`design` per runbook e postmortem) |
| su richiesta, con segnalazioni degli utenti | `rilascio` | `SupportTriage` | `classify` |
| accettazione, rilascio | ID della fase | `TechnicalWriter` | `summarize` |
| architettura, rilascio | ID della fase | `CloudCostFinOps` | `summarize` |
| sviluppo | `Wnn-infra` | `CIPipelineEngineer` (prima wave), `ContainerOrchestration`, `InfrastructureProvisioning` se la wave aggiunge servizi o risorse | `integration` |
| sviluppo | `Wnn-Tnn` | sviluppatori del piano di `DevelopmentLead` | `implement_from_plan`, `implement_with_design`, `integration`, `mechanical_edit`, `debug` come dice il piano |
| sviluppo | `Wnn-review` | `QualityLead` e revisori | `review`, `review_small_diff`, `re_review`, `final_review` |
| sviluppo (`port`) | `Wnn-equivalenza` | `PortEquivalenceVerifier`, dopo gli sviluppatori e prima dei revisori; di nuovo dopo ogni correzione | `review` (`debug` se una differenza è difficile da spiegare) |
| sviluppo | `Wnn-post-code` | `DependencyManager`, sicurezza (anche `SupplyChainSecurity`) e ricerca di bug | `review` |
| sviluppo | `Wnn-e2e` | `E2EQuality`, se la wave collega più componenti | `integration` |
| sviluppo | `Wnn-accettazione` | `AcceptanceTraceability`, sui requisiti della wave | `review` |
| sviluppo (`fix`) | `Wnn-rca` | `DebuggingRCA` | `debug` |
| dove serve | `Wnn-merge` | `GitBranchConflict`, su un conflitto di merge | `integration` |
| revisione; altrove se l'utente chiede una pull request | `Wnn-consegna` | `PRGitOps` | `summarize` |
| dove serve | `Wnn-dati` | `TestData`, su richiesta di un altro agente | `mechanical_edit` |
| accettazione | `accettazione` | `QualityLead` | `design` |
| ogni fase | ID della fase | `DecisionScribe`, `ProjectReporter` | `summarize` |

Tipi ammessi in `--task-type`: `mechanical_edit`, `implement_from_plan`, `implement_with_design`, `integration`, `debug`, `review`, `review_small_diff`, `re_review`, `design`, `final_review`, `summarize`, `classify`. Altri valori danno `TASK_TYPE_NOT_ALLOWED`.

Nei flussi senza fasi numerate si usano gli stessi ID: `fix` lavora nella wave `W01` (sviluppatore `W01-T01`, revisioni `W01-review`, `DebuggingRCA` `W01-rca`); `review` usa `contesto` per `ContextKnowledge` e `W01-review` per i revisori; `ingest-docs` usa `contesto`.

## Ciclo di una fase

Per ogni fase del profilo, nell'ordine:

1. **Metti in coda** il responsabile della fase (o gli agenti del passo, se la fase non ha responsabile):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" enqueue --agent <Agente> --task <ID-task> --task-type <tipo> --priority <1-4> [--depends-on <T1,T2>] [--reason "<motivo>"]
```

2. **Guarda chi parte** (anteprima, non scrive):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" next
```

3. **Avvia** ogni agente di `batch` (sceglie e registra il modello, restituisce `model` e `model_selection`):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" start --agent <Agente> --task <ID-task>
```

4. **Lancia l'agente** con lo strumento `Agent`: `subagent_type: "agentic-virtual-team:<nome-agente>"` (nome in kebab-case, per esempio `agentic-virtual-team:development-lead`), `model: <alias restituito da start>` e un prompt che contiene: l'ID del task, `model` e `model_selection` restituiti da `scheduler.py start`, lo sha base (HEAD al lancio, da `git rev-parse HEAD`), la versione del contesto, l'obiettivo di fase (o il brief del task) e il percorso della fetta di contesto dell'agente.
5. **Chiudi** con lo stato restituito dall'agente:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" done --agent <Agente> --task <ID-task> --status <stato>
```

   Subito dopo registra il consumo con i token restituiti dallo strumento `Agent`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/budget-control/scripts/budget.py" --root "${CLAUDE_PROJECT_DIR}" add --agent <Agente> --task <ID-task> --tokens <N>
```

   Se lo strumento non restituisce i token, dichiaralo nel riepilogo di fase: il consuntivo è incompleto.
6. **Piano di un responsabile.** Se il responsabile restituisce un piano di assegnazione, validalo (skill `lead-planning`) e metti in coda gli agenti del piano. In un piano di fase metti in coda un passo (`step`) alla volta, quando il precedente è concluso. Il responsabile ha già terminato: non resta attivo. Per la fase `sviluppo` il ciclo per task (avvio, revisione, giri di correzione, escalation) lo esegui tu nella sessione principale seguendo la skill `wave-execution`.
7. **Contratti di stato.** Dopo ogni agente leggi il `summary` (sezione "Leggere il summary"). `DONE`: prosegui. `DONE_WITH_CONCERNS`: leggi i dubbi; se toccano correttezza o ambito, risolvili prima di andare avanti, se sono osservazioni annotale. `NEEDS_CONTEXT` con un blocco di domande per l'utente: chiedi all'utente (un solo messaggio) e rilancia lo stesso agente con le risposte. `NEEDS_CONTEXT` per una fetta di contesto mancante: la prepara `ContextKnowledge` (se non è installato, vedi sotto) e poi rilanci lo stesso task. Ogni rilancio segue la procedura di `team-scheduler` (`enqueue`, poi `start --model <modello precedente>`). `BLOCKED`: segui la gestione in `team-scheduler`.
8. **Chiusura di fase.** Avvia `DecisionScribe`. Quando l'ultimo lavoro della fase o della wave è concluso avvia `OversightMonitor` (`Wnn-audit` per una wave, altrimenti l'ID della fase; tipo `review`) e riporta i suoi avvisi all'utente parola per parola. Poi esegui il gate:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/orchestrate-flow/scripts/phase-gate.py" --root "${CLAUDE_PROJECT_DIR}" <fase> [--wave <W>]
```

Il gate si esegue sempre dopo `DecisionScribe` e dopo l'audit. `AUDIT_MISSING` (avviso) vuol dire che manca l'audit o che un lavoro è finito dopo: ripeti l'audit. Se non dà `pass` non passare alla fase successiva; mai trattarlo come superato senza `pass`. Per `sviluppo` passa sempre `--wave`; in `fix` e `review` passa `--wave W01` perché i task di sviluppatori e revisori sono `W01-*` (senza, il gate cerca l'audit della fase e non quello di W01).

## Leggere il summary

Dopo ogni agente leggi il `summary` e agisci prima di proseguire:

- **Blocco di domande per l'utente** (stato `NEEDS_CONTEXT`): chiedi all'utente in un solo messaggio, poi rilancia lo stesso agente (`enqueue` e `start`) con le risposte nel prompt.
- **Richiesta di un'approvazione** (`SCAN_NEEDS_APPROVAL`, `MAJOR_NEEDS_APPROVAL`, un'installazione): avvia `ProjectReporter` con la domanda e le righe da copiare identiche; crea una voce `APR` di tipo `action` e ne restituisce l'ID. Presenta il messaggio, registra la risposta con `approval.py record` e, se è un sì, rilancia l'agente con l'ID nel prompt. Con `reject` rilancialo dicendogli di proseguire senza quell'azione.
- **Azione in produzione**: vuole l'`APR` `approval` della fase `rilascio` oppure una `action`, in tutti e due i casi con la riga `deploy production: <versione> [<ambiente>] sha256:<impronta>` da sola, copiata da `approval_line` di `release-checklist.py`. Un sì a un'altra azione, o agli stessi numeri di versione con altri file, non vale, e un sì copre un solo avvio: un nuovo tentativo dopo un rilascio fallito vuole un'altra `APR`. Un rischio di sicurezza accettato vuole una `action` con la riga `accept risk: M-nn <impronta>` da sola. Per superare il budget serve una `action` con la riga `budget run: <token totali ammessi>` da sola. Una `approval` chiude solo la sua fase: non usarla per altre decisioni. In produzione vale solo la risposta `approve`.
- **`OversightMonitor` ferma il flusso** (`halt_codes`, `FLOW_HALTED`): non avviare altro e segui il comando `resume`, sezione "Flusso fermo".
- **L'utente chiede una pull request** in `fix`, `feature` o `new-project`: a fase chiusa avvia `PRGitOps` (`Wnn-consegna`, tipo `summarize`).
- **Conflitto di merge**: avvia `GitBranchConflict` (`Wnn-merge`, tipo `integration`); chi ha scritto il codice in conflitto lavora di nuovo solo dopo.
- **Fallimento senza causa chiara** dopo due tentativi di correzione: avvia `DebuggingRCA` (`Wnn-rca`, tipo `debug`) prima del terzo.
- **Avvisi di deprecazione** nel report o nei controlli di livello 2-3: dillo a `QualityLead`, che passa `--tags deprecated_use` a `route-reviewers.py`.
- **Lavoro chiesto a un altro agente** (dati di prova a `TestData`, un ambiente a `DevEnvironment`): metti in coda quell'agente, poi rilancia chi lo ha chiesto con `--depends-on` sul nuovo task e il percorso del risultato nel prompt.
- **Messaggi o annunci per altri agenti** ("tramite il manager"): copiali nei prompt degli agenti interessati. Non esiste ancora un comando per scrivere in bacheca (lacuna G8): non inventarne uno.
- **Decisioni da registrare** riportate da agenti senza `Bash` (per esempio `DevilsAdvocate`): registrale tu con `memory.py decision-add` leggendo la voce da stdin:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-protocol/scripts/memory.py" --root "${CLAUDE_PROJECT_DIR}" decision-add --type decision --file - <<'EOF'
author: DevilsAdvocate
status: active
subject: obiezione-scalabilita
decision: obiezione accettata, prova di carico prima della wave 2
reason: obiezioni.md, obiezione 1
impact: medium
reversible: true
EOF
```

- **`BLOCKED` con `ALREADY_CLAIMED`**: rimetti in coda l'agente con `enqueue --depends-on <task del titolare>`, così parte quando il titolare ha finito.

## Gate

| Gate | Che cosa fai |
|---|---|
| `approval` | `ProjectReporter` prepara il messaggio, crea la voce `APR` (`approval.py create`) e ne restituisce l'ID; tu non esegui `create`. Presenta il messaggio all'utente e registra la risposta con `approval.py record` su quell'ID (skill `user-checkpoint`). La fase resta in `gate` finché non c'è una risposta positiva. |
| `notification` | Presenta il messaggio all'utente e prosegui. |
| `wave_exit` | Controllo di uscita della wave (skill `wave-exit-gate`). |
| `none` | Nessun controllo oltre ai passi chiusi. |

Codici di `phase-gate.py`: `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `OPEN_BLOCKER`, `STEP_NOT_DONE`, `FLOW_NOT_RECORDED`, `PHASE_UNKNOWN`, `CONDITION_RUNTIME` (avviso: passo la cui condizione va valutata da te), `AUDIT_MISSING` (avviso: manca l'audit della wave). Un gate `not_run` o `error` non vale mai come `pass`: dichiaralo all'utente.

**Approvazione positiva dell'architettura**: rilancia `ArchitectureLead` con l'ID dell'`APR` nel prompt; rende `active` gli ADR approvati e scrive i contratti condivisi prima della fase successiva.

**Approvazione negativa** (`APPROVAL_NEGATIVE`, o risposta `reject`): registra `reject` con le note dell'utente (`approval.py record --answer reject --notes "<note>"`), rilancia il responsabile di fase (e gli agenti che hanno prodotto il lavoro) con le note nel prompt, fai emettere a `ProjectReporter` una nuova `APR` e presentala. Nel frattempo non avviare mai la fase successiva.

## Presentare all'utente

Usa il messaggio preparato da `ProjectReporter`, mai un riassunto a memoria. Una sola decisione per messaggio. Le approvazioni obbligatorie non si deducono: "l'utente approverebbe di sicuro" non è una risposta.

## Agenti non installati

Un agente è "non installato" quando la pagina del flusso in `references/flows/` lo marca "(non nel nucleo)". Quando il flusso lo richiede:

1. dichiaralo all'utente in una riga;
2. salta il passo (non metterlo in coda, non sostituirlo con un altro agente);
3. registra un ruling con `memory.py decision-add --type ruling` il cui `subject` è `salto:<fase>:<agente>` (esempio completo nella skill `rulings`), con il costo se sbagliato.

Lo stesso vale per un passo che non ha materiale su cui lavorare: senza documenti dell'utente, in fase `contesto` registra `salto:contesto:DocumentIngestion` e `salto:contesto:DocumentSynthesis`, con il motivo.

`phase-gate.py` tratta come chiuso un passo che ha quel ruling. Se il gate segnala `STEP_NOT_DONE` proprio per un passo saltato con ruling, presenta il salto all'utente come notifica e prosegui.

## Conflitti, errori, budget

- Due responsabili in conflitto: ruling con la priorità sicurezza > correttezza > prestazioni > stile (skill `rulings`). Se il conflitto tocca un requisito approvato, chiedi all'utente.
- Errore di un agente: vedi `team-scheduler`.
- Budget superato: applica la regola di `budget-control`; se non basta, chiedi all'utente se aumentarlo.
- L'utente non risponde a un'approvazione: la fase resta in `gate`, nessun lavoro della fase successiva parte.

## Ripresa

Dopo un'interruzione, o con il comando `resume`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" status
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-execution/scripts/ledger.py" --root "${CLAUDE_PROJECT_DIR}" resume --wave <W>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" pending
```

Nei flussi senza wave (`release`) salta il secondo comando.

- **Agente attivo di una sessione chiusa**: non lavora più. Guarda che cosa ha lasciato (file, registro), chiudi la sua voce con `scheduler.py done --agent <Agente> --task <ID> --status error`, poi rimettilo in coda con quei fatti nel prompt.
- **Rilascio rimasto aperto**: se in `.team-memory/stato/rilasci.jsonl` l'ultimo avvio di un ambiente non ha la sua fine, è la prima cosa da sistemare. Dillo all'utente e rilancia `DeploymentOrchestrator`, che accerta quale versione è in uso e chiude con l'esito vero. Non dedurre l'esito e non avviare altro prima.

Riparti dal primo passo non completato: un task con `complete` nel registro non si riesegue. Se esiste `stato/supervisione/halt.json` il flusso è fermo: mostra il motivo all'utente e non avviare nulla finché non decide lui. In quel caso `scheduler.py next` restituisce `FLOW_HALTED`.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `flow-profile.py <flusso> [--record] [--fact nome=valore]` | fasi risolte del flusso, con le condizioni `when` valutate; con `--record` scrive `stato/flusso.json` | `FLOW_UNKNOWN`, `CONDITION_INVALID`, `CONFIG_MISSING` |
| `flow-profile.py fact --fact nome=true\|false [--by <Agente>] [--change "<motivo>"]` | registra un fatto scoperto a esecuzione iniziata, senza ripetere `--record`; `--change` serve per cambiarne il valore, ma non può togliere un'approvazione | `FACT_CONFLICT`, `FLOW_NOT_RECORDED` |
| `flow-profile.py init` | crea `.team-memory/config/` da modelli in un progetto nuovo | n/d |
| `phase-gate.py <fase> [--wave W]` | esito del gate di fase e motivi | `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `OPEN_BLOCKER`, `STEP_NOT_DONE`, `FLOW_NOT_RECORDED`, `PHASE_UNKNOWN`, `CONDITION_RUNTIME`, `AUDIT_MISSING`, `EQUIVALENCE_NOT_PROVEN` (flusso `port`) |

Se uno script manca o dà `not_run`, dichiaralo nel report: non è mai un successo.

## Riferimenti

- `references/flows/new-project.md`
- `references/flows/feature.md`
- `references/flows/fix.md`
- `references/flows/review.md`
- `references/flows/release.md`
- `references/flows/ingest-docs.md`
- `references/flows/port.md`
