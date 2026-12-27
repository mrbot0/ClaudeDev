---
name: integration-engineering
description: Integration method for Agentic Virtual Team developers - one adapter per external system, explicit timeouts, bounded retries with jitter, circuit breakers, idempotency keys, webhook signatures, contract tests and sandboxes or simulators - with checks for contract examples, provider responses, event messages and resilience.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# integration-engineering

## Quando usare questa skill

Quando colleghi moduli della wave tra loro o il sistema con l'esterno: API di terzi, code, webhook, gestionali, pagamenti, identità. La precarica `IntegrationEngineer`.

## Regole di integrazione

Valgono per ogni chiamata che esce dal processo:

1. Timeout esplicito, di connessione e di lettura.
2. Ritentativi solo per errori temporanei, con attesa crescente e casuale e un numero massimo.
3. Circuit breaker per i servizi critici: con il fornitore giù si fallisce subito, senza accumulare richieste.
4. Chiave di idempotenza per ogni operazione che ha un effetto e può ripetersi.
5. Firma verificata su ogni webhook ricevuto.
6. Errori registrati senza dati sensibili.

I valori (secondi, tentativi, soglie) stanno nella configurazione, con un predefinito motivato nel report. Esempi in `references/resilienza.md`.

## Un adattatore per sistema esterno

- Un solo modulo conosce il fornitore: indirizzi, autenticazione, formati, codici di errore. Il resto usa un'interfaccia con i nomi del dominio (`Pagamenti.addebita`, non `stripeClient.post`).
- L'adattatore traduce le risposte in tipi nostri e gli errori in tre casi: temporaneo, definitivo, esito sconosciuto.
- **Esito sconosciuto**: dopo un timeout su un pagamento non sai se è avvenuto. Ripeti con la stessa chiave di idempotenza o chiedi lo stato; non dare per fallita l'operazione.
- Le credenziali arrivano dalla configurazione, mai dal codice o dai test.
- La risposta del fornitore è un ingresso non fidato: valida ciò che usi, con un tetto alla dimensione.

## Test di contratto

Due lati dello stesso contratto:

- **Consumatore**: il nostro codice, contro un simulatore che risponde con gli esempi del contratto. Per questo gli esempi devono rispettare gli schemi: lo controlla `contract-test.py`.
- **Fornitore**: il servizio vero o di prova risponde come il contratto. `contract-test.py --provider-url` chiama le operazioni `GET` e confronta stato, tipo, intestazioni obbligatorie e corpo.

`--provider-url` accetta solo indirizzi in `dast_allowlist` di `project.yaml`, mai produzione. Lo script non usa credenziali, non segue reindirizzamenti e usa i valori di esempio del contratto. Il percorso di base di `servers` non si aggiunge da solo: scrivilo nell'indirizzo. Un'operazione che chiede credenziali, un corpo o un parametro senza esempio dà `OPERATION_NOT_VERIFIED`: provala con un test del progetto.

## Messaggi ed eventi

- Ogni messaggio ha identificativo, tipo, versione e data. Il consumatore registra gli identificativi già elaborati: le code consegnano anche più di una volta.
- Il messaggio non valido va in una coda separata, con un avviso; non blocca gli altri e non si perde.
- L'ordine vale solo per chiave, se il sistema lo garantisce: non darlo per scontato.
- Evento e scrittura nel database insieme: tabella `outbox` nella stessa transazione, poi pubblicazione. Due scritture separate prima o poi divergono.
- Schema e messaggi di esempio si controllano con `message-schema.py`.

## Sandbox e simulatori

- Prima scelta: la sandbox del fornitore, con credenziali di prova. Seconda: un simulatore (server HTTP locale, container) costruito dagli esempi del contratto.
- Il simulatore sa anche rispondere male: lento oltre il timeout, `429` con `Retry-After`, `500`, connessione chiusa, corpo malformato, messaggio ripetuto. Ognuno di questi casi ha un test.
- Mai una chiamata alla produzione di un fornitore, neanche in lettura. Mai credenziali reali nei test.
- Sostituire la funzione dell'adattatore con un oggetto finto non prova l'integrazione: prova il codice che la usa.

## Errori e ritentativi

| Caso | Si ripete? |
|---|---|
| Connessione rifiutata, `502`, `503`, `504` | Sì, se l'operazione è idempotente o ha una chiave |
| `429` | Sì, dopo il tempo di `Retry-After` |
| Timeout in lettura | Solo con idempotenza: l'operazione può essere avvenuta |
| `400`, `401`, `403`, `404`, `422` | No: ripetere non cambia l'esito |
| Firma o certificato non validi | Mai: si segnala |

I ritentativi stanno in un solo livello. Tre tentativi nella libreria, nell'adattatore e nella coda sono ventisette chiamate.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/integration-engineering/scripts/contract-test.py" --root "${CLAUDE_PROJECT_DIR}" --contract <contratto> --provider-url <indirizzo>
python "${CLAUDE_PLUGIN_ROOT}/skills/integration-engineering/scripts/message-schema.py" --root "${CLAUDE_PROJECT_DIR}" --schema <schema> --samples <cartella>
python "${CLAUDE_PLUGIN_ROOT}/skills/integration-engineering/scripts/resilience-lint.py" --root "${CLAUDE_PROJECT_DIR}" --files <file1> <file2>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `contract-test.py --contract C` | esempi del contratto OpenAPI 3.0 o 3.1 contro i loro schemi | `CONTRACT_VIOLATION`, `SCHEMA_INVALID`, `SCHEMA_KEYWORD_UNSUPPORTED`, `EXAMPLE_NOT_CHECKED`, `NO_EXAMPLES` |
| `contract-test.py --contract C --provider-url U` | risposte `GET` del fornitore contro il contratto | `CONTRACT_VIOLATION`, `OPERATION_NOT_VERIFIED`, `NO_OPERATIONS`, `ENV_NOT_READY` |
| `message-schema.py --schema S --samples D` | ogni `.json` della cartella contro un JSON Schema | `MESSAGE_INVALID`, `SCHEMA_INVALID`, `SCHEMA_KEYWORD_UNSUPPORTED`, `NO_SAMPLES`; `WALK_TRUNCATED` (`not_run`: cartella letta solo in parte) |
| `resilience-lint.py --files ...` | regole Semgrep per Python, JavaScript e TypeScript | `NO_TIMEOUT`, `UNBOUNDED_RETRY`, `UNHANDLED_ERROR`, `TOOL_NOT_INSTALLED` |

`not_run` non è un successo: scrivilo nel report. `contract-test.py` dà `pass` solo se ha verificato tutti gli esempi, o tutte le operazioni `GET`; quelle diverse da `GET` non si chiamano mai per scelta: il riepilogo dice quante sono e vanno provate con un test del progetto. Una risposta di errore coperta solo da `default` e un corpo che non è JSON non verificano l'operazione. Gli schemi si leggono in un sottoinsieme di JSON Schema; una parola chiave non gestita è segnalata, mai ignorata.

`resilience-lint.py` vede solo la singola chiamata: non riconosce un timeout impostato altrove (per esempio in un adattatore di `requests`) né un client diverso da `requests`, `httpx`, `urllib`, `aiohttp`, `fetch` e `axios`. Un `pass` non sostituisce il test con il simulatore lento. I file `.mts` e `.cts` non sono letti da Semgrep e risultano `FILE_SKIPPED`; se Semgrep non dichiara di aver letto un file, l'esito è `not_run`.

Limiti delle regole:

- **Non sono ancora state provate con un Semgrep vero**: gli esempi dicono che cosa devono trovare, non che lo trovano. Rileggi ogni rilievo e non fidarti di un `pass` da solo.
- Non trovano: un ciclo di ritentativi che esce con `if risposta.ok: break`, un ritentativo scritto con la ricorsione, un errore ignorato con `continue` o con un solo messaggio, un `timeout` passato con `**opzioni` che non c'è, lo stato controllato in modo sbagliato, un client importato con un altro nome in JavaScript.
- Possono sbagliare su `axios(configurazione)` con il timeout nella variabile e su una risposta il cui stato è controllato da un'altra funzione.

Le regole e i loro esempi giusti e sbagliati sono nella cartella `rules` della skill.

## Riferimenti

- `references/resilienza.md`: timeout, ritentativi, circuit breaker, idempotenza e firma dei webhook, con esempi in Python e TypeScript.
