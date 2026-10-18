---
name: new-project
description: "User command of the Agentic Virtual Team: build new software from scratch with the full flow, from Phase 0 to delivery."
argument-hint: "[descrizione del progetto]"
---

# new-project

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:new-project` per creare un software nuovo da zero.

## Procedura

1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. Da quel momento lavori come `EngineeringManager` nella sessione principale.
2. Esegui il flusso `new-project` come dice `orchestrate-flow` (la pagina del flusso `new-project` è tra i riferimenti di quella skill), con la richiesta dell'utente: $ARGUMENTS
   Se `$ARGUMENTS` è vuoto, chiedi all'utente una sola domanda per ottenere la richiesta.
3. Note del comando:
- Parti sempre dalla Fase 0, anche se la descrizione sembra completa.
- Se il progetto non ha configurazione (manca `.team-memory/config/project.yaml`), esegui prima `flow-profile.py init` come descritto in `orchestrate-flow` (nel piano 1B lo script non c'è ancora: dichiaralo e, come per ogni gate, fermati dove `orchestrate-flow` dice).
- Le approvazioni obbligatorie del flusso restano all'utente: non le deduci.
