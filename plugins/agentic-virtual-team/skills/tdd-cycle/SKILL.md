---
name: tdd-cycle
description: Test-driven method for Agentic Virtual Team developers - write the failing test with the exact values of the brief, watch it fail for the right reason, implement the minimum, watch it pass, refactor on green, commit.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# tdd-cycle

## Quando usare questa skill

Per ogni comportamento nuovo o corretto di un task: sviluppatori, `CodePorting`, `PlaywrightTest`, `DebuggingRCA`. Un comportamento è una cosa che il brief dice che il codice deve fare.

## Il ciclo

Ripetilo per ogni comportamento.

1. **Scrivi il test che fallisce.** Usa i valori esatti del brief: input, output, messaggi di errore. Un comportamento per test.
2. **Eseguilo e guardalo fallire.** Deve fallire per il motivo giusto: la funzione non esiste o dà il risultato sbagliato. Se fallisce per un errore di sintassi o di import, correggi il test e riesegui.
3. **Scrivi l'implementazione minima.** Solo ciò che serve a far passare quel test. Niente di più (vedi `overengineering-guardrails`).
4. **Eseguilo e guardalo passare.** Esegui anche gli altri test dell'area: non devono rompersi.
5. **Rifattorizza con i test verdi.** Nomi, duplicazioni, struttura. Dopo ogni modifica riesegui i test.
6. **Fai il commit.** Messaggio in formato Conventional Commits che cita il task.

## Controlli deterministici

Dopo ogni modifica gira da solo il livello 1 (hook). A fine comportamento esegui il livello 2 sui file toccati:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files <file1> <file2>
```

Il livello 2 esegue i test collegati ai file toccati e il controllo dei tipi configurati in `project.yaml`. Se dà `not_run` (strumento non installato, `NO_RELATED_TESTS`, nessuno strumento configurato) esegui i test con il comando del progetto (`project.yaml`, o quello indicato nel brief) e scrivi nel report il comando e il risultato. `not_run` non è mai un successo: dichiaralo.

## Errori tipici

- **Il test passa subito.** Non prova nulla. Rendilo più severo o controlla che stia testando la cosa giusta.
- **Il test verifica l'implementazione invece del comportamento.** Se rifattorizzi e il test si rompe senza che il comportamento sia cambiato, il test era sbagliato.
- **Mock di ciò che stai testando.** Simula solo i confini (rete, disco, orologio), mai il codice sotto test.
- **Più comportamenti in un test.** Quando fallisce non sai quale.
- **Test scritto dopo il codice.** Allora non hai visto il rosso: non sai se il test può fallire.
- **Cambiare il test per farlo passare.** Cambialo solo se il brief era sbagliato, e in quel caso dichiaralo come scostamento.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `run-checks.py run --level 2 --files ...` | controlli del livello 2 sui file indicati | `CHECK_FAILED`, `TOOL_NOT_INSTALLED` (`not_run`), `NO_RELATED_TESTS`, `TOOL_TIMEOUT` |
