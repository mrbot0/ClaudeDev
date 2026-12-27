---
name: review-database
description: Checklist of the Agentic Virtual Team database reviewer - N+1 queries, execution plans, composite and partial indexes with their write cost, lock contention and transaction scope, ORM versus SQL and connection pools - reading saved PostgreSQL plans and migration SQL with scripts before the model's own analysis, and never running EXPLAIN ANALYZE on statements that modify data or on production.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-database

## Quando usare questa skill

Quando sei `DatabaseOptimizer` e la patch cambia SQL, codice ORM, modelli, migrazioni o la configurazione delle connessioni. Segui il procedimento di `review-protocol`. Non modifichi query né schema: proponi l'SQL nel `suggested_fix`.

## 1. Prima gli strumenti

Per ogni migrazione in SQL (se la genera un ORM, serve l'SQL prodotto, non il file Python):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/data-engineering/scripts/migration-safety.py" --root "${CLAUDE_PROJECT_DIR}" <file1.sql> <file2.sql> --dialect postgres
```

`--dialect` vale `postgres`, `mysql` o `sqlserver`. Lo script non conosce la dimensione delle tabelle: un `LOCKING_OPERATION` su una tabella con poche righe si declassa solo se la dimensione è scritta da qualche parte, e lo citi.

Per ogni piano di esecuzione che ricevi:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/review-database/scripts/explain-read.py" --root "${CLAUDE_PROJECT_DIR}" --file <piano.json>
python "${CLAUDE_PLUGIN_ROOT}/skills/review-database/scripts/explain-read.py" --root "${CLAUDE_PROJECT_DIR}" --file <piano.json> --rows 100000
```

### Il piano lo ricevi già salvato

Di norma il piano lo produce chi ha scritto la query, sull'ambiente di prova, e te lo passa come file. Se manca, chiedilo "tramite il manager" e nel verdetto scrivi "piano di esecuzione non esaminato". Regole che non hanno eccezioni:

- **Mai `EXPLAIN ANALYZE` su un'istruzione che modifica i dati** (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, una `WITH` che scrive, una `SELECT` che chiama una funzione che scrive). `ANALYZE` **esegue** l'istruzione. Un `ROLLBACK` non annulla sequenze e chiamate esterne, e fino a quel momento i blocchi restano presi. Per queste basta `EXPLAIN` senza `ANALYZE`.
- **Mai sulla produzione**, neanche in sola lettura: la query lenta che studi la rallenta davvero.
- Se non sai a quale database porta un indirizzo, non lo usi.

Richiesta da passare a chi produce il piano, per una `SELECT` su un ambiente di prova con dati in quantità realistica:

```sql
BEGIN READ ONLY;
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT ...;
ROLLBACK;
```

Il file deve contenere solo il JSON, in UTF-8 (con `psql` servono uscita senza allineamento, senza intestazioni e silenziosa: `-X -q -A -t`). Un piano contiene i valori usati nella query: si fa con dati di prova e non si allega ai rilievi.

### Leggere `explain-read.py`

- Legge il JSON di `EXPLAIN` e quello di `auto_explain`. Testo, MySQL, SQL Server e file incompleti danno `FORMAT_UNSUPPORTED` (`not_run`): quei piani li leggi tu, e lo dichiari.
- `SEQ_SCAN_LARGE`: righe **lette**, comprese quelle scartate dal filtro, per il numero di passate o di processi paralleli. Le partizioni sotto lo stesso `Append` o `Merge Append` si sommano e il rilievo sta sull'`Append`. `seq_scan_rows` è la somma di tutto il piano: guardala quando le scansioni stanno in rami diversi.
- `ROWS_MISESTIMATED`: stima ed effettivo distano di 10 volte o più. È un errore solo se le righe sono più del previsto **e** quelle effettive, per le passate, superano 1000. Altrimenti è un avviso: numeri piccoli, meno righe del previsto (un `LIMIT` ferma la lettura), nodi sul lato interno di un `Merge Join` (le righe rilette si contano di nuovo). Lo scarto risale l'albero: conta il nodo **più interno**, gli altri sono conseguenze. Rimedi: `ANALYZE` della tabella, statistiche estese per colonne correlate, condizione scritta senza funzioni sulla colonna.
- `NESTED_LOOP_LARGE`: la lettura più grande tra quelle che si ripetono sul lato interno di un ciclo o in una sottoquery correlata, passate per righe. Il messaggio dice quale nodo legge, `where` quale lo fa ripetere. Di un `Memoize` contano le letture vere del figlio.
- `REMOTE_NOT_VISIBLE`: `Foreign Scan` o `Custom Scan`. Il lavoro sta su un altro server o in un'estensione: l'esito non è mai `pass`, chiedi il piano remoto.
- `PLAN_NOT_ANALYZED`: piano senza `ANALYZE`. Le stime ci sono, i valori effettivi no: `ROWS_MISESTIMATED` non si calcola, cicli annidati e sottoquery sono contati **per difetto** e l'esito non è mai `pass`.
- Un `pass` può avere avvisi: leggili. Un `pass` su un database di prova con cento righe non dice nulla: confronta le righe del piano con quelle attese in produzione. Lo script non giudica ordinamenti su disco né indici che leggono molto e scartano quasi tutto: cercali tu.

`where` è `nodo <n>: <tipo> <tabella>`, contando i nodi dall'alto in ordine di lettura. Il testo della query non compare mai nell'uscita.

## 2. Checklist (le sei competenze)

1. **N+1** (`n-plus-one`). Una query dentro un ciclo, anche nascosta: relazione caricata alla lettura in un template, in un serializzatore o in un resolver GraphQL. Prova: la riga del ciclo, quella dell'accesso e il conto (`1 + N`). Rimedio: `select_related`/`prefetch_related`, `selectinload`, `include`, `JOIN FETCH`, `WHERE id = ANY(...)`. Attenzione al rimedio che moltiplica le righe unendo due relazioni a molti.
2. **Piani** (`query-plan`). Funzione o conversione sulla colonna filtrata, `LIKE '%testo'`, `OR` tra colonne diverse, `NOT IN` con valori nulli, `OFFSET` alto (meglio il cursore sulla chiave), `SELECT *` che impedisce la lettura dal solo indice.
3. **Indici** (`index`). Ordine di un indice composto: prima le uguaglianze, poi l'intervallo o l'ordinamento. Parziale quando la query filtra sempre lo stesso sottoinsieme (`WHERE stato = 'aperto'`). In PostgreSQL la chiave esterna **non** crea un indice sulla tabella figlia: ogni cancellazione nella tabella madre la legge tutta, e con `ON DELETE CASCADE` succede a ogni riga cancellata. Ogni proposta dice il costo: scritture più lente, spazio, e se un indice esistente ha già lo stesso inizio. In produzione si crea con `CONCURRENTLY`, fuori da una transazione.
4. **Blocchi** (`lock-contention`). Chiamata di rete, invio di posta o attesa dell'utente dentro una transazione; righe bloccate in ordine diverso da due percorsi (stallo); aggiornamento di massa in un'unica transazione. Per le code in tabella: `FOR UPDATE SKIP LOCKED`.
   **Aggiornamento perso**: due richieste leggono la stessa riga, calcolano e scrivono; la seconda cancella la prima. Una transazione da sola non basta: con `READ COMMITTED`, il livello predefinito di PostgreSQL, succede lo stesso. Tre rimedi, dal più semplice: `UPDATE` atomico con la condizione (`SET pezzi = pezzi - 1 WHERE id = :id AND pezzi > 0`) e controllo delle righe modificate; colonna di versione (`WHERE id = :id AND versione = :v`), con zero righe trattate come conflitto; `SELECT ... FOR UPDATE` nella stessa transazione della scrittura.
5. **Da ORM a SQL** (`orm-sql`). Solo se l'ORM non esprime la query in modo efficiente e un piano lo mostra: funzioni finestra, inserimenti a lotti, aggregazioni fatte in memoria. L'SQL è parametrico e ha un test che confronta i risultati con la versione ORM.
6. **Pool** (`connection-pool`). Istanze × processi per istanza × connessioni massime del pool deve stare sotto `max_connections`, lasciandone per amministrazione e migrazioni. Conta anche le istanze in più durante un rilascio e l'eccedenza del pool (`max_overflow`). Cita i valori; se uno non è nel progetto è una domanda. Tempo massimo di attesa per una connessione, connessione restituita anche in caso di errore, nessun pool creato a ogni richiesta. Con PgBouncer in modalità transazione non valgono le impostazioni di sessione. Un pool più grande raramente rende più veloce.

Le migrazioni (`migration`) seguono "espandi, poi contrai" di `data-engineering`: una colonna tolta o rinominata nello stesso rilascio del codice rompe le istanze vecchie ancora in esecuzione.

## 3. Prova e gravità

| Caso | Gravità | Prova |
|---|---|---|
| Migrazione che perde dati senza approvazione, aggiornamento perso tra due richieste | `critical` | istruzione, o i due percorsi in sequenza |
| N+1 su un elenco senza limite, scansione completa di una tabella che cresce su un percorso frequente | `important` | il conto delle query, o il piano |
| Migrazione che blocca una tabella in uso, transazione aperta durante una chiamata esterna | `important` | esito dello script, o le righe |
| Istanze × connessioni oltre il limite del database | `important` | il calcolo con i valori della configurazione |
| Connessione non restituita su un percorso d'errore | `critical` se quel percorso è frequente, altrimenti `important` | il percorso che salta il rilascio |
| Pool creato a ogni richiesta | `important` | la riga che lo crea e chi la chiama |
| Stallo per ordine diverso | `important` | i due percorsi, con le righe che bloccano |
| Aggiornamento di massa in una transazione su una tabella in uso | `important` | l'istruzione e la dimensione attesa |
| Chiave esterna senza indice con `ON DELETE CASCADE` | `important` | lo schema: il vincolo e gli indici della figlia; non serve un piano |
| `OFFSET` che cresce con la pagina | `important` se le pagine profonde si usano, altrimenti `minor` | la query e il massimo di pagina |
| Aggregazione in memoria di righe lette dal database | `important` se le righe crescono senza limite, altrimenti `minor` | la lettura e il ciclo |
| Indice ridondante, `SELECT *` su una tabella stretta | `minor` | i due indici, la query |

Senza un piano, un indice proposto per una query è un'**ipotesi**: scrivilo nella prova, affidabilità al massimo `0.5`, gravità `minor`. "Più veloce del 90%" si scrive solo con due misure: stessa query, stessi dati, prima e dopo.

Le categorie dei rilievi: `n-plus-one`, `query-plan`, `index`, `lock-contention`, `orm-sql`, `connection-pool`, `migration`.

## 4. Il rilievo

```yaml
level: project
author: DatabaseOptimizer
reviewer: DatabaseOptimizer
wave: W04
task: W04-T01
severity: important
category: query-plan
file: src/clienti/repository.py
line: 63
evidence: "Ricerca per email senza indice: explain-read.py su piani/cerca-cliente.json, nodo 2, Seq Scan clienti, 999999 righe lette per restituirne 1; la chiama ogni accesso (src/auth/login.py:18)"
tool_result: "explain-read:SEQ_SCAN_LARGE"
suggested_fix: "CREATE INDEX CONCURRENTLY clienti_email_idx ON clienti (lower(email)) e filtro su lower(email); costo: una scrittura in più per ogni cliente nuovo o email cambiata"
confidence: 0.9
status: open
resolution: null
duplicate_of: null
```

`file` e `line` sono quelli della query nel codice, non del piano.

## 5. Non è un rilievo

- `Seq Scan` su una tabella piccola, o su una query che restituisce gran parte delle righe: è la scelta giusta.
- Scarti di stima tra numeri piccoli (1 riga prevista, 12 effettive): `explain-read.py` li dà come avviso.
- `NESTED_LOOP_LARGE` con poche passate e tutte le righe utili nel risultato.
- Un ciclo con un massimo piccolo e fisso di query, o uno script eseguito una volta.
- `LOCKING_OPERATION` su una tabella creata nella stessa wave e ancora vuota.
- Un indice "che potrebbe servire" a una query che non esiste.

## 6. A chi passa il resto

- SQL composto con testo esterno: `SecuritySAST`, sempre, anche se lo riscriveresti per le prestazioni.
- Lock, thread e corse sulla memoria del processo, dimensione di pool che non sono del database: `ResourceConcurrency`. Sono **solo tuoi** l'aggiornamento perso su righe del database, i blocchi e gli stalli del database, e istanze × connessioni oltre il massimo.
- Lentezza fuori dal database: `PerformanceProfiling`.
- Importi in `float` nel codice: `DataEncodingFormat`; una colonna di importi `float` in una migrazione è tua.
- Conservazione e cancellazione dei dati personali: `ComplianceRegulatory`.

## 7. Non verificabile dal diff

Numero di righe in produzione, indici creati a mano, `max_connections`, numero di istanze: elencali con la domanda precisa.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `explain-read.py --file F [--rows N]` | legge un piano PostgreSQL in JSON già salvato; soglia predefinita 10000 righe. In più: `nodes`, `analyzed`, `seq_scan_rows`, `remote_scans` | `SEQ_SCAN_LARGE`, `NESTED_LOOP_LARGE`, `ROWS_MISESTIMATED` (anche avviso); avvisi `PLAN_NOT_ANALYZED`, `REMOTE_NOT_VISIBLE` (`not_run` se non ci sono errori); `not_run` `FORMAT_UNSUPPORTED`; `fail` `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` |
| `migration-safety.py F... [--dialect D]` (skill `data-engineering`) | istruzioni che perdono dati o bloccano le tabelle | `DESTRUCTIVE_OPERATION`, `LOCKING_OPERATION`, `SQL_UNREADABLE`; avvisi `DYNAMIC_SQL`, `SQL_UNCHECKED`; `NO_SQL_STATEMENTS` |

`explain-read.py` non si collega a nessun database. Un `not_run` o un `error` non è mai un successo: dichiaralo nel verdetto.
