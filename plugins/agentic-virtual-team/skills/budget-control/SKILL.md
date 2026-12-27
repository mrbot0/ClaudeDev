---
name: budget-control
description: How the Agentic Virtual Team tracks token cost against the run budget - estimate, report and threshold check - and what to do when the budget is tight or exceeded.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# budget-control

## Quando usare questa skill

La usa `ModelBudgetMeta` (consulente di costo, solo consultivo) all'avvio di un flusso per la stima, a fine di ogni fase e wave per il consuntivo, e quando il consumo supera l'80% del budget. L'`EngineeringManager` ne legge il rapporto.

## Stimare

All'avvio di un flusso:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/budget-control/scripts/budget.py" --root "${CLAUDE_PROJECT_DIR}" estimate --flow <flusso>
```

Stima per fase dai profili e dalle medie storiche. `NO_HISTORY` vuol dire che non c'è storico: la stima è quella di default e va dichiarata come tale.

## Registrare il consumo

Lo esegue l'`EngineeringManager` dopo ogni `scheduler.py done`, con il conteggio dei token restituito dallo strumento `Agent` (E12):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/budget-control/scripts/budget.py" --root "${CLAUDE_PROJECT_DIR}" add --agent <Agente> --task <ID-task> --tokens <N>
```

`--model <modello>` è facoltativo: se manca vale il modello registrato dallo scheduler per quell'agente e quel task. Il comando riscrive `stato/budget.json` e ricalcola `tight`, che vale `true` dall'80% del budget (`budget.run_max_tokens`) e che `model-select.py` legge. Se lo strumento non restituisce i token, dichiaralo nel riepilogo di fase: il consuntivo è incompleto.

Il budget vale per esecuzione registrata: con un flusso in `stato/flusso.json` `add`, `report` e `check` contano solo le voci con `at` non precedente al suo `recorded` (le voci delle esecuzioni precedenti restano nel file e servono solo alle medie di `estimate`); senza flusso registrato contano tutte. Una voce di `budget.json` con `tokens` che non è un intero >= 0 o con `at` non valido è `STATE_CORRUPT` (`error`).

## Consuntivo

```
python "${CLAUDE_PLUGIN_ROOT}/skills/budget-control/scripts/budget.py" --root "${CLAUDE_PROJECT_DIR}" report [--phase <fase>] [--wave <W>]
```

Mostra il consumo per agente, modello e fase. Riporta i numeri dello script, non stime a memoria.

## Controllare le soglie

```
python "${CLAUDE_PLUGIN_ROOT}/skills/budget-control/scripts/budget.py" --root "${CLAUDE_PROJECT_DIR}" check
```

Restituisce `tight: true/false` e la percentuale consumata. `tight` è il segnale "budget stretto" che `model-select.py` usa per la scelta del modello.

| Codice | Soglia | Che cosa fai |
|---|---|---|
| `BUDGET_WARNING` | 80% o più | avvisa l'`EngineeringManager`; proponi di saltare gli agenti non critici o di cambiare modello dove la gamma lo permette |
| `BUDGET_EXCEEDED` | oltre il budget | proponi di saltare i non critici; se non basta, l'`EngineeringManager` chiede all'utente se aumentare il budget: una `APR` di tipo `action`, mai `approval`, con la riga `budget run: <token totali>` da sola e le opzioni `approve` e `reject` (skill `user-checkpoint`) |

## Limiti

- Non cambi da solo il budget dell'utente.
- Non fai scendere di modello gli agenti di sicurezza né i compiti protetti (sezione 15.1 del file dei formati: gamma per agente).
- Sei consultivo: proponi, non avvii né fermi agenti.
- Se lo script manca o dà `not_run`, dichiaralo nel rapporto: non è mai un successo.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `budget.py add --agent A --task T --tokens N [--model M]` | registra il consumo di un agente e ricalcola `tight` | `ARGS_INVALID` (token negativi), `UNKNOWN_AGENT` |
| `budget.py estimate --flow F` | stima per fase dai profili e dalle medie storiche | `NO_HISTORY` (stima di default dichiarata) |
| `budget.py report [--phase F] [--wave W]` | consumo per agente, modello, fase | n/d |
| `budget.py check` | `tight: true/false` e percentuale consumata | `BUDGET_WARNING` (80% o più), `BUDGET_EXCEEDED`, `STATE_CORRUPT` |
