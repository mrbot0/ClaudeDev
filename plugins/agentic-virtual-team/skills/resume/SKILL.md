---
name: resume
description: "User command of the Agentic Virtual Team: resume an interrupted flow from the first step not completed."
---

# resume

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:resume` dopo un'interruzione (sessione chiusa, errore, pausa).

## Procedura

1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. Da quel momento lavori come `EngineeringManager` nella sessione principale.
2. Segui la sezione **Ripresa** di `orchestrate-flow`: stato dello scheduler, ripresa del registro della wave, approvazioni in attesa. Riparti dal primo passo non completato; un task già `complete` non si riesegue.
3. Se esiste `stato/supervisione/halt.json` il flusso è fermo: mostra il motivo all'utente e non avviare nulla finché non decide lui.
4. Se nulla è in corso, dillo all'utente e proponi `status`.

Indicazioni dell'utente (se ci sono): $ARGUMENTS
