---
name: lessons-learned
description: Turns Agentic Virtual Team mistakes (failed tests, rejected reviews, rollbacks, incidents, user corrections) into evidence-backed lessons - root-cause analysis, LES/GLES format, level choice, promotion to general with user approval, deduplication, obsolescence and handoff of mechanical lessons to best-practice rules.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# lessons-learned

## Quando usare questa skill

A fine wave e a fine flusso (bassa priorità), subito dopo un rollback o un incidente, e su segnalazione di `TeamEvaluator`. La usa `LessonsLearned`.

La memoria non dimentica e non inventa: una lezione senza prova non entra, e le lezioni superate diventano `obsolete`, mai cancellate.

## 1. Segnali

Una lezione nasce da un segnale. I valori ammessi nel campo `signal` sono:

| `signal` | Quando |
|---|---|
| `test_failure` | un test fallito che ha rivelato un errore di metodo, non un semplice refuso |
| `review_rejected` | una revisione respinta, in particolare se il rilievo si ripete |
| `rollback` | una modifica annullata |
| `incident` | un problema in staging o in produzione |
| `late_requirement_defect` | un difetto dei requisiti scoperto dopo la loro approvazione |
| `user_correction` | l'utente ha corretto il lavoro del team |
| `evaluator_anomaly` | un'anomalia segnalata da `TeamEvaluator` |

Raccogli i segnali del periodo, cioè dall'ultima esecuzione: registri delle wave, rilievi, postmortem, correzioni dell'utente, anomalie.

## 2. Analisi della causa

Per ogni segnale:

1. Chiedi "perché" più volte, fino a una causa su cui il team può agire. "Il test è fallito" non è una causa; "importi rappresentati come float" lo è.
2. Scrivi la regola, in una frase, in forma di istruzione.
3. Elenca gli agenti interessati (`agents`) e le tecnologie (`tags`).
4. Raccogli la prova (`evidence`): `test:<nome>`, `FND-nnnn`, `commit:<sha>`, un percorso di file. Ogni elemento deve esistere.
5. Assegna l'affidabilità (`confidence`, da 0 a 1) secondo quanto la prova è diretta e quante volte si è vista.

Se non trovi la prova, non scrivere la lezione: scartala con il motivo nel report.

## 3. Formato della lezione

Una voce = un file Markdown con frontmatter, `LES-nnnn` per il livello progetto in `lezioni/`, `GLES-nnnn` per il livello generale. L'ID lo assegna lo script, mai tu.

```yaml
---
schema_version: 1
id: LES-0015
type: lesson
level: project                       # general per GLES
author: LessonsLearned
created: 2026-10-17T21:10:00+02:00
status: active                       # proposed | active | obsolete
signal: test_failure
context: "Calcolo del totale ordine nel modulo pagamenti"
what_went_wrong: "Somme di importi in float producevano differenze di un centesimo"
root_cause: "Importi rappresentati come float"
rule: "Gli importi di denaro si rappresentano in decimale o in centesimi interi, mai in float"
agents: [BackendEngineer, DataEncodingFormat, BestPracticeIdiomatic]
tags: [python, pagamenti, numeri]
evidence: ["test:test_order_total_rounding", "FND-0310", "commit:4f2a9c1"]
confidence: 0.9
projects_seen: [progetto-alfa]
mechanical: true
practice_id: null
---
```

Aggiungila con lo script. Il file YAML contiene i campi del formato qui sopra, senza `id`, `created`, `schema_version` e `type`, che aggiunge lo script. Con `--file -` lo script legge lo YAML dall'input standard.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/lessons-learned/scripts/lesson.py" --root "${CLAUDE_PROJECT_DIR}" add --file <lezione.yaml>
```

- `EVIDENCE_MISSING`: manca la prova o l'elenco è vuoto. Completala o scarta la lezione.
- `CONFIDENCE_TOO_LOW`: l'affidabilità è sotto il minimo (parametro `lessons.min_confidence`). Cerca altra prova oppure non registrarla.
- `SCHEMA_INVALID`: un campo manca o ha un valore non ammesso (per esempio un `signal` non previsto), oppure il file YAML non si legge.

## 4. Livello

- **Progetto** (`LES`): la causa dipende dal progetto, dal suo codice o dal suo dominio. Crea una voce con `status: active` solo se sei il proprietario di `lezioni/`.
- **Generale** (`GLES`): la regola vale in qualsiasi progetto. Con `level: general` lo script crea sempre la voce con `status: proposed`, qualunque stato sia indicato: diventa `active` solo con l'approvazione dell'utente (vedi sotto), che lo script non registra. Nella memoria generale (`~/.claude/team-memory/lezioni/`) non scrivi mai senza approvazione.

## 5. Promozione

```
python "${CLAUDE_PLUGIN_ROOT}/skills/lessons-learned/scripts/lesson.py" --root "${CLAUDE_PROJECT_DIR}" promote-candidates
```

Lo script elenca le lezioni con `projects_seen` di lunghezza pari o superiore alla soglia (parametro `lessons.promotion_min_projects`, predefinito 2). Per ogni candidata:

1. prepara la proposta: la `GLES` con `supersedes: [LES-…]`, il motivo e le prove;
2. passala a `ProjectReporter` tramite il manager perché la presenti all'utente;
3. crea la `GLES` solo dopo l'approvazione registrata. Senza approvazione resta una proposta (`status: proposed`).

## 6. Deduplicazione

```
python "${CLAUDE_PLUGIN_ROOT}/skills/lessons-learned/scripts/lesson.py" --root "${CLAUDE_PROJECT_DIR}" dedupe --threshold <X>
```

Lo script elenca le coppie di lezioni attive, di progetto e generali, con testo simile: confronta solo le parole di `rule` e `root_cause` (soglia `lessons.similarity_threshold`), non l'agente né la tecnologia. Controlla tu che `agents` e `tags` siano compatibili prima di unirle. Per ogni coppia da unire tieni la lezione più chiara, unisci le prove e aggiungi il progetto in `projects_seen`. L'altra diventa `superseded`, con il collegamento: non si cancella.

Prima di scrivere una lezione nuova, cerca se esiste già:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/lessons-learned/scripts/lesson.py" --root "${CLAUDE_PROJECT_DIR}" query --agent <Agente> --tech <tecnologia>
```

## 7. Obsolescenza

Una lezione superata da una regola nuova, da un cambio di tecnologia o da una correzione diventa `obsolete`, con `obsolete_reason`. Non si cancella e il suo ID non si riusa.

## 8. Passaggio a regola meccanica

Se la lezione si può verificare con una regola (lint, ricerca nel codice), imposta `mechanical: true` e chiedi, tramite il manager, a `BestPracticeIdiomatic` di creare la regola. Quando esiste, annota `practice_id` con l'ID `BPR`. Non modificare tu le skill: un cambiamento alle skill è una proposta per l'utente.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `lesson.py add --file lezione.yaml` | valida e registra la lezione | `EVIDENCE_MISSING`, `CONFIDENCE_TOO_LOW` |
| `lesson.py dedupe [--threshold X]` | coppie di lezioni da unire | n/d |
| `lesson.py promote-candidates` | lezioni con `projects_seen` oltre la soglia | n/d |
| `lesson.py query --agent A --tech T` | lezioni attive pertinenti | n/d |

Se lo script restituisce `not_run` o `error`, scrivi le lezioni nel report come bozze, dichiara che non sono state registrate e non presentarlo come riuscito.
