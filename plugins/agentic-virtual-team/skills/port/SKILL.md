---
name: port
description: "User command of the Agentic Virtual Team: move an existing system to another language, platform, cloud or database, module by module, proving that the new version behaves like the old one."
argument-hint: "<che cosa portare e dove>"
---

# port

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:port` per spostare un sistema esistente su un altro linguaggio, un'altra piattaforma, un altro cloud o un altro database.

## Procedura

1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. Da quel momento lavori come `EngineeringManager` nella sessione principale.
2. Esegui il flusso `port` come dice `orchestrate-flow` (la pagina del flusso `port` è tra i riferimenti di quella skill), con la richiesta dell'utente: $ARGUMENTS
   Se manca il sorgente o la destinazione, chiedili con una sola domanda.
3. Note del comando:
- Un porting conserva il comportamento, bug compresi. Funzioni nuove e correzioni sono un altro flusso (`feature`, `fix`), dopo.
- Il sorgente deve stare in una cartella dentro la radice del progetto, diversa da quella di destinazione, e non si modifica. Se è altrove, chiedi all'utente il permesso di copiarlo.
- Il vecchio sistema si deve poter eseguire, almeno in prova: senza, l'equivalenza non si può dimostrare. Dillo subito all'utente, non a metà lavoro.
- Una differenza di comportamento la accetta solo l'utente, con la riga esatta preparata da `diff-report.py`.
- Nessun agente tocca database o servizi di produzione. Il passaggio dei dati veri lo fa l'utente.
- Se manca la configurazione del progetto, `orchestrate-flow` ti dice come inizializzarla.
