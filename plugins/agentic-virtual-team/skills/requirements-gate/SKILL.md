---
name: requirements-gate
description: Closing criteria of the requirements phase of the Agentic Virtual Team - how to read the requirements scripts and when to pass to the user for approval.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# requirements-gate

## Quando usare questa skill

A fine della fase `requisiti` dei flussi `new-project` e `feature`, quando `ProductLead` viene richiamato per decidere se la fase si può chiudere. Il gate non scrive requisiti: li scrive `RequirementsElicitation`.

## Criteri di chiusura

Il gate passa se **tutte** queste condizioni sono vere:

1. `req-doc.py validate` dà `pass`;
2. nessun difetto `bloccante` aperto;
3. ogni domanda aperta ha una risposta, oppure l'utente l'ha accettata come rischio con una approvazione (`APR`).

Poi serve l'approvazione dell'utente (`APR` con risposta positiva) per chiudere la fase.

## Eseguire gli script

Gli script appartengono alle skill `requirements-elicitation` e `requirements-quality`; la loro interfaccia completa è descritta lì.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-elicitation/scripts/req-doc.py" --root "${CLAUDE_PROJECT_DIR}" validate <documento-requisiti>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-lint.py" --root "${CLAUDE_PROJECT_DIR}" <documento-requisiti>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-coverage.py" --root "${CLAUDE_PROJECT_DIR}" <documento-requisiti>
```

Se uno script non c'è o dà `not_run` o `error`, il gate non passa: dichiaralo nel report. Mai presentarlo come riuscito.

## Leggere gli esiti

| Esito | Che cosa fai |
|---|---|
| `req-doc.py` `fail` | il documento non è valido: rimanda a `RequirementsElicitation` con i dettagli |
| `req-lint.py` `fail` | lo script segnala parole e numeri (`TBD_FOUND`, `WEAK_VERB`, `AMBIGUOUS_TERM`, `NUMBER_WITHOUT_UNIT`) ma non assegna la gravità della tassonomia: rimanda a `RequirementsQuality`, che la assegna nel rapporto dei difetti |
| rapporto di `RequirementsQuality` con difetti `bloccante` | la fase non si chiude |
| rapporto di `RequirementsQuality` con soli difetti `da chiarire` o `suggerimento` | li elenchi all'utente nel messaggio, non fermano il gate |
| `req-coverage.py` con `NFR_CATEGORY_MISSING` | manca una categoria di requisiti non funzionali: rimanda a `RequirementsQuality` |
| domanda aperta senza risposta | torna all'utente con una domanda (raggruppate) |
| difetto "da chiarire" per risposte che contraddicono un documento fornito | il gate non passa finché l'utente non sceglie, con citazione di entrambe le fonti |

## Quando passare all'utente

Quando le tre condizioni sono vere: fai preparare il messaggio (skill `user-checkpoint`, fase `requisiti`, tipo `approval`) e non chiudere la fase senza la risposta. Se i giri di intervista sono più di 3 senza convergere, proponi all'utente un prototipo o l'elenco dei punti aperti da decidere. Non decidere tu su requisiti in conflitto con documenti dell'utente.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `req-doc.py validate <documento>` | valida il documento dei requisiti (skill `requirements-elicitation`) | vedi quella skill |
| `req-lint.py <documento>` | segnaposto, verbi deboli, parole ambigue e numeri senza unità, senza gravità (skill `requirements-quality`) | vedi quella skill |
| `req-coverage.py <documento>` | categorie di requisiti non funzionali richieste e mancanti (skill `requirements-quality`) | vedi quella skill |
