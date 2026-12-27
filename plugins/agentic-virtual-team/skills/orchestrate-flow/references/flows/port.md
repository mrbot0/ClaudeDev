# Flusso `port`: porting di un sistema esistente

Notazione: `→` dopo, `∥` insieme, **[A]** approvazione obbligatoria, **[N]** notifica. "(non nel nucleo)" = agente non installato: si dichiara e si salta il passo.

## Sequenza
`DocumentIngestion` ∥ `ContextKnowledge` → `DocumentSynthesis` → `RequirementsElicitation` → `RequirementsQuality` **[A]** → `ArchitectureModeling` (destinazione) **[A]** → `PortingLead` e `WavePlanner` **[N]** → per wave: `CodePorting` / `PlatformPorting` / `DatabasePorting` → `PortEquivalenceVerifier` → sicurezza ∥ ricerca di bug → `RefactoringSynthesizer` → `AcceptanceTraceability`.

## Prima di cominciare
1. Sorgente e destinazione sono due cartelle distinte dentro la radice. Il sorgente resta congelato e al suo posto fino al gate di `accettazione`: è il termine di paragone, e senza non si può rifare nessun confronto.
2. L'utente conferma che il vecchio si può eseguire in prova, e come. Se non si può, spiegagli che l'equivalenza non sarà dimostrabile e chiedi se proseguire: registra la risposta con `memory.py decision-add`.
3. Se cambiano insieme linguaggio, piattaforma e database, sono porting in fila: si cambia una cosa alla volta.

4. In un progetto inizializzato prima che esistesse questo flusso, controlla in `models.yaml` che il minimo di `PortEquivalenceVerifier` sia `sonnet`: `init` non cambia un file che c'è già.

## Fasi
1. **Contesto**: `DocumentIngestion` sui documenti, se ci sono, e `ContextKnowledge` sul codice, con l'indice di **tutto** il progetto; poi `DocumentSynthesis`. Gate: nessuno.
2. **Requisiti** (`ProductLead`): brevi. Che cosa si porta e che cosa no, le interfacce da conservare, i vincoli della destinazione, i bug noti da conservare. Gate `approval` con `requirements-gate`.
3. **Architettura di destinazione** (`ArchitectureLead`): `ArchitectureModeling` con la mappa tra componenti vecchi e nuovi; `TechnologyAdvisor` se la destinazione è da scegliere, `ThreatModeling` se cambiano accessi, dati personali o confini di fiducia. Gate `approval`.
4. **Piano** (`PortingLead`): esegue `module-order.py`, sceglie la strategia e scrive `piano-porting.md`; `WavePlanner` ne ricava le wave. Un ciclo di moduli sta in una wave sola. Ogni file di wave elenca in `port_modules` i moduli che porta, con i nomi che avranno in `porting.modules`; `[]` se non ne porta (con task di `PlatformPorting` o `DatabasePorting` il gate avvisa che il loro risultato non è stato controllato). La prima wave prepara i test di caratterizzazione sul sorgente, i comandi per eseguire vecchio e nuovo e lo scheletro della destinazione. Gate `notification`.
5. **Sviluppo** (`DevelopmentLead`), per ogni wave come in `new-project`, con queste differenze:
   - gli sviluppatori sono gli agenti di porting; gli adattatori e i task che scrivono solo test di caratterizzazione vanno agli sviluppatori dell'area;
   - i comandi in `porting.modules` di `project.yaml` li scrivi tu, dalle righe proposte da `PortEquivalenceVerifier` o dallo sviluppatore;
   - `PortEquivalenceVerifier` (`Wnn-equivalenza`) lavora quando i task della wave sono finiti e **prima** dei revisori: qui la revisione di un task aspetta l'equivalenza, anche se `wave-execution` la farebbe partire appena il task è finito. Nella prima wave prova che il vecchio parta e che i casi lo esercitino davvero;
   - ogni correzione al codice portato fa ripetere `Wnn-equivalenza` sui moduli toccati, anche dopo la revisione: i risultati di prima non valgono più;
   - il gate `wave_exit` rifà il rapporto di ogni modulo in `port_modules` sul codice di quel momento. `EQUIVALENCE_NOT_PROVEN` dice quale modulo manca, è vecchio o ha differenze aperte: rifai l'equivalenza, non saltarla.
   Gate `wave_exit`.
6. **Accettazione** (`QualityLead`): `AcceptanceTraceability`, `TechnicalWriter` (che cosa cambia per chi usa il sistema), `DecisionScribe`. Il gate rifà il controllo di uscita di **tutte** le wave di questo flusso: una può non essere mai stata chiusa, o una successiva può aver cambiato codice già provato. Guarda anche i moduli in `porting.modules` che nessuna wave dichiara. Le wave già chiuse prima di questo flusso, senza `port_modules`, non si riscrivono: il gate le nomina in un avviso. Gate `notification`.

## Esito dell'equivalenza
- **`pass`**: il modulo è equivalente sugli ingressi provati. Riporta all'utente anche che cosa non è stato confrontato.
- **`bug nel nuovo`**: `PortEquivalenceVerifier` lo registra con `findings.py` come rilievo `critical` o `important`. Il gate della wave resta chiuso. Torna allo sviluppatore del modulo.
- **`bug del vecchio conservato`**: si segnala all'utente. La correzione è un task a parte, dopo il porting.
- **Differenza che l'utente può voler accettare**: `ProjectReporter` crea una voce di approvazione di tipo `action` con la riga `accept difference: …` copiata da `diff-report.py`, da sola. Nel messaggio elenca **tutte** le differenze di quei casi (`approval_differences`): il sì vale per l'uscita intera. Con `reject` la differenza è un `bug nel nuovo`.
- **`not_run`**: il modulo non è chiuso. Risolvi la causa. Se il confronto è impossibile (il vecchio non parte più, manca un comando), decide l'utente sapendo che l'equivalenza non è dimostrata: `ProjectReporter` crea una voce `action` con la riga `skip equivalence: <modulo>`, da sola, una per modulo. Con `approve` il gate si apre con un avviso, da riportare nel riepilogo. Il sì vale per l'esecuzione corrente e non copre una differenza, un bug o un confronto da rifare. Un ruling `salto:sviluppo:PortEquivalenceVerifier` non basta: vale per il passo, non per i moduli. Non scrivere mai "equivalente" per un modulo `not_run`.

## Dati
`DatabasePorting` prova schema e dati su copie di prova. La migrazione dei dati veri la lancia l'utente, con un backup verificato: il flusso consegna lo script, i controlli (`schema-diff.py`, `data-verify.py`) e l'ordine dei passi.

## Chiusura
Ogni modulo del piano è portato con equivalenza `pass` o con differenze approvate, oppure è escluso con il motivo; nessun rilievo critico o importante aperto. Un modulo chiuso con `skip equivalence` si dice "portato, equivalenza non dimostrata". Il riepilogo elenca bug conservati, differenze accettate e ciò che non è stato confrontato. Il rilascio è il flusso `release`.
