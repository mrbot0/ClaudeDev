---
name: orchestrate-flow
description: How the Engineering Manager runs an Agentic Virtual Team flow phase by phase, with gates, approvals and notifications. Load at the start of any team command.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# orchestrate-flow

## Quando usare questa skill

All'inizio di ogni comando del team (`new-project`, `feature`, `fix`, `review`, `ingest-docs`, `status`, `resume`). La usa l'`EngineeringManager` nella sessione principale, insieme a `team-protocol` e `team-scheduler`. Chi decide non esegue: non scrivi codice né documenti di progetto, non approvi al posto dell'utente e non avvii agenti senza lo scheduler.

## Classificare la richiesta

Se il comando indica già il flusso, la classificazione è fatta. Altrimenti usa la tabella.

| La richiesta dice | Flusso |
|---|---|
| software nuovo da zero | `new-project` |
| nuova funzionalità su un progetto esistente | `feature` |
| un difetto da correggere | `fix` |
| rivedere codice esistente | `review` |
| leggere e capire dei documenti | `ingest-docs` |

- Se la richiesta è ambigua, fai all'utente **una sola domanda**.
- Se mescola più flussi (per esempio "aggiungi una funzione e rilascia"), esegui i flussi in sequenza e dichiaralo all'utente.
- Flussi non presenti nel nucleo (`port`, `release`, `business`, `studio`, `mail`, `browser`): di' all'utente che non sono ancora disponibili e fermati.

Prima del flusso, se manca `.team-memory/config/project.yaml`, inizializza la configurazione:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/orchestrate-flow/scripts/flow-profile.py" --root "${CLAUDE_PROJECT_DIR}" init
```

Poi leggi il profilo del flusso e registralo in `stato/`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/orchestrate-flow/scripts/flow-profile.py" --root "${CLAUDE_PROJECT_DIR}" <flusso>
```

Il risultato elenca le fasi con le condizioni `when` già valutate. Una pagina per flusso, con fasi, agenti e punti di approvazione, è in `references/flows/`.

## Ciclo di una fase

Per ogni fase del profilo, nell'ordine:

1. **Metti in coda** il responsabile della fase (o gli agenti del passo, se la fase non ha responsabile):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" enqueue --agent <Agente> --task <ID-task> --task-type <tipo> --priority <1-4> [--depends-on <T1,T2>] [--reason "<motivo>"]
```

2. **Guarda chi parte** (anteprima, non scrive):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" next
```

3. **Avvia** ogni agente di `batch` (sceglie e registra il modello, restituisce `model` e `model_selection`):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" start --agent <Agente> --task <ID-task>
```

4. **Lancia l'agente** con lo strumento `Agent`: `subagent_type: "agentic-virtual-team:<nome-agente>"` (nome in kebab-case, per esempio `agentic-virtual-team:development-lead`), `model: <alias restituito da start>` e un prompt con l'obiettivo di fase (o il brief del task) e il percorso della fetta di contesto dell'agente.
5. **Chiudi** con lo stato restituito dall'agente:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" done --agent <Agente> --task <ID-task> --status <stato>
```

6. **Piano di un responsabile.** Se il responsabile restituisce un piano di assegnazione, validalo (skill `lead-planning`) e metti in coda gli agenti del piano. Il responsabile ha già terminato: non resta attivo. Per la fase `sviluppo` il ciclo per task (avvio, revisione, giri di correzione, escalation) lo esegui tu nella sessione principale seguendo la skill `wave-execution`.
7. **Contratti di stato.** `DONE`: prosegui. `DONE_WITH_CONCERNS`: leggi i dubbi; se toccano correttezza o ambito, risolvili prima di andare avanti, se sono osservazioni annotale. `NEEDS_CONTEXT`: fai preparare la fetta mancante a `ContextKnowledge` (se non è installato, vedi sotto) e rilancia lo stesso task con la procedura di rilancio di `team-scheduler` (`enqueue`, poi `start --model <modello precedente>`). `BLOCKED`: segui la gestione in `team-scheduler`.
8. **Chiusura di fase.** Avvia `DecisionScribe` (se installato) ed esegui il gate:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/orchestrate-flow/scripts/phase-gate.py" --root "${CLAUDE_PROJECT_DIR}" <fase> [--wave <W>]
```

Se il gate non dà `pass` non passare alla fase successiva.

## Gate

| Gate | Che cosa fai |
|---|---|
| `approval` | Fai preparare il messaggio a `ProjectReporter`, presentalo all'utente, registra la risposta (skill `user-checkpoint`). La fase resta in `gate` finché non c'è una risposta positiva. |
| `notification` | Presenta il messaggio all'utente e prosegui. |
| `wave_exit` | Controllo di uscita della wave (skill `wave-exit-gate`). |
| `none` | Nessun controllo oltre ai passi chiusi. |

Codici di `phase-gate.py`: `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `OPEN_BLOCKER`, `STEP_NOT_DONE`. Un gate `not_run` o `error` non vale mai come `pass`: dichiaralo all'utente.

## Presentare all'utente

Usa il messaggio preparato da `ProjectReporter`, mai un riassunto a memoria. Una sola decisione per messaggio. Le approvazioni obbligatorie non si deducono: "l'utente approverebbe di sicuro" non è una risposta.

## Agenti non installati

Un agente è "non installato" quando la pagina del flusso in `references/flows/` lo marca "(non nel nucleo)" (per esempio `DebuggingRCA`, `AcceptanceTraceability`, `FeatureResearch`). Quando il flusso lo richiede:

1. dichiaralo all'utente in una riga;
2. salta il passo (non metterlo in coda, non sostituirlo con un altro agente);
3. registra un ruling con `memory.py decision-add --type ruling` il cui `subject` è `salto:<fase>:<agente>` (esempio completo nella skill `rulings`), con il costo se sbagliato.

`phase-gate.py` tratta come chiuso un passo che ha quel ruling. Se il gate segnala `STEP_NOT_DONE` proprio per un passo saltato con ruling, presenta il salto all'utente come notifica e prosegui.

## Conflitti, errori, budget

- Due responsabili in conflitto: ruling con la priorità sicurezza > correttezza > prestazioni > stile (skill `rulings`). Se il conflitto tocca un requisito approvato, chiedi all'utente.
- Errore di un agente: vedi `team-scheduler`.
- Budget superato: applica la regola di `budget-control`; se non basta, chiedi all'utente se aumentarlo.
- L'utente non risponde a un'approvazione: la fase resta in `gate`, nessun lavoro della fase successiva parte.

## Ripresa

Dopo un'interruzione, o con il comando `resume`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" status
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-execution/scripts/ledger.py" --root "${CLAUDE_PROJECT_DIR}" resume --wave <W>
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/user-checkpoint/scripts/approval.py" --root "${CLAUDE_PROJECT_DIR}" pending
```

Riparti dal primo passo non completato: un task con `complete` nel registro non si riesegue. Se esiste `stato/supervisione/halt.json` il flusso è fermo: mostra il motivo all'utente e non avviare nulla finché non decide lui (nel nucleo nessun agente imposta il fermo). In quel caso `scheduler.py next` restituisce `FLOW_HALTED`.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `flow-profile.py <flusso>` | fasi risolte del flusso, con le condizioni `when` valutate | `FLOW_UNKNOWN`, `CONDITION_INVALID` |
| `flow-profile.py init` | crea `.team-memory/config/` da modelli in un progetto nuovo | n/d |
| `phase-gate.py <fase> [--wave W]` | esito del gate di fase e motivi | `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `OPEN_BLOCKER`, `STEP_NOT_DONE` |

Se uno script manca o dà `not_run`, dichiaralo nel report: non è mai un successo.

## Riferimenti

- `references/flows/new-project.md`
- `references/flows/feature.md`
- `references/flows/fix.md`
- `references/flows/review.md`
- `references/flows/ingest-docs.md`
