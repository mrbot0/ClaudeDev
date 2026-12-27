---
name: dev-tracking
description: Mandatory reading and tracking for every Agentic Virtual Team agent that writes code - read the wave index, wave file, task brief, cited contracts and ADRs and the wave ledger before starting; declare what you are working on; log each step; report every deviation from the plan.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# dev-tracking

## Quando usare questa skill

Ogni volta che scrivi codice dentro un task di una wave: sviluppatori, integrazione, sicurezza, cloud, pipeline, porting, specialisti. Ti dice cosa leggere, come dichiarare su cosa lavori e come chiudere il task. Una regola vale su tutte: **uno scostamento dal piano non dichiarato è un difetto**.

## Flusso comune di un task

1. Dichiara l'inizio (`progress.py start`).
2. Fai la lettura obbligatoria.
3. Prenota i file (`claims.py claim`, skill `coordination-board`).
4. Lavora con il ciclo `tdd-cycle`; dopo ogni passo del piano scrivi `progress.py step-done`.
5. Prima di concludere controlla gli scostamenti (`plan-drift.py`).
6. Fai il commit in formato Conventional Commits che cita il task, per esempio `feat(ordini): esportazione CSV [W03-T02]`.
7. Scrivi il report e controllalo (`report-check.py`), chiudi con `progress.py finish`, rilascia i file, restituisci il contratto di stato.

Se devi fermarti prima (`BLOCKED`, `NEEDS_CONTEXT` o altro stop anticipato) dopo `progress.py start`, esegui comunque `progress.py finish --task <ID-task> --status BLOCKED` (o lo stato che restituisci): un task lasciato aperto compare come `STALE_WORK`.

## Lettura obbligatoria, in quest'ordine

1. `docs/waves/00-indice.md`: l'indice delle wave.
2. Il file della wave, per esempio `docs/waves/wave-03-ordini.md`.
3. Il brief del task (`task-brief.py`).
4. I contratti e gli ADR citati nel blocco Interfacce del task.
5. Il registro della wave `stato/wave/<W>.ledger.md`: cosa hanno già fatto gli altri.
6. Il brief delle buone pratiche `stato/wave/<W>-buone-pratiche-<linguaggio>.md`, prodotto da `BestPracticeIdiomatic` all'inizio della wave. Leggilo e tienine presenti le regole per tutto il task. Nel report scrivi la riga `Brief delle buone pratiche letto: <file>`. Se il file non esiste, scrivilo nel report: non è una lettura fatta.
7. Poi `team-protocol`: fetta di contesto, lezioni, bacheca.

## Dichiarare l'inizio

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/progress.py" --root "${CLAUDE_PROJECT_DIR}" start --task <ID-task> --agent <Agente> --model <haiku|sonnet|opus> --files <file1> <file2> --selection <MSEL-n> --base <sha>
```

- `--files` elenca i file del task.
- `--selection` è l'ID della scelta del modello (`MSEL-n`), se te l'hanno dato.
- `--base` è l'hash git da cui parti. Serve a `plan-drift.py` e alla ripresa del lavoro: indicalo sempre.
- ID del task: `Wnn-Tnn` oppure `Wnn-<nome>`, per esempio `W03-review`.

## Un evento per passo

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/progress.py" --root "${CLAUDE_PROJECT_DIR}" step-done --task <ID-task> --step <N> --note "<cosa è stato fatto>"
```

Se dà `TASK_NOT_STARTED`, il task non è stato avviato o è già chiuso: avvialo prima.

La vista di tutti i lavori in corso:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/progress.py" --root "${CLAUDE_PROJECT_DIR}" now
```

`STALE_WORK` è un avviso: un task non ha eventi da troppo tempo.

## Scostamenti

Prima di chiudere, confronta i file toccati con quelli dichiarati:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/plan-drift.py" --root "${CLAUDE_PROJECT_DIR}" --task <ID-task> --base <sha-base> --head <sha-finale>
```

- `UNDECLARED_FILE` (errore): hai toccato un file che il task non prevedeva (`crea`, `modifica` e `test` del file di wave). I file sotto `.team-memory/` e `docs/waves/` non contano.
- `DECLARED_NOT_TOUCHED` (avviso): un file previsto non è stato toccato.
- `ARGS_INVALID`: `--base` o `--head` non è un hash o un nome di riferimento git semplice (niente `..`, niente `-` iniziale): per un intervallo usa i due riferimenti separati.

Ogni scostamento va nel report con il motivo. Se `plan-drift.py` e il report non concordano, il report è sbagliato.

## Report del task

Il report sta in `stato/wave/<W>-<T>.report.md` (relativo a `.team-memory/`; in `report_path` scrivi `.team-memory/stato/wave/<W>-<T>.report.md`) e ha queste sezioni, in quest'ordine:

1. `Stato`: `DONE`, `DONE_WITH_CONCERNS`, `NEEDS_CONTEXT` o `BLOCKED`.
2. `File toccati`.
3. `Test`: comando e risultato.
4. `Scostamenti dal piano`: con il motivo. Vuoto vuol dire nessuno.
5. `Decisioni`: gli ID DEC e RUL registrati.
6. `Dubbi`.

Più la riga `Brief delle buone pratiche letto: <file>`. Per i task marcati dal `WavePlanner` (cicli, ricorsioni, algoritmi su collezioni) il report contiene anche invariante, caso base, passo e complessità: vedi `induction-method`.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/report-check.py" --root "${CLAUDE_PROJECT_DIR}" <report.md>
```

- `SECTION_MISSING` e `SECTION_ORDER`: manca una sezione `## ` o le sezioni non sono nell'ordine sopra.
- `STATUS_INVALID`: la sezione `Stato` non contiene esattamente uno tra `DONE`, `DONE_WITH_CONCERNS`, `NEEDS_CONTEXT`, `BLOCKED`.
- `DRIFT_NOT_EXPLAINED`: un `UNDECLARED_FILE` il cui percorso non compare nella sezione `Scostamenti dal piano`. Conta come spiegazione il percorso scritto in qualunque forma (testo semplice, tra apici inversi, in un elenco, anche con `\`), meglio se seguito dal motivo.
- `DRIFT_CHECK_FAILED` (errore, stato `error`): il confronto con git è fallito (riferimento sconosciuto, non è un repository, tempo scaduto, wave o registro illeggibili). Correggi la causa; non vale come controllo fatto.
- `DRIFT_NOT_CHECKED` (avviso): il controllo degli scostamenti non è stato possibile. Succede se il file non si chiama `<ID-task>.report.md` o se il registro della wave non ha per il task un `start` con `--base` e un `finish` con `--commits` (o se `git` manca, o se la wave non ha un file, come nel flusso `fix`); il resto del report si controlla lo stesso. Non vale come controllo fatto.

## Chiudere

```
python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/progress.py" --root "${CLAUDE_PROJECT_DIR}" finish --task <ID-task> --status <DONE|DONE_WITH_CONCERNS|NEEDS_CONTEXT|BLOCKED> --commits <primo..ultimo> --tests <passati/totali>
```

`--commits` accetta un hash oppure un intervallo `A..B`; `--tests` ha la forma `N/M`, per esempio `5/5`. Poi rilascia i file e restituisci il contratto di stato come dice `team-protocol`.

## Casi limite

| Caso | Cosa fai |
|---|---|
| Il brief non basta per decidere | `NEEDS_CONTEXT` con la domanda precisa, senza indovinare. |
| Il contratto non permette ciò che il task chiede | `BLOCKED` con la spiegazione. Non modifichi il contratto. |
| Serve un file non previsto | Lo prenoti e lo dichiari come scostamento. |
| Serve una nuova dipendenza | La annunci nel `summary` "tramite il manager" e nel report; il manifest e il lockfile li aggiorna `DependencyManager`, secondo la politica del progetto. |
| Un test esistente di un'altra area fallisce | Non lo modifichi: lo segnali nel `summary` "tramite il manager" e nel report. |

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `progress.py start --task T --agent A --model M --files F... [--selection MSEL] [--base SHA]` | dichiara l'inizio | n/d |
| `progress.py step-done --task T --step N --note S` | registra un passo | `TASK_NOT_STARTED` |
| `progress.py finish --task T --status S [--commits A..B] [--tests N/M]` | chiude il task | `TASK_NOT_STARTED` |
| `progress.py now` | lavori in corso | `STALE_WORK` (avviso) |
| `plan-drift.py --task T --base SHA --head SHA` | file toccati contro file dichiarati | `UNDECLARED_FILE`, `DECLARED_NOT_TOUCHED` |
| `report-check.py <report.md>` | sezioni, stato e scostamenti spiegati | `SECTION_MISSING`, `SECTION_ORDER`, `STATUS_INVALID`, `DRIFT_NOT_EXPLAINED`, `DRIFT_CHECK_FAILED`, `DRIFT_NOT_CHECKED` (avviso), `REPORT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT` e `INPUT_UNREADABLE` (`fail`: file fuori dalla radice, anche assoluto, o collegamento) |

Se uno script restituisce `not_run` o `error` (per esempio `git` assente), dichiaralo nel report e fai il controllo a mano: non è mai un successo.
