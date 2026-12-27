# Agentic Virtual Team — 05. Gruppo Sviluppo

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Riferimenti:** documento principale (sezioni 4.5, 7.1 Fasi 3-4, 9.5, 10.2, 13, 14.2, 17.4, 17.10) · formati e configurazione (`00-formati-e-configurazione.md`, wave in 5, stato in 6)
**Plugin:** `agentic-virtual-team` (nucleo)

Agenti di questo file: `WavePlanner`, `BackendEngineer`, `FrontendEngineer`, `MobileEngineer`, `DataEngineer`, `IntegrationEngineer`, `SecurityEngineer`, `CloudPlatformEngineer`, `DependencyManager`, `DevEnvironment`. Coordinati da `DevelopmentLead` (file 01).

Skill comuni descritte qui: `dev-tracking`, `coordination-board`, `deterministic-checks`, `tdd-cycle`, `overengineering-guardrails` (usate da tutti gli agenti che scrivono codice, anche in altri gruppi).

Quali agenti sono già costruiti lo dice il documento principale (15.4). Gli script delle skill degli agenti non costruiti sono progetto: non esistono ancora. Uscita, stati e codici degli script seguono 00 §7; le tabelle qui sotto riportano i codici propri di ogni script, quelli comuni (ingressi, argomenti, configurazione) sono in 00 §7.4.

---

## 1. Principi del gruppo

1. **Leggere prima di scrivere.** Ogni agente legge sempre indice delle wave, file della wave, brief del task, contratti e ADR citati, registro della wave [decisione dell'utente].
2. **Tracciare tutto.** Su cosa si sta lavorando, ogni passo completato, ogni scostamento dal piano con motivo [decisione dell'utente].
3. **Prima il test.** Test che fallisce → implementazione minima → test che passa → commit.
4. **Un file, un autore.** Prenotazione con lock prima di toccare un file; mai modificare file prenotati da altri.
5. **Il risultato deterministico prevale.** Se un test o un controllo fallisce, il task non è finito, qualunque cosa pensi l'agente.
6. **Semplice prima.** Le regole anti-over-engineering valgono per ogni riga scritta.

---

## 2. Schema comune degli agenti che scrivono codice

Valido per `BackendEngineer`, `FrontendEngineer`, `MobileEngineer`, `DataEngineer`, `IntegrationEngineer`, `SecurityEngineer`, `CloudPlatformEngineer` (parte di codice), `DependencyManager`, e per gli agenti di codice di altri gruppi (porting, pipeline, specialisti).

**Workflow comune di un task**
1. `progress.py start` (dichiara task, agente, modello, file e commit di partenza).
2. **Lettura obbligatoria** (`dev-tracking`): `docs/waves/00-indice.md`, file della wave, brief del task (`task-brief.py`), contratti e ADR citati nel blocco Interfacce, registro della wave; poi `team-protocol` (fetta di contesto, lezioni, bacheca).
3. `claims.py claim --files <file del task> --task T --agent A`. Se dà `ALREADY_CLAIMED` l'agente non attende: indica il titolare nel `summary`, "tramite il manager", e chiude con `BLOCKED`. La sessione principale mette in sequenza i task.
4. Ciclo `tdd-cycle` per ogni comportamento del task; dopo ogni modifica gira il livello 1 (hook); a fine comportamento il livello 2; `progress.py step-done` a ogni passo del piano.
5. Prima di concludere: `plan-drift.py` (file toccati rispetto a quelli dichiarati); ogni scostamento va nel report con motivo.
6. Commit con messaggio in formato Conventional Commits che cita il task (`feat(ordini): esportazione CSV [W03-T02]`).
7. Report (`report-check.py`), `progress.py finish`, `claims.py release`, contratto di stato.

Chi si ferma prima della fine dopo `progress.py start` (`BLOCKED`, `NEEDS_CONTEXT`) esegue comunque `progress.py finish` con lo stato che restituisce: un task lasciato aperto compare come `STALE_WORK`. Annunci, domande ai colleghi e segnalazioni passano dal `summary` "tramite il manager", che li porta in bacheca; l'agente scrive in bacheca solo attraverso `claims.py`. Un controllo `not_run` o `error` si dichiara nel report e non vale mai come superato.

**Strumenti comuni**: `Read`, `Grep`, `Glob`, `Bash`, `Write`, `Edit`, `Skill` (per caricare le skill su richiesta, come `tdd-cycle`, `deterministic-checks` e `overengineering-guardrails`). `disallowedTools: Agent` (gli implementatori non avviano altri agenti, nemmeno revisori: la revisione arriva dal responsabile).

**Casi limite comuni**
| Caso | Comportamento |
|---|---|
| Il brief non basta per decidere | `NEEDS_CONTEXT` con la domanda precisa, senza indovinare. |
| Il contratto non permette di fare ciò che il task chiede | `BLOCKED` con la spiegazione; nessuna modifica del contratto da parte dell'implementatore. |
| Serve un file non previsto | Lo prenota, lo dichiara come scostamento nel report con il motivo. |
| Serve una nuova dipendenza | La annuncia "tramite il manager" prima di usarla e la scrive nel report; manifest e lockfile li aggiorna `DependencyManager`, secondo la politica del progetto. |
| Un test esistente di un'altra area fallisce | Non lo modifica: lo segnala "tramite il manager" e nel report. |

---

## 3. Schede degli agenti

### 3.1 `WavePlanner`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Sviluppo / `DevelopmentLead` |
| **Scopo** | Trasformare l'architettura approvata in N file di wave, con task della giusta misura, interfacce esatte e controlli di uscita. |
| **Quando si attiva** | Fase `piano`; quando un task si rivela troppo grande; quando un ruling cambia il piano. |
| **Input** | Requisiti approvati, architettura, ADR, contratti, dominio, modello delle minacce, lezioni di pianificazione. |
| **Output** | `docs/waves/00-indice.md` e `wave-NN-<nome>.md` (formati 5.1-5.2 del file 00). |
| **Skill** | Precaricate: `team-protocol`, `wave-planning`, `overengineering-guardrails`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `docs/waves/`). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `wave-validate.py`, `wave-graph.py`, `wave-size.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `design`; `implement_from_plan` per dividere un singolo task (può scendere a `sonnet`). |
| **Criteri di fine** | `wave-validate.py` `pass`; ogni requisito coperto; percorso critico calcolato. |
| **Limiti** | Non assegna modelli (solo tipi di compito); non scrive il corpo delle funzioni se firme e test lo determinano già; non mette due task sugli stessi file nella stessa wave. |

**Workflow**
1. Controllo di ambito: sottosistemi indipendenti → piani separati.
2. Mappa dei file con responsabilità unica per file.
3. Task: ognuno con proprio ciclo di test e risultato verificabile; impostazione e documentazione dentro il task che le richiede.
4. Dipendenze tra task → wave (massimo `wave.max_tasks` task di sviluppo per wave, file disgiunti).
5. Prima wave: struttura, contratti nel codice, modello dati, pipeline minima; ultima: integrazione e preparazione al rilascio.
6. Per ogni task: file, blocco Interfacce (usa/produce con firme esatte), requisiti, passi TDD, agente suggerito, tipo di compito, complessità stimata.
7. Vincoli globali copiati alla lettera; Focus di revisione (fino a 5 casi che i test rischiano di non coprire, ognuno con il test aggiunto al task che possiede il codice).
8. Autoverifica: copertura dei requisiti, coerenza di nomi e tipi tra wave, proporzione (piano non più lungo del codice).
9. `wave-validate.py`; correzioni finché passa.

**Frontmatter**
```yaml
---
name: wave-planner
description: Turns the approved Agentic Virtual Team architecture into wave files - right-sized tasks with exact interfaces, TDD steps, global constraints, review focus and exit gates, with disjoint files inside each wave. Adapted from superpowers writing-plans.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - wave-planning
  - overengineering-guardrails
---
```

---

### 3.2 `BackendEngineer`, `FrontendEngineer`, `MobileEngineer`, `DataEngineer`

Schede sintetiche: tutto ciò che non è indicato segue lo schema comune (sezione 2).

| Voce | `BackendEngineer` | `FrontendEngineer` | `MobileEngineer` | `DataEngineer` |
|---|---|---|---|---|
| **Scopo** | servizi, logica di business, accesso ai dati | interfacce web e componenti | app iOS, Android, multipiattaforma | pipeline di dati, migrazioni di schema, qualità dei dati |
| **Skill di ruolo** | `backend-engineering` | `frontend-engineering` | `mobile-engineering` | `data-engineering` |
| **Deterministico specifico** | `run-checks.py` (livelli 1-2) | `run-checks.py`, `bundle-size.py` | `run-checks.py`, build per piattaforma | `migration-dryrun.py`, `migration-safety.py` |
| **MCP su richiesta** | documentazione librerie, database di test | Chrome DevTools, Playwright, Figma, documentazione librerie | documentazione librerie | database di test |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet` | `haiku`–`opus`, predefinito `sonnet` | `haiku`–`opus`, predefinito `sonnet` | `haiku`–`opus`, predefinito `sonnet` |
| **Limiti specifici** | nessuna logica di business nei controller; errori di dominio mai nascosti | nessun colore o spaziatura fuori dal design system; accessibilità di base sempre | permessi richiesti solo quando servono; dati offline cifrati se sensibili | migrazioni sempre reversibili o con piano di recupero; mai distruttive senza approvazione |

**Frontmatter** (esempio per `BackendEngineer`; gli altri cambiano nome, descrizione e skill di ruolo)
```yaml
---
name: backend-engineer
description: Implements Agentic Virtual Team backend tasks from a wave brief - services, business logic and data access - test first, with file claims, progress tracking and a task report. Never starts other agents.
tools: Read, Grep, Glob, Bash, Write, Edit, Skill
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - dev-tracking
  - coordination-board
  - backend-engineering
  - induction-method
---
```

---

### 3.3 `IntegrationEngineer`

| Voce | Contenuto |
|---|---|
| **Scopo** | Costruire le integrazioni tra moduli (wave di integrazione) e con sistemi esterni: API di terzi, code di messaggi, webhook, gestionali, pagamenti, identità. |
| **Quando si attiva** | Task di integrazione delle wave; ultima wave (integrazione dei moduli). |
| **Skill** | `team-protocol`, `dev-tracking`, `coordination-board`, `integration-engineering`. |
| **Deterministico** | `contract-test.py`, `message-schema.py`, `resilience-lint.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`; `opus` per integrazioni con pagamenti o identità (tag di rischio). |
| **Criteri di fine** | Test di contratto verdi; test contro sandbox o simulatore del fornitore; nessuna chiamata esterna senza timeout e gestione degli errori (`resilience-lint.py`). |
| **Limiti** | Mai credenziali reali nei test; mai chiamate a sistemi di produzione dei fornitori durante lo sviluppo. |

**Regole di integrazione di default**: timeout esplicito su ogni chiamata; ritentativi solo per errori temporanei, con attesa crescente e casuale e numero massimo; interruttore automatico per dipendenze instabili; chiavi di idempotenza per operazioni che creano o pagano; verifica della firma dei webhook; registrazione degli errori senza dati sensibili.

---

### 3.4 `SecurityEngineer`

| Voce | Contenuto |
|---|---|
| **Scopo** | Costruire le funzioni di sicurezza: autenticazione, autorizzazione, sessioni, cifratura, gestione dei segreti, configurazioni sicure. |
| **Quando si attiva** | Task di autenticazione, autorizzazione, segreti o crittografia, o che implementano contromisure del modello delle minacce. |
| **Skill** | `team-protocol`, `dev-tracking`, `coordination-board`, `security-engineering`. |
| **Deterministico** | `authz-matrix.py`, `security-headers.py`, adattatore gitleaks, SAST sul proprio codice. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus` (minimo `sonnet`). |
| **Criteri di fine** | Test dei casi d'uso **e** dei casi di abuso (accesso negato, token scaduto o manomesso, permessi errati, ripetizione delle richieste); matrice ruoli × risorse coperta da test. |
| **Limiti** | Mai crittografia scritta da sé: solo librerie consolidate; mai segreti nel codice o nei log; mai disattivare un controllo di sicurezza per far passare un test. |

---

### 3.5 `CloudPlatformEngineer`

| Voce | Contenuto |
|---|---|
| **Scopo** | Specialista dei provider cloud (AWS, GCP, Azure): servizi gestiti, IAM, rete, ambienti, codice per SDK e serverless. |
| **Quando si attiva** | Fase `architettura` (consulenza, se `stack.cloud != none`); task di codice cloud nelle wave; supporto a `InfrastructureProvisioning`. |
| **Skill** | Precaricate: `team-protocol`, `cloud-platform`. Per i task di codice: anche `dev-tracking`, `coordination-board`. Su richiesta: `technology-advisory`, `mcp-usage`. |
| **Deterministico** | `iam-lint.py`, `service-map.py`, adattatore infracost; emulatori locali dove esistono. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`; `design` in Fase 2 (sale a `opus`). |
| **Criteri di fine** | Fase 2: scelte documentate con alternative e costi. Wave: test con emulatori o ambiente di sviluppo; `iam-lint.py` `pass`. |
| **Limiti** | Mai credenziali con permessi ampi; mai risorse create direttamente nel cloud fuori dall'IaC; sola lettura sugli account dell'utente salvo ambiente di sviluppo dedicato. |

**Frontmatter**
```yaml
---
name: cloud-platform-engineer
description: AWS, GCP and Azure specialist for the Agentic Virtual Team - chooses managed services, designs least-privilege IAM, networking and environments during architecture, and writes SDK and serverless code in waves. Infrastructure itself is written as code by InfrastructureProvisioning.
tools: Read, Grep, Glob, Bash, Write, Edit, Skill
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - cloud-platform
  - induction-method
---
```

---

### 3.6 `DependencyManager`

| Voce | Contenuto |
|---|---|
| **Scopo** | Aggiornare sempre i lockfile e verificare le dipendenze del codice: allineamento manifest/lockfile, dipendenze mancanti, inutilizzate, duplicate o in conflitto, aggiornamenti secondo la politica, installazione riproducibile. |
| **Quando si attiva** | A fine di ogni wave (prima di sicurezza e bug hunting); quando un agente annuncia una nuova dipendenza; quando `routing.yaml` rileva manifest e lockfile non allineati; periodicamente. |
| **Skill** | `team-protocol`, `dev-tracking`, `coordination-board`, `dependency-management`. |
| **Deterministico** | `deps-check.py`, `lock-verify.py`, `deps-update.py`, `advisories.py`, `license-check.py`, test del progetto. |
| **Modelli** | `haiku`–`sonnet`, predefinito `haiku`; `sonnet` per aggiornamenti major (lettura delle note di rilascio). |
| **Criteri di fine** | `deps-check.py` e `lock-verify.py` `pass`; test verdi dopo gli aggiornamenti; manifest e lockfile nello stesso commit. |
| **Limiti** | Nessun aggiornamento major senza approvazione se cambia API usate dal progetto; nessuna dipendenza nuova con vulnerabilità note o licenza incompatibile; i conflitti di merge sui lockfile si risolvono rigenerandoli, mai a mano. |

**Politica degli aggiornamenti di default**
| Tipo | Azione |
|---|---|
| patch | automatico se i test passano |
| minor | a gruppi per ecosistema, automatico se i test passano |
| major | uno alla volta, con riassunto delle note di rilascio e delle modifiche incompatibili; approvazione se tocca API usate |
| sicurezza | priorità massima; anche major, con approvazione se incompatibile |

---

### 3.7 `DevEnvironment`

| Voce | Contenuto |
|---|---|
| **Scopo** | Ambiente di sviluppo riproducibile: devcontainer, versioni fissate, strumenti deterministici, librerie degli script, server MCP. |
| **Quando si attiva** | Prima wave; cambio di stack; `env-doctor.py` che segnala strumenti mancanti. |
| **Skill** | `team-protocol`, `dev-environment`. |
| **Deterministico** | `env-doctor.py`, `devcontainer-build.py`, `mcp-health.py`. |
| **Modelli** | `haiku`–`sonnet`, predefinito `haiku`. |
| **Criteri di fine** | `env-doctor.py` `pass` per tutti gli strumenti richiesti da `project.yaml`; avvio di prova riuscito. |
| **Limiti** | Non installa nulla fuori dal container o dall'ambiente del progetto senza approvazione; non configura credenziali (le fornisce l'utente). |

---

## 4. Skill comuni di sviluppo

### 4.1 `dev-tracking` (precaricata da chi scrive codice)

```yaml
---
name: dev-tracking
description: Mandatory reading and tracking for every Agentic Virtual Team agent that writes code - read the wave index, wave file, task brief, cited contracts and ADRs and the wave ledger before starting; declare what you are working on; log each step; report every deviation from the plan.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni: elenco di lettura obbligatoria (in ordine); dichiarazione di inizio; un evento per passo; scostamenti dichiarati; report finale; "uno scostamento non dichiarato è un difetto".

Script:
| Script | Comando | Codici |
|---|---|---|
| `progress.py` | `start --task T --agent A --model M --files F... [--selection MSEL-n] [--base SHA]` · `step-done --task T --step N --note S` · `finish --task T --status S [--commits A..B] [--tests N/M]` · `now` | `TASK_NOT_STARTED`, `STALE_WORK` (avviso in `now`, oltre `progress.stale_after_minutes`) |
| `plan-drift.py` | `--task T --base SHA --head SHA` | `UNDECLARED_FILE`, `DECLARED_NOT_TOUCHED` (avviso), `TASK_NOT_FOUND`, `TOOL_NOT_INSTALLED` (`not_run`, senza git), `GIT_FAILED` |
| `report-check.py` | `<report.md>` | `SECTION_MISSING`, `SECTION_ORDER`, `STATUS_INVALID`, `DRIFT_NOT_EXPLAINED`, `DRIFT_NOT_CHECKED` (avviso), `DRIFT_CHECK_FAILED` (`error`), `REPORT_NOT_FOUND` |

Regole degli scostamenti (`plan-drift.py`):
- Confronta i file cambiati tra `--base` e `--head` con quelli che il task dichiara nel file di wave (crea, modifica, test). Un percorso dichiarato che finisce con `/` vale per tutta la cartella; un file rinominato conta come uno tolto e uno aggiunto.
- I file sotto `.team-memory/` e `docs/waves/` non sono scostamenti.
- `--base` e `--head` sono hash o nomi semplici di riferimenti git, mai un intervallo: altrimenti `ARGS_INVALID`.

Regole del report (`report-check.py`; formato in 00 §5.4):
- Le sei sezioni sono titoli `##`, nell'ordine previsto; `Stato` contiene uno solo degli stati ammessi.
- Se il registro della wave ha per il task il commit di partenza e quelli finali, lo script ricalcola gli scostamenti: ogni file non dichiarato il cui percorso non compare in `Scostamenti dal piano` dà `DRIFT_NOT_EXPLAINED`.
- Se i dati mancano (nome del file diverso da `<ID-task>.report.md`, commit non registrati, git assente) dà `DRIFT_NOT_CHECKED`: il resto si controlla, ma gli scostamenti non risultano verificati. Per questo `--base` e `--commits` si indicano sempre.
- Lo script omonimo della skill `project-reporting` controlla un altro tipo di report (file 02).

### 4.2 `coordination-board` (precaricata da chi lavora in parallelo)

Sezioni: prenotare e rilasciare; annunciare decisioni che toccano altri; domande a un collega; punti di sincronizzazione (dopo ogni passo che produce un'interfaccia e prima della consegna); disaccordo → responsabile; sobrietà.

Script `claims.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `claim` | `--files F1 F2 --task T --agent A` (tutti o nessuno; ripeterlo per lo stesso task non è un errore) | `ALREADY_CLAIMED` (con titolare), `PATH_OUTSIDE_ROOT` |
| `release` | `--task T --agent A [--files F1 F2]` (senza `--files`: tutte le prenotazioni del task) | `NOT_OWNER` (solo con `--files`) |
| `who-owns` | `--file F` | — |
| `sync-check` | `--agent A --context-version N` | `CONTEXT_CHANGED`, `NEW_BOARD_ITEMS` (avvisi) |

### 4.3 `deterministic-checks`

Sezioni: livelli 1-4 (sezione 13.2 del documento principale); solo file cambiati; strumenti mancanti; come leggere il JSON; hook di livello 1.

Script `run-checks.py`:
| Comando | Argomenti | Uscita | Codici |
|---|---|---|---|
| `run` | `--level 1 --files F...` · `--level 2 --files F...` · `--level 3 [--wave W] [--files F...]` · `--level 4 --target <ambiente>` | un unico JSON con l'esito di ogni strumento (`pass`/`fail`/`error`/`not_run`) | `CHECK_FAILED`, `TOOL_NOT_INSTALLED` (`not_run`), `TOOL_TIMEOUT`, `TOOL_ERROR`, `TOOL_UNKNOWN`, `NO_CHECKS_CONFIGURED`, `FILE_SKIPPED` (avviso), `ARGS_INVALID`, `CONFIG_INVALID` |

Regole comuni a tutti i livelli:
- Gli strumenti sono quelli di `checks` in `project.yaml` (00 §9): nomi noti o comandi propri `{name, command}`.
- L'esito complessivo è il peggiore, in quest'ordine: `fail`, `error`, `not_run`, `pass`. Uno strumento mancante non è mai un `pass`.
- Il tempo massimo è uno solo per tutta la chiamata: 25 secondi al livello 1, 300 al livello 2, 1800 ai livelli 3 e 4. La variabile `AVT_CHECK_TIMEOUT_S` lo cambia.
- Gli strumenti girano uno dopo l'altro, senza shell e senza cache (13.2 del documento principale), di norma nella radice del progetto; `zap-baseline`, `semgrep` e `gitleaks` in una cartella temporanea, il livello 1 nella cartella corrente.
- Il livello 1 lavora in sola verifica: formatter e linter non riscrivono mai il file.

I livelli 2-4, i risultati per il gate della wave e la guardia sugli ambienti sono in 06 §6.

Hook di livello 1 (in `hooks/hooks.json` del plugin):
```json
{
  "hooks": {
    "PostToolUse": [{
      "matcher": "Write|Edit",
      "hooks": [{
        "type": "command",
        "command": "python",
        "args": ["${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py", "run", "--level", "1", "--from-hook"],
        "timeout": 30
      }]
    }]
  }
}
```
Con `--from-hook` lo script legge dall'input del hook il file appena modificato e controlla solo quello:
- lavora solo nei progetti con `.team-memory/config/project.yaml`; altrove non fa nulla;
- se un controllo fallisce risponde `block` con le righe dello strumento, e l'agente corregge prima di proseguire;
- se uno strumento va in errore o oltre il tempo aggiunge un avviso al contesto;
- gli strumenti mancanti sono silenziosi: li dichiarano il livello 2 e il gate della wave;
- esce sempre con 0 e non scrive file.

Il hook esegue gli strumenti configurati nel progetto: il team si abilita solo in repository di cui ci si fida.

### 4.4 `tdd-cycle`

Sezioni (ripresa da superpowers `test-driven-development`): scrivere il test che fallisce con i valori esatti del brief; eseguirlo e vederlo fallire per il motivo giusto; implementazione minima; eseguirlo e vederlo passare; rifattorizzare con i test verdi; commit. Errori tipici: test che passano subito (non provano nulla), test che verificano l'implementazione invece del comportamento, mock di ciò che si sta testando. Script: `run-checks.py run --level 2 --files ...`.

### 4.5 `overengineering-guardrails`

Sezioni: le 4 regole del §3.2 della spec; esempi giusti e sbagliati (riferimento: caso di studio Two-Sum della spec); quando un pattern è giustificato.

Script `guardrail-check.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `check` | `--diff F [--expected-n N]` | `TOO_MANY_ABSTRACTIONS`, `LOW_GAIN_HIGH_COST`, `CUSTOM_STRUCTURE_STDLIB_AVAILABLE` (avviso), `DIFF_NOT_FOUND`, `PARAMETER_INVALID` |

`--diff` è un diff unificato o un pacchetto di revisione; si guardano solo le righe aggiunte.
- **Nuova astrazione**: una classe il cui nome finisce in `Base`, `Abstract`, `Interface`, `Factory`, `Strategy`, `Provider`, `Manager` o `Adapter`, oppure che eredita da `ABC` o `Protocol`; ogni `interface`; ogni `abstract class`. Oltre `guardrails.max_new_abstractions` → `TOO_MANY_ABSTRACTIONS`.
- **Costo senza guadagno**: `LOW_GAIN_HIGH_COST` vale solo se l'agente dichiara la dimensione attesa dei dati con `--expected-n`, questa è sotto `guardrails.small_n_threshold`, il diff aggiunge una cache o una struttura dati propria e le righe aggiunte sono almeno il doppio di quelle tolte. Lo script non misura il guadagno: `guardrails.min_speedup_percent` è la soglia che l'agente deve dimostrare con una misura per giustificare la scelta.
- **Struttura propria**: una classe con il nome di una struttura già offerta dalla libreria standard (coda, pila, heap, cache LRU, contatore…) → `CUSTOM_STRUCTURE_STDLIB_AVAILABLE`.

---

## 5. Skill degli agenti del gruppo

### 5.1 `wave-planning`

Sezioni: le 9 fasi del workflow 3.1; modello dell'indice e del file di wave (`references/wave-template.md`, `index-template.md`); dimensione dei task; blocco Interfacce; Focus di revisione; autoverifica; proporzione.

Script:
| Script | Comando | Codici |
|---|---|---|
| `wave-validate.py` | `[--waves docs/waves] --requirements R` | `WAVES_NOT_FOUND`, `WAVE_INVALID`, `DEPENDENCY_CYCLE`, `DEPENDENCY_UNKNOWN`, `WAVE_FILE_OVERLAP`, `IFACE_NOT_PRODUCED`, `REQ_NOT_COVERED`, `TASK_WITHOUT_TEST`, `TASK_WITHOUT_EXIT`, `WAVE_TOO_LARGE`; avvisi `UNDEFINED_ID`, `WAVE_INDEX_MISMATCH` |
| `wave-graph.py` | `--waves docs/waves` | grafo Mermaid (`mermaid`) e percorso critico (`critical_path`); `DEPENDENCY_CYCLE`, `WAVE_INVALID`, `DEPENDENCY_UNKNOWN` (avviso) |
| `wave-size.py` | `--waves docs/waves` | `PLAN_TOO_LONG`, `CODE_NOT_AVAILABLE` (`not_run`), `FILE_SKIPPED` (avviso) |

Regole di `wave-validate.py`:
- `WAVE_INVALID`: file di wave non leggibile o non conforme al formato (00 §5.2), oppure ID di wave ripetuto. Le altre wave si controllano lo stesso.
- `WAVE_FILE_OVERLAP`: due task della stessa wave dichiarano lo stesso file.
- `IFACE_NOT_PRODUCED`: ogni voce di `Usa` indica tra parentesi il task che la produce; quel task esiste, sta in una wave da cui questa dipende (anche in modo indiretto) e la elenca in `Produce`. Un'interfaccia prodotta nella stessa wave non è ammessa.
- `REQ_NOT_COVERED`: un requisito `approvato`, funzionale o no, che nessun task cita.
- `TASK_WITHOUT_TEST`: task senza file di test. `TASK_WITHOUT_EXIT`: task senza passi `- [ ]`, o wave senza un `Controllo di uscita` compilato.
- `WAVE_TOO_LARGE`: più task di `wave.max_tasks`.

`wave-graph.py` non scrive file: il grafo e il percorso critico li copia `WavePlanner` nell'indice. Il percorso critico è la catena di dipendenze con più task; a parità vince quella con gli ID più bassi. Con una wave non valida o un ciclo non c'è grafo.

`wave-size.py` confronta le righe non vuote del piano con quelle dei file `crea` e `modifica` che esistono già (mai i test); oltre `wave.max_plan_to_code_ratio` dà `PLAN_TOO_LONG`. Prima dell'implementazione il codice non c'è e l'esito è `not_run` `CODE_NOT_AVAILABLE`: non è un successo, e il controllo si ripete dopo l'implementazione di ogni wave. In pianificazione la proporzione la giudica `WavePlanner`.

### 5.2 Skill di ruolo degli sviluppatori

Riferimenti per stack già presenti: `python.md` e `node.md` (backend), `react.md` (frontend). Per gli altri stack l'agente dichiara nel report che il riferimento manca e segue le convenzioni del progetto.

| Skill | Contenuto del `SKILL.md` | Riferimenti per stack | Script |
|---|---|---|---|
| `backend-engineering` | struttura a livelli (ingresso, servizio, accesso ai dati); errori di dominio e mappatura sugli errori delle API; log strutturati senza dati sensibili; configurazione da ambiente; transazioni | `python.md`, `node.md`, `java.md`, `dotnet.md`, `go.md`, `php.md` | `run-checks.py` |
| `frontend-engineering` | componenti piccoli; stato locale prima di quello globale; chiamate alle API centralizzate; gestione di caricamento ed errori; accessibilità di base (etichette, focus, contrasto); prestazioni del caricamento | `react.md`, `vue.md`, `angular.md`, `svelte.md` | `run-checks.py`, `bundle-size.py` (codici `BUNDLE_TOO_LARGE`) |
| `mobile-engineering` | ciclo di vita, offline e sincronizzazione, permessi, notifiche, archiviazione sicura, pubblicazione negli store | `ios.md`, `android.md`, `flutter.md`, `react-native.md` | `run-checks.py`, build per piattaforma |
| `data-engineering` | pipeline idempotenti; migrazioni reversibili in due passi per le modifiche incompatibili (espandi, poi contrai); qualità dei dati | `postgres.md`, `mysql.md`, `sqlserver.md`, `dbt.md`, `airflow.md` | `migration-dryrun.py` (`MIGRATION_FAILED`, `ROLLBACK_FAILED`), `migration-safety.py` (`DESTRUCTIVE_OPERATION`, `LOCKING_OPERATION`) |

`migration-safety.py F... [--dialect D]` legge i file SQL; ciò che non riconosce con certezza è un avviso o un errore, mai un esito pulito. `migration-dryrun.py --target A` esegue `checks.migrations.apply` e poi `rollback` sull'ambiente `A`, 900 s al massimo per comando; il rollback non parte se `apply` fallisce, e un ambiente che somiglia alla produzione è rifiutato. Codici in 00 §7.4.

`bundle-size.py --build D [--limit-kb N]` somma la dimensione compressa (gzip) dei file `.js`, `.mjs` e `.css` della cartella di build e la confronta con `--limit-kb` o, senza, con `frontend.bundle_max_kb`. Oltre il limite → `BUNDLE_TOO_LARGE`, con i file più pesanti. Cartella assente → `BUILD_NOT_FOUND`; nessun file da misurare → `NO_BUNDLE_FILES` (`not_run`). I collegamenti non si seguono (`FILE_SKIPPED`).

### 5.3 `integration-engineering`

Sezioni: regole di integrazione (3.3); adattatori per sistema esterno; test di contratto; sandbox e simulatori; gestione degli errori e dei ritentativi.

Script:
| Comando | Cosa fa | Codici |
|---|---|---|
| `contract-test.py --contract C` | esempi del contratto OpenAPI 3.0 o 3.1 contro i loro schemi | `CONTRACT_VIOLATION`, `SCHEMA_INVALID`, `SCHEMA_KEYWORD_UNSUPPORTED`, `EXAMPLE_NOT_CHECKED`, `NO_EXAMPLES` |
| `contract-test.py --contract C --provider-url U` | risposte `GET` del fornitore contro il contratto | `CONTRACT_VIOLATION`, `OPERATION_NOT_VERIFIED`, `NO_OPERATIONS`, `ENV_NOT_READY` |
| `message-schema.py --schema S --samples D` | ogni `.json` della cartella contro un JSON Schema | `MESSAGE_INVALID`, `SCHEMA_INVALID`, `SCHEMA_KEYWORD_UNSUPPORTED`, `NO_SAMPLES`; `WALK_TRUNCATED` (`not_run`: cartella letta solo in parte) |
| `resilience-lint.py --files ...` | regole Semgrep per Python, JavaScript e TypeScript | `NO_TIMEOUT`, `UNBOUNDED_RETRY`, `UNHANDLED_ERROR`, `TOOL_NOT_INSTALLED` |

`contract-test.py` legge contratti OpenAPI 3.0 e 3.1; con `--provider-url` fa solo richieste `GET` senza credenziali verso un ambiente di `dast_allowlist`. Dà `pass` solo se ogni operazione è stata verificata.

### 5.4 `security-engineering`

Sezioni: librerie standard per stack; password (Argon2id o bcrypt con parametri correnti); sessioni e token (scadenze brevi, rotazione, revoca, niente dati sensibili nel token); OAuth 2.0/OIDC (flusso con PKCE per client pubblici); segreti dal secret store; intestazioni di sicurezza; schemi dei test di abuso.

Script:
| Comando | Cosa fa | Codici |
|---|---|---|
| `authz-matrix.py --requirements R --tests C` | confronta la matrice con le dichiarazioni `authz:` dei test | `ROLE_RESOURCE_UNTESTED`, `AUTHZ_CONFLICT`, `AUTHZ_MATRIX_INVALID`, `REQUIREMENTS_NOT_FOUND`, `REQUIREMENTS_UNREADABLE`, `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `AUTHZ_UNDECLARED` (avviso se la cella è vuota o la coppia non c'è, `fail` se il testo non si riconosce); `AUTHZ_MARKER_INVALID`, `FILE_SKIPPED` (avviso; un file di test con errori di sintassi toglie il `pass`: `not_run`); `AUTHZ_MATRIX_MISSING` (avviso, `not_run`) |
| `security-headers.py --url U` | legge una pagina e giudica le intestazioni | `HEADER_MISSING`, `HEADER_WEAK` (`fail` o avviso secondo la gravità); `TARGET_NOT_ALLOWED`, `PRODUCTION_TARGET` (`fail`); `PAGE_NOT_CHECKED`, `ENV_NOT_READY` (avviso, `not_run`) |
| `gitleaks-adapter.py` | adattatore della skill `review-security-sast` (06 §3.4) | |

La matrice sta nel documento dei requisiti, sezione "Utenti e attori", con il titolo `### Matrice ruoli × risorse`; i valori sono `consentito`, `negato` e `solo propri`. Un test dichiara la coppia che prova con `authz: ruolo | risorsa | consentito` (o `negato`).

### 5.5 `cloud-platform`

Sezioni: tabella dei servizi equivalenti (calcolo, contenitori, serverless, archiviazione, database relazionali e non, code, eventi, identità, segreti, monitoraggio) per AWS, GCP, Azure; principi well-architected (affidabilità, sicurezza, costi, prestazioni, operatività); IAM a privilegio minimo; ambienti separati per account o progetto; etichette obbligatorie; emulatori locali.

Script:
| Comando | Cosa fa | Codici |
|---|---|---|
| `iam-lint.py --policies C --provider P` | cerca permessi troppo ampi in file JSON e YAML | `WILDCARD_ACTION`, `WILDCARD_RESOURCE`, `PUBLIC_ACCESS` (`fail`, avviso nei casi meno gravi), `POLICY_UNRECOGNIZED`, `PATH_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_TOO_LARGE` (`fail`); `PRIVILEGE_ESCALATION`, `POLICY_NOT_CHECKED` (avviso); `NO_FILES`, `POLICY_EMPTY`, `FILE_SKIPPED` (avviso, `not_run`) |
| `service-map.py --service S --from P --to P` | servizi equivalenti dalla tabella | `NO_EQUIVALENT` (avviso); `SERVICE_UNKNOWN` (avviso, `not_run`: cerca nella documentazione) |
| `infracost-adapter.py --path C` | stima mensile del costo | `COST_ESTIMATE` (dati); `FILE_SKIPPED` (avviso); `COST_INCOMPLETE`, `TOOL_NOT_INSTALLED`, `TOOL_NOT_CONFIGURED`, `NO_FILES` (avviso, `not_run`); `TOOL_ERROR`, `TOOL_TIMEOUT`, `CONFIG_INVALID` (`error`) |

### 5.6 `dependency-management`

Sezioni: politica degli aggiornamenti (tabella 3.6); allineamento manifest/lockfile; dipendenze nuove (motivo, licenza, vulnerabilità); installazione riproducibile; conflitti sui lockfile; riferimenti per ecosistema (`npm.md`, `pip-uv-poetry.md`, `maven-gradle.md`, `nuget.md`, `cargo.md`, `go-mod.md`).

Script:
| Comando | Cosa fa | Codici |
|---|---|---|
| `deps-check.py` | manifest, lockfile e importazioni | `LOCK_OUT_OF_SYNC`, `MISSING_DEPENDENCY`, `VERSION_CONFLICT`; avvisi `UNUSED_DEPENDENCY`, `DUPLICATE_DEPENDENCY`, `IMPORTS_NOT_CHECKED`; `not_run` `PARSE_ERROR`, `NO_PACKAGE_SOURCES`, `ECOSYSTEM_UNSUPPORTED`, `PARSER_MISSING` |
| `lock-verify.py` | installazione dal lockfile, senza installare | `NOT_REPRODUCIBLE` (anche avviso, senza impronte), `HASH_MISMATCH`; `not_run` `TOOL_NOT_INSTALLED`, `REGISTRY_UNREACHABLE`, `UNSAFE_COMMAND` |
| `advisories.py --manifest F` | vulnerabilità note, con `osv-scanner` | `VULNERABLE`; `not_run` `ADVISORY_EXCEPTIONS`, `TOOL_NOT_INSTALLED`, `NO_PACKAGE_SOURCES`, `REGISTRY_UNREACHABLE` |
| `license-check.py --license L --project-license P` | compatibilità delle licenze | `LICENSE_INCOMPATIBLE`, `LICENSE_UNKNOWN` |
| `deps-update.py propose [--kind patch/minor/major/security]` | scrive le proposte | `not_run` `UPDATE_UNSUPPORTED`, `UNSAFE_COMMAND`; `VULNERABLE` se la correzione non è automatica |
| `deps-update.py apply --proposal F --branch B [--approval APR-n]` | applica su un ramo nuovo | `MAJOR_NEEDS_APPROVAL`, `TESTS_FAILED_AFTER_UPDATE`, `UPDATE_FAILED`, `PROPOSAL_STALE`, `TREE_NOT_CLEAN`, `GIT_OPERATION_IN_PROGRESS`, `BRANCH_INVALID`, `GIT_FAILED`; avviso `CLEANUP_INCOMPLETE`; `not_run` `NO_CHECKS_CONFIGURED`, `UPDATE_UNSUPPORTED`, `UNSAFE_COMMAND` |

Le versioni `0.x` seguono la stessa regola dei major: un cambio di minor può essere incompatibile. `apply` lavora in un worktree temporaneo e su un ramo nuovo; un major richiede un'approvazione la cui domanda contiene la riga `approval_line` della proposta. Un aggiornamento che porta un qualsiasi altro pacchetto a un major non approvato si annulla (`UPDATE_FAILED`).

### 5.7 `dev-environment`

Sezioni: modello di devcontainer; versioni fissate; strumenti deterministici per livello (da `project.yaml`); librerie degli script delle skill; server MCP richiesti; verifica.

Script:
| Comando | Cosa fa | Codici |
|---|---|---|
| `env-doctor.py` | strumenti, versioni e server richiesti | `TOOL_MISSING` (avviso per le librerie facoltative), `VERSION_MISMATCH`, `MCP_UNAVAILABLE`, `MCP_AUTH_REQUIRED`; `TOOL_ERROR`, `TOOL_TIMEOUT`; `not_run` `NO_CHECKS_CONFIGURED` |
| `devcontainer-build.py [--inspect]` | costruzione e avvio di prova | `BUILD_FAILED`, `START_FAILED`; avvisi `HOST_ACCESS`, `CLEANUP_INCOMPLETE`; `not_run` `DEVCONTAINER_NOT_FOUND`, `TOOL_NOT_INSTALLED`, `ENV_NOT_READY`, `UNSAFE_COMMAND` |

---

## 6. Aggiunte della revisione 3

### 6.1 `APIEngineer` [decisione dell'utente]

Segue lo schema comune degli agenti che scrivono codice (sezione 2).

| Voce | Contenuto |
|---|---|
| **Scopo** | Implementare le API secondo i contratti di `APIDesign` (REST, gRPC, GraphQL, eventi). |
| **Quando si attiva** | Task con endpoint o operazioni di contratto nelle wave. |
| **Skill** | `team-protocol`, `dev-tracking`, `coordination-board`, `induction-method`, `api-engineering`. |
| **Deterministico** | `contract-test.py`, `openapi-lint.py`, `api-breaking.py`, `api-impl-check.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. |
| **Criteri di fine** | Ogni operazione del contratto ha implementazione e test (`api-impl-check.py` `pass`); test di contratto verdi; nessuna modifica incompatibile non approvata; documentazione generata dal contratto. |
| **Limiti** | Non cambia il contratto (lo chiede ad `ArchitectureLead`); la logica di business resta a `BackendEngineer`. |

```yaml
---
name: api-engineer
description: API specialist of the Agentic Virtual Team - implements REST, gRPC, GraphQL and event endpoints from APIDesign contracts with input validation, RFC 9457 errors, versioning, pagination, idempotency, auth and rate limits, generated docs and contract tests, test first.
tools: Read, Grep, Glob, Bash, Write, Edit, Skill
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - dev-tracking
  - coordination-board
  - induction-method
  - api-engineering
---
```

**Script propri**

| Comando | Cosa fa | Codici |
|---|---|---|
| `api-impl-check.py --contract C --src D --tests T` | ogni operazione ha una rotta e un test che la chiama | `OPERATION_NOT_IMPLEMENTED`, `OPERATION_NOT_TESTED`, `OPERATION_NOT_VERIFIED`, `NO_FILES`, `NO_OPERATIONS` |
| `contract-test.py --contract C` | gli esempi del contratto rispettano i loro schemi | `CONTRACT_VIOLATION` |
| `openapi-lint.py` | regole di stile del contratto | vedi `api-design` |
| `api-breaking.py` | cambi incompatibili tra due versioni | vedi `api-design` |

### 6.2 Metodo di induzione sempre applicato in sviluppo [decisione dell'utente]

Tutti gli sviluppatori (e gli agenti di porting) precaricano la skill `induction-method`: aggiungere `induction-method` alla lista `skills` di ogni frontmatter di questo file. Durante la scrittura, per ogni ciclo o ricorsione:
1. **Invariante**: cosa resta vero dopo k passi.
2. **Caso base**: vale prima del primo passo (e per input vuoti o di un elemento).
3. **Passo induttivo**: se vale dopo k passi, vale dopo k+1.
4. **Terminazione**: perché il ciclo finisce e cosa garantisce l'invariante alla fine.
5. **Complessità**: tempo e spazio; se un passo riscandisce i precedenti (O(N²)), cercare uno stato portato avanti (insieme, mappa, accumulatore), ma applicando le regole anti-over-engineering (N piccolo e limitato → la soluzione semplice va bene).

I test corrispondono al caso base, ai casi limite dell'invariante e alla terminazione. Per i task marcati dal `WavePlanner` (cicli, ricorsioni, algoritmi su collezioni) il report contiene invariante, caso base, passo e complessità, controllati da `induction-notes-check.py <report.md>` (codici `INVARIANT_MISSING`, `COMPLEXITY_MISSING`). `InductionAlgorithmic` resta il revisore che verifica il ragionamento dopo il codice.

Lo script cerca nel report la sezione `## Induzione` (o `## Metodo di induzione`) con le etichette `Invariante:`, `Caso base:` e `Passo:` seguite da testo, e `Complessità:` con una notazione `O(...)`. Se la sezione manca segnala entrambi i codici. La terminazione e la correttezza del ragionamento non le controlla lo script: le verifica il revisore.

### 6.3 Brief delle buone pratiche nella lettura obbligatoria [decisione dell'utente]

La skill `dev-tracking` (4.1) aggiunge alla lettura obbligatoria il file `stato/wave/<W>-buone-pratiche-<linguaggio>.md` prodotto da `BestPracticeIdiomatic` all'inizio della wave. Lo sviluppatore lo legge prima di iniziare e ne tiene presenti le regole per tutto il task e scrive nel report la riga "Brief delle buone pratiche letto: <file>"; se il file non esiste lo dichiara. La riga la verifica chi legge il report: `report-check.py` non la controlla.
