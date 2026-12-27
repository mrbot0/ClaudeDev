# Da MySQL o MariaDB a PostgreSQL

Solo ciò che cambia il comportamento, con un caso di prova per ogni riga. Le conversioni di sintassi le suggerisce `sql-dialect-scan.py --dialect mysql`. I casi non sono stati eseguiti durante la scrittura di questa scheda: eseguili sulle versioni del progetto, su entrambi i motori, e correggi la scheda se qualcosa non torna.

Prima di tutto leggi `SELECT @@sql_mode`: decide troncamenti, date a zero, divisioni per zero e `GROUP BY`. Senza modalità rigorosa i dati contengono quasi sempre valori che PostgreSQL rifiuta.

## Tipi

| MySQL | PostgreSQL | Attenzione |
|---|---|---|
| `TINYINT(1)` | `boolean` | può contenere 2 o -1: controlla i dati |
| `INT UNSIGNED`, `BIGINT UNSIGNED` | `bigint`, `numeric(20,0)` | con `CHECK (x >= 0)` |
| `DATETIME` | `timestamp(p)` | nessun fuso; senza `p` MySQL tiene solo i secondi |
| `TIMESTAMP` | `timestamptz` | salvato in UTC, mostrato nel fuso della sessione |
| `ENUM` | tipo `ENUM`, o `text` con `CHECK` | fuori dalla modalità rigorosa contiene anche `''` |
| `SET` | tabella collegata, o `text[]` | |
| `DOUBLE`, `FLOAT` | `double precision`, `real` | |
| `JSON` | `jsonb` | l'ordine delle chiavi non è garantito, né in MySQL né in `jsonb`; in MariaDB è testo e l'ordine resta |
| `utf8` | UTF-8 | è a 3 byte: emoji già perse o rifiutate |

## Comportamento

| Differenza | MySQL | PostgreSQL | Caso di prova |
|---|---|---|---|
| Maiuscole e accenti | con le collation `_ci` e `_ai_ci` non contano | contano | cerca `perche` con in tabella `Perché` |
| Spazi finali | con le collation `PAD SPACE` (tutte prima di `utf8mb4_0900_*`) `'a' = 'a '` è vero | falso | `PAD_ATTRIBUTE` in `information_schema.COLLATIONS`; una `UNIQUE` con `'a'` e `'a '` |
| `UNIQUE` su testo | `Rossi` e `rossi` sono doppioni | sono diversi | inserisci entrambi |
| Posizione dei NULL | per primi in ordine crescente | per ultimi | elenco paginato; `NULLS FIRST` |
| Divisione tra interi | `1/2` è `0.5000` | è `0` | media calcolata a mano |
| Divisione per zero | NULL in lettura | errore | `SELECT a/b` con `b = 0`; `NULLIF(b, 0)` |
| `\|\|` | è OR, salvo `PIPES_AS_CONCAT` | concatena | ogni query che lo usa |
| `GREATEST`, `LEAST` | un NULL rende NULL | i NULL si saltano | `GREATEST(1, NULL)` |
| `REGEXP_REPLACE` | sostituisce tutte le occorrenze | solo la prima, senza l'opzione `g` | testo con due occorrenze |
| `CONCAT` con NULL | NULL | salta il NULL | nome con secondo nome NULL |
| Testo e numeri | `'abc' = 0` è vero | errore | filtro su una colonna testo con un numero |
| Troncamento | silenzioso fuori dalla modalità rigorosa | errore | testo più lungo della colonna |
| Date a zero | `0000-00-00` può esistere | rifiutata | `SELECT count(*)` di queste date: decidi NULL o altro con l'utente |
| `GROUP BY` | colonne non raggruppate ammesse senza `ONLY_FULL_GROUP_BY` | errore | quale riga sceglieva? Va reso esplicito |
| `UPDATE t SET a = b, b = a` | da sinistra a destra: `b` prende il nuovo `a` | usa i valori vecchi | scambio di due colonne |
| Isolamento predefinito | `REPEATABLE READ` | `READ COMMITTED` | due letture nella stessa transazione con una scrittura in mezzo |
| Errore in una transazione | annulla la sola istruzione | blocca tutta la transazione | chiave doppia, poi `COMMIT`; `SAVEPOINT` |
| DDL | conferma la transazione | fa parte della transazione | `INSERT`, `CREATE TABLE`, `ROLLBACK` |
| `REPLACE INTO` | cancella e reinserisce: scattano i `DELETE` a cascata | `ON CONFLICT DO UPDATE` aggiorna | riga con figli collegati |
| `INSERT IGNORE` | nasconde anche altri errori | `DO NOTHING` solo i conflitti | valore non valido |
| `GROUP_CONCAT` | tronca a `group_concat_max_len`: 1024 byte in MySQL, 1M nelle MariaDB recenti | `string_agg` non tronca | gruppo con molti elementi: il risultato troncato era un bug |
| Nomi delle tabelle | dipendono dal sistema (`lower_case_table_names`) | in minuscolo senza virgolette | codice con maiuscole miste |

Nelle procedure, un blocco con un gestore di errori diventa `BEGIN ... EXCEPTION`: lì dentro PostgreSQL non permette `COMMIT` né `ROLLBACK`.

## Dati da controllare prima

- Righe orfane: le tabelle MyISAM non applicano le chiavi esterne.
- `TINYINT(1)` con valori diversi da 0 e 1, `ENUM` vuoti, date a zero o impossibili.
- Testo in una colonna `latin1` che contiene in realtà UTF-8: si vede `Ã¨` al posto di `è`.

## Dopo il caricamento

- Identità: `setval` al massimo della colonna, poi un inserimento di prova. Un valore `0` in una colonna `AUTO_INCREMENT` è un caso a parte: cercalo.
- `ON UPDATE CURRENT_TIMESTAMP` diventa un trigger: prova che un `UPDATE` cambi la data e che uno senza modifiche si comporti come prima (MySQL non la cambia).
- Esporta le date con la sessione in UTC da entrambe le parti.
