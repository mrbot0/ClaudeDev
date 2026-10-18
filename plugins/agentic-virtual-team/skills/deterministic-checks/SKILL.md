---
name: deterministic-checks
description: Method for the deterministic code checks of Agentic Virtual Team (formatter, linter, type check, tests) on changed files only; level 1 runs automatically after every Write or Edit through a hook.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# deterministic-checks

## Quando usare questa skill

Quando serve verificare in modo deterministico il codice cambiato, prima di chiedere una revisione a un agente o di chiudere una wave: formattazione e lint (livello 1), tipi (livello 2), test (livello 3), build e sicurezza (livello 4).

## I quattro livelli (13.2 del documento principale)

1. **Livello 1**: formatter in sola verifica e linter sul singolo file (`ruff-format`, `ruff`, `prettier`, `eslint` o comandi propri in `checks.level1.<linguaggio>` di `project.yaml`).
2. **Livello 2**: controllo dei tipi sui file cambiati.
3. **Livello 3**: test collegati ai file cambiati.
4. **Livello 4**: build e scansioni di sicurezza.

I livelli 2-4 restituiscono `LEVEL_NOT_AVAILABLE` (stato `not_run`) finché il piano 1C-4 non li realizza: dichiaralo nel report, non trattarlo come successo.

## Solo i file cambiati

Passa a `--files` soltanto i file toccati dal tuo compito. I file fuori dal progetto o inesistenti sono saltati con `FILE_SKIPPED`; i file di un linguaggio senza strumenti configurati danno `NO_CHECKS_CONFIGURED`.

## Comando

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 1 --files src/a.py src/b.py
```

## Come leggere il JSON

- `status`: `pass` (uscita 0), `fail` (1, un controllo ha trovato problemi), `error` (2, strumento in errore o oltre il tempo: `TOOL_TIMEOUT`, `TOOL_ERROR`), `not_run` (3).
- `details[].code`: `CHECK_FAILED`, `TOOL_NOT_INSTALLED`, `TOOL_TIMEOUT`, `TOOL_ERROR`, `FILE_SKIPPED`, `NO_CHECKS_CONFIGURED`, `LEVEL_NOT_AVAILABLE`.
- `results[]`: per ogni strumento e file, `tool`, `status` e `output` (le prime 20 righe).

## Strumenti mancanti

Uno strumento non installato dà `not_run`, mai `pass`. Se un controllo non è stato eseguito, scrivilo nel report; non dire "controlli superati" per ciò che non è girato.

## Il hook di livello 1

Con il plugin attivo, dopo ogni `Write` o `Edit` il hook esegue il livello 1 sul file modificato, ma solo nei progetti con `.team-memory/config/project.yaml`. Se un controllo fallisce, il hook risponde con `block` e le righe dello strumento: correggi il file prima di proseguire. Se uno strumento va in errore o oltre il tempo, il hook aggiunge un avviso al contesto. Il tempo massimo è uno solo per tutti gli strumenti di una chiamata (25 secondi, `AVT_CHECK_TIMEOUT_S` lo cambia). Gli strumenti mancanti sono silenziosi nel hook: li dichiarano il livello 2 e il gate della wave.

Fiducia: il hook esegue a ogni `Write`/`Edit` gli strumenti configurati in `.team-memory/config/project.yaml` del progetto (e le loro configurazioni). Il team va abilitato solo in repository di cui ci si fida.
