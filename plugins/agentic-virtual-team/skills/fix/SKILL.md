---
name: fix
description: "User command of the Agentic Virtual Team: fix a bug with the fix flow."
argument-hint: "<descrizione del bug>"
---

# fix

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:fix` per correggere un difetto.

## Procedura

1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. Da quel momento lavori come `EngineeringManager` nella sessione principale.
2. Esegui il flusso `fix` come dice `orchestrate-flow` (la pagina del flusso `fix` è tra i riferimenti di quella skill), con la richiesta dell'utente: $ARGUMENTS
   Se `$ARGUMENTS` è vuoto, chiedi all'utente una sola domanda per ottenere la richiesta.
3. Note del comando:
- ID dei task del flusso: sviluppatore `W01-T01`, revisioni `W01-review` (tabella in `orchestrate-flow`).
- `DebuggingRCA` non è nel nucleo: dichiaralo all'utente, salta il passo e registra il ruling `salto:<fase>:DebuggingRCA` come descritto in `orchestrate-flow` (sezione Agenti non installati).
- Se manca la configurazione del progetto, `orchestrate-flow` ti dice come inizializzarla.
