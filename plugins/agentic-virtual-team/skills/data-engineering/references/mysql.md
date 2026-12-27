# MySQL e MariaDB

Da leggere solo se il database del progetto è MySQL o MariaDB. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro. Gli algoritmi citati valgono per InnoDB in MySQL 8; per MariaDB controlla la documentazione della versione in uso.

## Lo schema non torna indietro da solo

Ogni `CREATE`, `ALTER` o `DROP` conferma la transazione in corso. Una migrazione con tre modifiche che fallisce alla terza lascia le prime due. Quindi: **una modifica di schema per migrazione**, ognuna con il suo ritorno indietro.

## Dichiarare algoritmo e blocco

Senza clausole MySQL sceglie da solo, e può ripiegare su una copia della tabella che ferma le scritture. Con le clausole, se la modifica non è possibile senza blocco, il comando fallisce subito.

Sbagliato: `CREATE INDEX i_cliente ON ordini (cliente_id);`

Giusto: `ALTER TABLE ordini ADD INDEX i_cliente (cliente_id), ALGORITHM=INPLACE, LOCK=NONE;`

| Modifica | Algoritmo | Scritture durante la modifica |
|---|---|---|
| Aggiungere un indice secondario | `INPLACE` | sì |
| Aggiungere una colonna in fondo | `INSTANT` | sì |
| Allargare un `VARCHAR` restando entro 255 byte, o già oltre | `INPLACE` | sì |
| Allargare un `VARCHAR` da meno di 256 byte a 256 o più | `COPY` | no |
| Cambiare tipo | solo `COPY` | no |
| Rendere una colonna `NOT NULL` | `INPLACE`, ricostruisce la tabella | sì |
| Aggiungere una chiave esterna con `foreign_key_checks` attivo (il default) | solo `COPY` | no |
| Aggiungere una chiave esterna con `foreign_key_checks = OFF` | `INPLACE` | sì |
| Aggiungere un indice `FULLTEXT` o `SPATIAL` | `INPLACE` | no |
| `CONVERT TO CHARACTER SET` | `INPLACE`, ricostruisce se la codifica cambia | no |
| Aggiungere una colonna calcolata `STORED` | solo `COPY` | no |

- `LOCK` non si indica insieme a `ALGORITHM=INSTANT`: basta l'algoritmo.
- Con `foreign_key_checks = OFF` le righe esistenti non si controllano: prima cerca quelle senza padre, poi riattivalo nella stessa sessione.
- I byte contano, non i caratteri: con `utf8mb4` un `VARCHAR(64)` può già usare 256 byte.
- Anche una modifica istantanea aspetta le transazioni aperte sulla tabella e intanto accoda le altre: `SET SESSION lock_wait_timeout = 5;` prima di partire.
- Per una tabella grande che richiede `COPY` usa uno strumento in linea (`gh-ost`, `pt-online-schema-change`) o la via espandi e contrai.

## `MODIFY` e `CHANGE` riscrivono tutta la definizione

Sbagliato: `ALTER TABLE ordini MODIFY stato VARCHAR(40);` su una colonna `NOT NULL DEFAULT 'nuovo'`. La colonna perde `NOT NULL` e il default.

Giusto: `ALTER TABLE ordini MODIFY stato VARCHAR(40) NOT NULL DEFAULT 'nuovo';`

## Upsert e scritture

- `INSERT ... ON DUPLICATE KEY UPDATE` scatta su **qualsiasi** indice unico, non solo sulla chiave primaria: controlla quanti ne ha la tabella.
- `REPLACE INTO` elimina e reinserisce la riga: perde le colonne non indicate e attiva `ON DELETE CASCADE`. Non è un aggiornamento.
- Modalità SQL rigorosa (`STRICT_TRANS_TABLES`) sempre attiva: senza, i valori troppo lunghi si troncano con un semplice avviso.

## Tipi

- `utf8mb4`, mai `utf8` (al massimo 3 byte per carattere).
- `DECIMAL` per gli importi. `TIMESTAMP` arriva al 2038 e si converte con il fuso della sessione; `DATETIME` non conosce fusi: scrivi sempre in UTC.
