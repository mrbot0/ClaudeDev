# Airflow

Da leggere solo se il progetto usa Airflow. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro. Controlla subito la versione principale: tra la 2 e la 3 cambiano importazioni e intervalli.

## L'intervallo dei dati

Il passo elabora l'intervallo che riceve, non "adesso".

Sbagliato: `giorno = date.today() - timedelta(days=1)`. Un ricalcolo di marzo leggerebbe i dati di ieri.

Giusto: leggi `data_interval_start` e `data_interval_end` dal contesto e filtra con `>= inizio AND < fine`.

**Attenzione al cambio di versione.** In Airflow 3 una stringa cron (`"@daily"`) usa di norma `CronTriggerTimetable`: inizio e fine **coincidono** con l'istante di avvio, quindi il filtro qui sopra non trova nessuna riga e il passo riesce a vuoto. Se ti servono intervalli contigui dichiarali:

```python
from airflow.timetables.interval import CronDataIntervalTimetable

schedule=CronDataIntervalTimetable("0 2 * * *", timezone="Europe/Rome")
```

L'alternativa globale è `create_cron_data_intervals = True` nella sezione `[scheduler]`: è una scelta dell'installazione, non del singolo DAG.

## Definizione del DAG

```python
@dag(schedule=..., start_date=pendulum.datetime(2026, 1, 1, tz="Europe/Rome"),
     catchup=False, max_active_runs=1,
     default_args={"retries": 3, "retry_delay": timedelta(minutes=5)})
```

- `dag` e `task` si importano da `airflow.sdk` in Airflow 3, da `airflow.decorators` nella 2.
- `start_date` fissa, mai `now()`. `catchup` sempre esplicito: il valore predefinito è cambiato tra la 2 e la 3.
- `max_active_runs=1` se due esecuzioni scrivono sulla stessa tabella.
- Ogni passo che chiama l'esterno ha `execution_timeout`: senza, un passo bloccato occupa il posto per sempre.

## Codice fuori dai passi

Il file del DAG si rilegge di continuo. Una query o una lettura di `Variable.get()` a livello di modulo parte a ogni lettura e rallenta tutti i DAG.

Sbagliato: `righe = hook.get_records("SELECT ...")` in cima al file.

Giusto: la stessa riga dentro una funzione `@task`; importa le librerie pesanti lì dentro.

## Passi

- Un nuovo tentativo riesegue tutto il passo: la scrittura deve sostituire, non aggiungere.
- Tra i passi si passano riferimenti (percorso, nome della partizione), non i dati: gli XCom finiscono nel database di Airflow.
- Credenziali nelle Connection o in un gestore di segreti, mai nel file del DAG.
- Un'attesa lunga usa un sensore con `mode="reschedule"` o differibile, non un ciclo con `sleep`.
- Non leggere il database interno di Airflow da un passo: in Airflow 3 non è permesso.

## Controlli

- Un test che carica i DAG e fallisce se `DagBag(include_examples=False).import_errors` non è vuoto.
- La logica sta in funzioni normali, provate senza Airflow; prova due esecuzioni sullo stesso intervallo e confronta il risultato.
- `airflow dags test <dag_id> <data>` esegue il DAG in locale e **scrive davvero** dove puntano le connessioni: controllale prima.
