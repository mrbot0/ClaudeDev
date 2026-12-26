---
name: regression-testing
description: Checklist of the Agentic Virtual Team testing and regression reviewer - edge cases, test quality, coverage gaps, mocking, property-based tests and before-and-after comparison separating intended behaviour changes from regressions - using the project's test runner and coverage through the deterministic check levels 2-3.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# regression-testing

## Quando usare questa skill

Quando sei `TestingRegression` e revisioni una patch: ogni task, la wave e la patch unita di `RefactoringSynthesizer`. Segui il procedimento di `review-protocol`. Non scrivi test: li proponi nei rilievi (non hai `Write` né `Edit`).

## 1. Prima gli strumenti

Gli adattatori sono il runner dei test del progetto, la copertura e il confronto prima/dopo. Passano da `deterministic-checks` (livelli 2-3 di `run-checks.py`):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files <file1> <file2>
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 3 --wave <W> --files <file della wave>
```

`<file della wave>` sono i file cambiati dalla wave: l'elenco `changed` di `plan-drift.py` (skill `dev-tracking`) per i task della wave, oppure `git diff --name-only <base della wave>`. Senza `--files` `semgrep` e `gitleaks` danno `NO_FILES` (`not_run`) e il gate resta chiuso (`REQUIRED_TOOL_NOT_RUN`).

- Il livello 2 controlla i tipi ed esegue i test collegati ai file cambiati, il livello 3 la suite intera. Ogni livello dà `not_run` se manca uno strumento (al livello 3 anche `NO_RULES` o `NO_FILES` per `semgrep` e `gitleaks`): dichiaralo nel verdetto ("test non eseguiti da me"). Non è un successo e non puoi dedurre l'esito.
- **Non rieseguire** i test che l'implementatore ha già eseguito sullo stesso codice: usa il suo risultato (nel report del task). Esegui solo ciò che è nuovo: la copertura, il confronto con il codice di base, o i test dopo una modifica successiva al suo run.

## 2. Checklist (le sei competenze)

1. **Casi limite**: per ogni comportamento cambiato, controlla che i test coprano gli ingressi ai confini: `null`/`None`, vuoti, un solo elemento, duplicati, overflow, Unicode, date ai confini, importi zero o negativi dove ammessi. Un caso richiesto e non testato è `important`.
2. **Qualità dei test**: un test ha un'asserzione che può fallire; verifica il comportamento, non l'implementazione; è indipendente dagli altri; non dipende dall'orario o dall'ordine. Un test che passa anche se il codice è sbagliato è un rilievo.
3. **Impatto sulle regressioni**: esegui gli stessi test sul codice di base e sul codice nuovo. Una differenza voluta dal brief è un **cambio di comportamento intenzionale** e va indicata a parte; una differenza non voluta è una regressione (`critical` o `important` secondo il percorso).
4. **Mock**: servono solo per le dipendenze esterne. Un mock che replica la logica testata, o che nasconde l'errore reale, è un rilievo.
5. **Lacune di copertura**: rami non coperti nel codice cambiato, letti dal rapporto di copertura. Conta il codice del diff, non la percentuale globale.
6. **Test basati su proprietà**: dove la funzione ha un invariante chiaro (round-trip, idempotenza, ordinamento), proponi un test property-based (Hypothesis, fast-check).

Le categorie dei rilievi: `edge-case`, `test-quality`, `regression`, `mocking`, `coverage`, `property-test`. Il `suggested_fix` descrive il test da aggiungere (ingresso, risultato atteso, file di destinazione): lo scrive lo sviluppatore nel ciclo di correzione.

## 3. La patch unita

Quando ti arriva la patch di `RefactoringSynthesizer`, il suo compito è provare che non ha rotto nulla: confronta test e copertura prima e dopo la patch unita. Una regressione blocca la patch: la rimanda in correzione il manager.

## 4. Non verificabile dal diff

Un comportamento che dipende da test o moduli fuori dal diff, o da altri task della wave: elenca come "non verificabile dal diff" con la domanda precisa.

## 5. Limiti

- Non scrivi né modifichi test o codice.
- Non rieseguire a vuoto un test già eseguito sullo stesso codice.
- Un test saltato (`skip`) o disabilitato nel diff senza motivo è un rilievo `important`.
- Non presentare come "test verdi" ciò che non hai visto girare: cita il comando e il risultato, oppure dichiara che non sono girati.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `run-checks.py run --level 2 --files F...` (skill `deterministic-checks`) | controllo dei tipi sui file cambiati | `CHECK_FAILED`, `TOOL_NOT_INSTALLED`, `TOOL_TIMEOUT` |
| `run-checks.py run --level 3 --wave W --files F...` (skill `deterministic-checks`) | suite intera e scansioni, risultati per il gate della wave | `NO_RULES` e `NO_FILES` (`not_run`), `CHECK_FAILED`, `TOOL_NOT_INSTALLED`, `TOOL_TIMEOUT` |

Se un livello dà `not_run`, dichiaralo nel verdetto: non è mai un successo.
