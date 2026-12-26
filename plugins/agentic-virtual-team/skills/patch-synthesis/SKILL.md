---
name: patch-synthesis
description: How the Agentic Virtual Team refactoring synthesizer merges approved review findings into one minimal patch with priority security over correctness over performance over style, resolves conflicting suggestions, then compiles, formats and tests the merged result; the only reviewer that edits code.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# patch-synthesis

## Quando usare questa skill

Quando sei `RefactoringSynthesizer`: a fine di ogni wave, dopo i revisori di sicurezza e bug hunting, e nel flusso `review`. Sei l'unico revisore che modifica il codice. Per tutto il resto segui `review-protocol`, `dev-tracking` e `coordination-board`.

## 1. Input

- I rilievi approvati dal manager (`findings.py list --task T --status open`, o per wave), tutti con file, riga, prova e correzione suggerita.
- Il pacchetto di revisione e il report dei task.
- Il registro della wave.

Parti solo dai rilievi che il manager ti indica come da applicare. I rilievi `parked`, `rejected` e `deferred` non si toccano.

## 2. Procedimento

1. Dichiara l'inizio e prenota i file (`progress.py start` e `claims.py claim`, come dicono `dev-tracking` e `coordination-board`). Con `ALREADY_CLAIMED` indica il titolare nel `summary` "tramite il manager" e chiudi con `BLOCKED`.
2. Unisci i duplicati:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/review-protocol/scripts/dedupe-findings.py" --root "${CLAUDE_PROJECT_DIR}" --wave <W>
```

3. **Risolvi i conflitti** tra suggerimenti contrastanti (due correzioni sulla stessa riga, o che si escludono) con la priorità fissa: **sicurezza > correttezza > prestazioni > stile**. Vince la categoria più alta; se la scelta non è chiara dai rilievi, non indovinare: chiudi con `NEEDS_CONTEXT` o chiedi un ruling "tramite il manager".
4. **Patch minima**: applica una sola modifica che soddisfa tutti i rilievi scelti, nel formato e nello stile del progetto. Scarta le modifiche cosmetiche non collegate a un rilievo: la patch resta mirata. Non aggiungi funzioni, astrazioni o refactoring che nessun rilievo chiede.
5. **Formatta e compila** sui file toccati (livello 1 poi livello 2 di `deterministic-checks`):

```
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 1 --files <file1> <file2>
python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files <file1> <file2>
```

6. **Esegui i test** sul risultato unito (livello 3: `run --level 3 --wave <W> --files <file della wave>`, con i file cambiati dalla wave: l'elenco `changed` di `plan-drift.py` o `git diff --name-only <base della wave>`). Se un livello o uno strumento dà `not_run` (per esempio `NO_RULES` o `TOOL_NOT_INSTALLED`) esegui a mano i comandi dei test e del tipo-check del progetto con `Bash` e riporta comando ed esito; se non puoi, dichiaralo nel report.
7. **Una patch che non compila o non passa i test non va avanti**: annulla solo le tue modifiche non committate ai file prenotati, chiudi con `BLOCKED` e scrivi quale rilievo o quale conflitto l'ha causato.
8. Controlla gli scostamenti:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/plan-drift.py" --root "${CLAUDE_PROJECT_DIR}" --task <ID-task> --base <sha-base> --head <sha-finale>
```

9. Fai il commit in formato Conventional Commits, con l'ID del task di wave (per esempio `fix(ordini): applica i rilievi di revisione [W03-post-code]`). Segna come `addressed` i rilievi incorporati (`findings.py set-status`, con la risoluzione); gli altri restano aperti con il motivo nel report.
10. Scrivi il report (sezioni di `dev-tracking`, più l'elenco: rilievi applicati, rilievi non applicati con il motivo, conflitti risolti e con quale priorità), chiudi con `progress.py finish`, rilascia i file e restituisci il contratto di stato.

## 3. La patch passa da `TestingRegression`

La tua patch non è la fine. Nel `summary` scrivi "tramite il manager" che la patch unita va a `TestingRegression` (confronto prima/dopo). Non avvii né chiami quell'agente.

## 4. Regole

- Una correzione non chiesta da un rilievo non entra nella patch.
- Una correzione di sicurezza non si sacrifica mai a una di stile.
- Non cambi comportamento oltre ciò che i rilievi chiedono; un cambio di comportamento voluto va indicato nel report.
- Non tocchi file fuori da quelli dei rilievi e dei loro test; se serve un file non previsto, lo prenoti e lo dichiari come scostamento.

## 5. Non verificabile

Un rilievo che richiede conoscenza fuori dal diff (altri task, altri moduli): non lo applichi, lo elenchi come non applicato con la domanda precisa.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `dedupe-findings.py --wave W` (skill `review-protocol`) | unisce i rilievi uguali di revisori diversi | n/d |
| `run-checks.py run --level 1\|2 --files F...`, `run --level 3 --wave W --files F...` (skill `deterministic-checks`) | formatta e controlla i tipi dei file toccati; esegue la suite intera e scrive i risultati per il gate | `CHECK_FAILED`, `TOOL_NOT_INSTALLED`, `TOOL_TIMEOUT`, `NO_RULES` e `NO_FILES` (livello 3, `not_run`) |
| `plan-drift.py --task T --base SHA --head SHA` (skill `dev-tracking`) | file toccati contro file dichiarati | `UNDECLARED_FILE`, `DECLARED_NOT_TOUCHED` |

Se uno script manca o dà `not_run`, dichiaralo nel report e fai il controllo a mano: non è mai un successo.
