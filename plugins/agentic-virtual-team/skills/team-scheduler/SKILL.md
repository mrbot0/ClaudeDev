---
name: team-scheduler
description: Rules and commands for starting agents in the Agentic Virtual Team through the scheduler, which enforces the active-agent limit, dependencies, priorities and model choice.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# team-scheduler

## Quando usare questa skill

Ogni volta che devi mettere in coda, avviare, chiudere o annullare un agente, e quando leggi lo stato della coda. La usa l'`EngineeringManager`; i responsabili non avviano agenti.

## Mai avviare a occhio

Ogni avvio di agente passa dallo scheduler. Lo scheduler applica i limiti (agenti attivi, sviluppatori in parallelo), le dipendenze, le priorità e la scelta del modello. Non decidi tu quanti agenti partono, né con quale modello. Non rilanci mai lo stesso agente con lo stesso modello e nessun cambiamento.

Priorità: 1 percorso critico, 2 sicurezza e correttezza, 3 qualità e prestazioni, 4 documentazione, lezioni, diario.

## Ciclo normale

1. **Metti in coda**:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" enqueue --agent <Agente> --task <ID-task> --task-type <tipo> --priority <1-4> [--depends-on <T1,T2>] [--reason "<motivo>"]
```

2. **Anteprima** di chi può partire ora (non scrive nulla):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" next [--max <N>]
```

3. **Avvio.** Senza `--model` lo scheduler sceglie il modello, registra la voce `MSEL` e avvia, in un solo comando. Restituisce `model` e `model_selection`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" start --agent <Agente> --task <ID-task>
```

Se le dipendenze non sono finite dà `DEPENDENCY_PENDING`: non avviare, aspetta. Se la scelta del modello fallisce la voce resta in coda e nessuna voce `MSEL` viene scritta.

4. **Lancia l'agente** con lo strumento `Agent`: `subagent_type: "agentic-virtual-team:<nome-agente>"` e `model: <alias restituito da start>`.
5. **Chiusura** quando l'agente restituisce il contratto di stato:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" done --agent <Agente> --task <ID-task> --status <stato>
```

Subito dopo `done` registra il consumo con i token restituiti dallo strumento `Agent`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/budget-control/scripts/budget.py" --root "${CLAUDE_PROJECT_DIR}" add --agent <Agente> --task <ID-task> --tokens <N>
```

Se lo strumento non restituisce i token, dichiaralo nel riepilogo di fase: il consuntivo è incompleto.

`done` sblocca i dipendenti e li elenca in `unblocked`. `--status` accetta `DONE`, `DONE_WITH_CONCERNS`, `NEEDS_CONTEXT`, `BLOCKED` e `error`. `error` vale solo per il guasto dell'agente o dell'API (non è uno stato del contratto di `progress.py finish`, che non lo accetta).

## Annullare una voce in coda

Una voce in coda diventata inutile (piano cambiato, passo saltato) si annulla, non si lascia ferma:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" cancel --agent <Agente> --task <ID-task> --reason "<motivo>"
```

`cancel` toglie la voce dalla coda, la registra in `cancelled` e restituisce `blocked_dependents` con un avviso `DEPENDENTS_BLOCKED` per ogni task in coda che non può più partire. Attenzione: segnala solo i dipendenti **diretti**. Anche i dipendenti indiretti (quelli dei dipendenti) restano bloccati: annullali a tua volta o ripianificali, uno per uno. Non lasciare mai un task in coda che non partirà.

## Rilanciare un task

Dopo `done` la voce è uscita dalla coda: un nuovo `start` darebbe `NOT_QUEUED`. Ogni rilancio (`NEEDS_CONTEXT`, `BLOCKED`, secondo tentativo dopo `error`, giro di correzione) segue sempre due passi:

1. `enqueue` di nuovo lo stesso agente sullo stesso task (stessi `--task-type` e `--priority`);
2. `start`:
   - **stesso modello**: `start --agent A --task T --model <modello precedente>`. Il modello è esplicito, quindi non c'è una nuova scelta e non si scrive una nuova voce `MSEL`. Un `start` semplice, senza `--model`, sceglierebbe di nuovo il modello;
   - **escalation**: `model-select.py select ...` e poi `start --model M --selection MSEL-n` (vedi sotto).

## Errore di un agente

Se un agente fallisce per un errore dell'API o dello strumento (non per il lavoro):

1. `done --status error` per quel task;
2. **un solo** nuovo tentativo automatico (rilancio come sopra, con lo stesso modello);
3. se fallisce ancora, il task è `BLOCKED`: segnalalo all'utente con il motivo.

## `BLOCKED` e giri di correzione: escalation

Quando un agente restituisce `BLOCKED`, in quest'ordine:

1. **manca contesto**: fornisci la fetta mancante e rilancia con lo stesso modello (`enqueue`, poi `start --model <modello precedente>`);
2. **serve più ragionamento**: rilancia con `--hint +1` motivato (sale di un livello entro la gamma dell'agente);
3. **task troppo grande**: il `WavePlanner` lo divide (aggiornamento della wave e nuova validazione);
4. **piano sbagliato**: ruling sulla correzione (skill `rulings`) e rilancio con il ruling nel brief.

Per le escalation scegli il modello a mano e poi avvia con quella scelta:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/model-select.py" --root "${CLAUDE_PROJECT_DIR}" select --agent <Agente> --task <ID-task> --task-type <tipo> [--fix-round <N> --previous-model <alias>] [--hint +1 --hint-reason "<motivo>"]
```

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" start --agent <Agente> --task <ID-task> --model <alias> --selection <MSEL-n>
```

Nei giri di correzione 4-5 (da `fix_loop.escalate_from_round`) usa `--fix-round` e `--previous-model`: l'agente è nuovo e il modello sale di un livello. Per capire una scelta già fatta:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/model-select.py" --root "${CLAUDE_PROJECT_DIR}" explain --id <MSEL-n>
```

I modelli sono sempre alias `haiku`, `sonnet` o `opus`. Gli agenti di sicurezza e i compiti protetti non scendono di modello.

## Leggere lo stato

```
python "${CLAUDE_PLUGIN_ROOT}/skills/team-scheduler/scripts/scheduler.py" --root "${CLAUDE_PROJECT_DIR}" status
```

Mostra gli agenti attivi, la coda, i posti liberi e i limiti. Se `next` restituisce un elenco vuoto con `FLOW_HALTED`, il flusso è fermo: mostra il motivo all'utente e non avviare nulla. Un elenco vuoto senza codice vuol dire che nessuna voce è pronta (dipendenze o limiti): guarda `status`. Le voci scartate da `next` compaiono come avvisi con il loro codice.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `scheduler.py enqueue --agent A --task T --task-type K --priority P [--depends-on T1,T2] [--reason S]` | aggiunge alla coda (con lock) | `UNKNOWN_AGENT`, `TASK_TYPE_NOT_ALLOWED`, `ALREADY_ACTIVE` (già in coda o attivo), `DEPENDENCY_CYCLE`, `STATE_LOCKED` |
| `scheduler.py next [--max N]` | anteprima, nessuna scrittura: `batch` di `{agent, task, task_type, model, msel}` (`msel` è la scelta proposta, non ancora registrata) | `FLOW_HALTED` (avviso) |
| `scheduler.py start --agent A --task T [--model M --selection MSEL-n]` | sposta da coda ad attivi; senza `--model` sceglie e registra il modello | `NOT_QUEUED`, `FLOW_HALTED`, `ARGS_INVALID`, `DEPENDENCY_PENDING`, `LIMIT_REACHED`, `STATE_LOCKED` |
| `scheduler.py done --agent A --task T --status S` | sposta in `done`, sblocca i dipendenti | `NOT_ACTIVE`, `STATE_LOCKED` |
| `scheduler.py cancel --agent A --task T --reason S` | toglie dalla coda, registra in `cancelled` | `DEPENDENTS_BLOCKED` (avviso) |
| `scheduler.py status` | coda, attivi, posti liberi, limiti | n/d |
| `model-select.py select --agent A --task T --task-type K [--fix-round N --previous-model M] [--hint +1/-1 --hint-reason S]` | voce `MSEL` completa, scritta in `stato/modelli/` | `TASK_TYPE_NOT_ALLOWED`, `UNKNOWN_AGENT`, `ARGS_INVALID`, `CONFIG_INVALID` |
| `model-select.py explain --id MSEL-n` | spiegazione leggibile della scelta | `MSEL_NOT_FOUND` |

Un segnale mancante non dà un codice: vale 0 e compare in `missing_signals` della voce `MSEL`; dichiaralo. Il modello scelto resta sempre nella gamma dell'agente. L'uscita è un solo JSON; `status` `pass` (0), `fail` (1), `error` (2), `not_run` (3): solo `pass` vale come riuscito.
