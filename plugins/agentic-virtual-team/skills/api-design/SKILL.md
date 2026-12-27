---
name: api-design
description: API design conventions of the Agentic Virtual Team for REST, gRPC and events - naming, versioning, RFC 9457 error model, pagination, idempotency, authentication, mandatory examples and where contracts are stored - with lint, breaking-change and requirement-trace checks.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# api-design

## Quando usare questa skill

Nella fase `architettura`, dopo il modello dei componenti e del dominio, e nelle `feature` che aggiungono o cambiano endpoint. La usa `APIDesign`. Progetti i contratti prima del codice: API, modello dei dati e nomi condivisi sono fissati e versionati prima delle wave (skill `contract-first`).

## Dove stanno i contratti

In `progetto/contratti/`:

- REST: OpenAPI.
- gRPC: file `.proto`.
- Eventi: AsyncAPI o JSON Schema.

Ogni operazione ha almeno un esempio di richiesta e di risposta. Senza esempio il controllo dà `EXAMPLE_MISSING`.

## Convenzioni di default

Modificabili dal progetto (con un ADR o un ruling).

| Tema | Default |
|---|---|
| Stile | REST con risorse al plurale; gRPC solo per comunicazione interna ad alte prestazioni |
| Errori | formato Problem Details (RFC 9457) |
| Versioni | nel percorso (`/v1/`) per API pubbliche; compatibilità all'indietro all'interno di una versione |
| Paginazione | a cursore per elenchi che crescono; a pagine per elenchi piccoli e stabili |
| Idempotenza | chiave di idempotenza obbligatoria per creazioni e pagamenti |
| Date | ISO 8601 con fuso |
| Importi | interi in centesimi o decimali come stringa, mai virgola mobile |

## Errori

Ogni operazione elenca i suoi errori nel formato Problem Details: `type`, `title`, `status`, `detail`, `instance`. Gli errori di validazione indicano il campo. Nessun dettaglio interno (tracce, nomi di tabelle) nella risposta.

## Versioni e compatibilità

Dentro una versione sono ammessi solo cambi compatibili all'indietro (nuovi campi facoltativi, nuovi endpoint). Un cambio incompatibile richiede una nuova versione (`/v2/`) e l'approvazione. Prima di consegnare confronta il contratto nuovo con il vecchio.

Se un contratto è già usato da una wave in corso, non lo cambi: serve una nuova versione e un ruling, come dice `contract-first`.

## Paginazione e idempotenza

- Elenchi che crescono: cursore opaco, `limit` con massimo dichiarato, risposta con il cursore successivo.
- Elenchi piccoli e stabili: numero di pagina e dimensione.
- Creazioni e pagamenti: intestazione `Idempotency-Key` obbligatoria; la ripetizione con la stessa chiave dà lo stesso esito.

## Autenticazione e autorizzazione

Per ogni operazione scrivi lo schema di sicurezza e il permesso richiesto. Applica le contromisure di `ThreatModeling` (limiti di frequenza, controllo del proprietario della risorsa, scadenza dei token). Se manca l'esito di `ThreatModeling`, scrivilo nel report.

## Eventi

Per ogni evento: nome al passato (`OrderCreated`), schema con versione, chiave di ordinamento, regole di ripetizione e di idempotenza del consumatore, esempio.

## Collegamento ai requisiti

Ogni endpoint cita il requisito da cui nasce: nell'estensione `x-requirements` (lista di ID, `x-requirements: [REQ-0012]`) oppure con l'ID `REQ-nnnn` in `summary` o `description`. Un requisito attivo il cui campo `Interfaccia` contiene `API` ha almeno un endpoint che lo cita. Un ID citato ma non definito nel documento dei requisiti, o `rimosso`, e un avviso.

## Script

I comandi hanno questa forma:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/api-design/scripts/openapi-lint.py" --root "${CLAUDE_PROJECT_DIR}" <contratto>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/api-design/scripts/api-breaking.py" --root "${CLAUDE_PROJECT_DIR}" <vecchio> <nuovo>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/api-design/scripts/api-trace.py" --root "${CLAUDE_PROJECT_DIR}" --contract <contratto> --requirements <requisiti.md>
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `openapi-lint.py <contratto> [--engine auto\|internal\|spectral]` | controlla il contratto OpenAPI (adattatore Spectral o regole interne) | `LINT_ERROR`, `LINT_WARNING`, `EXAMPLE_MISSING`, `CONTRACT_NOT_FOUND`, `CONTRACT_INVALID`, `CONTRACT_FORMAT_UNSUPPORTED`, `INPUT_TOO_LARGE`, `TOOL_FAILED`, `TOOL_NOT_FOUND`, `EXTERNAL_REF_PRESENT` |
| `api-breaking.py <vecchio> <nuovo> [--engine auto\|internal\|oasdiff]` | cerca modifiche incompatibili (regole interne o adattatore oasdiff) | `BREAKING_CHANGE` (con elenco), `CONTRACT_NOT_FOUND`, `CONTRACT_INVALID`, `INPUT_TOO_LARGE`, `TOOL_FAILED`, `TOOL_NOT_FOUND`, `EXTERNAL_REF_PRESENT` |
| `api-trace.py --contract C --requirements R` | collega gli endpoint ai requisiti (`endpoints`: al massimo 1000 operazioni con 20 ID ciascuna, `endpoints_total` le conta tutte; al massimo 1000 errori e 1000 avvisi, gli altri si contano nel riepilogo `TRACE_TRUNCATED`; un ID non definito si segnala una volta sola; per operazione si leggono i primi 100 ID) | `ENDPOINT_WITHOUT_REQ`, `REQ_WITHOUT_ENDPOINT` (per requisiti con `Interfaccia` API), `UNDEFINED_ID` e `CONTRACT_INVALID` (avvisi), `CONTRACT_NOT_FOUND`, `INPUT_TOO_LARGE` |

### `openapi-lint.py`

- Motori: `auto` (predefinito) e `internal` usano solo le regole interne. Spectral parte soltanto con `--engine spectral` esplicito: senza lo strumento installato da `not_run` (`TOOL_NOT_FOUND`). Il motore usato e nel campo `engine` del risultato. Con Spectral, `severity` 0 diventa `LINT_ERROR`, 1 `LINT_WARNING`, le altre si ignorano; uscita 0 senza testo = nessun rilievo; uscita illeggibile o oltre 120 s da `error` `TOOL_FAILED`.
- Perche Spectral e su richiesta e in un ambiente ristretto: caricherebbe da solo un `.spectral.yaml` del progetto (funzioni JavaScript = codice eseguito dal contenuto del repository) e seguirebbe `$ref` remoti o su altri file (rete). Quindi: regole spedite con il plugin (`references/spectral-ruleset.yaml`, `--ruleset`), cartella di lavoro temporanea, rifiuto del contratto se ha `$ref` non locali (`not_run` `EXTERNAL_REF_PRESENT`, lo strumento non parte), e con un lanciatore `.cmd`/`.bat` rifiuto degli argomenti con `& | < > ^ %` (`ARGS_INVALID`). Le stesse regole valgono per ogni strumento esterno (oasdiff).
- La regola degli esempi (`EXAMPLE_MISSING`) gira con ogni motore, anche con Spectral.
- Regole interne, `LINT_ERROR`: `openapi` non `3.x`; `info.title` o `info.version` mancanti; `paths` assente; operazione senza `responses`; `operationId` duplicato; parametro di percorso `{x}` non dichiarato `in: path` con `required: true`; `$ref` locale che non si risolve. `LINT_WARNING`: operazione senza `operationId` o senza `summary`/`description`; `$ref` esterno (non si segue mai, nessuna rete). `EXAMPLE_MISSING`: `requestBody` o risposta `2xx` con contenuto senza `example`, `examples` o `example` nello schema.
- Stato `fail` con almeno un `LINT_ERROR` o `EXAMPLE_MISSING`, altrimenti `pass` (gli avvisi non bloccano). Un contratto AsyncAPI da `not_run` `CONTRACT_FORMAT_UNSUPPORTED`. File oltre 5 MB o oltre 200000 nodi da `fail` `INPUT_TOO_LARGE`.
- Il conteggio dei nodi vale la dimensione espansa: un alias YAML riusato conta a ogni riferimento. Un contratto legittimo ma molto grande, che riusa molto gli alias, puo superare il tetto: in quel caso si espandono o si riducono gli alias (i `$ref` di OpenAPI non contano come alias YAML e non hanno questo limite).
- Il conteggio dei nodi non limita la dimensione dell'uscita: una stringa lunga riusata per alias conta un nodo solo. Per questo ogni testo preso dal contratto entra nei messaggi, in `where` e negli extra tagliato a 200 caratteri (con `…`).
- I `$ref` circolari non bloccano il controllo: si seguono con un insieme di riferimenti visitati e una profondita massima.

### `api-breaking.py`

- Motori: `auto` (predefinito) e `internal` usano solo le regole interne; oasdiff parte soltanto con `--engine oasdiff` esplicito, con le stesse protezioni di Spectral (cartella di lavoro temporanea, rifiuto con `$ref` non locali in uno dei due contratti: `not_run` `EXTERNAL_REF_PRESENT`; strumento assente: `not_run` `TOOL_NOT_FOUND`). Con oasdiff (`oasdiff breaking <vecchio> <nuovo> -f json`) ogni voce di livello `ERR` e una modifica. Il motore usato e nel campo `engine`, le modifiche in `changes` (`rule`, `method`, `path`, `detail`).
- Regole interne, ognuna `BREAKING_CHANGE` (il `where` e descritto sotto): `PATH_REMOVED`; `OPERATION_REMOVED` (metodo tolto da un percorso che resta); `PARAM_REQUIRED_ADDED` (parametro nuovo obbligatorio o facoltativo diventato obbligatorio); `REQUEST_BODY_REQUIRED`; `REQUEST_PROPERTY_REQUIRED_ADDED` (proprieta aggiunta a `required` nello schema della richiesta); `RESPONSE_REMOVED` (risposta `2xx` tolta); `RESPONSE_PROPERTY_REMOVED` (proprieta tolta dallo schema di una risposta `2xx`); `TYPE_CHANGED` (tipo di un parametro o di una proprieta cambiato; con i tipi in lista di OpenAPI 3.1, e con `nullable: true` che vale `null`, conta un tipo che la richiesta non accetta piu o che la risposta aggiunge); `REQUEST_MEDIA_REMOVED` e `RESPONSE_MEDIA_REMOVED` (media type tolto dal corpo della richiesta, anche perche il corpo non c'e piu, o da una risposta `2xx`; parametri e maiuscole non contano, un intervallo come `*/*` comprende i suoi tipi); `REQUEST_ENUM_VALUE_REMOVED` (valore tolto da un `enum` della richiesta o di un parametro; solo valori scalari). I requisiti di sicurezza non si confrontano.
- Nuovi endpoint, parametri facoltativi, proprieta facoltative nelle risposte e nuovi codici di risposta sono compatibili. Gli schemi si confrontano con i `$ref` locali risolti, senza ricorsione e con ogni coppia di schemi visitata una volta (i `$ref` circolari terminano). Stato `fail` con almeno una modifica, altrimenti `pass`.
- Gli schemi `allOf` si uniscono (proprieta, `required` e valori comuni di `enum`); `oneOf`/`anyOf` non si confrontano. I percorsi con parametri si abbinano ignorando il nome (`/a/{id}` = `/a/{userId}`). Il confronto ha un solo budget di passi per tutta l'analisi (costruzione del grafo delle coppie di schemi, visita per il report, percorsi resi e voci raccolte; oltre `MAX_NODES`: `fail` `INPUT_TOO_LARGE`).
- Gli strumenti esterni (oasdiff e Spectral) non leggono mai il file dell'utente: ricevono una copia JSON canonica del documento gia validato, scritta nella cartella temporanea. Un `$ref` non stringa vale come `$ref` esterno. La copia ha un tetto di 20 MB (`MAX_CANONICAL_BYTES`): gli alias YAML che la gonfiano oltre il tetto danno `fail` `INPUT_TOO_LARGE` e lo strumento non parte. Le coppie di schemi formano un grafo costruito una volta per analisi.
- Dove si segnala una modifica (`where`):
  - le regole sull'operazione (percorso, metodo, parametri, corpo, risposta tolta) e i cambi nella parte inline dello schema di un'operazione: `<METODO> <percorso>`;
  - ogni `$ref` locale (`#/...`, non solo `#/components/schemas/...`: anche `#/components/responses/R`, `#/components/requestBodies/B` o `#/x-.../S`) e un confine condiviso: un cambio oltre il confine si segnala una sola volta, con `where` = il testo esatto del `$ref` e il dettaglio "... (schema X)" (X = nome del componente per `#/components/schemas/X`, altrimenti il `$ref` intero);
  - `SCHEMA_CHANGED`: ogni operazione che usa direttamente (dalla sua parte inline) un confine da cui si arriva a un cambio riceve una voce "usa lo schema X nella richiesta, che ha modifiche incompatibili" (o "nella risposta"), con `where` = `<METODO> <percorso>`; richiesta e risposta restano due voci. Un componente che cambia solo attraverso altri componenti si segnala con il `$ref` che l'operazione usa direttamente.
- Ordine: regole sulle operazioni, poi i cambi sui confini condivisi (la causa), poi i cambi inline e le voci `SCHEMA_CHANGED`.
- Tetto: si raccolgono al massimo 1000 voci (`changes`), le altre si contano soltanto; `changes_total` e il conteggio vero e dopo le 1000 voci c'e un dettaglio "... altre N modifiche omesse". Stato `fail` se `changes_total` > 0.
- Misura delle voci: ogni testo preso dal contratto (nome di proprieta, `$ref`, percorso, parametro, tipo, media type) entra in `detail`, `where` e `changes` con al massimo 200 caratteri, con `…` se tagliato; il percorso di una proprieta molto profonda mostra la parte finale (circa 1000 caratteri) preceduta da `…`. Le voci oltre le 1000 si contano senza costruirne il testo.

Un adattatore mancante o uno strumento esterno non installato dà `not_run`. Se uno manca o restituisce `not_run`, dichiaralo nel report: il controllo non è eseguito e non vale come successo.
