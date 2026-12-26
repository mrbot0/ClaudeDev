---
name: review
description: "User command of the Agentic Virtual Team: review existing code, a branch or a pull request with the review flow."
argument-hint: "[percorso, ramo o PR]"
---

# review

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:review` per rivedere codice esistente. Funziona anche in CI.

## Procedura

1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. Da quel momento lavori come `EngineeringManager` nella sessione principale.
2. Esegui il flusso `review` come dice `orchestrate-flow` (la pagina del flusso `review` è tra i riferimenti di quella skill), con la richiesta dell'utente: $ARGUMENTS
   Se `$ARGUMENTS` è vuoto, chiedi all'utente una sola domanda per ottenere la richiesta.
3. Note del comando:
- In CI le approvazioni passano dalla pull request (spec 5.3): non attendere risposte in chat.
- Partono i revisori del nucleo. I revisori che non sono installati vengono dichiarati all'utente e saltati, con il ruling di salto di `orchestrate-flow`.
- Il flusso produce rilievi e non modifica il codice.
