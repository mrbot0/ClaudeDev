---
name: user-checkpoint
description: Format and recording of user approvals and notifications in the Agentic Virtual Team, with grouped questions, options, consequences and a recommendation.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# user-checkpoint

## Quando usare questa skill

Quando il flusso arriva a un punto in cui l'utente deve decidere (approvazione) o essere informato (notifica): chiusura di requisiti e architettura, rilascio in produzione, scelta tra alternative, rischio accettato. Il messaggio lo prepara `ProjectReporter`, che crea anche la voce `APR` (`approval.py create`) e ne restituisce l'ID nel `summary`. L'`EngineeringManager` presenta il messaggio all'utente e registra la risposta con `approval.py record` su quell'ID: non crea mai la voce.

## Approvazione o notifica

| Tipo | Quando | Effetto sul flusso |
|---|---|---|
| `approval` | decisione dell'utente richiesta dal profilo (punti [A]), azione irreversibile, questione di sicurezza, effetto fuori dal progetto | la fase resta in `gate` finché non c'è una risposta; senza risposta non parte lavoro della fase successiva |
| `action` | il sì a una sola azione chiesta da un agente (scansione completa, aggiornamento major, installazione) | autorizza quell'azione, non chiude la fase: il gate di fase non la conta |
| `notification` | informazione senza decisione (punti [N]) | presenti e prosegui |

Le approvazioni obbligatorie non si deducono e non si registrano al posto dell'utente.

## Struttura del messaggio

Il messaggio ha quattro parti, in quest'ordine:

1. **Che cosa è successo**: il risultato della fase, in poche righe.
2. **Che cosa si chiede**: una sola decisione per messaggio.
3. **Opzioni con le conseguenze**: almeno 2 per un'approvazione, ognuna con `id`, `label` e `consequences`. Ogni `approval` e ogni `action` contiene sempre l'opzione di rifiuto con `id: reject` (per esempio "Non approvo / da rivedere"), con le sue conseguenze. Nelle domande a scelta tra alternative, le opzioni sono le alternative più `reject`. Motivo: il gate considera approvata la fase con qualsiasi risposta diversa da `reject`; senza quell'opzione un rifiuto non si può registrare.
4. **Raccomandazione**: l'`id` dell'opzione che consigli e perché.

Le domande di chiarimento si raggruppano in un solo messaggio; le decisioni no.

## File del messaggio

`approval.py create` legge un file Markdown con questo frontmatter, seguito dal testo da mostrare all'utente:

```markdown
---
question: "Approvi l'architettura B (monolite modulare su PostgreSQL)?"
options:
  - id: A
    label: "Microservizi"
    consequences: "Più costi operativi, scala per servizio"
  - id: B
    label: "Monolite modulare"
    consequences: "Più semplice da gestire, scala verticale fino a NFR-0004"
  - id: reject
    label: "Non approvo / da rivedere"
    consequences: "La fase resta in gate; l'architettura torna in revisione"
recommendation: B
---
Testo del messaggio: che cosa è successo, che cosa si chiede.
```

- Per `approval` e `action` `question` e `options` (almeno 2, tra cui `reject`) sono obbligatori; `recommendation` è l'`id` di una delle opzioni.
- Per una notifica bastano `question` e il testo; le opzioni sono facoltative.

## Registrare

Chi prepara il messaggio (`ProjectReporter`) crea la voce, che restituisce l'ID `APR-nnnn`; l'`EngineeringManager` non esegue `create`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" create --phase <fase> --kind <approval|action|notification> --file <messaggio.md>
```

Le fasi ammesse sono: `contesto`, `requisiti`, `architettura`, `piano`, `sviluppo`, `revisione`, `accettazione`, `rilascio`, `rilascio-produzione`, `business`. Per un'`action` la fase è quella in corso e il messaggio segue il modello dell'approvazione; la domanda e le righe da copiare identiche (`zap full: …`, `approval_line`) arrivano dall'agente che la chiede: non cambiarle. L'`EngineeringManager` presenta il messaggio all'utente com'è. Quando l'utente risponde, registra la risposta sull'ID dato da `ProjectReporter`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" record --id <APR-n> --answer <id-opzione> [--notes "<note>"]
```

La risposta deve essere l'`id` di una delle opzioni; se l'utente rifiuta, registra `reject`. Registra solo ciò che l'utente ha detto. Per vedere le approvazioni senza risposta:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" pending
```

Usalo anche alla ripresa e per il comando `status`.

## Se l'utente non risponde

La fase resta in `gate`; `status` la mostra come in attesa. Non proseguire e non ripetere il messaggio in modo diverso: se l'utente risponde in modo ambiguo, fai una sola domanda di chiarimento.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `approval.py create --phase F --kind approval\|action\|notification --file messaggio.md` | crea la voce `APR` | `PHASE_UNKNOWN`, `SCHEMA_INVALID` |
| `approval.py record --id APR-n --answer X [--notes S]` | registra la risposta dell'utente | `APPROVAL_NOT_FOUND`, `OPTION_UNKNOWN` |
| `approval.py check --id APR-n --line "<riga>"` | dice se l'utente ha approvato proprio quell'azione | `APPROVAL_NOT_FOUND` (anche se non è di tipo `action`), `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `APPROVAL_MISMATCH`, `APPROVAL_COMMITTED` (la voce, con o senza risposta, è già in un commit o nell'indice: può venire da un ramo altrui, serve un'approvazione nuova), `GIT_FAILED` |
| `approval.py pending` | elenco delle approvazioni senza risposta | n/d |
