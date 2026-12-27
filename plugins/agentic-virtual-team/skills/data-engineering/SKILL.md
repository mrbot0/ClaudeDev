---
name: data-engineering
description: Data method for Agentic Virtual Team developers - idempotent pipelines, reversible migrations in two steps for incompatible changes (expand, then contract) and data quality checks - with per-stack references, a migration dry run on a non-production environment and a check for destructive or locking SQL.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# data-engineering

## Quando usare questa skill

Quando implementi un task sui dati: pipeline, migrazioni di schema, qualità dei dati. La precarica `DataEngineer`. Il flusso del task (lettura, prenotazione dei file, test, report) è in `dev-tracking`; qui c'è il metodo per i dati.

## Pipeline idempotenti

Rieseguire lo stesso passo sullo stesso intervallo lascia gli stessi dati. È ciò che rende sicuri i nuovi tentativi e il ricalcolo del passato.

- L'intervallo da elaborare arriva come parametro. Mai `now()` o "ieri" calcolato dentro il passo: rieseguito domani darebbe altri dati.
- La scrittura sostituisce, non aggiunge: cancella e riscrive la partizione dell'intervallo in una sola transazione, oppure `MERGE`/upsert su una chiave naturale.
- Il segno di avanzamento (ultimo intervallo caricato) si salva nella stessa transazione dei dati, o dopo. Mai prima.
- I dati in ritardo si dichiarano: quanti giorni si ricalcolano a ogni esecuzione, e perché.

Sbagliato: `INSERT INTO vendite SELECT ... WHERE giorno = CURRENT_DATE - 1`. Un nuovo tentativo raddoppia le righe.

Giusto, con `:giorno` passato da chi pianifica e tutto in una transazione:

```sql
BEGIN;
DELETE FROM vendite WHERE giorno = :giorno;
INSERT INTO vendite SELECT ... WHERE giorno = :giorno;
COMMIT;
```

## Migrazioni reversibili: espandi, poi contrai

Durante un rilascio il codice vecchio e quello nuovo usano lo stesso schema. Una modifica incompatibile (rinomina, cambio di tipo, colonna tolta, vincolo nuovo) si divide in rilasci separati:

1. **Espandi**: aggiungi la struttura nuova accanto alla vecchia, senza vincoli che il codice vecchio violerebbe. Il codice nuovo scrive in entrambe.
2. **Riempi** i dati esistenti a lotti piccoli, ognuno nella sua transazione e ripetibile. Verifica che vecchio e nuovo coincidano.
3. **Sposta le letture** sulla struttura nuova; poi smetti di scrivere nella vecchia.
4. **Contrai**: in un rilascio successivo, quando nessuna versione in uso legge la vecchia, toglila.

| Modifica | Sbagliato | Giusto |
|---|---|---|
| Rinominare `nome` in `ragione_sociale` | `RENAME COLUMN` nello stesso rilascio del codice | colonna nuova, doppia scrittura, riempimento, letture, poi eliminazione |
| Colonna obbligatoria | `ADD COLUMN c int NOT NULL` su una tabella con righe | colonna facoltativa, riempimento, poi vincolo |
| Cambio di tipo | `ALTER COLUMN` che riscrive la tabella | colonna nuova del tipo giusto, poi come una rinomina |

Regole:
- Ogni migrazione ha il suo ritorno indietro. Se non può averlo (dati eliminati), scrivi nel report il piano di recupero: da quale copia si ripristina, come, in quanto tempo.
- Nessuna operazione distruttiva senza approvazione: chiudi con `NEEDS_CONTEXT` e descrivi che cosa si perde. Una migrazione già rilasciata non si modifica: se ne aggiunge una nuova.
- Schema e riempimento dei dati stanno in migrazioni diverse: il riempimento lungo non deve tenere blocchi sullo schema.

## Qualità dei dati

- I controlli girano nella pipeline, prima di pubblicare: chiave unica, campi obbligatori, valori ammessi, riferimenti esistenti, conteggio rispetto alla fonte, freschezza.
- Decidi per ogni controllo se ferma la pubblicazione o avvisa. Le righe scartate vanno in una tabella di scarto con il motivo: mai eliminate in silenzio.
- Date e ore in UTC con fuso esplicito; importi in decimali esatti, mai in virgola mobile.
- I dati personali non entrano nei log, nei messaggi d'errore né nei dati di prova.

## Riferimenti per stack

Carica solo il riferimento dello stack in uso, indicato da `project.yaml` o dal brief.

- PostgreSQL: `references/postgres.md`
- MySQL e MariaDB: `references/mysql.md`
- SQL Server: `references/sqlserver.md`
- dbt: `references/dbt.md`
- Airflow: `references/airflow.md`

Se lo stack non è nell'elenco, dillo nel report e segui i principi di questa skill.

## Script

Prima l'analisi del testo, poi la prova:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/data-engineering/scripts/migration-safety.py" --root "${CLAUDE_PROJECT_DIR}" <file1.sql> <file2.sql> [--dialect postgres|mysql|sqlserver]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/data-engineering/scripts/migration-dryrun.py" --root "${CLAUDE_PROJECT_DIR}" --target <ambiente>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `migration-safety.py F... [--dialect D]` | legge i file SQL e segnala ciò che perde dati, rompe il codice in uso o blocca le tabelle | `DESTRUCTIVE_OPERATION`, `LOCKING_OPERATION`, `SQL_UNREADABLE`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `DYNAMIC_SQL`, `SQL_UNCHECKED` (avvisi); `NO_SQL_STATEMENTS` (avviso; `not_run` se nessun file ha istruzioni) |
| `migration-dryrun.py --target A` | esegue `checks.migrations.apply`, poi `checks.migrations.rollback` sull'ambiente `A` | `MIGRATION_FAILED`, `ROLLBACK_FAILED`, `PRODUCTION_TARGET`, `TARGET_NOT_ALLOWED` (`fail`); `TOOL_TIMEOUT`, `TOOL_ERROR`, `CONFIG_INVALID`, `ARGS_INVALID` (`error`); `NO_CHECKS_CONFIGURED`, `TOOL_NOT_INSTALLED` (avviso, `not_run`) |

**`migration-safety.py`**
- Senza `--dialect` usa `stack.databases` di `project.yaml`; se manca o contiene altro, legge il file in tutti i dialetti e somma i rilievi. Un rilievo di una sola lettura lo dice: se il dialetto è un altro, indicalo.
- Preferisce un falso allarme a una distruzione non vista. Un rilievo che ritieni sicuro si spiega nel report, non si aggira riscrivendo l'SQL.
- `pass` vuol dire "nessun errore tra i controlli", non "migrazione sicura". Gli avvisi non cambiano l'esito: leggili tutti e scrivi nel report come li hai risolti.
- `DESTRUCTIVE_OPERATION`: eliminazioni, `TRUNCATE`, `DELETE` e `UPDATE` senza `WHERE` o con un `WHERE` sempre vero, cambi di tipo, rinomine (anche `sp_rename`), `REPLACE INTO`, `CONVERT TO CHARACTER SET`.
- `LOCKING_OPERATION`: indici, chiavi uniche ed `EXCLUDE` costruiti senza `CONCURRENTLY` o `ONLINE = ON`, `NOT NULL` senza default, colonne con un valore diverso per riga (`serial`, `IDENTITY`, `STORED`, `gen_random_uuid()`, `NEWID()`), `REINDEX`, `VACUUM FULL`, `CLUSTER`, `REBUILD`. Le tabelle create nello stesso file sono escluse.
- `DYNAMIC_SQL`: comandi composti con variabili o funzioni, procedure chiamate per nome (`EXEC`, `CALL`), altri file o comandi letti dal client (`\i`, `:r`, `source`, `\gexec`), variabili di psql (`:nome`), comandi tra apici inversi, `COPY ... PROGRAM`. Il contenuto non si vede: leggilo tu. I testi scritti per intero, i corpi `DO` e le funzioni si analizzano. I commenti `/*!80000 ... */` si leggono come farebbe ogni versione di MySQL e MariaDB che il file distingue, da 5.7 in poi. È un controllo contro le sviste: su un file di cui non ti fidi un `pass` non basta, leggilo tu e provalo con `migration-dryrun.py` su un database usa e getta.
- `SQL_UNCHECKED`: istruzioni e azioni di `ALTER` senza una regola, chiavi esterne e `CHECK` verificati sulle righe esistenti, `COPY` da o verso un file del server. Valutali con il riferimento del database.
- Non vede l'SQL generato da un ORM: producilo prima come file (`alembic upgrade <da>:<a> --sql`, `sqlmigrate <app> <n>` con Django) e analizza quello.
- Limiti: non conosce la dimensione delle tabelle, l'edizione e la versione del database. Non segnala le funzioni chiamate dentro una `SELECT` (`dblink_exec`, una funzione del progetto), le `UPDATE` con un `WHERE` che prende comunque molte righe, le rinomine di indici e le impostazioni di sessione (`SET`).

**`migration-dryrun.py`**
- Ha bisogno di `checks.migrations: {apply: [...], rollback: [...]}` in `project.yaml`: due comandi scritti come liste di argomenti. Il comando legge il nome dell'ambiente da `AVT_TARGET` e prende indirizzo e credenziali dalla propria configurazione.
- Lo script controlla l'indirizzo scritto in `environments`, non il database a cui il comando si collega davvero: verifica che la configurazione del comando usi `AVT_TARGET`.
- `--target` non può essere la produzione né un ambiente con lo stesso host e porta. Se `environments.production` non è dichiarato passa solo un indirizzo locale.
- L'uscita dei comandi nel risultato è la coda, senza credenziali riconoscibili. Se il passo ha `truncated: true` l'uscita superava 2 MiB o era incompleta e la parte finale manca: cerca l'errore nel log del comando.
- Nel dubbio un ambiente è produzione: ne restano fuori i nomi di prova (`dev`, `test`, `qa`, `staging`, `preview`, `local`, `collaudo`, `pre-prod` e simili) e quelli che l'utente dichiara in `release.non_production`.
- Il ritorno indietro deve annullare tutto ciò che `apply` applica: con `alembic downgrade -1` serve una sola migrazione in attesa.
- Se l'applicazione fallisce il ritorno indietro non parte, perché potrebbe annullare una migrazione precedente: ripristina l'ambiente prima di riprovare. Ogni comando ha al massimo 900 secondi (`AVT_CHECK_TIMEOUT_S` lo cambia): avvia le prove lunghe in background.

Se uno script manca o dà `not_run`, dichiaralo nel report: il controllo non è eseguito e non è un successo.

## Riferimenti

- `references/postgres.md`
- `references/mysql.md`
- `references/sqlserver.md`
- `references/dbt.md`
- `references/airflow.md`
