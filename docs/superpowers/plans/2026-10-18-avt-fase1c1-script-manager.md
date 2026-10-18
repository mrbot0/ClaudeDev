# Agentic Virtual Team — Piano 1C-1: script del gruppo Manager e configurazione del progetto — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Realizzare i 9 script del gruppo Manager che il piano 1B ha lasciato in `tests/pending-scripts.yaml` (`flow-profile`, `phase-gate`, `validate-assignment`, `contracts-check`, `task-brief`, `review-package`, `route-reviewers`, `wave-gate`, `budget`), con i modelli di configurazione che chiudono le lacune G1 (inizializzazione di `.team-memory/config/`) e G2 (profili dei flussi `feature`, `fix`, `review`, `ingest-docs`), e aggiornare le skill che li citano.

**Architecture:** Ogni script è un involucro sottile (`argparse` + `avt.result.run_cli`) sopra un modulo di `lib/avt/` che contiene la logica e si testa direttamente. Tre moduli condivisi servono anche ai piani successivi: `avt.waves` (lettura dei file di wave, formato 5.2 del file 00), `avt.globs` (glob con `**`) e `avt.diffs` (lettura di un diff unificato o di un pacchetto di revisione). I modelli di configurazione stanno in `skills/orchestrate-flow/templates/` e `flow-profile.py init` li copia nel progetto; `models.yaml` si genera dalle gamme di `avt.defaults`.

**Tech Stack:** Python ≥ 3.10 (libreria standard + PyYAML 6), git (solo `review-package.py`), pytest 8.

**Spec:** `docs/specs/agentic-virtual-team/00-formati-e-configurazione.md` (§1.3, 3.2, 3.9, 3.10, 5.1-5.4, 6.2, 7, 8, 9, 10, 11, 12.2, 15.1-15.2), `docs/specs/agentic-virtual-team/01-manager.md` (§2.1-2.8, §3.1-3.10, 3.13, §4.3), `docs/specs/2026-10-17-software-engineering-team-design.md` (§5.1, 7.1-7.3, 7.6, 7.11, 13.2). In caso di conflitto vince la spec, salvo le decisioni E1-E12 qui sotto e D1-D10 del piano 1B.

**Piani della fase 1:** 1A fondamenta (fatto); 1B agenti, skill e comandi del nucleo (fatto, su `main` a `1da83fb`, 394 test); **1C-1 questo piano**; 1C-2 script di Contesto e conoscenza (22 script); 1C-3 script di Prodotto, Architettura e piano delle wave (17 script); 1C-4 script di Sviluppo e Qualità, più i livelli 2-4 di `run-checks.py` (16 script); 1D spec v5.0.0; 1E progetto pilota e profilo Ollama. Il piano 1C del piano 1B è diviso in quattro perché i 64 script in attesa sono troppi per un solo ciclo di revisione.

**Ramo:** `feat/avt-fase1c1` da `main` (una sola checkout su Windows, come R1 del piano 1A). Tutti i comandi `pytest` si lanciano dalla radice del repository.

## Global Constraints

- Plugin: cartella `plugins/agentic-virtual-team/`; i percorsi di questo piano sono relativi a quella cartella salvo indicazione.
- Python ≥ 3.10; esecuzione solo libreria standard + `PyYAML>=6.0`; pytest solo per i test; file UTF-8 senza BOM, fine riga `\n`.
- Script: un solo JSON su stdout `{"tool","version","status","summary","details","duration_ms", ...extra}`; `status` `pass|fail|error|not_run` → uscita 0|1|2|3; `not_run` ed `error` non valgono mai come `pass`; `details[].code` MAIUSCOLO con `_`; `message`/`summary` in italiano; messaggi diagnostici solo su stderr.
- Regola degli stati (R16 del piano 1A): operazione rifiutata o controllo non superato su input valido = `fail` (1); guasto di strumento, di stato o di configurazione = `error` (2); prerequisito o strumento mancante = `not_run` (3).
- Struttura di uno script: come `skills/user-checkpoint/scripts/approval.py` (`sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))`, `TOOL`, `VERSION = "1.0.0"`, `handler(args) -> Result`, `main()` con `run_cli`); opzione globale `--root` prima del sottocomando; la radice arriva da `avt.paths.project_root(args.root)`.
- Gli script non modificano file, salvo i comandi di scrittura dichiarati in questo piano: `flow-profile.py init`, `flow-profile.py <flusso> --record`, `task-brief.py`, `review-package.py`, `budget.py add`. Le scritture usano `avt.locking.atomic_write_text` (e `file_lock` dove più agenti possono scrivere insieme).
- Orario sempre da `avt.clock.now()` (`AVT_NOW` nei test); date ISO 8601 con fuso.
- Nomi di agenti nei file: nome breve del catalogo (`avt.agents.AGENTS`); un nome sconosciuto in una configurazione è `CONFIG_INVALID` (`error`).
- Parametri sempre da `avt.config.load_parameters(root, profilo)`, mai valori scritti nel codice, salvo le costanti dichiarate in questo piano.
- Ogni script nuovo entra in `SCRIPTS` e `READ_ONLY_COMMANDS` di `tests/test_contract_all_scripts.py` e lascia `tests/pending-scripts.yaml` nello stesso commit.
- Una skill che cita un comando di script usa la forma esatta del piano 1B: `python "${CLAUDE_PLUGIN_ROOT}/skills/<skill>/scripts/<script>.py" --root "${CLAUDE_PROJECT_DIR}" <sottocomando> ...`.
- Commit in formato Conventional Commits con la riga `Co-Authored-By` del modello che ha scritto il commit (R5 del piano 1A).

## Decisioni di questo piano

- **E1 — Comandi di `flow-profile.py`.** Il primo argomento posizionale è `init` oppure il nome di un flusso. `flow-profile.py <flusso>` è in sola lettura; con `--record` scrive anche `stato/flusso.json` (`{"schema_version": 1, "flow": <flusso>, "recorded": <iso>, "facts": {...}, "resolved": <struttura risolta>}`). Motivo: la sezione 7.1 del file 00 vieta scritture senza un comando esplicito, ma 01 §2.1 chiede di "registrare il flusso in `stato/`" e `phase-gate.py` deve sapere quale profilo vale.
- **E2 — Condizioni `when`.** Grammatica: `<nome> == <valore>` oppure `<nome> != <valore>`, oppure un solo `<nome>` (vero se il fatto è vero). `<nome>` è un percorso puntato di `project.yaml` (`stack.cloud`) oppure uno dei **fatti di esecuzione** `wave`, `smoke_tests_requested`, `architecture_changed`, `browser_tests_requested`. Un fatto si fornisce con `--fact nome=valore` (ripetibile); un fatto non fornito lascia la condizione `"runtime"` (il passo resta nel profilo, marcato, e lo valuta l'`EngineeringManager`). Un nome che non è né un percorso esistente né un fatto ammesso, o un'espressione fuori grammatica, dà `CONDITION_INVALID` (`fail`). I valori si confrontano come stringhe (`none` = valore `none` o assente). Motivo: 00 §10 dice "valutate sulla configurazione", ma `wave == first` e `smoke_tests_requested` non stanno nella configurazione.
- **E3 — Profili dei flussi del nucleo (G2).** `profiles.yaml` contiene `new-project` (00 §10, con due aggiunte dalla sezione 7.1 del documento principale: `BestPracticeIdiomatic` dopo il primo `ContextKnowledge` della fase `sviluppo`, e `gate_when` per l'approvazione condizionata), `feature`, `fix`, `review`, `ingest-docs`. I flussi `port`, `release`, `business`, `studio`, `browser`, `mail` non ci sono: `flow-profile.py` risponde `FLOW_UNKNOWN` con il messaggio "flusso non disponibile nel nucleo". Il testo esatto del file è nel Task 2.
- **E4 — Inizializzazione (G1).** `flow-profile.py init` crea `.team-memory/config/` con `project.yaml`, `profiles.yaml`, `routing.yaml` copiati da `skills/orchestrate-flow/templates/` e `models.yaml` generato da `avt.defaults.DEFAULT_MODEL_RANGES` e `TASK_TYPE_SHIFT`. Non sovrascrive mai un file esistente: lo lascia e lo segnala con `CONFIG_EXISTS` (`warning`). In `project.yaml` il campo `name` è il nome della cartella del progetto in kebab-case; `stack` e `checks` sono vuoti (`DevEnvironment` e l'utente li completano).
- **E5 — Gate di fase (`phase-gate.py`).** Un passo è chiuso se lo scheduler ha in `done` una voce con stato `DONE` o `DONE_WITH_CONCERNS` per quell'agente e per il task uguale all'ID della fase, oppure (con `--wave W`) per un task che inizia con `W-`; oppure se esiste un ruling attivo con `subject: salto:<fase>:<Agente>` (regola già scritta in `orchestrate-flow`). Il responsabile della fase conta come passo. I passi `optional`, quelli con condizione `false` e quelli con condizione `runtime` non sono richiesti (i `runtime` si segnalano con `CONDITION_RUNTIME`, `warning`); i passi dinamici (`developers_from_plan`, `plus_routing`) non si controllano qui. `OPEN_BLOCKER`: flusso fermo (`halt.json`) oppure rilievo aperto bloccante (E8) con `task` uguale all'ID della fase. Gate `approval`: l'ultima `APR` di tipo `approval` della fase (per ID) senza risposta o assente → `APPROVAL_PENDING`; con risposta `reject` → `APPROVAL_NEGATIVE`. Un `gate_when` con fatto `false` trasforma il gate in `none`; se il fatto manca il gate resta `approval`. Gate `wave_exit`: richiede `--wave` (altrimenti `ARGS_INVALID`) e aggiunge i dettagli di `wave-gate`. Gate `notification` e `none`: solo i passi.
- **E6 — Gruppi ammessi nei piani di assegnazione.** Un responsabile può assegnare agenti del proprio gruppo, del pool, del gruppo `contesto` (hub e trasversali, 5.1 del documento principale) e dei gruppi `browser` e `studio` (7.7 e 7.9: "lo chiama un responsabile"), più le eccezioni delle schede di 01: `ArchitectureLead` → `CloudPlatformEngineer`; `QualityLead` → `TechnicalWriter`; `DeliveryLead` → `PlaywrightTest`, `OnPremInfrastructure`. Gruppi propri: `ProductLead` → `prodotto`, `business`; `ArchitectureLead` → `architettura`; `DevelopmentLead` → `sviluppo`, `specialisti`; `QualityLead` → `qualita`; `DeliveryLead` → `rilascio`; `PortingLead` → `porting`. `EngineeringManager` può assegnare qualsiasi agente tranne `OversightMonitor`. Nessun responsabile assegna un altro manager né `OversightMonitor`.
- **E7 — Tipi di compito ammessi per agente.** Un `task_type` è ammesso se è in `task_types` di `models.yaml` e, per i tipi protetti `design` e `final_review`, se il predefinito della gamma dell'agente non è `haiku`. Motivo: 15.2 cita l'esempio `design` per `DependencyManager` senza dare una tabella; la regola lo rifiuta (`DependencyManager` ha predefinito `haiku`) senza inventare una tabella per 99 agenti.
- **E8 — Rilievi bloccanti.** Un `FND` blocca se ha `status: open`, `duplicate_of` vuoto e gravità `critical` o `important`. `gates.blocking_severity` è protetto (00 §12.2: `critical` e `important` bloccano sempre), quindi il valore non allarga né restringe questo insieme.
- **E9 — Riferimenti ai contratti.** Una voce di interfaccia nel file di wave cita un contratto con `[contratto: <nome>-vN]` alla fine della riga. `contracts-check.py` richiede la citazione su ogni voce di "Riceve dalle wave precedenti" e su ogni voce "Usa:" che indica come produttore un task di un'altra wave (`(Wnn-Tnn)` con `Wnn` diverso dalla wave del file). Citazione mancante o file `progetto/contratti/<nome>-vN.*` assente → `CONTRACT_MISSING`; esiste `<nome>-vM` con M > N → `CONTRACT_VERSION_MISMATCH`. Motivo: la spec dà i codici ma non dice come una wave cita un contratto.
- **E10 — Pacchetto di revisione e regole del routing.** `review-package.py` scrive `stato/wave/<task>-<head7>.package.md` (formato nel Task 5). `route-reviewers.py` legge un pacchetto o un diff unificato semplice. Le chiavi dentro un `match` sono alternative (basta una). `new_modules`: il diff aggiunge (`new file mode`) un file che apre un modulo (`__init__.py`, `index.ts`, `index.js`, `mod.rs`, `go.mod`, `package.json`, `pyproject.toml`, `Cargo.toml`). `public_api_changed`: una riga aggiunta o tolta, fuori dai file di test, che inizia (dopo gli spazi) con `def <lettera>`, `class <Maiuscola>`, `export ` o `public `, oppure un file toccato sotto `**/openapi*` o `.team-memory/progetto/contratti/**`. `deprecated_apis`: una riga aggiunta che contiene `deprecat` (senza maiuscole). `requirements_category` si confronta con `--req-categories` (elenco separato da virgole, passato da `QualityLead` con le categorie degli `NFR` del task). `optional_reviewers` entrano solo con `--browser-tests`. `before` si restituisce ogni volta che la sua regola scatta. Priorità 2 per gli agenti di `avt.agents.SECURITY` e per `TestingRegression`, `ResourceConcurrency`, `InductionAlgorithmic`, `IntegrationDependencies`, `DataEncodingFormat`, `ComplianceRegulatory`, `E2EQuality`; 3 per gli altri.
- **E11 — Uscita della wave e risultati degli strumenti.** `wave-gate.py` legge i risultati degli strumenti di livello 3 da `stato/wave/<W>.tools/<strumento>.json` (un JSON del contratto 7.1 per strumento; li scriverà `run-checks.py --level 3` nel piano 1C-4). Per ogni strumento di `checks.level3` di `project.yaml`: file assente, `not_run` o `error` → `REQUIRED_TOOL_NOT_RUN`; `fail` → `TESTS_FAILING` con il nome dello strumento. `checks.level3` vuoto o assente → un `REQUIRED_TOOL_NOT_RUN` "nessuno strumento di livello 3 configurato" (00 §9: vuoto = `not_run`, che non vale mai come successo). `TESTS_FAILING` scatta anche quando l'ultimo `finish` di un task nel registro ha `tests=n/m` con n < m. `POST_CODE_STEP_MISSING`: in `done` dello scheduler mancano, con stato soddisfacente e avvio dopo l'ultimo `complete` dei task della wave, `DependencyManager`, `SecuritySAST` e `TestingRegression` su `<W>-post-code` e `RefactoringSynthesizer` su `<W>-review`; un ruling `salto:sviluppo:<Agente>` vale come passo eseguito. Per l'ordine nel tempo lo scheduler conserva `started` nelle voci di `done` (modifica del Task 8).
- **E12 — Consumo dei token.** Il nuovo comando `budget.py add --agent A --task T --tokens N [--model M]` registra il consumo di un agente in `stato/budget.json` (con lock) e ricalcola `tight`, che `model-select.py` legge già. L'`EngineeringManager` lo esegue dopo ogni `scheduler.py done` con il conteggio dei token restituito dallo strumento `Agent`. `tight` vale `true` dall'80% del budget (`budget.run_max_tokens`). `check` e `report` sono in sola lettura. Stima senza storico: 20000 token per `haiku`, 60000 per `sonnet`, 120000 per `opus` (modello predefinito dell'agente), con `NO_HISTORY`. Motivo: la spec dà `estimate`, `report` e `check`, ma nessun comando registra il consumo, quindi `check` non avrebbe dati.

## Lacune della spec segnalate (da riportare in 1D)

- **G7** La sezione 10 del file 00 non ha `FeatureResearch`, `IaCArchitect` e `OversightMonitor`, che 7.1 del documento principale (revisione 3) mette nel flusso `new-project`. Questi agenti non sono nel nucleo (G4 del piano 1B): restano fuori da `profiles.yaml` fino alla fase che li installa.
- **G8b** Il gate dei requisiti (01 §3.6) usa `req-doc.py`, `req-lint.py` e `req-coverage.py` (piano 1C-3). `phase-gate.py requisiti` controlla solo passi, approvazione e blocchi: l'esito di `requirements-gate` lo legge `ProductLead`.
- **G9** E2, E5, E9, E10, E11 e E12 decidono formati e regole che la spec lascia aperti: vanno riportati nella spec v5.0.0.

## Review Focus

1. **Percorsi con spazi e radici Windows** (la cartella del repository è `multi ag plugin`): `review-package.py` passa i percorsi a `git` come argomenti di lista, mai come stringa di shell; `task-brief.py` accetta il file di wave sia relativo alla radice sia assoluto, anche con lettera di unità in minuscolo (Task 5).
2. **Progetto senza configurazione o con configurazione rotta**: `flow-profile.py <flusso>` senza `profiles.yaml` → `not_run` con `CONFIG_MISSING` (mai un profilo inventato); YAML non valido o agente sconosciuto → `error` con `CONFIG_INVALID`; `init` ripetuto non sovrascrive i file modificati dall'utente (Task 2, 3).
3. **File di wave scritto a mano con piccole differenze**: righe con `*` al posto di `-`, spazi in coda, titolo del task con trattino lungo, campi mancanti. Il lettore riconosce le varianti di punteggiatura dei titoli e segnala un campo mancante come problema del task, senza traceback (Task 1).
4. **Gate che non deve mai passare per sbaglio**: nessuna voce in `done`, stato `BLOCKED` o `error` in `done`, approvazione con risposta `reject` dopo una positiva più vecchia, strumento di livello 3 mancante, nessuno strumento configurato: ogni caso dà `fail` con il codice giusto (Task 8, 9).
5. **Diff che non sono codice o sono enormi**: pacchetto con file binari (`Binary files ... differ`), file rinominati, righe `\ No newline at end of file`, diff da 5 MB: `route-reviewers.py` li legge senza errori e i pattern di contenuto guardano solo le righe aggiunte (Task 6).

---

## Struttura dei file

```
plugins/agentic-virtual-team/
├── lib/avt/
│   ├── waves.py            # lettura dei file di wave e dell'indice (Task 1)
│   ├── globs.py            # glob con ** (Task 1)
│   ├── flows.py            # profili, condizioni, risoluzione, init (Task 2-3)
│   ├── assignments.py      # validazione dei piani di assegnazione (Task 4)
│   ├── briefs.py           # brief dei task e pacchetti di revisione (Task 5)
│   ├── diffs.py            # lettura di diff e pacchetti (Task 6)
│   ├── routing.py          # tabella dei revisori (Task 6)
│   ├── contracts.py        # controllo dei contratti (Task 7)
│   ├── findings.py         # lettura dei rilievi e regola E8 (Task 8)
│   ├── trace.py            # ID dei requisiti nei test (Task 8)
│   ├── wavegate.py         # controllo di uscita della wave (Task 8)
│   ├── phasegate.py        # gate di fase (Task 9)
│   ├── budget.py           # consumo e stime (Task 10)
│   └── scheduler.py        # + started nelle voci di done (Task 8)
├── skills/
│   ├── orchestrate-flow/scripts/flow-profile.py, phase-gate.py      (Task 2, 3, 9)
│   ├── orchestrate-flow/templates/project.yaml, profiles.yaml, routing.yaml   (Task 2, 3)
│   ├── lead-planning/scripts/validate-assignment.py                 (Task 4)
│   ├── wave-execution/scripts/task-brief.py, review-package.py      (Task 5)
│   ├── reviewer-routing/scripts/route-reviewers.py                  (Task 6)
│   ├── contract-first/scripts/contracts-check.py                    (Task 7)
│   ├── wave-exit-gate/scripts/wave-gate.py                          (Task 8)
│   └── budget-control/scripts/budget.py                             (Task 10)
└── tests/
    ├── test_waves.py, test_globs.py, test_flows.py, test_assignments.py, test_briefs.py,
    ├── test_routing.py, test_contracts.py, test_wavegate.py, test_phasegate.py, test_budget.py
    └── fixtures/waves/wave-03-ordini.md   # file di wave d'esempio (Task 1), riusato dai Task 4-9
```

Un modulo `lib/avt/X.py` si testa importandolo; lo script si testa con il fixture `run_script` di `tests/conftest.py` (almeno un caso `pass`, un caso `fail` con il suo codice e il caso senza argomenti nel test di contratto).

---

### Task 1: Lettura dei file di wave e glob

**Files:**
- Create: `lib/avt/waves.py`, `lib/avt/globs.py`, `tests/fixtures/waves/wave-03-ordini.md`, `tests/fixtures/waves/00-indice.md`
- Test: `tests/test_waves.py`, `tests/test_globs.py`

**Interfaces:**
- Produces:
  - `waves.Task` (dataclass): `id: str`, `title: str`, `agent: str | None`, `creates: list[str]`, `modifies: list[str]`, `tests: list[str]`, `uses: list[str]`, `produces: list[str]`, `requirements: list[str]`, `text: str` (la sezione del task alla lettera, dal titolo `### ` esclusa la sezione successiva), `problems: list[str]`. Proprietà `files -> list[str]` = `creates + modifies + tests` senza duplicati, nell'ordine.
  - `waves.Wave` (dataclass): `path: Path`, `meta: dict` (frontmatter), `id: str`, `sections: dict[str, str]` (titolo `## ` → testo), `receives: list[str]` (voci di "Riceve dalle wave precedenti"), `tasks: dict[str, Task]` (in ordine di file).
  - `waves.parse_wave(path: Path) -> Wave`: frontmatter con `avt.entries.read_entry`; `AvtError("WAVE_INVALID", ..., status="fail")` se manca il frontmatter, se `type` non è `wave` o se `id` non è nella forma `W\d{2,}`.
  - `waves.find_wave(root: Path, wave_id: str) -> Path`: il file `docs/waves/wave-*.md` con `id` uguale a `wave_id`; nessuno → `AvtError("WAVE_NOT_FOUND", ..., status="fail")`; più di uno → `AvtError("WAVE_INVALID", ...)`.
  - `waves.parse_index(root: Path) -> dict`: frontmatter di `docs/waves/00-indice.md` (`{}` se il file non c'è).
  - `globs.match(pattern: str, path: str) -> bool`: separatore `/` (i `\` del percorso diventano `/`); `**/` vale zero o più cartelle, `**` alla fine vale tutto, `*` e `?` non attraversano `/`; confronto sensibile alle maiuscole. `globs.match_any(patterns, path) -> bool`.

- [ ] **Step 1: Fixture.** `tests/fixtures/waves/wave-03-ordini.md` è l'esempio della sezione 5.2 del file 00 copiato alla lettera, più un secondo task:

```markdown
### W03-T01 — Elenco ordini
* **Agente:** BackendEngineer · **Complessità stimata:** 0.40 · **Modello proposto:** sonnet
* **File:** crea `src/ordini/elenco.py`; modifica `src/ordini/router.py`; test `tests/ordini/test_elenco.py`
* **Interfacce:**
  * Usa: `get_session()` (W01-T03) [contratto: db-sessione-v1]
  * Produce: `list_orders(page: int) -> list[Order]`
* **Requisiti:** REQ-0010, REQ-0011
```

posto **prima** di `W03-T02` (titolo con trattino lungo e punti elenco con `*`: Review Focus 3). Alla voce "Usa:" di `W03-T02` aggiungi ` [contratto: db-sessione-v1]` dopo `(W01-T03)` e ` [contratto: auth-v2]` dopo `(W02-T01)`; alle due voci di "Riceve dalle wave precedenti" le stesse citazioni. `00-indice.md` è l'esempio 5.1 con `waves: [W01, W02, W03]`.

- [ ] **Step 2: Test che falliscono.** In `tests/test_waves.py`:
  - `test_parse_fixture`: `w = parse_wave(FIXTURE)`; `w.id == "W03"`; `list(w.tasks) == ["W03-T01", "W03-T02"]`; `w.tasks["W03-T02"].creates == ["src/ordini/export.py"]`, `.modifies == ["src/ordini/router.py"]`, `.tests == ["tests/ordini/test_export.py"]`, `.agent == "BackendEngineer"`, `.requirements == ["REQ-0012"]`; `w.tasks["W03-T01"].requirements == ["REQ-0010", "REQ-0011"]`; `w.tasks["W03-T01"].uses == ["`get_session()` (W01-T03) [contratto: db-sessione-v1]"]`; `w.receives` ha 2 voci; `"## Vincoli globali"` non è in `w.tasks["W03-T02"].text` e `"Passo 5: commit"` sì.
  - `test_missing_field_is_a_problem`: un task senza riga `**File:**` → `problems == ["campo File mancante"]`, nessuna eccezione.
  - `test_not_a_wave`: frontmatter con `type: wave_index` → `AvtError` con `code == "WAVE_INVALID"`.
  - `test_find_wave`: copia del fixture in `docs/waves/` → percorso giusto; `find_wave(root, "W09")` → `WAVE_NOT_FOUND`.
  In `tests/test_globs.py`: `match("**/*.sql", "a.sql")`, `match("**/*.sql", "db/x/a.sql")`, `match(".github/workflows/**", ".github/workflows/ci.yml")`, `match("**/migrations/**", "app/migrations/0001.py")`, `match("**/requirements*.txt", "requirements-dev.txt")`, `match("**/*.tsx", "src\\a.tsx")` veri; `match("*.sql", "db/a.sql")`, `match("**/Dockerfile", "Dockerfile.dev")` falsi.

- [ ] **Step 3: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_waves.py plugins/agentic-virtual-team/tests/test_globs.py -v` → FAIL (`ModuleNotFoundError`).

- [ ] **Step 4: Implementa `globs` e `waves`.** Titolo del task: regex `^###\s+(W\d{2,}-T\d{2,})\s*[:\-–—]\s*(.+?)\s*$`. Righe di campo: punto elenco `-` o `*`, poi `**Nome:**`; i valori tra backtick sono i percorsi. Nella riga `File:` il percorso appartiene al gruppo dell'ultima parola chiave che lo precede (`crea`, `modifica`, `test`). `Agente:` termina al primo `·`. `Requisiti:` = tutti gli ID `REQ-\d{4}` e `NFR-\d{4}`. Le voci "Usa:"/"Produce:" sono i punti elenco annidati dopo `Usa:`/`Produce:` oppure il testo sulla stessa riga; si conservano alla lettera senza il punto elenco e senza `Usa:`/`Produce:`.

- [ ] **Step 5: Verifica che passano.** Stesso comando → PASS.

- [ ] **Step 6: Commit.** `feat(waves): parse wave files and glob patterns`

---

### Task 2: Profili dei flussi e `flow-profile.py <flusso>`

**Files:**
- Create: `lib/avt/flows.py`, `skills/orchestrate-flow/templates/profiles.yaml`, `skills/orchestrate-flow/scripts/flow-profile.py`
- Modify: `skills/orchestrate-flow/SKILL.md`, `skills/orchestrate-flow/references/flows/*.md` (solo se in contrasto con il profilo), `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_flows.py`

**Interfaces:**
- Consumes: `avt.config.load_yaml`, `avt.config.load_project`, `avt.agents.AGENTS`.
- Produces:
  - `flows.RUNTIME_FACTS = ("wave", "smoke_tests_requested", "architecture_changed", "browser_tests_requested")`.
  - `flows.load_profiles(root: Path) -> dict`: legge `config/profiles.yaml`; assente → `AvtError("CONFIG_MISSING", ..., status="not_run")`; struttura non valida o agente sconosciuto → `AvtError("CONFIG_INVALID", ...)`.
  - `flows.evaluate(expr: str, project: dict, facts: dict[str, str]) -> bool | str`: `True`, `False` oppure `"runtime"` (E2); `CONDITION_INVALID` (`fail`).
  - `flows.resolve(root: Path, flow: str, facts: dict[str, str]) -> dict` → `{"id", "phases": [{"id", "lead", "per_wave", "gate", "gate_when", "steps": [Step]}], "skipped": [{"phase", "agents", "when"}]}` dove `Step = {"agents": [str], "parallel": bool, "optional": bool, "instances": str | None, "priority": int | None, "dynamic": "developers_from_plan" | "plus_routing" | None, "when": str | None, "condition": True | "runtime"}`. I passi con condizione `False` vanno in `skipped`. Un passo `plus_routing` conserva i suoi `agents`. Flusso assente → `AvtError("FLOW_UNKNOWN", "Flusso non disponibile nel nucleo: <f>", status="fail")`.
  - `flows.record(root: Path, flow: str, facts: dict, resolved: dict) -> Path`: scrive `stato/flusso.json` (E1).
  - `flows.load_recorded(root: Path) -> dict`: legge `stato/flusso.json`; assente → `AvtError("FLOW_NOT_RECORDED", ..., status="not_run")`.
  - CLI: `flow-profile.py [--root R] <flusso> [--fact nome=valore ...] [--record]` → `pass`, extra `{"flow": <resolved>, "recorded": <percorso o null>}`; `summary` con numero di fasi e di passi saltati. `--fact` non nella forma `nome=valore` o con nome non in `RUNTIME_FACTS` → `ARGS_INVALID`.

- [ ] **Step 1: Modello `profiles.yaml`** (`schema_version: 1`, chiave `flows`). `new-project`: il testo della sezione 10 del file 00 alla lettera, con una modifica: nella fase `sviluppo` il passo `- [BestPracticeIdiomatic]` dopo il primo `- [ContextKnowledge]`. Gli altri flussi:

```yaml
  feature:
    phases:
      - id: contesto
        steps:
          - [ContextKnowledge]
        gate: none
      - id: requisiti
        lead: ProductLead
        steps:
          - [RequirementsElicitation]
          - [RequirementsQuality]
        gate: approval
      - id: architettura
        lead: ArchitectureLead
        steps:
          - [ArchitectureModeling]
        gate: approval
        gate_when: "architecture_changed"
      - id: piano
        lead: DevelopmentLead
        steps:
          - [WavePlanner]
        gate: none
      - id: sviluppo
        lead: DevelopmentLead
        per_wave: true
        steps:                       # come new-project.sviluppo, senza DevEnvironment e CIPipelineEngineer
          - [ContextKnowledge]
          - [BestPracticeIdiomatic]
          - developers_from_plan: true
          - [DependencyManager]
          - parallel: [SecuritySAST, KnowledgeSecurity, SupplyChainSecurity, TestingRegression, E2EQuality, ResourceConcurrency]
            plus_routing: true
          - [RefactoringSynthesizer]
          - [ContextKnowledge]
          - parallel: [DecisionScribe, LessonsLearned, TeamEvaluator]
            priority: 4
        gate: wave_exit
      - id: accettazione
        lead: QualityLead
        steps:
          - [AcceptanceTraceability]
          - [DecisionScribe]
        gate: none
  fix:
    phases:
      - id: contesto
        steps:
          - [ContextKnowledge]
        gate: none
      - id: sviluppo
        lead: DevelopmentLead
        steps:
          - [DebuggingRCA]
          - developers_from_plan: true
          - [TestingRegression]
          - parallel: []
            plus_routing: true
          - [LessonsLearned]
          - [DecisionScribe]
        gate: none
  review:
    phases:
      - id: contesto
        steps:
          - [ContextKnowledge]
        gate: none
      - id: revisione
        lead: QualityLead
        steps:
          - [ModelBudgetMeta]
          - parallel: []
            plus_routing: true
          - [RefactoringSynthesizer]
          - [TestingRegression]
          - [PRGitOps]
        gate: none
  ingest-docs:
    phases:
      - id: contesto
        steps:
          - parallel: [DocumentIngestion]
            instances: per_document_group
          - [DocumentSynthesis]
          - [ContextKnowledge]
          - [DecisionScribe]
        gate: none
```

Valori ammessi di `gate`: `approval`, `notification`, `wave_exit`, `none` (in YAML `null` vale `none`). Chiavi ammesse di un passo in forma di mappa: `parallel`, `instances`, `optional`, `when`, `priority`, `plus_routing`, `developers_from_plan`; altre chiavi → `CONFIG_INVALID`. Chiavi ammesse di una fase: `id`, `lead`, `steps`, `gate`, `gate_when`, `per_wave`.

- [ ] **Step 2: Test che falliscono** (in `tests/test_flows.py`, con un `profiles.yaml` copiato dal modello in `project_root/.team-memory/config/`):
  - `test_evaluate`: `evaluate("stack.cloud != none", {"stack": {"cloud": "aws"}}, {}) is True`; con `cloud: none` → `False`; con `stack` assente → `False`; `evaluate("wave == first", {}, {}) == "runtime"`; con `{"wave": "first"}` → `True`; `evaluate("smoke_tests_requested", {}, {"smoke_tests_requested": "false"}) is False`; `evaluate("stack.cloud >= 2", {}, {})` e `evaluate("foo == 1", {}, {})` → `CONDITION_INVALID`.
  - `test_resolve_new_project_cloud_none`: `project.yaml` con `stack: {cloud: none}` → nella fase `architettura` nessun passo con `CloudPlatformEngineer`, che è in `skipped`; la fase `sviluppo` ha `per_wave: True`, gate `wave_exit` e il passo `[DevEnvironment, CIPipelineEngineer]` con `condition == "runtime"`.
  - `test_resolve_all_core_flows`: `resolve` di `new-project`, `feature`, `fix`, `review`, `ingest-docs` non solleva; ogni agente citato è in `AGENTS`.
  - `test_unknown_flow`: `resolve(root, "port", {})` → `FLOW_UNKNOWN`, status `fail`.
  - `test_profiles_missing`: senza `profiles.yaml` → `CONFIG_MISSING`, status `not_run`.
  - `test_profile_unknown_agent`: un passo `[Ghost]` → `CONFIG_INVALID`.
  - `test_cli_record`: `run_script("skills/orchestrate-flow/scripts/flow-profile.py", "feature", "--fact", "architecture_changed=false", "--record")` → uscita 0; `stato/flusso.json` esiste con `"flow": "feature"` e `facts == {"architecture_changed": "false"}`; senza `--record` il file non viene creato.
  - `test_cli_bad_fact`: `--fact pippo=1` → uscita 2, `ARGS_INVALID`.

- [ ] **Step 3: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_flows.py -v` → FAIL.

- [ ] **Step 4: Implementa `flows.py` e `flow-profile.py`** (senza `init`, che arriva nel Task 3). Il primo posizionale è il flusso.

- [ ] **Step 5: Aggiorna la skill.** In `orchestrate-flow/SKILL.md`: togli il paragrafo "Disponibilità nel piano 1B" e le frasi "finché lo script manca/non è disponibile" su `flow-profile.py`; il comando di lettura del profilo diventa `... flow-profile.py" --root "${CLAUDE_PROJECT_DIR}" <flusso> --record [--fact <nome>=<valore>]`, con una riga sui fatti di E2 e su `condition: "runtime"` ("valutala tu, prima di mettere in coda il passo"). Nella tabella Script aggiungi `--record` e `--fact`. Lascia per ora le frasi su `phase-gate.py` (Task 9) e su `init` (Task 3). Togli `flow-profile.py` da `pending-scripts.yaml`; aggiungi lo script a `SCRIPTS` e `READ_ONLY_COMMANDS` (`["feature"]`) di `test_contract_all_scripts.py`.

- [ ] **Step 6: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → tutto PASS.

- [ ] **Step 7: Commit.** `feat(orchestrate-flow): flow profiles for core flows and flow-profile.py`

---

### Task 3: Inizializzazione della configurazione (`flow-profile.py init`)

**Files:**
- Create: `skills/orchestrate-flow/templates/project.yaml`, `skills/orchestrate-flow/templates/routing.yaml`
- Modify: `lib/avt/flows.py`, `skills/orchestrate-flow/scripts/flow-profile.py`, `skills/orchestrate-flow/SKILL.md`, `skills/new-project/SKILL.md`
- Test: `tests/test_flows.py`

**Interfaces:**
- Produces:
  - `flows.TEMPLATES_DIR: Path` = `<plugin>/skills/orchestrate-flow/templates`.
  - `flows.init_config(root: Path) -> dict` → `{"created": [nomi di file], "existing": [nomi di file]}`; crea `config/` se manca.
  - `flows.models_yaml_text() -> str`: `schema_version: 1`, `defaults: {min: haiku, default: sonnet, max: opus}`, `agents:` una riga per ognuno dei 99 agenti in ordine di catalogo (`{min, default, max}` da `DEFAULT_MODEL_RANGES`), `task_types:` da `TASK_TYPE_SHIFT`. Il testo, riletto con `config.load_models`, restituisce le stesse gamme.
  - CLI: `flow-profile.py init` → `pass`, extra `{"created", "existing"}`, un `Detail("CONFIG_EXISTS", "warning", ..., <file>)` per ogni file già presente.

- [ ] **Step 1: Modelli.** `routing.yaml` = il blocco YAML della sezione 11 del file 00 alla lettera. `project.yaml`:

```yaml
schema_version: 1
name: "{name}"
language: it
profile: cloud                       # cloud | local | hybrid
stack:
  languages: []
  frameworks: []
  databases: []
  cloud: none                        # aws | gcp | azure | none
  package_managers: []
checks:                              # strumenti per livello (13.2); vuoto = not_run, mai un successo
  level1: {}
  level2: {}
  level3: []
  level4: []
environments: {}
dast_allowlist: []                   # mai production
mcp:
  required: [playwright, chrome-devtools, context7, github]
  optional: []
plugins: [agentic-virtual-team]
user_approvals:                      # punti [A] (protetti: si possono solo aggiungere)
  mandatory: [requisiti, architettura, rilascio-produzione]
  notify: [piano, accettazione]
```

`{name}` è l'unico segnaposto: il nome della cartella del progetto in minuscolo, con i caratteri non `[a-z0-9]` trasformati in `-`, senza `-` ripetuti né in testa o in coda (`multi ag plugin` → `multi-ag-plugin`).

- [ ] **Step 2: Test che falliscono:**
  - `test_init_creates_all`: in un progetto vuoto `init_config` → `created == ["project.yaml", "profiles.yaml", "routing.yaml", "models.yaml"]`; `config.load_project(root)["name"] == "project"`; `config.load_models(root)["agents"] == DEFAULT_MODEL_RANGES`; `flows.resolve(root, "new-project", {})` non solleva.
  - `test_init_keeps_existing`: `project.yaml` scritto prima con `name: mio` → dopo `init_config` contiene ancora `name: mio` ed è in `existing`.
  - `test_cli_init_twice`: il secondo `run_script(..., "init")` esce con 0 e ha 4 dettagli `CONFIG_EXISTS`.
  - `test_init_name_slug`: radice `tmp_path / "Multi Ag Plugin"` → `name: multi-ag-plugin`.

- [ ] **Step 3: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_flows.py -v` → FAIL sui test nuovi.

- [ ] **Step 4: Implementa** `init_config` e il ramo `init` della CLI (`init` come primo posizionale; `--fact` e `--record` con `init` → `ARGS_INVALID`). Ogni file si scrive con `atomic_write_text` solo se non esiste.

- [ ] **Step 5: Aggiorna le skill.** `orchestrate-flow/SKILL.md`: il passo di inizializzazione perde la riserva "quando sarà disponibile" e dice che `init` non sovrascrive (codice `CONFIG_EXISTS`) e che `stack` e `checks` vanno completati prima della prima wave. `new-project/SKILL.md`: togli la nota "nel piano 1B lo script non c'è ancora".

- [ ] **Step 6: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → PASS.

- [ ] **Step 7: Commit.** `feat(orchestrate-flow): flow-profile.py init creates the project configuration`

---

### Task 4: `validate-assignment.py`

**Files:**
- Create: `lib/avt/assignments.py`, `skills/lead-planning/scripts/validate-assignment.py`
- Modify: `skills/lead-planning/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_assignments.py`

**Interfaces:**
- Consumes: `waves.find_wave`, `waves.parse_wave`, `Task.files`, `config.load_models`, `agents.AGENTS`, `agents.DEFAULT_MODELS`.
- Produces:
  - `assignments.LEAD_GROUPS: dict[str, frozenset[str]]`, `assignments.SHARED_GROUPS = frozenset({"pool", "contesto", "browser", "studio"})`, `assignments.LEAD_EXTRA: dict[str, frozenset[str]]` con i valori di E6.
  - `assignments.allowed(lead: str, agent: str) -> bool` (E6).
  - `assignments.task_type_allowed(models: dict, agent: str, task_type: str) -> bool` (E7; il predefinito è il secondo elemento della gamma in `models["agents"][agent]`).
  - `assignments.validate(root: Path, plan: dict, lead: str) -> list[Detail]`: un `Detail` per problema, `severity: "error"`, `where` = ID del task.
  - CLI: `validate-assignment.py validate <piano.yaml> --lead L` → `pass` senza problemi, `fail` con i dettagli; file assente o YAML non valido → `fail` con `PLAN_INVALID`.

Regole di `validate`, in quest'ordine per ogni assegnazione: campi `task`, `agent`, `task_type`, `done_when` presenti (manca `done_when` o è vuoto → `MISSING_DONE_WHEN`; mancano gli altri → `PLAN_INVALID`); `agent` nel catalogo (`AGENT_UNKNOWN`); `allowed(lead, agent)` (`AGENT_NOT_IN_GROUP`); `task_type_allowed` (`TASK_TYPE_NOT_ALLOWED`). Sul piano: `plan["lead"] != lead` → `PLAN_INVALID`; ID di task ripetuto → `PLAN_INVALID`; cicli in `depends_on` tra i task del piano (le dipendenze verso task fuori dal piano sono ammesse) → `DEPENDENCY_CYCLE` con i task del ciclo; due task che condividono un file e non dipendono l'uno dall'altro, neanche in modo transitivo → `FILE_OVERLAP_PARALLEL` con il file. I file di un task sono `assignment["files"]` se presente, altrimenti `Task.files` del file di wave trovato con `plan["wave"]` (piano senza `wave` e senza `files` → nessun controllo dei file per quel task).

- [ ] **Step 1: Test che falliscono** (piano YAML scritto in `tmp_path`, fixture di wave copiata in `docs/waves/`):
  - `test_valid_plan`: il piano della sezione 6.2 del file 00 con `lead: DevelopmentLead` e i due task del fixture, `W03-T02` con `depends_on: [W03-T01]` → nessun dettaglio (i due task condividono `src/ordini/router.py`, ma sono in sequenza).
  - `test_overlap_parallel`: stesso piano senza `depends_on` → un `FILE_OVERLAP_PARALLEL` con `src/ordini/router.py` nel messaggio.
  - `test_agent_rules`: `agent: Ghost` → `AGENT_UNKNOWN`; `agent: ThreatModeling` con `lead: DevelopmentLead` → `AGENT_NOT_IN_GROUP`; `agent: SecuritySAST` (pool) e `agent: ContextKnowledge` → ammessi; `QualityLead` con `TechnicalWriter` → ammesso; `ProductLead` con `OversightMonitor` → `AGENT_NOT_IN_GROUP`.
  - `test_task_types`: `DependencyManager` con `design` → `TASK_TYPE_NOT_ALLOWED`; `WavePlanner` con `design` → ammesso; `BackendEngineer` con `teleport` → `TASK_TYPE_NOT_ALLOWED`.
  - `test_cycle_and_done_when`: T01 dipende da T02 e T02 da T01 → `DEPENDENCY_CYCLE`; `done_when: ""` → `MISSING_DONE_WHEN`.
  - `test_cli`: piano valido → uscita 0; piano con sovrapposizione → uscita 1 e `details[0]["code"] == "FILE_OVERLAP_PARALLEL"`; file inesistente → uscita 1, `PLAN_INVALID`.

- [ ] **Step 2: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_assignments.py -v` → FAIL.

- [ ] **Step 3: Implementa** `assignments.py` e lo script.

- [ ] **Step 4: Aggiorna.** `lead-planning/SKILL.md`: una sezione breve "Chi puoi assegnare" con la regola E6 e "Tipi di compito" con E7; `PLAN_INVALID` nella tabella dei codici. Togli lo script da `pending-scripts.yaml`; aggiungilo al test di contratto (`READ_ONLY_COMMANDS`: `["validate", "piano.yaml", "--lead", "DevelopmentLead"]`).

- [ ] **Step 5: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → PASS.

- [ ] **Step 6: Commit.** `feat(lead-planning): validate-assignment.py checks lead assignment plans`

---

### Task 5: `task-brief.py` e `review-package.py`

**Files:**
- Create: `lib/avt/briefs.py`, `skills/wave-execution/scripts/task-brief.py`, `skills/wave-execution/scripts/review-package.py`
- Modify: `skills/wave-execution/SKILL.md`, `skills/dev-tracking/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_briefs.py`

**Interfaces:**
- Consumes: `waves.parse_wave`, `Wave.sections`, `Task.text`.
- Produces:
  - `briefs.write_brief(root: Path, wave_file: Path, task_id: str) -> tuple[Path, list[Detail]]`: scrive `stato/wave/<task>.brief.md`; task assente o di un'altra wave → `AvtError("TASK_NOT_FOUND", ..., status="fail")`.
  - `briefs.write_package(root: Path, base: str, head: str, task: str) -> tuple[Path, dict]` → percorso e `{"commits": int, "files": int}`; scrive `stato/wave/<task>-<head[:7]>.package.md`.
  - CLI `task-brief.py <file-wave> <task>` → extra `{"path"}`; CLI `review-package.py --base SHA --head SHA --task T` → extra `{"path", "commits", "files"}`.

Formato del brief (alla lettera):

```markdown
# Brief del task <task>

Wave: <W> · File di wave: <percorso relativo alla radice>

<Task.text alla lettera>

## Vincoli globali
<sezione "Vincoli globali" del file di wave alla lettera>

## Riceve dalle wave precedenti
<sezione alla lettera>

## Brief delle buone pratiche
- <percorso relativo di ogni stato/wave/<W>-buone-pratiche-*.md esistente, in ordine alfabetico>
```

Senza file di buone pratiche la sezione dice `- nessuno` e si aggiunge `Detail("NO_PRACTICE_BRIEF", "warning", ...)`.

Formato del pacchetto (alla lettera; i blocchi sono l'output di git):

````markdown
# Pacchetto di revisione <task>

- base: <sha completo di base>
- head: <sha completo di head>

## Commit
```
<git log --oneline base..head>
```

## Statistiche
```
<git diff --stat base..head>
```

## Diff
```diff
<git diff -U10 base..head>
```
````

Git si esegue con `subprocess.run(["git", "-C", str(root), ...], capture_output=True)` (Review Focus 1). `git` non installato → `AvtError("GIT_MISSING", ..., status="not_run")`; `rev-parse --verify <sha>^{commit}` fallito per `base` o `head` → `BASE_INVALID` (`fail`); `base` non antenato di `head` (`merge-base --is-ancestor`) → `BASE_INVALID`; diff vuoto → `EMPTY_DIFF` (`fail`).

- [ ] **Step 1: Test che falliscono:**
  - `test_brief`: fixture copiata in `docs/waves/`, un file `stato/wave/W03-buone-pratiche-python.md` → il brief contiene `### W03-T02`, la sezione "Vincoli globali" del fixture e la riga del file di buone pratiche; non contiene `### W03-T01`.
  - `test_brief_absolute_path`: lo stesso con il percorso assoluto del file di wave → stesso contenuto.
  - `test_brief_wrong_task`: `W04-T01` sul file di W03 → `TASK_NOT_FOUND`.
  - `test_package` (con un repository git creato nel test: `git init`, due commit; saltato con `pytest.skip` se `shutil.which("git")` è `None`): il pacchetto contiene `## Diff`, `- base: <sha del primo commit>` e il nome del file cambiato; extra `commits == 1`.
  - `test_package_errors`: `--base 0000000` → uscita 1, `BASE_INVALID`; `base == head` → uscita 1, `EMPTY_DIFF`; `base` e `head` invertiti → `BASE_INVALID`.
  - `test_package_root_with_spaces`: repository in `tmp_path / "con spazi"` → uscita 0.

- [ ] **Step 2: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_briefs.py -v` → FAIL.

- [ ] **Step 3: Implementa** `briefs.py` e i due script.

- [ ] **Step 4: Aggiorna.** `wave-execution/SKILL.md`: togli la riserva "possono non essere ancora disponibili"; indica il nome del file del pacchetto e il codice `NO_PRACTICE_BRIEF`. `dev-tracking/SKILL.md`: togli "in consegna nel piano 1C". Togli i due script da `pending-scripts.yaml`; aggiungili al test di contratto (`["docs/waves/wave-03-ordini.md", "W03-T02"]` e `["--base", "HEAD~1", "--head", "HEAD", "--task", "W03-T02"]`; nel test `test_missing_root_is_root_missing` la radice manca prima di toccare git).

- [ ] **Step 5: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → PASS.

- [ ] **Step 6: Commit.** `feat(wave-execution): task-brief.py and review-package.py`

---

### Task 6: `route-reviewers.py`

**Files:**
- Create: `lib/avt/diffs.py`, `lib/avt/routing.py`, `skills/reviewer-routing/scripts/route-reviewers.py`
- Modify: `skills/reviewer-routing/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_routing.py`

**Interfaces:**
- Consumes: `globs.match_any`, `checks.language_of` (piano 1B: estensione → linguaggio), `agents.AGENTS`, `agents.SECURITY`, `config.load_yaml`.
- Produces:
  - `diffs.FileChange` (dataclass): `path: str` (percorso nuovo; per i file cancellati il vecchio), `status: "added" | "modified" | "deleted" | "renamed"`, `binary: bool`, `added: list[str]`, `removed: list[str]` (righe senza il `+`/`-` iniziale).
  - `diffs.parse(text: str) -> list[FileChange]`: se il testo ha una riga `## Diff`, legge solo il blocco ` ```diff ` che la segue; altrimenti tutto il testo. Ignora `+++`, `---`, `\ No newline at end of file`; `Binary files ... differ` → `binary=True`.
  - `routing.PRIORITY_2: frozenset[str]` (E10); `routing.MODULE_MARKERS` (E10); `routing.TEST_GLOBS = ("**/test_*", "**/*_test.*", "**/*.test.*", "**/*.spec.*", "**/tests/**", "**/__tests__/**")`.
  - `routing.load_rules(root: Path) -> list[dict]`: `config/routing.yaml`; assente → `AvtError("CONFIG_MISSING", ..., status="not_run")`; chiave di `match` sconosciuta, agente sconosciuto o struttura non valida → `AvtError("ROUTING_INVALID", ...)` (status `error`).
  - `routing.route(rules, changes, tags: set[str], req_categories: set[str], browser_tests: bool) -> dict` → `{"reviewers": [{"agent", "priority", "rules": [indici delle regole, da 0]}], "before": [agenti], "optional": [agenti non attivati]}`; `reviewers` ordinati per `priority`, poi per primo indice di regola, senza duplicati (un agente attivato da più regole compare una volta con tutti gli indici).
  - CLI: `route-reviewers.py route --diff <file> [--tags T1,T2] [--req-categories C1,C2] [--browser-tests]` → `pass`, extra `{"reviewers", "before", "optional"}`; file assente → `fail` con `DIFF_NOT_FOUND`.

Chiavi di `match` (E10): `any_code` (un file non cancellato, non binario, con `checks.language_of(path)` diverso da `None`), `content_patterns` (sottostringa in una riga aggiunta), `globs`, `tags`, `requirements_category`, `new_modules`, `public_api_changed`, `deprecated_apis`. I file di test per `public_api_changed` sono quelli che corrispondono a `TEST_GLOBS`.

- [ ] **Step 1: Test che falliscono** (`routing.yaml` copiato dal modello del Task 3):
  - `test_parse_package`: un pacchetto con un file aggiunto, uno rinominato, un binario e una riga `\ No newline at end of file` → 3 `FileChange` con gli stati giusti e `binary` sul terzo.
  - `test_python_code`: diff che aggiunge `src/a.py` con la riga `for x in items:` → `reviewers` contiene, in quest'ordine, `TestingRegression` (2), `SecuritySAST` (2), `InductionAlgorithmic` (2), poi `BestPracticeIdiomatic` (3) (a parità di priorità vale il primo indice di regola, poi l'ordine nella regola); `before == []`.
  - `test_removed_line_does_not_match_content`: la riga `for x in items:` solo tolta → `InductionAlgorithmic` assente.
  - `test_manifest`: diff che modifica `package.json` → `before == ["DependencyManager"]`, `KnowledgeSecurity` e `IntegrationDependencies` presenti.
  - `test_frontend_optional`: `src/App.tsx` → `AccessibilityUX`, `Localization` presenti, `PlaywrightTest` in `optional`; con `browser_tests=True` → `PlaywrightTest` in `reviewers`.
  - `test_flags`: aggiunta di `src/billing/__init__.py` → `ArchitectureDesignPattern`; riga tolta `def export_orders(start, end):` in `src/ordini/export.py` → `DocAPIContract`; la stessa riga in `tests/test_x.py` → nessun `DocAPIContract`; `tags={"pii"}` → `ComplianceRegulatory`; `req_categories={"prestazioni"}` → `PerformanceProfiling`.
  - `test_routing_invalid`: `routing.yaml` con `match: {colour: red}` → `ROUTING_INVALID`; con il revisore `Ghost` → `ROUTING_INVALID`.
  - `test_big_diff`: un diff generato di 5 MB (100000 righe aggiunte) → `route` termina e restituisce un risultato (nessun limite di tempo nel test, solo l'assenza di errori).
  - `test_cli`: pacchetto valido → uscita 0 e `reviewers` non vuoto; `--diff` inesistente → uscita 1, `DIFF_NOT_FOUND`.

- [ ] **Step 2: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_routing.py -v` → FAIL.

- [ ] **Step 3: Implementa** `diffs.py`, `routing.py` e lo script.

- [ ] **Step 4: Aggiorna.** `reviewer-routing/SKILL.md`: comando con `--req-categories` e `--browser-tests`; una riga per ogni flag di E10 e per `optional`; `before` si restituisce quando la sua regola scatta (togli l'esempio "se un manifest è cambiato senza il lockfile"). Togli lo script da `pending-scripts.yaml`; test di contratto: `["route", "--diff", "pacchetto.md"]`.

- [ ] **Step 5: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → PASS.

- [ ] **Step 6: Commit.** `feat(reviewer-routing): route-reviewers.py applies the routing table to a diff`

---

### Task 7: `contracts-check.py`

**Files:**
- Create: `lib/avt/contracts.py`, `skills/contract-first/scripts/contracts-check.py`
- Modify: `skills/contract-first/SKILL.md`, `skills/wave-planning/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_contracts.py`

**Interfaces:**
- Consumes: `waves.parse_wave`, `Wave.receives`, `Task.uses`, `paths.area_path(root, "contratti")`.
- Produces:
  - `contracts.CITATION = re.compile(r"\[contratto:\s*([a-z0-9]+(?:-[a-z0-9]+)*)-v(\d+)\]")`.
  - `contracts.available(root: Path) -> dict[str, int]`: nome → versione più alta tra i file `<nome>-v<N>.<estensione>` di `progetto/contratti/`.
  - `contracts.check(root: Path, waves_dir: Path) -> list[Detail]` (regola E9; `where` = `<file di wave>` o `<task>`).
  - CLI: `contracts-check.py check --waves <cartella>` (relativa alla radice o assoluta) → `pass` / `fail`; cartella senza file `wave-*.md` → `not_run` con `NO_WAVES`; un file di wave non valido → `fail` con `WAVE_INVALID`.

- [ ] **Step 1: Test che falliscono** (fixture copiata in `docs/waves/`):
  - `test_all_cited`: contratti `db-sessione-v1.md` e `auth-v2.yaml` presenti → nessun dettaglio.
  - `test_missing_citation`: la voce "Riceve" `require_role(...)` senza citazione → `CONTRACT_MISSING`.
  - `test_missing_file`: `auth-v2.yaml` assente → `CONTRACT_MISSING` che nomina `auth-v2`.
  - `test_superseded`: esiste anche `auth-v3.yaml` → `CONTRACT_VERSION_MISMATCH` che nomina `auth-v2` e `auth-v3`.
  - `test_same_wave_use_needs_no_contract`: una voce "Usa:" con `(W03-T01)` senza citazione → nessun dettaglio.
  - `test_cli_no_waves`: cartella vuota → uscita 3, `NO_WAVES`.

- [ ] **Step 2: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_contracts.py -v` → FAIL.

- [ ] **Step 3: Implementa** `contracts.py` e lo script.

- [ ] **Step 4: Aggiorna.** `contract-first/SKILL.md`: sezione "Come una wave cita un contratto" con la forma `[contratto: <nome>-vN]` e dove è obbligatoria (E9); codice `NO_WAVES`. `wave-planning/SKILL.md`: nella descrizione del blocco Interfacce, la stessa forma per ogni interfaccia ricevuta da un'altra wave. Togli lo script da `pending-scripts.yaml`; test di contratto: `["check", "--waves", "docs/waves/"]`.

- [ ] **Step 5: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → PASS.

- [ ] **Step 6: Commit.** `feat(contract-first): contracts-check.py verifies contract citations in waves`

---

### Task 8: `wave-gate.py`

**Files:**
- Create: `lib/avt/findings.py`, `lib/avt/trace.py`, `lib/avt/wavegate.py`, `skills/wave-exit-gate/scripts/wave-gate.py`
- Modify: `lib/avt/scheduler.py` (`started` nelle voci di `done`), `skills/wave-exit-gate/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`, `tests/test_scheduler.py`
- Test: `tests/test_wavegate.py`

**Interfaces:**
- Consumes: `waves.find_wave`, `waves.parse_wave`, `ledger.read(root, wave) -> list[dict]` (piano 1A: chiavi `time`, `task`, `event`, `fields`), `routing.TEST_GLOBS`, `entries.read_entry`, `config.load_project`, `clock.parse_iso`, `scheduler.SATISFYING`.
- Produces:
  - `scheduler.done(...)`: la voce aggiunta a `state["done"]` ha anche `"started": entry.get("started")`. Nuova `scheduler.done_entries(root: Path) -> list[dict]` (copia di `state["done"]`).
  - `findings.load(root: Path) -> list[dict]` (frontmatter di ogni `rilievi/FND-*.md`; un file illeggibile → `AvtError("FINDING_INVALID", ...)`); `findings.blocking(items, wave: str | None = None, task: str | None = None) -> list[dict]` (E8).
  - `trace.requirement_refs(root: Path) -> dict[str, list[str]]`: ID nella forma `REQ-0012` o `REQ_0012` (e `NFR`) normalizzato a `REQ-0012` → file di test (`routing.TEST_GLOBS`) che lo contengono; esclude `.git`, `node_modules`, `.team-memory`, `.venv`, `venv`, `dist`, `build`; legge come testo UTF-8 con `errors="replace"`, salta i file oltre 2 MB.
  - `trace.skip_rulings(root: Path, phase: str) -> set[str]`: agenti con ruling attivo `subject: salto:<phase>:<Agente>` in `progetto/decisioni/RUL-*.md`.
  - `wavegate.POST_CODE = (("DependencyManager", "post-code"), ("SecuritySAST", "post-code"), ("TestingRegression", "post-code"), ("RefactoringSynthesizer", "review"))`.
  - `wavegate.check(root: Path, wave_id: str) -> list[Detail]` (regola E11 e codici di 01 §3.10, nell'ordine `TASK_NOT_COMPLETE`, `TESTS_FAILING`, `OPEN_BLOCKING_FINDING`, `REQ_NOT_COVERED`, `REQUIRED_TOOL_NOT_RUN`, `POST_CODE_STEP_MISSING`).
  - CLI: `wave-gate.py check --wave W` → `pass` senza dettagli, altrimenti `fail`.

- [ ] **Step 1: Test che falliscono.** In `tests/test_scheduler.py`: `test_done_keeps_started` (dopo `enqueue`, `start` e `done`, la voce di `done` ha `started` uguale a quello di `active`). In `tests/test_wavegate.py`, con un aiuto `_green(root)` che prepara una wave che passa: fixture in `docs/waves/`; registro con `complete` per `W03-T01` e `W03-T02` e `finish ... | tests=5/5`; `done` dello scheduler con i quattro passi di `POST_CODE` (stato `DONE`, `started` dopo l'ultimo `complete`); `project.yaml` con `checks.level3: [pytest]` e `stato/wave/W03.tools/pytest.json` con `status: pass`; `tests/test_ordini.py` che contiene `REQ_0010`, `REQ-0011` e `test_REQ_0012_x`.
  - `test_green_wave`: `check(root, "W03") == []`.
  - `test_task_not_complete`: senza il `complete` di `W03-T02` → `TASK_NOT_COMPLETE` con `where == "W03-T02"`.
  - `test_tests_failing`: ultimo `finish` di `W03-T01` con `tests=4/5` → `TESTS_FAILING`; `pytest.json` con `status: fail` → `TESTS_FAILING` che nomina `pytest`.
  - `test_blocking_finding`: un `FND` aperto `important` di `W03` → `OPEN_BLOCKING_FINDING`; lo stesso con `duplicate_of: FND-0001` o `severity: minor` → nessun dettaglio.
  - `test_req_not_covered`: senza `REQ-0011` nei test → `REQ_NOT_COVERED` con `REQ-0011`.
  - `test_tools`: `pytest.json` assente → `REQUIRED_TOOL_NOT_RUN`; con `status: not_run` → `REQUIRED_TOOL_NOT_RUN`; `checks.level3: []` → un `REQUIRED_TOOL_NOT_RUN`.
  - `test_post_code`: senza `SecuritySAST` → `POST_CODE_STEP_MISSING`; `SecuritySAST` con `started` prima dell'ultimo `complete` → `POST_CODE_STEP_MISSING`; senza `SecuritySAST` ma con ruling attivo `salto:sviluppo:SecuritySAST` → nessun dettaglio; `TestingRegression` con stato `BLOCKED` → `POST_CODE_STEP_MISSING`.
  - `test_cli`: wave verde → uscita 0; wave inesistente → uscita 1, `WAVE_NOT_FOUND`.

- [ ] **Step 2: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_wavegate.py plugins/agentic-virtual-team/tests/test_scheduler.py -v` → FAIL sui test nuovi.

- [ ] **Step 3: Implementa** la modifica allo scheduler, `findings.py`, `trace.py`, `wavegate.py` e lo script. I task da controllare sono quelli del file di wave. Per `TASK_NOT_COMPLETE` vale l'evento `complete` del registro. Il tempo dell'ultimo `complete` è il massimo `time` tra i `complete` dei task della wave; `started` si confronta con `clock.parse_iso`.

- [ ] **Step 4: Aggiorna.** `wave-exit-gate/SKILL.md`: dove stanno i risultati degli strumenti di livello 3 (`stato/wave/<W>.tools/<strumento>.json`, scritti da `run-checks.py` livello 3 nel piano 1C-4: fino ad allora il gate restituisce `REQUIRED_TOOL_NOT_RUN` e la wave non si chiude); quali agenti e task servono per `POST_CODE_STEP_MISSING` (E11). Togli lo script da `pending-scripts.yaml`; test di contratto: `["check", "--wave", "W01"]`.

- [ ] **Step 5: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → PASS.

- [ ] **Step 6: Commit.** `feat(wave-exit-gate): wave-gate.py checks the wave exit conditions`

---

### Task 9: `phase-gate.py`

**Files:**
- Create: `lib/avt/phasegate.py`, `skills/orchestrate-flow/scripts/phase-gate.py`
- Modify: `lib/avt/approvals.py` (`latest`), `skills/orchestrate-flow/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_phasegate.py`

**Interfaces:**
- Consumes: `flows.load_recorded`, `scheduler.done_entries`, `scheduler.halt_info`, `scheduler.SATISFYING`, `trace.skip_rulings`, `findings.load`, `findings.blocking`, `wavegate.check`.
- Produces:
  - `approvals.latest(root: Path, phase: str, kind: str = "approval") -> dict | None`: l'`APR` della fase e del tipo con ID più alto.
  - `phasegate.check(root: Path, phase: str, wave: str | None) -> tuple[list[Detail], dict]` → dettagli (con gravità) e `{"gate": str, "required": [agenti], "done": [agenti], "runtime": [agenti]}`.
  - CLI: `phase-gate.py <fase> [--wave W]` → `pass` se nessun dettaglio ha gravità `error`, altrimenti `fail`; extra = il dizionario sopra. Flusso non registrato → `not_run`, `FLOW_NOT_RECORDED`; fase assente nel flusso registrato → `fail`, `PHASE_UNKNOWN`.

Regole: E5. Ordine dei dettagli: `OPEN_BLOCKER`, `STEP_NOT_DONE` (uno per agente, `where` = agente), `APPROVAL_PENDING` / `APPROVAL_NEGATIVE`, poi i dettagli di `wavegate.check` per `wave_exit`, infine `CONDITION_RUNTIME` (`warning`). Il gate effettivo tiene conto di `gate_when` con i `facts` registrati in `stato/flusso.json`.

- [ ] **Step 1: Test che falliscono** (configurazione con `init_config`, flusso registrato con `flows.record`, voci di `done` scritte nello stato dello scheduler; le `APR` si creano con `approvals.create` da un messaggio con opzioni `A` e `reject`, perché `approvals.record` accetta solo l'ID di un'opzione):
  - `test_context_phase_passes`: `new-project`, fase `contesto`, `done` con `ContextKnowledge`, `DocumentIngestion`, `DocumentSynthesis` su task `contesto` → `pass`.
  - `test_step_not_done`: senza `DocumentSynthesis` → `STEP_NOT_DONE` con `where == "DocumentSynthesis"`; con `DocumentSynthesis` in stato `BLOCKED` → `STEP_NOT_DONE`; con ruling attivo `salto:contesto:DocumentSynthesis` → `pass`.
  - `test_lead_required`: fase `requisiti` senza `ProductLead` in `done` → `STEP_NOT_DONE` con `ProductLead`; `UXDesign` e `Prototyping` (opzionali) non richiesti.
  - `test_approval`: fase `requisiti` con tutti i passi: nessuna `APR` → `APPROVAL_PENDING`; `APR` senza risposta → `APPROVAL_PENDING`; risposta `reject` → `APPROVAL_NEGATIVE`; una `APR` approvata seguita da una nuova `APR` con `reject` → `APPROVAL_NEGATIVE`; ultima approvata → `pass`.
  - `test_gate_when`: `feature`, fase `architettura` con `ArchitectureLead` e `ArchitectureModeling` in `done` e fatto `architecture_changed=false` registrato → `pass` senza `APR`; senza il fatto → `APPROVAL_PENDING`.
  - `test_wave_exit_needs_wave`: fase `sviluppo` senza `--wave` → CLI uscita 2, `ARGS_INVALID`; con `--wave W03` su una wave non verde → `fail` con i codici di `wave-gate`.
  - `test_open_blocker`: `halt.json` presente → `OPEN_BLOCKER`; `FND` aperto `critical` con `task: requisiti` → `OPEN_BLOCKER`.
  - `test_runtime_warning`: `new-project`, fase `sviluppo` di una wave verde, senza fatto `wave` → `pass` con un `CONDITION_RUNTIME` (`warning`) per `DevEnvironment` e `CIPipelineEngineer`.
  - `test_cli_not_recorded`: senza `stato/flusso.json` → uscita 3, `FLOW_NOT_RECORDED`.

- [ ] **Step 2: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_phasegate.py -v` → FAIL.

- [ ] **Step 3: Implementa** `approvals.latest`, `phasegate.py` e lo script.

- [ ] **Step 4: Aggiorna `orchestrate-flow/SKILL.md`.** Togli ogni frase "finché `phase-gate.py` non è disponibile" e "il comando si ferma qui"; il gate si esegue sempre dopo `DecisionScribe`; aggiungi i codici `FLOW_NOT_RECORDED`, `PHASE_UNKNOWN`, `CONDITION_RUNTIME` alla tabella e una riga: "per `sviluppo` passa sempre `--wave`; in `fix` e `review` passa `--wave W01` perché i task di sviluppatori e revisori sono `W01-*`". Togli lo script da `pending-scripts.yaml`; test di contratto: `["contesto"]`.

- [ ] **Step 5: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → PASS.

- [ ] **Step 6: Commit.** `feat(orchestrate-flow): phase-gate.py checks phase gates`

---

### Task 10: `budget.py`

**Files:**
- Create: `lib/avt/budget.py`, `skills/budget-control/scripts/budget.py`
- Modify: `lib/avt/scheduler.py` (`profile` pubblica), `skills/budget-control/SKILL.md`, `skills/orchestrate-flow/SKILL.md` (passo 5 del ciclo), `skills/team-scheduler/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_budget.py`

**Interfaces:**
- Consumes: `config.load_parameters`, `scheduler.done_entries`, `flows.resolve`, `flows.load_recorded`, `waves.parse_index`, `ledger.wave_of`, `agents.DEFAULT_MODELS`, `approvals.PHASES`.
- Produces:
  - `scheduler.profile(root: Path) -> str` (l'attuale `_profile`, resa pubblica; `_profile` resta come alias).
  - `budget.DEFAULT_TOKENS = {"haiku": 20000, "sonnet": 60000, "opus": 120000}` (E12).
  - `budget.add(root: Path, agent: str, task: str, tokens: int, model: str | None) -> dict`: sotto `file_lock` di `stato/budget.json` aggiunge a `usage` `{"agent", "task", "model", "phase", "wave", "tokens", "at"}` (`model` mancante → il modello dell'ultima voce di `done` per agente e task, altrimenti `null`; `phase` = `task` se è in `approvals.PHASES` o è l'ID di una fase del flusso registrato, altrimenti `"sviluppo"` per i task di wave; `wave` = `ledger.wave_of(task)` o `null`), poi riscrive `total`, `budget` (`budget.run_max_tokens`), `percent` (un decimale) e `tight` (`percent >= 80`). `tokens < 0` → `ARGS_INVALID`; agente sconosciuto → `UNKNOWN_AGENT`.
  - `budget.status(root: Path) -> dict` → `{"total", "budget", "percent", "tight"}` (file assente → `total` 0).
  - `budget.report(root: Path, phase: str | None, wave: str | None) -> dict` → `{"by_agent": {...}, "by_model": {...}, "by_phase": {...}, "total"}` sulle voci filtrate.
  - `budget.estimate(root: Path, flow: str) -> tuple[dict, list[Detail]]` → `{"phases": [{"id", "tokens"}], "total", "budget", "percent"}`. Per agente: media dei `tokens` delle sue voci in `usage`, altrimenti `DEFAULT_TOKENS[DEFAULT_MODELS[agente]]` con un solo `Detail("NO_HISTORY", "warning", ...)` per tutta la stima. Fase: somma sugli agenti richiesti (responsabile e passi non opzionali con condizione diversa da `false`; un agente che compare in due passi conta due volte); `instances: per_document_group` conta 1; `developers_from_plan` conta `wave.max_tasks` volte `BackendEngineer`; le fasi `per_wave` si moltiplicano per il numero di `waves` dell'indice (1 se l'indice manca).
  - CLI: `budget.py add --agent A --task T --tokens N [--model M]`; `estimate --flow F`; `report [--phase F] [--wave W]`; `check` → `pass`, con `BUDGET_WARNING` (`warning`) dall'80% e `fail` con `BUDGET_EXCEEDED` oltre il 100%; extra di `check`: `{"tight", "percent", "total", "budget"}`.

- [ ] **Step 1: Test che falliscono** (`AVT_NOW` fisso, `budget.run_max_tokens` = 1000000 di default):
  - `test_add_and_check`: `add` di 500000 → `tight is False`; altri 300000 → `tight is True`, `percent == 80.0`; `run_script(..., "check")` → uscita 0 con `BUDGET_WARNING`; altri 300000 → uscita 1 con `BUDGET_EXCEEDED`.
  - `test_model_select_sees_tight`: dopo `add` fino all'80%, `models.select_model(...)` per `BackendEngineer` con `implement_with_design` ha un aggiustamento di budget nell'elenco `adjustments` (regola 4 di 15.3, già nel piano 1A).
  - `test_add_infers_model_and_phase`: con una voce di `done` `BackendEngineer` / `W03-T02` / `sonnet` → la voce di `usage` ha `model: sonnet`, `phase: sviluppo`, `wave: W03`; task `requisiti` → `phase: requisiti`, `wave: None`.
  - `test_report_filters`: voci di `W03` e di `requisiti` → `report(root, None, "W03")["total"]` conta solo `W03`.
  - `test_estimate_no_history`: `new-project` senza storico → `NO_HISTORY` e totale maggiore di 0; la fase `contesto` vale `60000 * 2 + 60000 + 20000` (`ContextKnowledge` due passi e `DocumentSynthesis` con predefinito `sonnet`, `DocumentIngestion` `haiku`); con una voce storica di 10000 per `ContextKnowledge`, la fase `contesto` vale `10000 * 2 + 60000 + 20000`.
  - `test_add_errors`: `--tokens -1` → uscita 2, `ARGS_INVALID`; `--agent Ghost` → `UNKNOWN_AGENT`.

- [ ] **Step 2: Verifica che falliscono.** Run: `pytest plugins/agentic-virtual-team/tests/test_budget.py -v` → FAIL.

- [ ] **Step 3: Implementa** `scheduler.profile`, `budget.py` e lo script.

- [ ] **Step 4: Aggiorna.** `budget-control/SKILL.md`: sezione "Registrare il consumo" con il comando `add` e la regola E12 (chi lo esegue e quando; `tight` dall'80%); riga `add` nella tabella. `orchestrate-flow/SKILL.md` e `team-scheduler/SKILL.md`: dopo `scheduler.py done`, `budget.py add` con i token restituiti dallo strumento `Agent` (se lo strumento non li restituisce, dichiaralo nel riepilogo di fase: il consuntivo è incompleto). Togli lo script da `pending-scripts.yaml`; test di contratto: `["check"]`.

- [ ] **Step 5: Verifica.** Run: `pytest plugins/agentic-virtual-team/tests -q` → PASS.

- [ ] **Step 6: Commit.** `feat(budget-control): budget.py records token usage, estimates and checks the budget`

---

### Task 11: README e controllo finale

**Files:**
- Modify: `README.md` (del plugin), `tests/pending-scripts.yaml` (verifica)
- Test: suite completa

- [ ] **Step 1: README.** Nella sezione **Script previsti** togli i 9 script di questo piano; aggiungi una sezione **Configurazione del progetto** (che cosa crea `flow-profile.py init`, che `stack` e `checks` vanno completati, i fatti di esecuzione di E2) e una riga per `budget.py add` nella sezione **Scheduler**. I nomi dei piani successivi: 1C-2, 1C-3, 1C-4.

- [ ] **Step 2: Verifica degli elenchi.** `tests/pending-scripts.yaml` non contiene più `flow-profile`, `phase-gate`, `validate-assignment`, `contracts-check`, `task-brief`, `review-package`, `route-reviewers`, `wave-gate`, `budget` e ha ancora 55 righe di script; `grep -rn "piano 1C" plugins/agentic-virtual-team/skills/` non trova frasi che descrivono come mancanti gli script di questo piano.

- [ ] **Step 3: Suite completa.** Run: `pytest -q` dalla radice del repository → tutti PASS (394 del piano 1B più i nuovi).

- [ ] **Step 4: Commit.** `docs: README for manager scripts and project configuration`
