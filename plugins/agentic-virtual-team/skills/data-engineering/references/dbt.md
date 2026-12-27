# dbt

Da leggere solo se il progetto usa dbt. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Struttura

- `staging`: un modello per tabella di origine; solo rinomine, tipi e pulizia. È l'unico livello che usa `source()`.
- `intermediate`: unioni e calcoli riusati. `marts`: tabelle per chi consuma i dati.
- I modelli si citano con `ref()`, mai con il nome della tabella: un nome scritto a mano salta l'ordine di esecuzione e punta all'ambiente sbagliato.

Sbagliato: `select * from analytics.stg_ordini`

Giusto: `select id_ordine, id_cliente, importo from {{ ref('stg_ordini') }}`

## Modelli incrementali

```sql
{{ config(materialized='incremental', unique_key='id_ordine') }}
select id_ordine, stato, aggiornato_il
from {{ ref('stg_ordini') }}
{% if is_incremental() %}
where aggiornato_il >= (select max(aggiornato_il) from {{ this }})
{% endif %}
```

- L'effetto di `unique_key` dipende da `incremental_strategy`, e il default cambia con l'adattatore: dichiarala sempre.
  - `merge` e `delete+insert` sostituiscono le righe con la stessa chiave. Senza `unique_key` `merge` aggiunge soltanto: rieseguire crea doppioni.
  - `append` aggiunge sempre e non controlla i doppioni, nemmeno con `unique_key`.
  - `insert_overwrite` sostituisce partizioni intere, non righe: il modello deve rileggere tutta la partizione, altrimenti la parte non riletta si perde.
- Le colonne della chiave non sono mai nulle: una riga con chiave nulla non trova la sua e si duplica.
- Con `>` al posto di `>=` si perdono le righe arrivate con lo stesso istante; `>=` è sicuro solo con `merge` o `delete+insert` e una `unique_key`. Per i dati in ritardo rileggi alcuni giorni indietro.
- Se la tabella esiste ma è vuota, `max` è nullo e il filtro scarta tutto: usa `coalesce` con una data iniziale.
- Una colonna nuova non entra da sola nella tabella esistente: scegli `on_schema_change` (`append_new_columns` o `fail`). Il default `ignore` la salta senza dirlo.
- `--full-refresh` ricostruisce la tabella da zero: se la fonte non conserva la storia, i dati vecchi si perdono. Trattalo come operazione distruttiva; per proteggere un modello usa `full_refresh: false`.

## Controlli

```yaml
models:
  - name: ordini
    columns:
      - name: id_ordine
        data_tests: [unique, not_null]
```

- Ogni modello ha `unique` e `not_null` sulla chiave. `data_tests` è il nome attuale di `tests` (dalla versione 1.8).
- Un modello consumato fuori dal team ha `contract: {enforced: true}` con i tipi delle colonne: un cambio incompatibile ferma la costruzione.
- `dbt source freshness` controlla l'età delle fonti; `severity: warn` solo per ciò che non deve fermare la pubblicazione.

## Comandi

- `dbt parse` controlla il progetto senza eseguire i modelli.
- `dbt build --select <modello>+` esegue e controlla il modello e ciò che ne dipende. Preferiscilo a `dbt run` seguito da `dbt test`: se un controllo fallisce, i modelli a valle non si costruiscono.
- Usa sempre un `--target` di sviluppo, mai quello di produzione. Le credenziali di `profiles.yml` si leggono con `env_var()`.
