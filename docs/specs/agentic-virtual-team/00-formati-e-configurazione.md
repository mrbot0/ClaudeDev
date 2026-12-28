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

Ogni voce ha un ID univoco nel proprio ambito. Il numero è progressivo, ad almeno 4 cifre ASCII, assegnato da `memory.py next-id <tipo>` (mai a mano, per evitare collisioni tra agenti in parallelo: il comando usa un lock).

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
| `RS` | ricerca esterna: domanda, fonti, risposta (3.13) | progetto | `RS-0004` |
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

I contatori stanno in `stato/ids.json` (progetto) e in `config/ids.json` della memoria generale (`GLES`, `KNW`, `BPR`). Requisiti, ADR e rilievi portano il contatore oltre l'ID più alto già presente nei file, anche se scritto a mano. Un prefisso non previsto dà `PREFIX_UNKNOWN`.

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
│   │   ├── indice-codice.json         # file e simboli del codice (repo-index.py)
│   │   ├── pacchetti/                 # CTX-nnnn.md + indice; bozza-v<N>.md (sezione 3.7)
│   │   ├── ricerche/                  # RS-nnnn.json (sezione 3.13)
│   │   └── intake/                    # progetto.json (tipo), registro.jsonl (domande e risposte)
│   ├── stato/
│   │   ├── scheduler.json             # coda e agenti attivi (sezione 8)
│   │   ├── flusso.json                # flusso in corso e fatti di runtime (sezione 10)
│   │   ├── ids.json                   # contatori degli ID (sezione 1.2)
│   │   ├── budget.json                # consumo di token per compito
│   │   ├── supervisione/halt.json     # fermo del flusso: se esiste non parte nessun agente
│   │   ├── supervisione/              # anche gli audit per fase e per wave e fermi.jsonl (storia dei fermi)
│   │   ├── approvazioni/              # APR-nnnn.md
│   │   ├── in-lavorazione.json        # chi lavora su cosa (sezione 6.4)
│   │   ├── modelli/                   # MSEL-nnnn.json (sezione 15.5)
│   │   ├── locks/                     # prenotazioni dei file (sezione 6.3)
│   │   ├── rilascio/<esito>/          # <impronta>[-<piattaforma>].json: esiti per artefatto (sbom, sbom-scan, signature, smoke, rollback)
│   │   ├── rilasci.jsonl              # registro dei rilasci (solo release-record.py)
│   │   ├── terraform/                 # piani salvati: non versionati
│   │   ├── porting/                   # <modulo>.json: risultati di diff-harness.py
│   │   ├── incidenti/, supporto/      # appunti di lavoro su incidenti e segnalazioni
│   │   └── wave/                      # registri, report, pacchetti di revisione, esiti degli strumenti (sezione 5)
│   ├── bacheca/                       # BRD-nnnn.md (solo aggiunta)
│   ├── rilievi/                       # FND-nnnn.md
│   ├── lezioni/                       # LES-nnnn.md
│   ├── rischi/                        # RSK-nnnn.md
│   ├── conoscenza/                    # copia di lavoro delle voci KNW e BPR usate
│   ├── calibrazione/                  # sovrascritture di progetto (sezione 12)
│   ├── browser/                       # memoria dell'operatore per questo progetto
│   └── mail/                          # archivi di posta analizzati (sezione 16): non versionati, ogni archivio ha un .gitignore con `*`
├── docs/
│   ├── waves/                         # 00-indice.md, wave-NN-<nome>.md
│   ├── runbook/, postmortem/          # IncidentResponse
│   ├── supporto/                      # SupportTriage
│   ├── utente/                        # TechnicalWriter
│   ├── misura/                        # piano-eventi.yaml, piano-di-misura.md (ProductAnalytics)
│   └── riepilogo-progetto.md          # mantenuto da DecisionScribe
├── bi/                                # metriche.yaml, prove.yaml (BIReporting)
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

Il percorso della memoria generale si può sostituire con la variabile `AVT_GENERAL_MEMORY` (sezione 7.3).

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
- **Validazione**: `memory.py validate <file>` controlla campi, tipi, valori ammessi, esistenza degli ID in `supersedes`. `created` deve avere il fuso orario. Una voce non valida non viene scritta.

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

`rule_file` è relativo alla cartella che contiene il catalogo (`.team-memory/conoscenza/` oppure la memoria generale) e deve restare dentro `buone-pratiche/`: file regolare, nessun collegamento. A parità di ID la voce del progetto vince su quella generale.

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

Una fonte nuova con lo stesso `original_path` e contenuto diverso sostituisce la precedente: la nuova riceve `supersedes`, la vecchia passa a `superseded` con `superseded_by`. Un documento contenuto in un archivio ha `format: zip-member`.

Ancore nel corpo, usate dalle citazioni:

```markdown
<a id="p12"></a>
## Pagina 12
...
<a id="Costi!B7"></a>
| Voce | Importo |
```

| Ancora | Documento | Titolo |
|---|---|---|
| `p<N>` | pagina di un PDF | `## Pagina N` |
| `<Foglio>!<Cella>` | cella non vuota di un foglio di calcolo o CSV, prima della riga della tabella | `## Foglio <nome>` |
| `slide<N>` | diapositiva | `## Slide N` |
| `par<N>` | paragrafo di DOCX, Markdown, testo, HTML, email | nessuno |

L'ancora sta da sola sulla riga. Il testo di un'ancora va dalla riga seguente all'ancora successiva; ancore consecutive condividono lo stesso testo; se un'ancora è ripetuta vale la prima. Il testo sospetto è preceduto dalla riga `> [!avviso] testo sospetto segnalato da injection-scan`.

Formato delle citazioni, ovunque si citi una fonte: `[S:SRC-nnnn <ancora>]`, es. `[S:SRC-0007 p.12]`, `[S:SRC-0003 Costi!B7]`, `[S:SRC-0009 slide 4]`.
- `p.12` e `p 12` valgono `p12`, `slide 4` vale `slide4`, `par 3` vale `par3`; le altre ancore si scrivono identiche.
- Più citazioni nella stessa parentesi si separano con `;`: `[S:SRC-0007 p.12; SRC-0003 Costi!B7]`.
- Una citazione malformata è un errore segnalato, mai ignorata.

`contesto/manifest.json`:

```json
{
  "schema_version": 1,
  "sources": [
    {
      "id": "SRC-0007",
      "original_name": "Capitolato tecnico v3.pdf",
      "original_path": "input/capitolato-v3.pdf",
      "sha256": "9b1c…",
      "format": "pdf",
      "read_at": "2026-10-17T18:05:11+02:00",
      "status": "active",
      "completeness": {"pages_total": 42, "pages_extracted": 42, "empty_ratio": null}
    }
  ]
}
```

Nel manifest `empty_ratio` resta `null`: il valore calcolato è solo nell'uscita di `completeness.py`.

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

**Bozza** (`contesto/pacchetti/bozza-v<N>.md`): la scrive `ContextKnowledge`; `N` è la versione più alta esistente più 1.

```markdown
---
delta_summary: "Aggiunta decisione database (DEC-0042)"
affected_agents: [BackendEngineer, DataEngineer]
---

## Sintesi del progetto
## Vincoli
## Glossario
## Domande aperte
## Contraddizioni
```

`pack-build.py build --version <N>` completa la bozza e scrive il `CTX`:
- `Decisioni approvate`: le `DEC` e `RUL` attive, una riga ciascuna;
- `Contratti`: i file di `progetto/contratti/`, ognuno in un blocco di codice (oltre 1 MB solo elencati);
- `Indice del codice`: file e simboli per cartella di primo livello;
- frontmatter: `author: ContextKnowledge`, `status: active`, `version`, `previous` (`null` per il primo) e `built_from`, con le fonti citate nella bozza.

Il pacchetto corrente è quello con `version` più alta.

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

- `id`, `type`, `created` e `schema_version` li assegna lo script; `status` parte da `open`.
- `line: null` è ammesso solo se `category` termina con `-design` (rilievi sul progetto, non su una riga).
- `resolution` è obbligatoria per `parked` e `rejected`: `<decisione> — <motivo>`, su una riga, al massimo 1000 caratteri.
- `duplicate_of` punta sempre al primo rilievo del gruppo, mai a un altro duplicato.
- **Rilievo bloccante**: `status: open`, `duplicate_of` nullo, `severity` `critical` o `important`.

### 3.10 Approvazione o notifica (`APR`)

```yaml
type: approval
kind: approval                       # approval | action | notification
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
  - id: reject                       # obbligatoria in ogni approvazione
    label: "Respingi"
    consequences: "La fase resta aperta e l'architettura si rivede"
recommendation: B
answer: B                            # null finché l'utente non risponde
answered_at: 2026-10-17T20:02:00+02:00
notes: null
```

Servono almeno 2 opzioni con `id` univoco, `label` e `consequences`; `recommendation` è uno degli `id`. Un messaggio di approvazione contiene sempre l'opzione di rifiuto con `id: reject`.

`action` è il sì a una sola azione chiesta da un agente (scansione completa, aggiornamento major): ha le stesse regole di `approval`, ma il gate di fase non la conta. La accettano solo i controlli che confrontano la domanda con l'azione esatta: `zap-run.py`, `deps-update.py`, `approval.py check`, `flow-halt.py clear`, `threat-coverage.py`, `terraform-run.py plan`, `drift.py`, `config-check.py check`, `release-record.py start`, `rollback-plan-check.py` e l'audit di supervisione. Una `approval` chiude soltanto la sua fase: budget, rischi accettati, ripresa di un flusso fermo e scansioni vogliono una `action`. `adr.py activate` vuole una `approval`.

**Rilascio in produzione.** Vale un'`action`, oppure l'`approval` della fase `rilascio`, con la riga `deploy production: <versione> [<ambiente>] sha256:<impronta>` da sola nella domanda. La riga la prepara `release-checklist.py` (`approval_line`) e non si compone a mano. L'ambiente compare solo se le produzioni sono più d'una. L'impronta è lo sha256 dell'artefatto; con più artefatti è lo sha256 delle loro impronte distinte, ordinate e unite da un a capo. Il sì vale per un solo avvio: `release-record.py start` lo segna nel campo `used` dell'`APR`.

### 3.11 Rischio (`RSK`)

```yaml
type: risk
category: vendor                     # technology | vendor | schedule | security | data | people | cost
description: "L'API del fornitore pagamenti non ha ambiente sandbox stabile"
probability: 3                       # 1-5
impact: 4                            # 1-5
score: 12                            # calcolato da risk.py (probabilità × impatto; soglia `risk.escalation_score`)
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
supersedes: []                       # ADR che questa sostituisce
superseded_by: null                  # ADR che l'ha sostituita
user_approved: APR-0011              # la scrive `adr.py activate`; assente finché è proposed
---

# ADR-0003 — Titolo

## Contesto
## Decisione
## Alternative considerate
## Conseguenze
```

`adr.py new` crea l'ADR in stato `proposed`. `adr.py activate ADR-n --approval APR-m` lo rende `active`, solo con un'approvazione dell'utente già data. Un ADR non più `proposed` non si modifica: si sostituisce con `adr.py supersede <vecchio> --by <nuovo>`. Il nuovo deve essere ancora `proposed` e riceve `supersedes: [<vecchio>]`; il vecchio passa a `superseded` con `superseded_by: <nuovo>`.

### 3.13 Ricerca (`RS`)

File `contesto/ricerche/RS-nnnn.json`, scritto solo da `research-log.py`:

```json
{
  "id": "RS-0004",
  "question": "Il fornitore pagamenti ha un ambiente sandbox stabile?",
  "reason": "Serve per scegliere come testare i pagamenti",
  "decision_ref": "DEC-0051",
  "opened": "2026-10-17T18:30:00+02:00",
  "status": "open",
  "sources": [],
  "answer": null,
  "closed": null
}
```

- `status`: `open` | `closed`.
- `decision_ref` ha la forma di un ID; la decisione può non esistere ancora.
- La chiusura richiede almeno una fonte `http` o `https` e una risposta. Una ricerca chiusa non si riapre.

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
- **Interfaccia:** API            <!-- facoltativo: API | UI | nessuna -->
- **Fonti:** [S:SRC-0007 p.12]
- **Stato:** approvato           <!-- bozza | da chiarire | approvato | rimosso -->
```

Requisito non funzionale:

```markdown
### NFR-0004 — Tempo di risposta dell'elenco ordini
- **Categoria:** prestazioni     <!-- prestazioni | sicurezza | disponibilità | usabilità | accessibilità | privacy | manutenibilità | portabilità | conformità -->
- **Misura:** 95° percentile del tempo di risposta ≤ 300 ms con 50 utenti contemporanei
- **Come si verifica:** test di carico k6 in staging
- **Stato:** approvato
```

`req-doc.py validate` richiede: tutte le sezioni presenti, ID univoci e nel formato, ogni `REQ` con almeno un criterio di accettazione, ogni `NFR` con `Misura` contenente un numero e un'unità, e `Come si verifica`.

Regole di scrittura:
- **ID**: `REQ-nnnn` e `NFR-nnnn` con esattamente 4 cifre ASCII, nel titolo di livello 3 `### <ID> — <titolo>`; i `REQ` stanno in `Requisiti funzionali`, gli `NFR` in `Requisiti non funzionali`.
- **Campi**: `- **Etichetta:** valore`; i commenti HTML si ignorano.
- **`Interfaccia`** (facoltativo per il formato; chi raccoglie i requisiti lo compila sempre, perché con `UI` serve un flusso): con `API`, almeno un'operazione dei contratti deve citare il requisito.
- **Termini di dominio**: si scrivono in corsivo (`*ordine*` o `_ordine_`) e devono comparire nel `Glossario`, come `- **Termine:** definizione` o in una tabella a 2 colonne.
- **Rimozione**: un requisito rimosso resta nel documento con `Stato: rimosso`, seguito se serve dal motivo; il suo ID resta definito.

### 4.3 ID dei requisiti nel codice e nei test

- Test: l'ID compare nel nome o in un'annotazione, es. `test_REQ_0012_export_empty_range` oppure `test('REQ-0012 export with empty range', …)`.
- Codice (facoltativo): commento `# REQ-0012` solo nel punto di ingresso della funzione.
- `trace-tests.py` riconosce le forme `REQ-0012` e `REQ_0012`.

---

## 5. Wave

**ID dei compiti.** Un compito di una wave è `Wnn-Tnn` (task del piano) o `Wnn-<nome>` in kebab-case minuscolo (es. `W03-review`, `W03-post-code`), con almeno 2 cifre ASCII. Fuori dalle wave il compito è l'ID della fase (es. `requisiti`). Un'altra forma dà `TASK_ID_INVALID`.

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
port_modules: [ordini]               # solo flusso port: moduli portati, [] se nessuno; 01 §3.10
status: planned                      # planned | in_progress | gate | done | blocked
---

## Obiettivo
Gestione degli ordini: creazione, elenco, esportazione.

## Riceve dalle wave precedenti
- `db.session.get_session() -> Session` (W01-T03) [contratto: sessione-db-v1]
- `auth.deps.require_role(role: str)` (W02-T01) [contratto: auth-v1]

## Vincoli globali
(copiati da 00-indice.md)

## Focus di revisione
- Intervallo di date invertito nell'esportazione
- Ordini con importo zero

### W03-T02: Esportazione CSV
- **Agente:** BackendEngineer · **Complessità stimata:** 0.35 (sezione 15.3) · **Modello proposto:** sonnet
- **File:** crea `src/ordini/export.py`; modifica `src/ordini/router.py`; test `tests/ordini/test_export.py`
- **Interfacce:**
  - Usa: `get_session()` (W01-T03) [contratto: sessione-db-v1], `require_role("admin")` (W02-T01) [contratto: auth-v1]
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

Ogni task ha il titolo `### Wnn-Tnn: Titolo` (valgono anche `—`, `–` e `-` come separatore) e i campi `Agente`, `File`, `Interfacce`, `Requisiti`.

**Citazione dei contratti**: `[contratto: <nome>-vN]`, nome in kebab-case, rimanda a `progetto/contratti/<nome>-vN.<est>`. È obbligatoria in ogni voce di `Riceve dalle wave precedenti` e in ogni voce `Usa` prodotta da un task di un'altra wave. Se esiste una versione più alta del contratto citato, `contracts-check.py` la segnala.

Il modello indicato nel file di wave è solo una **proposta**: quello effettivo lo sceglie `model-select.py` al momento dell'avvio (sezione 15), perché può cambiare con lo stato del lavoro (es. giri di correzione falliti).

### 5.3 Registro della wave (`stato/wave/W03.ledger.md`)

Una riga per evento, solo aggiunta, scritta da `progress.py` e `ledger.py`:

```
2026-10-17T21:00:02+02:00 | W03-T02 | start | BackendEngineer | sonnet | MSEL-0120 | base=4f2a9c1 | files=src/ordini/export.py,src/ordini/router.py
2026-10-17T21:06:40+02:00 | W03-T02 | step-done | 1 | test scritto
2026-10-17T21:19:12+02:00 | W03-T02 | finish | DONE | commits=4f2a9c1..8d01b2e | tests=5/5
2026-10-17T21:25:30+02:00 | W03-T02 | review | spec=ok | quality=changes | FND-0310,FND-0311
2026-10-17T21:40:03+02:00 | W03-T02 | fix-round | 1/5 | addressed=2 | open=0
2026-10-17T21:41:00+02:00 | W03-T02 | complete | review-clean
```

Eventi ammessi: `start`, `step-done`, `finish`, `review`, `fix-round`, `escalate`, `parked`, `ruling`, `complete`, `blocked`. Dopo un'interruzione, un task con `complete` non viene mai rieseguito.

Campi, separati da ` | `, dopo data, compito ed evento:

| Evento | Campi |
|---|---|
| `start` | agente, modello, `MSEL` o `-`, `base=<commit o ->`, `files=<a,b>` |
| `step-done` | numero del passo, nota |
| `finish` | stato di 6.1, poi facoltativi `commits=<a>` o `commits=<a>..<b>` e `tests=<superati>/<totali>` |

I commit sono da 7 a 40 cifre esadecimali minuscole. Un campo è una sola riga (anche per i separatori Unicode come U+2028) e non contiene ` | `. `scheduler.py start` scrive `# <ISO> | plan | W01-T01,W01-T02` al primo avvio di un lavoro della wave e ogni volta che l'elenco dei task nel file di wave è cambiato; l'audit usa quell'elenco. Non si scrive in `fix` e `review`. Le righe vuote o che iniziano con `#` si ignorano; una riga illeggibile dà `LEDGER_CORRUPT`.

### 5.4 Report del task (`stato/wave/W03-T02.report.md`)

Sezioni obbligatorie, controllate da `report-check.py`:

1. `Stato` — `DONE`, `DONE_WITH_CONCERNS`, `NEEDS_CONTEXT` o `BLOCKED`
2. `File toccati`
3. `Test` — comando, risultato
4. `Scostamenti dal piano` — con motivo (vuoto = nessuno; `plan-drift.py` deve concordare)
5. `Decisioni` — ID DEC/RUL registrati
6. `Dubbi`

Le sezioni sono titoli `##`, in quest'ordine. `Stato` contiene un solo stato. I file toccati ma non previsti vanno nominati in `Scostamenti dal piano`.

### 5.5 Pacchetto di revisione (`stato/wave/W03-T02-8d01b2e.package.md`)

Lo crea `review-package.py`; il nome è `<compito>-<primi 7 caratteri di head>.package.md`:

````markdown
# Pacchetto di revisione W03-T02
- base: <sha>
- head: <sha>

## Commit
(elenco dei commit)

## Statistiche
(file e righe cambiate)

## Diff
```diff
(diff con 10 righe di contesto)
```
````

`base` deve essere un antenato di `head`. Chi legge un diff (`route-reviewers.py`, `guardrail-check.py`, adattatori) accetta sia il pacchetto sia un diff unificato semplice.

### 5.6 Esiti degli strumenti di wave (`stato/wave/<Wnn>.tools/<strumento>.json`)

Un file per ogni strumento di livello 3, nel formato 7.1 con in più `level: 3`, `wave` e `run_at` (inizio dell'esecuzione). Prima di partire ogni strumento riceve un esito `not_run` con `RUN_INCOMPLETE`: un'interruzione non lascia mai un esito vecchio valido. Il gate della wave rifiuta gli esiti senza `run_at` o precedenti all'ultimo `complete` dei task della wave (`Wnn-Tnn`); quelli di `Wnn-review` e `Wnn-post-code` non contano.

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

Per uno specialista (file 09, parte A) serve anche `reason`: il requisito, l'ADR o il componente che lo richiede.

In un piano di fase `task` è l'ID della fase per tutte le assegnazioni e `step` (intero da 1) ne dà l'ordine: numeri uguali partono insieme.

Il piano **non** fissa il modello: indica il tipo di compito e lascia la scelta a `model-select.py` (sezione 15). Validato da `validate-assignment.py` (agente esistente e del gruppo giusto o del pool, nessun ciclo, `task_type` ammesso per quell'agente, file disgiunti per i task senza dipendenze reciproche). Un'assegnazione può avere un elenco `files` esplicito; altrimenti i file si leggono dal file di wave.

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
- `details[].code` è un codice stabile in maiuscolo, documentato nel catalogo 7.4 o nel file di specifica del gruppo.
- `details[].severity` vale `error`, `warning` o `info`; i soli avvisi non trasformano un `pass` in `fail`.
- Uno script può aggiungere altre chiavi di primo livello, descritte nella sua skill.
- Argomenti errati danno `error` con `ARGS_INVALID`; un'eccezione imprevista dà `error` con `INTERNAL_ERROR`.
- Gli script non chiedono input interattivi e non modificano file, salvo quelli con un comando esplicito di scrittura (`add`, `apply`, `claim`, `save`…).

### 7.2 Adattatori di strumenti esterni

Un adattatore esegue lo strumento (es. Semgrep, actionlint), ne legge l'output nativo e lo converte nel formato 7.1. Se lo strumento non è installato restituisce `not_run`. Il nome dell'adattatore indica lo strumento (`semgrep-adapter.py`) o la funzione (`openapi-lint.py`).

Tempo scaduto, uscita illeggibile, interruzione da segnale o codice di uscita non previsto danno `error`, mai `pass`. Semgrep usa solo regole locali, mai un registro in rete. Un insieme di file vuoto dà `not_run` con `NO_FILES`; se il diff contiene solo file binari o eliminati, l'esito è `pass` con lo stesso avviso.

### 7.3 Ambiente

- Python ≥ 3.10, solo libreria standard, salvo le eccezioni dichiarate nel `requirements.txt` della skill (lettura dei documenti, OCR).
- Percorsi passati come argomenti, mai dedotti dalla cartella corrente; la radice del progetto si passa con `--root` o con la variabile `AVT_PROJECT_ROOT`.
- Nessuna rete, salvo gli script che la dichiarano; senza rete restituiscono `not_run`. Oggi sono: `advisories.py`, `lock-verify.py`, `deps-update.py`, `infracost-adapter.py` e `devcontainer-build.py` (registri e servizi degli strumenti); `e2e-run.py`, `contract-test.py --provider-url`, `security-headers.py`, `zap-run.py`, `migration-dryrun.py` e i livelli 3 e 4 di `run-checks.py` (ambienti di prova del progetto, mai la produzione). `registry-check.py` interroga i registri pubblici ed `eol-check.py` `endoflife.date`; `proto-smoke.py` parla solo con la macchina locale. `cert-check.py --env` si collega a un ambiente di prova di `dast_allowlist`; `config-check.py check` ai server di `onprem`, solo dopo il sì dell'utente; `eval-run.py` avvia il componente AI del progetto, che chiama il suo fornitore entro i tetti di spesa.

Variabili d'ambiente:

| Variabile | Uso |
|---|---|
| `AVT_PROJECT_ROOT` | radice del progetto, se manca `--root` |
| `AVT_GENERAL_MEMORY` | percorso della memoria generale |
| `AVT_CHECK_TIMEOUT_S` | tempo massimo complessivo di un livello di controllo (sezione 9) |
| `AVT_DISPOSABLE` | `1` dichiara che la macchina è usa e getta: `installer-test.py` avvia l'installer solo così. La impostano la CI o la sandbox, mai un agente; se c'è `CLAUDECODE` lo script non parte comunque |
| `AVT_NOW`, `AVT_HOME` | solo per i test: ora corrente e cartella utente |

**File in ingresso.** Regole per ogni file indicato come argomento. Eccezione, in sola lettura: il documento dei requisiti, i contratti, il modello dell'architettura, la cartella delle wave, i file di `options-score.py` e lo YAML di `findings.py add` possono stare anche fuori dalla radice; così la cartella di posta, solo con `mail-ingest.py --allow-outside`.
- il percorso è relativo alla radice o assoluto, ma sempre dentro la radice (`INPUT_OUTSIDE_ROOT`);
- nessun segmento è un collegamento e il file è regolare (`INPUT_UNREADABLE`); su Windows si rifiutano i nomi con `:` o che finiscono con punto o spazio;
- la dimensione massima è 5 MiB (`INPUT_TOO_LARGE`); un file YAML ha al massimo 200.000 nodi, alias compresi;
- il testo è UTF-8, con o senza BOM; `\r\n` vale `\n`;
- un file assente dà il codice specifico dello script (es. `WAVES_NOT_FOUND`) o `INPUT_NOT_FOUND`.

**Tetti dell'uscita.** Al massimo 1000 `details`, prima gli errori e poi gli avvisi, con `DETAILS_TRUNCATED` che dichiara gli omessi (è un errore se tra gli omessi ci sono errori). Il testo citato da un documento si taglia a 200 caratteri. La visita di una cartella si ferma a 10.000 voci (100.000 per la posta) e lo dichiara. L'uscita di uno strumento esterno si legge fino a 2 MiB per flusso.

### 7.4 Catalogo dei codici

Codici comuni e codici degli script. I codici che non compaiono qui sono definiti nel file di specifica del gruppo a cui appartiene lo script. Nella seconda colonna, `fail`, `error` e `not_run` indicano che lo script si ferma con quello stato; "rilievo" indica un dettaglio con severità `error` (di norma porta a `fail`), "avviso" un dettaglio `warning`, "nota" un dettaglio `info`.

**Comuni: argomenti, configurazione, stato**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `ARGS_INVALID` | `error` | argomenti mancanti, incompatibili o fuori dai valori ammessi | tutti |
| `INTERNAL_ERROR` | `error` | eccezione imprevista | tutti |
| `ROOT_MISSING` | `error` | radice del progetto non indicata o inesistente | tutti |
| `LIBRARY_MISSING` | `not_run` | PyYAML non installato per il Python in uso | tutti |
| `CONFIG_MISSING` | `error` per `project.yaml`, `not_run` per `profiles.yaml` e `routing.yaml` | file di configurazione assente | chi legge `config/` |
| `CONFIG_INVALID` | `error` | file di configurazione illeggibile o con valori non ammessi | chi legge `config/` o i parametri |
| `CONFIG_EXISTS` | avviso | file già presente, non sovrascritto | `flow-profile.py init` |
| `PARAMETER_INVALID` | `error` | parametro di calibrazione inutilizzabile | script che usano una soglia di 12.2 |
| `STATE_CORRUPT` | `error` | file di stato illeggibile; non viene mai ricreato in automatico (eccezioni: `flusso.json` dà `CONFIG_INVALID`, `in-lavorazione.json` dà `SCHEMA_INVALID`) | chi legge `stato/`, manifest, intake, ricerche |
| `STATE_LOCKED` | `error` | stato bloccato da un altro processo oltre l'attesa | chi scrive uno stato condiviso |
| `PREFIX_UNKNOWN` | `error` | prefisso di ID non previsto in 1.2 | `memory.py next-id` |
| `AREA_UNKNOWN` | `error` o `fail` | area di memoria sconosciuta o sbagliata per il tipo | `memory.py` |
| `SCHEMA_INVALID` | `error`, `fail` o rilievo | voce che non rispetta le sezioni 2 e 3 | chi legge o scrive voci |

**Comuni: file in ingresso e uscita**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `INPUT_NOT_FOUND` | `fail` | file indicato inesistente | chi legge un file indicato |
| `INPUT_OUTSIDE_ROOT` | `fail` | percorso fuori dalla radice del progetto | chi legge un file indicato |
| `INPUT_UNREADABLE` | `fail` | collegamento, file non regolare o testo non UTF-8 | chi legge un file indicato |
| `ECOSYSTEM_UNSUPPORTED` | avviso, `not_run` | gestore di pacchetti riconosciuto ma non gestito (Maven, Gradle, NuGet, pnpm, yarn) | script delle dipendenze |
| `DEPENDENCY_UNNAMED` | `info` o avviso | dipendenza senza nome del pacchetto (`info` per una cartella locale, avviso per un URL): non controllata | script delle dipendenze |
| `INPUT_TOO_LARGE` | `fail` o rilievo | file oltre i tetti di 7.3 | chi legge un file indicato |
| `INPUT_INVALID` | `fail` | contenuto che non ha la forma attesa | `options-score.py`, `findings.py`, diario, metriche |
| `PATH_NOT_FOUND` | `fail` | file o cartella da esaminare inesistente | `ingest.py`, `repo-index.py`, `injection-scan.py` |
| `PATH_OUTSIDE_ROOT` | `error` o `fail` | percorso da prenotare o indicizzare fuori dalla radice | `claims.py`, `repo-index.py` |
| `FILE_SKIPPED` | avviso | file o cartella non esaminati, con il motivo | controlli, adattatori, scansioni di cartelle |
| `FILE_TOO_LARGE` | avviso | file oltre il tetto: solo elencato o non letto | `repo-index.py`, `ingest.py` |
| `FILE_UNREADABLE` | avviso | file illeggibile, escluso | `repo-index.py` |
| `SYMLINK_SKIPPED` | avviso | collegamento non seguito | `repo-index.py`, `ingest.py` |
| `WALK_TRUNCATED` | avviso; errore in `staleness.py` e `risk.py` | visita della cartella interrotta al tetto di voci | `run-checks.py`, livello 2; script delle dipendenze; `staleness.py`, `risk.py` |
| `DETAILS_TRUNCATED` | avviso; rilievo se sono omessi errori | dettagli oltre il tetto omessi, con il totale | tutti |
| `GIT_MISSING` | `not_run` | `git` non installato | `review-package.py` |
| `GIT_FAILED` | `error` | comando `git` non riuscito | `review-package.py`, `plan-drift.py` |

**Gruppo Manager: flussi, scheduler, revisori, metriche**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `CONDITION_RUNTIME` | avviso | condizione non valutabile: manca un fatto di runtime | `phase-gate.py` |
| `FLOW_NOT_RECORDED` | `not_run` | manca `stato/flusso.json` | `phase-gate.py`, metriche |
| `FLOW_MISMATCH` | `fail` | il flusso richiesto non è quello registrato | metriche |
| `PLAN_INVALID` | rilievo | piano di assegnazione illeggibile o incompleto | `validate-assignment.py` |
| `NOT_QUEUED` | `fail` | compito non presente in coda | `scheduler.py start`, `cancel` |
| `NOT_ACTIVE` | `fail` | compito non attivo | `scheduler.py done` |
| `CANCEL_ACTIVE` | `fail` | un compito attivo non si annulla | `scheduler.py cancel` |
| `DEPENDENCY_PENDING` | `fail` | dipendenze non ancora soddisfatte | `scheduler.py start` |
| `DEPENDENTS_BLOCKED` | avviso | compiti in coda che non potranno più partire | `scheduler.py cancel` |
| `MSEL_NOT_FOUND` | `fail`; avviso nelle metriche | scelta del modello citata ma inesistente | `model-select.py`, metriche |
| `NO_ESCAPE_DATA` | avviso | nessun dato sui difetti sfuggiti | metriche |
| `DIFF_NOT_FOUND` | rilievo | file del diff inesistente | `route-reviewers.py` |
| `DIFF_INVALID` | `fail` | il file non è un diff né un pacchetto di revisione | `route-reviewers.py`, `guardrail-check.py`, adattatori |
| `MESSAGE_NOT_FOUND` | rilievo | messaggio da controllare inesistente | `report-check.py` di `project-reporting` |
| `TASK_ID_INVALID` | `error`; `fail` in `review-package.py` | ID di compito fuori formato (sezione 5) | registro, `progress.py`, `plan-drift.py`, `review-package.py` |
| `NO_WAVES` | `not_run` | nessun file di wave da controllare | `contracts-check.py` |
| `NO_PRACTICE_BRIEF` | avviso | manca il foglio delle buone pratiche della wave | `task-brief.py` |

**Gruppo Contesto e conoscenza**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `TYPE_NOT_SET` | `not_run` | tipo di progetto non registrato | intake |
| `ITEM_UNKNOWN` | `fail` | voce assente dalla lista del tipo di progetto | intake |
| `SOURCE_NOT_FOUND` | `fail` | fonte `SRC` inesistente | completezza, candidati di contraddizione |
| `TRUNCATED` | avviso | tabella o testo tagliato ai tetti di conversione | `ingest.py` |
| `DRAFT_MISSING` | `fail` | manca `bozza-v<N>.md` | `pack-build.py` |
| `VERSION_INVALID` | `fail` | versione del pacchetto diversa dalla successiva | `pack-build.py` |
| `CONTRACT_TOO_LARGE` | avviso | contratto oltre 1 MB: solo elencato | `pack-build.py` |
| `INDEX_MISSING` | avviso | indice del codice assente | `pack-build.py` |
| `PACK_NOT_FOUND` | `fail` | pacchetto `CTX` inesistente | delta, `cite-check.py`, `numbers-check.py` |
| `MAX_TOKENS_INVALID` | `fail` | tetto di token della fetta non valido | `slice.py`, `memory.py read-slice` |
| `CITATION_SUPERSEDED` | avviso | citazione di una fonte sostituita | `cite-check.py` |
| `NUMBER_UNVERIFIED` | rilievo | numero senza citazione o con citazione non risolvibile | `numbers-check.py` |
| `SUMMARY_NOT_FOUND` | rilievo | riepilogo da controllare inesistente | `summary-check.py` |
| `SECTION_ORDER` | rilievo | sezioni fuori dall'ordine richiesto | `summary-check.py`, `req-doc.py`, `report-check.py` |
| `RESEARCH_NOT_FOUND` | `fail` | ricerca `RS` inesistente | `research-log.py` |
| `ALREADY_CLOSED` | `fail` | ricerca già chiusa | `research-log.py` |
| `MCP_CONFIGURED` | nota | server MCP presente nella configurazione | `mcp-health.py` |
| `MCP_NOT_VERIFIED` | avviso | server configurato, funzionamento non provato | `mcp-health.py` |

**Gruppi Prodotto e Architettura**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `REQUIREMENTS_NOT_FOUND` | `fail` | documento dei requisiti inesistente | script `req-*`, tracciabilità, `wave-validate.py` |
| `REQUIREMENTS_UNREADABLE` | `fail` | documento dei requisiti illeggibile | come sopra |
| `ADR_ALREADY_SUPERSEDED` | `fail` | l'ADR è già stato sostituito | `adr.py activate`, `adr.py supersede` |
| `ADR_UNREADABLE` | avviso in elenco, `error` in attivazione e sostituzione | ADR illeggibile | `adr.py` |
| `MODEL_NOT_FOUND` | `fail` | modello di architettura inesistente | `arch-model-validate.py`, `trace-matrix.py` |
| `MODEL_UNREADABLE` | `fail` | modello di architettura illeggibile | come sopra |
| `ELEMENT_DUPLICATE` | rilievo | alias o elemento definito più volte nel modello | `arch-model-validate.py`, `domain-check.py`, `threat-coverage.py` |
| `RATING_MISSING` | rilievo | manca il voto di un'opzione per un criterio | `options-score.py` |
| `RATING_INVALID` | rilievo | voto diverso da un intero da 1 a 5 | `options-score.py` |
| `RATING_UNWEIGHTED` | avviso | voto per un criterio senza peso | `options-score.py` |
| `CONTRACT_NOT_FOUND` | `fail` | contratto inesistente | `openapi-lint.py`, `api-breaking.py`, `api-trace.py` |
| `CONTRACT_INVALID` | `fail`; avviso per un'operazione con troppi ID | contratto illeggibile o non OpenAPI | come sopra |
| `CONTRACT_FORMAT_UNSUPPORTED` | `not_run` | contratto AsyncAPI, non ancora supportato | come sopra |
| `EXTERNAL_REF_PRESENT` | `not_run` | `$ref` non locale: lo strumento esterno non parte | `openapi-lint.py`, `api-breaking.py` |
| `TOOL_NOT_FOUND` | `not_run` | `spectral` o `oasdiff` richiesto ma assente | `openapi-lint.py`, `api-breaking.py` |
| `TOOL_FAILED` | `error` | strumento non avviabile, fuori tempo o con uscita illeggibile | `openapi-lint.py`, `api-breaking.py` |
| `TRACE_TRUNCATED` | avviso | rilievi o operazioni oltre il tetto omessi, con i totali | `api-trace.py` |

**Gruppo Sviluppo**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `WAVES_NOT_FOUND` | `fail` | nessun file di wave | `wave-validate.py`, `wave-graph.py`, `wave-size.py` |
| `WAVE_NOT_FOUND` | `fail` | wave richiesta inesistente | `wave-gate.py`, `plan-drift.py`, fette di contesto |
| `WAVE_INVALID` | rilievo o `fail` | file di wave che non rispetta 5.2 | script che leggono le wave |
| `WAVE_INDEX_MISMATCH` | avviso | indice e file di wave non coincidono | `wave-validate.py` |
| `DEPENDENCY_UNKNOWN` | rilievo; avviso in `wave-graph.py` | dipendenza da una wave inesistente | `wave-validate.py`, `wave-graph.py` |
| `CODE_NOT_AVAILABLE` | `not_run` | codice non ancora scritto: rapporto non calcolabile | `wave-size.py` |
| `REPORT_NAME` | motivo di `DRIFT_NOT_CHECKED` | nome del report diverso da `<compito>.report.md` | `report-check.py` di `dev-tracking` |
| `DRIFT_CHECK_FAILED` | rilievo, `error` | confronto con il piano non riuscito | `report-check.py` di `dev-tracking` |
| `DRIFT_NOT_CHECKED` | avviso | confronto con il piano non eseguito, con il motivo | `report-check.py` di `dev-tracking` |
| `DRIFT_BASE_MISSING` | motivo di `DRIFT_NOT_CHECKED` | manca `base=` nel registro | `plan-drift.py` |
| `TASK_UNPLANNED` | motivo di `DRIFT_NOT_CHECKED` | lavoro di livello wave (`Wnn-<nome>`) senza file dichiarati | `report-check.py` |
| `DRIFT_COMMITS_MISSING` | motivo di `DRIFT_NOT_CHECKED` | manca `commits=` nel registro | `plan-drift.py` |
| `NO_BUNDLE_FILES` | avviso, `not_run` | nessun file da misurare nella cartella di build | `bundle-size.py` |

**Gruppo Qualità: controlli e strumenti esterni**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `NO_CHECKS_CONFIGURED` | avviso, `not_run` | nessuno strumento per il livello, o nessun comando dichiarato in `checks` | `run-checks.py`, `migration-dryrun.py`, `e2e-run.py`, `env-doctor.py`, `deps-update.py` |
| `NO_RELATED_TESTS` | avviso | nessun test collegato ai file cambiati | `run-checks.py`, livello 2 |
| `NO_TESTS_COLLECTED` | avviso | lo strumento non ha trovato test | `run-checks.py` |
| `NO_PACKAGE_SOURCES` | avviso, `not_run` | nessun elenco di dipendenze da controllare | `run-checks.py` (`osv-scanner`) |
| `WARNINGS_FOUND` | avviso | lo strumento ha dato solo avvisi | `run-checks.py` (`zap-baseline`) |
| `RUN_INCOMPLETE` | avviso, `not_run` | esecuzione di livello 3 non conclusa (5.6) | `run-checks.py` |
| `TOOL_UNKNOWN` | `error` | strumento non noto e senza `command` | `run-checks.py` |
| `TOOL_ERROR` | rilievo, `error` | lo strumento è uscito con un errore proprio | `run-checks.py`, adattatori |
| `TOOL_TIMEOUT` | rilievo, `error` | tempo massimo superato | `run-checks.py`, adattatori |
| `TOOL_WARNINGS` | avviso | analisi parziale dichiarata dallo strumento | `semgrep-adapter.py` |
| `NO_FILES` | avviso; `not_run`, oppure `pass` se solo binari o eliminati | nessun file da analizzare | adattatori |
| `NO_RULES` | avviso, `not_run` | nessuna regola locale disponibile | `semgrep-adapter.py` |
| `RULES_TRUNCATED` | avviso | regole oltre il tetto non usate | `semgrep-adapter.py` |
| `RULES_UNAVAILABLE` | avviso | regole del catalogo non utilizzabili | `semgrep-adapter.py` |

**Gruppo Qualità: rilievi e buone pratiche**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `FINDING_INVALID` | `error` | rilievo registrato illeggibile o non valido | `findings.py`, gate |
| `FINDING_NOT_FOUND` | `fail` | rilievo inesistente | `findings.py set-status` |
| `FINDING_IS_DUPLICATE` | `fail` | si aggiorna il primo del gruppo, non il duplicato | `findings.py set-status` |
| `FINDING_SKIPPED` | avviso | rilievo illeggibile escluso | `findings.py list`, `dedupe-findings.py` |
| `PRACTICE_INVALID` | avviso; `error` per la voce richiesta | buona pratica che non rispetta 3.5 | catalogo, `practice-rule.py` |
| `PRACTICE_UNREADABLE` | avviso; `error` per la voce richiesta | buona pratica illeggibile | catalogo, `practice-rule.py` |
| `PRACTICE_NOT_FOUND` | `fail` | buona pratica inesistente | `practice-rule.py` |
| `CATALOG_TRUNCATED` | avviso | catalogo oltre il tetto di lettura | lettori del catalogo |
| `PRACTICES_TRUNCATED` | avviso | buone pratiche omesse dal foglio | `practice-brief.py` |
| `LESSONS_UNREADABLE` | avviso | lezioni non leggibili, foglio senza lezioni | `practice-brief.py` |
| `OUTPUT_INVALID` | `error` | il percorso del foglio passa da un collegamento: nulla è scritto | `practice-brief.py` |
| `RULE_FILE_INVALID` | `fail`; avviso in `semgrep-adapter.py` | `rule_file` assente, illeggibile o fuori da `buone-pratiche/` | `practice-rule.py`, `semgrep-adapter.py` |
| `RULE_NOT_APPLICABLE` | `fail` | la pratica non è `mechanical`, o mancano regola, esempi o linguaggio per provarla | `practice-rule.py` |
| `RULE_TEST_FAILED` | rilievo | la regola non distingue l'esempio giusto da quello sbagliato | `practice-rule.py` |

**Gruppo Qualità: test Playwright**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `NO_TEST_FILES` | avviso, `not_run` | nessun file di test da controllare | `pw-lint.py` |
| `NO_TESTS_RUN` | avviso, `not_run` | nessun test eseguito | `pw-run.py`, `pw-flaky.py`, `e2e-run.py`, `trace-tests.py` |
| `RUN_ERROR` | rilievo | errore fuori dai singoli test | `pw-run.py`, `pw-flaky.py`, `e2e-run.py`, `trace-tests.py` |
| `TEST_FLAKY` | avviso | test superato solo dopo una ripetizione | `pw-run.py` |
| `TESTS_UNLISTED` | avviso; rilievo in `pw-flaky.py` | test oltre il tetto o non riconducibili all'elenco | `pw-run.py`, `pw-flaky.py` |
| `TRACE_INVALID` | `fail` | traccia illeggibile o oltre i tetti | `pw-trace-summary.py` |
| `LINES_SKIPPED` | avviso | righe della traccia non leggibili, saltate | `pw-trace-summary.py` |
| `MEMBER_IGNORED` | avviso | file dell'archivio con percorso non sicuro, ignorato | `pw-trace-summary.py` |

**Gruppo Sviluppo: API, integrazioni e dati**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `OPERATION_NOT_IMPLEMENTED` | rilievo | operazione del contratto senza rotta, in codice letto senza dubbi | `api-impl-check.py` |
| `OPERATION_NOT_TESTED` | rilievo | nessun test chiama l'operazione | `api-impl-check.py` |
| `OPERATION_NOT_VERIFIED` | avviso, `not_run` | operazione che lo script non sa giudicare o non può chiamare, con il motivo | `api-impl-check.py`, `contract-test.py` |
| `NO_OPERATIONS` | avviso, `not_run` | nessuna operazione da controllare | `api-impl-check.py`, `contract-test.py` |
| `EXAMPLE_NOT_CHECKED` | avviso | esempio che non si può confrontare con il suo schema | `contract-test.py` |
| `NO_EXAMPLES` | avviso, `not_run` | il contratto non ha esempi | `contract-test.py` |
| `NO_SAMPLES` | avviso, `not_run` | nessun messaggio di esempio nella cartella | `message-schema.py` |
| `SCHEMA_KEYWORD_UNSUPPORTED` | avviso; nota in `gen-data.py` | parola chiave o formato dello schema non controllato | `contract-test.py`, `message-schema.py`, `gen-data.py` |
| `NO_SQL_STATEMENTS` | avviso; `not_run` se nessun file ha istruzioni | file SQL senza istruzioni | `migration-safety.py` |
| `SQL_UNREADABLE` | rilievo | SQL che non si divide in istruzioni in modo certo | `migration-safety.py` |
| `SQL_UNCHECKED` | avviso | istruzione non riconosciuta: va letta da una persona | `migration-safety.py` |
| `DYNAMIC_SQL` | avviso | SQL composto durante l'esecuzione o letto da altrove | `migration-safety.py` |

**Gruppo Sviluppo: sicurezza e cloud**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `AUTHZ_MATRIX_MISSING` | avviso, `not_run` | il documento dei requisiti non ha la matrice ruoli × risorse | `authz-matrix.py` |
| `AUTHZ_MATRIX_INVALID` | `fail` | matrice illeggibile o con righe o colonne ripetute | `authz-matrix.py` |
| `AUTHZ_UNDECLARED` | avviso; rilievo se il testo della cella non si riconosce | cella vuota o coppia assente dalla matrice | `authz-matrix.py` |
| `AUTHZ_CONFLICT` | rilievo | la matrice e un test si contraddicono | `authz-matrix.py` |
| `AUTHZ_MARKER_INVALID` | avviso | dichiarazione `authz:` malformata o fuori da un test che gira | `authz-matrix.py` |
| `PAGE_NOT_CHECKED` | avviso, `not_run` | la risposta non è la pagina attesa (reindirizzamento, errore) | `security-headers.py` |
| `POLICY_UNRECOGNIZED` | rilievo | permesso in una forma non letta: mai trattato come sicuro | `iam-lint.py` |
| `POLICY_NOT_CHECKED` | avviso | valore calcolato o riferimento da verificare a mano | `iam-lint.py` |
| `POLICY_EMPTY` | avviso, `not_run` | nessuna politica nei file | `iam-lint.py` |
| `PRIVILEGE_ESCALATION` | avviso | permesso con cui ci si può dare altri permessi | `iam-lint.py` |
| `SERVICE_UNKNOWN` | avviso, `not_run` | servizio assente dalla tabella | `service-map.py` |
| `COST_INCOMPLETE` | avviso, `not_run` | risorse senza prezzo: la stima è parziale | `infracost-adapter.py` |
| `TOOL_NOT_CONFIGURED` | avviso, `not_run` | infracost senza chiave o configurazione | `infracost-adapter.py` |

**Gruppo Sviluppo: dipendenze e ambiente**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `IMPORTS_NOT_CHECKED` | avviso; `not_run` in `import-rules.py` | importazioni non confrontate o non risolte, con il motivo | `deps-check.py`, `import-rules.py` |
| `ADVISORY_EXCEPTIONS` | avviso, `not_run` | `osv-scanner.toml` esclude vulnerabilità: l'esito non può essere `pass` | `advisories.py` |
| `UNSAFE_COMMAND` | avviso, `not_run` | il progetto farebbe eseguire codice o contattare un percorso di rete allo strumento, che non parte | script delle dipendenze, `devcontainer-build.py` |
| `UPDATE_UNSUPPORTED` | avviso, `not_run` | aggiornamento non gestito per l'ecosistema | `deps-update.py` |
| `UPDATE_FAILED` | `fail` | aggiornamento annullato: comando fallito o major non approvato nel lockfile | `deps-update.py apply` |
| `PROPOSAL_STALE` | `fail` | manifest o lockfile cambiati dopo la proposta | `deps-update.py apply` |
| `TREE_NOT_CLEAN` | `fail` | modifiche non salvate in un commit | `deps-update.py apply` |
| `GIT_OPERATION_IN_PROGRESS` | `fail` | merge, rebase o simili in corso | `deps-update.py apply` |
| `BRANCH_INVALID` | `fail` | ramo già esistente o nome non ammesso | `deps-update.py apply` |
| `CLEANUP_INCOMPLETE` | avviso | cartella o contenitore di prova non rimosso | `deps-update.py`, `devcontainer-build.py`, `ddl-compile.py` |
| `HOST_ACCESS` | avviso | il devcontainer chiede, o può chiedere, accesso alla macchina | `devcontainer-build.py` |
| `DEVCONTAINER_NOT_FOUND` | avviso, `not_run` | nessun `devcontainer.json` | `devcontainer-build.py` |

**Gruppo Qualità: end-to-end, accettazione, sicurezza dinamica, dati di prova**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `NO_TEST_REPORT` | avviso, `not_run` | il comando non usa `{report}`: non si sa se dei test sono girati | `e2e-run.py` |
| `RESULTS_INVALID` | `fail` | risultati JUnit malformati o con DTD | `trace-tests.py`, `acceptance-report.py` |
| `RESULTS_MISSING` | avviso, `not_run` | nessun file di risultati | `trace-tests.py` |
| `RESULT_STALE` | avviso, `not_run`; `fail` se c'è un test rosso | risultati più vecchi dei test, o senza un test corrispondente | `trace-tests.py`, `acceptance-report.py` |
| `NO_REQUIREMENTS` | avviso, `not_run` | documento senza requisiti attivi | `trace-tests.py` |
| `CODE_NOT_INDICATED` | avviso | riga della matrice senza il codice che realizza il requisito | `acceptance-report.py` |
| `SCAN_NEEDS_APPROVAL` | `fail` | la scansione completa richiede un'approvazione con la riga prevista | `zap-run.py` |
| `SCAN_INSIGHT` | avviso | ZAP segnala un problema della scansione | `zap-run.py`, `dast-triage.py` |
| `SCAN_VALIDITY_UNKNOWN` | avviso | la versione di ZAP non dice se la scansione è valida | `zap-run.py`, `dast-triage.py` |
| `AUTH_MISSING` | avviso, `not_run` | variabile con la credenziale assente | `zap-run.py` |
| `AUTH_NOT_VERIFIED` | avviso | accesso riuscito, o host contattati, non verificabili | `zap-run.py` |
| `CREDENTIAL_EXPOSED` | rilievo | la credenziale di prova è arrivata a un host dal nome simile: va revocata | `zap-run.py` |
| `REPORT_INVALID` | `fail` | rapporto di ZAP illeggibile | `dast-triage.py` |
| `FINDINGS_TRUNCATED` | rilievo | avvisi oltre il tetto: non tutti sono diventati rilievi | `dast-triage.py` |
| `FOLDER_NOT_IGNORED` | avviso | `stato/dast/`, `stato/e2e/` o l'archivio di posta ha un `.gitignore` diverso da `*`; oppure la registrazione o i casi di prova di un porting non sono ignorati da git | `zap-run.py`, `e2e-run.py`, `mail-ingest.py`, `input-capture.py` |
| `OUTPUT_EXISTS` | `fail` | il file da scrivere esiste già | `gen-data.py`, `mail-ingest.py` |
| `EDGE_CASE_SKIPPED` | nota | caso limite non ammesso dallo schema | `gen-data.py` |

**Revisori: architettura e database**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `INDEX_STALE` | `not_run` | indice del codice assente, illeggibile, parziale o vecchio | `import-rules.py` |
| `IMPORT_CYCLE` | rilievo; avviso se il ciclo è di soli tipi | ciclo di importazioni: uno per gruppo di file, con il percorso più corto | `import-rules.py` |
| `LAYER_VIOLATION` | rilievo | uno strato importa uno strato sopra di lui | `import-rules.py` |
| `LAYER_AMBIGUOUS` | rilievo | un file sta in più strati | `import-rules.py` |
| `LAYER_UNKNOWN` | avviso | file in nessuno strato | `import-rules.py` |
| `LAYER_EMPTY` | avviso; `not_run` se è vuoto tutto lo strato | uno strato, o uno dei suoi globs, non trova file | `import-rules.py` |
| `LAYERS_NOT_CONFIGURED` | nota | strati non dichiarati: controllati solo i cicli | `import-rules.py` |
| `SEQ_SCAN_LARGE` | rilievo | lettura sequenziale oltre `--rows` righe, sommando le partizioni | `explain-read.py` |
| `NESTED_LOOP_LARGE` | rilievo | letture ripetute oltre `--rows` nel lato interno di un ciclo o in una sottoquery correlata | `explain-read.py` |
| `ROWS_MISESTIMATED` | rilievo se le righe sono più del previsto e oltre 1000 in tutto, altrimenti avviso | stima ed effettivo distano di 10 volte o più | `explain-read.py` |
| `PLAN_NOT_ANALYZED` | avviso, `not_run` senza rilievi | piano senza `ANALYZE` | `explain-read.py` |
| `REMOTE_NOT_VISIBLE` | avviso, `not_run` senza rilievi | nodo remoto o personalizzato: il suo lavoro non si vede | `explain-read.py` |
| `FORMAT_UNSUPPORTED` | `not_run`; in `i18n-check.py` avviso che porta a `not_run` | formato del file non gestito | `explain-read.py`, `i18n-check.py` |

**Revisori: accessibilità e traduzioni**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `CONTRAST_TOO_LOW` | rilievo | rapporto sotto la soglia, senza arrotondare | `contrast.py` |
| `COLOR_UNSUPPORTED` | avviso, `not_run` senza rilievi | colore che non è `#rgb`, `#rrggbb` o `rgb()` opaco | `contrast.py` |
| `KEY_MISSING` | rilievo; avviso per una forma plurale diversa da `other` | chiave assente o traduzione vuota | `i18n-check.py` |
| `KEY_EXTRA` | avviso | chiave che la base non ha | `i18n-check.py` |
| `KEY_DUPLICATE` | rilievo | chiave ripetuta nello stesso file | `i18n-check.py` |
| `PLACEHOLDER_MISMATCH` | rilievo; avviso per una forma plurale, un tipo cambiato o un nome perso nel ramo `other` | segnaposto diversi dalla base | `i18n-check.py` |
| `ICU_INVALID` | rilievo | messaggio ICU non analizzabile | `i18n-check.py` |
| `PLURAL_FORM_MISSING` | rilievo | manca la forma `other` | `i18n-check.py` |
| `VALUE_NOT_TEXT` | rilievo; avviso se è nella base | valore non testuale | `i18n-check.py` |
| `ENCODING_INVALID` | rilievo; `fail` se è la base | file non UTF-8 | `i18n-check.py` |
| `MESSAGE_NOT_CHECKED` | avviso, `not_run` senza rilievi | messaggio che lo script non sa leggere con certezza | `i18n-check.py` |

**Revisori: consegna**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `APPROVAL_COMMITTED` | `fail` | la voce, con o senza risposta, è già in un commit o nell'indice di git: serve un'approvazione nuova | `approval.py check`, `zap-run.py`, `deps-update.py apply`, `flow-halt.py clear` |
| `COMMIT_INVALID` | rilievo | messaggio fuori dal formato Conventional Commits: nessuna versione proposta | `commit-lint.py`, `semver-bump.py` |
| `NO_COMMITS` | avviso, `not_run` | intervallo vuoto | `commit-lint.py`, `semver-bump.py` |
| `BUMP_UNCERTAIN` | avviso | un `revert` conta come patch, ma può essere incompatibile; il tag proposto esiste già o ce n'è uno più alto; il corpo di uno squash o di un merge elenca un commit con `!` | `semver-bump.py`, `commit-lint.py` (solo l'ultimo caso) |
| `CONFLICT_MARKER` | rilievo | marcatore di conflitto rimasto nel file o nell'indice; `conflict-marker-size` vale da 4 a 20, ogni altro valore è `FILE_SKIPPED` e `not_run` | `conflict-check.py` |
| `UNMERGED_PATH` | rilievo | percorso non unito secondo git | `conflict-check.py` |
| `LOCKFILE_CONFLICT` | rilievo | lockfile in conflitto: si rigenera, non si unisce a mano | `conflict-check.py` |
| `FILE_UNSUPPORTED` | avviso, `not_run` | nessuno strumento per quel tipo di file | `cicd-lint.py` |

**Supervisione**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `AUDIT_MISSING` | avviso | la fase o la wave non ha un controllo di supervisione successivo all'ultimo lavoro; si segnala solo se il gate non ha errori | `phase-gate.py` |
| `RULE_NOT_EVALUATED` | avviso | regola di 01 §5 non valutata per dati mancanti, con il motivo | `oversight-audit.py`, `anomaly-check.py` |
| `VIOLATION_ACCEPTED` | nota | violazione già accettata dall'utente con l'`APR` citata | `oversight-audit.py` |
| `VERSION_NOT_VERIFIED` | nota | rilascio in produzione approvato con una domanda che non dice versione e impronta, o senza registro | `oversight-audit.py` |
| `HALT_REMOVED` | rilievo | fermo tolto senza la risposta dell'utente | `oversight-audit.py` |
| `HALT_LOG_CORRUPT` | avviso | registro dei fermi illeggibile; l'audit lo riporta come `RULE_NOT_EVALUATED` | `flow-halt.py` |
| `NOT_HALTED` | `fail` | il flusso non è fermo | `flow-halt.py` |
| `APPROVAL_STALE` | `fail` | risposta precedente al fermo, già usata, annullata da una richiesta successiva o di un altro flusso | `flow-halt.py`, `rollback-plan-check.py`, `approval.py check`; nel messaggio di `PROD_APPROVAL_MISSING` |
| `FACT_CONFLICT` | `fail` | fatto già registrato con un altro valore, o che toglierebbe un'approvazione | `flow-profile.py fact` |
| `FLOW_OPEN` | `fail` | l'esecuzione corrente non è chiusa: lavori attivi (sempre), oppure coda, approvazioni di fase respinte o senza risposta, stato illeggibile (serve `--restart "<motivo>"`) | `flow-profile.py <flusso> --record` |
| `FLOW_RESTARTED` | avviso; nell'audit regola importante | un'esecuzione abbandonata con `--restart` aveva ancora qualcosa di aperto | `flow-profile.py <flusso> --record`, `oversight-audit.py` |

**Conoscenza, tecnologie, rischi**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `PACKAGE_NOT_FOUND` | `not_run` | pacchetto assente dal registro interrogato (può stare su un altro registro) | `registry-check.py` |
| `PRIVATE_REGISTRY` | `not_run` | origine pubblica non provata: il nome non esce dalla macchina | `registry-check.py` |
| `RESPONSE_INVALID` | `not_run` | risposta del registro non riconosciuta | `registry-check.py`, `eol-check.py` |
| `NO_STABLE_VERSION` | rilievo | solo versioni di prova o ritirate | `registry-check.py` |
| `PACKAGE_DEPRECATED` | avviso | pacchetto dichiarato superato da chi lo pubblica | `registry-check.py` |
| `EOL_UNKNOWN` | `not_run` | prodotto, ciclo o data non riconosciuti: mai "supportato" | `eol-check.py` |
| `SUPPORT_ENDED` | avviso | supporto attivo finito, restano le correzioni di sicurezza | `eol-check.py` |
| `PRODUCT_DISCONTINUED` | avviso | prodotto non più realizzato | `eol-check.py` |
| `VERSION_UNVERIFIED` | avviso | la versione indicata non è tra quelle note del ciclo | `eol-check.py` |
| `RISK_INCOMPLETE` | rilievo | rischio senza un campo obbligatorio o con un segnaposto | `risk.py` |
| `SCORE_MISMATCH` | avviso | punteggio scritto diverso da probabilità × impatto | `risk.py` |

**Prodotto: interfaccia, prototipi, funzioni**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `UX_FLOW_INVALID` | rilievo | riga del documento dei flussi fuori dal formato | `flow-check.py` |
| `SCREEN_NOT_DEFINED` | rilievo | schermata del diagramma senza la sua sezione | `flow-check.py` |
| `INTERFACE_NOT_DECLARED` | avviso | requisito senza `Interfaccia`: non si sa se serve un flusso | `flow-check.py` |
| `REQ_NOT_FOUND` | rilievo | ID citato ma assente, rimosso o scritto male | `flow-check.py`, `feature-gap.py`, `feedback.py` |
| `START_FAILED` | rilievo o `fail` | il prototipo non parte o manca la pagina iniziale (anche il contenitore di `devcontainer-build.py`) | `proto-smoke.py` |
| `NOT_RESPONDING` | rilievo | una pagina o un suo file non risponde | `proto-smoke.py` |
| `LABEL_MISSING` | rilievo | manca l'etichetta PROTOTIPO come primo elemento di `<body>` | `proto-smoke.py` |
| `PROTOTYPE_TOO_LARGE` | avviso | più file del limite `prototyping.max_files` | `proto-smoke.py` |
| `FEATURE_MISSING` | rilievo | requisito senza alcuna funzione, con un inventario certo | `feature-gap.py` |
| `FEATURE_NOT_VERIFIED` | avviso, `not_run` | come sopra, ma l'inventario ha dei dubbi | `feature-gap.py` |
| `FEATURE_NOT_FOUND` | rilievo | la mappa cita un elemento che nel codice non c'è | `feature-gap.py` |
| `FEATURE_NOT_REQUESTED` | avviso | funzione presente che nessun requisito chiede | `feature-gap.py` |
| `MARKET_FEATURE_MISSING` | avviso | funzione che hanno tutti i concorrenti e il prodotto no | `feature-gap.py` |

**Architettura: dominio, minacce, infrastruttura come codice**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `PARSE_ERROR` | rilievo | documento fuori dal formato fisso della skill, con la riga | `domain-check.py`, `threat-coverage.py`, `arch-model-validate.py` |
| `SQL_UNCHECKED` | avviso | con Python precedente alla 3.12 alcuni nomi tra virgolette non sono verificati | `ddl-compile.py` |
| `OUTSIDE_WINDOW` | `fail` | il sì a un `config apply:` si controlla prima o dopo la finestra scritta nella riga; non si consuma | `approval.py check` |
| `APPROVAL_MISMATCH` | rilievo o `fail` | l'approvazione non contiene la riga esatta richiesta | `threat-coverage.py`, `approval.py check`, `flow-halt.py` |
| `PROVIDER_NOT_PINNED` | rilievo | versione del provider senza limite superiore | `iac-structure-check.py` |
| `MODULE_NOT_PINNED` | rilievo | modulo senza versione fissata | `iac-structure-check.py` |
| `MODULE_STRUCTURE` | rilievo | cartelle o file del modulo diversi dalla struttura attesa | `iac-structure-check.py` |
| `STATE_NOT_PROTECTED` | rilievo | stato locale, senza blocco o non cifrato | `iac-structure-check.py` |
| `ENVIRONMENTS_NOT_SEPARATED` | rilievo | ambienti con lo stesso stato o usati come moduli | `iac-structure-check.py` |
| `TAGS_MISSING` | rilievo | mancano le etichette comuni | `iac-structure-check.py` |
| `SECRET_LITERAL` | rilievo | segreto scritto nel file | `iac-structure-check.py` |
| `IAC_NOT_EVALUATED` | avviso, `not_run` | valore o file che lo script non sa giudicare | `iac-structure-check.py` |

**Rilascio: gate e registro**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `SBOM_MISSING` | `fail` | nessun elenco dei componenti valido per questo artefatto e versione | `release-checklist.py`, `release-record.py`, `sbom-scan.py` |
| `SBOM_SCAN_MISSING` | `fail` | la ricerca delle vulnerabilità non è stata eseguita su questo artefatto | `release-checklist.py`, `release-record.py` |
| `SBOM_SCAN_FAILED` | `fail` | l'ultima ricerca delle vulnerabilità non è `pass`: anche un `not_run` tiene chiuso il gate | `release-checklist.py`, `release-record.py` |
| `SIGNATURE_INVALID` | `fail` | firma assente, non valida o di un'altra identità | `signature.py`, `release-checklist.py`, `release-record.py` |
| `SMOKE_FAILED` | `fail` | controllo di salute in staging assente o non superato | `release-checklist.py`, `release-record.py` |
| `ROLLBACK_PLAN_MISSING` | `fail` | piano di ritorno indietro assente | `rollback-plan-check.py`, `release-checklist.py` |
| `ROLLBACK_PLAN_INCOMPLETE` | `fail` | piano senza una sezione, un comando o un dato obbligatorio | `rollback-plan-check.py` |
| `ROLLBACK_NOT_TESTED` | `fail` | manca l'esito `rollback` per questi artefatti | `release-checklist.py` |
| `ROLLBACK_NOT_TESTED_IN_STAGING` | `fail` | il piano non riporta una prova in staging valida per questi artefatti | `rollback-plan-check.py` |
| `SIGNER_NOT_DECLARED`, `SIGNER_MISMATCH` | `fail` | `release.signer` manca, o la firma da registrare è di un altro | `signature.py`; il primo anche `release-checklist.py`, `release-record.py` |
| `PLATFORMS_NOT_DECLARED` | `fail` | si rilascia un'immagine e `release.platforms` manca | `release-checklist.py`, `release-record.py` |
| `BACKUP_NOT_VERIFIED` | `fail` | migrazione irreversibile e l'ultima prova di ripristino non è riuscita per questa versione | `rollback-plan-check.py`, `release-checklist.py`, `release-record.py` |
| `MIGRATION_APPROVAL_MISSING` | `fail` | migrazione irreversibile senza il suo sì, o con un sì non più valido | `rollback-plan-check.py`, `release-checklist.py` |
| `VERSION_NOT_DEPLOYED` | `fail` | versione non rilasciata bene in staging con gli stessi artefatti | `release-checklist.py`, `health-check.py` |
| `PROD_APPROVAL_MISSING` | `fail` | manca un sì valido per questi artefatti; il messaggio dice perché | `release-checklist.py`, `release-record.py` |
| `RELEASE_OPEN` | `fail` | un altro rilascio sullo stesso indirizzo, o in un ambiente non più dichiarato, non è concluso | `release-checklist.py`, `release-record.py` |
| `RELEASE_NOT_OPEN` | `fail`; `not_run` in `canary-analysis.py` | nessun rilascio in corso a cui riferirsi | `release-record.py`, `canary-analysis.py` |
| `RELEASE_NOT_FINISHED` | nota | rilascio in produzione mai concluso nel registro | `oversight-audit.py` |
| `STATE_WRITE_FAILED` | `error` | lo stato non si è potuto scrivere: niente è stato registrato | `release-record.py` |

**Rilascio: salute e canary**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `UNHEALTHY` | `fail` | un percorso di salute non dà la risposta dichiarata | `health-check.py` |
| `ENDPOINTS_NOT_DECLARED` | `not_run` | nessun percorso di salute dichiarato | `health-check.py` |
| `ERROR_RATE_EXCEEDED` | `fail` | errori oltre la soglia: si torna indietro | `canary-analysis.py` |
| `LATENCY_EXCEEDED` | `fail` | latenza oltre la soglia: si torna indietro | `canary-analysis.py` |
| `BASELINE_NOT_VERIFIED` | avviso | il registro non sa se la versione di confronto è quella in produzione | `canary-analysis.py` |
| `BASELINE_UNHEALTHY` | `not_run` | la versione di confronto è già in errore | `canary-analysis.py` |
| `NOT_ENOUGH_DATA` | `not_run` | troppo poche richieste per giudicare | `canary-analysis.py`, `slo-calc.py`, `load-test.py` |
| `WINDOWS_NOT_COMPARABLE` | `not_run` | finestre di misura diverse | `canary-analysis.py`, `slo-calc.py` |
| `METRICS_INVALID` | `not_run` | misure mancanti o impossibili | `canary-analysis.py`, `slo-calc.py` |

**Catena di fornitura**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `SBOM_FAILED` | `error` | lo strumento non ha prodotto un elenco leggibile | `sbom.py` |
| `SBOM_EMPTY` | `not_run` | elenco senza componenti: non vuol dire "nessuna vulnerabilità" | `sbom.py`, `sbom-scan.py` |
| `SBOM_MISMATCH` | `fail` | l'elenco è di un altro artefatto | `sbom-scan.py` |
| `COMPONENT_NOT_CHECKED` | `not_run` | componenti che lo scanner non sa controllare (per esempio i pacchetti rpm) | `sbom-scan.py` |
| `VULN_DB_UNAVAILABLE` | `not_run` | database delle vulnerabilità non disponibile | `sbom-scan.py` |

**Pipeline e contenitori**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `LINT_ERROR` | `fail`; avviso per i consigli di helm | errore di forma | `pipeline-lint.py`, `manifest-lint.py`, `docs-lint.py` |
| `PLAINTEXT_SECRET` | `fail` | segreto scritto nel file | `secret-refs.py`, `k8s-policy.py` |
| `UNKNOWN_SECRET_REF` | `fail` | segreto usato e non elencato nella documentazione | `secret-refs.py` |
| `PROD_WITHOUT_APPROVAL_GATE` | `fail` | lavoro di produzione senza approvazione manuale | `secret-refs.py` |
| `JOB_NOT_CLASSIFIED` | avviso, `not_run` | lavoro assente da `checks.pipelines` | `secret-refs.py` |
| `JOB_MISCLASSIFIED` | `fail` | lavoro in `other` con un ambiente di produzione | `secret-refs.py` |
| `APPROVAL_NOT_VERIFIABLE` | avviso, `not_run` | l'approvazione può esserci, ma il file non la prova | `secret-refs.py` |
| `PIPELINE_NOT_EVALUATED` | avviso, `not_run` | parte della pipeline che lo script non sa giudicare | `pipeline-lint.py`, `secret-refs.py` |
| `DRYRUN_FAILED` | `fail` | la prova a secco non è riuscita | `pipeline-dryrun.py` |
| `DRYRUN_UNAVAILABLE` | `not_run` | nessuna prova a secco dichiarata, o in una forma non ammessa | `pipeline-dryrun.py` |
| `RUNS_AS_ROOT` | `fail` | contenitore che può girare come root | `k8s-policy.py` |
| `NO_RESOURCE_LIMITS` | `fail` | mancano le richieste di risorse o il limite di memoria | `k8s-policy.py` |
| `NO_PROBES` | `fail` | mancano i controlli di salute | `k8s-policy.py` |
| `PRIVILEGED` | `fail` | privilegi o accesso al nodo | `k8s-policy.py` |
| `LATEST_TAG` | `fail` | immagine senza una versione fissa | `k8s-policy.py` |
| `MANIFEST_NOT_EVALUATED` | avviso, `not_run` | risorsa o valore che lo script non sa giudicare | `k8s-policy.py`, `manifest-lint.py` |

**Infrastruttura e costi**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `VALIDATE_ERROR` | `fail` | configurazione Terraform non valida | `terraform-run.py` |
| `PLAN_DESTROYS_RESOURCES` | avviso | il piano distrugge o sostituisce una risorsa: uno per risorsa | `terraform-run.py` |
| `PLAN_NOT_READ` | `not_run` | piano non letto per intero | `terraform-run.py` |
| `PLAN_NEEDS_APPROVAL` | `fail` | ambiente di produzione, o che può esserlo, senza approvazione; per `config-check.py check` in ogni ambiente | `terraform-run.py`, `drift.py`, `config-check.py` |
| `PROVIDER_UNAVAILABLE` | `not_run` | provider o moduli non scaricati | `terraform-run.py`, `drift.py` |
| `BACKEND_NOT_COMPARED` | avviso | non si può confrontare lo stato con quello di produzione | `terraform-run.py`, `drift.py` |
| `DRIFT_DETECTED` | `fail` | le risorse vere sono diverse dal codice | `drift.py` |
| `STATE_EMPTY` | `not_run` | stato senza risorse | `drift.py` |
| `COST_INCREASE` | `fail` | aumento oltre `finops.alert_increase_percent` | `cost-diff.py` |
| `COST_NOT_COMPARABLE` | avviso, `not_run` | stime con risorse senza prezzo, valute o cartelle diverse | `cost-diff.py` |

**Affidabilità**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `ERROR_BUDGET_EXHAUSTED` | `fail` | margine di errore finito | `slo-calc.py` |
| `RULE_INVALID` | `fail` | regola di allarme non valida | `alert-rules.py` |
| `RUNBOOK_MISSING` | `fail` | allarme senza runbook | `alert-rules.py` |
| `RUNBOOK_NOT_VERIFIED` | avviso | runbook a un indirizzo esterno, non aperto | `alert-rules.py` |
| `NFR_NOT_MET` | `fail` | misura oltre il limite del requisito | `load-test.py` |
| `NFR_NOT_COMPARABLE` | `not_run` | la `Misura` non è nella forma confrontabile (03 §4.2) | `load-test.py` |
| `RESTORE_FAILED` | `fail` | ripristino o verifica non riusciti | `restore-drill.py` |

**Incidenti, assistenza, documentazione**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `TIMEZONE_MISSING` | avviso, `not_run`; `fail` nel postmortem | ora senza fuso | `timeline.py`, `postmortem-check.py` |
| `LOG_WITHOUT_DATES` | avviso, `not_run` | file senza date riconosciute | `timeline.py` |
| `LINES_WITHOUT_DATE` | avviso | righe senza data, attribuite all'evento prima | `timeline.py` |
| `DATE_UNCLEAR` | avviso, `not_run` | data ambigua (giorno e mese scambiabili) | `timeline.py` |
| `NO_EVENTS` | avviso, `not_run` | nessun evento nella finestra | `timeline.py` |
| `SECTION_MISSING` | `fail` | sezione assente o vuota (codice comune) | `postmortem-check.py` |
| `ACTION_WITHOUT_OWNER` | `fail` | azione senza responsabile | `postmortem-check.py` |
| `ACTION_WITHOUT_DATE` | `fail` | azione senza scadenza | `postmortem-check.py` |
| `ACTION_DATE_PAST` | `fail` | azione aperta con la scadenza già passata | `postmortem-check.py` |
| `TIMELINE_ORDER` | `fail` | cronologia non in ordine | `postmortem-check.py` |
| `SECRET_SUSPECT` | avviso | testo che somiglia a un segreto | `postmortem-check.py` |
| `NEAR_DUPLICATE` | avviso | segnalazioni forse doppie: decide una persona | `dedupe.py` |
| `REPORT_TOO_SHORT` | avviso, `not_run` | testo troppo breve per confrontarlo | `dedupe.py` |
| `TRIAGE_UNDECIDED` | avviso, `not_run` | nessuna regola, o più d'una, decide | `triage-rules.py` |
| `BROKEN_LINK` | `fail` | collegamento verso un file o un titolo che non esiste | `docs-lint.py` |
| `ANCHOR_NOT_CHECKED` | avviso, `not_run` | ancora in un file che non si sa leggere | `docs-lint.py` |
| `ANCHOR_CASE` | avviso | ancora con maiuscole diverse dal titolo | `docs-lint.py` |
| `EXTERNAL_LINKS_NOT_CHECKED` | avviso | indirizzi esterni non aperti | `docs-lint.py` |
| `FEATURE_UNDOCUMENTED` | `fail` | requisito visibile all'utente senza una pagina | `doc-coverage.py` |

**Porting**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `DEPENDENCY_OUTSIDE` | avviso | un modulo usa codice fuori dalla cartella da portare | `module-order.py` |
| `DEPENDENCY_LOCAL_NAME` | nota | modulo locale con il nome di uno della libreria standard: l'arco verso di lui è contato | `module-order.py` |
| `SYMBOL_NOT_PORTED` | `fail`; avviso se la destinazione non è letta tutta | nome pubblico del vecchio senza corrispondente | `port-map.py` |
| `SYMBOL_AMBIGUOUS` | avviso, `not_run` | più nomi equivalenti: si dichiara la coppia in `--renames` | `port-map.py` |
| `EXTRA_PUBLIC_SYMBOL` | avviso | nome pubblico in più nel nuovo | `port-map.py` |
| `RENAME_INVALID`, `RENAME_IGNORED` | `fail`; avviso | rinomina dichiarata verso un nome che non c'è, o che non riguarda i file letti | `port-map.py` |
| `EXPORT_NOT_READ` | avviso, `not_run` | esportazione che lo script non sa leggere | `port-map.py` |
| `NO_SYMBOLS` | avviso, `not_run` | nessun nome da confrontare | `port-map.py`, `api-surface-diff.py` |
| `API_REMOVED`, `API_SIGNATURE_CHANGED` | `fail`; avviso se chi chiama non se ne accorge | nome tolto o firma cambiata | `api-surface-diff.py` |
| `API_ADDED` | avviso | nome pubblico in più | `api-surface-diff.py` |
| `SIGNATURE_NOT_CHECKED` | avviso, `not_run`; nota per gli attributi di istanza | differenza che lo script non sa giudicare | `api-surface-diff.py` |
| `HARDCODED_PATH`, `SHELL_SPECIFIC`, `OS_API`, `ARCH_SPECIFIC`, `NATIVE_DEPENDENCY` | avviso, `not_run` | codice legato alla piattaforma: ogni occorrenza va valutata | `platform-scan.py` |
| `DIALECT_CONSTRUCT` | `fail`; avviso se si scrive uguale ma significa altro | costrutto del dialetto di partenza | `sql-dialect-scan.py` |
| `TYPE_MISMATCH`, `CONSTRAINT_MISSING` | `fail`; avviso e `not_run` se sulla tabella c'è un `ALTER` non letto | tipo non previsto dalla mappa, vincolo perso | `schema-diff.py` |
| `COLUMN_MISSING` | `fail` | colonna o tabella persa | `schema-diff.py`, `data-verify.py` |
| `TYPE_LOSSY` | avviso, `not_run` se non è una scelta dichiarata | il tipo di destinazione può non contenere tutti i valori | `schema-diff.py` |
| `EXPRESSION_DECLARED`, `EXPRESSION_UNUSED` | avviso | coppia dichiarata uguale nella mappa: usata (con le colonne), o mai usata; un valore scritto si dichiara solo per `tabella.colonna` | `schema-diff.py` |
| `SCHEMA_EXTRA` | avviso | tabella, colonna o vincolo in più | `schema-diff.py`, `data-verify.py` |
| `ROW_COUNT_MISMATCH`, `CHECKSUM_MISMATCH`, `SAMPLE_MISMATCH` | `fail` | righe, impronte o campioni diversi | `data-verify.py` |
| `NULL_AMBIGUOUS` | avviso, `not_run` | non si distingue il valore assente dal testo vuoto | `data-verify.py` |
| `COLUMN_NOT_COMPARED` | avviso, `not_run` | colonna SQLite calcolata a ogni lettura (`VIRTUAL`): non si valuta | `data-verify.py` |
| `NULL_NOT_PROVEN` | avviso | testi vuoti tra virgolette e nessun NULL: vale solo se lo strumento di esportazione li distingue | `data-verify.py` |
| `TABLE_EMPTY` | avviso, `not_run` | tabella vuota: nessuna prova | `data-verify.py` |
| `KEY_DUPLICATE`, `SAMPLE_INCOMPLETE`, `TABLES_NOT_COMPARED` | avviso | limiti del confronto | `data-verify.py` |
| `PII_NOT_REMOVED` | `fail`, non scrive nulla | dato personale o segreto rimasto | `input-capture.py` |
| `NAMES_NOT_CHECKED`, `FIELDS_IGNORED` | avviso; nota | nomi di persona non riconosciuti; campi della registrazione non usati | `input-capture.py` |
| `OUTPUT_DIFFERS` | `fail` | uscita o codice diversi, con il numero di casi | `diff-harness.py` |
| `RUN_FAILED` | `fail` se è il nuovo, `not_run` se è il vecchio | programma che non parte o non finisce | `diff-harness.py` |
| `OLD_NOT_STABLE`, `INPUT_NOT_EXERCISED`, `RUN_INCOMPLETE` | `not_run` | il vecchio cambia risposta, i casi non provano nulla, corsa interrotta | `diff-harness.py`, `diff-report.py` |
| `FEW_INPUTS` | avviso | meno casi di `porting.inputs_per_module` | `diff-harness.py`, `diff-report.py` |
| `NOT_COMPARED` | avviso; `not_run` per i casi non confrontabili | che cosa non è stato confrontato e che cosa copre l'impronta del codice | `diff-harness.py`, `diff-report.py` |
| `EQUIVALENCE_NOT_PROVEN` | errore nei gate; avviso con il sì dell'utente a `skip equivalence: <modulo>`, solo se il confronto è impossibile | un modulo in `port_modules` non ha un'equivalenza valida sul codice di adesso | `wave-gate.py`, `phase-gate.py` |
| `DIFFERENCE_OPEN`, `PORT_BUG`, `CLASSIFICATION_INVALID` | `fail` | differenza senza classe, bug nel nuovo, classe non ammessa o differenza che non si può accettare: una regola nasconde altro, gli orari sono spostati o il nuovo non si ripete uguale | `diff-report.py` |
| `DIFFERENCE_ACCEPTED`, `CLASSIFICATION_UNUSED` | avviso | differenza accettata dall'utente; classe che non serve più | `diff-report.py` |
| `OLD_BUG_PRESERVED` | nota | bug del vecchio riprodotto uguale nel nuovo | `diff-report.py` |

**Specialisti: componenti AI e modelli**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `COST_LIMIT_MISSING` | `not_run` | manca `ai.max_total_cost`: nessuna chiamata | `eval-run.py` |
| `SET_NOT_FIXED` | avviso | il set dei casi non è in un commit, o è diverso dall'ultimo: una soglia abbassata non si vedrebbe | `eval-run.py` |
| `COST_NOT_MEASURED` | `not_run` | una chiamata non dichiara i token, ha chiavi non previste o un altro modello: ci si ferma | `eval-run.py` |
| `MODEL_NOT_CALLED` | avviso; `not_run` se non è mai chiamato | un gruppo di casi non chiama mai il modello | `eval-run.py` |
| `PRICES_UNVERIFIED` | avviso | un prezzo a zero, o prezzi letti da più di 90 giorni | `eval-run.py` |
| `COST_LIMIT_EXCEEDED` | `fail` | una richiesta costa più di `max_cost_per_request`: ci si ferma lì | `eval-run.py` |
| `RUN_COST_REACHED`, `TOTAL_COST_REACHED` | avviso, `not_run` | un'altra richiesta potrebbe superare il tetto dell'esecuzione, o quello di tutte insieme | `eval-run.py` |
| `SPEND_LOG_UNUSABLE` | `not_run` | registro della spesa che non si legge o non si scrive, o in un'altra valuta: nessuna chiamata, lo sistema l'utente | `eval-run.py` |
| `EVAL_BELOW_THRESHOLD` | `fail` | gruppo o metrica sotto la soglia | `eval-run.py`, `eval-offline.py` |
| `EVAL_UNSTABLE` | avviso | casi che cambiano esito ripetendoli: contano come non superati | `eval-run.py` |
| `OUTPUT_CONSTANT` | `fail` | stessa risposta per tutti i casi | `eval-run.py` |
| `CONTRACT_VIOLATION` | `fail` | righe che non rispettano il contratto dei dati | `data-contract.py` |
| `LEAKAGE_SUSPECTED` | `fail`, o avviso | esempi, persone o date in comune tra i due insiemi, o colonna che dà già il risultato | `leakage-check.py` |
| `PREPROCESSING_NOT_CHECKED` | avviso, sempre | le trasformazioni calcolate sui dati interi non si vedono dai file | `leakage-check.py` |
| `BELOW_BASELINE` | `fail` | il modello non fa meglio della soluzione semplice | `eval-offline.py` |
| `BASELINE_NOT_DISTINGUISHED` | avviso, `not_run` | il vantaggio sulla soluzione semplice può essere un caso, o la soluzione semplice vale 0 per costruzione | `eval-offline.py` |
| `METRICS_NOT_FIXED` | `fail`, o `not_run` se non è dimostrato | nessun commit precedente alle predizioni ha queste soglie: `fail` se la storia mostra che sono cambiate dopo | `eval-offline.py` |
| `METRICS_CHANGED` | avviso | il file delle metriche ha più di un commit: le soglie sono cambiate | `eval-offline.py` |
| `HISTORY_INCOMPLETE` | `not_run`; avviso in `eval-run.py` | clone parziale: la storia del file non si vede | `eval-offline.py`, `eval-run.py` |
| `EXAMPLES_DIFFER` | `not_run` | modello, baseline o ripetizione su esempi diversi | `eval-offline.py` |
| `PII_FOUND` | errore o avviso | dato personale nel set di valutazione o in un evento | `eval-run.py`, `event-schema.py` |

Hanno qui un emittente in più, con lo stesso significato: `RUN_INCOMPLETE` e, con stato `not_run`, `STATE_LOCKED`, `GIT_FAILED` e `GIT_MISSING` (`eval-run.py`: senza repository non c'è dove tenere il conto), `NOT_REPRODUCIBLE` e `NOT_ENOUGH_DATA` (`eval-offline.py`), `DATE_UNCLEAR` (`leakage-check.py`), e nei tre script sui dati `KEY_DUPLICATE`, `NOT_COMPARED`, `TABLE_EMPTY`, `NULL_AMBIGUOUS`, `COLUMN_NOT_COMPARED`.

**Specialisti: misura del prodotto e report**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `EVENT_INVALID` | `fail` | evento fuori dal piano: nome, proprietà o tipo diversi | `event-schema.py` |
| `EVENT_NOT_SEEN` | avviso, `not_run` | evento del piano mai registrato nella prova | `event-schema.py` |
| `PROPERTY_NOT_SEEN` | avviso, `not_run` | proprietà facoltativa del piano mai registrata nella prova | `event-schema.py` |
| `NOT_PERSONAL_CLAIMED` | avviso | proprietà dal nome personale dichiarata non personale, con il motivo scritto in `not_personal_because` | `event-schema.py` |
| `APPROXIMATION_INVALID` | avviso, `not_run` | campione troppo piccolo per la formula | `sample-size.py` |
| `DURATION_UNKNOWN` | avviso | manca il traffico al giorno: durata non calcolata | `sample-size.py` |
| `DURATION_TOO_LONG` | avviso | l'esperimento durerebbe più di 8 settimane | `sample-size.py` |
| `NULLS_FOUND`, `DUPLICATE_KEYS`, `RELATIONSHIP_BROKEN`, `VALUE_NOT_ACCEPTED` | `fail` | valori assenti, chiave ripetuta, chiave che non esiste nell'altra tabella, valore fuori elenco | `data-tests.py` |
| `NULL_AS_TEXT` | avviso | parola come `NULL` o `NaN`, contata come testo | `data-tests.py` |
| `TOTALS_MISMATCH` | `fail`; avviso se ogni gruppo è entro la tolleranza e gli scarti non hanno un verso | totale o gruppo diverso tra modello analitico e fonte | `totals-reconcile.py` |
| `METRIC_AMBIGUOUS` | `fail`; avviso se le definizioni sono uguali | metrica definita due volte | `totals-reconcile.py` |
| `NUMBER_INVALID` | `fail` | cella che non è un numero leggibile | `totals-reconcile.py` |
| `NUMBER_AMBIGUOUS` | avviso, `not_run` | `1.234` o `1,5` senza separatore dichiarato | `totals-reconcile.py` |

Hanno qui un emittente in più: `ROW_COUNT_MISMATCH` e `SAMPLE_INCOMPLETE` (`data-tests.py`, il secondo dà `not_run`); `COLUMN_MISSING`, `COLUMN_NOT_COMPARED`, `TABLE_EMPTY` e `NULL_AMBIGUOUS` (`data-tests.py`, `totals-reconcile.py`); `NOT_COMPARED` e `NOT_ENOUGH_DATA` (`totals-reconcile.py`); `SECRET_SUSPECT` (dà `not_run`) e `NO_SAMPLES` (`event-schema.py`). In `data-tests.py` `TABLE_EMPTY` lascia `pass` se la tabella ha solo la prova `row_count`.

**Specialisti: firmware e applicazioni desktop**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `MEMORY_OVER_BUDGET` | `fail` | regione di memoria oltre il limite | `mem-budget.py` |
| `MAP_INCOMPLETE` | `not_run` | mappa tagliata: i byte contati sono un minimo | `mem-budget.py` |
| `SECTION_NOT_PLACED` | `not_run` | sezione caricata fuori da ogni regione | `mem-budget.py` |
| `REGION_UNBOUNDED` | `not_run` | regione senza una dimensione vera e senza `--limit` | `mem-budget.py` |
| `LOAD_UNCERTAIN` | avviso | byte contati, ma forse la sezione è `(NOLOAD)` | `mem-budget.py` |
| `BUDGET_UNCERTAIN` | `not_run` | il limite si supera solo contando byte dubbi | `mem-budget.py` |
| `STACK_NOT_COUNTED` | avviso | stack e heap non riservati: il margine è più piccolo | `mem-budget.py` |
| `SIGNATURE_MISSING` | `fail` | nessuna firma con un firmatario | `signature-check.py` |
| `CODESIGN_INVALID` | `fail` | firma alterata, non attendibile o illeggibile | `signature-check.py` |
| `CODESIGN_OTHER_SIGNER` | `fail` | firma valida, ma di un altro | `signature-check.py` |
| `CODESIGN_NOT_VERIFIED` | `not_run` | la validità si controlla solo sul sistema a cui il file è destinato | `signature-check.py` |
| `CODESIGN_EXTRA_DATA` | avviso | byte nella tabella dei certificati che la firma non copre | `signature-check.py` |
| `CODESIGN_NO_TIMESTAMP` | avviso | manca la marca temporale: la firma scade con il certificato | `signature-check.py` |
| `GATEKEEPER_NOT_CHECKED` | avviso | `spctl` giudica solo un `.app` | `signature-check.py` |
| `INSTALL_FAILED` | `fail` | passo del ciclo fallito, o percorso non creato | `installer-test.py` |
| `VERIFY_PROVES_NOTHING` | `fail` | la verifica riesce anche prima del passo che deve provare | `installer-test.py` |
| `INSTALL_LEFTOVERS` | `fail` | percorsi rimasti dopo la disinstallazione | `installer-test.py` |
| `ENVIRONMENT_NOT_DISPOSABLE` | `not_run` | l'ambiente non è dichiarato usa e getta, o lancia un agente (`CLAUDECODE`): nulla è stato avviato | `installer-test.py` |
| `ENVIRONMENT_NOT_CLEAN` | `not_run` | un percorso di `paths` esiste già prima di installare | `installer-test.py` |
| `UPDATE_NOT_TESTED` | `not_run` | aggiornamento non dichiarato | `installer-test.py` |
| `RESTART_REQUIRED` | avviso | l'installer chiede di riavviare | `installer-test.py` |

**Specialisti: pagine web e server propri**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `CWV_POOR` | `fail`; avviso se è il laboratorio e il dato reale è buono | misura oltre la soglia "buona" | `cwv-check.py` |
| `CWV_NOT_MEASURED` | `not_run` | manca una misura, un dispositivo o una pagina critica | `cwv-check.py` |
| `STRUCTURED_DATA_INVALID` | `fail`; avviso se manca solo ciò che serve alle pagine dove si compra | JSON-LD illeggibile, proprietà o formato sbagliati | `structured-data-check.py` |
| `STRUCTURED_DATA_MISSING` | `not_run` | nessun JSON-LD nella pagina indicata | `structured-data-check.py` |
| `TYPE_NOT_CHECKED` | avviso | tipo che lo script non conosce | `structured-data-check.py` |
| `CHECK_MODE_FAILED` | `fail` | server non raggiunto, compito fallito, o cartella cambiata durante la prova | `config-check.py` |
| `CHECK_MODE_BYPASS` | avviso | compito che gira davvero anche in prova; l'elenco non è mai completo | `config-check.py` |
| `TASKS_NOT_CHECKED` | avviso | compiti saltati, errori ignorati o recuperati, parti senza server, server senza un esito | `config-check.py` |
| `CERT_EXPIRED`, `CERT_EXPIRING`, `CERT_NOT_YET_VALID`, `CERT_NAME_MISMATCH` | `fail` | scadenza e nome del certificato | `cert-check.py` |
| `CERT_USAGE_INVALID` | `fail` | il certificato non è per un server | `cert-check.py` |
| `CERT_ALGORITHM` | `fail`; avviso se il tipo non è riconosciuto | chiave RSA sotto 2048 bit, firma SHA-1 o MD5 | `cert-check.py` |
| `CERT_CHAIN_INVALID` | `fail`; `not_run` se manca solo una radice nota | catena incompleta o sbagliata | `cert-check.py` |
| `PRIVATE_KEY_FOUND` | `fail` | chiave privata nel file: non viene letta né mostrata | `cert-check.py` |
| `UNEXPECTED_OPEN_PORT`, `EXPECTED_PORT_CLOSED` | `fail` | porte diverse da quelle attese | `ports-check.py` |
| `SCAN_INCOMPLETE` | `not_run`; avviso per UDP o per una sola versione di IP | porte o server che il rilievo non copre | `ports-check.py` |

Hanno qui un emittente in più: `PLAINTEXT_SECRET`, `LINT_ERROR` e `NO_CHECKS_CONFIGURED` (`config-check.py`); `NOT_ENOUGH_DATA` (`config-check.py`, `cwv-check.py`); `NO_FILES` e `FILE_SKIPPED` (`config-check.py`, `structured-data-check.py`); `ENV_NOT_READY` e `TARGET_NOT_ALLOWED` (`cert-check.py`).

**Posta**

| Codice | Severità / stato | Significato | Chi lo emette |
|---|---|---|---|
| `PST_TOOL_MISSING` | avviso, `not_run` | manca `readpst` per i file `.pst` | `mail-ingest.py` |
| `DATE_ESTIMATED` | avviso | data mancante o senza fuso orario | `mail-ingest.py` |
| `MESSAGE_ID_REUSED` | avviso | stesso Message-ID per messaggi diversi: tenuti entrambi | `mail-ingest.py` |
| `DUPLICATE_DIFFERS` | avviso | copie dello stesso messaggio con testo o allegati diversi | `mail-ingest.py` |
| `MBOX_SEPARATOR_SUSPECT` | avviso | due messaggi di un mbox possono essere rimasti uniti | `mail-ingest.py` |
| `OUT_OF_PERIOD` | avviso | messaggi già in archivio fuori dal periodo chiesto | `mail-ingest.py` |
| `DELETED_MESSAGES` | avviso | messaggi cancellati nel programma ma ancora nel file | `mail-ingest.py` |
| `READ_INCOMPLETE` | avviso; rilievo in `mail-summary-check.py` | lettura interrotta: rilanciare `mail-ingest.py` | `mail-thread.py`, `mail-summary-draft.py`, `mail-summary-check.py` |
| `REFERENCE_CYCLE` | avviso | riferimenti circolari tra messaggi: vale l'ordine delle date | `mail-thread.py` |
| `REMOVED_TEXT_UNMATCHED` | avviso | testo tolto che non compare in un messaggio precedente: resta visibile in `testo/` | `mail-clean.py` |
| `TEXT_NOT_CLEANED` | avviso | messaggi non ancora puliti | `mail-items.py` |
| `MESSAGES_NOT_THREADED` | avviso; rilievo in `mail-summary-check.py` | messaggi fuori da ogni thread | `mail-clean.py`, `mail-summary-check.py` |
| `SUMMARY_DATA_MISMATCH` | rilievo | riepilogo diverso dai dati dell'archivio | `mail-summary-check.py` |
| `POINT_MISMATCH` | rilievo | punto ripetuto, inesistente o con stato diverso | `mail-summary-check.py` |
| `WARNING_NOT_DECLARED` | rilievo | avviso dell'archivio assente dal riepilogo | `mail-summary-check.py` |
| `NO_THREAD_SHOWN` | avviso | il riepilogo esclude tutti i thread | `mail-summary-check.py` |
| `THREAD_CHANGED` | avviso | thread nuovi o cambiati dall'ultimo riepilogo in regola | `mail-summary-draft.py` |
| `THREAD_NOT_REVIEWED` | rilievo | thread nuovi o cambiati non ancora dichiarati riletti con `--reviewed` | `mail-summary-check.py` |
| `THREAD_WITHOUT_POINTS` | avviso | thread mostrato nel riepilogo senza punti né sintesi; va dichiarato anche negli Avvisi | `mail-summary-draft.py`, `mail-summary-check.py` |

`import-rules.py` riusa `PARSER_MISSING`, `FILE_SKIPPED`, `SYMLINK_SKIPPED`, `IMPORTS_NOT_CHECKED`, `NO_FILES`, `CONFIG_INVALID` e `DETAILS_TRUNCATED`; gli script che usano git riusano `GIT_MISSING`, `GIT_FAILED`, `BASE_INVALID` e i codici `TOOL_*`.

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
    {"agent": "SecuritySAST", "task": "W03-review", "task_type": "review", "priority": 2, "depends_on": ["W03-T01", "W03-T02"], "reason": "tabella revisori: qualsiasi codice", "signals": {}, "seq": 13}
  ],
  "done": [
    {"agent": "WavePlanner", "task": "piano", "status": "DONE", "model": "opus", "started": "2026-10-17T20:15:00+02:00", "finished": "2026-10-17T20:40:00+02:00"}
  ],
  "cancelled": [
    {"agent": "Localization", "task": "W03-review", "reason": "nessun testo per l'utente", "cancelled": "2026-10-17T21:02:00+02:00"}
  ],
  "next_seq": 14
}
```

- `priority`: 1 = percorso critico, 2 = sicurezza e correttezza, 3 = qualità e prestazioni, 4 = documentazione, lezioni, diario.
- `scheduler.py next` restituisce gli agenti da avviare ora: dipendenze soddisfatte, posti liberi, priorità più alta prima, a parità l'ordine di inserimento. Per ognuno chiama `model-select.py` e restituisce anche il modello da usare. È un'anteprima: non scrive nulla.
- `scheduler.py start --agent <A> --task <T>` sceglie il modello, registra il `MSEL` e avvia in un solo comando; restituisce `model` e `model_selection`. Dopo un'escalation decisa con `model-select.py select` si passano `--model <M> --selection <MSEL>`; `--selection` richiede `--model`.
- `scheduler.py done` chiude un compito attivo con `DONE`, `DONE_WITH_CONCERNS`, `NEEDS_CONTEXT`, `BLOCKED` o `error`. Solo i primi due soddisfano le dipendenze.
- `scheduler.py cancel --agent <A> --task <T> --reason <motivo>` toglie una voce dalla coda e la registra in `cancelled`; avvisa se altri compiti in coda non potranno più partire (`DEPENDENTS_BLOCKED`). Un compito attivo non si annulla: si chiude con `done --status error`.
- La stessa coppia agente e compito non può essere due volte in coda o attiva (`ALREADY_ACTIVE`); un ciclo in coda dà `DEPENDENCY_CYCLE`.
- Se esiste `stato/supervisione/halt.json`, `next` restituisce un elenco vuoto con l'avviso `FLOW_HALTED` e `start` fallisce.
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
  semgrep_rules: [config/semgrep/regole.yml]         # facoltativo: file di regole locali
  k6_script: tests/carico/ordini.js                  # facoltativo: script di carico
  cosign:                                            # facoltativo: firme da verificare
    - {artifact: dist/app.tar.gz, signature: dist/app.sig, key: chiavi/cosign.pub}
  migrations:                                        # facoltativo: prova delle migrazioni
    apply: [alembic, upgrade, head]
    rollback: [alembic, downgrade, "-1"]
  e2e:                                               # facoltativo: suite end-to-end
    ordini: [pytest, tests/integration, "--junitxml={report}"]
architecture:                        # facoltativo: strati, dall'alto al basso
  layers:
    - {name: api, globs: ["src/api/**"]}
    - {name: servizi, globs: ["src/servizi/**"]}
    - {name: dati, globs: ["src/dati/**"]}
  terraform: {staging: infra/ambienti/staging, production: infra/ambienti/produzione}   # facoltativo: cartella per ambiente
  restore:                                           # facoltativo: prova di ripristino in staging
    command: [scripts/ripristina.sh]
    verify: [scripts/verifica.sh]
  pipelines:                                         # facoltativo: classificazione confermata dall'utente
    ".github/workflows/rilascio.yml": {production: [deploy-prod], other: [test, build]}
  pipeline_dryrun: {gitlab: [glab, ci, lint, "{file}"]}                                 # facoltativo: solo forme note
  kubeconform: {schemas: strumenti/schemi-k8s, version: "1.31.0"}                       # facoltativo; o network: true
ai:                                  # facoltativo: componenti che usano un modello di AI
  max_total_cost: 10.00              # tetto di spesa di tutte le esecuzioni insieme, lo sceglie l'utente; senza, eval-run.py non chiama nulla
  max_run_cost: 2.00                 # facoltativo: tetto di una sola esecuzione, non oltre quello totale
  eval_repeat: 3                     # da 2 a 20
  prices: {currency: EUR, date: 2026-12-20, models: {nome-modello: {input_per_million: 3, output_per_million: 15}}}
  evals:
    rimborsi: {command: [node, evals/rimborsi.js], set: evals/rimborsi.yaml, model: nome-modello, timeout_s: 60}
desktop:                             # facoltativo: applicazione installata
  signer:                            # il firmatario atteso, per intero
    windows: "CN=Acme S.r.l., O=Acme S.r.l., L=Milano, S=Milano, C=IT"
    macos: "Developer ID Application: Acme S.r.l. (AB12CD34EF)"
  installer:                         # per sistema: windows, macos, linux
    windows:
      install: [msiexec, /i, 'dist\ordini-1.4.0.msi', /qn, /norestart]
      verify: [powershell, -NoProfile, -ExecutionPolicy, Bypass, -File, 'ci\verifica.ps1', "1.4.0"]
      update: [msiexec, /i, 'dist\ordini-1.5.0.msi', /qn, /norestart]
      verify_update: [powershell, -NoProfile, -ExecutionPolicy, Bypass, -File, 'ci\verifica.ps1', "1.5.0"]
      uninstall: [msiexec, /x, 'dist\ordini-1.5.0.msi', /qn, /norestart]
      paths: ["%ProgramFiles%/Ordini"]
onprem:                              # facoltativo: configurazione dei server propri, per ambiente
  ansible:
    staging: {folder: infra/ansible, playbook: site.yml, inventory: inventari/staging.ini}
  dsc:
    staging: {folder: infra/dsc/staging}
release:                             # facoltativo; `signer` serve per rilasciare
  non_production: [demo]             # ambienti che l'utente dichiara non di produzione
  platforms: [linux/amd64]           # solo per le immagini: ognuna vuole i suoi controlli
  signer: {identity: "https://github.com/acme/app/.github/workflows/release.yml@refs/tags/v{version}", issuer: "https://token.actions.githubusercontent.com"}
environment:                         # facoltativo: versioni attese da env-doctor.py
  versions: {python: "3.12", node: 22}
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

`flow-profile.py init` crea `project.yaml`, `profiles.yaml`, `routing.yaml` e `models.yaml`; non sovrascrive mai un file esistente (`CONFIG_EXISTS`).

**Controlli (`checks`)**

| Livello | Forma | Strumenti noti | Tempo massimo |
|---|---|---|---|
| `level1` (un file) | mappa linguaggio → elenco | `ruff-format`, `ruff`, `prettier`, `eslint` | 25 s |
| `level2` (un modulo) | mappa linguaggio → elenco | `pytest-module`, `mypy`, `vitest-module`, `tsc` | 300 s |
| `level3` (una wave) | elenco | `pytest`, `vitest`, `semgrep`, `gitleaks`, `osv-scanner`, `openapi-lint` | 1800 s |
| `level4` (un ambiente) | elenco | `zap-baseline`, `k6`, `syft`, `cosign` | 1800 s |

- I linguaggi sono `python`, `typescript` e `javascript`. I controlli non riscrivono mai i file.
- Oltre agli strumenti noti è ammessa una voce propria `{name, command}`: `command` è una lista di argomenti, mai una riga di shell (`cmd` è un sinonimo; non si usano insieme).
- Segnaposto della voce propria: `"{file}"` al livello 1, dove è obbligatorio; `"{files}"` ai livelli 2 e 3 e `"{url}"` al livello 4, facoltativi, al massimo uno per comando e mai come primo elemento.
- `name` ha al massimo 64 caratteri tra lettere, cifre, `.`, `_` e `-`; al livello 3 è univoco, perché dà il nome al file di esito (5.6).
- `tools.<nome>` (facoltativo, al primo livello del file) sostituisce il programma di uno strumento noto, es. `mypy: [python, -m, mypy]`. Un testo solo è il programma intero, spazi compresi; ogni altra forma è `CONFIG_INVALID`.
- Al livello 1 vale una forma più semplice: solo `command` (`cmd` dà `CONFIG_INVALID`), con `"{file}"` presente almeno una volta; `name` è un testo non vuoto qualsiasi e `tools.<nome>` non si applica. I limiti su `cmd`, nome e segnaposto valgono dal livello 2.
- `semgrep_rules` elenca file di regole dentro il progetto; con le regole provate del catalogo sono al massimo 200 file.
- `architecture.layers` elenca gli strati dall'alto al basso: uno strato importa solo sé stesso e quelli dopo di lui (`import-rules.py`). Da 2 a 20 strati `{name, globs}`, con nomi diversi di al massimo 64 caratteri; da 1 a 10 globs per strato e al massimo 50 in tutto. Un glob è relativo alla radice, usa `/`, ha al massimo 200 caratteri e 3 caratteri jolly (`**` al massimo due volte), senza `{}`, `[]`, `.` o `..`; altrimenti `CONFIG_INVALID`. Senza la chiave si controllano solo i cicli.
- `k6_script` è un percorso nel progetto; lo script riceve l'indirizzo nella variabile `AVT_TARGET_URL`.
- `cosign` elenca al massimo 100 terne `{artifact, signature, key}` di percorsi nel progetto.
- `migrations` ha un solo comando per `apply` e uno per `rollback`, entrambi obbligatori, come liste di argomenti. Il comando riceve il nome dell'ambiente nella variabile `AVT_TARGET`: indirizzo e credenziali del database li legge dalla propria configurazione, mai da `project.yaml`.
- `e2e` associa il nome di una suite a un comando, come lista di argomenti. `{url}` diventa l'indirizzo controllato dell'ambiente e `{report}` un file temporaneo in cui il comando scrive i risultati JUnit; senza `{report}` l'esito è `not_run` (`NO_TEST_REPORT`). Il comando riceve anche `AVT_TARGET` e `AVT_TARGET_URL`, e non può nominare l'host di produzione. I risultati, senza l'uscita dei test, restano in `stato/e2e/<suite>.xml`.
- `tools.zap-baseline` e `tools.zap-full` devono finire con `zap-baseline.py` e `zap-full-scan.py`: un'opzione in coda cambierebbe il bersaglio (`CONFIG_INVALID`). `zap-full` non è uno strumento di `level4`: lo usa solo `zap-run.py --mode full`, con approvazione e un tempo massimo di 4 ore.
- `environment.versions` associa uno strumento alla versione attesa, testo o intero. Un decimale è rifiutato, perché YAML legge `3.10` come 3.1: si scrive `"3.10"`.
- Un livello senza strumenti dà `not_run` con `NO_CHECKS_CONFIGURED`.

- `terraform` associa a ogni ambiente la sua cartella; due ambienti con la stessa cartella o lo stesso stato danno `CONFIG_INVALID`.
- `restore` ha due liste di argomenti: il ripristino e la verifica. Ricevono il backup in `AVT_BACKUP`.
- `pipelines` elenca i lavori di ogni file: un lavoro in nessuna lista è `JOB_NOT_CLASSIFIED`. Un `pass` vale quanto la classificazione, che conferma l'utente.
- `release.non_production`: nel dubbio un ambiente è di produzione. Non lo sono solo i nomi noti (`dev`, `test`, `qa`, `staging`, `preprod`, `local` e simili) e quelli elencati qui dall'utente; lo è comunque chi ha lo stesso indirizzo di una produzione. L'ambiente delle prove di rilascio si chiama `staging`. La stessa regola vale per rilasci, piani Terraform, prove di carico, di ripristino e di migrazione.
- `release.platforms`: `sbom` e `sbom-scan` di un'immagine devono essere `pass` per ognuna. `release.signer`: l'unica identità di cui il gate accetta la firma, confrontata per intero; `{version}` è il solo segnaposto. Li decide l'utente.
- `porting.modules.<nome>`: `{old, new, sources, compare_stderr, timeout_s}`. `old` e `new` sono liste di argomenti, mai una riga di shell, e girano nella radice: l'ingresso arriva su stdin e si confrontano stdout e codice d'uscita. `sources: {old: [...], new: [...]}` elenca il codice di ogni lato, con almeno una voce ciascuno: se cambia, i risultati sono vecchi (`RESULT_STALE`). Il confronto si può fare anche senza, ma il gate della wave non lo accetta. `compare_stderr` vale `false`, `timeout_s` 10 (al massimo 600). I comandi sono eseguiti: li scrive il manager, mai un agente di porting.
- `ai` (`eval-run.py`): `command` riceve un caso su stdin e risponde in JSON con i token consumati; `set` è il file dei casi; il modello deve avere un prezzo in `prices`, con la data in cui è stato letto. `max_total_cost` vale per tutte le esecuzioni insieme: ogni chiamata si scrive prima di partire in `avt/ai-spesa.jsonl`, nella cartella comune di git, e una mai chiusa conta il suo costo massimo. Lì il registro non si versiona ed è lo stesso per tutti i rami e i worktree; un altro clone ha un conto suo. `max_run_cost` ferma prima una singola esecuzione. Una chiave ripetuta in `project.yaml` ferma `eval-run.py`: di due tetti varrebbe l'ultimo. Formato dei casi nella skill `ai-integration`.
- `desktop.installer` (`installer-test.py`): i comandi sono liste di argomenti; le variabili d'ambiente si espandono solo in `paths` e nel nome del programma. `update` e `verify_update` stanno insieme; ogni verifica deve fallire prima del suo passo, o non prova nulla. Niente parte se l'ambiente non è dichiarato usa e getta (7.3).
- `onprem` (`config-check.py`): `playbook` e `inventory` sono relativi a `folder`. `lint` non si collega ai server; `check` chiede sempre un'`action` con la riga che stampa, legata all'impronta della cartella e del programma che parte. Se riesce restituisce `apply_command`, che non lancia: per applicare serve un altro sì, con la riga `config apply:` e la finestra, valido una volta sola (`approval.py check --once`).

**Bersaglio del livello 4 (`--target`)**: è il nome di una voce di `environments`. È rifiutato con `TARGET_NOT_ALLOWED` se:
- si chiama `production` o ha lo stesso host e la stessa porta della produzione (80 e 443 valgono come una sola; gli indirizzi locali valgono come un solo host; un IPv6 che contiene un IPv4 vale come quell'IPv4), oppure l'indirizzo della produzione non è leggibile;
- schema, host e porta non compaiono in `dast_allowlist`;
- l'indirizzo non è `http` o `https`, contiene credenziali, spazi o `\`, oppure ha un host con `%`, non ASCII (si scrive in forma `xn--`) o un IPv4 non valido.

Il controllo confronta gli indirizzi scritti nel file, senza interrogare il DNS.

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
          - parallel: [FeatureResearch]
            optional: true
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
          - parallel: [IaCArchitect]
            optional: true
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
          - [BestPracticeIdiomatic]                      # foglio delle buone pratiche della wave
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
          - parallel: [InfrastructureProvisioning, OnPremInfrastructure, ContainerOrchestration]
            optional: true
          - [SupplyChainSecurity]
          - [DeploymentOrchestrator]                     # staging; la produzione è il task rilascio-produzione
          - [DynamicSecurityTesting]
          - parallel: [PlaywrightTest]
            when: "smoke_tests_requested"
          - [ObservabilitySRE]
          - parallel: [CloudCostFinOps]
            when: "stack.cloud != none"
          - [DecisionScribe]
        gate: approval                                   # prima della produzione
  # feature, fix, port, release, review, browser, business, studio, ingest-docs: stessa struttura (vedi 7.2-7.10 del documento principale)
```

`flow-profile.py <flusso>` restituisce questa struttura risolta (condizioni `when` valutate sulla configurazione del progetto). `phase-gate.py <fase>` verifica la condizione di `gate`.

**Fasi e passi**
- Una fase ha le chiavi `id`, `lead`, `steps`, `gate`, `gate_when`, `per_wave`. `gate` vale `approval`, `notification`, `wave_exit` o `none` (`null` equivale a `none`).
- Un passo è un elenco di agenti oppure una mappa con `parallel` o `developers_from_plan`, e in più `instances`, `optional`, `when`, `priority`, `plus_routing`. `plus_routing` richiede `parallel`, che può essere vuoto.

**Condizioni (`when`, `gate_when`)**
- Forme: `<nome> == <valore>`, `<nome> != <valore>`, `<nome>` (vero se vale `true`, `yes`, `1`, `si` o `sì`).
- `<nome>` è un percorso di `project.yaml` (es. `stack.cloud`; se manca vale `none`) o un fatto di runtime passato con `--fact <nome>=<valore>`: `wave`, `smoke_tests_requested`, `architecture_changed`, `browser_tests_requested`. Ogni altra forma dà `CONDITION_INVALID`.
- `when` falso: il passo passa in `skipped`. Fatto non fornito: il passo resta, marcato `runtime`.
- `gate_when` falso: il gate della fase diventa `none`. Fatto non fornito: il gate resta. Esempio: in `feature` la fase `architettura` chiede l'approvazione solo con `architecture_changed`.

**Flusso in corso (`stato/flusso.json`)**: lo scrive solo `flow-profile.py <flusso> --record`; senza `--record` il comando è di sola lettura. Un fatto scoperto dopo si aggiunge con `flow-profile.py fact`: `fact_log` ne conserva la storia (`{name, value, previous, at, by, reason}`). Un fatto non toglie mai l'approvazione di una fase (`FACT_CONFLICT`). Una nuova registrazione rifiuta con lavori attivi (`FLOW_OPEN`) o un fermo (`FLOW_HALTED`); con lavori in coda o approvazioni di fase aperte vuole `--restart "<motivo>"`, che annulla la coda. `previous` conserva le ultime 20 esecuzioni chiuse senza nulla di aperto e le ultime 40 abbandonate (`{flow, started, ended, reason, open}`, più `reported` quando un audit scritto le ha riportate); `previous_lost` conta quelle mai riportate che non ci stanno più. Se `flusso.json` manca ma lo stato ha lavori di fase o di wave o approvazioni di fase, vale come illeggibile; `last_msel` è il numero dell'ultima `MSEL` già esistente alla registrazione.

```json
{
  "schema_version": 1,
  "flow": "feature",
  "recorded": "2026-10-17T18:00:00+02:00",
  "facts": {"architecture_changed": "false"},
  "resolved": {"id": "feature", "phases": [], "skipped": []}
}
```

`recorded` è l'inizio dell'esecuzione corrente: `phase-gate.py` conta solo i lavori chiusi e le approvazioni da quel momento in poi. Un passo è chiuso se in `done` (sezione 8) c'è l'agente con esito `DONE` o `DONE_WITH_CONCERNS` e compito uguale alla fase (o della wave, con `--wave`), oppure se un ruling attivo lo salta. I passi `optional`, `runtime` o decisi dal piano non sono richiesti.

**Profili installati**: `new-project`, `feature`, `fix`, `review`, `release`, `port`, `ingest-docs`; un altro nome dà `FLOW_UNKNOWN`. Un flusso che manca nel `profiles.yaml` del progetto si legge dal modello del plugin.

**Agenti non installati**: un agente presente nel profilo ma non installato si dichiara all'utente e si salta con un ruling il cui `subject` è `salto:<fase>:<Agente>`. Non si sostituisce con un altro agente in silenzio.

---

## 11. Tabella dei revisori (`config/routing.yaml`)

```yaml
schema_version: 1
rules:
  - match: {any_code: true}
    reviewers: [BestPracticeIdiomatic, TestingRegression, SecuritySAST]
  - match: {algorithmic_change: true, tags: [algorithm]}  # tag: task marcati dal WavePlanner
    reviewers: [InductionAlgorithmic]
  - match: {content_patterns: ["async ", "await ", "Thread", "Lock", "goroutine", "synchronized", "go func", "chan ", "sync.Mutex", "sync.RWMutex", "sync.WaitGroup"]}
    reviewers: [ResourceConcurrency]
  - match: {globs: ["**/*.sql", "**/migrations/**", "**/alembic/**", "**/models.py", "**/*.prisma"], content_patterns: [".objects.", "session.query(", "session.execute(", "createQueryBuilder("]}
    reviewers: [DatabaseOptimizer]
  - match: {globs: ["**/*.html", "**/*.jsx", "**/*.tsx", "**/*.vue", "**/*.svelte", "**/*.css", "**/*.scss"]}
    reviewers: [AccessibilityUX, Localization]
    optional_reviewers: [PlaywrightTest]                 # solo se i test browser sono richiesti
  - match: {globs: ["**/locales/**", "**/locale/**", "**/i18n/**", "**/lang/**", "**/translations/**", "**/messages/**", "**/*.arb", "**/*.po"]}
    reviewers: [Localization]
  - match: {globs: ["**/package.json", "**/package-lock.json", "**/pyproject.toml", "**/uv.lock", "**/poetry.lock", "**/requirements*.txt", "**/pom.xml", "**/build.gradle*", "**/*.csproj", "**/Cargo.toml", "**/Cargo.lock", "**/go.mod", "**/go.sum"]}
    before: [DependencyManager]
    reviewers: [KnowledgeSecurity, IntegrationDependencies]
  - match: {content_patterns: ["requests.", "httpx.", "fetch(", "axios", "grpc"]}
    reviewers: [IntegrationDependencies]
  - match: {content_patterns: ["json.", "protobuf", "avro", "encode(", "decode(", "struct.pack"]}
    reviewers: [DataEncodingFormat]
  - match: {content_patterns: ["ctypes", "cffi", "wasm", "WebAssembly.", "JNI", "System.loadLibrary", "import \"C\"", "extern \"C\"", "extern \"system\"", "#[no_mangle]", "pyo3", "#[pyfunction]", "#[pymodule]", "pybind11", "napi", "Napi::", "node_api.h", "DllImport", "LibraryImport"]}
    reviewers: [LanguageInteroperability]
  - match: {globs: [".github/workflows/**", ".gitlab-ci.yml", "azure-pipelines.yml", "**/Dockerfile", "**/Dockerfile.*", "**/Containerfile", "**/*.tf", "**/k8s/**", "**/helm/**", "**/ansible/**", "**/dsc/**", "**/playbooks/**", "**/roles/*/tasks/**"]}
    reviewers: [CICDRelease]
  - match: {globs: ["**/prompts/**", "**/*.prompt"]}     # un prompt è codice, anche in un file .md
    reviewers: [SecuritySAST, TestingRegression]
  - match: {tags: [pii, payments]}                       # tag assegnati in architettura ai componenti
    reviewers: [ComplianceRegulatory]
  - match: {tags: [hot_path], requirements_category: [prestazioni]}
    reviewers: [PerformanceProfiling]
  - match: {new_modules: true}
    reviewers: [ArchitectureDesignPattern]
  - match: {public_api_changed: true}
    reviewers: [DocAPIContract]
  - match:
      deprecated_apis: true
      tags: [deprecated_use]                             # test o compilatore segnalano un'API deprecata
      content_patterns: ["utcnow(", "utcfromtimestamp(", "pkg_resources", "distutils", "new Buffer(", "componentWillMount", "componentWillReceiveProps", "componentWillUpdate", "ReactDOM.render(", "findDOMNode", "new Integer(", "ioutil."]
    reviewers: [LegacyModernization]
```

`route-reviewers.py --diff <file>` applica le regole, unisce e ordina per priorità (2 per sicurezza e correttezza, 3 per il resto). I pattern di contenuto si applicano solo alle righe aggiunte (una riga modificata compare nel diff anche come aggiunta).

Una regola ha le chiavi `match`, `reviewers`, `before`, `optional_reviewers`; una chiave o un agente sconosciuto dà `ROUTING_INVALID`. Le chiavi di `match` sono alternative: ne basta una.

| Chiave | Scatta quando |
|---|---|
| `any_code` | c'è un file non eliminato e non binario che non sia documentazione, immagine, PDF o CSV |
| `content_patterns` | una riga aggiunta contiene uno dei testi (letterali, non espressioni regolari) |
| `globs` | un percorso toccato corrisponde a uno dei modelli |
| `tags` | uno dei tag è passato con `--tags` |
| `requirements_category` | una delle categorie è passata con `--req-categories` |
| `new_modules` | è aggiunto un file `__init__.py`, `index.ts`, `index.js`, `mod.rs`, `go.mod`, `package.json`, `pyproject.toml` o `Cargo.toml` |
| `public_api_changed` | fuori dai test cambia una riga che inizia con `def <lettera>`, `class <Maiuscola>`, `export ` o `public `, oppure è toccato un file `**/openapi*` o di `progetto/contratti/` |
| `deprecated_apis` | una riga aggiunta contiene `deprecat`, senza distinguere maiuscole, fuori dai file di documentazione, immagine, PDF o CSV |
| `algorithmic_change` | le righe aggiunte in un file di codice, esclusi test e dati, mostrano cicli annidati, un ciclo senza limite noto, una ricerca o un ordinamento dentro un ciclo, ricorsione o strutture come `heapq`. È un'euristica: nel dubbio scatta, anche con una riga oltre 2000 caratteri. |

Tag del task, oltre a quelli dei componenti: `algorithm` (scheda del task, `WavePlanner`) e `deprecated_use` (avviso di deprecazione da test o compilatore).

- Un percorso illeggibile nel diff vale come corrispondenza: nel dubbio il revisore entra.
- `before` elenca gli agenti da eseguire prima dei revisori.
- `optional_reviewers` entra solo con `--browser-tests`; altrimenti è restituito a parte in `optional`.
- Priorità 2: agenti di sicurezza, `TestingRegression`, `ResourceConcurrency`, `InductionAlgorithmic`, `IntegrationDependencies`, `DataEncodingFormat`, `ComplianceRegulatory`, `E2EQuality`. Priorità 3: gli altri. A parità vale l'ordine delle regole.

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

File generale: `~/.claude/team-memory/calibrazione/parametri.yaml`. Il progetto può sovrascrivere singoli parametri in `.team-memory/calibrazione/parametri.yaml`. Ogni profilo (`cloud`, `local`, `hybrid`) ha una sezione propria; i valori non presenti in un profilo si ereditano da `cloud`. Il profilo `hybrid` parte anche dalle sovrascritture di `local` (12.2).

Nel file i parametri stanno sotto il profilo; `value` ha lo stesso tipo del valore iniziale:

```yaml
profiles:
  cloud:
    wave.max_tasks:
      value: 4
  local: {}
  hybrid: {}
```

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
| `findings.near_line_distance` | 3 | 0 | 10 | no |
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
| `requirements.duplicate_threshold` | 0.80 | 0.60 | 0.95 | no |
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
| `frontend.bundle_max_kb` | 300 | 50 | 2000 | no |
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

**Costanti non calibrabili** (fissate nel codice, `calibrate.py` non le tocca):
- lunghezza massima dei messaggi all'utente: approvazione 300 parole, notifica 200, stato 400;
- pagina considerata vuota nel controllo di completezza: meno di 20 caratteri diversi dallo spazio;
- categorie `NFR` sempre richieste: prestazioni, sicurezza, disponibilità, usabilità, manutenibilità;
- categorie `NFR` aggiunte dai tag: `pii` → privacy, conformità; `payments` → sicurezza, conformità, disponibilità; `security` → sicurezza; `hot_path` → prestazioni; `ui` → accessibilità, usabilità; `porting` → portabilità;
- tetti di lettura e di uscita della sezione 7.3.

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
  RequirementsElicitation: {min: sonnet, default: opus,   max: opus}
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
  # … i revisori hanno le gamme del file 06, sezione 3.2; gli altri quelle della riga "Modelli" della loro scheda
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

`parse_warnings` riporta problemi come codifica non dichiarata, allegato illeggibile, data mancante. Un messaggio con lo stesso `sha256`, o con lo stesso `message_id` e lo stesso contenuto, non viene duplicato; `merged_sha256` elenca le copie unite. Una copia non identica con testo o allegati diversi, o con messaggi inoltrati (`forwards: true`), resta una riga a parte con `duplicate_differs`: non sostituisce mai quella già letta. Un messaggio XML dentro un altro non si legge a parte (`FILE_SKIPPED`, esito `not_run`).

Altri campi: `body_original` (testo intero, da cui la pulizia si può ripetere), `body_removed` (testo tolto), `body_unmatched` (testo tolto che non compare in un messaggio precedente), `forwarded_in`, `fingerprint`.

Accanto ai messaggi l'archivio contiene `archivio.json` (stato della lettura: `complete`, `unread`, `outside_period`, `ignored_files`, `suspect_separators`, `resumable`), `note.jsonl` (temi, sintesi, azioni e avvisi in più, esclusioni: 16.4), `testo/` (il testo leggibile di ogni thread) e `riepilogo.stato.json` (i thread dell'ultimo riepilogo in regola).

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

Altri campi: `parents` (messaggio a cui risponde ognuno), `branches`, `related` (thread forse collegati), `missing_references` (messaggi citati e assenti).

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

Struttura fissa, generata da `mail-summary-draft.py` e controllata da `mail-summary-check.py`, che lo ricalcola e lo confronta riga per riga. Non si modifica a mano: la prosa dell'agente sta in `note.jsonl`, una nota per riga con `kind` `themes`, `synthesis`, `action`, `warning`, `only` o `excluded` (formato nella skill `mail-analysis`). Dopo una nuova lettura i thread cambiati vanno riletti e dichiarati con `--reviewed`.
1. **Panoramica**: periodo, numero di messaggi e thread, partecipanti principali, temi.
2. **Punti aperti di tutto l'archivio**, ordinati per scadenza, con responsabile.
3. **Per ogni thread**: titolo, periodo, partecipanti, metodo di ricostruzione; *Punti chiave*; *Punti aperti*; *Punti chiusi*; *Azioni* (chi, cosa, entro quando); *Allegati citati*. Ogni punto riporta le citazioni ai messaggi, es. `[MSG-0042 · 14/09/2026 · Anna R.]`.
4. **Avvisi**: thread ricostruiti per euristica, messaggi illeggibili, formati non letti (`not_run`).
