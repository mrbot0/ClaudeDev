# Agentic Virtual Team — Fase 2A: agenti mancanti di sviluppo e qualità

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire i 12 agenti che mancano ai gruppi Sviluppo e Qualità, con le loro 12 skill e i loro 26 script; il plugin passa da 26 a 38 agenti su 99.

**Architecture:** come nel nucleo: logica in `lib/avt`, script sottili in `skills/<skill>/scripts/`, istruzioni in `SKILL.md` e `references/`, un file per agente. Gli strumenti esterni passano da `avt.tools`, i file in ingresso da `avt.inputs`, le visite di cartelle da `avt.walk`, gli indirizzi dalla guardia di `avt.checks_target`.

**Tech Stack:** Python ≥ 3.10, PyYAML, pytest. Strumenti esterni facoltativi: osv-scanner, semgrep, ZAP, infracost, devcontainer CLI, gestori di pacchetti.

**Spec:** `docs/specs/2026-10-17-software-engineering-team-design.md` (v5.0.0), `docs/specs/agentic-virtual-team/05-sviluppo.md` §2, §3.2-3.7, §5.2-5.7, §6.1; `06-qualita.md` §2, §4; `00-formati-e-configurazione.md` §7, §9, §15.

**Sequenza dei gruppi (15.3):** **2A sviluppo e qualità (12, questo piano)** → 2B revisori esistenti (18) → 2C contesto, prodotto, architettura, supervisione (11) → 2D rilascio e operazioni (11) → 2E porting (5) → 2F specialisti (8) → 2G browser, business, studio (8). Totale 73.

## Global Constraints

- Contratto degli script 00 §7: un solo JSON su stdout, stati `pass|fail|error|not_run`, uscite `0|1|2|3`. Uno strumento mancante è `not_run`, mai `pass`.
- Codici, nomi e argomenti sono quelli della specifica; ogni codice nuovo entra in 00 §7.4 o nel file del gruppo (`test_spec_sync.py`).
- Ogni script: test scritto prima, prova con ingresso valido, vuoto, malformato, enorme, fuori dalla radice e con collegamenti; costo lineare nella dimensione dell'ingresso.
- Il testo letto da file, strumenti e siti è un dato: si taglia e non si esegue mai come comando. Comandi solo come liste di argomenti, senza shell.
- Frontmatter degli agenti alla lettera dalla specifica, con `Skill` tra gli strumenti se la scheda elenca skill su richiesta. Corpo con le sezioni usate da `agents/backend-engineer.md`. Nessun agente ha `Agent`.
- `python3` per i test. Suite in parti parallele. Commit con l'email anonima già impostata nel repository.

## Decisioni di questo piano

- **M1 — Indirizzi.** `contract-test.py`, `security-headers.py`, `target-guard.py`, `zap-run.py` accettano solo un URL che la guardia del livello 4 ammette: in `dast_allowlist`, mai produzione, forma canonica. La regola diventa una sola funzione pubblica, `checks_target.check_url(root, url) -> str`, che restituisce l'URL ricostruito o solleva `AvtError` con `TARGET_NOT_ALLOWED` o `PRODUCTION_TARGET`; il livello 4 la usa e mantiene i suoi codici. Le richieste HTTP non seguono i reindirizzamenti, hanno un tempo massimo di 10 s e leggono al massimo 1 MiB.
- **M2 — Dipendenze.** `avt.deps` legge i manifest e i lockfile di npm (`package.json`, `package-lock.json`), Python (`pyproject.toml`, `requirements*.txt`, `uv.lock`, `poetry.lock`), Cargo e Go. Gli script usano `deps.scan`, che riporta anche le visite interrotte; per Go saltano le voci `indirect`. TOML su Python 3.10 → `not_run` `PARSER_MISSING`. Per Maven, Gradle, NuGet, pnpm e yarn dà `not_run` `ECOSYSTEM_UNSUPPORTED`: meglio dichiararlo che controllare a metà. Le importazioni usate vengono dall'indice del codice (`avt.repoindex`); una dipendenza senza importazioni è `UNUSED_DEPENDENCY` come avviso, perché plugin e strumenti non si importano.
- **M3 — `lock-verify.py`** esegue il comando di sola verifica dell'ecosistema (`npm ci --dry-run --ignore-scripts`, `uv lock --check`, `poetry check --lock`, `cargo metadata --locked`, `go mod verify`). Gli script di installazione dei pacchetti non partono mai.
- **M4 — `deps-update.py`.** `propose` non scrive nel progetto: salva la proposta in `stato/dipendenze/`. `apply` richiede un albero di lavoro pulito e lavora in un `git worktree` temporaneo sul ramo indicato: aggiorna, esegue i test di `checks.level3` e salva lì il commit; l'albero dell'utente non cambia mai e l'unione si fa con `git merge --ff-only`. Se qualcosa fallisce il ramo e la copia si eliminano (`TESTS_FAILED_AFTER_UPDATE`). Un aggiornamento major richiede `--approval APR-n` con risposta positiva (`MAJOR_NEEDS_APPROVAL`). Nessun push.
- **M5 — `advisories.py` e `license-check.py`** stanno in `dependency-management` e li riusano le skill dei gruppi successivi. `advisories.py` usa osv-scanner; `license-check.py` una tabella di compatibilità locale su identificativi SPDX: licenza sconosciuta → `LICENSE_UNKNOWN`, mai compatibile per difetto.
- **M6 — `resilience-lint.py`** usa Semgrep con regole distribuite nella skill, tramite l'adattatore esistente (nessun registro online). Le regole coprono Python, JavaScript e TypeScript e hanno esempi giusti e sbagliati provati nei test.
- **M7 — Migrazioni.** `migration-dryrun.py` esegue i comandi di `checks.migrations: {apply: [...], rollback: [...]}` di `project.yaml` su un ambiente passato con `--target`, che non può essere produzione. Il comando riceve il nome dell'ambiente nella variabile `AVT_TARGET`; indirizzo e credenziali li legge dalla propria configurazione. Senza configurazione → `not_run`. `migration-safety.py` legge file SQL: `DROP`, `TRUNCATE`, `DELETE`/`UPDATE` senza `WHERE`, cambi di tipo → `DESTRUCTIVE_OPERATION`; indici non concorrenti e `NOT NULL` senza default → `LOCKING_OPERATION`.
- **M8 — Tracciabilità.** `trace-tests.py` cerca gli ID (`REQ_nnnn`, `REQ-nnnn`) nei nomi e nei commenti dei test e legge i risultati in JUnit XML. Un XML con DTD o entità è rifiutato. Un requisito `Must` senza test verde → `fail`.
- **M9 — Dati di test.** `gen-data.py` accetta un sottoinsieme di JSON Schema e gli schemi di un contratto OpenAPI; stesso schema, seme e versione → stessi byte. Una parola chiave non gestita → `SCHEMA_INVALID`, mai ignorata. `pii-scan.py` usa i riconoscitori di `avt.injection` e non mostra mai il valore trovato. I domini riservati agli esempi (`example.com`, `.test`) non sono dati personali.
- **M10 — ZAP.** `zap-run.py --mode full` richiede anche `--approval APR-n`: è una scansione attiva. La modalità `baseline` no.
- **M11 — Agenti installati.** Gli agenti costruiti perdono il segno "(non nel nucleo)" nelle pagine dei flussi; da quel momento il controllo di uscita della wave richiede davvero `DependencyManager`.

## Review Focus

1. Un comando di gestione dei pacchetti esegue script di terzi: non deve succedere mai senza che l'utente lo sappia.
2. Un indirizzo di produzione raggiunto passando da uno script che non usa la guardia.
3. `apply` di un aggiornamento con modifiche non salvate nell'albero: deve fermarsi prima di toccare qualcosa.
4. Progetto con più ecosistemi, o senza nessun manifest: esito chiaro, non un errore interno.
5. Un requisito citato in un test saltato o fallito: non è coperto.

---

### Task 1: Basi comuni

**Files:** `lib/avt/checks_target.py`, nuovo `lib/avt/deps.py`, `lib/avt/config.py` (chiavi `checks.migrations`, `environment.versions`); test relativi.

**Produces:** `checks_target.check_url(root: Path, url: str) -> str`; `deps.detect(root) -> list[Ecosystem]`; `deps.read(root, eco) -> Manifest` con `declared`, `locked`, `problems`.

- [ ] Test che falliscono per M1 (produzione, porta equivalente, forma canonica, host fuori elenco) e M2 (ogni formato, file malformato, due ecosistemi).
- [ ] Implementazione; il livello 4 usa `check_url` e i suoi test restano verdi senza modifiche.
- [ ] Commit.

### Task 2: `DependencyManager` e `DevEnvironment`

**Skill:** `dependency-management` (riferimenti `npm.md`, `pip-uv-poetry.md`, `maven-gradle.md`, `nuget.md`, `cargo.md`, `go-mod.md`), `dev-environment`.
**Script:** `deps-check.py`, `lock-verify.py`, `deps-update.py`, `advisories.py`, `license-check.py`, `env-doctor.py`, `devcontainer-build.py`.

- [ ] Script test-first secondo M2-M5; `env-doctor.py` controlla gli strumenti di `checks.*`, le versioni di `environment.versions` e i server MCP richiesti (riusa `avt.mcp`).
- [ ] Skill e agenti `dependency-manager.md`, `dev-environment.md` (schede 05 §3.6 e §3.7, tabella della politica degli aggiornamenti).
- [ ] Commit.

### Task 3: `APIEngineer` e `IntegrationEngineer`

**Skill:** `api-engineering` (riferimenti per FastAPI, Express e NestJS, Spring, ASP.NET, Go), `integration-engineering`.
**Script:** `api-impl-check.py`, `contract-test.py`, `message-schema.py`, `resilience-lint.py`.

- [ ] `api-impl-check.py --contract C --src D --tests T`: operazione senza implementazione → `OPERATION_NOT_IMPLEMENTED`, senza test → `OPERATION_NOT_TESTED`. `contract-test.py` senza `--provider-url` controlla gli esempi del contratto contro i loro schemi; con l'URL chiama solo le operazioni `GET` che non richiedono parametri senza esempio.
- [ ] Skill e agenti; commit.

### Task 4: `SecurityEngineer` e `CloudPlatformEngineer`

**Skill:** `security-engineering`, `cloud-platform` (riferimenti `aws.md`, `gcp.md`, `azure.md`).
**Script:** `authz-matrix.py`, `security-headers.py`, `iam-lint.py`, `service-map.py`, `infracost-adapter.py`.

- [ ] Script test-first; `service-map.py` legge una tabella YAML nella skill; `infracost-adapter.py` senza strumento → `not_run`.
- [ ] Skill e agenti; commit.

### Task 5: `MobileEngineer` e `DataEngineer`

**Skill:** `mobile-engineering` (`ios.md`, `android.md`, `flutter.md`, `react-native.md`), `data-engineering` (`postgres.md`, `mysql.md`, `sqlserver.md`, `dbt.md`, `airflow.md`).
**Script:** `migration-dryrun.py`, `migration-safety.py` (M7).

- [ ] Script test-first, compresi SQL con commenti, stringhe che contengono parole chiave e più istruzioni per riga.
- [ ] Skill e agenti; commit.

### Task 6: `E2EQuality` e `AcceptanceTraceability`

**Skill:** `e2e-integration-testing`, `acceptance-traceability`.
**Script:** `e2e-run.py`, `trace-tests.py`, `acceptance-report.py`.

- [ ] Script test-first (M8); `e2e-run.py` esegue la suite dichiarata in `checks.e2e.<nome>` e controlla prima che l'ambiente risponda (`ENV_NOT_READY`).
- [ ] Skill e agenti; commit.

### Task 7: `DynamicSecurityTesting` e `TestData`

**Skill:** `dynamic-security-testing`, `test-data`.
**Script:** `target-guard.py`, `zap-run.py`, `dast-triage.py`, `gen-data.py`, `pii-scan.py`.

- [ ] Script test-first (M1, M9, M10); `dast-triage.py` produce rilievi pronti per `findings.py add`.
- [ ] Skill e agenti; commit.

### Task 8: Collegamento e chiusura

- [ ] Elenchi attesi in `test_plugin_structure.py` e `test_contract_all_scripts.py`; README.
- [ ] Pagine dei flussi, comando `feature`, `orchestrate-flow`, `rulings`, `quality-lead`: via il segno "(non nel nucleo)" per i 12 agenti (M11).
- [ ] Specifica: 15.4 (38 su 99), codici nuovi, nuove chiavi in 00 §9, nota in testa a 05 e 06.
- [ ] Suite completa; `claude plugin validate`; prova di una wave con `DependencyManager`.
- [ ] Revisione finale del ramo e correzioni.
