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
2. **Livello 2**: controllo dei tipi e test collegati ai file cambiati (strumenti in `checks.level2.<linguaggio>` di `project.yaml`).
3. **Livello 3**: suite intera e scansioni del codice.
4. **Livello 4**: build e scansioni di sicurezza.

I livelli 3-4 restituiscono `LEVEL_NOT_AVAILABLE` (stato `not_run`) finché il piano 1C-4 non li realizza: dichiaralo nel report, non trattarlo come successo.

## Livello 2

Nomi noti in `checks.level2.<linguaggio>`:

- `pytest-module`: `pytest` sui test collegati a ogni file Python cambiato, cioè `tests/**/test_<nome>.py` e `<cartella del file>/test_<nome>.py` esistenti (un file `test_*.py` cambiato vale come test di sé stesso). Un file senza test collegati dà `NO_RELATED_TESTS` (avviso): scrivi il test o dichiaralo nel report.
- `mypy`: `mypy` sui file Python cambiati.
- `tsc`: `tsc --noEmit -p <tsconfig.json più vicino>` per i file TypeScript; senza `tsconfig.json` → `NO_CHECKS_CONFIGURED` (avviso).
- `vitest-module`: `vitest related --run <file>`.

Una voce `{name: <nome>, command: [<comando>, ..., "{files}"]}` aggiunge un comando proprio (stessa chiave del livello 1; `cmd` è accettato come sinonimo, mai insieme a `command`): l'elemento `"{files}"` diventa l'elenco dei file cambiati. Se l'elenco è lungo, i file si dividono in più chiamate dello stesso strumento sotto il limite della riga di comando (8000 caratteri per i lanciatori `.cmd`/`.bat`, 30000 negli altri casi) e l'esito si aggrega: una chiamata fallita dà `fail`. Uno strumento che non parte (riga di comando troppo lunga, argomenti non ammessi) dà `TOOL_ERROR` per quello strumento soltanto; `TOOL_NOT_INSTALLED` vale solo quando l'eseguibile non si trova. Se `project.yaml` dichiara `tools.<strumento>` come lista (per esempio `tools: {pytest: [python, -m, pytest]}`), i nomi noti usano quel comando. Gli strumenti girano nella radice del progetto, senza shell; un'uscita diversa da 0 dà `CHECK_FAILED`. Il tempo massimo è uno solo per tutti gli strumenti della chiamata: 300 secondi al livello 2 (`AVT_CHECK_TIMEOUT_S` lo cambia); oltre → `TOOL_TIMEOUT` e l'albero dei processi viene chiuso. L'uscita di ogni strumento è catturata fino a 2 MB per flusso (`truncated: true` se tagliata).

## Solo i file cambiati

Passa a `--files` soltanto i file toccati dal tuo compito. I file fuori dal progetto o inesistenti sono saltati con `FILE_SKIPPED`; i file di un linguaggio senza strumenti configurati danno `NO_CHECKS_CONFIGURED`.

## Comando

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 1 --files src/a.py src/b.py
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files src/a.py src/b.py
```

## Come leggere il JSON

- `status`: `pass` (uscita 0), `fail` (1, un controllo ha trovato problemi), `error` (2, strumento in errore o oltre il tempo: `TOOL_TIMEOUT`, `TOOL_ERROR`), `not_run` (3).
- `details[].code`: `CHECK_FAILED`, `TOOL_NOT_INSTALLED`, `TOOL_TIMEOUT`, `TOOL_ERROR`, `FILE_SKIPPED`, `NO_CHECKS_CONFIGURED`, `NO_RELATED_TESTS` (livello 2), `LEVEL_NOT_AVAILABLE`.
- `results[]`: per ogni strumento, `tool`, `status` e `output` (le prime 20 righe); al livello 1 anche `file`, al livello 2 `files` (al massimo 20, `files_total` se di più) e `truncated` se l'uscita è stata tagliata.

## Strumenti mancanti

Uno strumento non installato dà `not_run`, mai `pass`. Se un controllo non è stato eseguito, scrivilo nel report; non dire "controlli superati" per ciò che non è girato.

## Il hook di livello 1

Con il plugin attivo, dopo ogni `Write` o `Edit` il hook esegue il livello 1 sul file modificato, ma solo nei progetti con `.team-memory/config/project.yaml`. Se un controllo fallisce, il hook risponde con `block` e le righe dello strumento: correggi il file prima di proseguire. Se uno strumento va in errore o oltre il tempo, il hook aggiunge un avviso al contesto. Il tempo massimo è uno solo per tutti gli strumenti di una chiamata (25 secondi, `AVT_CHECK_TIMEOUT_S` lo cambia). Gli strumenti mancanti sono silenziosi nel hook: li dichiarano il livello 2 e il gate della wave.

Fiducia: il hook esegue a ogni `Write`/`Edit` gli strumenti configurati in `.team-memory/config/project.yaml` del progetto (e le loro configurazioni). Il team va abilitato solo in repository di cui ci si fida.
