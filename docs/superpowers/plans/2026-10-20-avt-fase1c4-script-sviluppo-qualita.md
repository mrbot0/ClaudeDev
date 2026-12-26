# Agentic Virtual Team — Piano 1C-4: script di Sviluppo e Qualità e livelli 2-4 dei controlli — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Realizzare i 16 script che `tests/pending-scripts.yaml` assegna al piano 1C-4 (tracciamento dello sviluppo, guardrail, metodo di induzione, rilievi di revisione, buone pratiche, adattatori Semgrep e gitleaks, Playwright, peso del bundle) e i livelli 2, 3 e 4 di `run-checks.py`, e svuotare `pending-scripts.yaml`.

**Architecture:** Come nei piani 1C: involucri sottili (`argparse` + `avt.result.run_cli`) sopra moduli di `lib/avt/` testati direttamente. Tutti gli strumenti esterni (pytest, mypy, tsc, Semgrep, gitleaks, Playwright, ZAP, k6, syft, cosign) passano da un solo esecutore di processi (`avt.tools`), con tempo massimo, uscita limitata, cartella di lavoro scelta, nessuna shell; senza lo strumento il risultato è `not_run`, mai `pass`. I testi presi da documenti e dall'uscita degli strumenti passano sempre da `avt.text` (`clip` a 200 caratteri, `cap_details` a 1000 dettagli).

**Tech Stack:** Python ≥ 3.10 (libreria standard + PyYAML 6), pytest 8; strumenti esterni facoltativi a runtime. Nessun test richiede uno strumento esterno: i test sostituiscono l'esecutore.

**Spec:** `docs/specs/agentic-virtual-team/05-sviluppo.md` (§4.1 `dev-tracking`, §4.4 `overengineering-guardrails`, §5.2 `frontend-engineering`, metodo di induzione), `docs/specs/agentic-virtual-team/06-qualita.md` (§3.3 protocollo di revisione, §4.2 `playwright-testing`, brief delle buone pratiche), `docs/specs/agentic-virtual-team/00-formati-e-configurazione.md` (§3.5 `BPR`, §3.9 `FND`, §5.3-5.4, §7, §9 `checks`), `docs/specs/2026-10-17-software-engineering-team-design.md` (§13.2 livelli, §13.7 buone pratiche). In caso di conflitto vince la spec, salvo le decisioni K1-K14 qui sotto e quelle dei piani precedenti (fino a S1-S14 del piano 1C-3).

**Piani della fase 1:** 1A, 1B, 1C-1, 1C-2, 1C-3 fatti (su `main` a `1e39a1e`, 1157 test); **1C-4 questo piano**; 1D spec v5.0.0; 1E progetto pilota e profilo Ollama.

**Ramo:** `feat/avt-fase1c4` da `main`. Tutti i comandi `pytest` si lanciano dalla radice del repository (`python -m pytest ...`).

## Global Constraints

- Plugin: cartella `plugins/agentic-virtual-team/`; i percorsi di questo piano sono relativi a quella cartella salvo indicazione.
- Python ≥ 3.10; libreria standard + `PyYAML>=6.0`; pytest solo per i test; nessun test lancia uno strumento esterno vero (si sostituisce `avt.tools.run`), salvo `git` dove indicato (test saltato se `git` manca); file UTF-8 senza BOM, fine riga `\n`.
- Script: un solo JSON su stdout `{"tool","version","status","summary","details","duration_ms", ...extra}`; `status` `pass|fail|error|not_run` → uscita 0|1|2|3; `not_run` ed `error` non valgono mai come `pass`; `details[].code` MAIUSCOLO con `_`; messaggi in italiano; diagnostica solo su stderr.
- Regola degli stati (R16): controllo non superato = `fail`; guasto di strumento, stato o configurazione = `error`; strumento o prerequisito mancante = `not_run`. Nessun traceback per input prevedibili.
- Struttura di uno script come `skills/user-checkpoint/scripts/approval.py`; `--root` prima del sottocomando; radice da `avt.paths.project_root(args.root)`.
- Scritture solo nei comandi dichiarati: `findings.py add|set-status`, `dedupe-findings.py`, `practice-brief.py`, `practice-rule.py generate` (campo `rule_tested` della pratica), `run-checks.py run --level 3 --wave W` (file dei risultati). Scritture con `entries.write_entry` / `locking.atomic_write_text` sotto `file_lock`; ID nuovi da `ids.next_id`.
- Ogni ID ricevuto come argomento (`FND-n`, `BPR-n`, task `Wnn-Tnn`, wave `Wnn`) si controlla con il suo formato **prima** di costruire un percorso → `ARGS_INVALID`.
- Input da file: oltre `MAX_INPUT_BYTES = 5 * 1024 * 1024` → `fail` `INPUT_TOO_LARGE` senza leggerlo; YAML con `safe_load` e `options.count_nodes` contro gli alias; percorsi dentro la radice, mai collegamenti simbolici o junction (`avt.links.is_link`).
- Strumenti esterni (K1): solo tramite `avt.tools.run(argv, cwd, timeout_s, env=None) -> ToolRun`; `shell=False`; argomenti controllati con `openapi.check_argv` sui lanciatori `.cmd`/`.bat`; uscita catturata al massimo `MAX_TOOL_OUTPUT = 2 * 1024 * 1024` byte per flusso (oltre si tronca e si segnala); tempo scaduto → `error` `TOOL_TIMEOUT`; strumento assente → `not_run` `TOOL_NOT_INSTALLED`; uscita illeggibile → `error` `TOOL_ERROR`. Gli strumenti che leggono configurazioni locali per conto proprio girano in una cartella temporanea, salvo dove una decisione dice il contrario (Playwright, K13).
- Nessuna rete, salvo i controlli di livello 4 che la dichiarano; un URL di destinazione deve stare in `dast_allowlist` di `project.yaml` e mai essere `environments.production` → altrimenti `fail` `TARGET_NOT_ALLOWED`.
- Uscita limitata (lezione del piano 1C-3): ogni testo da documenti o strumenti passa da `text.clip`, ogni elenco di dettagli da `text.cap_details`, e nessuna struttura proporzionale all'input viene costruita oltre il tetto.
- Parametri da `avt.config.load_parameters(root, profilo)`; i nuovi (`frontend.bundle_max_kb`, `findings.near_line_distance`) si aggiungono a `avt.defaults`.
- Ogni script nuovo entra in `SCRIPTS` e `READ_ONLY_COMMANDS` di `tests/test_contract_all_scripts.py` e lascia `tests/pending-scripts.yaml` nello stesso commit; la skill che lo cita perde la frase "in consegna nel piano 1C-4" quando l'ultimo dei suoi script è fatto.
- Forma esatta dei comandi nelle skill: `python "${CLAUDE_PLUGIN_ROOT}/skills/<skill>/scripts/<script>.py" --root "${CLAUDE_PROJECT_DIR}" <sottocomando> ...`.
- Commit in formato Conventional Commits con la riga `Co-Authored-By` del modello che ha scritto il commit.

## Decisioni di questo piano

- **K1 — Esecutore degli strumenti.** `avt.tools`: `ToolRun(name, argv, returncode, stdout, stderr, timed_out, truncated, missing, duration_ms)`; `which(name, project) -> str | None` (comando da `project.yaml` se dichiarato come lista, altrimenti `shutil.which`); `run(...)` come nelle Global Constraints, con chiusura dell'albero dei processi al tempo scaduto (riusa la logica di `checks._kill_tree`). Tutti gli script di questo piano e i livelli 2-4 lo usano; `checks.run_tool` del livello 1 resta com'è.
- **K2 — Livello 2 (`run-checks.py run --level 2 --files F...`).** Per ogni file cambiato, il linguaggio da `checks.language_of`; gli strumenti da `checks.level2.<linguaggio>` di `project.yaml`. Nomi noti: `pytest-module` (i test collegati: `tests/**/test_<stem>.py` e `<dir>/test_<stem>.py` esistenti; nessuno → `NO_RELATED_TESTS` avviso), `mypy` (sui file Python cambiati), `tsc` (`tsc --noEmit -p <tsconfig più vicino>`), `vitest-module` (`vitest related --run <file>`); una voce `{name, cmd: [...]}` come al livello 1 aggiunge un comando proprio (`{files}` sostituito dai file). Strumento con uscita ≠ 0 → `CHECK_FAILED`; tempo totale `AVT_CHECK_TIMEOUT_S` (default 300 s al livello 2). Uscita e codici come il livello 1 (`results[]`).
- **K3 — Livello 3 (`run --level 3 [--wave W] [--files F...]`).** Strumenti da `checks.level3` (lista di nomi o voci `{name, cmd}`): `pytest` (suite intera), `vitest` (`vitest run`), `semgrep` e `gitleaks` (via gli adattatori, K11), `osv-scanner` (`osv-scanner --format json -r .`), `openapi-lint` (lo script del piano 1C-3 su ogni contratto in `progetto/contratti/`). Con `--wave W` ogni risultato si scrive in `stato/wave/<W>.tools/<nome>.json` nel formato 7.1 (lo legge `wave-gate.py`, E11 del piano 1C-1). Lista vuota → `not_run` `NO_CHECKS_CONFIGURED` (e nessun file scritto: il gate vede lo strumento mancante).
- **K4 — Livello 4 (`run --level 4 --target <ambiente>`).** Strumenti da `checks.level4`: `zap-baseline` (`zap-baseline.py -t <url> -J report.json`), `k6` (`k6 run --out json=... <checks.k6_script>`), `syft` (`syft dir:. -o json`), `cosign` (`cosign verify-blob` sugli artefatti di `checks.cosign`). `--target` è un nome di `environments`; l'URL deve stare in `dast_allowlist` e non essere quello di `production` → altrimenti `TARGET_NOT_ALLOWED` (`fail`) e nessuno strumento parte. Uno strumento senza la sua configurazione → `not_run` `NO_CHECKS_CONFIGURED`.
- **K5 — Rilievi (`findings.py`).** Voce `rilievi/FND-nnnn.md` con il frontmatter di 00 §3.9. `add --file F` (YAML senza `id`, `type`, `created`, `schema_version`, che aggiunge lo script; `status` default `open`); `validate <file>`: `EVIDENCE_MISSING` (evidence vuota), `LOCATION_MISSING` (`file` vuoto o `line` non intero ≥ 1 — ammesso `line: null` solo con `category` che finisce in `-design`), `SEVERITY_INVALID`, più gli errori di `entries.validate_entry`; `list --task T [--status S] [--wave W]` (al massimo 1000 voci, `total`); `set-status --id FND-n --status S --resolution R` (`resolution` obbligatoria per `parked`/`rejected`, formato ruling `<decisione> — <motivo>`; un rilievo con `duplicate_of` → `fail` `FINDING_IS_DUPLICATE`). Le funzioni stanno in `avt.findings` (che già ha `load` e `blocking`).
- **K6 — Duplicati (`dedupe-findings.py --task T | --wave W`).** Tra i rilievi `open` dello stesso ambito: stesso `file`, stessa `category`, `|line_a - line_b| ≤ findings.near_line_distance` (default 3) → il più recente (per `created`, poi ID) riceve `duplicate_of: <ID del primo del gruppo>`; mai catene. Uscita `pairs: [{"id", "duplicate_of"}]` (tetto 1000, `total`); stato `pass`. Algoritmo per gruppo `(file, category)` con righe ordinate, lineare.
- **K7 — Scostamenti (`plan-drift.py --task T --base SHA --head SHA`).** File cambiati da `git diff --name-only --no-renames <base> <head>` (via `avt.tools`), file dichiarati dal task (`crea` + `modifica` + `test`, da `avt.waves`); `UNDECLARED_FILE` (`fail`) per ogni file cambiato non dichiarato, salvo quelli sotto `.team-memory/` e `docs/waves/`; `DECLARED_NOT_TOUCHED` (`warning`) per ogni file dichiarato non cambiato. Riferimenti controllati con `^[0-9a-fA-F]{7,40}$` o `^[\w./-]{1,100}$` senza `..` e senza `-` iniziale, prima di chiamare git. Extra `{"changed", "declared", "undeclared", "untouched"}` (tetto 1000 ciascuno).
- **K8 — Report del task (`dev-tracking/scripts/report-check.py <report.md>`).** Le 6 sezioni di 00 §5.4 come titoli `## ` nell'ordine (`SECTION_MISSING`, `SECTION_ORDER`); `Stato` deve contenere uno di `DONE`, `DONE_WITH_CONCERNS`, `NEEDS_CONTEXT`, `BLOCKED` (`STATUS_INVALID`); se il nome del file è `<task>.report.md` e il registro della wave ha per il task un `start` con `base=` e un `finish` con `commits=a..b`, si calcola il drift di K7 e ogni `UNDECLARED_FILE` il cui percorso non compare nella sezione `Scostamenti dal piano` → `DRIFT_NOT_EXPLAINED` (`fail`). Senza registro o commit → `DRIFT_NOT_CHECKED` (`warning`), il resto si valuta.
- **K9 — Note di induzione (`induction-notes-check.py <report.md>`).** In una sezione `## Induzione` (o `## Metodo di induzione`) le etichette `Invariante:`, `Caso base:`, `Passo:` con testo non vuoto (mancanti → `INVARIANT_MISSING` con l'elenco) e `Complessità:` con una notazione `O(...)` (mancante → `COMPLEXITY_MISSING`); senza la sezione → entrambi i codici.
- **K10 — Guardrail (`guardrail-check.py check --diff F [--expected-n N]`).** `F` è un diff unificato o un pacchetto di revisione (`avt.diffs.parse`). Sulle righe aggiunte: nuove astrazioni = `class` con nome che finisce in `Base|Abstract|Interface|Factory|Strategy|Provider|Manager|Adapter` o che eredita da `ABC`/`Protocol`, `interface` e `abstract class` TypeScript/Java/C#; oltre `guardrails.max_new_abstractions` → `TOO_MANY_ABSTRACTIONS` (`fail`). `LOW_GAIN_HIGH_COST` (`fail`) se `--expected-n N` < `guardrails.small_n_threshold` e il diff aggiunge cache o memoizzazione (`lru_cache`, `@cache`, `memo`) o una struttura dati propria con righe aggiunte ≥ 2 × righe tolte. `CUSTOM_STRUCTURE_STDLIB_AVAILABLE` (`warning`) per classi nuove chiamate `LinkedList|Stack|Queue|Deque|PriorityQueue|Heap|LRUCache|OrderedSet|Counter`, con la struttura standard da usare (`collections.deque`, `heapq`, `functools.lru_cache`, …). Uscita `{"abstractions", "added_lines", "removed_lines"}`.
- **K11 — Adattatori Semgrep e gitleaks (`semgrep-adapter.py scan --diff P`, `gitleaks-adapter.py scan --diff P`).** I file da controllare sono quelli aggiunti o modificati nel pacchetto `P` (`avt.diffs.parse`), presi dall'albero di lavoro, dentro la radice, non collegamenti, ≤ 5 MB ciascuno e ≤ 50 MB in totale; si copiano in una cartella temporanea mantenendo i percorsi relativi e lo strumento gira lì. Semgrep: `semgrep scan --json --metrics=off --disable-version-check --config <regole>` con regole **solo locali**: i file di `checks.semgrep_rules` di `project.yaml` più le regole provate del catalogo (`rule_file` delle pratiche con `rule_tested: true`); nessuna regola → `not_run` `NO_RULES` (mai il registro online). gitleaks: `gitleaks dir <tmp> --report-format json --report-path <tmp>/r.json --redact --no-banner`. Ogni risultato → `CHECK_FAILED` con `where` = `<file>:<riga>` e messaggio `<regola>: <testo tagliato>`; per gitleaks il segreto non compare mai (solo regola e percorso). Uscita `findings: [{"rule", "file", "line", "severity"}]` (tetto 1000) pronta per `findings.py add`.
- **K12 — Buone pratiche.** Catalogo: `conoscenza/buone-pratiche/BPR-*.md` del progetto, poi `buone-pratiche/BPR-*.md` della memoria generale (stesso ID: vince il progetto); nessuna delle due cartelle → `fail` `CATALOG_MISSING`. `practice-brief.py --wave W --lang L` (lingua `^[a-z0-9+#-]{1,30}$`): le pratiche il cui `applies_to` contiene `L` o un framework di `stack.frameworks` — scrive `stato/wave/<W>-buone-pratiche-<L>.md` con titolo, per ogni pratica (ordinate per `severity` poi ID) `### BPR-n — titolo`, motivo, esempio giusto e sbagliato in blocchi di codice (fino a 2000 caratteri), e `## Lezioni collegate` (lezioni attive con `L` tra le tecnologie, via `avt.lessons`); nessuna pratica → `NO_PRACTICES_FOR_LANG` (`warning`), file scritto con la nota. `brief-size.py --file F`: righe non vuote oltre `practice_brief.max_lines` → `BRIEF_TOO_LONG` (`fail`). `practice-rule.py generate --practice BPR-n`: la regola la scrive l'agente in `rule_file`; lo script la **prova**: scrive `example_good` e `example_bad` in file temporanei con l'estensione del primo linguaggio di `applies_to`, esegue Semgrep con quella regola, e richiede 0 risultati sul giusto e ≥ 1 sullo sbagliato; esito → `rule_tested: true|false` nella voce (sotto lock; `false` → `fail` `RULE_TEST_FAILED`); `check: judgment` o `rule_file` assente → `fail` `RULE_NOT_APPLICABLE`; `rule_file` fuori dalla cartella del catalogo o collegamento → `fail` `RULE_FILE_INVALID`; strumento assente → `not_run` `TOOL_NOT_INSTALLED` e nessuna scrittura.
- **K13 — Playwright.** `pw-run.py [--grep REQ-n] [--project chromium]`: `npx playwright test --reporter=json [--grep ...] [--project ...]` nella radice (Playwright legge la configurazione del progetto: è l'uso previsto), tempo massimo 30 min; `npx` o Playwright assenti → `not_run` `PLAYWRIGHT_NOT_INSTALLED`; test falliti → `TESTS_FAILED` per test (titolo e file:riga tagliati); uscita `{"passed", "failed", "skipped", "flaky"}`. `pw-flaky.py --tests T1,T2 [--repeat N]`: `--repeat-each N` (default `playwright.flaky_repeats`); tasso di successo per test < `playwright.flaky_pass_rate` e > 0 → `FLAKY` con la percentuale; 0 → `TESTS_FAILED`. `pw-lint.py --path P`: file `*.spec.*`/`*.test.*` sotto `P` (dentro la radice): `waitForTimeout(` → `FIXED_WAIT`; selettori `locator('…')` con `nth-child`, `:nth(`, XPath (`//`) o catene di più di 3 classi → `FRAGILE_SELECTOR`; un blocco `test(` senza `expect(` → `NO_ASSERTION` (`fail`); titolo di `test(` senza `REQ-`/`NFR-` → `MISSING_REQ_ID`; gli altri `warning`; scansione lineare. `pw-trace-summary.py --trace F`: lo zip di traccia; si leggono solo i membri `*.trace` e `*.network` (al massimo 50 MB estratti in totale, nessun percorso con `..`), righe JSON: prima azione con `error` → `failed_step` (`{"action", "selector", "error"}` tagliati), messaggi di console `type: error` (al massimo 50), richieste con stato ≥ 400 o fallite (al massimo 50); stato `pass`; `fail` `TRACE_INVALID` se lo zip non è leggibile; oltre 50 MB → `INPUT_TOO_LARGE`.
- **K14 — Peso del bundle (`bundle-size.py --build D [--limit-kb N]`).** Somma delle dimensioni gzip (livello 9, a blocchi) dei file `.js`, `.mjs`, `.css` sotto `D` (dentro la radice, non collegamenti, ≤ 10.000 file); limite `--limit-kb` o il parametro nuovo `frontend.bundle_max_kb` (default 300); oltre → `BUNDLE_TOO_LARGE` (`fail`) con i 10 file più pesanti; cartella assente → `fail` `BUILD_NOT_FOUND`. Uscita `{"total_kb", "limit_kb", "files": [{"path", "gzip_kb"}] (primi 50)}`.

## Lacune della spec segnalate (da riportare in 1D)

- **G21** 13.2 chiede la cache per hash e l'esecuzione in parallelo dei controlli: questo piano esegue in sequenza e senza cache (da valutare in 1D con misure reali).
- **G22** 05 §4.4 non definisce "nuova astrazione" né come stimare il guadagno: K10 usa euristiche sui nomi e `--expected-n`.
- **G23** 06 non dice dove stanno le regole Semgrep usate dall'adattatore né vieta il registro online: K11 ammette solo regole locali.
- **G24** "genera e prova una regola" (practice-rule): la generazione è dell'agente; lo script prova soltanto (K12).
- **G25** I comandi e le configurazioni del livello 4 (`checks.k6_script`, `checks.cosign`) e `checks.semgrep_rules` non sono in 00 §9: K3, K4 e K11 li aggiungono.

## Review Focus

1. **Strumenti che si bloccano o esagerano**: un `pytest` che non termina, uno strumento che scrive 1 GB su stdout, un lanciatore `.cmd` con `&` nel nome di un file: `TOOL_TIMEOUT` con l'albero dei processi chiuso, uscita troncata a 2 MB e segnalata, `ARGS_INVALID`; mai un blocco o un traceback (Task 1).
2. **Configurazione del repository ostile**: `.semgrep.yml`, `.gitleaks.toml` o regole da internet nel progetto da controllare: gli adattatori non li leggono (cartella temporanea, regole solo locali dichiarate), nessuna richiesta di rete (Task 9).
3. **Report e diff scritti a mano**: report senza sezioni, con `Stato: done` minuscolo, drift spiegato con il percorso in un elenco puntato o in backtick; diff con file rinominati o binari: riconosciuti o segnalati, mai ignorati in silenzio (Task 5, 6).
4. **Rilievi in massa**: 50.000 rilievi nella stessa cartella, molti sullo stesso file: `dedupe-findings.py` lineare per gruppo, `list` con tetto, nessuna catena di `duplicate_of` (Task 3, 4).
5. **Tracce e build ostili**: uno zip di traccia con `../` o una bomba di compressione, una cartella di build con 100.000 file o un collegamento verso fuori: limiti rispettati, `TRACE_INVALID`/`INPUT_TOO_LARGE`/file saltato, mai fuori dalla radice (Task 10, 12).

---

## Struttura dei file

```
plugins/agentic-virtual-team/
├── lib/avt/
│   ├── tools.py             # esecutore degli strumenti esterni (Task 1)
│   ├── checks.py            # + livelli 2, 3, 4 (Task 1, 2)
│   ├── findings.py          # + add, validate, list, set-status, dedupe (Task 3, 4)
│   ├── devtrack.py          # plan-drift e report del task (Task 5)
│   ├── guardrails.py        # guardrail e note di induzione (Task 6)
│   ├── practices.py         # catalogo, brief, prova delle regole (Task 7, 8)
│   ├── sast.py              # adattatori Semgrep e gitleaks (Task 9)
│   ├── playwright.py        # Playwright (Task 10, 11)
│   └── bundle.py            # peso del bundle (Task 12)
├── skills/
│   ├── deterministic-checks/scripts/run-checks.py                 (Task 1, 2)
│   ├── review-protocol/scripts/findings.py, dedupe-findings.py    (Task 3, 4)
│   ├── dev-tracking/scripts/plan-drift.py, report-check.py        (Task 5)
│   ├── overengineering-guardrails/scripts/guardrail-check.py      (Task 6)
│   ├── induction-method/scripts/induction-notes-check.py          (Task 6)
│   ├── practice-brief/scripts/practice-brief.py, brief-size.py    (Task 7)
│   ├── review-best-practices/scripts/practice-rule.py             (Task 8)
│   ├── review-security-sast/scripts/semgrep-adapter.py, gitleaks-adapter.py  (Task 9)
│   ├── playwright-testing/scripts/pw-lint.py, pw-trace-summary.py (Task 10)
│   ├── playwright-testing/scripts/pw-run.py, pw-flaky.py          (Task 11)
│   └── frontend-engineering/scripts/bundle-size.py                (Task 12)
└── tests/
    ├── test_tools.py, test_checks_levels.py, test_findings_cli.py, test_devtrack.py,
    ├── test_guardrails.py, test_practices.py, test_sast.py, test_playwright.py, test_bundle.py
    └── fakes.py             # esecutore finto: registra argv/cwd e restituisce ToolRun preparati (Task 1)
```

---

### Task 1: Esecutore degli strumenti e livello 2

**Files:**
- Create: `lib/avt/tools.py`, `tests/fakes.py`, `tests/test_tools.py`, `tests/test_checks_levels.py`
- Modify: `lib/avt/checks.py` (livello 2), `skills/deterministic-checks/scripts/run-checks.py`, `skills/deterministic-checks/SKILL.md`, le skill che citano il livello 2 come `not_run` (`backend-engineering`, `frontend-engineering`, `patch-synthesis`)
- Test: `tests/test_tools.py`, `tests/test_checks_levels.py`

**Interfaces:**
- Consumes: `checks.language_of`, `checks._kill_tree`, `checks.is_inside`, `checks.timeout_from_env`, `openapi.check_argv`, `text.clip`, `text.cap_details`.
- Produces: `tools.MAX_TOOL_OUTPUT`; `@dataclass ToolRun(...)` (K1); `tools.which(name: str, project: dict | None = None) -> str | None`; `tools.run(argv: list[str], cwd: Path, timeout_s: float, env: dict | None = None) -> ToolRun`; `tools.status_of(run: ToolRun) -> str`; `checks.run_level2(root: Path, files: list[str], timeout_s: float) -> tuple[str, list[Detail], list[dict]]` (K2); `tests/fakes.py`: `FakeRunner` (installabile con `monkeypatch` al posto di `tools.run`, registra `calls` con argv e cwd, restituisce `ToolRun` preparati per nome dello strumento).

- [ ] **Step 1: Test che falliscono:**
  - `test_run_missing_tool`: argv con un eseguibile inesistente → `missing is True`, `status_of == "not_run"`.
  - `test_run_timeout_kills_tree` (Review Focus 1): un processo Python che ne avvia un altro e dorme 60 s, timeout 1 s → `timed_out`, tempo totale < 10 s, il figlio non è più vivo.
  - `test_run_output_capped`: un processo che scrive 5 MB su stdout → `len(stdout) <= MAX_TOOL_OUTPUT`, `truncated is True`, il processo termina.
  - `test_run_cmd_metachar`: argv `["x.cmd", "a&b"]` → `AvtError` `ARGS_INVALID` senza avviare nulla.
  - `test_level2_python`: `project.yaml` con `checks.level2.python: [pytest-module, mypy]`, file `src/a.py` con `tests/test_a.py` → `FakeRunner` riceve `pytest tests/test_a.py` e `mypy src/a.py`; ritorno ≠ 0 di mypy → `CHECK_FAILED`, stato `fail`; mypy assente → `TOOL_NOT_INSTALLED`, stato `not_run`.
  - `test_level2_no_related_tests`: nessun test collegato → `NO_RELATED_TESTS` (`warning`).
  - `test_level2_custom_cmd`: voce `{name: lint2, cmd: [mytool, "{files}"]}` → argv con i file al posto di `{files}`.
  - `test_cli_level2`: `run-checks.py run --level 2 --files src/a.py` → JSON con `results[]`; `--level 3` ancora `LEVEL_NOT_AVAILABLE` (il Task 2 aggiorna questo test).
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_tools.py plugins/agentic-virtual-team/tests/test_checks_levels.py -v` → FAIL.
- [ ] **Step 3: Implementa** `tools.py` (lettura di stdout/stderr a blocchi in thread separati fino al tetto, poi scarto del resto senza fermare la lettura; gruppo di processi nuovo per chiudere l'albero: `start_new_session` su POSIX, `CREATE_NEW_PROCESS_GROUP` su Windows) e il livello 2 in `checks.py` e `run-checks.py`.
- [ ] **Step 4: Aggiorna** `deterministic-checks/SKILL.md` (livello 2, nomi noti, `NO_RELATED_TESTS`, timeout); nelle skill degli sviluppatori togli "il livello 2 può restituire `not_run`" lasciando la regola generale sugli strumenti mancanti.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(deterministic-checks): tool runner and level 2 checks`

---

### Task 2: Livelli 3 e 4

**Files:**
- Modify: `lib/avt/checks.py`, `skills/deterministic-checks/scripts/run-checks.py`, `skills/deterministic-checks/SKILL.md`, `skills/wave-exit-gate/SKILL.md`, `skills/patch-synthesis/SKILL.md`
- Test: `tests/test_checks_levels.py`

**Interfaces:**
- Consumes: `tools.run`, `tools.which` (Task 1); `wavegate` legge `stato/wave/<W>.tools/<nome>.json` (piano 1C-1, E11). Le voci `semgrep`/`gitleaks` del livello 3 danno `not_run` `NOT_AVAILABLE_YET` fino al Task 9, che le collega a `sast.scan_files`.
- Produces: `checks.run_level3(root, files: list[str] | None, wave: str | None, timeout_s) -> tuple[str, list[Detail], list[dict]]`; `checks.run_level4(root, target: str, timeout_s) -> tuple[...]` (K3, K4); `checks.LEVEL3_TOOLS`, `checks.LEVEL4_TOOLS` (nome → argv).

- [ ] **Step 1: Test che falliscono:**
  - `test_level3_writes_tool_results`: `checks.level3: [pytest]`, `--wave W01` → `stato/wave/W01.tools/pytest.json` nel formato 7.1; `wave-gate.py check --wave W01` non dà più `REQUIRED_TOOL_NOT_RUN` per `pytest`.
  - `test_level3_empty`: `checks.level3: []` → `not_run` `NO_CHECKS_CONFIGURED`, nessun file scritto.
  - `test_level3_wave_invalid`: `--wave ../x` → `ARGS_INVALID`.
  - `test_level4_target_rules`: `--target production` → `fail` `TARGET_NOT_ALLOWED`, nessuna chiamata; `--target staging` con URL in `dast_allowlist` → `zap-baseline` chiamato con `-t <url>`; ambiente sconosciuto → `ARGS_INVALID`; staging fuori da `dast_allowlist` → `TARGET_NOT_ALLOWED`.
  - `test_level4_missing_config`: `k6` senza `checks.k6_script` → `not_run` `NO_CHECKS_CONFIGURED`.
  - `test_cli_levels`: `run --level 3 --wave W01` e `run --level 4 --target staging` producono JSON validi; `--level 4` senza `--target` → `ARGS_INVALID`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_checks_levels.py -v` → FAIL.
- [ ] **Step 3: Implementa** i due livelli (scrittura dei risultati con `atomic_write_text`, cartella da `paths.area_path(root, "stato")`).
- [ ] **Step 4: Aggiorna** `deterministic-checks/SKILL.md` (togli la frase sui livelli 2-4 non disponibili; K3, K4, `TARGET_NOT_ALLOWED`, `checks.k6_script`, `checks.cosign`); `wave-exit-gate/SKILL.md`: i risultati li scrive `run-checks.py run --level 3 --wave W`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(deterministic-checks): levels 3 and 4 with tool results for the wave gate`

---

### Task 3: `findings.py`

**Files:**
- Create: `skills/review-protocol/scripts/findings.py`, `tests/test_findings_cli.py`
- Modify: `lib/avt/findings.py`, `skills/review-protocol/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_findings_cli.py`

**Interfaces:**
- Consumes: `entries.read_entry`, `write_entry`, `validate_entry`, `ids.next_id("FND", root)`, `locking.file_lock`, `text.cap_details`, `options.load_yaml`.
- Produces: `findings.check(meta: dict, root: Path) -> list[Detail]` (K5); `findings.add(root, data: dict) -> str`; `findings.listing(root, task, status, wave) -> tuple[list[dict], int]`; `findings.set_status(root, fnd_id: str, status: str, resolution: str | None) -> None`; CLI con `add`, `validate`, `list`, `set-status`.

- [ ] **Step 1: Test che falliscono:**
  - `test_add_and_validate`: il rilievo d'esempio di 00 §3.9 senza `id` → `FND-0001.md` con `type: finding`, `status: open`, valido per `entries.validate_entry`.
  - `test_validate_codes`: `evidence: ""` → `EVIDENCE_MISSING`; senza `file` → `LOCATION_MISSING`; `line: 0` → `LOCATION_MISSING`; `line: null` con `category: api-design` → valido; `severity: blocker` → `SEVERITY_INVALID`; un `add` rifiutato non scrive e non consuma ID.
  - `test_list_filters_and_cap` (Review Focus 4): 1200 rilievi del task `W01-T01` → `list --task W01-T01` restituisce 1000 voci e `total == 1200`; `--status parked` filtra.
  - `test_set_status_rules`: `parked` senza `--resolution` → `ARGS_INVALID`; con `--resolution "rinviato — fuori ambito"` → aggiornato; rilievo con `duplicate_of` → `fail` `FINDING_IS_DUPLICATE`; `--id ../x` → `ARGS_INVALID`.
  - `test_add_yaml_bomb`: file con alias a cascata → `INPUT_TOO_LARGE`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_findings_cli.py -v` → FAIL.
- [ ] **Step 3: Implementa** le funzioni e lo script (scritture sotto `file_lock` della cartella `rilievi`).
- [ ] **Step 4: Aggiorna** `review-protocol/SKILL.md` (sottocomandi, codici, `line: null` per i rilievi di progetto); togli lo script da `pending-scripts.yaml`; test di contratto: `["validate", "r.yaml"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(review-protocol): findings.py add, validate, list and set-status`

---

### Task 4: `dedupe-findings.py`

**Files:**
- Create: `skills/review-protocol/scripts/dedupe-findings.py`
- Modify: `lib/avt/findings.py`, `lib/avt/defaults.py` (`findings.near_line_distance: 3`), `skills/review-protocol/SKILL.md`, `skills/patch-synthesis/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_findings_cli.py`

**Interfaces:**
- Consumes: `findings.load`, `write_entry`, `file_lock` (Task 3).
- Produces: `findings.dedupe(root, task: str | None, wave: str | None, distance: int) -> tuple[list[dict], int]` (K6); CLI `dedupe-findings.py --task T | --wave W`.

- [ ] **Step 1: Test che falliscono:**
  - `test_dedupe_groups`: tre rilievi `open` su `src/a.py` righe 10, 12, 30 stessa categoria → il secondo `duplicate_of` il primo; il terzo no; categoria diversa → no; un rilievo `addressed` non entra.
  - `test_dedupe_no_chains`: righe 10, 13, 16 → entrambi i successivi puntano al primo del gruppo.
  - `test_dedupe_scale` (Review Focus 4): 50.000 rilievi su 10 file → limite del test 30 s, nessuna catena, `pairs` ≤ 1000 con `total` esatto.
  - `test_dedupe_args`: senza `--task` né `--wave` → `ARGS_INVALID`; `--task W01-T1` → `ARGS_INVALID`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_findings_cli.py -v -k dedupe` → FAIL.
- [ ] **Step 3: Implementa** (gruppi per `(file, category)`, righe ordinate, scorrimento lineare; scritture sotto un solo lock).
- [ ] **Step 4: Aggiorna** le due skill (via la frase sul piano 1C-4 da `review-protocol/SKILL.md`); togli lo script da `pending-scripts.yaml`; test di contratto: `["--task", "W01-T01"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(review-protocol): dedupe-findings.py marks duplicate findings`

---

### Task 5: `plan-drift.py` e `report-check.py` di `dev-tracking`

**Files:**
- Create: `lib/avt/devtrack.py`, `skills/dev-tracking/scripts/plan-drift.py`, `skills/dev-tracking/scripts/report-check.py`, `tests/test_devtrack.py`
- Modify: `skills/dev-tracking/SKILL.md`, `skills/patch-synthesis/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_devtrack.py`

**Interfaces:**
- Consumes: `tools.run` (git), `waves.find_wave`, `waves.parse_wave`, `ledger.read`, `ledger.wave_of`.
- Produces: `devtrack.check_ref(value: str) -> str`; `devtrack.drift(root, task: str, base: str, head: str) -> tuple[dict, list[Detail]]` (K7); `devtrack.check_report(root, path: Path) -> list[Detail]` (K8); `devtrack.REPORT_SECTIONS`.

- [ ] **Step 1: Test che falliscono** (repository git vero creato nel test; test saltato se `git` manca):
  - `test_drift`: task con `crea src/a.py`, `test tests/test_a.py`; commit che tocca `src/a.py` e `src/b.py` → `UNDECLARED_FILE` per `src/b.py`, `DECLARED_NOT_TOUCHED` per `tests/test_a.py`; un file sotto `.team-memory/` → ignorato.
  - `test_drift_refs`: `--base "HEAD;rm"`, `--base a..b`, `--base -x` → `ARGS_INVALID` senza chiamare git.
  - `test_report_sections`: report con le 6 sezioni → `pass`; senza `Test` → `SECTION_MISSING`; ordine diverso → `SECTION_ORDER`; `Stato: fatto` → `STATUS_INVALID`; `Stato: DONE_WITH_CONCERNS` → valido.
  - `test_report_drift` (Review Focus 3): registro con `start ... base=<sha>` e `finish ... commits=<a>..<b>`, drift con `src/b.py`; report che cita `` `src/b.py` `` in un elenco sotto `Scostamenti dal piano` → nessun `DRIFT_NOT_EXPLAINED`; senza la citazione → `DRIFT_NOT_EXPLAINED`; senza registro → `DRIFT_NOT_CHECKED` (`warning`).
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_devtrack.py -v` → FAIL.
- [ ] **Step 3: Implementa** `devtrack.py` e i due script.
- [ ] **Step 4: Aggiorna** `dev-tracking/SKILL.md` (codici, che cosa conta come spiegazione di uno scostamento; via la frase sul piano 1C-4); togli i due script di `dev-tracking` da `pending-scripts.yaml`; test di contratto: `["--task", "W01-T01", "--base", "HEAD", "--head", "HEAD"]` e `["r.md"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(dev-tracking): plan-drift.py and report-check.py`

---

### Task 6: `guardrail-check.py` e `induction-notes-check.py`

**Files:**
- Create: `lib/avt/guardrails.py`, `skills/overengineering-guardrails/scripts/guardrail-check.py`, `skills/induction-method/scripts/induction-notes-check.py`, `tests/test_guardrails.py`
- Modify: le due `SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_guardrails.py`

**Interfaces:**
- Consumes: `diffs.parse`, `config.load_parameters` (`guardrails.*`).
- Produces: `guardrails.check_diff(text: str, expected_n: int | None, params: dict) -> tuple[dict, list[Detail]]` (K10); `guardrails.check_induction(text: str) -> list[Detail]` (K9).

- [ ] **Step 1: Test che falliscono:**
  - `test_abstractions`: diff che aggiunge `class OrderRepositoryBase(ABC)`, `class PaymentStrategy(Protocol)`, `interface Exporter`, con `max_new_abstractions` 2 → `TOO_MANY_ABSTRACTIONS`; due astrazioni → `pass`.
  - `test_low_gain`: diff che aggiunge `@lru_cache` e 40 righe togliendone 10, `--expected-n 20` → `LOW_GAIN_HIGH_COST`; senza `--expected-n` → niente.
  - `test_custom_structure`: `class LinkedList:` aggiunta → `CUSTOM_STRUCTURE_STDLIB_AVAILABLE` (`warning`) che nomina `collections.deque`.
  - `test_diff_package` (Review Focus 3): un pacchetto di revisione (log + stat + diff) con un file rinominato e uno binario → letto come diff, il binario ignorato senza errori.
  - `test_induction`: sezione `## Induzione` con le quattro etichette e `Complessità: O(n log n)` → `pass`; senza `Passo:` → `INVARIANT_MISSING` che nomina `Passo`; `Complessità: lineare` → `COMPLEXITY_MISSING`; senza sezione → entrambi.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_guardrails.py -v` → FAIL.
- [ ] **Step 3: Implementa** il modulo e i due script (regex lineari sulle sole righe aggiunte).
- [ ] **Step 4: Aggiorna** le due skill (euristiche di K10, etichette di K9; via le frasi sul piano 1C-4); togli i due script da `pending-scripts.yaml`; test di contratto: `["check", "--diff", "d.diff"]` e `["r.md"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(guardrails): guardrail-check.py and induction-notes-check.py`

---

### Task 7: `practice-brief.py` e `brief-size.py`

**Files:**
- Create: `lib/avt/practices.py`, `skills/practice-brief/scripts/practice-brief.py`, `skills/practice-brief/scripts/brief-size.py`, `tests/test_practices.py`
- Modify: `skills/practice-brief/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_practices.py`

**Interfaces:**
- Consumes: `entries.read_entry`, `paths.area_path(root, "conoscenza")`, `paths.general_memory()`, `waves.find_wave`/`parse_wave`, la ricerca per tecnologia di `avt.lessons`, `config.load_parameters` (`practice_brief.max_lines`).
- Produces: `practices.catalog(root) -> tuple[list[dict], list[Detail]]` (K12, voci con `id`, `path`); `practices.brief(root, wave: str, lang: str) -> tuple[Path, list[Detail]]`; `practices.brief_size(path: Path, max_lines: int) -> list[Detail]`.

- [ ] **Step 1: Test che falliscono:**
  - `test_catalog_precedence`: `BPR-0051` in progetto e in memoria generale (con `AVT_HOME`) → vince il progetto; nessuna delle due cartelle → `CATALOG_MISSING`.
  - `test_brief_contents`: wave W01 con un task su `src/a.py`, catalogo con una pratica `applies_to: [python]` e una `[typescript]`, una lezione attiva con `python` → `stato/wave/W01-buone-pratiche-python.md` con la sola pratica Python, esempi in blocchi di codice, `## Lezioni collegate`.
  - `test_brief_no_practices`: nessuna pratica per `go` → `NO_PRACTICES_FOR_LANG` (`warning`), file scritto con la nota.
  - `test_brief_size`: 81 righe non vuote con `max_lines` 80 → `BRIEF_TOO_LONG`; 80 → `pass`.
  - `test_brief_args`: `--wave ../W01` o `--lang "py/../x"` → `ARGS_INVALID`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_practices.py -v` → FAIL.
- [ ] **Step 3: Implementa** il modulo e i due script (campi delle pratiche tagliati con `text.clip`; gli esempi di codice fino a 2000 caratteri).
- [ ] **Step 4: Aggiorna** `practice-brief/SKILL.md` (dove sta il catalogo, ordine, codici; via la frase sul piano 1C-4); togli i due script da `pending-scripts.yaml`; test di contratto: `["--wave", "W01", "--lang", "python"]` e `["--file", "b.md"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(practice-brief): practice-brief.py and brief-size.py`

---

### Task 8: `practice-rule.py`

**Files:**
- Create: `skills/review-best-practices/scripts/practice-rule.py`
- Modify: `lib/avt/practices.py`, `skills/review-best-practices/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_practices.py`

**Interfaces:**
- Consumes: `practices.catalog` (Task 7), `tools.run`, `tools.which` (Task 1), `entries.write_entry`, `file_lock`.
- Produces: `practices.test_rule(root, bpr_id: str) -> tuple[bool | None, list[Detail]]` (K12; `None` = non eseguito); CLI `practice-rule.py generate --practice BPR-n`.

- [ ] **Step 1: Test che falliscono** (`FakeRunner`):
  - `test_rule_passes`: pratica meccanica con `rule_file` Semgrep; il finto Semgrep restituisce 0 risultati sul file giusto e 1 sullo sbagliato → `rule_tested: true` scritto nella voce, stato `pass`.
  - `test_rule_fails`: 1 risultato anche sul giusto → `rule_tested: false`, `fail` `RULE_TEST_FAILED`.
  - `test_rule_not_applicable`: `check: judgment` o `rule_file` assente → `fail` `RULE_NOT_APPLICABLE`, nessuna scrittura.
  - `test_rule_tool_missing`: Semgrep assente → `not_run` `TOOL_NOT_INSTALLED`, la voce non cambia.
  - `test_rule_args`: `--practice ../x` → `ARGS_INVALID`; `rule_file` fuori dalla cartella del catalogo o collegamento → `fail` `RULE_FILE_INVALID`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_practices.py -v -k rule` → FAIL.
- [ ] **Step 3: Implementa** (Semgrep con `--metrics=off --config <rule_file>` sui due file temporanei, cartella temporanea come cwd).
- [ ] **Step 4: Aggiorna** `review-best-practices/SKILL.md` (lo script prova la regola scritta dall'agente; via la frase sul piano 1C-4); togli lo script da `pending-scripts.yaml`; test di contratto: `["generate", "--practice", "BPR-0001"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(review-best-practices): practice-rule.py tests catalog rules`

---

### Task 9: `semgrep-adapter.py` e `gitleaks-adapter.py`

**Files:**
- Create: `lib/avt/sast.py`, `skills/review-security-sast/scripts/semgrep-adapter.py`, `skills/review-security-sast/scripts/gitleaks-adapter.py`, `tests/test_sast.py`
- Modify: `lib/avt/checks.py` (le voci `semgrep` e `gitleaks` del livello 3 chiamano `sast.scan_files`), `skills/review-security-sast/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_sast.py`

**Interfaces:**
- Consumes: `diffs.parse`, `tools.run`, `practices.catalog` (regole provate), `links.is_link`, `text.clip`.
- Produces: `sast.files_from_package(root, package: Path) -> tuple[list[str], list[Detail]]`; `sast.scan_files(root, tool: str, files: list[str]) -> tuple[str, list[Detail], list[dict]]` (K11, `tool` ∈ `semgrep`, `gitleaks`); CLI `scan --diff P` per i due adattatori.

- [ ] **Step 1: Test che falliscono** (`FakeRunner`):
  - `test_semgrep_rules_local_only` (Review Focus 2): progetto con `.semgrep.yml` nella radice e `checks.semgrep_rules: [regole/x.yml]` → argv con `--config` sui soli file dichiarati e sulle regole provate del catalogo, `--metrics=off`; nessun `p/...` o URL; cwd nella cartella temporanea che contiene le copie dei file del pacchetto.
  - `test_semgrep_no_rules`: nessuna regola → `not_run` `NO_RULES`, strumento non avviato.
  - `test_semgrep_results`: JSON Semgrep con 2 risultati → 2 `CHECK_FAILED` con `where` `<file>:<riga>` relativo alla radice, `findings[]`.
  - `test_gitleaks_redacted`: JSON gitleaks con un segreto → dettaglio senza il valore (`Secret`/`Match` mai nell'uscita), argv con `--redact`.
  - `test_package_files`: pacchetto con un file aggiunto, uno cancellato, uno binario, uno fuori dalla radice e un collegamento → solo il file aggiunto/modificato dentro la radice; gli altri `FILE_SKIPPED` (`warning`).
  - `test_level3_uses_adapter`: `checks.level3: [semgrep]` con `--files` → `sast.scan_files` chiamato.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_sast.py -v` → FAIL.
- [ ] **Step 3: Implementa** il modulo e i due script (copia dei file nella cartella temporanea con i tetti di K11).
- [ ] **Step 4: Aggiorna** `review-security-sast/SKILL.md` (regole solo locali, come dichiararle, segreti mai mostrati; via la frase sul piano 1C-4); togli i due script da `pending-scripts.yaml`; test di contratto: `["scan", "--diff", "p.diff"]` per entrambi.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(review-security-sast): semgrep and gitleaks adapters with local rules`

---

### Task 10: `pw-lint.py` e `pw-trace-summary.py`

**Files:**
- Create: `lib/avt/playwright.py`, `skills/playwright-testing/scripts/pw-lint.py`, `skills/playwright-testing/scripts/pw-trace-summary.py`, `tests/test_playwright.py`
- Modify: `skills/playwright-testing/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_playwright.py`

**Interfaces:**
- Consumes: `links.is_link`, `text.clip`, `text.cap_details`.
- Produces: `playwright.lint_path(root, arg: str) -> list[Detail]`; `playwright.trace_summary(root, arg: str) -> tuple[dict, list[Detail]]` (K13).

- [ ] **Step 1: Test che falliscono:**
  - `test_lint_codes`: `tests/e2e/a.spec.ts` con `page.waitForTimeout(500)` → `FIXED_WAIT`; `locator('div > ul li:nth-child(3)')` → `FRAGILE_SELECTOR`; `locator('//div[2]')` → `FRAGILE_SELECTOR`; `test('REQ-0012 export', …)` senza `expect(` → `NO_ASSERTION` (`fail`); `test('export vuoto', …)` → `MISSING_REQ_ID`; `getByRole(...)` → niente.
  - `test_lint_linear`: un file da 2 MB senza a capo → limite del test 30 s.
  - `test_trace_summary`: zip creato nel test con `trace.trace` (righe JSON: un'azione con `error`, due messaggi di console `error`) e `trace.network` (una risposta 500) → `failed_step`, 2 errori di console, 1 richiesta fallita.
  - `test_trace_hostile` (Review Focus 5): membro `../x.trace` → ignorato; bomba di compressione (1 GB di zeri) → `INPUT_TOO_LARGE` dopo al massimo 50 MB estratti; file non zip → `TRACE_INVALID`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_playwright.py -v` → FAIL.
- [ ] **Step 3: Implementa** (lettura dei membri a blocchi con il conteggio dei byte estratti; righe JSON illeggibili saltate e contate).
- [ ] **Step 4: Aggiorna** `playwright-testing/SKILL.md` (regole del lint, che cosa riassume la traccia); togli i due script da `pending-scripts.yaml`; test di contratto: `["--path", "tests/e2e"]` e `["--trace", "t.zip"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(playwright-testing): pw-lint.py and pw-trace-summary.py`

---

### Task 11: `pw-run.py` e `pw-flaky.py`

**Files:**
- Create: `skills/playwright-testing/scripts/pw-run.py`, `skills/playwright-testing/scripts/pw-flaky.py`
- Modify: `lib/avt/playwright.py`, `skills/playwright-testing/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_playwright.py`

**Interfaces:**
- Consumes: `tools.run`, `tools.which` (Task 1); `config.load_parameters` (`playwright.flaky_repeats`, `playwright.flaky_pass_rate`).
- Produces: `playwright.parse_report(json_text: str) -> tuple[dict, list[dict]]`; `playwright.run(root, grep: str | None, project: str | None) -> tuple[str, dict, list[Detail]]`; `playwright.flaky(root, tests: list[str], repeat: int) -> tuple[str, list[dict], list[Detail]]` (K13).

- [ ] **Step 1: Test che falliscono** (`FakeRunner` con un JSON del reporter di Playwright preparato nel test):
  - `test_run_results`: 3 test, 1 fallito → `TESTS_FAILED` con titolo e `file:riga`, stato `fail`, `{"passed": 2, "failed": 1}`.
  - `test_run_not_installed`: `npx` assente → `not_run` `PLAYWRIGHT_NOT_INSTALLED`.
  - `test_run_args`: `--grep REQ-0012` → argv con `--grep REQ-0012`; `--grep "a;b"` passa come argomento unico; `--project` fuori da `^[\w.-]{1,50}$` → `ARGS_INVALID`.
  - `test_flaky`: 10 ripetizioni con 9 successi per un test → `FLAKY` con `90%`; 10 su 10 → niente; 0 su 10 → `TESTS_FAILED`.
  - `test_report_garbage`: uscita non JSON → `error` `TOOL_ERROR`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_playwright.py -v -k "run or flaky or report"` → FAIL.
- [ ] **Step 3: Implementa** e i due script.
- [ ] **Step 4: Aggiorna** `playwright-testing/SKILL.md` (via la frase sul piano 1C-4); togli i due script da `pending-scripts.yaml`; test di contratto: `[]` per `pw-run.py` e `["--tests", "a"]` per `pw-flaky.py`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(playwright-testing): pw-run.py and pw-flaky.py`

---

### Task 12: `bundle-size.py`

**Files:**
- Create: `lib/avt/bundle.py`, `skills/frontend-engineering/scripts/bundle-size.py`, `tests/test_bundle.py`
- Modify: `lib/avt/defaults.py` (`frontend.bundle_max_kb: 300`), `skills/frontend-engineering/SKILL.md`, `tests/pending-scripts.yaml`, `tests/test_contract_all_scripts.py`
- Test: `tests/test_bundle.py`

**Interfaces:**
- Consumes: `links.is_link`, `config.load_parameters`.
- Produces: `bundle.measure(root, arg: str, limit_kb: float) -> tuple[dict, list[Detail]]` (K14).

- [ ] **Step 1: Test che falliscono:**
  - `test_bundle_under_and_over`: `dist/` con due `.js` e un `.css` → `total_kb` uguale alla somma delle gzip calcolate nel test; `--limit-kb` sotto il totale → `BUNDLE_TOO_LARGE` con i file più pesanti.
  - `test_bundle_default_limit`: senza `--limit-kb` vale 300.
  - `test_bundle_hostile` (Review Focus 5): collegamento verso fuori → saltato con `FILE_SKIPPED`; 10.001 file → `INPUT_TOO_LARGE`; `--build ../x` fuori dalla radice → `ARGS_INVALID`; cartella assente → `BUILD_NOT_FOUND`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_bundle.py -v` → FAIL.
- [ ] **Step 3: Implementa** (gzip a blocchi senza tenere il file in memoria).
- [ ] **Step 4: Aggiorna** `frontend-engineering/SKILL.md` (via la frase sul piano 1C-4); togli lo script da `pending-scripts.yaml`; test di contratto: `["--build", "dist"]`.
- [ ] **Step 5: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 6: Commit.** `feat(frontend-engineering): bundle-size.py measures gzipped bundles`

---

### Task 13: README e controllo finale

**Files:**
- Modify: `README.md` (del plugin), `tests/pending-scripts.yaml` (senza righe; il commento d'intestazione aggiornato o il file tolto insieme al suo uso nel test di contratto, senza indebolire il controllo che ogni script citato esista), `agents/*.md` solo se dicono che uno di questi script manca
- Test: suite completa

- [ ] **Step 1: README.** Aggiungi i 16 script e i livelli 2-4 alla tabella degli script (una riga per sottocomando, opzioni prese dall'`argparse` reale, percorsi d'esempio sotto `.team-memory/` dove serve), una sezione **Sviluppo e qualità** (livelli dei controlli e configurazione `checks`, regole Semgrep solo locali, adattatori, Playwright, rilievi e duplicati, brief delle buone pratiche) e aggiorna l'introduzione con la fase 1C-4.
- [ ] **Step 2: Verifica degli elenchi.** `tests/pending-scripts.yaml` non ha più righe di script; `grep -rn "1C-4" plugins/agentic-virtual-team/skills plugins/agentic-virtual-team/agents` non trova frasi che descrivono come mancante uno script.
- [ ] **Step 3: Suite completa.** Run: `python -m pytest -q` dalla radice → tutti PASS (1157 del piano 1C-3 più i nuovi).
- [ ] **Step 4: Commit.** `docs: README for development and quality scripts`
