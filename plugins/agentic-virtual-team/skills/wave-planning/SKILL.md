---
name: wave-planning
description: Method of the Agentic Virtual Team WavePlanner for turning the approved architecture into wave files - nine phases, task sizing, exact Interfaces block, review focus, final self-check and plan-to-code proportion - validated by deterministic wave scripts.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# wave-planning

## Quando usare questa skill

Nella fase `piano`, quando un task si rivela troppo grande e quando un ruling cambia il piano. La usa `WavePlanner`. Il piano si scrive solo dopo che architettura, contratti e requisiti sono approvati.

Una wave è un gruppo di task senza dipendenze reciproche e su file disgiunti, eseguibili in parallelo. La wave N+1 parte solo dopo il controllo di uscita della wave N. Progetto piccolo: 2-3 wave. Progetto grande: molte di più.

## Le nove fasi

1. **Controllo di ambito.** Se l'architettura contiene sottosistemi indipendenti, proponi piani separati.
2. **Mappa dei file.** Elenca i file creati o modificati. Ogni file ha una sola responsabilità.
3. **Task della giusta misura.** Ogni task ha il proprio ciclo di test e un risultato verificabile da solo. Impostazione e documentazione stanno dentro il task che le richiede.
4. **Dipendenze e wave.** Calcola le dipendenze tra task e raggruppale in wave: al massimo `wave.max_tasks` task di sviluppo per wave (predefinito 5), file disgiunti.
5. **Prima e ultima wave.** Prima: struttura del progetto, contratti nel codice, modello dati, pipeline minima. Ultima: integrazione e preparazione al rilascio.
6. **Scheda di ogni task.** File, blocco Interfacce, requisiti, passi TDD, agente suggerito, tipo di compito, complessità stimata.
7. **Vincoli globali e Focus di revisione.** I vincoli si copiano alla lettera. Il Focus di revisione ha fino a 5 casi che i test rischiano di non coprire; ognuno ha il test aggiunto al task che possiede il codice.
8. **Autoverifica.** Copertura dei requisiti, coerenza di nomi e tipi tra wave, proporzione.
9. **Validazione.** Esegui `wave-validate.py` e correggi finché passa.

## Dimensione dei task

- Un task ha un ciclo di test suo e un risultato verificabile da solo.
- Un task troppo grande si divide; uno banale si fonde con quello vicino se tocca gli stessi file.
- Due task sugli stessi file non stanno nella stessa wave.
- Il tipo di compito è `implement_from_plan` se il task contiene firme, test e valori esatti, altrimenti `implement_with_design`. Il modello lo sceglie il sistema all'avvio: nel file di wave metti solo una proposta e la complessità stimata. Non assegni modelli.
- Non scrivi il corpo delle funzioni se firme e test lo determinano già.

## Agente suggerito

| Il task contiene soprattutto | Agente |
|---|---|
| logica applicativa, servizi, accesso ai dati del servizio | `BackendEngineer` |
| rotte, validazione, errori e versioni di un'API descritta da un contratto | `APIEngineer` |
| interfaccia web | `FrontendEngineer` |
| app iOS, Android, Flutter o React Native | `MobileEngineer` |
| schema del database, migrazioni, pipeline di dati | `DataEngineer` |
| code, webhook, client di servizi esterni, tentativi ripetuti | `IntegrationEngineer` |
| autenticazione, autorizzazione, segreti, crittografia, contromisure del modello delle minacce | `SecurityEngineer` |
| risorse cloud, permessi IAM, costi | `CloudPlatformEngineer` |
| devcontainer, versioni, strumenti di sviluppo | `DevEnvironment` |
| prompt, strumenti, recupero di documenti e valutazione di un componente che usa un modello di AI | `AIIntegration` |
| dati, addestramento, valutazione e servizio di un modello del progetto | `MLEngineer` |
| firmware e protocolli di un dispositivo | `EmbeddedIoT` |
| finestre, integrazione con il sistema, installer e aggiornamenti di un'app desktop | `DesktopEngineer` |
| modello analitico, trasformazioni, metriche e report | `BIReporting` |
| flusso `port`: un modulo da tradurre in un altro linguaggio o framework | `CodePorting` |
| flusso `port`: codice legato a sistema operativo, architettura hardware o cloud | `PlatformPorting` |
| flusso `port`: schema, query e dati da spostare su un altro database | `DatabasePorting` |

Nel flusso `port` le tre righe del porting vincono sulle altre: un modulo da portare non va a `BackendEngineer` né a `DataEngineer`, che non partono dai test di caratterizzazione del vecchio. Parti da `.team-memory/progetto/architettura/piano-porting.md` (ordine dei gruppi, criteri) e scrivi nel frontmatter di ogni wave `port_modules`: i moduli che porta, con i nomi che avranno in `porting.modules`, oppure `[]`. Il gate della wave pretende l'equivalenza di ognuno.

Le righe dei cinque specialisti valgono solo se l'architettura ha quel componente (segnali in `lead-planning`, "Specialisti"): il motivo va scritto nella scheda del task, perché `DevelopmentLead` lo riporta in `reason`. Fuori dal componente il codice resta agli sviluppatori di sempre: il pulsante che chiama il servizio AI è di `FrontendEngineer`.

Se un task ricade in due righe, prima prova a dividerlo. Se non si divide vince `SecurityEngineer`, poi la riga con più file. In un progetto piccolo un'API semplice può restare a `BackendEngineer`: non creare un task solo per usare un agente in più. `DependencyManager` non prende task del piano: interviene a fine wave.

## Blocco Interfacce

Ogni task ha due elenchi:

- **Usa**: ciò che viene dalle wave precedenti, con nome, firma e tipi esatti e il task che lo produce (`get_session()` (W01-T03)). Se il produttore è in un'altra wave, chiudi la riga con `[contratto: <nome>-vN]` (`get_session()` (W01-T03) [contratto: db-sessione-v1]); la stessa citazione va su ogni voce di "Riceve dalle wave precedenti" (skill `contract-first`).
- **Produce**: ciò che le wave successive useranno, con firma e tipi esatti.

Un task senza interfacce scrive `nessuna`. Ogni interfaccia usata deve essere prodotta in una wave precedente. Nomi e tipi sono identici in tutte le wave.

## Focus di revisione

Fino a 5 casi che i test rischiano di non coprire (intervalli invertiti, importi a zero, elenchi vuoti). Per ognuno aggiungi il test al task che possiede il codice.

## Task con cicli e algoritmi

Marca i task che contengono cicli, ricorsioni o algoritmi su collezioni con la riga `**Tag:** algorithm` nella scheda: `QualityLead` la passa a `route-reviewers.py --tags` e attiva `InductionAlgorithmic` anche quando il diff da solo non lo mostra (una riga cambiata dentro un ciclo già presente, un confine). Chi li implementa applica `induction-method` e mette nel report invariante, caso base, passo e complessità.

## Autoverifica

Prima di validare controlla:

1. **Copertura**: ogni requisito approvato è in almeno un task.
2. **Coerenza**: gli stessi nomi e tipi in tutte le wave.
3. **Proporzione**: il piano non è più lungo del codice che descrive (`wave.max_plan_to_code_ratio`, predefinito 1.0). Un piano troppo lungo si accorcia, non si giustifica.

Applica `overengineering-guardrails` anche al piano: niente strutture o livelli senza un requisito.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-planning/scripts/wave-validate.py" --root "${CLAUDE_PROJECT_DIR}" --waves docs/waves/ --requirements <requisiti.md>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-planning/scripts/wave-graph.py" --root "${CLAUDE_PROJECT_DIR}" --waves docs/waves/
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-planning/scripts/wave-size.py" --root "${CLAUDE_PROJECT_DIR}" --waves docs/waves/
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `wave-validate.py --waves docs/waves/ --requirements R` | valida le wave | vedi sotto |
| `wave-graph.py --waves docs/waves/` | grafo Mermaid e percorso critico; `--waves` obbligatorio | `WAVES_NOT_FOUND`, `WAVE_INVALID`, `DEPENDENCY_CYCLE`, `DEPENDENCY_UNKNOWN` (`warning`) |
| `wave-size.py --waves docs/waves/` | rapporto tra lunghezza del piano e codice esistente; `--waves` obbligatorio | `WAVES_NOT_FOUND`, `WAVE_INVALID`, `PLAN_TOO_LONG` (oltre `wave.max_plan_to_code_ratio`), `CODE_NOT_AVAILABLE` (`not_run`), `FILE_SKIPPED` (`warning`) |

Codici di `wave-validate.py` (`fail` salvo dove indicato; i file di wave illeggibili non fermano il controllo delle altre):

| Codice | Significato |
|---|---|
| `WAVES_NOT_FOUND` | la cartella delle wave non esiste o non contiene `wave-*.md` |
| `WAVE_INVALID` | file che non è una wave valida, ID di wave ripetuto, campo mancante in un task; nel flusso `port`, `port_modules` mancante, malformato o vuoto con un task di `CodePorting` |
| `DEPENDENCY_CYCLE` | ciclo in `depends_on`, anche una wave che dipende da sé stessa; il ciclo è nel messaggio |
| `DEPENDENCY_UNKNOWN` | `depends_on` cita una wave che non esiste |
| `WAVE_FILE_OVERLAP` | lo stesso file (crea, modifica o test) è in due task della stessa wave |
| `IFACE_NOT_PRODUCED` | voce `Usa` senza produttore, con produttore inesistente, nella stessa wave o in una wave che non è tra le sue dipendenze, o che il produttore non elenca in `Produce` |
| `REQ_NOT_COVERED` | requisito `approvato` (anche un `NFR`) che nessun task cita |
| `TASK_WITHOUT_TEST` | task senza file di test |
| `TASK_WITHOUT_EXIT` | task senza passi `- [ ]`, oppure wave senza `## Controllo di uscita` |
| `WAVE_TOO_LARGE` | più task di `wave.max_tasks` |
| `UNDEFINED_ID` | `warning`: un task cita un ID che il documento dei requisiti non definisce |
| `WAVE_INDEX_MISMATCH` | `warning`: `waves` in `00-indice.md` non coincide con le wave trovate |

Se uno script manca o restituisce `not_run`, dichiaralo nel report: la validazione non è eseguita e il piano non vale come validato. Fai a mano i controlli che lo script farebbe e scrivi che sono manuali.

### Percorso critico e proporzione

- `wave-graph.py` restituisce `mermaid` (da copiare nell'indice `docs/waves/00-indice.md`; lo script non scrive file) e `critical_path`: la catena di wave dipendenti con più task in totale, a parità la sequenza minore per ID. È la catena che fissa la durata minima del piano: spezzare o alleggerire una wave fuori dal percorso non lo accorcia, una dentro sì. Con un ciclo in `depends_on` dà `fail` `DEPENDENCY_CYCLE` e nessun grafo.
- `wave-size.py` confronta, per ogni wave, le righe non vuote dei task con quelle del codice che esiste già (file `crea` e `modifica`, mai i test; solo sotto la radice del progetto, senza seguire collegamenti). Nella fase `piano` il codice non c'è ancora: dà `not_run` `CODE_NOT_AVAILABLE`, che non vale come controllo superato. Si ripete dopo l'implementazione di ogni wave: `ratio` oltre `wave.max_plan_to_code_ratio` è `PLAN_TOO_LONG` (`fail`). Un file saltato (troppo grande, collegamento, percorso fuori radice) è `FILE_SKIPPED` (`warning`) e il suo task non conta.

## Riferimenti

- `references/wave-template.md`: modello del file di una wave.
- `references/index-template.md`: modello dell'indice `docs/waves/00-indice.md`.
