# PostgreSQL

Da leggere solo se il database del progetto è PostgreSQL. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Blocchi

Quasi ogni `ALTER TABLE` prende `ACCESS EXCLUSIVE`, che ferma anche le letture. Se aspetta una transazione lunga, tutte le richieste successive si accodano dietro. Metti sempre un limite all'attesa e riprova:

```sql
SET lock_timeout = '5s';
ALTER TABLE ordini ADD COLUMN note text;
```

## Indici

Sbagliato: `CREATE INDEX i_ordini_cliente ON ordini (cliente_id);` blocca le scritture per tutta la costruzione.

Giusto: `CREATE INDEX CONCURRENTLY i_ordini_cliente ON ordini (cliente_id);`

- `CONCURRENTLY` non può stare in una transazione. Con Alembic: `with op.get_context().autocommit_block():`; con Django: `atomic = False` e `AddIndexConcurrently`.
- Se fallisce lascia un indice non valido, che pesa sulle scritture e non si usa: cercalo con `SELECT indexrelid::regclass FROM pg_index WHERE NOT indisvalid;`, eliminalo con `DROP INDEX CONCURRENTLY` e riprova.
- Vincolo unico senza blocco lungo: prima `CREATE UNIQUE INDEX CONCURRENTLY`, poi `ADD CONSTRAINT ... UNIQUE USING INDEX`.

## Colonne e vincoli

- `ADD COLUMN ... DEFAULT <costante>` non riscrive la tabella (dalla versione 11). Un default volatile, come `gen_random_uuid()` o `clock_timestamp()`, la riscrive: aggiungi la colonna senza default e riempi a lotti. La riscrivono anche una colonna `serial`, `IDENTITY` o `GENERATED ... STORED`.
- Cambiare tipo di norma riscrive la tabella e gli indici. Eccezioni utili: allargare un `varchar(n)` o passare da `varchar` a `text`.
- Chiave esterna o `CHECK` su una tabella con righe, in due migrazioni separate: la prima vale per le righe nuove, la seconda controlla le vecchie senza fermare letture e scritture.

```sql
ALTER TABLE ordini ADD CONSTRAINT fk_cliente
  FOREIGN KEY (cliente_id) REFERENCES clienti (id) NOT VALID;
-- migrazione successiva
ALTER TABLE ordini VALIDATE CONSTRAINT fk_cliente;
```

- `SET NOT NULL` legge tutta la tabella con il blocco esclusivo. Dalla versione 12 salta la lettura se un `CHECK (c IS NOT NULL)` è già convalidato: aggiungilo `NOT VALID`, convalidalo, poi `SET NOT NULL` e togli il `CHECK`. `migration-safety.py` segnala comunque `SET NOT NULL`: spiega nel report che il vincolo c'è già.

## Riempimento a lotti

```sql
UPDATE ordini SET totale_cent = round(totale * 100)
WHERE id > :ultimo AND id <= :ultimo + 5000 AND totale_cent IS NULL;
```

Un lotto per transazione, avanzando sulla chiave primaria. Un unico `UPDATE` di tutta la tabella tiene i blocchi di riga fino alla fine e raddoppia lo spazio occupato.

## Upsert

`INSERT ... ON CONFLICT (chiave) DO UPDATE SET c = EXCLUDED.c` richiede un indice unico sulla chiave. Se lo stesso comando contiene due righe con la stessa chiave dà errore: togli prima i doppioni.

## Tipi

- `timestamptz` per gli istanti, mai `timestamp` senza fuso; `numeric` per gli importi; `bigint` per le chiavi.
- Lo schema si modifica in transazione: una migrazione fallita torna indietro da sola, tranne ciò che usa `CONCURRENTLY`.
