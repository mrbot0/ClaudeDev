---
name: wave-exit-gate
description: Exit control of a wave in the Agentic Virtual Team - what must be true before a wave is closed and how to read the gate result.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# wave-exit-gate

## Quando usare questa skill

Quando tutti i task di una wave sono completi e la sequenza post-codice è finita: `DevelopmentLead` e `QualityLead` eseguono il controllo di uscita prima di chiudere la wave. È il gate `wave_exit` del flusso.

## Che cosa deve essere vero

Il controllo di uscita del file di wave elenca le condizioni, in generale:

- tutti i task della wave sono `complete`;
- i test sono verdi;
- sicurezza e bug hunting sono stati eseguiti dopo il codice completo;
- nessun rilievo critico o importante è aperto;
- i requisiti della wave sono coperti da test;
- gli strumenti richiesti da `project.yaml` per quel livello sono girati;
- nel flusso `port`, ogni modulo portato dalla wave è equivalente al vecchio sul codice di adesso.

## Eseguire il gate

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-exit-gate/scripts/wave-gate.py" --root "${CLAUDE_PROJECT_DIR}" check --wave <W>
```

La wave si chiude solo con `pass`. `fail`, `error` e `not_run` non valgono mai come `pass`.

## Risultati degli strumenti di livello 3

Il gate legge, per ogni strumento di `checks.level3` in `project.yaml`, il file `stato/wave/<W>.tools/<strumento>.json` (un JSON del contratto degli script per strumento). Lo scrive `run-checks.py run --level 3 --wave <W> --files <file della wave>` (skill `deterministic-checks`); per una voce propria `{name, command}` il file prende il suo `name`. Se il livello 3 non è stato eseguito per la wave, il gate restituisce `REQUIRED_TOOL_NOT_RUN` e la wave non si chiude:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 3 --wave <W> --files <file della wave>
```

`<file della wave>` sono i file cambiati dalla wave: l'elenco `changed` di `plan-drift.py` (skill `dev-tracking`) per i task della wave, oppure `git diff --name-only <base della wave>`. Senza `--files` `semgrep` e `gitleaks` danno `NO_FILES` (`not_run`) e il gate resta chiuso (`REQUIRED_TOOL_NOT_RUN`).

- file assente, `not_run` o `error`: `REQUIRED_TOOL_NOT_RUN`;
- `run_at` assente o precedente all'ultimo `complete` dei task del registro: `REQUIRED_TOOL_NOT_RUN` ("risultato precedente all'ultimo complete"): il codice è cambiato dopo i controlli, quindi il livello 3 va rieseguito;
- `fail`: `TESTS_FAILING`, con il nome dello strumento;
- `checks.level3` vuoto o assente: un `REQUIRED_TOOL_NOT_RUN` ("nessuno strumento di livello 3 configurato"), perché vuoto vale `not_run`, mai successo.

`TESTS_FAILING` scatta anche quando l'ultimo `finish` di un task nel registro ha `tests=n/m` con n minore di m.

## Passi post-codice

`POST_CODE_STEP_MISSING` verifica nello scheduler (`done`) che esistano, con stato `DONE` o `DONE_WITH_CONCERNS` e avvio non prima dell'ultimo `complete` dei task della wave:

- `DependencyManager`, `SecuritySAST` e `TestingRegression` sul task `<W>-post-code`;
- `RefactoringSynthesizer` sul task `<W>-review`.

`E2EQuality` (`<W>-e2e`) e `AcceptanceTraceability` (`<W>-accettazione`) non sono controllate da questo codice: se servivano e non sono intervenute lo deve dire il verdetto di `QualityLead`.

Un ruling attivo `salto:sviluppo:<Agente>` vale come passo eseguito (agente non installato).

## Equivalenza nel flusso `port`

Ogni file di wave dichiara `port_modules` (senza: `WAVE_INVALID`). Per ogni modulo il gate rifà il rapporto di equivalenza sui risultati salvati e sul codice di adesso, senza eseguire i programmi. `EQUIVALENCE_NOT_PROVEN` vuol dire: mai confrontato, risultati più vecchi del codice, differenze aperte o `bug nel nuovo`. Si chiude rifacendo `Wnn-equivalenza`.

Se il confronto è impossibile (mai eseguito, o `not_run` per una causa che non si toglie) e l'utente ha risposto `approve` a una voce `action` con la riga `skip equivalence: <modulo>`, l'errore diventa un avviso: il gate passa e l'avviso si riporta all'utente. Il sì vale per l'esecuzione corrente del flusso. Non copre differenze aperte, `bug nel nuovo` o risultati da rifare. Un ruling non ha questo effetto.

## Leggere i codici

| Codice | Significato | Che cosa fai |
|---|---|---|
| `WAVE_INVALID` | il file di wave è malformato (titolo `###` con ID di task fuori formato, `requirements` non elenco) o un task ha problemi (campi mancanti, `File` senza percorsi) | fai correggere il file di wave a chi l'ha scritto, poi rivaluta |
| `TASK_NOT_COMPLETE` | un task non ha `complete` nel registro, o il file di wave non ha task | completa o ripara il task, poi rivaluta |
| `TESTS_FAILING` | i test della wave non sono verdi | ciclo di correzione sul task che li rompe |
| `OPEN_BLOCKING_FINDING` | un rilievo critico o importante è aperto | correggilo o parcheggialo con ruling |
| `REQ_NOT_COVERED` | un requisito della wave (frontmatter o `Requisiti` di un task) non ha test | aggiungi un task di test |
| `REQUIRED_TOOL_NOT_RUN` | uno strumento richiesto non è girato | eseguilo; se manca nell'ambiente, la wave non passa |
| `POST_CODE_STEP_MISSING` | sicurezza o bug hunting non sono stati eseguiti dopo il codice | esegui il passo mancante |
| `EQUIVALENCE_NOT_PROVEN` | flusso `port`: un modulo della wave non ha un'equivalenza valida sul codice di adesso | rifai `Wnn-equivalenza` sul modulo; come avviso, riportalo all'utente |

Non chiudere una wave con rilievi critici o importanti aperti e non rimuovere prenotazioni dei file da solo. Dopo il `pass`: lo stato della wave diventa `done`, `ContextKnowledge` reindicizza il codice e pubblica il delta (se installato), poi parte la coda a bassa priorità (`DecisionScribe`, `LessonsLearned`, `TeamEvaluator`).

Se lo script manca o dà `not_run`, dichiaralo: la wave non è chiusa.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `wave-gate.py check --wave W` | verifica le condizioni di uscita della wave | `WAVE_INVALID`, `TASK_NOT_COMPLETE`, `TESTS_FAILING`, `OPEN_BLOCKING_FINDING`, `REQ_NOT_COVERED`, `REQUIRED_TOOL_NOT_RUN`, `POST_CODE_STEP_MISSING`, `EQUIVALENCE_NOT_PROVEN` |
