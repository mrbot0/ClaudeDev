# Agentic Virtual Team (fasi 1A, 1B e 1C-1)

## Scopo

Plugin `agentic-virtual-team` (sigla AVT). Fase 1A: fondamenta, cioè una libreria Python (`lib/avt`) e sette script a riga di comando che gestiscono memoria condivisa, prenotazione dei file, avanzamento, registro delle ondate, scheduler, scelta del modello e approvazioni dell'utente. Fase 1B: 26 agenti, 44 skill, 15 comandi e un hook di livello 1. Fase 1C-1: nove script del manager (profilo dei flussi, gate di fase, validazione dei piani di assegnazione, controllo dei contratti, brief e pacchetto di revisione dei task, instradamento dei revisori, gate di uscita della wave, budget). Gli script non usano rete né input interattivo e scrivono solo nei comandi di scrittura espliciti.

Ogni script stampa su stdout **un solo** JSON con `tool`, `version`, `status`, `summary`, `details`, `duration_ms`. `status` è `pass` | `fail` | `error` | `not_run` con codici di uscita 0 | 1 | 2 | 3. Senza argomenti, o senza radice del progetto, lo script risponde con codice 2 e `ARGS_INVALID` / `ROOT_MISSING`.

## Struttura

```
.claude-plugin/plugin.json   manifest del plugin
agents/                      26 agenti
hooks/hooks.json             hook di livello 1 (PostToolUse)
tests/pending-scripts.yaml   script citati dalle skill e previsti nei piani 1C-2, 1C-3, 1C-4
lib/avt/                     libreria condivisa (orario, ID, lock, percorsi, risultati, ...)
skills/<skill>/scripts/      script a riga di comando
tests/                       test pytest (pythonpath = lib, da pytest.ini nella radice del repository)
requirements.txt             PyYAML>=6.0
```

## Test

```
pip install -r requirements.txt pytest
python -m pytest
```

## Script

Tutti accettano `--root <cartella>` (in alternativa a `AVT_PROJECT_ROOT`). Percorsi relativi a `plugins/agentic-virtual-team/`.

| Script | Esempio |
|---|---|
| `skills/team-protocol/scripts/memory.py` | `python memory.py next-id DEC` |
| `skills/coordination-board/scripts/claims.py` | `python claims.py claim --files src/a.py --task T-1 --agent BackendEngineer` |
| `skills/dev-tracking/scripts/progress.py` | `python progress.py now` |
| `skills/wave-execution/scripts/ledger.py` | `python ledger.py resume --wave W01` |
| `skills/team-scheduler/scripts/scheduler.py` | `python scheduler.py status` |
| `skills/team-scheduler/scripts/model-select.py` | `python model-select.py explain --id MSEL-0001` |
| `skills/user-checkpoint/scripts/approval.py` | `python approval.py pending` |
| `skills/orchestrate-flow/scripts/flow-profile.py` | `python flow-profile.py init` / `python flow-profile.py new-project --fact wave=first --record` |
| `skills/orchestrate-flow/scripts/phase-gate.py` | `python phase-gate.py sviluppo --wave W01` |
| `skills/lead-planning/scripts/validate-assignment.py` | `python validate-assignment.py validate piano.yaml --lead DevelopmentLead` |
| `skills/contract-first/scripts/contracts-check.py` | `python contracts-check.py check --waves docs/waves/` |
| `skills/wave-execution/scripts/task-brief.py` | `python task-brief.py wave-01.md W01-T01` |
| `skills/wave-execution/scripts/review-package.py` | `python review-package.py --base <sha> --head <sha> --task W01-T01` |
| `skills/reviewer-routing/scripts/route-reviewers.py` | `python route-reviewers.py route --diff pacchetto.md` |
| `skills/wave-exit-gate/scripts/wave-gate.py` | `python wave-gate.py check --wave W01` |
| `skills/budget-control/scripts/budget.py` | `python budget.py add --agent A --task T --tokens N` |

## Configurazione del progetto

`flow-profile.py init` crea `.team-memory/config/` con `project.yaml`, `profiles.yaml` e `routing.yaml` (copiati da `skills/orchestrate-flow/templates/`) e `models.yaml` (generato dai valori predefiniti della libreria). Non sovrascrive mai un file esistente: lo lascia e lo segnala con `CONFIG_EXISTS` (`warning`). In `project.yaml` il campo `name` è il nome della cartella del progetto in kebab-case; `stack` e `checks` restano vuoti e vanno completati (da `DevEnvironment` o dall'utente).

`flow-profile.py <flusso> [--fact nome=valore] [--record]` valuta le condizioni `when` dei passi. `<nome>` è un percorso puntato di `project.yaml` (`stack.cloud`) oppure un fatto di esecuzione: `wave`, `smoke_tests_requested`, `architecture_changed`, `browser_tests_requested`. Un fatto si fornisce con `--fact nome=valore` (ripetibile); se non è fornito, la condizione resta `runtime` e la valuta l'`EngineeringManager`. Un nome sconosciuto o un'espressione fuori grammatica dà `CONDITION_INVALID`.

## Variabili d'ambiente

- `AVT_PROJECT_ROOT`: radice del progetto, usata se manca `--root`.
- `AVT_GENERAL_MEMORY`: cartella della memoria generale; se assente `~/.claude/team-memory`.
- `AVT_NOW`: orario corrente ISO 8601 con fuso (es. `2026-10-17T10:00:00+02:00`); se impostata sostituisce l'orologio, utile nei test.

## Agenti, skill e comandi

### Agenti (26)

- **Manager**: `engineering-manager` (sessione principale, coordina il team), `project-reporter`, `team-evaluator`.
- **Contesto e conoscenza**: `context-knowledge`, `document-ingestion`, `document-synthesis`, `decision-scribe`, `lessons-learned`.
- **Prodotto**: `product-lead`, `requirements-elicitation`, `requirements-quality`.
- **Architettura**: `architecture-lead`, `architecture-modeling`, `api-design`, `devils-advocate`.
- **Sviluppo**: `development-lead`, `wave-planner`, `backend-engineer`, `frontend-engineer`.
- **Qualità e revisori del nucleo**: `quality-lead`, `playwright-test`, `best-practice-idiomatic`, `testing-regression`, `security-sast`, `refactoring-synthesizer`, `model-budget-meta`.

I cinque revisori `best-practice-idiomatic`, `testing-regression`, `security-sast`, `refactoring-synthesizer` e `model-budget-meta` passeranno al plugin `agentic-virtual-team-review` nella fase 4.

### Skill (44)

`api-design`, `architecture-design`, `backend-engineering`, `budget-control`, `context-intake`, `context-pack`, `contract-first`, `coordination-board`, `decision-journal`, `deterministic-checks`, `dev-tracking`, `devils-advocate`, `document-ingestion`, `document-synthesis`, `frontend-engineering`, `induction-method`, `lead-planning`, `lessons-learned`, `mcp-usage`, `orchestrate-flow`, `overengineering-guardrails`, `patch-synthesis`, `playwright-testing`, `practice-brief`, `project-reporting`, `regression-testing`, `requirements-elicitation`, `requirements-gate`, `requirements-quality`, `review-best-practices`, `review-protocol`, `review-security-sast`, `reviewer-routing`, `rulings`, `tdd-cycle`, `team-evaluation`, `team-protocol`, `team-scheduler`, `untrusted-content`, `user-checkpoint`, `wave-execution`, `wave-exit-gate`, `wave-planning`, `web-research-policy`.

### Comandi (15)

Completi (7): `/agentic-virtual-team:new-project [descrizione]`, `feature <funzionalità>`, `fix <bug>`, `review [percorso, ramo o PR]`, `ingest-docs <file o cartelle>`, `status`, `resume`.

`flow-profile.py` e `phase-gate.py` sono disponibili (piano 1C-1): `flow-profile.py` restituisce il profilo del flusso, `phase-gate.py` l'esito del gate di ogni fase. Nessun gate viene mai trattato come superato se lo script non lo dice.

Segnaposto (8, `disable-model-invocation: true`, rispondono con un messaggio fisso "non ancora disponibile"): `port`, `release`, `mail`, `studio`, `business`, `browser`, `calibrate` (auto-ricalibrazione), `local-mode` (piano 1E). Gli agenti dei flussi che il nucleo non contiene vengono dichiarati all'utente e saltati.

## Hook di livello 1

`hooks/hooks.json` registra un hook `PostToolUse` con `matcher: "Write|Edit"` e `timeout: 30` che esegue `skills/deterministic-checks/scripts/run-checks.py run --level 1 --from-hook` sul file appena modificato. Legge l'input del hook da stdin, stampa il JSON del protocollo dei hook, esce sempre con 0 e non scrive file.

- **Tace** (`{}`) fuori da un progetto del team e quando il controllo passa (`pass`) o lo strumento manca (`not_run`; lo dichiarano il livello 2 e il gate della wave).
- **Blocca** (`{"decision": "block", "reason": ...}`) se un controllo fallisce (`fail`).
- **Segnala** (`additionalContext`) se uno strumento va in errore.
- Se uno strumento supera il tempo limite, l'intero albero di processi viene terminato.

**Fiducia.** Il hook esegue a ogni `Write`/`Edit` gli strumenti configurati in `.team-memory/config/project.yaml` del progetto (e le loro configurazioni, per esempio `ruff.toml` o `.eslintrc`). Abilita il team solo in repository di cui ti fidi.

Configurazione in `.team-memory/config/project.yaml`, `checks.level1.<linguaggio>`: ogni voce è il nome di uno strumento noto (`ruff-format`, `ruff`, `prettier`, `eslint`, in sola verifica, senza riscrivere il file) oppure una mappa `{name: S, command: [arg, ..., "{file}"]}`.

```yaml
schema_version: 1
checks:
  level1:
    python: [ruff]
    javascript:
      - prettier
      - {name: mio-linter, command: [mio-linter, --check, "{file}"]}
```

`AVT_CHECK_TIMEOUT_S` imposta il tempo limite totale, in secondi, per tutti gli strumenti di una chiamata del hook (predefinito 25, sotto il limite di 30 s di Claude Code). Un valore non positivo o non numerico dà un errore segnalato in `additionalContext`.

## Scheduler

Sequenza di avvio di un agente:

1. `scheduler.py enqueue --agent A --task T ...`: mette il task in coda (senza questo passo `start` fallisce con `NOT_QUEUED`).
2. `scheduler.py next`: anteprima, non scrive.
3. `scheduler.py start --agent A --task T`: senza `--model` sceglie il modello con `model-select`, registra la voce `MSEL` e avvia, in un solo comando.
4. Strumento `Agent` con il modello restituito.
5. `scheduler.py done`.

Per rilanciare un task occorre un nuovo `enqueue`. Per le escalation (giri di correzione, `--hint`) si usa `model-select.py select` seguito da `start --model M --selection MSEL-n`.

`scheduler.py cancel --agent A --task T --reason S` toglie la voce dalla coda, la registra in `cancelled` e riporta soltanto i dipendenti diretti con `DEPENDENTS_BLOCKED`, uno per ogni task in coda che non potrà più partire.

`budget.py add --agent A --task T --tokens N [--model M]` registra il consumo di token di un agente in `stato/budget.json` e ricalcola `tight` (vero dall'80% di `budget.run_max_tokens`), che `model-select.py` legge. L'`EngineeringManager` lo esegue dopo ogni `scheduler.py done`.

## Registro

Il registro della wave (`ledger.py`) usa un formato a campi separati da ` | `:

- avvio: `agente | modello | MSEL o - | base=<sha o -> | files=<a,b>`
- fine: `stato [| commits=a..b] [| tests=n/m]`
- ID di task: `Wnn-Tnn` oppure `Wnn-<nome>` (es. `W03-review`, `W03-post-code`).

`files=` in coda serve alla ripresa e al controllo di deriva dal piano.

## Script previsti

Le skill citano alcuni script che saranno realizzati nei piani 1C-2 (contesto e conoscenza), 1C-3 (prodotto, architettura, pianificazione delle wave) e 1C-4 (sviluppo, qualità e livelli 2-4 di `run-checks.py`). L'elenco, con il piano responsabile, è in `tests/pending-scripts.yaml`: una riga si toglie quando lo script esiste.
