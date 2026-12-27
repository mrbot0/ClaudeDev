---
name: review-integrations
description: Checklist of the Agentic Virtual Team integration and dependency reviewer - timeouts, retries with backoff and jitter, circuit breakers, connection pooling, rate limits and Retry-After, payload contracts, fallbacks, undeclared or unjustified dependencies and licenses - with the dependency, resilience, contract and message checks run before the model's own analysis.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# review-integrations

## Quando usare questa skill

Quando sei `IntegrationDependencies` e la patch tocca un manifest, un client HTTP o gRPC, una coda, un webhook o la libreria di un fornitore. Segui il procedimento di `review-protocol`; qui ci sono la checklist e gli strumenti. Giudichi **come** il codice usa ciò che è esterno e che cosa succede quando l'esterno non risponde.

## 1. Prima gli strumenti

Solo quelli che servono alla patch:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/integration-engineering/scripts/resilience-lint.py" --root "${CLAUDE_PROJECT_DIR}" --files <file1> <file2>
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/deps-check.py" --root "${CLAUDE_PROJECT_DIR}"
python "${CLAUDE_PLUGIN_ROOT}/skills/dependency-management/scripts/license-check.py" --root "${CLAUDE_PROJECT_DIR}" --license "MIT OR Apache-2.0" --project-license "proprietary"
python "${CLAUDE_PLUGIN_ROOT}/skills/integration-engineering/scripts/contract-test.py" --root "${CLAUDE_PROJECT_DIR}" --contract <contratto>
python "${CLAUDE_PLUGIN_ROOT}/skills/integration-engineering/scripts/message-schema.py" --root "${CLAUDE_PROJECT_DIR}" --schema <schema> --samples <cartella>
```

- `resilience-lint.py` richiede Semgrep e legge solo Python, JavaScript e TypeScript. Vede la singola chiamata: un timeout impostato nel client condiviso non lo conosce (falso positivo), un ritentativo scritto con la ricorsione non lo trova (falso negativo). Rileggi ogni risultato nel codice prima di farne un rilievo e non fidarti di un `pass` da solo.
- `deps-check.py` guarda **tutto** il progetto. Un problema che esisteva prima della patch non è un rilievo del task: lo citi nel `summary`.
- `license-check.py` serve solo per una dipendenza nuova; i due valori dell'esempio si sostituiscono con l'espressione SPDX del pacchetto e la licenza del progetto. `LICENSE_UNKNOWN` è una domanda per l'utente, non un rilievo.
- `contract-test.py` si usa senza `--provider-url`: non chiami servizi esterni, neanche di prova.
- Le vulnerabilità note le cerca solo `KnowledgeSecurity`. Se la patch cambia le dipendenze e non è tra i revisori attivati, lo chiedi "tramite il manager" e scrivi nel verdetto che quel controllo manca.

Uno strumento con `not_run` o `error` si dichiara nel verdetto ("resilienza controllata solo a mano: Semgrep non installato") e la checklist si fa lo stesso, con `tool_result: null`.

## 2. Checklist (le sei competenze)

Per ogni chiamata che esce dal processo trova prima il client: dove si crea, con quali valori predefiniti. Metà dei falsi positivi nasce dal guardare solo la riga della chiamata.

1. **Client HTTP e gRPC** (`http-client`). Timeout di connessione **e** di lettura, con un valore. `requests` e `axios` senza timeout attendono senza limite, `fetch` in Node per minuti; `httpx` ne ha uno di 5 secondi; gRPC non ha una scadenza se non la imposti. Un client nuovo a ogni richiesta perde il riuso delle connessioni ed esaurisce le porte sotto carico: sessione o client condiviso, con un limite di connessioni. Il corpo della risposta va chiuso o consumato. Il timeout interno è più corto di quello di chi chiama.
2. **Resilienza** (`resilience`). Ritentativi solo su errori temporanei, con un massimo, attesa crescente e parte casuale. Un'operazione con effetti si ripete solo con una chiave di idempotenza, **la stessa** a ogni tentativo. I ritentativi stanno in un solo livello: moltiplica quelli di libreria, adattatore e coda. Circuit breaker solo per servizi critici chiamati spesso: la sua mancanza in uno script notturno non è un difetto.
3. **Limiti di frequenza** (`rate-limit`). `429` e `503` rispettano `Retry-After`, che può essere un numero di secondi **o una data**, con un tetto all'attesa. Un ciclo che chiama il fornitore per ogni elemento ha un limite di parallelismo o usa l'operazione a lotti.
4. **Contratti** (`contract`). Il codice legge i campi che il contratto dichiara, con il tipo giusto e i facoltativi trattati come tali. Stati di errore distinti: temporaneo, definitivo, esito sconosciuto. In gRPC si guardano i codici (`UNAVAILABLE` si ripete, `INVALID_ARGUMENT` no). La risposta esterna si valida prima dell'uso.
5. **Degrado** (`fallback`). Che cosa vede l'utente con il servizio giù? Il valore di riserva è dichiarato e riconoscibile. Una lista vuota restituita al posto di un errore è un difetto: chi chiama la prende per vera. Un servizio secondario (statistiche, consigli) non blocca il percorso principale.
6. **Dipendenze** (`dependency`). Per ogni pacchetto nuovo: motivo, licenza, manutenzione, nome controllato lettera per lettera. Un pacchetto per una funzione di tre righe è un rilievo. `MISSING_DEPENDENCY` e `LOCK_OUT_OF_SYNC` nati dalla patch sono rilievi con `tool_result: "deps-check:<codice>"`.

```python
# Sbagliato: nessun timeout, si ripete anche un 400, addebito doppio possibile
for _ in range(5):
    r = requests.post(url, json=ordine)
    if r.ok:
        break

# Giusto: sessione condivisa, solo errori temporanei, stessa chiave a ogni tentativo
r = sessione.post(url, json=ordine, timeout=(3.05, 10),
                  headers={"Idempotency-Key": ordine["id"]})
r.raise_for_status()
```

La seconda forma è completa solo se la sessione ha una politica di ritentativi con un massimo che comprende `POST`: controlla dove si costruisce.

## 3. Prova e gravità

| Caso | Gravità | Prova |
|---|---|---|
| Ritentativo di un pagamento o di un ordine senza idempotenza | `critical` | la riga del ritentativo e quella dell'operazione |
| Errore del fornitore trasformato in successo o in dati vuoti | `critical` se altera dati o denaro, altrimenti `important` | la riga che inghiotte l'errore e chi usa il risultato |
| Nessun timeout su un percorso che serve richieste | `important` | la chiamata **e** la creazione del client senza timeout |
| Nessun timeout in un consumatore di coda o in un lavoro notturno | `important` se ferma la coda o si sovrappone all'esecuzione dopo, altrimenti `minor` | la chiamata e chi resta in attesa |
| Risposta letta in modo diverso dal contratto (campo, tipo, facoltativo) | `critical` se altera dati o denaro, altrimenti `important` | la riga e il punto del contratto |
| Ritentativo di un errore definitivo (`400`, `401`, `404`, `422`) | `important` se consuma il limite del fornitore o blocca un account, altrimenti `minor` | la condizione del ritentativo |
| Pacchetto nuovo senza un motivo sufficiente | `minor` | la riga del manifest e la funzione usata |
| Ritentativi senza massimo o senza attesa | `important` | il ciclo, con il calcolo delle chiamate totali |
| `Retry-After` ignorato, client creato a ogni richiesta | `important` se il percorso è frequente, altrimenti `minor` | la riga e la frequenza dedotta dal codice |
| Dipendenza importata e non dichiarata, licenza incompatibile | `important` | esito dello script |
| Parte casuale mancante nell'attesa, valori scritti nel codice | `minor` | la riga |

Le categorie dei rilievi: `http-client`, `resilience`, `rate-limit`, `contract`, `fallback`, `dependency`, `license`.

## 4. Il rilievo

```yaml
level: project
author: IntegrationDependencies
reviewer: IntegrationDependencies
wave: W03
task: W03-T02
severity: important
category: http-client
file: src/pagamenti/client.py
line: 41
evidence: "requests.get(url) senza timeout; la sessione creata a riga 12 non ne imposta uno: con il fornitore bloccato ogni richiesta tiene occupato un worker"
tool_result: null
suggested_fix: "Passare timeout=(3.05, 10) letto dalla configurazione e aggiungere un test con il simulatore lento"
confidence: 0.9
status: open
resolution: null
duplicate_of: null
```

Con un risultato dello script: `tool_result: "resilience-lint:NO_TIMEOUT"`.

## 5. Non è un rilievo

- Il timeout c'è, ma nel client condiviso, nell'adattatore, nel proxy o nella mesh, e lo hai visto. Se il punto è fuori dal diff e non lo trovi: "non verificabile dal diff".
- Nessun ritentativo: spesso è la scelta giusta. Lo è solo se un requisito chiede di resistere a un errore temporaneo.
- Un timeout lungo su un caricamento di file o su un'attesa lunga voluta (`long polling`, SSE, WebSocket).
- Chiamate a `localhost` o a un simulatore nei test.
- `UNUSED_DEPENDENCY` su plugin, tipi e strumenti da riga di comando: cerca prima il nome nelle configurazioni.
- "Versione non ultima": aggiornare è compito di `DependencyManager`.

## 6. A chi passa il resto

| Che cosa | A chi |
|---|---|
| Aggiornare o togliere un pacchetto, rigenerare il lockfile | `DependencyManager` |
| Vulnerabilità note di una versione | `KnowledgeSecurity` |
| SSRF, certificati non verificati, firma dei webhook, segreti nel codice | `SecuritySAST` |
| Formato, codifica e precisione dei dati scambiati | `DataEncodingFormat` |
| Pool e query del database | `DatabaseOptimizer` |
| Modifica incompatibile del **nostro** contratto pubblico | `DocAPIContract` |

Li nomini nel `summary` "tramite il manager" e non registri il rilievo due volte.

## 7. Non verificabile dal diff

La configurazione del proxy, i limiti del fornitore, i ritentativi della coda, la politica di un client definito altrove: elencali con la domanda precisa ("il client in `src/http/base.py` imposta un timeout di lettura?").

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `resilience-lint.py --files F...` (skill `integration-engineering`) | timeout, ritentativi ed errori ignorati in Python, JavaScript e TypeScript | `NO_TIMEOUT`, `UNBOUNDED_RETRY`, `UNHANDLED_ERROR`; `TOOL_NOT_INSTALLED` (`not_run`) |
| `deps-check.py` (skill `dependency-management`) | manifest, lockfile e importazioni | `LOCK_OUT_OF_SYNC`, `MISSING_DEPENDENCY`, `VERSION_CONFLICT`; avvisi `UNUSED_DEPENDENCY`, `IMPORTS_NOT_CHECKED`; `not_run` `NO_PACKAGE_SOURCES`, `PARSE_ERROR`, `ECOSYSTEM_UNSUPPORTED` |
| `license-check.py --license L --project-license P` (skill `dependency-management`) | compatibilità di una licenza | `LICENSE_INCOMPATIBLE`, `LICENSE_UNKNOWN` |
| `contract-test.py --contract C` (skill `integration-engineering`) | esempi del contratto OpenAPI contro gli schemi | `CONTRACT_VIOLATION`, `NO_EXAMPLES`, `EXAMPLE_NOT_CHECKED` |
| `message-schema.py --schema S --samples D` (skill `integration-engineering`) | messaggi di esempio contro il JSON Schema | `MESSAGE_INVALID`, `SCHEMA_INVALID`, `NO_SAMPLES` |

Un `not_run` o un `error` non è mai un successo: dichiaralo nel verdetto.
