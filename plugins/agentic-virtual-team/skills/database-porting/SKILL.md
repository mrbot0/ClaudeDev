---
name: database-porting
description: Database porting method of the Agentic Virtual Team - declared type map, SQL dialect conversion, stored procedures, collation and time zones, data migration strategy chosen with the user - with per-pair references towards PostgreSQL, a dialect scan, a schema comparison and an offline check of migrated data by row counts, order-independent checksums and differing rows.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# database-porting

## Quando usare questa skill

Quando un progetto cambia database, o quando un modulo da portare contiene SQL specifico di un motore. La precarica `DatabasePorting`. Le migrazioni dentro lo stesso motore seguono `data-engineering`.

Il comportamento si conserva, anche nei bug. Mai dati o database di produzione: si lavora su un database di prova con dati generati, o anonimizzati e approvati dall'utente.

## Ordine del lavoro

1. **Inventario**: schema, query, procedure, trigger, viste, lavori pianificati, utenti e permessi. `sql-dialect-scan.py` sui file `.sql`; `Grep` per l'SQL dentro il codice.
2. **Mappa dei tipi**: un file YAML nel progetto, approvato prima di convertire. È la fonte per lo schema e per la verifica.
3. **Schema** di destinazione, poi `schema-diff.py`.
4. **Query e procedure**, con un test per ognuna: stesso ingresso, stesse righe, stesso ordine se è promesso.
5. **Migrazione dei dati**, provata su un database di prova.
6. **Verifica** con `data-verify.py`. Indici e statistiche si creano dopo il caricamento.

## Mappa dei tipi

```yaml
source: oracle        # oracle, mssql, mysql, db2, postgres, sqlite
target: postgres
types:
  VARCHAR2(n CHAR): varchar(n)
  NUMBER(p,s): numeric(p,s)
  NUMBER(10,0): bigint              # una voce precisa vince su quella con i segnaposto
  DATE: timestamp(0)
  ENUM('a','b'): text               # `ENUM(...)` vale per tutti, ma perde i valori
expressions:                        # facoltativa: espressioni diverse, provate uguali
  SYSDATE: date_trunc('second', LOCALTIMESTAMP)
  clienti.attivo: {"'S'": "true"}   # un valore scritto vale solo per la sua colonna
```

- Una lettera minuscola sola (`n`, `p`, `s`) vale per un numero qualunque. Vince la voce con meno segnaposto.
- Decidi con i **dati**, non con il nome: `NUMBER` senza precisione può contenere interi, importi o identificativi. Guarda massimo, scala e valori fuori formato.
- Più tipi ammessi si scrivono in un elenco: `[integer, bigint]`.
- Un segnaposto che sparisce (`NUMBER(p,s): integer`) è `TYPE_LOSSY` con `not_run`, salvo che il tipo concreto ci stia. Si chiude con una voce per il tipo esatto, scritta dopo aver guardato i dati.
- In `expressions` va solo ciò che un test ha mostrato uguale: valori predefiniti, `CHECK`, `COLLATE` (da MySQL: `COLLATE utf8mb4_0900_bin: COLLATE "C"`). Una coppia di espressioni vale in tutto lo schema. Un valore scritto (`0`, `'S'`, `true`) si dichiara solo per una colonna, con `tabella.colonna: {partenza: destinazione}`; un testo SQL vuole i suoi apici. Lo script elenca dove ha usato ogni coppia, fino a 20 colonne o tabelle, e le coppie mai usate.
- Un tipo che perde il limite, l'ora o il fuso (`NUMBER: integer`, `CLOB: varchar(10)`, `DATE` di Oracle in `date`) resta un avviso `TYPE_LOSSY` anche se la mappa lo dichiara: guarda i dati e scrivilo nel report.
- Un tipo senza voce è `TYPE_MISMATCH`. Aggiungi la voce dopo aver deciso, non per far tacere lo script.

## Differenze che cambiano i risultati

| Area | Domanda da farsi |
|---|---|
| NULL e testo vuoto | il motore di partenza li distingue? (Oracle no) |
| Confronti di testo | maiuscole, accenti e spazi finali contano? Una `UNIQUE` che prima bloccava `Rossi`/`rossi` ora li accetta? |
| Ordinamento | dove finiscono i NULL e gli accenti? Senza `ORDER BY` nessun ordine è promesso |
| Date e fusi | il tipo contiene l'ora? È salvato in UTC o in ora locale? Quanti decimali di secondo? |
| Numeri | divisione tra interi, arrotondamento, superamento del limite: errore o taglio silenzioso? |
| Conversioni implicite | `'10' = 10` funzionava: ora è un errore, o confronta come testo? |
| Transazioni | livello di isolamento predefinito; un errore annulla l'istruzione o tutta la transazione? Il DDL fa un `COMMIT`? |
| Sequenze e identità | dopo il caricamento il contatore riparte da dove deve? |
| Nomi | le virgolette rendono i nomi sensibili alle maiuscole: sceglierle una volta per tutte |

Ogni riga che riguarda il progetto diventa un caso di prova.

## Procedure memorizzate

- Prima un test di caratterizzazione sul motore di partenza: ingressi, righe, parametri d'uscita, errori, effetti sulle tabelle.
- Converti a parità di logica. Spostare la logica nell'applicazione è una scelta di architettura: serve l'approvazione dell'utente.
- Attenzione a cursori, `COMMIT` dentro la procedura, gestione degli errori riga per riga, SQL composto a pezzi, trigger che dipendono dall'ordine.
- Una procedura che nessuno chiama non si elimina: si segnala, con la prova cercata.

## Strategia di migrazione dei dati

La sceglie l'utente, e si registra come decisione "tramite il manager".

| | A lotti con fermo | Doppia scrittura e sincronizzazione |
|---|---|---|
| Quando | c'è una finestra di inattività più lunga della prova cronometrata, con margine | il servizio non si può fermare |
| Costo | basso | alto: due scritture, riconciliazione, codice temporaneo |
| Rischio principale | la finestra non basta | i due database divergono senza che nessuno lo veda |
| Ritorno indietro | si riaccende il vecchio | si torna a leggere dal vecchio, che è ancora aggiornato |

In entrambi i casi: lotti per intervallo di chiave, ripartibili senza duplicare; vincoli verificati alla fine; tempi misurati su una prova con volumi realistici; criterio di rinuncia scritto prima di cominciare. In produzione si va solo con la procedura di rilascio e l'approvazione.

## Esportare per la verifica

`data-verify.py` non si collega ai database. Esporti tu, dal database di prova, con il comando del progetto: un file `<tabella>.csv` per tabella, UTF-8, separatore virgola, intestazione.

- Il confronto è sul testo esatto. Fissa nella query di esportazione, da **entrambe** le parti, lo stesso formato: date ISO con gli stessi decimali e in UTC, numeri con la stessa scala, booleani `0`/`1`, binari in esadecimale.
- Applica alla query di partenza le trasformazioni approvate (per esempio Oracle: testo vuoto uguale a NULL), non modificare i file dopo.
- Forma consigliata: tutti i valori tra virgolette, i NULL come campo vuoto senza virgolette, e `--null ''`. In PostgreSQL: `\copy (SELECT id, nome FROM clienti) TO 'clienti.csv' WITH (FORMAT csv, HEADER, FORCE_QUOTE *)`. Così un NULL e un testo vuoto si distinguono sempre, anche se la tabella ha solo gli uni o solo gli altri.
- Prova il comando su una tabella piccola con un NULL e un testo vuoto: devono uscire vuoto e `""`. Alcuni strumenti scrivono `""` anche per NULL (in Python `csv.QUOTE_ALL`; `QUOTE_NOTNULL` va bene): lo script non può distinguerli e, se in un file vede `""` e nessun NULL, avvisa con `NULL_NOT_PROVEN`. Il `pass` vale solo dopo aver contato i NULL delle colonne indicate sul database di partenza: devono essere zero.
- Se non puoi mettere le virgolette ovunque, usa un testo che non compare nei dati e indicalo con `--null '\N'`: `\N` è NULL, `"\N"` è testo.
- Le esportazioni sono dati: stanno fuori dal controllo di versione e si eliminano alla fine, se l'utente è d'accordo.

## Quando NON segnalare

- Un avviso di `sql-dialect-scan.py` su SQL **già convertito**, se il significato in PostgreSQL è quello voluto (`DATE` per una data senza ora).
- `SCHEMA_EXTRA` per una colonna o un vincolo che la mappa o una decisione prevedono: citala nel report.
- Un `CHECK` o un valore predefinito riscritto, se un test mostra che è equivalente: dichiaralo in `expressions`.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/database-porting/scripts/sql-dialect-scan.py" --root "${CLAUDE_PROJECT_DIR}" --path <cartella> --dialect <oracle|mssql|mysql|db2> [--converted]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/database-porting/scripts/schema-diff.py" --root "${CLAUDE_PROJECT_DIR}" --source <partenza.sql> --target <destinazione.sql> --type-map <mappa.yaml>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/database-porting/scripts/data-verify.py" --root "${CLAUDE_PROJECT_DIR}" --source <file o cartella> --target <file o cartella> --tables clienti,ordini --key clienti=id --null ''
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/data-engineering/scripts/migration-dryrun.py" --root "${CLAUDE_PROJECT_DIR}" --target <ambiente di prova>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `sql-dialect-scan.py --path P --dialect D [--converted]` | costrutti del dialetto `D` nei file `.sql`, con la conversione per PostgreSQL | `DIALECT_CONSTRUCT` (`fail`; avviso se si scrive uguale ma significa altro), `SQL_UNREADABLE` (`fail`); `DYNAMIC_SQL`, `SQL_UNCHECKED`, `FILE_SKIPPED`, `WALK_TRUNCATED`, `NO_SQL_STATEMENTS` (avvisi, `not_run`) |
| `schema-diff.py --source S --target T --type-map M` | colonne, tipi e vincoli dei due schemi | `TYPE_MISMATCH`, `COLUMN_MISSING`, `CONSTRAINT_MISSING`, `SQL_UNREADABLE`, `INPUT_INVALID` (`fail`); `TYPE_LOSSY`, `SQL_UNCHECKED` (avvisi, `not_run` se qualcosa non è stato letto o giudicato); `SCHEMA_EXTRA`, `EXPRESSION_DECLARED`, `EXPRESSION_UNUSED` (avvisi); `NO_SQL_STATEMENTS` (avviso, `not_run`) |
| `data-verify.py --source A --target B --tables T` | gli stessi dati in due file SQLite o in due cartelle CSV | `ROW_COUNT_MISMATCH`, `CHECKSUM_MISMATCH`, `SAMPLE_MISMATCH`, `COLUMN_MISSING`, `INPUT_INVALID`, `INPUT_NOT_FOUND`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `SCHEMA_EXTRA`, `KEY_DUPLICATE`, `SAMPLE_INCOMPLETE`, `TABLES_NOT_COMPARED` (avvisi); `NULL_NOT_PROVEN` (avviso: conta i NULL sul database di partenza); `NULL_AMBIGUOUS`, `COLUMN_NOT_COMPARED` (colonne SQLite calcolate a ogni lettura) (avvisi, `not_run`); `TABLE_EMPTY` (avviso; `not_run` se sono tutte vuote) |

**`sql-dialect-scan.py`**
- Eseguilo due volte: sull'SQL di partenza per l'inventario; su quello convertito con `--converted`, che lo legge come PostgreSQL, corpi `$$` compresi. Lì un errore è un costrutto rimasto; un avviso è SQL valido che può voler dire altro (`regexp_like`, `greatest`): controllalo uno per uno.
- Legge solo i `.sql` in UTF-8: gli script salvati da SQL Server Management Studio sono spesso UTF-16, convertili prima. Se nella cartella ci sono altri file di codice l'esito è `not_run`: indica la cartella dei soli `.sql`.
- L'elenco dei costrutti è finito: `pass` vuol dire "nessuno di quelli noti", non "SQL valido". La prova è eseguirlo sulla destinazione.

**`schema-diff.py`**
- Legge `CREATE TABLE`, `ALTER TABLE ... ADD` e, come le scrive `pg_dump`, identità e sequenze di una colonna. Tieni le tabelle in un file a parte: indici, viste, trigger e altre sequenze danno `not_run`, e si controllano a mano. Dopo un altro `ALTER` su una tabella, ciò che lì risulta mancante è un avviso con `not_run`. `GENERATED ALWAYS` che diventa `BY DEFAULT` è un avviso `CONSTRAINT_MISSING`: scrivi nel report se è voluto. Un `CREATE UNIQUE INDEX` è un vincolo: scrivilo come `UNIQUE` nella tabella, o verificalo tu.
- Per MySQL esporta con `mysqldump --no-data --skip-add-drop-table`: un `DROP TABLE` nel file dà `not_run`.
- I nomi si confrontano senza schema e senza maiuscole; un tipo di un altro schema, invece, si scrive con lo schema (`public.stato`). Una colonna rinominata risulta assente: dichiaralo nel report.
- Due letterali diversi in un valore predefinito sono `CONSTRAINT_MISSING`. Espressioni, `CHECK`, `COLLATE` e valori con un cast a un tipo diverso da quello della colonna (`'-1'::integer` su `bigint`) danno `not_run`: prova che sono uguali e dichiarali in `expressions`. Due testi identici valgono come uguali, anche se i motori li calcolano in modo diverso (`a/2`).
- Non confronta commenti, indici non univoci, contatori già avanzati, codifica e collation predefinite: del database e della tabella, se il file non le scrive (`DEFAULT CHARSET` senza `COLLATE`).

**`data-verify.py`**
- SQLite si apre in sola lettura. Se accanto c'è un file `-wal` o `-journal` non vuoto lo script si ferma: chiudi il programma che lo usa. Un `-journal` con l'intestazione azzerata (`journal_mode=PERSIST`) va bene.
- `NULL_AMBIGUOUS` vuol dire che un file non prova come sono scritti i NULL: riesporta nella forma consigliata. Con `--null ''` la prova è che ogni campo non vuoto sia tra virgolette, o che si vedano sia NULL sia testi vuoti; vale per ogni file. Una tabella con soli campi vuoti non prova nulla.
- L'ordine di righe e colonne non conta; i duplicati sì. I valori non si mostrano mai; la chiave si mostra solo se è un numero corto o un UUID, altrimenti usa il numero di riga.
- Con `--key` (con SQLite basta la chiave primaria) elenca fino a `--sample` righe diverse, 20 se non indicato. Senza chiave dice solo quale tabella è diversa.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.

## Riferimenti

Carica solo quello della coppia in uso.

- `references/oracle-postgres.md`
- `references/mssql-postgres.md`
- `references/mysql-postgres.md`
- `references/db2-postgres.md`
- `references/generic-pair.md` per ogni altra coppia
