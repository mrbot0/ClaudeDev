# Da Db2 a PostgreSQL

Solo ciò che cambia il comportamento, con un caso di prova per ogni riga. Le conversioni di sintassi le suggerisce `sql-dialect-scan.py --dialect db2`. I casi non sono stati eseguiti durante la scrittura di questa scheda: eseguili sulle versioni del progetto, su entrambi i motori, e correggi la scheda se qualcosa non torna.

Prima di tutto stabilisci quale Db2: LUW, z/OS o i (AS/400). Cambiano codifica, catalogo e funzioni. Su LUW controlla anche `DB2_COMPATIBILITY_VECTOR`: con la compatibilità Oracle il testo vuoto è NULL e `DATE` contiene l'ora, quindi vale anche `oracle-postgres.md`.

## Tipi

| Db2 | PostgreSQL | Attenzione |
|---|---|---|
| `VARCHAR(n)` | `varchar(n)` | `n` è di solito in byte: con gli accenti i caratteri sono meno |
| `CHAR(n) FOR BIT DATA` | `bytea` | sono byte, spesso chiavi o contatori |
| `GRAPHIC`, `VARGRAPHIC` | `char`, `varchar` | |
| `DECIMAL(p,s)` | `numeric(p,s)` | |
| `DECFLOAT` | `numeric` | arrotonda in modo diverso: vedi sotto |
| `TIMESTAMP(12)` | `timestamp(6)` | si perdono i decimali: se la colonna è una chiave possono nascere doppioni |
| `CLOB`, `DBCLOB`, `BLOB` | `text`, `text`, `bytea` | al massimo 1 GB per valore |
| `XML` | `xml` | le funzioni di interrogazione sono diverse |

## Comportamento

| Differenza | Db2 | PostgreSQL | Caso di prova |
|---|---|---|---|
| Differenza tra date | `d1 - d2` è una durata `AAAAMMGG`: tra 1 marzo e 31 gennaio 2023 dà `101` | dà i giorni: `29` | la coppia di date dell'esempio; attenzione al codice che divide per 100 |
| Spazi finali | `'a' = 'a '` è vero, anche per `VARCHAR` | falso per `varchar` e `text` | chiave riempita con spazi da un programma COBOL |
| Ordinamento | su z/OS e i è EBCDIC: lettere prima delle cifre, minuscole prima delle maiuscole | dipende dalla collation | elenco con `A1`, `a1`, `1A`; `COLLATE` esplicita dove l'ordine conta |
| Intervalli su testo | `BETWEEN 'A' AND 'Z'` in EBCDIC comprende altri caratteri | altro insieme | filtro per iniziale |
| `NOT NULL WITH DEFAULT` | valore implicito: `0`, spazi, data corrente | serve un `DEFAULT` scritto | inserimento senza la colonna |
| `UNIQUE INDEX` con NULL | un solo NULL ammesso | quanti si vuole | due NULL; da PostgreSQL 15 `NULLS NOT DISTINCT` |
| `CURRENT TIMESTAMP` | fermo nell'istruzione | `CURRENT_TIMESTAMP` è fermo nella transazione | due istruzioni nella stessa transazione; `statement_timestamp()` |
| `DECFLOAT` a metà | segue `CURRENT DECFLOAT ROUNDING MODE`, spesso alla cifra pari: leggilo | `numeric` si allontana da zero | `QUANTIZE(DECFLOAT(2.5), DECFLOAT(1))` e `round(2.5)`: 2 e 3. Non con `ROUND`, che a metà si allontana sempre da zero |
| `WITH UR` | legge dati non confermati | non esiste | il programma contava su quelle letture? |
| `CURRENT TIMEZONE` | uno scarto `DECIMAL(6,0)`: `10000` vuol dire un'ora | `extract(timezone FROM now())` dà secondi: `3600` | ora locale riportata in UTC, d'estate e d'inverno |
| `GREATEST`, `LEAST` | un NULL rende NULL | i NULL si saltano | `GREATEST(1, NULL)` |
| Isolamento | per istruzione (`WITH RR`, `WITH RS`) | per transazione | query con `WITH RR` in una transazione `CS` |
| Errore in una transazione | annulla la sola istruzione | blocca tutta la transazione | chiave doppia, poi `COMMIT`; `SAVEPOINT` |
| Nomi | in maiuscolo | in minuscolo | codice che legge le colonne per nome |

## Procedure e programmi

| Db2 | PostgreSQL |
|---|---|
| `DECLARE CONTINUE HANDLER` | nessun equivalente: un blocco `EXCEPTION` per istruzione, che non riprende da dove era e non può contenere `COMMIT` |
| `SQLCODE = 100` | `FOUND`, o `SELECT ... INTO STRICT` |
| Cursori `WITH HOLD` | esistono, con altri limiti: prova il `COMMIT` a metà lettura |
| SQL statico in COBOL | il piano non è più fissato prima: misura le query critiche |
| Procedura con insiemi di risultati | funzione `RETURNS TABLE`, o cursori |
| `SELECT ... FROM FINAL TABLE (INSERT ...)` | `INSERT ... RETURNING` |

## Dopo il caricamento

- Da z/OS o i: conversione da EBCDIC a UTF-8 fatta **una volta sola**, con attenzione ai campi binari e ai decimali impaccati dentro colonne di testo.
- Spazi finali: decidi con l'utente se toglierli, poi applica la stessa regola alla query di esportazione per la verifica.
- Identità e sequenze: `setval` al massimo della colonna, poi un inserimento di prova.
