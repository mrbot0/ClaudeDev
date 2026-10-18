---
name: status
description: "User command of the Agentic Virtual Team: show phase, wave, queue, stale work and pending approvals of the current project."
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
---

# status

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:status` per sapere a che punto è il progetto. Non carica `orchestrate-flow` e non avvia agenti: legge soltanto.

## Procedura

1. Stato della coda e dei lavori:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" status
```

2. Lavori in corso (`now` elenca i task attivi; la wave si ricava dagli ID dei task, per esempio `W03-T02` è la wave `W03`):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/progress.py" --root "${CLAUDE_PROJECT_DIR}" now
```

3. Approvazioni in attesa:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" pending
```

4. Mostra all'utente, in breve:
   - i task attivi e la loro wave (dagli ID dei task);
   - la fase corrente, solo se risulta da `stato/` (`now` non la riporta); altrimenti dì che non è disponibile;
   - la coda (chi aspetta, chi è in corso);
   - i lavori fermi (avviati e mai chiusi);
   - le approvazioni in attesa;
   - il link a `docs/riepilogo-progetto.md`, se il file esiste.
5. Se esiste `stato/supervisione/halt.json` il flusso è fermo: riporta il motivo che contiene.
6. Uno script che dà `not_run` o `error` non è un successo: dillo all'utente e mostra che cosa manca.

Richiesta dell'utente (se c'è): $ARGUMENTS
