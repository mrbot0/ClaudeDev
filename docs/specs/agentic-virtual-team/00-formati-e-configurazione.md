# Agentic Virtual Team — 00. Formati e configurazione

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Documento principale:** `../2026-10-17-software-engineering-team-design.md`
**Versione dei formati:** `schema_version: 1`
**Scopo:** definire in modo esatto tutti i formati condivisi (memoria, bacheca, decisioni, rilievi, report, wave, browser), il contratto di uscita degli script deterministici, la selezione dei modelli e i file di configurazione con i loro valori iniziali. Tutti gli altri file di questa cartella usano questi formati senza ridefinirli.

Tutti i valori negli esempi sono sintetici.

---

## 1. Convenzioni generali

### 1.1 Codifica, date, nomi

| Elemento | Regola |
|---|---|
| Codifica dei file | UTF-8 senza BOM, fine riga `\n` |
| Date e orari | ISO 8601 con fuso: `2026-10-17T19:42:05+02:00`; solo data: `2026-10-17` |
| Durate | millisecondi interi (`duration_ms`) |
| Nomi di file e cartelle | kebab-case, senza spazi né accenti |
| Nomi di agenti nei file | nome breve senza suffisso, come nel catalogo: `ArchitectureModeling`, `PlaywrightTest` |
| Modelli | sempre alias: `haiku`, `sonnet`, `opus` (mai ID fissi); il modello di ogni compito si sceglie con la sezione 15 |
| Lingua del contenuto | quella del progetto (default italiano); chiavi YAML/JSON sempre in inglese minuscolo con `_` |

### 1.2 Identificativi

Ogni voce ha un ID univoco nel proprio ambito. Il numero è progressivo, a 4 cifre, assegnato da `memory.py next-id <tipo>` (mai a mano, per evitare collisioni tra agenti in parallelo: il comando usa un lock).

| Prefisso | Tipo | Ambito | Esempio |
|---|---|---|---|
| `REQ` | requisito funzionale | progetto | `REQ-0012` |
| `NFR` | requisito non funzionale | progetto | `NFR-0004` |
| `ADR` | decisione di architettura | progetto | `ADR-0003` |
| `DEC` | decisione registrata da un agente | progetto | `DEC-0042` |
| `RUL` | decisione su un conflitto o un'ambiguità (ruling) | progetto | `RUL-0007` |
| `LES` | lezione di progetto | progetto | `LES-0015` |
| `GLES` | lezione generale | generale | `GLES-0102` |
| `KNW` | voce di conoscenza esterna | generale | `KNW-0230` |
| `BPR` | buona pratica del catalogo | generale | `BPR-0051` |
| `SRC` | documento sorgente letto | progetto | `SRC-0008` |
| `CTX` | versione del pacchetto di contesto | progetto | `CTX-0006` |
| `RSK` | rischio | progetto | `RSK-0009` |
| `W` + `T` | wave e task | progetto | `W03`, `W03-T02` |
| `FND` | rilievo di revisione | progetto | `FND-0310` |
| `BRD` | voce della bacheca | progetto | `BRD-1204` |
| `APR` | approvazione o notifica all'utente | progetto | `APR-0011` |
| `CAL` | versione della calibrazione | generale e progetto | `CAL-0004` |
| `MSEL` | scelta del modello per un compito | progetto | `MSEL-0120` |
| `MSG`, `T`, `PT` | messaggio di posta, thread, punto estratto | archivio di posta | `MSG-0042`, `T-0007`, `PT-0019` |
| `BLIM`, `BPAG`, `BPRC`, `BRUN` | limiti, modello di pagina, procedura, esecuzione dell'operatore del browser | memoria dell'operatore | `BPRC-0003` |

Gli ID non vengono mai riusati, nemmeno dopo l'obsolescenza della voce.

### 1.3 Percorsi

```
<progetto>/
├── .team-memory/                      # memoria di progetto (versionata con git)
│   ├── config/
│   │   ├── project.yaml               # configurazione del progetto (sezione 9)
│   │   ├── profiles.yaml              # flussi e fasi (sezione 10)
│   │   ├── routing.yaml               # tabella dei revisori (sezione 11)
│   │   └── models.yaml                # gamme di modelli per agente (sezione 15)
│   ├── progetto/
│   │   ├── requisiti/                 # documento dei requisiti e versioni
│   │   ├── adr/                       # ADR-nnnn.md
│   │   ├── contratti/                 # API, modello dati, nomi condivisi
│   │   └── decisioni/                 # DEC-nnnn.md, RUL-nnnn.md
│   ├── contesto/
│   │   ├── fonti/                     # SRC-nnnn.md (documenti normalizzati)
│   │   ├── manifest.json              # elenco dei documenti letti
│   │   ├── pacchetti/                 # CTX-nnnn.md + indice
│   │   └── intake/                    # domande e risposte di contesto
│   ├── stato/
│   │   ├── scheduler.json             # coda e agenti attivi (sezione 8)
│   │   ├── approvazioni/              # APR-nnnn.md
│   │   ├── in-lavorazione.json        # chi lavora su cosa (sezione 6.4)
│   │   ├── modelli/                   # MSEL-nnnn.json (sezione 15.5)
│   │   ├── locks/                     # prenotazioni dei file (sezione 6.3)
│   │   └── wave/                      # registri e report delle wave
│   ├── bacheca/                       # BRD-nnnn.md (solo aggiunta)
│   ├── rilievi/                       # FND-nnnn.md
│   ├── lezioni/                       # LES-nnnn.md
│   ├── rischi/                        # RSK-nnnn.md
│   ├── conoscenza/                    # copia di lavoro delle voci KNW e BPR usate
│   ├── calibrazione/                  # sovrascritture di progetto (sezione 12)
│   ├── browser/                       # memoria dell'operatore per questo progetto
│   └── mail/                          # archivi di posta analizzati (sezione 16)
├── docs/
│   ├── waves/                         # 00-indice.md, wave-NN-<nome>.md
│   └── riepilogo-progetto.md          # mantenuto da DecisionScribe
└── ...

~/.claude/team-memory/                 # memoria generale (fuori dai progetti)
├── lezioni/                           # GLES-nnnn.md
├── conoscenza/                        # KNW-nnnn.md
├── buone-pratiche/                    # BPR-nnnn.md + regole/ (lint, Semgrep)
├── calibrazione/                      # parametri.yaml generale + versioni
├── config/models.yaml                 # gamme di modelli di default
└── browser/                           # memoria generale dell'operatore
```

Una voce = un file. Ogni cartella di voci ha un `_indice.md` rigenerato da `memory.py reindex` (mai modificato a mano).

---

## 2. Formato base di una voce di memoria

Ogni voce è un file Markdown con frontmatter YAML. Campi comuni a tutti i tipi:

| Campo | Tipo | Obbligatorio | Valori / note |
|---|---|---|---|
| `schema_version` | intero | sì | `1` |
| `id` | stringa | sì | secondo 1.2 |
| `type` | stringa | sì | `decision`, `ruling`, `lesson`, `knowledge`, `practice`, `source`, `context`, `risk`, `board`, `finding`, `approval`, `adr`, `browser_limits`, `browser_page`, `browser_procedure`, `browser_run` |
| `level` | stringa | sì | `project` o `general` |
| `author` | stringa | sì | nome breve dell'agente, oppure `user` |
| `created` | data-ora | sì | |
| `updated` | data-ora | no | |
| `status` | stringa | sì | dipende dal tipo; comuni: `active`, `proposed`, `obsolete`, `superseded`, `rejected` |
| `supersedes` | lista di ID | no | voci che questa sostituisce |
| `superseded_by` | ID | no | impostato da `memory.py` quando arriva la sostituta |
| `evidence` | lista | per i tipi che lo richiedono | riferimenti verificabili: percorso di file, `commit:<sha>`, `test:<nome>`, `FND-nnnn`, `SRC-nnnn p.12`, URL |
| `confidence` | numero 0-1 | per lezioni, conoscenza, rilievi | |
| `tags` | lista di stringhe | no | tecnologie, aree, es. `[python, pagamenti]` |
| `agents` | lista | no | agenti a cui la voce è rivolta (usato per filtrare) |

Regole:
- **Proprietario**: solo l'agente proprietario dell'area (tabella 14.1 del documento principale) crea voci con `status: active`; gli altri creano voci `status: proposed` che il proprietario accetta (`active`) o rifiuta (`rejected`, con motivo).
- **Mai cancellare**: una voce superata diventa `obsolete` o `superseded`, con `obsolete_reason` o `superseded_by`.
- **Validazione**: `memory.py validate <file>` controlla campi, tipi, valori ammessi, esistenza degli ID citati. Una voce non valida non viene scritta.

---

## 3. Formati specifici

### 3.1 Decisione (`DEC`)

```markdown
---
schema_version: 1
id: DEC-0042
type: decision
level: project
author: ArchitectureModeling
created: 2026-10-17T19:42:05+02:00
status: active
subject: database-principale           # chiave per trovare decisioni sullo stesso argomento
decision: PostgreSQL al posto di MongoDB
reason: REQ-0014 (transazioni) e REQ-0020 (report relazionali)
alternatives:
  - option: MongoDB
    rejected_because: transazioni multi-documento più complesse
impact: high                           # high | medium | low
reversible: false
areas: [architettura, dati]
user_approved: APR-0005                # ID dell'approvazione, se c'è
phase: architettura
wave: null
evidence: [progetto/adr/ADR-0003.md]
---

Note libere facoltative.
```

Regole di rilevanza per il riepilogo (12.2 del documento principale): entra se `impact` è `high` o `medium`, oppure `reversible: false`, oppure `user_approved` non è nullo, oppure `supersedes` non è vuoto, oppure `areas` contiene almeno 2 aree. I pesi sono in `parametri.yaml` (`decision_journal.*`).

### 3.2 Ruling (`RUL`)

Come la decisione, con in più:

```yaml
type: ruling
conflict: "SecuritySAST chiede validazione lato server, FrontendEngineer la vuole solo lato client"
priority_rule: sicurezza > correttezza > prestazioni > stile
ruling: validazione su entrambi i lati, quella lato server è vincolante
cost_if_wrong: "un giro di revisione in più sul modulo moduli"
```

### 3.3 Lezione (`LES` / `GLES`)

```yaml
---
schema_version: 1
id: LES-0015
type: lesson
level: project                       # general per GLES
author: LessonsLearned
created: 2026-10-17T21:10:00+02:00
status: active                       # proposed | active | obsolete
signal: test_failure                 # test_failure | review_rejected | rollback | incident | late_requirement_defect | user_correction | evaluator_anomaly
context: "Calcolo del totale ordine nel modulo pagamenti"
what_went_wrong: "Somme di importi in float producevano differenze di un centesimo"
root_cause: "Importi rappresentati come float"
rule: "Gli importi di denaro si rappresentano in decimale o in centesimi interi, mai in float"
agents: [BackendEngineer, DataEncodingFormat, BestPracticeIdiomatic]
tags: [python, pagamenti, numeri]
evidence: ["test:test_order_total_rounding", "FND-0310", "commit:4f2a9c1"]
confidence: 0.9
projects_seen: [progetto-alfa]       # per la promozione a generale
mechanical: true                     # verificabile da una regola → passa a BestPracticeIdiomatic
practice_id: null                    # BPR collegata, quando creata
---
```

Promozione: `lesson.py promote-candidates` propone come generale una lezione con `projects_seen` di lunghezza ≥ `lessons.promotion_min_projects` (default 2). La promozione crea una `GLES` con `supersedes: [LES-…]` e richiede l'approvazione dell'utente (decisione 3 della sezione 16 del documento principale).

### 3.4 Conoscenza esterna (`KNW`)

```yaml
type: knowledge
kind: version                        # version | deprecation | vulnerability | practice | eol
subject: "fastapi"
ecosystem: pypi
statement: "Ultima versione stabile 0.12x; la 0.9x non è più supportata"
source_urls: ["https://pypi.org/project/fastapi/"]
checked: 2026-10-17
expires: 2026-11-16                  # checked + knowledge.max_age_days
confidence: 0.95
```

### 3.5 Buona pratica (`BPR`)

```yaml
type: practice
title: "Timeout obbligatorio nelle chiamate HTTP in uscita"
applies_to: [python, requests, httpx]
source: "LES-0021 / documentazione ufficiale httpx"
rationale: "Senza timeout un fornitore lento blocca i worker"
example_good: "httpx.get(url, timeout=5.0)"
example_bad: "httpx.get(url)"
check: mechanical                    # mechanical | judgment
rule_file: buone-pratiche/regole/BPR-0051.semgrep.yml   # solo se mechanical
rule_tested: true                    # provata su esempi giusti e sbagliati
severity: important                  # critical | important | minor
```

### 3.6 Fonte normalizzata (`SRC`) e manifest

Frontmatter della fonte:

```yaml
type: source
original_name: "Capitolato tecnico v3.pdf"
original_path: "input/capitolato-v3.pdf"
format: pdf                          # pdf | docx | xlsx | xls | csv | pptx | md | txt | html | eml | image | zip-member
sha256: "9b1c…"
pages_total: 42
pages_extracted: 42
ocr_pages: [17, 18]
vision_pages: [30]                   # pagine o immagini descritte con un modello con visione
pii_found: true
injection_flags: 0                   # frasi sospette segnalate da injection-scan.py
status: active                       # active | superseded (nuova versione del documento) | unreadable
unreadable_reason: null              # es. "protetto da password"
```

Ancore nel corpo, usate dalle citazioni:

```markdown
<a id="p12"></a>
## Pagina 12
...
<a id="Costi!B7"></a>
| Voce | Importo |
```

Formato delle citazioni nei pacchetti di contesto: `[S:SRC-0007 p.12]`, `[S:SRC-0003 Costi!B7]`, `[S:SRC-0009 slide 4]`.

`contesto/manifest.json`:

```json
{
  "schema_version": 1,
  "sources": [
    {
      "id": "SRC-0007",
      "original_name": "Capitolato tecnico v3.pdf",
      "sha256": "9b1c…",
      "format": "pdf",
      "read_at": "2026-10-17T18:05:11+02:00",
      "status": "active",
      "completeness": {"pages_total": 42, "pages_extracted": 42, "empty_ratio": 0.02}
    }
  ]
}
```

### 3.7 Pacchetto di contesto (`CTX`)

```yaml
type: context
version: 6
previous: CTX-0005
built_from:
  sources: [SRC-0001, SRC-0007]
  decisions: [DEC-0042]
  adr: [ADR-0003]
  contracts: [contratti/api-ordini.yaml]
  repo_index_commit: "4f2a9c1"
delta_summary: "Aggiunta decisione database (DEC-0042); indicizzato il modulo ordini"
affected_agents: [BackendEngineer, DataEngineer, DatabaseOptimizer]
```

Corpo: sezioni fisse `Sintesi del progetto`, `Vincoli`, `Glossario`, `Decisioni approvate`, `Contratti`, `Indice del codice`, `Domande aperte`, `Contraddizioni`. Le fette per agente (`slice.py`) sono estratti di queste sezioni e non vengono salvate: si rigenerano.

### 3.8 Voce della bacheca (`BRD`)

```yaml
type: board
kind: announce                       # announce | claim | release | decision_ref | question | answer | sync
author: BackendEngineer
wave: W03
task: W03-T02
to: null                             # agente destinatario per question; null = tutti
refers_to: null                      # BRD a cui risponde (per answer)
files: ["src/ordini/servizio.py"]    # per claim e release
text: "Il campo amount è in centesimi interi (vedi DEC-0044)"
```

Le prenotazioni (`claim`/`release`) sono gestite **solo** da `claims.py`, che scrive la voce e aggiorna il lock (sezione 6.3). Gli agenti non scrivono `claim` a mano.

### 3.9 Rilievo di revisione (`FND`)

```yaml
type: finding
reviewer: SecuritySAST
wave: W03
task: W03-T02
severity: important                  # critical | important | minor
category: injection                  # dalla checklist del revisore
file: src/ordini/repository.py
line: 88
evidence: "Query costruita concatenando order_id (semgrep: python.lang.security.audit.formatted-sql-query)"
tool_result: "semgrep:rule-id"       # null se il rilievo nasce solo dall'analisi del modello
suggested_fix: "Usare parametri della query"
confidence: 0.9
status: open                         # open | addressed | parked | rejected | deferred
resolution: null                     # motivo per parked/rejected (formato ruling)
duplicate_of: null                   # impostato da dedupe-findings.py
```

Regola: `evidence` è obbligatoria; senza prova il rilievo non viene accettato da `findings.py validate`.

### 3.10 Approvazione o notifica (`APR`)

```yaml
type: approval
kind: approval                       # approval | notification
phase: architettura
requested_by: EngineeringManager
prepared_by: ProjectReporter
question: "Approvi l'architettura B (monolite modulare su PostgreSQL)?"
options:
  - id: A
    label: "Microservizi"
    consequences: "Più costi operativi, scala per servizio"
  - id: B
    label: "Monolite modulare"
    consequences: "Più semplice da gestire, scala verticale fino a NFR-0004"
recommendation: B
answer: B                            # null finché l'utente non risponde
answered_at: 2026-10-17T20:02:00+02:00
notes: null
```

### 3.11 Rischio (`RSK`)

```yaml
type: risk
category: vendor                     # technology | vendor | schedule | security | data | people | cost
description: "L'API del fornitore pagamenti non ha ambiente sandbox stabile"
probability: 3                       # 1-5
impact: 4                            # 1-5
score: 12                            # calcolato da risk.py (probabilità × impatto, pesi in parametri.yaml)
mitigation: "Simulatore locale + test di contratto"
plan_b: "Fornitore alternativo già valutato (DEC-0051)"
owner: IntegrationEngineer
review_by: 2026-10-24
```

### 3.12 ADR

```markdown
---
schema_version: 1
id: ADR-0003
type: adr
level: project
author: ArchitectureModeling
created: 2026-10-17T19:40:00+02:00
status: active                       # proposed | active | superseded
requirements: [REQ-0014, REQ-0020, NFR-0004]
---

## Contesto
## Decisione
## Alternative considerate
## Conseguenze
```

---

## 4. Requisiti

### 4.1 Struttura del documento dei requisiti

File: `.team-memory/progetto/requisiti/requisiti.md` (versioni precedenti in `requisiti/versioni/vN.md`). Sezioni obbligatorie, nell'ordine:

1. `Obiettivi e misure di successo`
2. `Utenti e attori`
3. `Scenari`
4. `Requisiti funzionali`
5. `Requisiti non funzionali`
6. `Vincoli`
7. `Fuori ambito`
8. `Glossario`
9. `Domande aperte`

### 4.2 Formato di un requisito

```markdown
### REQ-0012 — Esportazione degli ordini in CSV
- **Priorità:** Must            <!-- Must | Should | Could | Won't -->
- **Attori:** amministratore
- **Descrizione:** L'amministratore può esportare gli ordini di un intervallo di date in un file CSV.
- **Criteri di accettazione:**
  - Dato un intervallo con 3 ordini, quando l'amministratore esporta, allora il file contiene 3 righe più l'intestazione.
  - Dato un intervallo senza ordini, quando esporta, allora riceve un file con la sola intestazione.
- **Fonti:** [S:SRC-0007 p.12]
- **Stato:** approvato           <!-- bozza | da chiarire | approvato | rimosso -->
```

Requisito non funzionale:

```markdown
### NFR-0004 — Tempo di risposta dell'elenco ordini
- **Categoria:** prestazioni     <!-- prestazioni | sicurezza | disponibilità | usabilità | accessibilità | privacy | manutenibilità | portabilità | conformità -->
- **Misura:** 95° percentile ≤ 300 ms con 50 utenti contemporanei
- **Come si verifica:** test di carico k6 in staging
- **Stato:** approvato
```

`req-doc.py validate` richiede: tutte le sezioni presenti, ID univoci e nel formato, ogni `REQ` con almeno un criterio di accettazione, ogni `NFR` con `Misura` contenente un numero e un'unità, e `Come si verifica`.

### 4.3 ID dei requisiti nel codice e nei test

- Test: l'ID compare nel nome o in un'annotazione, es. `test_REQ_0012_export_empty_range` oppure `test('REQ-0012 export with empty range', …)`.
- Codice (facoltativo): commento `# REQ-0012` solo nel punto di ingresso della funzione.
- `trace-tests.py` riconosce le forme `REQ-0012` e `REQ_0012`.

---

## 5. Wave

### 5.1 Indice delle wave (`docs/waves/00-indice.md`)

```markdown
---
schema_version: 1
type: wave_index
architecture: [ADR-0003, ADR-0004]
requirements_version: 3
waves: [W01, W02, W03, W04]
critical_path: [W01, W02, W04]
---

## Vincoli globali
- Python 3.12, FastAPI, PostgreSQL 16 (da ADR-0003)
- Importi in centesimi interi (DEC-0044)

## Mappa dei file
| File | Responsabilità | Wave |
|---|---|---|

## Dipendenze tra wave
(grafo Mermaid generato da wave-graph.py)
```

### 5.2 File di wave (`docs/waves/wave-03-ordini.md`)

````markdown
---
schema_version: 1
type: wave
id: W03
name: ordini
depends_on: [W01, W02]
requirements: [REQ-0010, REQ-0011, REQ-0012]
max_parallel: 3
status: planned                      # planned | in_progress | gate | done | blocked
---

## Obiettivo
Gestione degli ordini: creazione, elenco, esportazione.

## Riceve dalle wave precedenti
- `db.session.get_session() -> Session` (W01-T03)
- `auth.deps.require_role(role: str)` (W02-T01)

## Vincoli globali
(copiati da 00-indice.md)

## Focus di revisione
- Intervallo di date invertito nell'esportazione
- Ordini con importo zero

### W03-T02: Esportazione CSV
- **Agente:** BackendEngineer · **Complessità stimata:** 0.35 (sezione 15.3) · **Modello proposto:** sonnet
- **File:** crea `src/ordini/export.py`; modifica `src/ordini/router.py`; test `tests/ordini/test_export.py`
- **Interfacce:**
  - Usa: `get_session()` (W01-T03), `require_role("admin")` (W02-T01)
  - Produce: `export_orders(start: date, end: date) -> Iterator[str]`
- **Requisiti:** REQ-0012

- [ ] Passo 1: scrivere il test `test_REQ_0012_export_three_orders` (3 righe + intestazione)
- [ ] Passo 2: eseguirlo e verificare che fallisce
- [ ] Passo 3: implementare `export_orders` in `src/ordini/export.py`
- [ ] Passo 4: eseguire i test e verificare che passano
- [ ] Passo 5: commit

## Controllo di uscita
- tutti i test verdi; revisione dei task superata; sicurezza e bug hunting superati
- nessun rilievo critico o importante aperto
- requisiti REQ-0010..REQ-0012 coperti da test
````

Il modello indicato nel file di wave è solo una **proposta**: quello effettivo lo sceglie `model-select.py` al momento dell'avvio (sezione 15), perché può cambiare con lo stato del lavoro (es. giri di correzione falliti).

### 5.3 Registro della wave (`stato/wave/W03.ledger.md`)

Una riga per evento, solo aggiunta, scritta da `progress.py` e `ledger.py`:

```
2026-10-17T21:00:02+02:00 | W03-T02 | start | BackendEngineer | sonnet | MSEL-0120 | base=4f2a9c1
2026-10-17T21:06:40+02:00 | W03-T02 | step-done | 1 | test scritto
2026-10-17T21:19:12+02:00 | W03-T02 | finish | DONE | commits=4f2a9c1..8d01b2e | tests=5/5
2026-10-17T21:25:30+02:00 | W03-T02 | review | spec=ok | quality=changes | FND-0310,FND-0311
2026-10-17T21:40:03+02:00 | W03-T02 | fix-round | 1/5 | addressed=2 | open=0
2026-10-17T21:41:00+02:00 | W03-T02 | complete | review-clean
```

Eventi ammessi: `start`, `step-done`, `finish`, `review`, `fix-round`, `escalate`, `parked`, `ruling`, `complete`, `blocked`. Dopo un'interruzione, un task con `complete` non viene mai rieseguito.

### 5.4 Report del task (`stato/wave/W03-T02.report.md`)

Sezioni obbligatorie, controllate da `report-check.py`:

1. `Stato` — `DONE`, `DONE_WITH_CONCERNS`, `NEEDS_CONTEXT` o `BLOCKED`
2. `File toccati`
3. `Test` — comando, risultato
4. `Scostamenti dal piano` — con motivo (vuoto = nessuno; `plan-drift.py` deve concordare)
5. `Decisioni` — ID DEC/RUL registrati
6. `Dubbi`

---

## 6. Stato del lavoro

### 6.1 Contratto di stato di un agente

Ogni agente termina restituendo questo JSON (validato da `memory.py status-report`):

```json
{
  "agent": "BackendEngineer",
  "task": "W03-T02",
  "status": "DONE",
  "summary": "Esportazione CSV implementata, 5 test verdi",
  "report_path": ".team-memory/stato/wave/W03-T02.report.md",
  "commits": ["8d01b2e"],
  "context_version": 6,
  "model_used": "sonnet",
  "model_selection": "MSEL-0120",
  "decisions": ["DEC-0045"],
  "concerns": []
}
```

`status`: `DONE` | `DONE_WITH_CONCERNS` | `NEEDS_CONTEXT` | `BLOCKED`. Per i responsabili `task` è l'ID della fase e `report_path` punta al piano di assegnazione.

### 6.2 Piano di assegnazione di un responsabile

```yaml
schema_version: 1
lead: DevelopmentLead
phase: sviluppo
wave: W03
assignments:
  - task: W03-T01
    agent: BackendEngineer
    task_type: implement_with_design      # tipo di compito (sezione 15.2)
    complexity_hint: null                 # facoltativo: il responsabile può segnalare un'eccezione motivata
    inputs: [docs/waves/wave-03-ordini.md]
    depends_on: []
    done_when: "controllo di uscita del task"
  - task: W03-T02
    agent: BackendEngineer
    task_type: implement_from_plan
    complexity_hint: null
    inputs: [docs/waves/wave-03-ordini.md]
    depends_on: []
    done_when: "controllo di uscita del task"
```

Il piano **non** fissa il modello: indica il tipo di compito e lascia la scelta a `model-select.py` (sezione 15). Validato da `validate-assignment.py` (agente esistente e del gruppo giusto o del pool, nessun ciclo, `task_type` ammesso per quell'agente, file disgiunti per i task senza dipendenze reciproche).

### 6.3 Prenotazioni dei file

- Lock: un file `stato/locks/<hash-del-percorso>.lock` con contenuto `{"file": "...", "agent": "...", "task": "...", "since": "..."}`, creato in modo atomico (creazione esclusiva). Se esiste, la prenotazione fallisce.
- `claims.py claim --files a b --task W03-T02` prenota tutti i file o nessuno.
- Una prenotazione più vecchia di `claims.stale_after_minutes` senza eventi nel registro è segnalata come ferma a `DevelopmentLead`; non viene mai rimossa in automatico.

### 6.4 In lavorazione (`stato/in-lavorazione.json`)

```json
{
  "updated": "2026-10-17T21:06:40+02:00",
  "active": [
    {
      "agent": "BackendEngineer",
      "model": "sonnet",
      "wave": "W03",
      "task": "W03-T02",
      "files": ["src/ordini/export.py", "src/ordini/router.py"],
      "step": "3/5 implementazione",
      "since": "2026-10-17T21:00:02+02:00",
      "last_event": "2026-10-17T21:06:40+02:00"
    }
  ]
}
```

Aggiornato da `progress.py`; letto dal comando `status` e da `progress.py now`, che segnala come fermo chi non ha eventi da più di `progress.stale_after_minutes`.

---

## 7. Contratto degli script deterministici

### 7.1 Uscita

Tutti gli script stampano su stdout **un solo** oggetto JSON:

```json
{
  "tool": "wave-validate",
  "version": "1.0.0",
  "status": "fail",
  "summary": "2 problemi: file condiviso in W03, interfaccia non prodotta",
  "details": [
    {"code": "WAVE_FILE_OVERLAP", "severity": "error", "message": "src/ordini/router.py in W03-T01 e W03-T02", "where": "docs/waves/wave-03-ordini.md"},
    {"code": "IFACE_NOT_PRODUCED", "severity": "error", "message": "require_role non prodotta da nessuna wave precedente", "where": "W03-T02"}
  ],
  "duration_ms": 184
}
```

| `status` | Codice di uscita | Significato |
|---|---|---|
| `pass` | 0 | controllo superato |
| `fail` | 1 | controllo non superato (con `details`) |
| `error` | 2 | lo strumento ha avuto un errore |
| `not_run` | 3 | strumento o prerequisito mancante (con `summary` che dice cosa manca) |

Regole:
- `not_run` e `error` non valgono mai come `pass`: chi legge il risultato lo dichiara nel proprio report.
- Messaggi diagnostici su stderr; stdout solo il JSON.
- `details[].code` è un codice stabile in maiuscolo, documentato nel file di riferimento della skill.
- Gli script non chiedono input interattivi e non modificano file, salvo quelli con un comando esplicito di scrittura (`add`, `apply`, `claim`, `save`…).

### 7.2 Adattatori di strumenti esterni

Un adattatore esegue lo strumento (es. Semgrep, actionlint), ne legge l'output nativo e lo converte nel formato 7.1. Se lo strumento non è installato restituisce `not_run`. Il nome dell'adattatore indica lo strumento (`semgrep-adapter.py`) o la funzione (`openapi-lint.py`).

### 7.3 Ambiente

- Python ≥ 3.10, solo libreria standard, salvo le eccezioni dichiarate nel `requirements.txt` della skill (lettura dei documenti, OCR).
- Percorsi passati come argomenti, mai dedotti dalla cartella corrente; la radice del progetto si passa con `--root` o con la variabile `AVT_PROJECT_ROOT`.
- Nessuna rete, salvo gli script che la dichiarano (`registry-check.py`, `advisories.py`); senza rete restituiscono `not_run`.

---

## 8. Scheduler (`stato/scheduler.json`)

```json
{
  "schema_version": 1,
  "profile": "cloud",
  "limits": {"max_active": 10, "max_developers": 5},
  "active": [
    {"agent": "BackendEngineer", "task": "W03-T02", "started": "2026-10-17T21:00:02+02:00", "model": "sonnet", "model_selection": "MSEL-0120"}
  ],
  "queue": [
    {"agent": "SecuritySAST", "task": "W03-review", "task_type": "review", "priority": 2, "depends_on": ["W03-T01", "W03-T02"], "reason": "tabella revisori: qualsiasi codice"}
  ],
  "done": [
    {"agent": "WavePlanner", "task": "piano", "status": "DONE", "model": "opus", "finished": "2026-10-17T20:40:00+02:00"}
  ]
}
```

- `priority`: 1 = percorso critico, 2 = sicurezza e correttezza, 3 = qualità e prestazioni, 4 = documentazione, lezioni, diario.
- `scheduler.py next` restituisce gli agenti da avviare ora: dipendenze soddisfatte, posti liberi, priorità più alta prima, a parità l'ordine di inserimento. Per ognuno chiama `model-select.py` e restituisce anche il modello da usare.
- I limiti vengono letti da `parametri.yaml` del profilo attivo, non dal file di stato.

---

## 9. Configurazione del progetto (`config/project.yaml`)

```yaml
schema_version: 1
name: progetto-alfa
language: it
profile: cloud                       # cloud | local | hybrid
stack:
  languages: [python, typescript]
  frameworks: [fastapi, react]
  databases: [postgresql]
  cloud: aws                         # aws | gcp | azure | none
  package_managers: [uv, npm]
checks:                              # strumenti per livello (13.2); vuoto = salta con not_run
  level1:
    python: [ruff-format, ruff]
    typescript: [prettier, eslint]
  level2:
    python: [pytest-module, mypy]
    typescript: [vitest-module, tsc]
  level3: [pytest, vitest, semgrep, osv-scanner, gitleaks, openapi-lint]
  level4: [zap-baseline, k6, syft, cosign]
environments:
  dev: "http://localhost:8000"
  staging: "https://staging.example.test"
  production: "https://app.example.com"
dast_allowlist: ["http://localhost:8000", "https://staging.example.test"]   # mai production
mcp:
  required: [playwright, chrome-devtools, context7, github]
  optional: [postgres, figma]
plugins: [agentic-virtual-team, agentic-virtual-team-review, agentic-virtual-team-delivery]
local_models:                        # usato solo con profile local o hybrid
  haiku: "qwen3.5"
  sonnet: "qwen3.5"
  opus: "qwen3.5"
  min_context: 65536
hybrid:                              # usato solo con profile hybrid
  cloud_tiers: [opus]                # tier eseguiti in cloud; gli altri in locale
user_approvals:                      # punti [A] (protetti: si possono solo aggiungere)
  mandatory: [requisiti, architettura, rilascio-produzione]
  notify: [piano, accettazione]
```

`env-doctor.py` verifica che gli strumenti elencati esistano; quelli mancanti producono `not_run` nei controlli, mai un successo.

---

## 10. Profili dei flussi (`config/profiles.yaml`)

Descrive i flussi della sezione 7 del documento principale in forma leggibile dagli script.

```yaml
schema_version: 1
flows:
  new-project:
    phases:
      - id: contesto
        steps:
          - [ContextKnowledge]                          # passo sequenziale
          - parallel: [DocumentIngestion]
            instances: per_document_group
          - [DocumentSynthesis]
          - [ContextKnowledge]
        gate: null
      - id: requisiti
        lead: ProductLead
        steps:
          - [RequirementsElicitation]
          - [RequirementsQuality]
          - parallel: [UXDesign, Prototyping]
            optional: true
          - [DecisionScribe]
        gate: approval                                   # approval | notification | none
      - id: architettura
        lead: ArchitectureLead
        steps:
          - [ContextKnowledge]
          - parallel: [ArchitectureModeling, DomainModeling]
          - parallel: [APIDesign, ThreatModeling, TechnologyAdvisor]
          - parallel: [CloudPlatformEngineer]
            when: "stack.cloud != none"
          - [DevilsAdvocate]
          - [ArchitectureModeling]
          - [DecisionScribe]
        gate: approval
      - id: piano
        lead: DevelopmentLead
        steps:
          - [WavePlanner]
          - [RiskRegister]
          - [DecisionScribe]
        gate: notification
      - id: sviluppo
        lead: DevelopmentLead
        per_wave: true
        steps:
          - [ContextKnowledge]
          - parallel: [DevEnvironment, CIPipelineEngineer]
            when: "wave == first"
          - developers_from_plan: true                   # gli agenti li decide il piano della wave
          - [DependencyManager]
          - parallel: [SecuritySAST, KnowledgeSecurity, SupplyChainSecurity, TestingRegression, E2EQuality, ResourceConcurrency]
            plus_routing: true                           # aggiunge i revisori dalla tabella dei file
          - [RefactoringSynthesizer]
          - [ContextKnowledge]
          - parallel: [DecisionScribe, LessonsLearned, TeamEvaluator]
            priority: 4
        gate: wave_exit
      - id: accettazione
        lead: QualityLead
        steps:
          - [AcceptanceTraceability]
          - [TechnicalWriter]
          - [DecisionScribe]
        gate: notification
      - id: rilascio
        lead: DeliveryLead
        steps:
          - [InfrastructureProvisioning]
          - [ContainerOrchestration]
          - [SupplyChainSecurity]
          - [DynamicSecurityTesting]
          - [DeploymentOrchestrator]
          - [PlaywrightTest]
            when: "smoke_tests_requested"
          - [ObservabilitySRE]
          - [CloudCostFinOps]
          - [DecisionScribe]
        gate: approval                                   # prima della produzione
  # feature, fix, port, release, review, browser, business, studio, ingest-docs: stessa struttura (vedi 7.2-7.10 del documento principale)
```

`flow-profile.py <flusso>` restituisce questa struttura risolta (condizioni `when` valutate sulla configurazione del progetto). `phase-gate.py <fase>` verifica la condizione di `gate`.

---

## 11. Tabella dei revisori (`config/routing.yaml`)

```yaml
schema_version: 1
rules:
  - match: {any_code: true}
    reviewers: [BestPracticeIdiomatic, TestingRegression, SecuritySAST]
  - match: {content_patterns: ["for ", "while ", "recurs"]}
    reviewers: [InductionAlgorithmic]
  - match: {content_patterns: ["async ", "await ", "Thread", "Lock", "goroutine", "synchronized"]}
    reviewers: [ResourceConcurrency]
  - match: {globs: ["**/*.sql", "**/migrations/**", "**/models.py", "**/*.prisma"]}
    reviewers: [DatabaseOptimizer]
  - match: {globs: ["**/*.html", "**/*.jsx", "**/*.tsx", "**/*.vue", "**/*.css", "**/*.scss"]}
    reviewers: [AccessibilityUX, Localization]
    optional_reviewers: [PlaywrightTest]                 # solo se i test browser sono richiesti
  - match: {globs: ["**/package.json", "**/package-lock.json", "**/pyproject.toml", "**/uv.lock", "**/poetry.lock", "**/requirements*.txt", "**/pom.xml", "**/build.gradle*", "**/*.csproj", "**/Cargo.toml", "**/Cargo.lock", "**/go.mod", "**/go.sum"]}
    before: [DependencyManager]
    reviewers: [KnowledgeSecurity, IntegrationDependencies]
  - match: {content_patterns: ["requests.", "httpx.", "fetch(", "axios", "grpc"]}
    reviewers: [IntegrationDependencies]
  - match: {content_patterns: ["json.", "protobuf", "avro", "encode(", "decode(", "struct.pack"]}
    reviewers: [DataEncodingFormat]
  - match: {content_patterns: ["ctypes", "cffi", "wasm", "JNI", "import \"C\""]}
    reviewers: [LanguageInteroperability]
  - match: {globs: [".github/workflows/**", ".gitlab-ci.yml", "azure-pipelines.yml", "**/Dockerfile", "**/*.tf", "**/k8s/**", "**/helm/**"]}
    reviewers: [CICDRelease]
  - match: {tags: [pii, payments]}                       # tag assegnati in architettura ai componenti
    reviewers: [ComplianceRegulatory]
  - match: {tags: [hot_path], requirements_category: [prestazioni]}
    reviewers: [PerformanceProfiling]
  - match: {new_modules: true}
    reviewers: [ArchitectureDesignPattern]
  - match: {public_api_changed: true}
    reviewers: [DocAPIContract]
  - match: {deprecated_apis: true}
    reviewers: [LegacyModernization]
```

`route-reviewers.py --diff <file>` applica le regole, unisce e ordina per priorità (2 per sicurezza e correttezza, 3 per il resto). I pattern di contenuto si applicano solo alle righe aggiunte o modificate.

---

## 12. Calibrazione (`calibrazione/parametri.yaml`)

### 12.1 Struttura di un parametro

```yaml
<nome.parametro>:
  value: <valore corrente>
  initial: <valore iniziale>
  min: <minimo ammesso>
  max: <massimo ammesso>
  protected: <true | false>          # true = la ricalibrazione può solo renderlo più severo
  direction_strict: <higher | lower> # per i protetti: quale verso è "più severo"
  updated: <data>
  reason: <motivo dell'ultima modifica>
  evidence: [<ID o percorsi>]
```

File generale: `~/.claude/team-memory/calibrazione/parametri.yaml`. Il progetto può sovrascrivere singoli parametri in `.team-memory/calibrazione/parametri.yaml`. Ogni profilo (`cloud`, `local`, `hybrid`) ha una sezione propria; i valori non presenti in un profilo si ereditano da `cloud`.

### 12.2 Valori iniziali (profilo `cloud`)

| Parametro | Iniziale | Min | Max | Protetto |
|---|---|---|---|---|
| `qsi.weights.security` | 0.18 | 0.15 | 0.30 | sì (verso più alto) |
| `qsi.weights.algorithmic` | 0.15 | 0.05 | 0.25 | no |
| `qsi.weights.architecture` | 0.10 | 0.05 | 0.20 | no |
| `qsi.weights.concurrency` | 0.10 | 0.05 | 0.20 | no |
| `qsi.weights.testability` | 0.08 | 0.05 | 0.15 | no |
| `qsi.weights.interoperability` | 0.08 | 0.02 | 0.15 | no |
| `qsi.weights.database_performance` | 0.08 | 0.02 | 0.15 | no |
| `qsi.weights.compliance_accessibility` | 0.08 | 0.05 | 0.15 | no |
| `qsi.weights.idiomatic_integrations` | 0.05 | 0.02 | 0.10 | no |
| `qsi.weights.gitops_maintainability` | 0.05 | 0.02 | 0.10 | no |
| `qsi.weights.docs_localization` | 0.05 | 0.02 | 0.10 | no |
| `qsi.critical_security_cap` | 0.50 | 0.30 | 0.50 | sì (verso più basso) |
| `guardrails.small_n_threshold` | 50 | 10 | 200 | no |
| `guardrails.min_speedup_percent` | 5 | 2 | 20 | no |
| `guardrails.max_new_abstractions` | 2 | 1 | 4 | no |
| `gates.blocking_severity` | important | — | — | sì (`critical` e `important` bloccano sempre) |
| `scheduler.max_active` | 10 | 1 | 10 | sì (verso più basso: il tetto dell'utente) |
| `scheduler.max_developers` | 5 | 1 | 5 | no |
| `wave.max_tasks` | 5 | 2 | 8 | no |
| `wave.max_plan_to_code_ratio` | 1.0 | 0.5 | 2.0 | no |
| `fix_loop.max_rounds` | 5 | 3 | 7 | no |
| `fix_loop.escalate_from_round` | 4 | 2 | 5 | no |
| `budget.run_max_tokens` | 1000000 | 100000 | 5000000 | no (le modifiche richiedono sempre l'utente) |
| `models.thresholds.sonnet` | 0.30 | 0.15 | 0.50 | no |
| `models.thresholds.opus` | 0.65 | 0.45 | 0.85 | no |
| `models.weights.*` | vedi 15.3 | 0 | 0.5 | no (rinormalizzati a somma 1) |
| `requirements.ambiguous_lexicon` | lista iniziale (sotto) | — | — | no |
| `requirements.max_questions_per_turn` | 7 | 3 | 12 | no |
| `context.slice_max_tokens.default` | 12000 | 4000 | 40000 | no |
| `lessons.similarity_threshold` | 0.80 | 0.60 | 0.95 | no |
| `lessons.promotion_min_projects` | 2 | 2 | 5 | no |
| `lessons.min_confidence` | 0.60 | 0.40 | 0.90 | no |
| `knowledge.max_age_days` | 30 | 7 | 90 | no |
| `decision_journal.min_impact` | medium | — | — | no |
| `risk.escalation_score` | 12 | 6 | 20 | no |
| `playwright.flaky_repeats` | 3 | 2 | 10 | no |
| `playwright.flaky_pass_rate` | 0.99 | 0.90 | 1.00 | no |
| `claims.stale_after_minutes` | 45 | 10 | 240 | no |
| `progress.stale_after_minutes` | 30 | 10 | 240 | no |
| `browser.confirm_patterns` | lista iniziale (sotto) | — | — | sì (si possono solo aggiungere voci) |
| `calibration.min_observations` | 20 | 10 | 200 | no |
| `calibration.max_step_percent` | 10 | 2 | 25 | no |
| `calibration.ema_alpha` | 0.3 | 0.1 | 0.6 | no |
| `prototyping.max_files` | 15 | 5 | 40 | no |
| `technology.eol_warning_months` | 12 | 3 | 24 | no |
| `practice_brief.max_lines` | 80 | 30 | 200 | no |
| `porting.float_tolerance` | 1e-9 | 1e-12 | 1e-3 | no |
| `porting.inputs_per_module` | 200 | 50 | 2000 | no |
| `deploy.max_error_rate_increase` | 0.5 (punti %) | 0.1 | 2.0 | sì (verso più basso) |
| `deploy.max_latency_increase` | 0.20 | 0.05 | 0.50 | sì (verso più basso) |
| `finops.alert_increase_percent` | 10 | 2 | 50 | no |
| `studio.max_words_per_slide` | 40 | 20 | 80 | no |
| `studio.min_font_pt` | 14 | 10 | 24 | no |
| `charts.max_pie_slices` | 6 | 3 | 8 | no |
| `charts.max_series` | 5 | 2 | 10 | no |
| `flowcharts.max_steps` | 12 | 6 | 25 | no |
| `business.max_sizing_gap` | 0.50 | 0.20 | 1.00 | no |
| `business.horizon_months` | 36 | 12 | 60 | no |
| `business.sensitivity_delta` | 0.20 | 0.05 | 0.50 | no |
| `business.idea_weights.impact` | 0.6 | 0.3 | 0.8 | no (con `effort` somma 1) |
| `business.idea_weights.effort` | 0.4 | 0.2 | 0.7 | no |

Sezione `local` (sovrascritture): `scheduler.max_active: 3`, `scheduler.max_developers: 2`, `context.slice_max_tokens.default: 6000`, `wave.max_tasks: 3`, `fix_loop.max_rounds: 7`.

**Lessico iniziale delle parole ambigue** (`requirements.ambiguous_lexicon`): veloce, rapido, facile, semplice, intuitivo, user-friendly, adeguato, appropriato, efficiente, flessibile, robusto, moderno, sicuro (senza misura), scalabile (senza misura), ecc., e/o, TBD, da definire, possibilmente, se possibile, dovrebbe, potrebbe, circa, alcuni, molti, pochi, normalmente, di solito; inglese: fast, easy, simple, intuitive, user friendly, adequate, appropriate, efficient, flexible, robust, etc., and/or, TBD, should, could, some, many, few, usually.

**Pattern iniziali di conferma dell'operatore del browser** (`browser.confirm_patterns`): elimina, cancella, rimuovi, svuota, invia, pubblica, condividi, paga, acquista, ordina, conferma ordine, trasferisci, accetta, autorizza, disattiva, chiudi account, modifica password; inglese: delete, remove, empty, send, submit, publish, share, pay, buy, order, checkout, transfer, accept, authorize, deactivate, close account, change password.

### 12.3 Versioni della calibrazione

Ogni applicazione di `calibrate.py apply` scrive `calibrazione/versioni/CAL-nnnn.yaml` con: data, profilo, parametri cambiati (prima → dopo), osservazioni usate, esito del backtest, chi ha approvato (`auto` o `user`). `calibrate.py rollback CAL-nnnn` ripristina la versione precedente.

Esito del backtest (dentro la versione):

```yaml
backtest:
  cases: 143
  defects_caught_before: 31
  defects_caught_after: 32
  false_positives_before: 58
  false_positives_after: 47
  tokens_before: 1840000
  tokens_after: 1795000
  accepted: true                     # true solo se caught_after >= caught_before e (FP o costo) migliorano
```

---

## 13. Operatore del browser

### 13.1 Limiti di sessione (`BLIM`)

```yaml
type: browser_limits
session: BRUN-0012
sites_allowed: ["intranet.example.test", "portale-fornitori.example.test"]   # ["*"] solo se l'utente lo dice esplicitamente
forbidden:
  - "non cancellare nessun documento"
  - "non inviare messaggi"
forbidden_patterns: ["elimina", "cancella", "invia"]      # ricavati dalle frasi, confermati dall'utente
confirm_required: ["modifica dati anagrafici"]
project_context: false
always_on: true                      # protezioni sempre attive (non disattivabili)
agreed_at: 2026-10-17T22:01:00+02:00
```

### 13.2 Descrizione di un'azione (input di `limits-guard.py`)

```json
{
  "kind": "click",
  "url": "https://portale-fornitori.example.test/ordini/123",
  "element": {"role": "button", "name": "Elimina ordine"},
  "field": null,
  "value": null,
  "intent": "rimuovere l'ordine di prova"
}
```

`kind`: `navigate` | `click` | `type` | `select` | `upload` | `download` | `submit` | `key`.

Uscita (formato 7.1, con in più):

```json
{"decision": "deny", "matched": ["forbidden_patterns:elimina"], "reason": "Limite di sessione: non cancellare"}
```

`decision`: `allow` | `confirm` | `deny`. `deny` vince su tutto. `confirm` scatta per i pattern di conferma, per domini fuori da `sites_allowed`, per download e upload. L'inserimento da parte dell'agente in campi di tipo password, pagamento o codice di autenticazione è sempre `deny`: l'agente si ferma e chiede all'utente di farlo lui.

### 13.3 Modello di pagina (`BPAG`)

```yaml
type: browser_page
site: portale-fornitori.example.test
url_pattern: "/ordini/{id}"
version: 2
areas: [intestazione, dettaglio-ordine, azioni]
forms:
  - name: "Filtro ordini"
    fields:
      - {label: "Dal", role: textbox, kind: date}
      - {label: "Al", role: textbox, kind: date}
actions:
  - {role: button, name: "Esporta CSV", effect: download}
  - {role: button, name: "Elimina ordine", effect: destructive}
states: {empty: "Nessun ordine trovato", error: "Si è verificato un errore"}
```

### 13.4 Procedura (`BPRC`)

```yaml
type: browser_procedure
name: esporta-ordini-mese
learned_by: demonstration            # demonstration | codegen
parameters: [mese, anno]
site: portale-fornitori.example.test
steps:
  - n: 1
    intent: "aprire l'elenco ordini"
    action: {kind: navigate, url: "https://portale-fornitori.example.test/ordini"}
    expect: {url_contains: "/ordini", text_visible: "Ordini"}
  - n: 2
    intent: "impostare l'intervallo del mese"
    action: {kind: type, element: {role: textbox, name: "Dal"}, value: "01/{mese}/{anno}"}
    expect: {field_value: "01/{mese}/{anno}"}
  - n: 3
    intent: "esportare"
    action: {kind: click, element: {role: button, name: "Esporta CSV"}}
    expect: {download_started: true}
    confirm: false
playwright_script: null              # percorso dello script se learned_by: codegen
```

`procedure.py validate` richiede `intent` ed `expect` in ogni passo, parametri dichiarati e usati, `confirm: true` sui passi con effetto distruttivo o verso terzi.

### 13.5 Esecuzione (`BRUN`) e registro delle azioni

Il registro (`browser/esecuzioni/BRUN-0012.log.md`) ha una riga per azione:

```
2026-10-17T22:03:10+02:00 | step 2 | type | textbox "Dal" | guard=allow | expect=ok | screenshot=BRUN-0012-02.png
2026-10-17T22:03:14+02:00 | step 3 | click | button "Esporta CSV" | guard=allow | expect=ok
```

---

## 14. Evoluzione dei formati

- Ogni file dichiara `schema_version`. Un cambio di formato incompatibile incrementa la versione e porta con sé uno script `migrate-vN-to-vN+1.py` in `team-protocol`.
- Gli script leggono le versioni precedenti finché esiste una migrazione e rifiutano versioni sconosciute con `error` e codice `SCHEMA_VERSION_UNSUPPORTED`.
- Campi aggiuntivi non previsti sono ammessi e ignorati (compatibilità in avanti); i campi obbligatori non si rimuovono mai senza una nuova versione.

---

## 15. Selezione dei modelli per agente e per compito [decisione dell'utente]

Un agente **non ha un modello fisso**. Ha una **gamma** di modelli ammessi e, per ogni compito, il modello viene scelto in base alla complessità della richiesta e al tipo di lavoro. La colonna "Modello" del catalogo (sezione 4 del documento principale) indica il **predefinito**, cioè quello usato quando i segnali sono neutri.

### 15.1 Gamma per agente (`config/models.yaml`)

```yaml
schema_version: 1
defaults:                            # se un agente non è elencato
  min: haiku
  default: sonnet
  max: opus
agents:
  EngineeringManager:     {min: sonnet, default: opus,   max: opus}
  ProductLead:            {min: haiku,  default: sonnet, max: opus}
  ArchitectureLead:       {min: sonnet, default: opus,   max: opus}
  DevelopmentLead:        {min: haiku,  default: sonnet, max: opus}
  RequirementsElicitation:{min: sonnet, default: opus,   max: opus}
  RequirementsQuality:    {min: sonnet, default: opus,   max: opus}
  ArchitectureModeling:   {min: sonnet, default: opus,   max: opus}
  WavePlanner:            {min: sonnet, default: opus,   max: opus}
  BackendEngineer:        {min: haiku,  default: sonnet, max: opus}
  FrontendEngineer:       {min: haiku,  default: sonnet, max: opus}
  SecurityEngineer:       {min: sonnet, default: opus,   max: opus}
  CodePorting:            {min: sonnet, default: opus,   max: opus}
  DocumentIngestion:      {min: haiku,  default: haiku,  max: sonnet}
  DocumentSynthesis:      {min: haiku,  default: sonnet, max: opus}
  DependencyManager:      {min: haiku,  default: haiku,  max: sonnet}
  ProjectReporter:        {min: haiku,  default: haiku,  max: sonnet}
  SecuritySAST:           {min: sonnet, default: sonnet, max: opus}   # la sicurezza non scende sotto sonnet
  BrowserOperator:        {min: sonnet, default: sonnet, max: opus}
  BrowserContext:         {min: haiku,  default: haiku,  max: sonnet}
  APIEngineer:            {min: haiku,  default: sonnet, max: opus}
  IaCArchitect:           {min: sonnet, default: opus,   max: opus}
  FeatureResearch:        {min: sonnet, default: opus,   max: opus}
  OversightMonitor:       {min: sonnet, default: sonnet, max: opus}   # supervisione: mai sotto sonnet
  # … una riga per ognuno dei 99 agenti; il predefinito coincide con la colonna "Modello" del catalogo
task_types:                          # spostamento del predefinito per tipo di compito (in livelli: -1, 0, +1)
  mechanical_edit: -1                # modifica meccanica, es. stessa correzione su più file
  implement_from_plan: -1            # il piano contiene firme, test e valori esatti
  implement_with_design: 0           # il piano lascia scelte di progettazione
  integration: 0
  debug: 0
  review: 0
  review_small_diff: -1              # diff piccolo e a basso rischio
  re_review: -1                      # verifica di correzioni già individuate
  design: +1                         # architettura, dominio, piano delle wave
  final_review: +1                   # revisione finale di un ramo o di una wave grande
  summarize: -1                      # riepiloghi, messaggi, report
  classify: -1                       # instradamento, smistamento, triage
```

Regole fisse (non calibrabili):
- il modello scelto resta **sempre dentro la gamma** `min`–`max` dell'agente;
- gli agenti di sicurezza (`SecuritySAST`, `SecurityEngineer`, `ThreatModeling`, `KnowledgeSecurity`, `SupplyChainSecurity`, `DynamicSecurityTesting`) non scendono mai sotto `sonnet`;
- le revisioni finali e i compiti `design` non scendono mai sotto `sonnet`.

### 15.2 Tipi di compito

Ogni assegnazione (sezione 6.2) dichiara un `task_type` tra quelli di `models.yaml`. `validate-assignment.py` rifiuta un tipo non ammesso per quell'agente (es. `design` per `DependencyManager`).

### 15.3 Punteggio di complessità

`model-select.py` calcola un punteggio da 0 a 1 come somma pesata di segnali, tutti ricavati da file e registri (nessuna stima del modello):

| Segnale | Come si misura | Peso iniziale |
|---|---|---|
| `files` | numero di file da creare o modificare (0 → 0; ≥ 8 → 1) | 0.15 |
| `cross_module` | il task tocca più moduli o confini definiti in architettura (0 o 1) | 0.15 |
| `open_design` | il piano lascia scelte di progettazione: mancano firme o test esatti (0 o 1) | 0.20 |
| `risk_tags` | il componente ha tag `pii`, `payments`, `security`, `hot_path` (0 → 0; ≥ 2 → 1) | 0.15 |
| `context_size` | dimensione della fetta di contesto necessaria rispetto al tetto (0-1) | 0.10 |
| `history` | giri di correzione falliti su questo task o fallimenti dello stesso agente su task simili (0 → 0; ≥ 3 → 1) | 0.15 |
| `novelty` | tecnologia senza lezioni né voci di conoscenza nel progetto (0 o 1) | 0.10 |

Mappatura del punteggio sul livello (soglie in `parametri.yaml`):
- punteggio < `models.thresholds.sonnet` (0.30) → `haiku`
- punteggio < `models.thresholds.opus` (0.65) → `sonnet`
- altrimenti → `opus`

Poi si applicano, in ordine:
1. lo spostamento del `task_type` (−1, 0, +1 livello);
2. il **giro di correzione**: dal giro `fix_loop.escalate_from_round` (default 4) si sale di un livello rispetto al modello del giro precedente;
3. un eventuale `complexity_hint` motivato del responsabile (+1 o −1, registrato come decisione);
4. il **budget**: se `ModelBudgetMeta` segnala budget stretto si scende di un livello, ma mai sotto `min` né per i compiti protetti di 15.1;
5. il **limite della gamma** `min`–`max` dell'agente.

Il principio da superpowers `subagent-driven-development` vale anche qui: il numero di turni conta più del prezzo per token. Un modello economico che impiega il triplo dei turni costa di più. Per questo `implement_from_plan` scende di un livello solo quando il piano contiene davvero firme, test e valori esatti (`open_design` = 0).

### 15.4 Profili locale e ibrido

La scelta avviene sempre sugli alias. Poi:
- **`local`**: gli alias vengono mappati sui modelli di `project.yaml → local_models`. Se un alias punta allo stesso modello locale di un altro, la differenza tra livelli si traduce in più contesto, più giri di revisione e controlli deterministici obbligatori (5.5 del documento principale), non in un modello diverso;
- **`hybrid`**: i livelli in `hybrid.cloud_tiers` (default `opus`) vanno in cloud, gli altri in locale.

### 15.5 Registrazione della scelta (`MSEL`)

Ogni scelta viene salvata in `stato/modelli/MSEL-nnnn.json` e citata nel registro della wave e nel contratto di stato dell'agente:

```json
{
  "id": "MSEL-0120",
  "agent": "BackendEngineer",
  "task": "W03-T02",
  "task_type": "implement_from_plan",
  "signals": {"files": 0.25, "cross_module": 0, "open_design": 0, "risk_tags": 0, "context_size": 0.3, "history": 0, "novelty": 0},
  "score": 0.07,
  "base_tier": "haiku",
  "adjustments": ["task_type:-1 (già al minimo)", "range:min=haiku"],
  "final": "haiku",
  "profile": "cloud",
  "resolved_model": "haiku"
}
```

`TeamEvaluatorAgent` usa queste voci insieme agli esiti (successo al primo giro, giri di correzione, costo) per calibrare pesi e soglie di 15.3 con il ciclo della sezione 13.6 del documento principale. Esempio: se i task con punteggio tra 0.25 e 0.30 assegnati a `haiku` falliscono spesso al primo giro, la soglia `models.thresholds.sonnet` scende.

---

## 16. Posta (`MailArchiveAnalyst`)

I file vivono in `.team-memory/mail/<archivio>/` (o in `~/.claude/team-memory/mail/<archivio>/` se l'archivio non riguarda un progetto). L'archivio originale non viene mai modificato.

### 16.1 Messaggio normalizzato (`messaggi.jsonl`, una riga per messaggio)

```json
{
  "id": "MSG-0042",
  "source_file": "posta/2026-09/offerta-fornitore.msg",
  "source_format": "msg",
  "sha256": "5e7a…",
  "message_id": "<abc123@example.test>",
  "in_reply_to": "<abc100@example.test>",
  "references": ["<abc090@example.test>", "<abc100@example.test>"],
  "conversation_index": null,
  "date": "2026-09-14T10:22:00+02:00",
  "from": {"name": "Anna R.", "address": "anna@example.test"},
  "to": [{"name": "Luca B.", "address": "luca@example.test"}],
  "cc": [],
  "subject": "R: Offerta servizi di hosting",
  "subject_normalized": "offerta servizi di hosting",
  "body_new": "Confermo il prezzo di 1.200 € al mese a partire da ottobre.",
  "body_quoted_removed": true,
  "signature_removed": true,
  "attachments": [{"name": "offerta-v2.pdf", "size": 182344, "sha256": "77c1…"}],
  "language": "it",
  "parse_warnings": []
}
```

`parse_warnings` riporta problemi come codifica non dichiarata, allegato illeggibile, data mancante. Un messaggio con lo stesso `sha256` o lo stesso `message_id` di uno già letto non viene duplicato.

### 16.2 Thread (`thread/T-0007.json`)

```json
{
  "id": "T-0007",
  "subject": "offerta servizi di hosting",
  "messages": ["MSG-0031", "MSG-0035", "MSG-0042"],
  "participants": ["anna@example.test", "luca@example.test"],
  "first": "2026-09-02T09:10:00+02:00",
  "last": "2026-09-14T10:22:00+02:00",
  "threading_method": "headers",
  "confidence": 1.0
}
```

`threading_method`: `headers` (Message-ID e riferimenti, affidabile) | `conversation_index` (Outlook) | `subject_heuristic` (oggetto, partecipanti e date; `confidence` < 1, segnalato nel riassunto).

### 16.3 Punto estratto (`punti.jsonl`)

```json
{
  "id": "PT-0019",
  "thread": "T-0007",
  "kind": "decision",
  "status": "closed",
  "text": "Prezzo dell'hosting concordato a 1.200 € al mese da ottobre",
  "owner": "anna@example.test",
  "due": null,
  "opened_by": "MSG-0031",
  "closed_by": "MSG-0042",
  "evidence": ["MSG-0031", "MSG-0042"]
}
```

`kind`: `key_point` | `decision` | `request` | `question` | `commitment` | `deadline` | `risk`. `status`: `key` (punto chiave informativo) | `open` | `closed`. Un punto `closed` deve avere `closed_by`; un punto `open` con `due` passata viene segnalato come scaduto.

### 16.4 Riassunto (`riepilogo.md`)

Struttura fissa, controllata da `mail-summary-check.py`:
1. **Panoramica**: periodo, numero di messaggi e thread, partecipanti principali, temi.
2. **Punti aperti di tutto l'archivio**, ordinati per scadenza, con responsabile.
3. **Per ogni thread**: titolo, periodo, partecipanti, metodo di ricostruzione; *Punti chiave*; *Punti aperti*; *Punti chiusi*; *Azioni* (chi, cosa, entro quando); *Allegati citati*. Ogni punto riporta le citazioni ai messaggi, es. `[MSG-0042 · 14/09/2026 · Anna R.]`.
4. **Avvisi**: thread ricostruiti per euristica, messaggi illeggibili, formati non letti (`not_run`).
