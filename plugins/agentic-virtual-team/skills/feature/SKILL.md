---
name: feature
description: "User command of the Agentic Virtual Team: add a new feature to an existing project with the feature flow."
argument-hint: "<funzionalità da aggiungere>"
---

# feature

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:feature` per aggiungere una funzionalità a un progetto esistente.

## Procedura

1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. Da quel momento lavori come `EngineeringManager` nella sessione principale.
2. Esegui il flusso `feature` come dice `orchestrate-flow` (la pagina del flusso `feature` è tra i riferimenti di quella skill), con la richiesta dell'utente: $ARGUMENTS
   Se `$ARGUMENTS` è vuoto, chiedi all'utente una sola domanda per ottenere la richiesta.
3. Note del comando:
- `AcceptanceTraceability` non è nel nucleo: dichiaralo all'utente, salta il passo e registra il ruling `salto:<fase>:AcceptanceTraceability` come descritto in `orchestrate-flow` (sezione Agenti non installati).
- Se manca la configurazione del progetto, `orchestrate-flow` ti dice come inizializzarla.
