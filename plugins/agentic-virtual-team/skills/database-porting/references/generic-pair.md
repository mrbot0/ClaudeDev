# Coppia non prevista

Per le coppie senza una scheda, compresa ogni destinazione diversa da PostgreSQL. `sql-dialect-scan.py` suggerisce solo conversioni verso PostgreSQL: per un'altra destinazione usa il suo elenco come inventario e ignora i suggerimenti. `schema-diff.py` accetta `oracle`, `mssql`, `mysql`, `db2`, `postgres` e `sqlite`; per altri motori il confronto si fa a mano e si dichiara. `data-verify.py` vale per tutti, con esportazioni CSV.

## Come procedere

1. Annota versioni esatte, codifica, collation, fuso e modalità di compatibilità di **entrambi** i motori. Sono la prima causa di differenze.
2. Compila le due tabelle qui sotto con la documentazione ufficiale. Se non hai strumenti per leggerla chiedi "tramite il manager"; ciò che non hai verificato resta scritto come "da verificare".
3. Trasforma ogni riga in un caso di prova ed eseguilo su entrambi i motori. La riga vale quando hai visto i due risultati.
4. Proponi la scheda compilata come conoscenza riusabile, "tramite il manager".

## Tipi

Per ogni tipo **usato** nello schema, non per tutti quelli esistenti:

| Tipo di partenza | Minimo, massimo, scala nei dati | Tipo di destinazione | Che cosa si perde |
|---|---|---|---|
| | | | |

Controlla sempre: interi senza segno, decimali senza precisione, date con o senza ora, decimali di secondo, fuso, booleani, testo misurato in byte o in caratteri, binari, enumerazioni, JSON, identificativi universali, dimensione massima.

## Comportamento

| Area | Caso di prova minimo | Partenza | Destinazione |
|---|---|---|---|
| Testo vuoto | inserisci `''`, conta con `IS NULL` | | |
| Concatenazione con NULL | `'a'` unito a NULL | | |
| Maiuscole, accenti | cerca `perche` con in tabella `Perché` | | |
| Spazi finali | `'a' = 'a '` su testo variabile e fisso | | |
| `UNIQUE` | due NULL; `Rossi` e `rossi` | | |
| Posizione dei NULL | ordine crescente con un NULL | | |
| Ordine senza `ORDER BY` | il codice ci conta? | | |
| Divisione | `1/2`, `1/0` tra interi | | |
| Arrotondamento | `2.5` e `-2.5` a zero decimali | | |
| Superamento | valore oltre il massimo, testo troppo lungo | | |
| Conversione implicita | testo confrontato con un numero | | |
| Date | fine mese più un mese; differenza tra date; ora legale | | |
| Ora corrente | due letture nella stessa transazione | | |
| Isolamento | due letture con una scrittura in mezzo | | |
| Errore a metà | chiave doppia, poi `COMMIT` | | |
| DDL in transazione | `INSERT`, `CREATE TABLE`, `ROLLBACK` | | |
| Aggiornamento | `SET a = b, b = a` | | |
| Conflitti | upsert su una riga con figli collegati | | |
| Nomi | colonna letta dal codice con le maiuscole originali | | |

## Verso SQLite, o da SQLite

- Il tipo di una colonna è solo un suggerimento, salvo tabelle `STRICT`: una colonna `INTEGER` può contenere testo. Controlla con `typeof(colonna)`, colonna per colonna, prima di scegliere il tipo.
- Una colonna `INTEGER PRIMARY KEY` si numera da sola anche senza `AUTOINCREMENT`: nella destinazione serve un'identità.
- Date e booleani non hanno un tipo: guarda come li scrive il codice.
- Le chiavi esterne valgono solo con `PRAGMA foreign_keys = ON`: cerca le righe orfane.
- `data-verify.py` confronta anche il tipo del valore: `1` e `'1'` sono diversi.

## Prima di concludere

- Nessuna riga "da verificare" tra quelle che riguardano il progetto.
- Ogni differenza ha un caso di prova nel progetto, non solo in questa tabella.
- Differenze accettate dall'utente registrate, le altre risolte.
