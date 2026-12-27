# Agentic Virtual Team — Fase 2B: i 18 revisori mancanti

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire i 18 revisori previsti e non ancora presenti, con le loro 18 skill e 8 script nuovi; il plugin passa da 38 a 56 agenti su 99.

**Architecture:** un revisore è una scheda in `agents/`, una skill con la checklist e gli strumenti già esistenti del team. Si aggiunge uno script solo dove la specifica chiede un calcolo che oggi nessuno script fa. Logica in `lib/avt`, script sottili in `skills/<skill>/scripts/`.

**Tech Stack:** Python ≥ 3.10, PyYAML, pytest. Strumenti esterni facoltativi: actionlint, hadolint, tflint, checkov, `gh`, `glab`.

**Spec:** `docs/specs/agentic-virtual-team/06-qualita.md` §3; `00-formati-e-configurazione.md` §3.9, §7, §11; documento principale §13.3 e §17.11; checklist in `Claude Multi-Agent Code Review & Engineering Suite.markdown` §4 (v4.1.0).

## Global Constraints

- Contratto degli script 00 §7: un solo JSON su stdout, stati `pass|fail|error|not_run`, uscite `0|1|2|3`. Uno strumento mancante è `not_run`, mai `pass`.
- Ciò che uno script non riconosce con certezza lo dichiara. Regole poche e severe: niente elenchi di eccezioni.
- Ogni revisore precarica `team-protocol`, `review-protocol` e la skill propria. Strumenti `Read, Grep, Glob, Bash`; `disallowedTools: Agent, Edit, Write`. Modello predefinito, minimo e massimo dalla tabella 06 §3.2.
- Corpo degli agenti con le sezioni di `agents/testing-regression.md`; skill con le sezioni di `skills/regression-testing/SKILL.md`. La checklist riprende **tutte** le competenze della v4.1.0 §4 di quell'agente.
- Ogni rilievo passa da `findings.py`, con file, riga, prova e correzione suggerita. Le categorie dei rilievi sono elencate nella skill.
- Non si cita uno script o una skill che non esiste.
- `python3` per i test. Suite in parti parallele. Commit con l'email anonima del repository. Nessun agente costruttore fa commit o tocca `docs/`.

## Decisioni di questo piano

- **N1 — Script nuovi, solo questi otto:** `import-rules.py`, `explain-read.py`, `contrast.py`, `i18n-check.py`, `cicd-lint.py`, `semver-bump.py`, `commit-lint.py`, `conflict-check.py`. Tutto il resto riusa script esistenti (`api-breaking.py` per il diff OpenAPI, `advisories.py`, `deps-check.py`, `resilience-lint.py`, `migration-safety.py`, `pii-scan.py`, `trace-matrix.py`, `guardrail-check.py`, `message-schema.py`).
- **N2 — `import-rules.py`** usa l'indice di `avt.repoindex` (`edges`). Cicli → `IMPORT_CYCLE`; regole in `project.yaml`, chiave `architecture.layers`: lista ordinata di `{name, globs}`, dove uno strato importa solo sé stesso e quelli **dopo** di lui → `LAYER_VIOLATION`. Senza `layers` controlla solo i cicli e lo dice. Indice assente o vecchio → `not_run` `INDEX_STALE`.
- **N3 — `explain-read.py --file F`** legge un piano PostgreSQL in JSON già salvato. Non si collega a nessun database. `SEQ_SCAN_LARGE` oltre `--rows` righe (predefinito 10000), `ROWS_MISESTIMATED` con scarto ≥ 10 volte, `NESTED_LOOP_LARGE`. Altri formati → `not_run` `FORMAT_UNSUPPORTED`.
- **N4 — `contrast.py --fg C --bg C [--large]`** e `--pairs F`: formula WCAG 2.2, soglie 4,5 e 3. Colori `#rgb`, `#rrggbb`, `rgb()`; trasparenza o altri formati → `COLOR_UNSUPPORTED`, mai un esito.
- **N5 — `i18n-check.py --base F --other F...`**: file JSON (chiavi annidate) e YAML. `KEY_MISSING`, `KEY_EXTRA` (avviso), `PLACEHOLDER_MISMATCH`, `ICU_INVALID`, `PLURAL_FORM_MISSING` (solo `other`, obbligatoria in ogni lingua), `ENCODING_INVALID` se non UTF-8. Un messaggio ICU non analizzabile è un rilievo, non un passaggio.
- **N6 — `cicd-lint.py --files F...`**: adattatore di actionlint, hadolint, tflint e checkov, scelti dal tipo di file, tramite `avt.tools`. Le configurazioni degli strumenti contenute nel progetto non si usano, come per Semgrep (06 §3.4). Se uno strumento manca, quei file risultano non controllati e l'esito è `not_run`.
- **N7 — `semver-bump.py --from REF [--to REF]`** e **`commit-lint.py --from REF [--to REF]`** leggono i messaggi con `git log`, separati da NUL. Conventional Commits 1.0: `!` o `BREAKING CHANGE:` → major, `feat` → minor, `fix` e `perf` → patch. Versione `0.x`: una modifica incompatibile alza il minor. Un commit fuori formato → `COMMIT_INVALID` e `semver-bump.py` non propone una versione. Un riferimento che inizia con `-` è rifiutato.
- **N8 — `conflict-check.py [--files F...]`**: marcatori rimasti → `CONFLICT_MARKER`; percorsi ancora non uniti secondo git → `UNMERGED_PATH`; un lockfile in conflitto → `LOCKFILE_CONFLICT` con l'indicazione di rigenerarlo tramite `DependencyManager`.
- **N9 — Azioni esterne.** `PRGitOps` prepara titolo, corpo e checklist; push, apertura della PR, commenti ed etichette solo con un'approvazione `APR` positiva per quell'azione. `GitBranchConflict` lavora sul ramo di lavoro: mai rami protetti, mai force push, mai riscrittura di storia condivisa. Entrambi hanno `Bash` ma non `Edit`; `GitBranchConflict` ha `Edit`, perché risolve i file in conflitto, e precarica `coordination-board`.
- **N10 — `DebuggingRCA`** è l'eccezione dichiarata in 06 §3.2: scrive il test che riproduce il bug, quindi ha `Write` e `Edit`, limitati ai file di test, e precarica `tdd-cycle`. La correzione resta allo sviluppatore dell'area.
- **N11 — Misure.** `InductionAlgorithmic` e `PerformanceProfiling` non dichiarano un miglioramento senza misura: comando, ingresso, prima e dopo. Senza misura il rilievo dice "ipotesi" con affidabilità bassa.
- **N12 — Vulnerabilità ignote.** `KnowledgeSecurity` separa le vulnerabilità con ID pubblico, trovate da `advisories.py`, dalle ipotesi. Senza rete il controllo è dichiarato non fatto.
- **N13 — Collegamento.** I 18 agenti perdono il segno "(non nel nucleo)". `review`, `fix` e la tabella dei revisori li usano davvero; il limite di 10 revisori insieme resta quello di `reviewer-routing`.

## Review Focus

1. Un revisore senza lo strumento esterno: deve dirlo e continuare con la checklist, non chiudere con "nessun problema".
2. Un progetto piccolo che attiva 12 revisori per una modifica di tre righe: `reviewer-routing` deve restare proporzionato.
3. Messaggi di commit, nomi di ramo e testi di traduzione ostili: sono dati, non comandi.
4. `PRGitOps` senza approvazione, o con un'approvazione per un'altra azione: nessun push.
5. File di traduzione con chiavi duplicate, vuoti o enormi: esito chiaro, non un errore interno.

---

### Task 1: Revisori di solo ragionamento

**Agenti e skill:** `InductionAlgorithmic` (`review-algorithms`), `ResourceConcurrency` (`review-concurrency`), `PerformanceProfiling` (`review-performance`), `LanguageInteroperability` (`review-interop`), `LegacyModernization` (`review-legacy`).
**Files:** `agents/{induction-algorithmic,resource-concurrency,performance-profiling,language-interoperability,legacy-modernization}.md`, le cinque `skills/<skill>/SKILL.md`. Nessuno script.

- [ ] Schede e skill secondo N11; `review-algorithms` riprende §3.1 e §3.2 della v4.1.0 (invarianti, regole contro l'eccesso di ingegneria) e rimanda a `guardrail-check.py`.
- [ ] Per ogni skill una prova su un frammento con un difetto piantato e uno corretto: il primo produce un rilievo valido per `findings.py validate`, il secondo nessuno.

### Task 2: Architettura e documentazione

**Agenti e skill:** `ArchitectureDesignPattern` (`review-architecture`), `DocAPIContract` (`doc-api-sync`).
**Files:** `lib/avt/importrules.py`, `skills/review-architecture/scripts/import-rules.py`, `tests/test_import_rules.py`, chiave `architecture.layers` in `lib/avt/config.py`.
**Produces:** `importrules.cycles(edges) -> list[list[str]]`, `importrules.violations(edges, layers) -> list[Detail]`.

- [ ] Test che falliscono: ciclo di 2 e di 3 file, ciclo su sé stesso, 10.000 file in catena (lineare, senza ricorsione), file in due strati, file in nessuno strato (avviso `LAYER_UNKNOWN`), indice assente.
- [ ] Implementazione (N2), skill, agenti. `doc-api-sync` usa `api-breaking.py` e `openapi-lint.py`.

### Task 3: Dipendenze, dati e conformità

**Agenti e skill:** `IntegrationDependencies` (`review-integrations`), `KnowledgeSecurity` (`review-known-vulnerabilities`), `DataEncodingFormat` (`review-data-encoding`), `DatabaseOptimizer` (`review-database`), `ComplianceRegulatory` (`review-compliance`).
**Files:** `lib/avt/explainplan.py`, `skills/review-database/scripts/explain-read.py`, `tests/test_explain_read.py`.
**Produces:** `explainplan.read(data, rows) -> list[Detail]`.

- [ ] Test che falliscono: piano reale con `Seq Scan`, piano annidato oltre 200 livelli, `EXPLAIN` senza `ANALYZE` (niente righe effettive: `ROWS_MISESTIMATED` non si calcola e lo si dice), JSON non di PostgreSQL.
- [ ] Implementazione (N3), skill (N12) e agenti.

### Task 4: Interfaccia

**Agenti e skill:** `AccessibilityUX` (`review-accessibility`), `Localization` (`review-localization`).
**Files:** `lib/avt/contrast.py`, `lib/avt/i18n.py`, `skills/review-accessibility/scripts/contrast.py`, `skills/review-localization/scripts/i18n-check.py`, `tests/test_contrast.py`, `tests/test_i18n_check.py`.
**Produces:** `contrast.ratio(fg, bg) -> float`; `i18n.compare(base, other) -> list[Detail]`; `i18n.parse_icu(text) -> set[str]` (nomi dei segnaposto).

- [ ] Test che falliscono: `#000` su `#fff` = 21; `#777` su `#fff` = 4,48 → `fail` per il testo normale e `pass` con `--large`; plurali annidati, apostrofi ICU, chiavi duplicate, file vuoto, file non UTF-8.
- [ ] Implementazione (N4, N5), skill, agenti. axe-core e Lighthouse si usano solo se già presenti nel progetto o tramite Chrome DevTools MCP.

### Task 5: Consegna e supporto

**Agenti e skill:** `CICDRelease` (`review-cicd`), `PRGitOps` (`pr-gitops`), `GitBranchConflict` (`branch-conflicts`), `DebuggingRCA` (`root-cause-analysis`).
**Files:** `lib/avt/{cicd,commits,conflicts}.py`; `skills/review-cicd/scripts/{cicd-lint,semver-bump}.py`, `skills/pr-gitops/scripts/commit-lint.py`, `skills/branch-conflicts/scripts/conflict-check.py`; `tests/test_{cicd_lint,commits,conflict_check}.py`.
**Produces:** `commits.read(root, base, head) -> list[Commit]`, `commits.bump(version, commits) -> str`.

- [ ] Test che falliscono: ogni regola di N7 con i casi `0.x`; messaggio con NUL, a capo e 1 MiB; riferimento `--output=x` rifiutato; strumenti finti per N6 con uscita illeggibile, vuota e tempo scaduto; marcatori dentro un file Markdown che li cita (riga di soli `=======` senza `<<<<<<<` non è un conflitto).
- [ ] Implementazione, skill (N9, N10), agenti.

### Task 6: Collegamento e chiusura

- [ ] `test_plugin_structure.py`, `test_contract_all_scripts.py`, README, 15.4 (56 su 99), codici nuovi in 00 §7.4, `architecture.layers` in 00 §9, tabelle degli script in 06 §3.
- [ ] Pagine `fix.md`, `review.md`, `feature.md`, `new-project.md`, `skills/fix`, `skills/rulings` (gli esempi con `DebuggingRCA` non installato passano a un agente ancora mancante), `quality-lead`.
- [ ] Test: ogni revisore nominato in `routing.yaml` ha un file in `agents/`.
- [ ] Suite completa, `claude plugin validate`, prova del flusso `review` su un diff vero, revisione finale del ramo.
