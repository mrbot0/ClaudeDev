---
name: coordination-board
description: How Agentic Virtual Team agents that work in parallel claim and release files, announce decisions that affect others, ask colleagues questions, and sync with the board; preloaded by developers, porting agents and reviewers.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# coordination-board

## Quando usare questa skill

Quando lavori in parallelo con altri agenti sugli stessi file o sulle stesse interfacce: sviluppatori, agenti di porting, revisori. Serve a non pestarsi i piedi e a far sapere agli altri ciò che li riguarda.

## Prenotare e rilasciare

Prima di modificare un file, prenotalo. La prenotazione è tutto o niente: se un file è già preso, non ne prenoti nessuno.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/coordination-board/scripts/claims.py" --root "${CLAUDE_PROJECT_DIR}" claim --files <file1> <file2> --task <ID-task> --agent <Agente>
```

- Se dà `ALREADY_CLAIMED`, la risposta indica il titolare. Non attendere: indica il titolare nel `summary` "tramite il manager", se hai già dichiarato l'inizio esegui `progress.py finish --task <ID-task> --status BLOCKED` (skill `dev-tracking`) e chiudi con `BLOCKED`. La sessione principale mette in sequenza i task.
- Se ti serve un file non previsto dal task, prenotalo e dichiaralo come scostamento nel report, con il motivo.
- Per sapere chi ha un file:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/coordination-board/scripts/claims.py" --root "${CLAUDE_PROJECT_DIR}" who-owns --file <file>
```

- A fine lavoro rilascia, dopo il report e il commit:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/coordination-board/scripts/claims.py" --root "${CLAUDE_PROJECT_DIR}" release --task <ID-task> --agent <Agente>
```

  Con `--files <file1> ...` rilasci solo alcuni file. `NOT_OWNER` vuol dire che la prenotazione non è tua: non forzarla, scrivi al manager.

## Annunciare le decisioni

Quando una tua decisione tocca altri (un'interfaccia, un nome, un formato, una nuova dipendenza), registrala con `decision-add` come dice `team-protocol` e scrivi l'annuncio nel `summary` "tramite il manager", che lo porta in bacheca per chi è interessato. Una dipendenza nuova si annuncia sempre così prima di aggiungerla.

## Domande a un collega

Scrivi nel `summary` "tramite il manager" la domanda per un agente preciso, con ciò che ti serve per proseguire. Una domanda, un destinatario. Non aspettare fermo: se puoi, passa a un'altra parte del task.

## Punti di sincronizzazione

Controlla la bacheca e la versione del contesto in due momenti: dopo ogni passo che produce un'interfaccia usata da altri, e prima di consegnare.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/coordination-board/scripts/claims.py" --root "${CLAUDE_PROJECT_DIR}" sync-check --agent <Agente> --context-version <N>
```

`<N>` è la versione del contesto che hai annotato all'inizio con `read-slice`.

- `CONTEXT_CHANGED`: il contesto è cambiato. Rileggi la fetta e controlla che il tuo lavoro sia ancora valido.
- `NEW_BOARD_ITEMS`: ci sono voci nuove per te. Leggile con `board-read --since` prima di proseguire.

Sono avvisi: lo `status` resta `pass`, ma devi agire.

## Disaccordo

Se tu e un collega non siete d'accordo, non risolvete a colpi di modifiche. Scrivi la questione nel `summary` "tramite il manager", con le due posizioni, e chiudi con `BLOCKED` ("disaccordo", con le due posizioni e file:line): la sessione principale lo porta al responsabile competente, che decide con un `ruling` (gestione di `BLOCKED`, passo "piano sbagliato").

## Sobrietà

La bacheca è letta da tutti: tu la leggi, non la scrivi direttamente. Nel `summary` metti solo ciò che cambia il lavoro di qualcuno, in poche righe. Niente cronaca dei tuoi passi: per quella c'è `dev-tracking`.

## Script

| Comando di `claims.py` | Cosa fa | Codici |
|---|---|---|
| `claim --files F1 F2 --task T --agent A` | prenota tutti i file o nessuno | `ALREADY_CLAIMED` (con il titolare) |
| `release --task T --agent A [--files ...]` | rilascia le prenotazioni | `NOT_OWNER` |
| `who-owns --file F` | titolare del file, se c'è | n/d |
| `sync-check --agent A --context-version N` | versione del contesto cambiata? voci nuove per te? | `CONTEXT_CHANGED`, `NEW_BOARD_ITEMS` (avvisi) |
