# Agentic Virtual Team — 01. Gruppo Manager

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Riferimenti:** documento principale (sezioni 4.1, 5, 6, 7, 9.1, 17.6) · formati e configurazione (`00-formati-e-configurazione.md`)
**Plugin:** `agentic-virtual-team` (nucleo)

Agenti di questo file: `EngineeringManager`, `ProductLead`, `ArchitectureLead`, `DevelopmentLead`, `QualityLead`, `DeliveryLead`, `PortingLead`, più il consulente di costo `ModelBudgetMeta` (agente esistente della v4.1.0, con ruolo esteso).

---

## 1. Principi del gruppo

1. **Chi decide non esegue.** I manager pianificano, assegnano, verificano e decidono i conflitti; non scrivono codice di prodotto e non correggono i rilievi da soli. Un manager che corregge da sé salta la revisione e sporca il proprio contesto (principio ripreso da superpowers `subagent-driven-development`).
2. **I responsabili sono brevi.** Un responsabile riceve un obiettivo di fase, produce un piano di assegnazione e **termina**. Non resta attivo mentre i suoi agenti lavorano, così non occupa posti nella coda e la gerarchia resta entro i 3 livelli di annidamento.
3. **Nessun avvio "a occhio".** Ogni avvio di agente passa dallo scheduler (`scheduler.py`), che applica limiti, dipendenze, priorità e scelta del modello.
4. **Decidere senza bloccare.** Conflitti e ambiguità si risolvono con un *ruling* registrato (`RUL`). Ci si ferma a chiedere all'utente solo in quattro casi: azione irreversibile, questione di sicurezza, effetto fuori dal progetto (rilascio, pubblicazione, invio), oppure nessuna strada percorribile senza indovinare.
5. **Tutto lo stato su file.** Nulla di importante vive solo nella conversazione: piano, coda, approvazioni, registri e decisioni sono in `.team-memory/`. Una sessione interrotta riprende da lì.

---

## 2. Schede degli agenti

### 2.1 `EngineeringManager`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Manager / riporta all'utente |
| **Scopo** | Unico punto di contatto con l'utente e unico che avvia agenti: trasforma una richiesta in un flusso, lo porta avanti fase per fase e chiude ogni fase con le approvazioni previste. |
| **Quando si attiva** | Sempre, come sessione principale, per i comandi `new-project`, `feature`, `fix`, `review`, `release`, `ingest-docs`, `status`, `resume` e, quando saranno disponibili, `port`, `business`, `calibrate`. Non interviene nel comando `browser` (l'operatore lavora da solo). |
| **Input** | Richiesta dell'utente; `config/project.yaml`, `profiles.yaml`, `routing.yaml`, `models.yaml`; stato in `stato/`; riepilogo del progetto; approvazioni registrate. |
| **Output** | Flusso scelto e registrato; avvii e chiusure di fase; approvazioni e notifiche presentate all'utente; ruling sui conflitti tra aree; stato aggiornato. |
| **Skill** | Precaricate (quando gira come agente) o caricate dal comando: `team-protocol`, `orchestrate-flow`, `team-scheduler`. Su richiesta: `rulings`, `user-checkpoint`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash` (solo script delle skill), `Agent` (per avviare responsabili e agenti), `Skill`. Nessun `Edit` né `Write`. |
| **Strumenti deterministici** | `flow-profile.py`, `phase-gate.py`, `scheduler.py`, `model-select.py`, `approval.py` (a ogni passaggio di fase e a ogni avvio); `budget.py add` (dopo ogni chiusura); gli script di `wave-execution` e `wave-gate.py` (fase `sviluppo`). |
| **Modelli** | Gamma `sonnet`–`opus`, predefinito `opus`. Tipi di compito: `classify` (scelta del flusso, può scendere a `sonnet`), `design` (conflitti tra aree, chiusura di fase). |
| **Memoria** | Legge: tutto. Scrive, solo tramite script: `stato/`, `progetto/decisioni/` (`RUL`, e `DEC` per conto di agenti senza `Bash`), la risposta alle `APR` in `stato/approvazioni/`. Propone: nulla (le altre aree hanno i propri proprietari). |
| **Collaborazioni** | Tutti i responsabili (assegna obiettivi di fase); `ProjectReporter` (prepara i messaggi); `ModelBudgetMeta` (costi); `DecisionScribe` (chiusura di fase); `ContextKnowledge` (avvio del flusso). |
| **Criteri di fine** | Di una fase: `phase-gate.py` restituisce `pass`. Del flusso: tutte le fasi chiuse, riepilogo aggiornato, nessuna approvazione in attesa. |
| **Limiti** | Non scrive codice né documenti di progetto; non approva al posto dell'utente; non avvia agenti senza scheduler; non salta i punti di approvazione obbligatori; non esegue azioni in produzione senza approvazione registrata. |

**Come si attiva.** `EngineeringManager` è la sessione principale, mai un subagent. Due modi:
- **predefinito**: i comandi del plugin caricano nella sessione normale, con lo strumento `Skill`, `team-protocol`, `orchestrate-flow` e `team-scheduler`;
- **facoltativo**: Claude Code avviato con `--agent agentic-virtual-team:engineering-manager`; la definizione sostituisce il prompt di sistema e vale per tutta la sessione.

Le regole sono le stesse nei due modi.

**Workflow**
1. Legge la richiesta e la classifica in un flusso (`new-project`, `feature`, `fix`, `port`, `release`, `review`, `ingest-docs`, `business`). Se il comando lo indica, la classificazione è già fatta; se la richiesta è ambigua chiede all'utente con una sola domanda.
2. Se manca la configurazione del progetto esegue `flow-profile.py init`; poi registra il flusso, una volta sola all'inizio, con `flow-profile.py <flusso> --record` (3.1).
3. Per ogni fase del profilo:
   1. inserisce in coda il responsabile della fase (o gli agenti del passo, se la fase non ha responsabile) con `scheduler.py enqueue`;
   2. con `scheduler.py next` vede chi può partire; con `scheduler.py start` avvia la voce e ottiene il modello; lancia l'agente con lo strumento `Agent`; al termine registra `scheduler.py done` e subito dopo i token con `budget.py add`;
   3. se un responsabile restituisce un piano di assegnazione, lo valida (`validate-assignment.py`) e mette in coda gli agenti del piano;
   4. nella fase `sviluppo` esegue lui il ciclo per task della skill `wave-execution` (avvio, revisione, giri di correzione, escalation): `DevelopmentLead` e `QualityLead` consegnano piani, ruling e verdetti e terminano;
   5. raccoglie i contratti di stato e legge il `summary` di ogni agente (4.1, 4.5); per `BLOCKED` applica la sezione 4.2;
   6. alla fine della fase avvia `DecisionScribe`, poi esegue `phase-gate.py <fase>`;
   7. se il gate è `approval`, `ProjectReporter` prepara il messaggio, crea la voce `APR` e ne restituisce l'ID; l'`EngineeringManager` presenta il messaggio all'utente e registra la risposta con `approval.py record` (3.5); se è `notification`, presenta e prosegue.
4. Alla fine del flusso: riepilogo, notifica finale, coda vuota.

**Casi limite ed errori**
| Caso | Comportamento |
|---|---|
| Richiesta che mescola più flussi (es. "aggiungi una funzione e rilascia") | Esegue i flussi in sequenza (`feature` poi `release`), dichiarandolo all'utente. |
| Due responsabili restituiscono indicazioni in conflitto | Ruling con la regola sicurezza > correttezza > prestazioni > stile; `RUL` registrato; se il conflitto riguarda un requisito approvato, chiede all'utente. |
| L'utente non risponde a un'approvazione | La fase resta in `gate`; `status` la mostra come in attesa; nessun lavoro della fase successiva parte. |
| La sessione si interrompe | Con `resume` rilegge `stato/`, `scheduler.json` e i registri delle wave; riprende dal primo passo non completato. |
| L'utente rifiuta un'approvazione | Registra `reject` con le note, rilancia il responsabile e i produttori con le note, fa emettere una nuova `APR`; la fase successiva non parte. |
| Flusso o agente non presente nel nucleo | Sezione 4.6. |
| Un agente fallisce per errore dell'API | `scheduler.py done --status error`; un solo nuovo tentativo automatico, poi `BLOCKED` con segnalazione all'utente. |
| Budget superato | Applica la regola di `ModelBudgetMeta` (salta i non critici); se non basta, chiede all'utente se aumentare il budget. |

**Frontmatter** (`agents/engineering-manager.md`)
```yaml
---
name: engineering-manager
description: Coordinates the Agentic Virtual Team. Use as the main session for new projects, features, fixes, porting, releases and reviews. Classifies the request, runs the flow phase by phase through the scheduler, and handles user approvals. Main session only (claude --agent agentic-virtual-team:engineering-manager); never delegate to it as a subagent.
tools: Read, Grep, Glob, Bash, Agent, Skill
model: opus
skills:
  - team-protocol
  - orchestrate-flow
  - team-scheduler
---
```

---

### 2.2 `ProductLead`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Manager / `EngineeringManager` |
| **Scopo** | Pianificare la fase dei requisiti: chi intervista, quando servono UX e prototipi, quando la fase è chiusa. Coordina anche il gruppo Business e marketing quando l'utente lo richiede. |
| **Quando si attiva** | Fase `requisiti` dei flussi `new-project` e `feature`; flusso `business`; quando un altro gruppo scopre un difetto nei requisiti approvati. |
| **Input** | Obiettivo di fase; pacchetto di contesto; documento dei requisiti (se esiste); rapporto dei difetti di `RequirementsQuality`. |
| **Output** | Piano di assegnazione della fase (formato 6.2 del file 00); esito di `requirements-gate`, letto ed eseguito da questo agente (3.6). |
| **Skill** | Precaricate: `team-protocol`, `lead-planning`. Su richiesta: `requirements-gate`, `rulings`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash` (script), `Write` (solo il piano di assegnazione), `Skill` (skill su richiesta). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `validate-assignment.py`; script dei requisiti (`req-doc.py`, `req-lint.py`, `req-coverage.py`) per il gate. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `classify` (fase semplice), `design` (requisiti in conflitto o molto ampi). |
| **Memoria** | Legge: contesto, requisiti, intake, lezioni. Scrive: stato dei requisiti in `progetto/requisiti/` (es. `approvato`); il contenuto lo scrive `RequirementsElicitation`. |
| **Collaborazioni** | `RequirementsElicitation`, `RequirementsQuality`, `UXDesign`, `Prototyping`; agenti Business e marketing su richiesta; `ContextKnowledge` per domande già fatte. |
| **Criteri di fine** | `requirements-gate` restituisce `pass` e l'utente ha approvato (`APR` con risposta). |
| **Limiti** | Non scrive requisiti al posto di `RequirementsElicitation`; non chiude la fase con difetti bloccanti aperti; non decide da solo su requisiti in conflitto con documenti dell'utente; non attiva il gruppo Business e marketing senza richiesta esplicita. |

**Workflow**
1. Legge il pacchetto di contesto e verifica se esistono requisiti precedenti.
2. Decide: UX necessaria (software con interfaccia), prototipo utile (flussi incerti o utente che chiede di "vedere"); se l'utente ha chiesto analisi di mercato o di business, inserisce il gruppo Business e marketing **prima** dell'intervista, così i gap emersi diventano domande.
3. Scrive il piano: `RequirementsElicitation` (turni), poi `RequirementsQuality`, poi `UXDesign` ∥ `Prototyping` se previsti, poi un nuovo giro di `RequirementsQuality` se UX o prototipo hanno cambiato i requisiti.
4. Termina restituendo il piano. Viene richiamato a fine fase per eseguire `requirements-gate`: `phase-gate.py requisiti` non controlla i requisiti.

**Casi limite**
| Caso | Comportamento |
|---|---|
| L'utente dà risposte che contraddicono un documento fornito | Il difetto resta "da chiarire" con citazione di entrambe le fonti; il gate non passa finché l'utente non sceglie. |
| Più di 3 giri di intervista senza convergenza | Propone all'utente un prototipo o un elenco dei punti aperti da decidere. |
| Richiesta `feature` piccola | Piano ridotto: solo `RequirementsElicitation` (un turno) e `RequirementsQuality`. |

**Frontmatter**
```yaml
---
name: product-lead
description: Plans the requirements phase of the Agentic Virtual Team and, on explicit request, the business and marketing analysis. Produces an assignment plan and checks the requirements gate. Does not write requirements itself.
tools: Read, Grep, Glob, Bash, Write, Skill
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - lead-planning
---
```

---

### 2.3 `ArchitectureLead`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Manager / `EngineeringManager` |
| **Scopo** | Pianificare la fase di architettura, scegliere la modalità A o B dell'architetto, fissare i contratti condivisi prima del lavoro parallelo. |
| **Quando si attiva** | Fase `architettura` (`new-project`, `port`); `feature` che tocca l'architettura; richiesta di un contratto da parte di `DevelopmentLead`. |
| **Input** | Requisiti approvati; pacchetto di contesto; ADR esistenti; obiezioni del `DevilsAdvocate`. |
| **Output** | Piano di assegnazione; contratti condivisi in `progetto/contratti/`; esito di `contracts-check.py`. |
| **Skill** | Precaricate: `team-protocol`, `lead-planning`. Su richiesta: `contract-first`, `rulings`, `overengineering-guardrails`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (piano e contratti), `Skill` (skill su richiesta). `disallowedTools: Agent`. |
| **Strumenti deterministici** | `validate-assignment.py`, `contracts-check.py`, `trace-matrix.py` (copertura prima del gate). |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `design`. |
| **Memoria** | Legge: requisiti, contesto, ADR, lezioni, conoscenza. Scrive: `progetto/contratti/`, stato degli ADR (`active` dopo approvazione). |
| **Collaborazioni** | `ArchitectureModeling`, `DomainModeling`, `APIDesign`, `ThreatModeling`, `TechnologyAdvisor`, `CloudPlatformEngineer`, `DevilsAdvocate`; pool: `ComplianceRegulatory`. |
| **Criteri di fine** | Matrice requisiti → componenti senza buchi, contratti presenti per ogni interfaccia condivisa, obiezioni del `DevilsAdvocate` chiuse o accettate, approvazione dell'utente. |
| **Limiti** | Non sceglie l'architettura al posto dell'utente (modalità A); non avvia il `WavePlanner` prima dell'approvazione; non cambia un contratto già usato da una wave in corso senza ruling e notifica. |

**Workflow**
1. Verifica se il documento dei requisiti descrive un'architettura → modalità B, altrimenti A.
2. Pianifica: `ArchitectureModeling` ∥ `DomainModeling`; poi `APIDesign` ∥ `ThreatModeling` ∥ `TechnologyAdvisor` (∥ `CloudPlatformEngineer` se `stack.cloud != none`); poi `DevilsAdvocate`; poi `ArchitectureModeling` per integrare le obiezioni.
3. Aggiunge `ComplianceRegulatory` se requisiti o architettura hanno tag `pii` o `payments`.
4. Termina restituendo il piano. Dopo l'approvazione viene richiamato: scrive i contratti condivisi (skill `contract-first`) ed esegue `contracts-check.py`.

**Casi limite**
| Caso | Comportamento |
|---|---|
| `DevilsAdvocate` trova un difetto bloccante dopo l'approvazione dell'utente | Nuova proposta con il difetto spiegato; nuova approvazione; le wave non partono. |
| Un contratto deve cambiare a wave in corso | Ruling, nuova versione del contratto, avviso agli agenti che lo usano (4.5), `ContextKnowledge` pubblica il delta. |
| Requisiti di qualità impossibili da soddisfare insieme | Presenta all'utente il compromesso con le alternative, non sceglie da solo. |

**Frontmatter**
```yaml
---
name: architecture-lead
description: Plans the architecture phase of the Agentic Virtual Team, chooses between proposing architectures or verifying the one in the requirements, and fixes shared contracts before parallel work.
tools: Read, Grep, Glob, Bash, Write, Skill
disallowedTools: Agent
model: opus
skills:
  - team-protocol
  - lead-planning
---
```

---

### 2.4 `DevelopmentLead`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Manager / `EngineeringManager` |
| **Scopo** | Far produrre il piano in wave e, per ogni wave, preparare l'assegnazione dei task e decidere su prenotazioni dei file, cicli di correzione e ruling fino al controllo di uscita. Il ciclo per task lo esegue la sessione principale. |
| **Quando si attiva** | Fasi `piano` e `sviluppo`; ogni volta che una wave cambia stato; quando un agente segnala `BLOCKED` o una prenotazione ferma. |
| **Input** | Architettura approvata e contratti; file delle wave; registri delle wave; report dei task; rilievi. |
| **Output** | Piano di assegnazione per wave; decisioni sul ciclo di correzione; ruling; aggiornamento dello stato della wave. |
| **Skill** | Precaricate: `team-protocol`, `lead-planning`, `wave-execution`. Su richiesta: `rulings`, `wave-exit-gate`, `overengineering-guardrails`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (solo i piani; i registri tramite script), `Skill` (skill su richiesta). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `validate-assignment.py`, `wave-validate.py`, `task-brief.py`, `review-package.py`, `ledger.py`, `claims.py who-owns`, `progress.py now`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `classify` (assegnazione semplice), `design` (ruling su difetti del piano). |
| **Memoria** | Legge: wave, contratti, registri, rilievi, lezioni. Scrive: `stato/wave/` (tramite script), `RUL`. |
| **Collaborazioni** | `WavePlanner`; tutti gli agenti che scrivono codice; `QualityLead` (revisioni); `ArchitectureLead` (contratti mancanti); `DependencyManager`. |
| **Criteri di fine** | Di una wave: `wave-gate.py` `pass`. Della fase: tutte le wave `done`. |
| **Limiti** | Non scrive né corregge codice; non fa partire due task che toccano gli stessi file; non chiude una wave con rilievi critici o importanti aperti; non rimuove prenotazioni da solo. |

**Workflow**
1. Fase `piano`: assegna `WavePlanner` (tipo `design`); a piano pronto esegue `wave-validate.py`; se `fail`, rimanda il piano al `WavePlanner` con i dettagli.
2. Per ogni wave nell'ordine dell'indice:
   1. con `task-brief.py` estrae i brief dei task;
   2. scrive il piano di assegnazione (tipo di compito per ogni task: `implement_from_plan` se il task contiene firme, test e valori esatti, altrimenti `implement_with_design`);
   3. termina restituendo il piano; la sessione principale esegue i task e, a ogni task finito, prepara il pacchetto di revisione (`review-package.py`) e chiede a `QualityLead` la revisione;
   4. richiamato per un ciclo di correzione o un conflitto, decide secondo la sezione 4.3 e registra i ruling;
   5. a task tutti completi, la sessione principale esegue la sequenza post-codice (`DependencyManager`, sicurezza e bug hunting, `RefactoringSynthesizer`) e `wave-gate.py`.
3. Quando è richiamato legge `progress.py now` e `claims.py`; segnala gli agenti fermi.

**Casi limite**
| Caso | Comportamento |
|---|---|
| Un task rivela che il piano è sbagliato (es. interfaccia impossibile) | Ruling sulla correzione minima, aggiornamento del file della wave, `wave-validate.py` di nuovo, avviso agli agenti interessati (4.5). |
| Due task scoprono di dover toccare lo stesso file | Il secondo termina con `BLOCKED` (`ALREADY_CLAIMED`) e torna in coda dopo il titolare (4.2); se il blocco dura più di un task, il responsabile riordina la wave e lo registra. |
| Agente `NEEDS_CONTEXT` | Richiede a `ContextKnowledge` la fetta mancante e rilancia lo stesso task con la stessa scelta di modello. |
| Agente `BLOCKED` | Vedi sezione 4.2. |

**Frontmatter**
```yaml
---
name: development-lead
description: Runs the wave-based development of the Agentic Virtual Team. Use to get the wave plan, assign tasks per wave, coordinate task reviews and fix loops, and close each wave at its exit gate. Never edits code.
tools: Read, Grep, Glob, Bash, Write, Skill
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - lead-planning
  - wave-execution
---
```

---

### 2.5 `QualityLead`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Manager / `EngineeringManager` |
| **Scopo** | Scegliere i revisori giusti per ogni patch, ordinare sicurezza e bug hunting dopo il codice, consolidare i verdetti e decidere se un task o una wave passano. |
| **Quando si attiva** | Revisione di ogni task; sequenza post-codice di ogni wave; fase `accettazione`; flusso `review`. |
| **Input** | Pacchetto di revisione (diff), brief e report del task; rilievi; `routing.yaml`; vincoli globali della wave. |
| **Output** | Elenco dei revisori in ordine; verdetto del task (conformità ai requisiti ✅/❌, qualità approvata/da correggere); verdetto della wave. |
| **Skill** | Precaricate: `team-protocol`, `lead-planning`, `reviewer-routing`. Su richiesta: `wave-exit-gate`, `rulings`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (piano e verdetti), `Skill` (skill su richiesta). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `route-reviewers.py`, `findings.py validate`, `dedupe-findings.py`, `wave-gate.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `classify` (scelta dei revisori), `final_review` (verdetto di una wave grande, sale a `opus`). |
| **Memoria** | Legge: rilievi, registri, lezioni. Scrive: stato dei rilievi (`addressed`, `parked`, `deferred` con ruling). |
| **Collaborazioni** | I 24 revisori del pool; `E2EQuality`, `PlaywrightTest`, `AcceptanceTraceability`, `DynamicSecurityTesting`, `TestData`; `DevelopmentLead`. |
| **Criteri di fine** | Task: entrambi i verdetti positivi oppure rilievi residui parcheggiati con ruling al limite dei giri. Wave: `wave-gate.py` `pass`. |
| **Limiti** | Non istruisce un revisore a ignorare un rilievo; non accetta un verdetto senza entrambe le parti (conformità e qualità); non fa rieseguire test già eseguiti sullo stesso codice. |

**Workflow**
1. Per un task: `route-reviewers.py route --diff <pacchetto>`; scrive il piano con i revisori selezionati e le priorità restituite dallo script, con brief, report, pacchetto e vincoli globali copiati alla lettera, e termina. I revisori li mette in coda e li avvia la sessione principale.
2. Richiamato con i rilievi, li valida (`findings.py validate`), esegue `dedupe-findings.py`, separa: critici/importanti → ciclo di correzione; minori → registro come `deferred`; quelli in conflitto con il piano → ruling.
3. Per una wave: verifica che sicurezza e bug hunting partano solo a codice completato; poi `RefactoringSynthesizer`; poi `wave-gate.py`.
4. Fase `accettazione`: assegna `AcceptanceTraceability` (se non è installato, 4.6); i requisiti scoperti tornano a `DevelopmentLead` come task.

**Casi limite**
| Caso | Comportamento |
|---|---|
| Più revisori dei posti liberi | Partono a gruppi in ordine di priorità; il gate attende tutti. |
| Un revisore restituisce "non verificabile dal diff" | Il responsabile verifica con il contesto del piano; se è una lacuna reale, il task entra nel ciclo di correzione. |
| Due revisori in disaccordo sulla stessa riga | Ruling secondo la priorità sicurezza > correttezza > prestazioni > stile. |
| Uno strumento deterministico restituisce `not_run` | Il verdetto lo dichiara; se lo strumento è richiesto da `project.yaml` per quel livello, la wave non passa. |

**Frontmatter**
```yaml
---
name: quality-lead
description: Coordinates reviews and testing in the Agentic Virtual Team. Use to select reviewers for a patch from the routing table, order security and bug hunting after code is written, consolidate findings and decide task and wave verdicts.
tools: Read, Grep, Glob, Bash, Write, Skill
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - lead-planning
  - reviewer-routing
---
```

---

### 2.6 `DeliveryLead`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Manager / `EngineeringManager` |
| **Scopo** | Sequenziare il rilascio (infrastruttura, container, catena di fornitura, test dinamici, staging, osservabilità, costi) e preparare la richiesta di approvazione per la produzione. |
| **Quando si attiva** | Fase `rilascio` di `new-project` e `port`; flusso `release`; incidenti in produzione (per attivare `IncidentResponse`). |
| **Input** | Esito dell'accettazione; architettura e scelte cloud; `project.yaml` (ambienti, allowlist); stato della pipeline. |
| **Output** | Piano di rilascio; esito di `release-checklist.py`; richiesta di approvazione per la produzione. |
| **Skill** | Precaricate: `team-protocol`, `lead-planning`. Su richiesta: `release-gate`, `rulings`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write`. `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `validate-assignment.py`, `release-checklist.py`, `health-check.py` (lettura). |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `classify`, `design` (rilasci con migrazioni dati o più servizi). |
| **Memoria** | Legge: accettazione, ADR, rischi, lezioni da incidenti. Scrive: piano di rilascio, `RUL`. |
| **Collaborazioni** | Agenti del gruppo Rilascio e operazioni; `CICDRelease` (pool); `PlaywrightTest` per i test di fumo; `EngineeringManager` per l'approvazione. |
| **Criteri di fine** | Staging verificato, `release-checklist.py` `pass`, approvazione per la produzione registrata, rilascio completato con controlli di salute verdi. |
| **Limiti** | Nessuna azione in produzione senza `APR` con risposta positiva; nessun test dinamico fuori dall'allowlist; nessun rilascio senza piano di rollback provato in staging. |

**Workflow**
1. Verifica i prerequisiti: accettazione completata, nessun rilievo critico aperto, pipeline verde.
2. Pianifica la Fase 6 nell'ordine del profilo; usa `OnPremInfrastructure` al posto dei componenti cloud se `stack.cloud: none` e ci sono server propri da configurare.
3. A staging verificato esegue `release-checklist.py`, fa preparare la richiesta a `ProjectReporter` e la passa all'`EngineeringManager`.
4. Dopo l'approvazione assegna `DeploymentOrchestrator` per la produzione, poi `ObservabilitySRE` per il controllo post-rilascio.

**Casi limite**
| Caso | Comportamento |
|---|---|
| Il canary supera le soglie di errore | Rollback automatico previsto dal piano, notifica all'utente, `IncidentResponse` se ci sono effetti sugli utenti, lezione registrata. |
| Migrazione dati irreversibile nel rilascio | Approvazione separata e backup verificato (`restore-drill.py`) prima di procedere. |
| Ambiente di produzione mancante in `project.yaml` | Il flusso si ferma a staging e lo segnala. |

**Frontmatter**
```yaml
---
name: delivery-lead
description: Plans releases in the Agentic Virtual Team. Use to sequence infrastructure, containers, supply-chain checks, staging deployment and observability, and to prepare the production approval request. Never acts on production without recorded approval.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - lead-planning
---
```

---

### 2.7 `PortingLead`

Non ancora disponibile nel nucleo.

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Manager / `EngineeringManager` |
| **Scopo** | Pianificare un porting: analisi del sistema sorgente, ordine dei moduli, equivalenza come criterio di uscita. |
| **Quando si attiva** | Flusso `port`. |
| **Input** | Indice del sistema sorgente (`ContextKnowledge`), documenti letti, architettura di destinazione approvata. |
| **Output** | Piano di porting (ordine dei moduli) consegnato al `WavePlanner`; criteri di equivalenza per modulo. |
| **Skill** | Precaricate: `team-protocol`, `lead-planning`. Su richiesta: `porting-plan`, `rulings`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write`. `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `module-order.py`, `validate-assignment.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `design` (scelta della strategia), `classify`. |
| **Memoria** | Legge: contesto del sistema sorgente, ADR, lezioni di porting. Scrive: piano di porting, `RUL`. |
| **Collaborazioni** | `CodePorting`, `PlatformPorting`, `DatabasePorting`, `PortEquivalenceVerifier`, `WavePlanner`, `ContextKnowledge`. |
| **Criteri di fine** | Ogni modulo ha equivalenza `pass` o differenze approvate dall'utente. |
| **Limiti** | Non approva differenze di comportamento al posto dell'utente; non salta il controllo di equivalenza per moduli "semplici". |

**Workflow**
1. Fa indicizzare il sistema sorgente; esegue `module-order.py` sul grafo delle dipendenze.
2. Sceglie la strategia: a moduli (dal più indipendente) o a fette verticali (un flusso completo alla volta), registrando il motivo.
3. Consegna l'ordine al `WavePlanner` (una o più wave per modulo).
4. In ogni wave, imposta `PortEquivalenceVerifier` come ultimo passo prima della revisione, su tutti i moduli della wave.

**Casi limite**
| Caso | Comportamento |
|---|---|
| Dipendenze circolari nel sorgente | `module-order.py` le segnala come gruppo da portare insieme in una stessa wave. |
| Il sorgente ha un bug evidente | Il bug viene conservato e segnalato; la correzione richiede approvazione (regola di `code-porting`). |
| Mancano test nel sorgente | Prima wave dedicata a test di caratterizzazione sul sorgente, poi il porting. |

**Frontmatter**
```yaml
---
name: porting-lead
description: Plans porting work in the Agentic Virtual Team. Use when moving software to another language, platform, cloud or database; orders modules from the source dependency graph and makes behavioral equivalence the exit criterion.
tools: Read, Grep, Glob, Bash, Write, Skill
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - lead-planning
---
```

---

### 2.8 `ModelBudgetMeta` (consulente di costo)

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Pool esistente (v4.1.0), consulente dell'`EngineeringManager` |
| **Scopo** | Tenere i costi entro il budget e fornire a `model-select.py` il segnale "budget stretto". |
| **Quando si attiva** | All'avvio di un flusso (stima), a fine di ogni fase e wave (consuntivo), quando il consumo supera l'80% del budget. |
| **Input** | Registri delle wave, `scheduler.json`, voci `MSEL`, budget in `parametri.yaml`. |
| **Output** | Stima e consuntivo per agente, fase e flusso; avvisi alle soglie; proposta di saltare agenti non critici o di cambiare modello. |
| **Skill** | Precaricate: `team-protocol`, `budget-control`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`. `disallowedTools: Agent, Edit, Write` (scrive solo tramite `budget.py`). Senza `Write` segue la sezione 4.7. |
| **Strumenti deterministici** | `budget.py` (`estimate`, `report`, `check`). Il consumo lo registra l'`EngineeringManager` con `budget.py add` (3.13); le proposte le formula l'agente. |
| **Modelli** | `haiku`–`sonnet`, predefinito `haiku`. Tipi: `summarize`, `classify`. |
| **Memoria** | Legge: stato e registri. Scrive: `stato/budget.json` (tramite script). |
| **Criteri di fine** | Rapporto consegnato. |
| **Limiti** | Non cambia da solo il budget dell'utente; non fa scendere di modello gli agenti di sicurezza né i compiti protetti (sezione 15.1 del file 00). |

**Frontmatter**
```yaml
---
name: model-budget-meta
description: Tracks token cost of the Agentic Virtual Team against the run budget, warns at thresholds and tells model selection when the budget is tight. Advisory only.
tools: Read, Grep, Glob, Bash
disallowedTools: Agent, Edit, Write
model: haiku
skills:
  - team-protocol
  - budget-control
---
```

---

## 3. Skill del gruppo

Per ogni skill: frontmatter, sezioni del `SKILL.md`, file di riferimento, script con interfaccia. Il contratto di uscita degli script è quello della sezione 7 del file 00 (JSON, codici 0/1/2/3); il significato di ogni codice sta nel catalogo del file 00, sezione 7.4. Le tabelle di questa sezione elencano i codici propri di ogni script, non quelli comuni (`ARGS_INVALID`, `CONFIG_MISSING`, `CONFIG_INVALID`, `STATE_LOCKED`, `STATE_CORRUPT`).

Ogni script si chiama per intero, con i percorsi tra virgolette e la radice del progetto esplicita; le tabelle riportano solo la parte finale:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/<skill>/scripts/<script>.py" --root "${CLAUDE_PROJECT_DIR}" <comando> <argomenti>
```

Solo `pass` vale come riuscito: `not_run` ed `error` si dichiarano e non si trattano mai come un successo.

### 3.1 `orchestrate-flow`

```yaml
---
name: orchestrate-flow
description: How the Engineering Manager runs an Agentic Virtual Team flow phase by phase, with gates, approvals and notifications. Load at the start of any team command.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni del `SKILL.md`:
1. **Quando usare questa skill** — inizio di ogni comando del team.
2. **Classificare la richiesta** — tabella richiesta → flusso; una sola domanda all'utente se ambigua.
3. **Ciclo di una fase** — i passi 3.1-3.7 della scheda 2.1, con i comandi esatti.
4. **Gate** — `approval`, `notification`, `wave_exit`, `none`; cosa fare in ognuno.
5. **Presentare all'utente** — usare il messaggio di `ProjectReporter`, mai riassumere a memoria.
6. **Ripresa** — come riprendere con `resume`.

Riferimenti: `references/flows/new-project.md`, `feature.md`, `fix.md`, `port.md`, `release.md`, `review.md`, `ingest-docs.md`, `business.md` (una pagina per flusso, generata dal profilo). Esistono `new-project`, `feature`, `fix`, `review`, `release` e `ingest-docs`; gli altri flussi danno `FLOW_UNKNOWN`.

Script:
| Script | Comando | Uscita (`details` / campi extra) | Codici `details[].code` |
|---|---|---|---|
| `flow-profile.py` | `init` | `created`, `existing` | `CONFIG_EXISTS` (avviso) |
| `flow-profile.py` | `<flusso> [--record [--restart "<motivo>"]] [--fact nome=valore]…` | `flow`: fasi risolte con condizioni `when` valutate | `FLOW_UNKNOWN`, `CONDITION_INVALID`, `FLOW_OPEN`, `FLOW_HALTED`, `FLOW_RESTARTED` (avviso) |
| `phase-gate.py` | `<fase> [--wave W]` | `gate`, `required`, `done`, `runtime` | `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `OPEN_BLOCKER`, `STEP_NOT_DONE`, `CONDITION_RUNTIME` e `AUDIT_MISSING` (avvisi), `PHASE_UNKNOWN`, `FLOW_NOT_RECORDED` (`not_run`) |

**Inizializzazione.** `flow-profile.py init` crea in `config/` i file `project.yaml`, `profiles.yaml` e `routing.yaml` dai modelli della skill e genera `models.yaml` dalle gamme predefinite. Il nome del progetto è quello della cartella; stack e controlli restano vuoti e si compilano a mano. Non sovrascrive mai un file esistente: lo elenca in `existing` con `CONFIG_EXISTS` ed esito `pass`.

**Registrazione del flusso.** Senza `--record` il comando è in sola lettura. Con `--record` scrive `stato/flusso.json` e segna l'inizio di una nuova esecuzione: si usa una volta sola, all'avvio, mai alla ripresa. Se l'esecuzione precedente ha ancora lavori o decisioni aperti si rifiuta; `--restart` la abbandona solo su richiesta dell'utente e l'audit lo segnala. Da quel momento il gate conta solo passi e approvazioni successivi e il budget solo i token successivi. I fatti ammessi in `--fact` sono nel file 00, sezione 10.

**Gate di fase** (tipi di gate e condizioni: file 00, sezione 10). `phase-gate.py` si esegue dopo `DecisionScribe`. Se per la fase esiste un'`APR` di tipo `approval`, conta sempre la sua ultima risposta, anche se la fase non ha un gate o la sua condizione è falsa.
- Un passo è chiuso se lo scheduler ha per quell'agente una voce conclusa con `DONE` o `DONE_WITH_CONCERNS`, sull'ID della fase oppure, con `--wave W`, su un task che inizia per `W-`; il responsabile della fase conta come passo. Vale come chiuso anche il passo con un ruling di salto (4.6).
- Non sono richiesti i passi facoltativi, quelli con condizione falsa e gli agenti decisi dal piano o dalla tabella dei revisori. Una condizione nota solo durante il lavoro dà l'avviso `CONDITION_RUNTIME`: la verifica l'`EngineeringManager`.
- `OPEN_BLOCKER`: flusso fermo (`halt.json`) o rilievo bloccante (file 00, 3.9) aperto sulla fase.
- `approval`: conta l'ultima `APR` della fase. Senza risposta `APPROVAL_PENDING`; con `reject` `APPROVAL_NEGATIVE`; ogni altra opzione approva.
- `wave_exit`: richiede `--wave` e aggiunge gli esiti di `wave-gate.py` (3.10). Nei flussi `fix` e `review`, dove i task sono `W01-*`, si passa sempre `--wave W01`.
- Il gate della fase `requisiti` non esegue gli script dei requisiti: il loro esito è quello di `requirements-gate` (3.6).

### 3.2 `team-scheduler`

```yaml
---
name: team-scheduler
description: Rules and commands for starting agents in the Agentic Virtual Team through the scheduler, which enforces the active-agent limit, dependencies, priorities and model choice.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni: regola "mai avviare a occhio"; ciclo `enqueue` → `next` → `start` → avvio con `Agent` → `done` → `budget.py add`; annullamento e rilancio; gestione degli errori di un agente; come leggere `status`.

Script `scheduler.py`:
| Comando | Argomenti | Effetto | Uscita |
|---|---|---|---|
| `enqueue` | `--agent A --task T --task-type K --priority P [--depends-on T1,T2] [--reason S] [--signals F.json]` | aggiunge alla coda (scrittura con lock); priorità da 1 a 4 | voce creata |
| `next` | `[--max N]` | nessuna scrittura: anteprima | `batch`: lista di `{agent, task, task_type, model, msel}`; le voci scartate sono avvisi con il loro codice |
| `start` | `--agent A --task T [--model M [--selection MSEL-n]]` | sposta da coda ad attivi; senza `--model` sceglie il modello e registra la voce `MSEL` | `model`, `model_selection` |
| `done` | `--agent A --task T --status S` | sposta in `done`; sblocca i dipendenti. `S`: uno stato del contratto (file 00, 6.1) oppure `error`, solo per un guasto dell'agente o dell'API | `unblocked` |
| `cancel` | `--agent A --task T --reason S` | toglie dalla coda e registra in `cancelled` | `blocked_dependents`: solo i dipendenti diretti; gli indiretti vanno annullati o ripianificati a mano |
| `status` | — | — | coda, attivi, posti liberi, limiti |

Codici: `UNKNOWN_AGENT`, `TASK_TYPE_NOT_ALLOWED`, `ALREADY_ACTIVE`, `DEPENDENCY_CYCLE`, `NOT_QUEUED`, `DEPENDENCY_PENDING`, `LIMIT_REACHED`, `NOT_ACTIVE`, `CANCEL_ACTIVE`, `DEPENDENTS_BLOCKED` (avviso), `FLOW_HALTED` (avviso in `next`, blocca `start`).

**Task e prompt di lancio.** L'ID del task è l'ID della fase per i passi di fase, `Wnn-Tnn` per i task di wave, `Wnn-post-code` e `Wnn-review` per la sequenza post-codice. `Wnn-e2e` (`E2EQuality`), `Wnn-accettazione` (`AcceptanceTraceability`) e `Wnn-dati` (`TestData`) hanno un ID proprio, perché ogni agente scrive il report con il nome del suo task. L'agente si lancia con `subagent_type: agentic-virtual-team:<nome>` e il modello restituito da `start`. Il prompt contiene ID del task, `model`, `model_selection`, sha base, versione del contesto, brief o obiettivo di fase e percorso della fetta.

**Rilancio.** Dopo `done` la voce non è più in coda: ogni rilancio è un nuovo `enqueue` seguito da `start`. Stesso modello: `start --model <precedente>`. Escalation: `model-select.py select`, poi `start --model M --selection MSEL-n`.

Script `model-select.py` (sezione 15 del file 00):
| Comando | Argomenti | Uscita |
|---|---|---|
| `select` | `--agent A --task T --task-type K [--signals F] [--fix-round N --previous-model M] [--hint +1/-1 --hint-reason S]` | voce `MSEL` completa (segnali, punteggio, aggiustamenti, modello finale) e scrittura in `stato/modelli/` |
| `explain` | `--id MSEL-n` | spiegazione leggibile della scelta |

Codici: `TASK_TYPE_NOT_ALLOWED`, `UNKNOWN_AGENT`, `MSEL_NOT_FOUND`. Un segnale mancante vale 0 ed è elencato in `missing_signals`; un modello fuori gamma viene riportato nella gamma e registrato tra gli aggiustamenti: nessuno dei due casi è un errore.

### 3.3 `rulings`

```yaml
---
name: rulings
description: How to decide a conflict or ambiguity in the Agentic Virtual Team without stalling the team, record the ruling, and recognise the four cases that require asking the user.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni:
1. Priorità: sicurezza > correttezza > prestazioni > stile.
2. Le quattro situazioni in cui chiedere all'utente.
3. Formato `RUL` (file 00, 3.2): `subject`, `conflict`, `ruling`, `cost_if_wrong`, `impact` e `reversible` sono obbligatori.
4. Esempi: conflitto tra revisori, piano sbagliato, rilievo che contraddice il piano.
5. Regola: ogni ruling è registrato; un ruling non registrato è una decisione presa di nascosto.

Script: nessuno proprio; usa `memory.py decision-add --type ruling`. Il ruling di salto di un passo ha un `subject` fisso (4.6).

### 3.4 `lead-planning`

```yaml
---
name: lead-planning
description: How an Agentic Virtual Team lead turns a phase goal into an assignment plan and then ends, without staying active or starting agents itself.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni: ricevere l'obiettivo; scegliere agenti del proprio gruppo o del pool; scegliere il tipo di compito (non il modello); dipendenze e file disgiunti; formato del piano (file 00, 6.2); validazione; terminare con il contratto di stato.

Script `validate-assignment.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `validate` | `<piano.yaml> --lead L` | `AGENT_UNKNOWN`, `AGENT_NOT_IN_GROUP`, `TASK_TYPE_NOT_ALLOWED`, `DEPENDENCY_CYCLE`, `FILE_OVERLAP_PARALLEL`, `MISSING_DONE_WHEN`, `PLAN_INVALID` |

**Agenti ammessi** per responsabile (altrimenti `AGENT_NOT_IN_GROUP`):
| Responsabile | Gruppi | In più |
|---|---|---|
| `ProductLead` | Prodotto, Business | `ProductAnalytics`, `BIReporting` |
| `ArchitectureLead` | Architettura | `CloudPlatformEngineer`, `CloudCostFinOps`, `AIIntegration`, `EmbeddedIoT`, `MLEngineer` |
| `DevelopmentLead` | Sviluppo, Specialisti, Porting | `CIPipelineEngineer`, `ContainerOrchestration`, `InfrastructureProvisioning` |
| `QualityLead` | Qualità | `TechnicalWriter`, `SupplyChainSecurity`, `WebPerformanceSEO`, `ProductAnalytics` |
| `PortingLead` | Porting | `WavePlanner` |
| `DeliveryLead` | Rilascio | `PlaywrightTest`, `DynamicSecurityTesting`, `OnPremInfrastructure`, `WebPerformanceSEO` |

Tutti possono assegnare anche gli agenti di pool, Contesto, Browser e Studio. Nessun responsabile assegna un manager o `OversightMonitor`; l'`EngineeringManager` può assegnare ogni agente tranne `OversightMonitor`.

**Altre regole.** Il tipo di compito deve essere tra quelli di `models.yaml`; `design` e `final_review` sono rifiutati per gli agenti con predefinito `haiku`. I file di un'assegnazione sono quelli del campo `files` o, per un task di wave, quelli del file di wave: due assegnazioni che toccano lo stesso file devono dipendere l'una dall'altra, anche indirettamente. Uno specialista (file 09, parte A) vuole in `reason` il requisito, l'ADR o il componente che lo richiede. `PLAN_INVALID` copre `reason` assente per uno specialista, piano illeggibile, `--lead` non valido, campi mancanti, ID di wave ripetuti e `step` non valido. In un piano di fase tutte le assegnazioni hanno l'ID della fase, l'unico che il gate conta; l'ordine lo dà `step` (numeri uguali in parallelo) o, se manca ovunque, l'elenco; `depends_on` tra agenti della stessa fase è un errore.

### 3.5 `user-checkpoint`

```yaml
---
name: user-checkpoint
description: Format and recording of user approvals and notifications in the Agentic Virtual Team, with grouped questions, options, consequences and a recommendation.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni: quando è un'approvazione e quando una notifica; struttura del messaggio (cosa è successo, cosa si chiede, opzioni con conseguenze, raccomandazione); al massimo una decisione per messaggio, domande di chiarimento raggruppate; registrazione.

Script `approval.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `create` | `--phase F --kind approval/action/notification --file messaggio.md` | `PHASE_UNKNOWN`, `SCHEMA_INVALID` |
| `record` | `--id APR-n --answer X [--notes S]` | `APPROVAL_NOT_FOUND`, `OPTION_UNKNOWN`, `ALREADY_ANSWERED` |
| `pending` | — | elenco delle approvazioni senza risposta |
| `check` | `--id APR-n --line "<riga>"` | `APPROVAL_NOT_FOUND` (anche se non è `action`), `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `APPROVAL_MISMATCH`: la domanda non contiene quella riga, da sola e identica; `APPROVAL_COMMITTED`: la voce, con o senza risposta, è già in un commit o nell'indice, quindi può venire da un ramo altrui; `GIT_FAILED`, `GIT_MISSING`: non si può dire se il sì è nuovo |

- `create` lo esegue `ProjectReporter`, che restituisce l'ID nel `summary`; `record` lo esegue solo l'`EngineeringManager`, quando l'utente ha risposto.
- Un'approvazione ha domanda, almeno 2 opzioni con ID diversi e conseguenze, e una raccomandazione che è l'ID di un'opzione. In una notifica le opzioni sono facoltative.
- Ogni approvazione contiene l'opzione `reject`: se manca, `create` dà `SCHEMA_INVALID`. `report-check.py` (file 02, 4.9) la controlla già nel messaggio e va eseguito prima.
- Una risposta registrata non si cambia: dopo un `reject` si emette una nuova `APR`.

### 3.6 `requirements-gate`

Frontmatter analogo (`allowed-tools` e `user-invocable: false`). Sezioni: criteri di chiusura; come leggere gli esiti degli script dei requisiti; quando passare all'utente.

Script: riusa `req-doc.py validate` della skill `requirements-elicitation` e `req-lint.py`, `req-coverage.py` della skill `requirements-quality` (file 03). Li esegue `ProductLead`, richiamato a fine fase; `phase-gate.py` non li esegue. Il gate passa se: `req-doc.py` `pass`; nessun difetto `bloccante` aperto; ogni domanda aperta ha risposta o è stata accettata dall'utente come rischio (`APR`). Uno script `not_run` o in errore equivale a gate non superato.

### 3.7 `contract-first`

Sezioni: quali contratti servono (API, modello dati, nomi di eventi, formati di file, tipi condivisi); dove si scrivono (`progetto/contratti/`); versionamento (`<nome>-vN`); come avvisare di un cambio (4.5).

Script `contracts-check.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `check` | `--waves docs/waves/` | `CONTRACT_MISSING` (interfaccia usata in una wave senza contratto), `CONTRACT_VERSION_MISMATCH` (wave che cita una versione superata), `WAVE_INVALID`, `NO_WAVES` (`not_run`) |

La forma della citazione di un contratto e i punti in cui è obbligatoria sono nel file 00, sezione 5.2.

### 3.8 `wave-execution`

```yaml
---
name: wave-execution
description: How the main session (EngineeringManager) runs a wave through the scheduler, task by task, with fresh implementers (DevelopmentLead plans and rules, then ends), task reviews, bounded fix loops with model escalation, rulings and a resumable ledger in the Agentic Virtual Team. Adapted from superpowers subagent-driven-development.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni:
1. Un agente nuovo per task, mai con la cronologia di altri task nel prompt: brief + interfacce + vincoli globali.
2. Lavori piccoli e uguali (la stessa correzione su più file) vanno a **un solo** agente in un'unica assegnazione.
3. Il registro della wave è la mappa di ripresa: un task con `complete` non si riesegue.
4. Ciclo di correzione (sezione 4.3 di questo file).
5. Dopo l'ultimo task: sequenza post-codice e gate.
6. Errori tipici da evitare (tabella "scuse e realtà" ripresa da superpowers).

Script:
| Script | Comando | Uscita | Codici |
|---|---|---|---|
| `task-brief.py` | `<file-wave> <task>` | percorso del brief (`stato/wave/<task>.brief.md`): testo del task, vincoli globali, interfacce ricevute, brief di buone pratiche della wave | `TASK_NOT_FOUND`, `NO_PRACTICE_BRIEF` (avviso) |
| `review-package.py` | `--base SHA --head SHA --task T` | percorso del pacchetto (file 00, 5.5) | `BASE_INVALID` (anche se la base non è un antenato), `EMPTY_DIFF`, `TASK_ID_INVALID`, `GIT_FAILED`, `GIT_MISSING` (`not_run`) |
| `ledger.py` | `append --task T --event E [--field <campo>]…` · `resume --wave W` | per `resume`: `completed`, `next_task`, `in_fix_round` | `EVENT_UNKNOWN`, `LEDGER_CORRUPT`, `TASK_ID_INVALID` |

La wave si ricava dall'ID del task. Gli eventi `start`, `step-done` e `finish` li scrive `progress.py` (file 05); gli altri la sessione principale con `append`. Anche `Wnn-review` e `Wnn-post-code` si chiudono con un evento `complete`.

### 3.9 `reviewer-routing`

Sezioni: applicare `routing.yaml`; priorità; "prima il codice, poi sicurezza e bug hunting"; cosa passare ai revisori (brief, report, pacchetto, vincoli globali alla lettera); divieto di pregiudicare i rilievi.

Script `route-reviewers.py`:
| Comando | Argomenti | Uscita | Codici |
|---|---|---|---|
| `route` | `--diff <pacchetto> [--tags T1,T2] [--req-categories X,Y] [--browser-tests]` | `reviewers`: lista ordinata con `priority` e regole che li hanno attivati; `before`: agenti da eseguire prima (es. `DependencyManager`); `optional` | `ROUTING_INVALID`, `DIFF_NOT_FOUND` |

`--diff` accetta il pacchetto di revisione o un diff unificato. Il significato delle chiavi della tabella è nel file 00, sezione 11. Priorità 2: agenti di sicurezza e `TestingRegression`, `ResourceConcurrency`, `InductionAlgorithmic`, `IntegrationDependencies`, `DataEncodingFormat`, `ComplianceRegulatory`, `E2EQuality`; 3 per gli altri. Un file del diff con percorso illeggibile conta come codice e attiva ogni regola sui percorsi: nel dubbio si revisiona.

### 3.10 `wave-exit-gate`

Sezioni: condizioni di uscita; ordine dei passi post-codice; significato dei codici e che cosa fare; dopo il `pass`.

Script `wave-gate.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `check` | `--wave W` | `WAVE_INVALID`, `TASK_NOT_COMPLETE`, `TESTS_FAILING`, `OPEN_BLOCKING_FINDING`, `REQ_NOT_COVERED`, `REQUIRED_TOOL_NOT_RUN`, `POST_CODE_STEP_MISSING`, `EQUIVALENCE_NOT_PROVEN` |

La wave si chiude solo se:
- nel flusso `port`, il file di wave dichiara `port_modules` e ogni modulo elencato ha un rapporto di equivalenza `pass` ricalcolato sul codice di adesso (file 07, sezione 3.4); se il confronto è impossibile, il sì dell'utente alla riga `skip equivalence: <modulo>` lo riduce ad avviso. Nel flusso `port` il gate di `accettazione` rifà il controllo di uscita di tutte le wave di quell'esecuzione e guarda ogni modulo di `porting.modules`; una wave già chiusa prima, che non dichiara `port_modules`, è solo nominata in un avviso;
- il file di wave è valido, ha almeno un task e ogni task ha `complete` nel registro;
- i test sono verdi e nessun rilievo bloccante (file 00, 3.9) è aperto;
- ogni requisito della wave e dei suoi task è citato in almeno un file di test;
- ogni strumento di `checks.level3` di `project.yaml` ha un risultato valido (file 00, 5.6), scritto da `run-checks.py run --level 3 --wave W` (file 05) **dopo** l'ultimo `complete` dei task. Con `checks.level3` vuoto la wave non passa;
- dopo l'ultimo `complete` dei task sono stati eseguiti `DependencyManager`, `SecuritySAST` e `TestingRegression` su `<W>-post-code` e `RefactoringSynthesizer` su `<W>-review`, oppure c'è un ruling di salto per la fase `sviluppo` (4.6).

### 3.11 `release-gate`

| Comando | Argomenti | Codici |
|---|---|---|
| `release-checklist.py check` | `--env E --version V --artifact A [--artifact B] [--approval APR]` | `SBOM_MISSING`, `SBOM_SCAN_MISSING`, `SBOM_SCAN_FAILED`, `SIGNATURE_INVALID`, `SMOKE_FAILED`, `ROLLBACK_PLAN_MISSING`, `ROLLBACK_NOT_TESTED`, `MIGRATION_APPROVAL_MISSING`, `VERSION_NOT_DEPLOYED`, `RELEASE_OPEN`, `PROD_APPROVAL_MISSING` |
| `release-record.py start` | gli stessi | gli stessi: ripete la checklist sotto lock e registra solo se non manca nulla |
| `release-record.py finish` | `--result ok/failed/rolled-back [--env E]` | `RELEASE_NOT_OPEN` |

- **`start` è l'unico cancello**; `check` è l'anteprima. Nessuno script rilascia: lo fa la pipeline o il comando del progetto.
- **Identità.** Un artefatto è il suo sha256. Gli esiti valgono per la versione e per quei byte; ricostruirlo li annulla, sì compreso.
- **Approvazione.** La riga `deploy production: <versione> [<ambiente>] sha256:<impronta>` (file 00, 3.10) serve anche nell'`approval` di fase. Un sì vale un solo avvio, nel flusso in cui è stato dato.
- **Ritorno indietro**: è già nel piano approvato e non vuole un altro sì. `finish --result rolled-back` vale anche dopo un rilascio chiuso `ok`, una volta, per l'ultimo dell'ambiente; rimettere quella versione vuole un sì nuovo. La prova in staging vale solo per gli stessi artefatti. Per il primo rilascio in assoluto la versione precedente è `nessuna`.
- **Rilascio aperto**: `flow-profile.py --record` non inizia un altro flusso finché c'è un avvio senza `finish`, salvo `--restart`.
- **Nessuna eccezione**: con un `fail` o un `not_run` il gate resta chiuso, anche in staging. L'utente può rilasciare fuori dal gate, sotto la propria responsabilità.
- **Flusso**: senza un flusso registrato la produzione è rifiutata.
- **Limite dichiarato**: esiti e registro sono file del progetto senza firma, e lo script non vede che cosa pubblica la pipeline.

### 3.12 `porting-plan`

Script `module-order.py`:
| Comando | Argomenti | Uscita | Codici |
|---|---|---|---|
| (unico) | `--path <cartella-sorgente>`; usa l'indice del codice di `repo-index.py` | `levels`: lista di gruppi di moduli in ordine topologico (i cicli diventano un unico gruppo); `unread`: i file da ordinare a mano | `IMPORT_CYCLE`, `DEPENDENCY_OUTSIDE` (avvisi), `INDEX_STALE`, `PARSER_MISSING`, `IMPORTS_NOT_CHECKED` (`not_run`) |

### 3.13 `budget-control`

Script `budget.py`:
| Comando | Argomenti | Uscita | Codici |
|---|---|---|---|
| `add` | `--agent A --task T --tokens N [--model M]` | consumo registrato in `stato/budget.json` e `tight` ricalcolato | `UNKNOWN_AGENT` |
| `estimate` | `--flow F` | stima per fase dai profili e dalle medie storiche | `NO_HISTORY` (stima di default dichiarata) |
| `report` | `[--phase F] [--wave W]` | consumo per agente, modello, fase | — |
| `check` | — | `tight: true/false`, percentuale consumata | `BUDGET_WARNING` (≥ 80%, avviso), `BUDGET_EXCEEDED` (`fail`) |

- `add` lo esegue l'`EngineeringManager` dopo ogni `scheduler.py done`, con i token restituiti dallo strumento `Agent`; senza `--model` vale il modello della voce dello scheduler. Se i token non sono disponibili non si stimano: il riepilogo di fase dichiara il consuntivo incompleto.
- `report` e `check` contano solo l'esecuzione corrente (dalla registrazione del flusso); `estimate` usa le medie di tutto lo storico e, per gli agenti senza storico, un valore fisso per modello.

---

## 4. Regole operative comuni

### 4.1 Stati restituiti dagli agenti e risposta del manager

| Stato | Risposta |
|---|---|
| `DONE` | prosegue (revisione del task o passo successivo) |
| `DONE_WITH_CONCERNS` | legge i dubbi; se toccano correttezza o ambito li risolve prima della revisione; se sono osservazioni, li annota e prosegue |
| `NEEDS_CONTEXT` | con un blocco di domande per l'utente: le pone in un solo messaggio e rilancia lo stesso agente con le risposte; con una fetta mancante: la fa preparare a `ContextKnowledge` e rilancia lo stesso task con lo stesso modello |
| `BLOCKED` | sezione 4.2 |

### 4.2 Gestione di `BLOCKED`

In ordine:
1. **manca contesto** → si fornisce e si rilancia con lo stesso modello;
2. **serve più ragionamento** → si rilancia con `--hint +1` motivato (sale di un livello entro la gamma);
3. **task troppo grande** → il `WavePlanner` lo divide (aggiornamento della wave e nuova validazione);
4. **piano sbagliato** → ruling sulla correzione e rilancio con il ruling nel brief.

Mai rilanciare lo stesso agente con lo stesso modello e nessun cambiamento.

Caso a parte: `BLOCKED` per `ALREADY_CLAIMED` (file prenotato da un altro task). L'agente torna in coda con `--depends-on <task del titolare>` e riparte quando il titolare ha finito.

### 4.3 Ciclo di correzione di un task

- Il rilievo bloccante, usato da `phase-gate.py` e `wave-gate.py`, è definito nel file 00, sezione 3.9.
- Si entra con: conformità ❌, un rilievo critico o importante, o una lacuna confermata.
- I minori vanno nel registro come `deferred` e non entrano nel ciclo.
- Un giro = una correzione + una revisione mirata solo sul diff della correzione.
- Giri 1-3: si riprende lo stesso implementatore con i rilievi alla lettera.
- Giri 4-5 (da `fix_loop.escalate_from_round`): agente nuovo con modello di un livello superiore, con il report dei tentativi precedenti.
- Oltre il limite (`fix_loop.max_rounds`): il responsabile valuta ogni rilievo aperto e lo **parcheggia con ruling** (revisore in errore, oppure problema reale senza effetti a valle) oppure, se è un problema reale su cui si basano task successivi, decide la correzione minima e la porta nel task seguente. Ogni valutazione è una voce nel registro.

### 4.4 Cose che un manager non deve mai fare

| Tentazione | Perché no |
|---|---|
| "Correggo io, è più veloce" | Salta la revisione e consuma contesto di coordinamento |
| "Un giro in più e converge" | Oltre il limite il problema è strutturale: si valuta e si decide |
| "Questo rilievo è sicuramente sbagliato, lo scarto" | Si valuta solo al limite e sempre con ruling registrato |
| "Avvio tutti i revisori, così non ne manca nessuno" | La tabella dei revisori esiste per non sprecare posti e token |
| "L'utente approverebbe di sicuro" | Le approvazioni obbligatorie non si deducono |

### 4.5 Messaggi tra agenti e bacheca

Non esiste un comando per scrivere una voce qualsiasi in bacheca. Le sole voci sono `claim` e `release`, scritte da `claims.py` (file 05) quando un agente prenota o rilascia file; `memory.py board-read` le legge.

Annunci, domande a colleghi, cambi di contratto e delta del contesto si scrivono nel `summary` con la dicitura "tramite il manager". Dopo ogni agente l'`EngineeringManager` legge il `summary` e copia il messaggio nei prompt degli agenti interessati.

### 4.6 Agenti non installati e passi saltati

Un passo il cui agente non è nel nucleo si salta così:
1. l'`EngineeringManager` lo dichiara all'utente in una riga;
2. registra un ruling attivo con `subject: salto:<fase>:<Agente>` (nome come nel catalogo) e il costo se la scelta è sbagliata.

`phase-gate.py` e `wave-gate.py` considerano chiuso un passo saltato solo con quel ruling. Un flusso non presente nel nucleo si dichiara e non si avvia.

### 4.7 Agenti senza `Write` o senza `Bash`

- **Senza `Write`** (`EngineeringManager`, `ModelBudgetMeta`, `TeamEvaluator`, `BestPracticeIdiomatic`, `SecuritySAST`, `TestingRegression`): restituiscono il contratto di stato solo nel messaggio finale, senza salvarlo né validarlo con `status-report`. `report_path` indica un file prodotto dai loro script; se non esiste resta vuoto e il `summary` ne dice il motivo.
- **Senza `Bash`** (`DevilsAdvocate`): riporta nel `summary` le decisioni da registrare; le registra l'`EngineeringManager` con `memory.py decision-add --file -`.

---

## 5. Supervisione: `OversightMonitor` (revisione 3) [decisione dell'utente]

Lo avvia il manager alla chiusura di ogni fase e di ogni wave, prima del gate: gli script non possono avviare agenti, quindi l'avvio automatico dallo scheduler non è possibile. `phase-gate.py` segnala `AUDIT_MISSING` se l'audit manca o è precedente all'ultimo lavoro della fase o della wave.

Ogni regola ha uno di questi esiti: `rispettata`, `violata`, `accettata` (l'utente ha già deciso su quel fatto preciso), `non_applicabile`, `non_valutata` (mancano i dati: l'audit è `not_run`, mai `pass`). Dati che oggi il team non registra e che limitano l'audit: l'esito dei gate, i tag passati a `route-reviewers.py`, le azioni in produzione diverse dal task `rilascio-produzione`, le decisioni prese solo in conversazione. La risposta dell'utente la registra il manager con `approval.py record`: nessuno script può provare che venga dall'utente.

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Supervisione / riporta **direttamente all'utente** (non all'`EngineeringManager`) |
| **Scopo** | Monitoraggio avanzato e indipendente di ciò che fanno `EngineeringManager` e i responsabili. |
| **Quando si attiva** | Chiusura di ogni fase e di ogni wave; eventi critici: avvio di un'azione in produzione, budget oltre l'80%, `BLOCKED` ripetuto sullo stesso task, cicli di correzione oltre il 3° giro; comando `status` (riepilogo dell'audit). Lo avvia l'`EngineeringManager`; se lo salta, `phase-gate.py` lo segnala (`AUDIT_MISSING`). |
| **Input** | `stato/scheduler.json`, registri delle wave, voci `MSEL`, approvazioni `APR`, ruling `RUL`, rilievi, budget, configurazioni (`profiles.yaml`, `routing.yaml`, `models.yaml`, `parametri.yaml`). |
| **Output** | `stato/supervisione/audit-<fase o wave>.md`; avvisi all'utente; eventuale **fermo del flusso** (`stato/supervisione/halt.json`). |
| **Skill** | Precaricate: `team-protocol`, `oversight`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash` (solo script). `disallowedTools: Agent, Edit, Write`. |
| **Strumenti deterministici** | `oversight-audit.py`, `anomaly-check.py`, `flow-halt.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet` (minimo `sonnet`). |
| **Criteri di fine** | Audit scritto; avvisi consegnati; fermo impostato solo per violazioni critiche. |
| **Limiti** | Non corregge il lavoro dei manager e non prende decisioni al loro posto; non rimuove da solo un fermo (lo rimuove l'utente con il comando `resume`). |

**Regole controllate da `oversight-audit.py`** (codici):
| Regola | Codice | Gravità |
|---|---|---|
| più agenti attivi del limite o più sviluppatori del limite | `LIMIT_VIOLATED` | importante |
| fase chiusa senza gate superato | `GATE_SKIPPED` | critica |
| azione in produzione senza `APR` positiva | `PROD_WITHOUT_APPROVAL` | critica (fermo) |
| revisori diversi da quelli della tabella senza ruling | `ROUTING_DEVIATION` | importante |
| sicurezza o bug hunting avviati prima del completamento del codice della wave | `SEQUENCE_VIOLATION` | importante |
| responsabile rimasto attivo mentre i suoi agenti lavoravano | `LEAD_STAYED_ACTIVE` | minore |
| modello fuori dalla gamma dell'agente o sotto i pavimenti di sicurezza | `MODEL_OUT_OF_RANGE` | importante |
| fermo sparito senza `flow-halt.py clear` | `HALT_REMOVED` | importante |
| esecuzione abbandonata con `--restart` lasciando lavori o decisioni aperti | `FLOW_RESTARTED` | importante |
| decisione su un conflitto senza `RUL` registrato | `UNRECORDED_RULING` | importante |
| budget oltre il limite senza approvazione | `BUDGET_EXCEEDED` | importante |

**Anomalie rilevate da `anomaly-check.py`**: `FIX_LOOP_NOT_CONVERGING` (≥ 3 giri sullo stesso task), `REPEATED_BLOCKED` (≥ 2 `BLOCKED` sullo stesso task), `STALE_AGENT` (riuso di `progress.py now`), `HIGH_REWORK` (file modificati da più task della stessa wave oltre la soglia).

**Fermo del flusso**: `flow-halt.py set --reason R --code C` scrive `halt.json`; `scheduler.py next` restituisce un elenco vuoto con codice `FLOW_HALTED`, `start` si rifiuta e `phase-gate.py` dà `OPEN_BLOCKER` finché il fermo è presente; `flow-halt.py clear` viene eseguito solo dal comando `resume` dopo la decisione dell'utente.

```yaml
---
name: oversight-monitor
description: Independent supervision layer of the Agentic Virtual Team - audits what the Engineering Manager and leads do (limits, gates, approvals, reviewer routing, sequencing, model ranges, rulings, budget), detects anomalies, reports directly to the user and halts the flow on critical violations.
tools: Read, Grep, Glob, Bash
disallowedTools: Agent, Edit, Write
model: sonnet
skills:
  - team-protocol
  - oversight
---
```
