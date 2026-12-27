---
name: release
description: "User command of the Agentic Virtual Team: release a version to staging and, only with the user's approval for those exact artifacts, to production."
argument-hint: "<versione da rilasciare> [ambiente]"
---

# release

## Quando usare questa skill

Quando l'utente digita `/agentic-virtual-team:release` per rilasciare una versione già sviluppata e accettata.

## Procedura

1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. Da quel momento lavori come `EngineeringManager` nella sessione principale.
2. Esegui il flusso `release` come dice `orchestrate-flow` (la pagina del flusso `release` è tra i riferimenti di quella skill), con la richiesta dell'utente: $ARGUMENTS
   Se manca la versione, chiedila con una sola domanda. Non dedurla dall'ultimo tag.
3. Note del comando:
- La richiesta di questo comando **non** è il sì alla produzione, nemmeno se dice "rilascia in produzione": serve la risposta alla domanda con la riga `deploy production:` preparata dalla checklist.
- Senza un ambiente di produzione in `project.yaml` il flusso si ferma a staging, e lo dichiari.
- `release.signer` (chi firma) e, per un'immagine, `release.platforms` in `project.yaml` servono dal primo rilascio in staging. Se mancano chiedi i valori all'utente prima di avviare gli agenti: non proporre tu un'identità trovata in una firma.
- Nessuno script del plugin rilascia: servono la pipeline o il comando del progetto. Se non ci sono, dillo e fermati.
- Se manca la configurazione del progetto, `orchestrate-flow` ti dice come inizializzarla.
