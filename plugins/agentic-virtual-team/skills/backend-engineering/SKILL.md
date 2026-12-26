---
name: backend-engineering
description: Backend method for Agentic Virtual Team developers - layered structure (entry point, service, data access), domain errors mapped to API errors, structured logs without sensitive data, configuration from environment, transactions - with per-stack references loaded only for the stack in use.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# backend-engineering

## Quando usare questa skill

Quando implementi un task di backend: servizi, logica di business, accesso ai dati. La precarica `BackendEngineer`. Il flusso del task (lettura, prenotazione dei file, test, report) è in `dev-tracking`; qui c'è il metodo per scrivere il codice del servizio.

## Struttura a livelli

Tre livelli, ognuno con una responsabilità:

1. **Ingresso** (controller, router, handler): legge la richiesta, valida la forma dei dati, chiama il servizio, costruisce la risposta. Nessuna logica di business.
2. **Servizio**: contiene la logica di business e le regole del dominio. Non conosce il protocollo (HTTP, coda) né il database.
3. **Accesso ai dati**: legge e scrive sul database. Nessuna regola di business.

Un livello chiama solo quello sotto. Non aggiungere livelli, interfacce o pattern che il task non richiede (`overengineering-guardrails`).

## Errori di dominio

- Il servizio solleva errori di dominio con nome e causa chiari (ordine inesistente, importo non valido).
- L'ingresso li mappa sugli errori dell'API definiti nel contratto (codice di stato e corpo dell'errore).
- Mai nascondere un errore di dominio: niente `except` che ingoia, niente risposte di successo per un'operazione fallita.
- Gli errori imprevisti si registrano nel log e arrivano all'utente come errore generico, senza dettagli interni.

## Log strutturati

- Un evento per riga, con campi con nome (livello, evento, identificativi).
- Mai dati sensibili nei log: password, token, chiavi, dati personali, numeri di carta.
- Registra gli errori una sola volta, dove vengono gestiti.

## Configurazione

- Leggi la configurazione dall'ambiente, in un solo punto.
- Nessun segreto nel codice, nei test o nei file committati.
- Un valore mancante e obbligatorio fa fallire l'avvio con un messaggio chiaro.

## Transazioni

- Un'operazione di business che scrive in più punti sta in una sola transazione, aperta nel servizio.
- Tutto o niente: se un passo fallisce, annulla l'intera transazione.
- Nessuna chiamata di rete lunga dentro la transazione.

## Riferimenti per stack

Carica solo il riferimento dello stack in uso, indicato da `project.yaml` o dal brief.

- Python: `references/python.md`
- Node: `references/node.md`
- Java, .NET, Go, PHP: riferimento non ancora disponibile: segnalalo nel report.

Se lo stack del progetto non è nell'elenco, dillo nel report e segui i principi di questa skill.

## Controlli deterministici

Dopo ogni modifica gira il livello 1 da solo. A fine comportamento esegui il livello 2:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files <file1> <file2>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `run-checks.py run --level 1-2 [--files ...]` | controlli del livello indicato | `CHECK_FAILED`, `TOOL_NOT_INSTALLED` |

Se uno strumento non è installato il livello 2 dà `not_run`: non è un successo. Esegui i test con il comando del progetto e scrivi nel report comando e risultato.

## Riferimenti

- `references/python.md`
- `references/node.md`
