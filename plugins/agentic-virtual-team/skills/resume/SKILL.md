---
name: resume
description: "User command of the Agentic Virtual Team: resume an interrupted flow from the first step not completed."
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
---

# resume

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:resume` dopo un'interruzione (sessione chiusa, errore, pausa).

## Procedura

1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. Da quel momento lavori come `EngineeringManager` nella sessione principale.
2. Guarda se il flusso è fermo:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/oversight/scripts/flow-halt.py" --root "${CLAUDE_PROJECT_DIR}" status
```

Con `halted: true` segui prima la sezione **Flusso fermo** e non avviare nessun lavoro. Con `STATE_CORRUPT` il flusso resta fermo: mostra il messaggio all'utente, il file lo guarda lui.

3. Segui la sezione **Ripresa** di `orchestrate-flow`: stato dello scheduler, ripresa del registro della wave, approvazioni in attesa, agenti di una sessione chiusa, rilasci rimasti aperti. Riparti dal primo passo non completato; un task già `complete` non si riesegue.
4. Se nulla è in corso, dillo all'utente e proponi `status`.

## Flusso fermo

Il fermo lo ha messo `OversightMonitor` per una violazione critica. Lo toglie solo una risposta vera dell'utente a questa domanda: un "riprendi" generico, l'avvio di questo comando o un sì dato prima del fermo non bastano.

1. Mostra all'utente il motivo del fermo, i fatti in `facts` e l'ultimo audit in `stato/supervisione/`, senza attenuarli. Digli che un sì accetta quei fatti e solo quelli: una violazione nuova ferma di nuovo il flusso.
2. Se la risposta di `status` contiene l'avviso `GIT_FAILED`, il progetto non è un repository git e il sì non si può verificare: l'utente esegue `git init` nella cartella del progetto, poi si prosegue con una domanda nuova. Non eseguirlo tu senza chiederlo.
3. Avvia `ProjectReporter` direttamente, senza `scheduler.py start`, che durante il fermo rifiuta ogni avvio. Chiedigli una voce `APR` di tipo `action`, con la fase in cui il flusso si è fermato, le opzioni `approve` e `reject` e, nella domanda, ogni riga di `lines` da sola e identica:

```yaml
question: |-
  Il flusso è fermo: rilascio in produzione avviato senza approvazione. Vuoi riprenderlo?
  flow resume: PROD_WITHOUT_APPROVAL
```

4. Presenta il messaggio, aspetta la risposta e registrala con `approval.py record` (skill `user-checkpoint`). Non registrare mai una risposta che l'utente non ha dato.
5. Con `approve` togli il fermo, prima di qualsiasi commit di `.team-memory` (una voce già in un commit è rifiutata):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/oversight/scripts/flow-halt.py" --root "${CLAUDE_PROJECT_DIR}" clear --approval APR-0007
```

Poi torna al passo 3 della procedura e rimedia per prima cosa alla violazione.

6. Con `reject`, o senza risposta, il flusso resta fermo: dillo e non avviare nulla.

Se `clear` rifiuta, riporta il codice e non cancellare nulla in `stato/supervisione/`: l'audit segnala un fermo sparito come `HALT_REMOVED`.

- `APPROVAL_STALE`: la risposta è precedente al fermo o già usata; serve una domanda nuova.
- `STATE_CORRUPT`: `halt.json` o il registro `fermi.jsonl` è rovinato. Lo sistema l'utente, ripristinandolo da una copia; il registro può anche metterlo da parte con un altro nome. Poi ripeti `clear`.

Se serve un nuovo controllo durante il fermo, avvia `OversightMonitor` direttamente con lo strumento `Agent`, senza scheduler.

Indicazioni dell'utente (se ci sono): $ARGUMENTS
