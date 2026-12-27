# Da SQL Server a PostgreSQL

Solo ciò che cambia il comportamento, con un caso di prova per ogni riga. Le conversioni di sintassi le suggerisce `sql-dialect-scan.py --dialect mssql`. I casi non sono stati eseguiti durante la scrittura di questa scheda: eseguili sulle versioni del progetto, su entrambi i motori, e correggi la scheda se qualcosa non torna.

## Tipi

| SQL Server | PostgreSQL | Attenzione |
|---|---|---|
| `NVARCHAR(n)`, `NVARCHAR(MAX)` | `varchar(n)`, `text` | `n` conta coppie di byte: un'emoji ne vale due |
| `VARCHAR(n)` | `varchar(n)` | è nella codifica della collation: converti in UTF-8 e controlla gli accenti |
| `BIT` | `boolean` | il codice che somma o confronta con `1` va cambiato |
| `TINYINT` | `smallint` con `CHECK (x BETWEEN 0 AND 255)` | |
| `DATETIME` | `timestamp(3)` | arrotonda a 0, 3 e 7 millesimi |
| `DATETIME2(7)` | `timestamp(6)` | si perde l'ultima cifra |
| `DATETIMEOFFSET` | `timestamptz` | lo scarto originale si perde |
| `MONEY` | `numeric(19,4)` | non il `money` di PostgreSQL |
| `UNIQUEIDENTIFIER` | `uuid` | si legge in minuscolo; l'ordinamento è diverso |
| `ROWVERSION` | contatore con trigger, o `xmin` | chi lo usa per la concorrenza ottimistica va adattato |

## Comportamento

| Differenza | SQL Server | PostgreSQL | Caso di prova |
|---|---|---|---|
| Maiuscole nei confronti | con la collation usuale (`_CI_`) non contano | contano | cerca `ROSSI` con in tabella `Rossi`; collation non deterministica, `citext` o indice su `lower(x)` |
| `UNIQUE` su testo | `Rossi` e `rossi` sono doppioni | sono diversi | inserisci entrambi |
| Spazi finali | `'a' = 'a '` è vero | è falso | chiave con uno spazio in fondo |
| `UNIQUE` con NULL | un solo NULL ammesso | quanti si vuole | due NULL; da PostgreSQL 15 `NULLS NOT DISTINCT` |
| Posizione dei NULL | per primi in ordine crescente | per ultimi | elenco paginato; `NULLS FIRST` |
| Conversione di `''` | `CAST('' AS INT)` è `0`, a data è il 1900-01-01 | errore | importazione di campi vuoti |
| Conversioni implicite | testo e numero si confrontano | errore tra tipi diversi | parametro passato come testo |
| `ISNULL(a, b)` | tronca al tipo di `a` | `COALESCE` non tronca | `a varchar(3)` NULL, `b` di 10 lettere |
| `PATINDEX` | modello di `LIKE`: `%`, `_`, `[0-9]` | `regexp_instr` vuole un'espressione regolare | `PATINDEX('%[0-9]%', x)` diventa `regexp_instr(x, '[0-9]')`: il modello si riscrive |
| `LEN` | non conta gli spazi finali | `length` li conta | `'ab  '` |
| `DATEDIFF(year, ...)` | conta i confini attraversati | una differenza è una durata | 31 dicembre e 1 gennaio: 1 e 0 |
| `DATEPART(weekday)` | dipende da `DATEFIRST` e dalla lingua | `dow` va da 0, domenica | una data nota per ogni giorno |
| Letture e scritture | chi legge può aspettare chi scrive | chi legge non aspetta e vede la versione precedente | due sessioni; dove il codice contava sul blocco serve `FOR UPDATE` |
| Errore in una transazione | senza `XACT_ABORT` spesso continua | blocca tutta la transazione | secondo `INSERT` con chiave doppia, poi `COMMIT` |
| Transazioni annidate | `@@TRANCOUNT` | non esistono | procedura che apre una transazione già aperta; `SAVEPOINT` |
| `UPDATE ... FROM` | la tabella si ripete in `FROM` | ripeterla la unisce a sé stessa | conta le righe aggiornate |

## Procedure e trigger

| SQL Server | PostgreSQL |
|---|---|
| Procedura che restituisce righe | funzione `RETURNS TABLE`, o cursore: cambia anche chi la chiama |
| Più insiemi di righe da una chiamata | nessun equivalente diretto: più funzioni |
| Trigger con `INSERTED` e `DELETED` | trigger `FOR EACH STATEMENT` con tabelle di transizione, o `FOR EACH ROW` con `NEW` e `OLD` |
| `TRY ... CATCH` | `BEGIN ... EXCEPTION`: ciò che il blocco ha fatto si annulla, e dentro non si può fare `COMMIT` |
| `#tabella` | `CREATE TEMP TABLE`: vive fino alla fine della sessione, non della procedura; `ON COMMIT DROP` |
| `NOLOCK` | si toglie: letture sporche non ne esistono |

## Dopo il caricamento

- Identità: `setval` al massimo della colonna, poi un inserimento di prova.
- Script da Management Studio: salvali in UTF-8 prima dei controlli.
- Cerca doppioni a meno di maiuscole e spazi finali **prima** di decidere la collation.
