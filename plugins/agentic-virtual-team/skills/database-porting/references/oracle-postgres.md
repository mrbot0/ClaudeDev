# Da Oracle a PostgreSQL

Solo ciò che cambia il comportamento, con un caso di prova per ogni riga. Le conversioni di sintassi le suggerisce `sql-dialect-scan.py --dialect oracle`. I casi non sono stati eseguiti durante la scrittura di questa scheda: eseguili sulle versioni del progetto, su entrambi i motori, e correggi la scheda se qualcosa non torna.

## Tipi

| Oracle | PostgreSQL | Attenzione |
|---|---|---|
| `VARCHAR2(n)`, `VARCHAR2(n CHAR)` | `varchar(n)` | senza `CHAR` la lunghezza è di solito in byte (`NLS_LENGTH_SEMANTICS`): PostgreSQL conta caratteri |
| `NUMBER(p,0)` | `smallint`, `integer`, `bigint` o `numeric(p,0)` | `NUMBER(10,0)` arriva oltre il massimo di `integer`: guarda i dati |
| `NUMBER` | `numeric` | può contenere interi e decimali insieme |
| `NUMBER(p,-s)` | `numeric(p,-s)` da PostgreSQL 15 | prima serve arrotondare |
| `DATE` | `timestamp(0)` | contiene l'ora; `date` la butta via |
| `TIMESTAMP(9)` | `timestamp(6)` | si perdono i nanosecondi |
| `TIMESTAMP WITH TIME ZONE` | `timestamptz` | il fuso originale non resta: se serve, colonna a parte |
| `CLOB`, `BLOB`, `RAW` | `text`, `bytea`, `bytea` | al massimo 1 GB per valore |

## Comportamento

| Differenza | Oracle | PostgreSQL | Caso di prova |
|---|---|---|---|
| Testo vuoto | `''` è NULL | `''` è un valore | inserisci `''`, poi conta con `IS NULL`: 1 e 0 |
| Concatenazione | `'a' \|\| NULL` dà `a` | dà NULL | stampa un nome senza secondo nome; usa `concat` o `COALESCE` |
| Divisione tra interi | `1/2` è `0.5` | è `0` | percentuale calcolata su due colonne `integer` |
| `GREATEST`, `LEAST` | un NULL rende NULL | i NULL si saltano | `GREATEST(1, NULL)` |
| `ROWNUM` con `ORDER BY` | taglia prima di ordinare | `LIMIT` taglia dopo | la query originale restituisce davvero i primi? Se no, è un bug da conservare o da far approvare |
| Errore in una transazione | annulla la sola istruzione | blocca tutta la transazione | due `INSERT`, la seconda con chiave doppia, poi `COMMIT`: quante righe? Serve un `SAVEPOINT` |
| DDL | conferma la transazione | fa parte della transazione | `INSERT`, `CREATE TABLE`, `ROLLBACK`: la riga resta solo in Oracle |
| `SELECT ... INTO` senza righe | errore `NO_DATA_FOUND` | variabile a NULL, nessun errore | chiave assente; aggiungi `STRICT` |
| `SYSDATE` | cambia durante la transazione | `now()` è fermo all'inizio | due letture a un secondo di distanza; usa `clock_timestamp()` |
| `SYSDATE` ai secondi | taglia i decimali | `LOCALTIMESTAMP(0)` arrotonda: può dare il secondo dopo | `date_trunc('second', LOCALTIMESTAMP)`, letto a più di mezzo secondo |
| `REGEXP_REPLACE` | sostituisce tutte le occorrenze | solo la prima, senza l'opzione `g` | testo con due occorrenze |
| `UNIQUE (a, b)` | `(1, NULL)` due volte è un doppione | è ammesso | due righe uguali; da PostgreSQL 15 `NULLS NOT DISTINCT`, ma allora anche `(NULL, NULL)` è un doppione |
| Fine mese | `ADD_MONTHS('28-02', 1)` dà il 31 marzo | `+ interval '1 month'` dà il 28 | 28 febbraio di un anno non bisestile |
| `TO_DATE` | mantiene l'ora | dà un `date` | `TO_DATE('2024-01-02 10:30', ...)`; usa `to_timestamp` |
| `SUBSTR(x, 0)`, `SUBSTR(x, -3)` | posizione 1; dalla fine | contano in modo diverso | testo di 5 lettere; per la fine usa `right(x, 3)` |
| `DECODE(a, NULL, ...)` | due NULL sono uguali | `CASE a WHEN NULL` non è mai vero | riga con `a` NULL; usa `IS NOT DISTINCT FROM` |
| Nomi | in maiuscolo | in minuscolo | codice che legge le colonne per nome dal risultato |

## Procedure

| Oracle | PostgreSQL |
|---|---|
| Pacchetto | uno schema con funzioni; le variabili di pacchetto non esistono: parametri, o tabella temporanea |
| `EXCEPTION WHEN OTHERS THEN NULL` | si conserva, ma si segnala; il blocco annulla ciò che ha fatto fino all'errore |
| `COMMIT` in una procedura | solo in una `PROCEDURE` chiamata con `CALL` fuori da una transazione, e mai in un blocco con `EXCEPTION`: il gestore di errori va in un blocco interno senza `COMMIT` |
| Transazione autonoma | nessun equivalente diretto: `dblink`, o scelta di architettura |
| `BULK COLLECT`, `FORALL` | una sola istruzione su insiemi |
| `CONNECT BY` | `WITH RECURSIVE`: l'ordine tra fratelli va scritto, i cicli vanno fermati |

## Dopo il caricamento

- Sequenze: `setval` al massimo della colonna, poi un inserimento di prova.
- Esportazione di partenza con `''` e NULL uguali: decidi che cosa scrivere nella destinazione e mettilo nella query di esportazione.
- Fuso della sessione uguale da entrambe le parti (`ALTER SESSION SET TIME_ZONE`, `SET timezone`).
