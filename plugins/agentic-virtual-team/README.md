# Agentic Virtual Team - libreria di base (fase 1A)

## Scopo

Fondamenta del plugin `agentic-virtual-team`: una libreria Python (`lib/cvt`) e sette script a riga di comando che gestiscono memoria condivisa, prenotazione dei file, avanzamento, registro delle ondate, scheduler, scelta del modello e approvazioni dell'utente. Gli script non usano rete né input interattivo e scrivono solo nei comandi di scrittura espliciti.

Ogni script stampa su stdout **un solo** JSON con `tool`, `version`, `status`, `summary`, `details`, `duration_ms`. `status` è `pass` | `fail` | `error` | `not_run` con codici di uscita 0 | 1 | 2 | 3. Senza argomenti, o senza radice del progetto, lo script risponde con codice 2 e `ARGS_INVALID` / `ROOT_MISSING`.

## Struttura

```
.claude-plugin/plugin.json   manifest del plugin
lib/cvt/                     libreria condivisa (orario, ID, lock, percorsi, risultati, ...)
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

Tutti accettano `--root <cartella>` (in alternativa a `CVT_PROJECT_ROOT`). Percorsi relativi a `plugins/agentic-virtual-team/`.

| Script | Esempio |
|---|---|
| `skills/team-protocol/scripts/memory.py` | `python memory.py next-id DEC` |
| `skills/coordination-board/scripts/claims.py` | `python claims.py claim --files src/a.py --task T-1 --agent BackendEngineer` |
| `skills/dev-tracking/scripts/progress.py` | `python progress.py now` |
| `skills/wave-execution/scripts/ledger.py` | `python ledger.py resume --wave W01` |
| `skills/team-scheduler/scripts/scheduler.py` | `python scheduler.py status` |
| `skills/team-scheduler/scripts/model-select.py` | `python model-select.py explain --id MSEL-0001` |
| `skills/user-checkpoint/scripts/approval.py` | `python approval.py pending` |

## Variabili d'ambiente

- `CVT_PROJECT_ROOT`: radice del progetto, usata se manca `--root`.
- `CVT_GENERAL_MEMORY`: cartella della memoria generale; se assente `~/.claude/team-memory`.
- `CVT_NOW`: orario corrente ISO 8601 con fuso (es. `2026-10-17T10:00:00+02:00`); se impostata sostituisce l'orologio, utile nei test.
