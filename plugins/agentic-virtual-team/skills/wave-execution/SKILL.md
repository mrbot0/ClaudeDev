---
name: wave-execution
description: How the main session (EngineeringManager) runs a wave through the scheduler, task by task, with fresh implementers (DevelopmentLead plans and rules, then ends), task reviews, bounded fix loops with model escalation, rulings and a resumable ledger in the Agentic Virtual Team. Adapted from superpowers subagent-driven-development.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# wave-execution

## Quando usare questa skill

Quando si esegue una wave: dall'assegnazione dei task fino alla sequenza post-codice.

**Chi fa che cosa.** Il ciclo per task (avvio, revisione del task, giri di correzione, escalation) lo esegue la **sessione principale** (`EngineeringManager`) attraverso lo scheduler, seguendo questa skill. `DevelopmentLead` produce i piani di assegnazione e i ruling e poi termina; `QualityLead` sceglie i revisori e consolida i verdetti e poi termina. I responsabili non avviano agenti, non restano attivi e non scrivono né correggono codice. Ogni avvio e ogni rilancio passa da `scheduler.py` (skill `team-scheduler`).

## 1. Un agente nuovo per task

Ogni task va a un agente nuovo, mai con la cronologia di altri task nel prompt. Il prompt di lancio contiene solo: ID del task, `model` e `model_selection` restituiti da `scheduler.py start`, sha base (HEAD al lancio, da `git rev-parse HEAD`), versione del contesto, brief del task, interfacce, vincoli globali della wave, convenzioni del progetto riportate da `BestPracticeIdiomatic` nel `summary` e percorso della fetta di contesto. Estrai il brief:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-execution/scripts/task-brief.py" --root "${CLAUDE_PROJECT_DIR}" <file-wave> <task>
```

Dà il percorso `stato/wave/<task>.brief.md`; `TASK_NOT_FOUND` se il task non c'è.

## 2. Lavori piccoli e uguali

La stessa correzione su più file va a **un solo** agente in un'unica assegnazione, non a un agente per file.

## 3. Il registro è la mappa di ripresa

Il registro `stato/wave/<W>.ledger.md` è solo aggiunta. Un task con `complete` non si riesegue mai. Per riprendere dopo un'interruzione:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-execution/scripts/ledger.py" --root "${CLAUDE_PROJECT_DIR}" resume --wave <W>
```

Restituisce i task completati, il prossimo task non completo e l'eventuale giro di correzione in corso.

## 4. Revisione del task e ciclo di correzione

Quando un task termina con `DONE` o `DONE_WITH_CONCERNS`:

1. prepara il pacchetto di revisione:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-execution/scripts/review-package.py" --root "${CLAUDE_PROJECT_DIR}" --base <sha-base> --head <sha-finale> --task <ID-task>
```

(`BASE_INVALID` se lo sha non esiste, `EMPTY_DIFF` se non c'è nulla da rivedere);

2. chiedi a `QualityLead` la revisione, che ha due parti: **conformità ai requisiti** e **qualità**. Servono entrambe;
3. registra l'esito nel registro (vedi Registro);
4. scegli:
   - conformità ok e qualità ok: il task è completo;
   - conformità ko, un rilievo critico o importante, o una lacuna confermata: entra nel ciclo di correzione;
   - rilievi minori: nel registro dei rilievi come `deferred`, non entrano nel ciclo.

### Ciclo di correzione

- Un giro = una correzione + una revisione mirata **solo sul diff della correzione**.
- Giri 1-3: "riprendi lo stesso implementatore" vuol dire `enqueue` e `start` dello stesso agente sullo stesso task (stesso modello: `start --model <modello precedente>`, skill `team-scheduler`), passando i rilievi alla lettera e il percorso del report. Registra l'evento `fix-round`.
- Giri 4-5 (da `fix_loop.escalate_from_round`): agente **nuovo** con un modello di un livello superiore, con il report dei tentativi precedenti: `enqueue`, `model-select.py select --fix-round <N> --previous-model <alias>`, poi `start --model M --selection MSEL-n` (skill `team-scheduler`); registra l'evento `escalate`.
- Oltre il limite (`fix_loop.max_rounds`): valuta ogni rilievo aperto e **parcheggialo con ruling** (revisore in errore, oppure problema reale senza effetti a valle) oppure, se è un problema reale su cui si basano task successivi, decidi la correzione minima e portala nel task seguente. Ogni valutazione è una voce nel registro. Skill `rulings`.

Mai correggere da solo: salta la revisione e consuma contesto di coordinamento.

## 5. Dopo l'ultimo task

Quando tutti i task sono `complete`, parte la sequenza post-codice: `DependencyManager`, poi sicurezza e ricerca di bug, poi `RefactoringSynthesizer` (se gli agenti sono installati; altrimenti dichiaralo), poi il controllo di uscita della wave (skill `wave-exit-gate`). Sicurezza e bug hunting partono solo a codice completato.

## 6. Errori da evitare

| Scusa | Realtà |
|---|---|
| "Correggo io, è più veloce" | Salta la revisione e sporca il contesto del responsabile. |
| "Un giro in più e converge" | Oltre il limite il problema è strutturale: si valuta e si decide. |
| "Questo rilievo è sicuramente sbagliato, lo scarto" | Si valuta solo al limite e sempre con ruling registrato. |
| "Riuso l'agente di prima con lo stesso modello" | Se ha fallito, cambia qualcosa: contesto, modello o suddivisione. |
| "Il task è quasi finito, lo segno complete" | `complete` si scrive solo con entrambi i verdetti positivi o con i rilievi parcheggiati. |
| "Due task toccano lo stesso file, partono lo stesso" | Il secondo aspetta; se il blocco dura, riordina la wave e registralo. |

## Registro

Una riga per evento, scritta con `ledger.py append`. Gli eventi `start`, `step-done` e `finish` li scrive `progress.py` (skill `dev-tracking`) nei formati: `start`: `<agente> | <modello> | <MSEL o -> | base=<sha o -> | files=<a,b>`; `finish`: `<stato> [| commits=<a..b>] [| tests=<n/m>]`. Tu scrivi gli altri:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/wave-execution/scripts/ledger.py" --root "${CLAUDE_PROJECT_DIR}" append --task <ID-task> --event <evento> --field <campo> [--field <campo> ...]
```

| Evento | Campi | Esempio |
|---|---|---|
| `review` | `spec=ok\|ko`, `quality=ok\|changes`, elenco `FND-...` | `--event review --field spec=ok --field quality=changes --field FND-0310,FND-0311` |
| `fix-round` | `<n>/<max>`, `addressed=<n>`, `open=<n>` | `--event fix-round --field 1/5 --field addressed=2 --field open=0` |
| `complete` | `review-clean` oppure `parked=<FND,...>` | `--event complete --field review-clean` |

Altri eventi ammessi: `escalate`, `parked`, `ruling`, `blocked`, con campi brevi che dicono chi, quale modello o quale `RUL`/`FND`. Un campo non può contenere ` | ` né andare a capo.

Gli ID dei task di livello wave (`W03-review`, `W03-post-code`) servono ai lavori che non sono task di sviluppo: la revisione della wave e la sequenza post-codice. Vanno scritti nello stesso registro, e a lavoro finito ricevono anche un evento `complete` (`--event complete --field review-clean`): senza, `ledger.py resume` li riporta come prossimo task da fare.

Codici: `EVENT_UNKNOWN` (evento non ammesso), `LEDGER_CORRUPT` (riga non interpretabile), `TASK_ID_INVALID` (ID non nella forma `Wnn-Tnn` o `Wnn-<nome>`).

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `task-brief.py <file-wave> <task>` | estrae il brief in `stato/wave/<task>.brief.md` | `TASK_NOT_FOUND` |
| `review-package.py --base SHA --head SHA --task T` | pacchetto di revisione: commit, statistiche, diff con contesto | `BASE_INVALID`, `EMPTY_DIFF` |
| `ledger.py append --task T --event E --field F ...` | aggiunge una riga al registro | `EVENT_UNKNOWN`, `LEDGER_CORRUPT`, `TASK_ID_INVALID` |
| `ledger.py resume --wave W` | primo task non completo e giro di correzione in corso | `LEDGER_CORRUPT` |

`review-package.py` scrive il pacchetto in `stato/wave/<task>-<head7>.package.md` (`<head7>` = primi 7 caratteri dello SHA di head); `git` mancante dà `not_run` (`GIT_MISSING`), che non è mai un successo. `task-brief.py` scrive il brief in `stato/wave/<task>.brief.md`; se non esiste alcun file `stato/wave/<W>-buone-pratiche-*.md` aggiunge l'avviso `NO_PRACTICE_BRIEF` (warning) e la sezione dice `- nessuno`: segnalalo nel report.
