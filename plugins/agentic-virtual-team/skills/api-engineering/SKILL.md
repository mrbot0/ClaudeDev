---
name: api-engineering
description: API implementation method for Agentic Virtual Team developers - input validation, RFC 9457 errors, versioning, cursor pagination, idempotency keys, authentication, authorization and rate limits, generated documentation and contract tests written before the code - with per-framework references and a deterministic check that every contract operation is implemented and tested.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# api-engineering

## Quando usare questa skill

Quando implementi un'operazione descritta da un contratto: un endpoint REST, un metodo gRPC, un resolver GraphQL, un evento. La precarica `APIEngineer`. Il contratto lo progetta `APIDesign` (`api-design`); la logica di business è di `BackendEngineer` (`backend-engineering`): qui c'è lo strato in mezzo.

## Prima il test di contratto

1. Leggi l'operazione nel contratto: parametri, corpo, ogni risposta, errori, sicurezza.
2. Scrivi il test che chiama l'operazione e confronta stato, intestazioni e corpo con il contratto. Usa gli esempi del contratto come dati.
3. Guardalo fallire, poi implementa il minimo che lo fa passare.
4. Ripeti per ogni risposta di errore del contratto: un errore senza test non è implementato.

Se il contratto è sbagliato o incompleto non lo correggi e non lo aggiri: `BLOCKED` o `NEEDS_CONTEXT`, e lo cambia `ArchitectureLead`.

## Validazione dell'ingresso

- Valida tutto al confine, prima di chiamare il servizio: tipo, formato, lunghezza, intervallo, valori ammessi.
- Un tetto a ogni cosa che può crescere: dimensione del corpo, lunghezza degli elenchi, `limit`.
- Rifiuta i campi sconosciuti se il contratto dice `additionalProperties: false`; non copiare mai l'intero corpo sull'entità (il cliente potrebbe scrivere `role` o `owner_id`).
- Il corpo malformato e il valore non valido hanno lo stato previsto dal contratto: molti framework ne usano uno loro, controllalo nel riferimento.

## Errori

Problem Details (RFC 9457), tipo `application/problem+json`, con `type`, `title`, `status`, `detail`, `instance`. Un solo punto traduce gli errori di dominio in risposte.

Giusto:

```json
{"type": "https://example.com/errors/order-closed", "title": "Ordine chiuso", "status": 409,
 "detail": "L'ordine 42 è già stato spedito.", "instance": "/v1/orders/42"}
```

Sbagliato: `200` con `{"error": "..."}`; il testo dell'eccezione, una query o una traccia dello stack in `detail`; un formato diverso per gli errori del framework (rotta inesistente, corpo malformato).

## Versioni

- La versione sta dove dice il contratto (di solito nel percorso, `/v1/`), in un solo punto del codice: il prefisso del gruppo di rotte.
- Dentro una versione solo cambi compatibili. `api-breaking.py` trova quelli incompatibili; senza approvazione ti fermi.

## Paginazione

- Cursore opaco costruito sulla chiave di ordinamento, che deve essere unica: `(created_at, id)`, non solo `created_at`.
- `limit` con un predefinito e un massimo. Leggi `limit + 1` righe per sapere se c'è un'altra pagina.
- Un cursore malformato è un errore del cliente, non un `500`.
- Sbagliato: `OFFSET` su elenchi che crescono: salta o ripete righe quando qualcuno inserisce, e rallenta con la profondità.

## Idempotenza

Per creazioni e pagamenti, con l'intestazione `Idempotency-Key`:

1. Salva la chiave con un vincolo di unicità, insieme al cliente e a un'impronta della richiesta, nella stessa transazione dell'operazione.
2. Stessa chiave e stessa richiesta: restituisci la risposta salvata.
3. Stessa chiave e richiesta diversa: errore del contratto.
4. Richiesta uguale ancora in corso: conflitto, mai una seconda esecuzione.

Sbagliato: leggere se la chiave esiste e poi scriverla in due passi: due richieste contemporanee passano entrambe.

## Autenticazione, autorizzazione, limiti di frequenza

- Rifiuto per impostazione predefinita: la rotta pubblica si dichiara, non quella protetta.
- `401` senza identità valida, `403` con identità ma senza permesso. Se l'esistenza della risorsa è riservata, il contratto prevede `404`.
- Il controllo del proprietario si fa su ogni risorsa letta o scritta, nella query (`WHERE id = ? AND owner_id = ?`), non solo sul ruolo.
- Limiti di frequenza per identità, con `429` e `Retry-After`. Con più istanze il contatore è condiviso.

## gRPC, GraphQL, eventi

- **gRPC**: stati corretti (`INVALID_ARGUMENT`, `NOT_FOUND`, `PERMISSION_DENIED`), scadenza rispettata, mai riusare il numero di un campo tolto.
- **GraphQL**: caricamento a gruppi per evitare una query per riga, tetto a profondità e complessità, autorizzazione nel servizio e non solo nel resolver radice.
- **Eventi**: schema con versione, consumatore idempotente, messaggio non valido messo da parte e segnalato. I messaggi di esempio si controllano con `message-schema.py` (`integration-engineering`).

## Documentazione

La documentazione si genera dal contratto. Se il framework genera OpenAPI dal codice, il file generato si confronta con il contratto nei test: non lo sostituisce.

## Riferimenti per framework

Carica solo il riferimento del framework in uso.

- FastAPI: `references/fastapi.md`
- Express e NestJS: `references/express-nestjs.md`
- Spring: `references/spring.md`
- ASP.NET Core: `references/aspnet.md`
- Go: `references/go.md`

Per un altro framework segui questa skill e scrivi nel report che il riferimento manca.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/api-engineering/scripts/api-impl-check.py" --root "${CLAUDE_PROJECT_DIR}" --contract <contratto> --src <cartella> --tests <cartella>
python "${CLAUDE_PLUGIN_ROOT}/skills/integration-engineering/scripts/contract-test.py" --root "${CLAUDE_PROJECT_DIR}" --contract <contratto>
python "${CLAUDE_PLUGIN_ROOT}/skills/api-design/scripts/openapi-lint.py" --root "${CLAUDE_PROJECT_DIR}" <contratto>
python "${CLAUDE_PLUGIN_ROOT}/skills/api-design/scripts/api-breaking.py" --root "${CLAUDE_PROJECT_DIR}" <vecchio> <nuovo>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `api-impl-check.py --contract C --src D --tests T` | ogni operazione ha una rotta e un test che la chiama | `OPERATION_NOT_IMPLEMENTED`, `OPERATION_NOT_TESTED`, `OPERATION_NOT_VERIFIED`, `NO_FILES`, `NO_OPERATIONS` |
| `contract-test.py --contract C` | gli esempi del contratto rispettano i loro schemi | `CONTRACT_VIOLATION` |
| `openapi-lint.py` | regole di stile del contratto | vedi `api-design` |
| `api-breaking.py` | cambi incompatibili tra due versioni | vedi `api-design` |

`api-impl-check.py` legge il codice senza eseguirlo e dà per certo solo ciò che riconosce per intero:

- **Rotte**: FastAPI, Flask, Express, NestJS, Spring, ASP.NET Core e Go (`net/http`, gin, echo, fiber, chi, gorilla/mux), con router, gruppi e controller anche in file diversi.
- **Rotta assente** (`OPERATION_NOT_IMPLEMENTED`): solo se tutto il codice sotto `--src` è stato letto senza dubbi e almeno una rotta è stata riconosciuta. Basta un dubbio perché ogni operazione senza rotta diventi `OPERATION_NOT_VERIFIED`: un framework diverso (Django, Starlette, JAX-RS, Fastify...), un percorso o un prefisso calcolato, un segmento variabile solo in parte, un sottoalbero, `StripPrefix`, un proxy, un controller che eredita da un'interfaccia.
- **Test**: la richiesta conta se sta in un test che gira (non saltato, non in una funzione di aiuto), parte da un client HTTP riconoscibile dal nome o da come nasce, e va a un percorso relativo o a un host locale scritti nel codice. Un indirizzo di base calcolato, `cache.get('/x')` o un altro host danno `OPERATION_NOT_VERIFIED`.

`OPERATION_NOT_VERIFIED` riporta file, riga e motivo; se non c'è altro l'esito è `not_run`, che non è un successo: guarda il punto indicato e prova l'operazione con un test. Se l'esito è `pass`, la rotta esiste e un test la chiama: che si comporti bene lo dicono i test. Limiti: una rotta dichiarata sotto una condizione (`if DEBUG:`) conta come presente, e in un test non Python conta anche la richiesta scritta in una funzione interna mai chiamata.
