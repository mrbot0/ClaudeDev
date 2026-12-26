# Backend Python

Da leggere solo se lo stack del progetto è Python. Prima di usarlo controlla `project.yaml` e il brief delle buone pratiche della wave: se dicono altro, vincono loro.

## Struttura

- Ingresso: router o view (FastAPI, Flask, Django). Solo validazione della forma e chiamata al servizio.
- Servizio: funzioni o classi senza dipendenza dal framework web.
- Accesso ai dati: sessione del database passata dal chiamante. Nessuna sessione globale.

## Convenzioni

- Tipi (`type hints`) su tutte le firme pubbliche.
- Modelli di richiesta e risposta con una libreria di validazione (per esempio Pydantic) al confine dell'ingresso; nel servizio usa tipi semplici o dataclass.
- Importi di denaro in centesimi interi o `Decimal`, mai `float`.
- Date e ore con fuso (`datetime` con `tzinfo`).
- Libreria standard prima di tutto (`overengineering-guardrails`): `collections`, `itertools`, `dataclasses`, `pathlib`, `logging`.

## Errori

- Eccezioni di dominio che estendono una base comune del progetto.
- Mappatura sugli errori dell'API in un solo punto (gestore di eccezioni del framework).
- Mai `except:` nudo o `except Exception: pass`.

## Log

- Modulo `logging` con un logger per modulo; formato strutturato (JSON) se il progetto lo usa.
- Passa i valori come argomenti del logger, non concatenati nella stringa.

## Configurazione

- Variabili d'ambiente lette in un unico modulo di impostazioni.
- Nessun valore predefinito per segreti.

## Test

- `pytest`; nome del test con l'ID del requisito (`test_REQ_0012_...`).
- Database di test o transazione annullata a fine test; niente dati condivisi tra test.
- Simula solo i confini (rete, orologio), mai il codice sotto test.

## Controlli

Il livello 1 usa di norma `ruff-format` e `ruff`; il livello 2 esegue i test. Se uno strumento non è installato, dichiaralo nel report.
