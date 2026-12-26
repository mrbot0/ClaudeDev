# SQL Server

Da leggere solo se il database del progetto è SQL Server o Azure SQL. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Transazioni e blocchi di comandi

- Le modifiche di schema stanno in transazione, ma un errore da solo non sempre la annulla. Ogni script comincia con `SET XACT_ABORT ON;`.
- `GO` non è SQL: lo interpreta il client (`sqlcmd`, SSMS) e separa i blocchi. Un programma che manda lo script intero al server riceve un errore. Le variabili non passano da un blocco all'altro.
- `CREATE PROCEDURE`, `CREATE VIEW` e `CREATE TRIGGER` devono essere il primo comando del blocco.
- Aggiungere una colonna e usarla nello stesso blocco fallisce in compilazione: separa con `GO`.
- Chiudi ogni istruzione con `;`. `WITH` di una CTE e `MERGE` lo richiedono.

## Indici

Sbagliato: `CREATE INDEX i_cliente ON dbo.ordini (cliente_id);` blocca le scritture durante la costruzione.

Giusto: `CREATE INDEX i_cliente ON dbo.ordini (cliente_id) WITH (ONLINE = ON);`

`ONLINE = ON` esiste in Enterprise e in Azure SQL, non in Standard: controlla l'edizione della produzione, non quella del tuo ambiente. In Standard serve una finestra di manutenzione, da dichiarare nel report.

## Colonne e vincoli

- Dai sempre un nome ai vincoli. Un default senza nome ne riceve uno casuale, diverso in ogni ambiente, e il ritorno indietro non sa che cosa eliminare.

Sbagliato: `ALTER TABLE dbo.ordini ADD stato int NOT NULL DEFAULT 0;`

Giusto: `ALTER TABLE dbo.ordini ADD stato int NOT NULL CONSTRAINT df_ordini_stato DEFAULT 0;`

- `ADD ... NOT NULL` con un default è immediato solo in Enterprise (dal 2012) e solo se il default è uguale per tutte le righe, come `0` o `GETUTCDATE()`. Nelle altre edizioni aggiorna tutte le righe con la tabella bloccata.
- `NEWID()` e `NEWSEQUENTIALID()` danno un valore diverso per riga: l'aggiunta è sempre fuori linea, con un blocco `Sch-M` che ferma anche le letture. Aggiungi la colonna annullabile e riempi a lotti.
- `ALTER COLUMN` riscrive la definizione: se ometti `NOT NULL` la colonna diventa annullabile. Ripeti sempre tipo e nullabilità.
- Una colonna con default, indice o vincolo non si elimina finché questi esistono: eliminali prima, nella stessa migrazione.
- Vincolo su una tabella con righe: aggiungilo con `WITH NOCHECK`, correggi i dati, poi convalidalo. Senza l'ultimo passo il vincolo resta non attendibile e l'ottimizzatore lo ignora.

```sql
ALTER TABLE dbo.ordini WITH CHECK CHECK CONSTRAINT fk_ordini_clienti;
```

- `sp_rename` non aggiorna viste, procedure e codice che usano il vecchio nome: usa espandi e contrai.

## Riempimento a lotti

```sql
DECLARE @n int = 1;
WHILE @n > 0
BEGIN
  UPDATE TOP (4000) dbo.ordini SET totale_cent = totale * 100 WHERE totale_cent IS NULL;
  SET @n = @@ROWCOUNT;
END;
```

Lotti sotto le 5000 righe circa: oltre, i blocchi di riga possono diventare un blocco di tabella. Il ciclo termina solo se ogni lotto rende falsa la condizione: qui `totale` non deve essere nullo.

## Upsert

`MERGE` senza `WITH (HOLDLOCK)` può inserire doppioni se due sessioni lavorano insieme. `WHEN NOT MATCHED BY SOURCE THEN DELETE` elimina tutto ciò che manca nella fonte: con un carico parziale svuota la tabella.

## Tipi

`datetime2` o `datetimeoffset`, non `datetime`; `decimal` per gli importi, non `float` né `money`; `nvarchar` per il testo.
