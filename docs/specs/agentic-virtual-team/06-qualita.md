# Agentic Virtual Team — 06. Gruppo Qualità

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Riferimenti:** documento principale (sezioni 4.6, 6.4, 7.1 Fasi 4-5, 9.6, 13.3, 17.11) · spec v4.1.0 (§2 QSI, §4 catalogo dei 24 agenti) · formati e configurazione (`00-formati-e-configurazione.md`, rilievi in 3.9, tabella dei revisori in 11)
**Plugin:** `agentic-virtual-team` (agenti nuovi) · `agentic-virtual-team-review` (24 revisori esistenti)

Agenti di questo file:
- **Nuovi**: `E2EQuality`, `PlaywrightTest`, `AcceptanceTraceability`, `DynamicSecurityTesting`, `TestData`.
- **Pool dei 24 agenti esistenti** (v4.1.0): schede sintetiche, con il protocollo comune della revisione.

Coordinati da `QualityLead` (file 01). `ContextKnowledge` e `ModelBudgetMeta`, pur appartenendo al pool, sono descritti nei file 02 e 01.

---

## 1. Principi del gruppo

1. **Prima il codice, poi sicurezza e bug hunting.** Le revisioni di sicurezza e la ricerca di bug di una wave partono solo a codice della wave completato [decisione dell'utente].
2. **Solo i revisori che servono.** La tabella dei revisori (`routing.yaml`) decide chi parte; nessun revisore senza motivo.
3. **Prima gli strumenti, poi il giudizio.** Ogni revisore esegue i propri strumenti deterministici prima dell'analisi del modello.
4. **Nessun rilievo senza prova.** Ogni rilievo ha file, riga ed evidenza; `findings.py validate` rifiuta gli altri.
5. **Il revisore non corregge.** Segnala; la correzione la fa l'implementatore nel ciclo di correzione.
6. **Nessun test dinamico in produzione.**

---

## 2. Schede degli agenti nuovi

### 2.1 `E2EQuality`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Qualità / `QualityLead` |
| **Scopo** | Test di integrazione e di contratto tra servizi e scenari end-to-end non legati al browser (API, code, processi batch). |
| **Quando si attiva** | Sequenza post-codice di ogni wave con più componenti; fase di accettazione. |
| **Input** | Requisiti, architettura, contratti, dati di `TestData`. |
| **Output** | Test in `tests/integration/` e `tests/contract/`; risultati. |
| **Skill** | Precaricate: `team-protocol`, `e2e-integration-testing`, `dev-tracking`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write`, `Edit` (solo nelle cartelle dei test). `disallowedTools: Agent`. |
| **Deterministico** | `e2e-run.py`, `contract-test.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `implement_with_design`, `review`. |
| **Criteri di fine** | Ogni flusso tra componenti della wave coperto; test verdi o difetti aperti come rilievi. |
| **Limiti** | Non modifica il codice di prodotto; non usa ambienti di produzione. |

```yaml
---
name: e2e-quality
description: Writes and runs Agentic Virtual Team integration and contract tests between services and non-browser end-to-end scenarios (APIs, queues, batch jobs), reporting failures as findings. Never edits product code.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - e2e-integration-testing
  - dev-tracking
---
```

### 2.2 `PlaywrightTest`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Qualità / `QualityLead` (anche `DeliveryLead` per i test di fumo) |
| **Scopo** | Su richiesta, scrivere i test Playwright, eseguirli, analizzarne i fallimenti e mantenerli stabili. |
| **Quando si attiva** | Su richiesta dell'utente; wave che toccano l'interfaccia web quando i test browser sono richiesti; test di fumo in staging; procedure di `BrowserOperator` da trasformare in test. |
| **Input** | Requisiti con criteri di accettazione; flussi UX; applicazione in esecuzione (sviluppo o staging); procedure del browser. |
| **Output** | Test in `tests/e2e/` (o cartella del progetto), report JSON, tracce e screenshot dei fallimenti. |
| **Skill** | Precaricate: `team-protocol`, `playwright-testing`, `dev-tracking`, `coordination-board`. Su richiesta: `mcp-usage`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write`, `Edit` (solo nelle cartelle dei test). MCP: Playwright, Chrome DevTools. `disallowedTools: Agent`. |
| **Deterministico** | `pw-run.py`, `pw-flaky.py`, `pw-lint.py`, `pw-trace-summary.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `implement_with_design`; `debug` per l'analisi dei fallimenti. |
| **Criteri di fine** | Ogni criterio di accettazione con interfaccia ha un test con l'ID del requisito nel nome; `pw-lint.py` `pass`; nessun test instabile (percentuale di successo ≥ `playwright.flaky_pass_rate`). |
| **Limiti** | Mai test contro la produzione; mai credenziali reali (solo account di test del progetto); mai `waitForTimeout` come soluzione all'instabilità. |

**Workflow**
1. Esplora l'applicazione in esecuzione con Playwright MCP per conoscere ruoli ed etichette degli elementi.
2. Scrive i test: un test per criterio di accettazione, indipendenti, con dati preparati da `TestData` o dalle API di test.
3. `pw-run.py`; per ogni fallimento `pw-trace-summary.py`.
4. Classifica: **bug dell'applicazione** (rilievo `FND` con traccia) oppure **test instabile o sbagliato** (corregge il test).
5. `pw-flaky.py` sui test falliti e poi riusciti; un test sotto soglia viene stabilizzato o messo in quarantena con rilievo.
6. `pw-lint.py`; consegna.

```yaml
---
name: playwright-test
description: On request, writes, runs and stabilizes Playwright browser tests for the Agentic Virtual Team from acceptance criteria and UX flows, with role-based locators, requirement IDs in test names, trace analysis and flaky-test detection. Never tests production.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - playwright-testing
  - dev-tracking
  - coordination-board
---
```

### 2.3 `AcceptanceTraceability`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Qualità / `QualityLead` |
| **Scopo** | Verificare che ogni requisito approvato sia realizzato e testato; produrre la matrice requisito → codice → test. |
| **Quando si attiva** | Fase `accettazione`; controllo di uscita di ogni wave (per i requisiti della wave). |
| **Input** | Documento dei requisiti, test, codice, esiti dei test. |
| **Output** | `progetto/accettazione/matrice.md`; requisiti scoperti trasformati in task per `DevelopmentLead`. |
| **Skill** | Precaricate: `team-protocol`, `acceptance-traceability`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (solo la matrice). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `trace-tests.py`, `acceptance-report.py`. |
| **Modelli** | `haiku`–`sonnet`, predefinito `sonnet`. Tipi: `review`, `summarize`. |
| **Criteri di fine** | Ogni requisito `Must` coperto da almeno un test verde; requisiti scoperti con task aperto. |
| **Limiti** | Non considera coperto un requisito da un test che non ne verifica il criterio di accettazione (controllo del modello sui casi dubbi). |

```yaml
---
name: acceptance-traceability
description: Builds the Agentic Virtual Team requirement-to-code-to-test matrix from requirement IDs in tests, checks every approved requirement is implemented and passing, and turns gaps into tasks.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - acceptance-traceability
---
```

### 2.4 `DynamicSecurityTesting`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Qualità / `QualityLead` (in Fase 6 su richiesta di `DeliveryLead`) |
| **Scopo** | Test di sicurezza sull'applicazione in esecuzione (DAST), **solo** su ambienti di test autorizzati. |
| **Quando si attiva** | Fase `rilascio` in staging; su richiesta dopo modifiche a autenticazione, autorizzazione o input esterni. |
| **Input** | URL degli ambienti in `dast_allowlist`; account di test; modello delle minacce (per i test previsti). |
| **Output** | Rapporto con vulnerabilità trovate come rilievi `FND`. |
| **Skill** | Precaricate: `team-protocol`, `dynamic-security-testing`. |
| **Strumenti** | `Read`, `Glob`, `Bash`, `Write` (solo il rapporto). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `target-guard.py` (sempre prima di ogni scansione), `zap-run.py`, `dast-triage.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet` (minimo `sonnet`: agente di sicurezza). |
| **Criteri di fine** | Scansione completata sugli URL autorizzati; ogni risultato classificato. |
| **Limiti** | `target-guard.py` blocca qualsiasi URL fuori da `dast_allowlist` e qualsiasi URL di produzione; nessun test di negazione del servizio; nessuna scansione di sistemi di terzi. |

```yaml
---
name: dynamic-security-testing
description: Runs dynamic security scans (DAST) of the running Agentic Virtual Team application only against allow-listed test environments, never production, and triages results into findings.
tools: Read, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - dynamic-security-testing
---
```

### 2.5 `TestData`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Qualità / `QualityLead` |
| **Scopo** | Dati di test realistici e sintetici, riproducibili, senza dati personali reali. |
| **Quando si attiva** | Su richiesta di `E2EQuality`, `PlaywrightTest`, sviluppatori, `DatabasePorting`. |
| **Input** | Schema dati, contratti, casi limite richiesti. |
| **Output** | `tests/data/` (file o script di caricamento) con seed dichiarato. |
| **Skill** | Precaricate: `team-protocol`, `test-data`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (solo `tests/data/`). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `gen-data.py`, `pii-scan.py`. |
| **Modelli** | `haiku`–`sonnet`, predefinito `haiku`. |
| **Criteri di fine** | Dati generati dallo schema con seed; `pii-scan.py` senza dati reali; casi limite inclusi. |
| **Limiti** | Mai copiare dati reali, nemmeno "anonimizzati a mano". |

```yaml
---
name: test-data
description: Generates realistic, reproducible synthetic test data for the Agentic Virtual Team from schemas and contracts, including edge cases, and verifies no real personal data is present.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: haiku
skills:
  - team-protocol
  - test-data
---
```

---

## 3. Pool dei 24 agenti esistenti

### 3.1 Protocollo comune della revisione (`review-protocol`)

Ogni revisore:
1. Riceve: brief del task, report dell'implementatore, pacchetto di revisione (commit, statistiche, diff con contesto), vincoli globali copiati alla lettera.
2. Esegue **prima** i propri strumenti deterministici (adattatori della tabella 3.2) sul diff.
3. Analizza il codice secondo la propria checklist (le competenze dell'agente nella spec v4.1.0, §4).
4. Scrive i rilievi nel formato `FND` (file 00, 3.9) con `findings.py add`; ogni rilievo con file, riga, prova, correzione suggerita, affidabilità.
5. Segna come **"non verificabile dal diff"** ciò che richiede codice non modificato o altri task; il responsabile lo verificherà.
6. Restituisce due verdetti quando è il revisore del task: conformità al brief (✅/❌) e qualità (approvata / da correggere).
7. Non corregge il codice, non riesegue i test già eseguiti dall'implementatore sullo stesso codice, non avvia altri agenti.

**Gravità**: `critical` = vulnerabilità sfruttabile, perdita o corruzione di dati, errore di correttezza su un percorso principale; `important` = difetto reale con impatto limitato, mancanza di test su un caso richiesto, violazione di un vincolo globale; `minor` = stile, nomi, miglioramenti non necessari.

**Frontmatter comune** (esempio):
```yaml
---
name: security-sast
description: Static security reviewer of the Agentic Virtual Team review pool - OWASP Top 10 and CWE issues, taint from source to sink, secrets, crypto and auth mistakes - running SAST tools before its own analysis and reporting evidence-backed findings. Never edits code.
tools: Read, Grep, Glob, Bash
disallowedTools: Agent, Edit, Write
model: sonnet
skills:
  - team-protocol
  - review-protocol
  - review-security-sast
---
```
I revisori scrivono i rilievi solo tramite `findings.py` (eseguito con `Bash`), quindi non hanno bisogno di `Write`.

### 3.2 Schede sintetiche

Checklist = competenze dell'agente nella spec v4.1.0 (§4). Attivazione = righe di `routing.yaml` (file 00, sezione 11).

| Agente | Skill propria | Si attiva per | Adattatori deterministici | Modelli (min–predefinito–max) | Categoria QSI |
|---|---|---|---|---|---|
| `InductionAlgorithmic` | `review-algorithms` | cicli, ricorsione, algoritmi su collezioni | `guardrail-check.py`, benchmark, test property-based | sonnet–opus–opus | Algorithmic Correctness & Efficiency |
| `SecuritySAST` | `review-security-sast` | qualsiasi codice | Semgrep / CodeQL / Bandit, gitleaks | sonnet–sonnet–opus | Security & Vulnerability |
| `BestPracticeIdiomatic` | `review-best-practices` | qualsiasi codice | linter del linguaggio, regole del catalogo delle buone pratiche, `practice-rule.py` | haiku–haiku–sonnet | Idiomatic Code & Integrations |
| `IntegrationDependencies` | `review-integrations` | manifest, client HTTP/gRPC, integrazioni | `deps-check.py`, `advisories.py`, `resilience-lint.py` | haiku–sonnet–opus | Idiomatic Code & Integrations |
| `ArchitectureDesignPattern` | `review-architecture` | nuovi moduli, cambi di dipendenze tra moduli | regole sulle dipendenze tra moduli, `trace-matrix.py` | sonnet–opus–opus | Architectural Cohesion & Simplicity |
| `ResourceConcurrency` | `review-concurrency` | thread, async, lock, code | rilevatori di race condition | sonnet–sonnet–opus | Resource & Concurrency Safety |
| `TestingRegression` | `regression-testing` | qualsiasi codice | runner dei test, copertura, confronto prima/dopo | haiku–sonnet–opus | Testability & Edge Cases |
| `DocAPIContract` | `doc-api-sync` | API pubbliche, docstring | diff OpenAPI, lint delle docstring | haiku–haiku–sonnet | Documentation & Localization |
| `KnowledgeSecurity` | `review-known-vulnerabilities` | manifest e lockfile | `advisories.py` | sonnet–sonnet–opus | Security & Vulnerability |
| `DataEncodingFormat` | `review-data-encoding` | serializzazione, encoding, binari | validatori di schema | haiku–sonnet–opus | Cross-Platform & Interoperability |
| `LanguageInteroperability` | `review-interop` | FFI, WASM, JNI, cgo | controlli ABI | sonnet–opus–opus | Cross-Platform & Interoperability |
| `DebuggingRCA` | `root-cause-analysis` | flusso `fix`; fallimenti senza causa chiara | riproduzione con test che fallisce | sonnet–sonnet–opus | — (supporto) |
| `RefactoringSynthesizer` | `patch-synthesis` | fine di ogni wave e flusso `review` | `dedupe-findings.py`, compilazione, formattazione, test, `plan-drift.py` | sonnet–opus–opus | — (supporto) |
| `PRGitOps` | `pr-gitops` | consegna (pull request) | `gh`/`glab`, commitlint | haiku–haiku–sonnet | GitOps, CI/CD & Maintainability |
| `GitBranchConflict` | `branch-conflicts` | conflitti di merge | strumenti di merge di git | sonnet–sonnet–opus | — (supporto) |
| `CICDRelease` | `review-cicd` | pipeline, Dockerfile, Terraform, Kubernetes | actionlint, tflint/checkov, hadolint, calcolo SemVer | haiku–haiku–sonnet | GitOps, CI/CD & Maintainability |
| `PerformanceProfiling` | `review-performance` | componenti `hot_path`, requisiti di prestazione | profiler, benchmark, Chrome DevTools MCP | sonnet–sonnet–opus | Database & Performance |
| `DatabaseOptimizer` | `review-database` | SQL, ORM, migrazioni | `EXPLAIN` su database di test, `migration-safety.py` | sonnet–sonnet–opus | Database & Performance |
| `AccessibilityUX` | `review-accessibility` | HTML, JSX/TSX, Vue, CSS | axe-core, Lighthouse, `contrast.py` | haiku–haiku–sonnet | Compliance, Privacy & Accessibility |
| `Localization` | `review-localization` | interfacce con testi | controllo delle chiavi i18n, messaggi ICU | haiku–haiku–sonnet | Documentation & Localization |
| `ComplianceRegulatory` | `review-compliance` | componenti `pii` o `payments` | `pii-scan.py`, Presidio | sonnet–sonnet–opus | Compliance, Privacy & Accessibility |
| `LegacyModernization` | `review-legacy` | API deprecate, versioni vecchie | scanner di deprecazioni, migrazioni automatiche | sonnet–opus–opus | GitOps, CI/CD & Maintainability |
| `ContextKnowledge` | file 02 | — | — | — | — |
| `ModelBudgetMeta` | file 01 | — | — | — | — |

**Note sui revisori con ruolo di supporto**
- `RefactoringSynthesizer` è l'unico del pool che **modifica il codice**: unisce le correzioni approvate di più rilievi in una patch minima, con priorità sicurezza > correttezza > prestazioni > stile. Ha quindi `Edit` e `Write` e precarica anche `dev-tracking` e `coordination-board`. La sua patch passa a sua volta da `TestingRegression`.
- `DebuggingRCA` nel flusso `fix` scrive il test che riproduce il bug (con `tdd-cycle`), poi passa la correzione allo sviluppatore dell'area.
- `PRGitOps` e `GitBranchConflict` agiscono sul repository (rami, pull request, merge): mai su rami protetti, mai force push, sempre con l'approvazione prevista per le azioni esterne.

### 3.3 Script del protocollo di revisione

| Script | Comando | Codici |
|---|---|---|
| `findings.py` | `add --file rilievo.yaml` · `validate <file>` · `list --task T [--status S]` · `set-status --id FND-n --status S --resolution R` | `EVIDENCE_MISSING`, `LOCATION_MISSING`, `SEVERITY_INVALID` |
| `dedupe-findings.py` | `--task T` (o `--wave W`) | coppie di rilievi uguali (stesso file, riga vicina, stessa categoria): il secondo diventa `duplicate_of` |

---

## 4. Skill degli agenti nuovi

### 4.1 `e2e-integration-testing`

Sezioni: dai flussi tra componenti agli scenari; test di contratto (consumatore e fornitore); ambiente di test (container dei servizi, dati da `TestData`); isolamento tra test; report.

| Script | Comando | Codici |
|---|---|---|
| `e2e-run.py` | `--suite S [--env E]` | `TESTS_FAILED`, `ENV_NOT_READY` |
| `contract-test.py` | riuso dal file 05 | `CONTRACT_VIOLATION` |

### 4.2 `playwright-testing`

Sezioni: quando intervenire; esplorazione con Playwright MCP; ordine dei selettori (`getByRole` > `getByLabel` > `getByText` > `data-testid`); asserzioni con attesa automatica; dati e autenticazione di test (stato di accesso salvato per gli account di test); un test per criterio di accettazione con ID nel nome; Page Object solo se più test condividono le stesse pagine; tracce e screenshot solo sui fallimenti; bug dell'app o test instabile: come distinguerli; quarantena.

| Script | Comando | Codici |
|---|---|---|
| `pw-run.py` | `[--grep REQ-n] [--project chromium]` | `TESTS_FAILED`, `PLAYWRIGHT_NOT_INSTALLED` |
| `pw-flaky.py` | `--tests T1,T2 --repeat N` | `FLAKY` (con percentuale) |
| `pw-lint.py` | `--path tests/e2e` | `FIXED_WAIT`, `FRAGILE_SELECTOR`, `NO_ASSERTION`, `MISSING_REQ_ID` |
| `pw-trace-summary.py` | `--trace F` | passo fallito, errori di console, richieste fallite |

### 4.3 `acceptance-traceability`

Sezioni: convenzione degli ID (file 00, 4.3); costruzione della matrice; casi dubbi (test che cita il requisito ma non ne verifica il criterio); requisiti scoperti → task.

| Script | Comando | Codici |
|---|---|---|
| `trace-tests.py` | `--requirements R --tests cartella [--results F]` | `REQ_NOT_COVERED`, `REQ_TEST_FAILING`, `ORPHAN_TEST` (avviso) |
| `acceptance-report.py` | `--matrix F` | — |

### 4.4 `dynamic-security-testing`

Sezioni: protezione dell'ambiente; scansione di base e completa; autenticazione con account di test; test previsti dal modello delle minacce; analisi dei risultati (falsi positivi, gravità); cosa non fare mai (produzione, sistemi di terzi, negazione del servizio).

| Script | Comando | Codici |
|---|---|---|
| `target-guard.py` | `--url U` | `TARGET_NOT_ALLOWED` (blocca), `PRODUCTION_TARGET` (blocca) |
| `zap-run.py` | `--url U --mode baseline/full [--auth F]` | `ZAP_NOT_INSTALLED`, `SCAN_FAILED` |
| `dast-triage.py` | `--report F` | rilievi normalizzati |

### 4.5 `test-data`

Sezioni: generazione dallo schema con seed fisso; distribuzioni realistiche; casi limite (vuoti, massimi, caratteri speciali e Unicode, date ai confini, importi zero e negativi dove ammessi); caricamento nei database di test; verifica dell'assenza di dati reali.

| Script | Comando | Codici |
|---|---|---|
| `gen-data.py` | `--schema S --seed N --rows R [--edge-cases]` | `SCHEMA_INVALID` |
| `pii-scan.py` | `--path P` | `PII_FOUND` (blocca la consegna) |

---

## 5. Aggiunta della revisione 3: brief delle buone pratiche [decisione dell'utente]

`BestPracticeIdiomatic` non interviene più solo dopo il codice: **a inizio di ogni wave** prepara per ogni linguaggio e framework dei task il brief `stato/wave/<W>-buone-pratiche-<linguaggio>.md` con la skill `practice-brief`:
- pratiche del catalogo pertinenti ai task della wave (linguaggio, framework, tag come `pagamenti` o `async`), con esempio giusto e sbagliato;
- lezioni attive collegate;
- convenzioni del progetto (dal `codebase_fingerprinter`);
- lunghezza massima `practice_brief.max_lines` (default 80), per essere tenuto davvero in memoria durante la scrittura.

Script: `practice-brief.py --wave W --lang L` (codici `NO_PRACTICES_FOR_LANG` come avviso, `CATALOG_MISSING`), `brief-size.py` (`BRIEF_TOO_LONG`). Il brief viene citato nel brief di ogni task da `task-brief.py`. A fine wave il revisore verifica la conformità alle stesse pratiche (rapporto di conformità, 13.7 del documento principale). Precaricate aggiornate: `BestPracticeIdiomatic` → `team-protocol`, `review-protocol`, `review-best-practices`, `practice-brief`.
