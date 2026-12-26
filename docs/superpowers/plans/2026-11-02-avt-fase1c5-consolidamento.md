# Agentic Virtual Team — Piano 1C-5: consolidamento del codice degli script — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chiudere i seguiti F1-F4 della revisione finale del piano 1C-4 e i suoi ultimi rilievi minori: un solo controllo dei percorsi di input, una sola visita limitata delle cartelle, niente doppioni, moduli grandi divisi, guardia di livello 4 più stretta. Nessuno script nuovo e nessun comportamento nuovo salvo dove una decisione qui sotto lo dice.

**Architecture:** Due moduli nuovi in `lib/avt/` (`inputs.py` per gli argomenti-file, `walk.py` per le visite di cartella) sostituiscono sei e quattro copie della stessa logica. Poi divisioni pure (spostamenti senza cambiare il codice) di `checks.py`, `playwright.py` e `practices.py`, con gli script e i test che importano dai moduli nuovi. Gli script restano involucri sottili sopra `lib/avt`.

**Tech Stack:** Python ≥ 3.10 (libreria standard + PyYAML 6), pytest 8. Nessuna dipendenza nuova (niente pacchetto `idna`).

**Spec:** la revisione finale del piano 1C-4 (seguiti F1-F4 e minori, in `.superpowers/sdd/2026-10-20-avt-fase1c4-script-sviluppo-qualita/progress.md`, righe `Final review:` e `Follow-ups`), le sentenze S1-S17 dello stesso file, `docs/specs/agentic-virtual-team/00-formati-e-configurazione.md` (§7 risultati, §9 `checks`), `05-sviluppo.md`, `06-qualita.md`. In caso di conflitto vincono le decisioni L1-L8 qui sotto, poi le sentenze S1-S17, poi la spec.

**Piani della fase 1:** 1A, 1B, 1C-1, 1C-2, 1C-3, 1C-4 fatti (su `main` a `bd7e5b9`, 1690 test); **1C-5 questo piano**; 1D spec v5.0.0 (lacune G1-G25 e decisioni dei piani); 1E progetto pilota e profilo Ollama.

**Ramo:** `feat/avt-fase1c5` da `main`. Tutti i comandi `pytest` si lanciano dalla radice del repository.

## Global Constraints

- Plugin: cartella `plugins/agentic-virtual-team/`; i percorsi sono relativi a quella cartella salvo indicazione.
- Python ≥ 3.10; libreria standard + `PyYAML>=6.0`; file UTF-8 senza BOM, fine riga `\n`; righe ≤ 100 caratteri.
- Script: un solo JSON su stdout `{"tool","version","status","summary","details","duration_ms", ...extra}`; `status` `pass|fail|error|not_run` → uscita 0|1|2|3; regola R16 (controllo non superato `fail`, guasto `error`, prerequisito mancante `not_run`); `ARGS_INVALID` sempre `error` (S16); argomento-file fuori dalla radice `INPUT_OUTSIDE_ROOT` `fail` (S17, eccezione S3 per il YAML di `findings add`).
- Comportamento invariato: ogni test esistente resta verde **senza cambiare le sue asserzioni**, salvo i test elencati in un task come "da aggiornare" (con il motivo). Se un test esistente fallisce per un motivo non elencato, è un difetto del task, non del test.
- Divisioni di modulo (Task 5-6): spostamenti puri. Corpo delle funzioni invariato; cambiano solo gli import e i bersagli di `monkeypatch` nei test. Revisione con `git diff --color-moved=zebra`.
- Ogni ID ricevuto come argomento si controlla col suo formato prima di costruire un percorso; da questo piano i formati accettano solo cifre ASCII (L5).
- Nessuna rete; nessun test lancia uno strumento esterno vero.
- Commit in formato Conventional Commits con la riga `Co-Authored-By` del modello che ha scritto il commit.

## Decisioni di questo piano

- **L1 — `avt.inputs`.** `resolve(root: Path, arg: str, *, kind: str, label: str, missing_code: str) -> tuple[Path, Path]` con `kind` in `{"file", "dir"}`: normalizza, contenimento lessicale con ripiego sul percorso risolto (radice data per un collegamento), controllo di **ogni** segmento con `links.is_link`, poi `os.lstat` del bersaglio: assente → `missing_code`; `kind="file"` e non `S_ISREG` → `INPUT_UNREADABLE` ("non è un file regolare"); `kind="dir"` e non `S_ISDIR` → `missing_code`. Codici: `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `missing_code`; tutti `status="fail"`; messaggi con `label` e `text.clip(arg)`. `read_text(root, arg, *, label, missing_code, errors="replace") -> tuple[Path, str]`: `resolve(kind="file")`, oltre `MAX_INPUT_BYTES` → `INPUT_TOO_LARGE` senza leggere (lettura limitata a `MAX_INPUT_BYTES + 1`, non `stat`), `utf-8-sig`; `errors="strict"` e testo non UTF-8 → `INPUT_UNREADABLE`; `OSError` → `INPUT_UNREADABLE`. Ritorna il percorso usato e il testo.
- **L2 — Chiamanti di `avt.inputs`.** `guardrails.read_input`, `devtrack._read_report`, `findings.read_input` (ramo `.md`), `practices.input_path`, `playwright._resolve`, `bundle._resolve` diventano chiamate a `avt.inputs` (o spariscono). `devtrack` converte l'`AvtError` nel suo `Detail` di severità `error` come oggi (stessi codici). `findings` ramo `.md`: dopo `resolve` passa a `_read_stored` come oggi; `INPUT_NOT_FOUND` resta il codice del file mancante. Cambiano solo i casi che prima passavano: cartella intermedia collegamento sotto la radice (`findings validate`), file non regolare.
- **L3 — `avt.walk`.** `bounded_walk(root: Path, base: Path, *, accept: Callable[[str], bool], max_entries: int, skipped: list[Detail], skip_dir: Callable[[str], bool] = lambda n: False) -> tuple[list[tuple[Path, os.stat_result]], bool]`: `os.walk(followlinks=False, onerror=...)`, nomi ordinati, ogni voce (cartella o file) conta verso `max_entries`; al superamento si ferma e ritorna `truncated=True` (non solleva). Cartella collegamento → `FILE_SKIPPED` "Collegamento non seguito"; cartella illeggibile → `FILE_SKIPPED` "Cartella illeggibile"; file accettato: `os.lstat`, errore → `FILE_SKIPPED` "File illeggibile", collegamento → "Collegamento non seguito", non `S_ISREG` → "Non e un file regolare". `where` = percorso relativo a `root` in posix, tagliato con `clip`. Chiamanti: `bundle._bundle_files` e `playwright._test_files` sollevano `INPUT_TOO_LARGE` come oggi se `truncated`; `checks._contracts` e `checks._test_index` aggiungono un avviso `WALK_TRUNCATED` ("oltre N voci: visita interrotta") e proseguono con quanto trovato. Tetti: `bundle` e `playwright` il loro `MAX_WALK_FILES` (10.000); `_contracts` e `_test_index` 10.000.
- **L4 — Rilievi con tetto.** `text.CappedDetails` (la classe `playwright._Details` resa pubblica, metodi `add(detail)`, `extend(details)`, `result() -> list[Detail]`, attributi `total`, `error_total`); `text.cap_details(details, limit)` diventa `CappedDetails(limit)` riempita e letta, così le due regole non possono divergere. `playwright` e il `_Skips` di `findings` la usano. Il `_Skips` di `sast` resta (conta i file benigni, S10).
- **L5 — Cifre ASCII e nomi riservati.** Le regex degli ID (`ids.ID_PATTERN`, `waves.WAVE_ID`, `waves.TASK_TITLE`, `waves._TASK_ID_HEADING`, `findings._WAVE`, `findings._TASK`, `findings._FND_FILE`, `ledger._TASK_RE`, `context._TASK_ID`, `context._DECISION_REF`, `contracts._PRODUCER`, `waveplan._PRODUCER`, `adr._REQUIREMENT`, `adr._ADR_FILE`, `requirements.ID_RE`, `trace._REF`, `sources._PART_RE`, `journal._ID`, `archmodel.REQ_ID`, `openapi._REQ_ID`, `waves._REQ_ID`, `playwright._REQ_ID`) si compilano con `re.ASCII`. `paths.RESERVED_NAMES` (oggi `checks._RESERVED_NAMES` e `sast._RESERVED`, identici) e `paths.is_reserved_name(part: str) -> bool` (`part.split(".")[0].lower() in RESERVED_NAMES`).
- **L6 — Divisioni.** `checks.py` → `checks.py` (comuni: `LANGUAGES`, `language_of`, `tool_specs`, `entry_specs`, `level2_specs`, `EXIT_CODES`, `exit_entry`, `_run_command`, `_project_rels`, `_overall`, `timeout_from_env`; livello 1; hook), `checks_wave.py` (livelli 2 e 3, file dei risultati, contratti, adattatori), `checks_target.py` (livello 4, `_endpoint`, `target_url`). `playwright.py` → `pw_lint.py`, `pw_trace.py`, `pw_run.py` (run e flaky) e `playwright.py` con le parti comuni (`_rel`, costanti condivise). `practices.py` → `practices.py` (catalogo, brief, lezioni) e `practice_rules.py` (`rule_path`, `test_rule` e il loro supporto). Nessun modulo di facciata: script e test importano dal modulo nuovo. `run-checks.py` sceglie la funzione dal modulo giusto.
- **L7 — Guardia di livello 4.** In `_endpoint`: host con `%` → `None`; host non ASCII → `None` (si chiede la forma `xn--`; niente IDNA 2003); un host che è un indirizzo IP in qualsiasi forma accettata da `socket.inet_aton` (`127.1`, `0x7f.0.0.1`, `2130706433`, `0177.0.0.1`) o IPv6 (anche IPv4 mappato `::ffff:127.0.0.1`) diventa la sua forma canonica (`ipaddress.ip_address(...).compressed`, IPv4 mappato → IPv4). Il confronto con `production` e con `dast_allowlist` usa le forme canoniche da entrambe le parti.
- **L8 — Ultimi minori.** (a) `checks._is_openapi`: un `.yaml`/`.yml` che comincia con `{` e non è JSON valido si giudica con `_OPENAPI_KEY` (YAML a flusso), non più "contratto"; un `.json` non valido resta "contratto" (lo segnala `openapi.load`). (b) `checks.exit_entry`: codice di uscita negativo (processo ucciso da un segnale su POSIX) → `("error", "TOOL_ERROR")` per ogni strumento con una mappa. (c) `deterministic-checks/SKILL.md`: al livello 2 i codici di `pytest-module` (3/4 → `TOOL_ERROR`, 5 → `NO_TESTS_COLLECTED` `not_run`) e di `mypy` (2 → `TOOL_ERROR`).

## Review Focus

- Un argomento-file che passa per una cartella collegamento sotto la radice (anche `findings validate rilievi/link/FND-0001.md`) → `INPUT_UNREADABLE` `fail` in tutti e sei gli script.
- Una FIFO o un dispositivo passato come argomento-file → `INPUT_UNREADABLE` `fail` subito, senza bloccarsi su `open()`.
- Una cartella di test o di contratti con più di 10.000 voci → visita interrotta con `WALK_TRUNCATED` (livelli 2-3) o `INPUT_TOO_LARGE` (bundle, pw-lint), mai un tempo proporzionale all'albero.
- Un ID con cifre non ASCII (`W٠١`, `FND-١٢٣٤`) → `ARGS_INVALID` prima di qualsiasi percorso, e un file `FND-١٢٣٤.md` non viene letto come rilievo.
- `--target` il cui URL è `http://2130706433/` o `http://0x7f.1/` mentre `production` è `http://127.0.0.1/` → `TARGET_NOT_ALLOWED`; `dast_allowlist` con la stessa forma alternativa vale come l'IP canonico.

---

### Task 1: `avt.inputs`

**Files:**
- Create: `lib/avt/inputs.py`, `tests/test_inputs.py`

**Interfaces:**
- Consumes: `links.is_link`, `text.clip`, `MAX_INPUT_BYTES` (dove sta oggi: `grep -rn "MAX_INPUT_BYTES =" lib/avt`), `AvtError`.
- Produces: `inputs.resolve(root, arg, *, kind, label, missing_code) -> tuple[Path, Path]`; `inputs.read_text(root, arg, *, label, missing_code, errors="replace") -> tuple[Path, str]` (L1).

- [ ] **Step 1: Test che falliscono** (`tests/test_inputs.py`, cartelle in `tmp_path`):
  - `test_resolve_relative_and_absolute`: `a/b.md` e il suo percorso assoluto → stesso `(root, path)`.
  - `test_resolve_outside`: `../x.md` e un assoluto fuori → `AvtError` `INPUT_OUTSIDE_ROOT`, `status == "fail"`.
  - `test_resolve_link_segment`: cartella intermedia collegamento (symlink; su Windows junction con `mklink /J`, `pytest.skip` se nessuno dei due si crea) → `INPUT_UNREADABLE`; anche il file finale collegamento.
  - `test_resolve_root_given_through_link`: radice passata come collegamento alla vera cartella, argomento assoluto nella vera cartella → accettato.
  - `test_resolve_kinds`: `kind="dir"` su un file → `missing_code`; `kind="file"` su una cartella → `INPUT_UNREADABLE`; assente → `missing_code` con `status == "fail"`.
  - `test_resolve_fifo` (`skipif` senza `os.mkfifo`): FIFO con `kind="file"` → `INPUT_UNREADABLE` entro 1 s.
  - `test_read_text`: BOM tolto; `MAX_INPUT_BYTES + 1` byte → `INPUT_TOO_LARGE` (con `monkeypatch` di un tetto piccolo); `errors="strict"` con `b"\xff\xfe"` → `INPUT_UNREADABLE`; `errors="replace"` → testo con `�`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_inputs.py -v` → FAIL (modulo assente).
- [ ] **Step 3: Implementa** `lib/avt/inputs.py` secondo L1 (la logica di contenimento è quella di `playwright._resolve`; la lettura limitata con `open(..., "rb").read(MAX_INPUT_BYTES + 1)`).
- [ ] **Step 4: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_inputs.py -v` → PASS.
- [ ] **Step 5: Commit.** `feat(avt): one input-path helper for file arguments`

### Task 2: i sei chiamanti usano `avt.inputs`

**Files:**
- Modify: `lib/avt/guardrails.py` (`read_input`), `lib/avt/devtrack.py` (`_read_report`), `lib/avt/findings.py` (`read_input` ramo `.md`), `lib/avt/practices.py` (`input_path`, `_has_link` se resta senza usi), `lib/avt/playwright.py` (`_resolve`), `lib/avt/bundle.py` (`_resolve`)
- Test: `tests/test_findings_cli.py`, `tests/test_guardrails.py`, `tests/test_bundle.py`, `tests/test_playwright.py`, `tests/test_devtrack.py`, `tests/test_practices.py`

**Interfaces:**
- Consumes: `inputs.resolve`, `inputs.read_text` (Task 1).
- Produces: nessuna interfaccia nuova; firme pubbliche dei sei moduli invariate.

- [ ] **Step 1: Test che falliscono:**
  - `test_findings_validate_md_linked_parent` (`test_findings_cli.py`): `rilievi/link` collegamento verso una cartella fuori con `FND-0001.md` → `validate rilievi/link/FND-0001.md` dà `INPUT_UNREADABLE` `fail` (oggi lo legge).
  - Per ciascuno dei sei script un test "file non regolare" (`skipif` senza `os.mkfifo`): FIFO come argomento → `INPUT_UNREADABLE` `fail` (per `bundle --build` una FIFO al posto della cartella → `BUILD_NOT_FOUND`).
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q -k "linked_parent or fifo"` → FAIL (su Windows i test FIFO sono saltati: basta il primo).
- [ ] **Step 3: Implementa** L2: ogni funzione delega a `inputs`; `devtrack._read_report` mantiene la firma `-> tuple[str | None, Detail | None]` convertendo l'`AvtError`; `findings` ramo `.md` chiama `inputs.resolve(kind="file", missing_code="INPUT_NOT_FOUND")` e poi `_read_stored`. Togli le copie rimaste senza usi.
- [ ] **Step 4: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS, nessuna asserzione esistente cambiata.
- [ ] **Step 5: Commit.** `refactor(avt): file arguments go through avt.inputs`

### Task 3: `avt.walk` e le quattro visite

**Files:**
- Create: `lib/avt/walk.py`, `tests/test_walk.py`
- Modify: `lib/avt/bundle.py` (`_bundle_files`), `lib/avt/playwright.py` (`_test_files`), `lib/avt/checks.py` (`_contracts`, `_test_index`), `skills/deterministic-checks/SKILL.md` (codice `WALK_TRUNCATED`)
- Test: `tests/test_walk.py`, `tests/test_checks_levels.py`

**Interfaces:**
- Consumes: `links.is_link`, `links.is_link_info`, `text.clip`, `Detail`.
- Produces: `walk.bounded_walk(root, base, *, accept, max_entries, skipped, skip_dir=...) -> tuple[list[tuple[Path, os.stat_result]], bool]` (L3).

- [ ] **Step 1: Test che falliscono:**
  - `test_walk.py`: `test_walk_accepts_and_orders` (nomi ordinati, solo quelli con `accept`), `test_walk_links_skipped` (cartella e file collegamento → `FILE_SKIPPED`, mai seguiti), `test_walk_truncated` (`max_entries=5` su 20 voci → `truncated is True`, al più 5 voci contate), `test_walk_unreadable_dir` (`onerror` provocato con `monkeypatch` di `os.scandir` che solleva `PermissionError` per una sottocartella → `FILE_SKIPPED` "Cartella illeggibile"), `test_walk_non_regular` (`skipif` senza `os.mkfifo`).
  - `test_checks_levels.py`: `test_level3_contracts_walk_truncated` e `test_level2_test_index_walk_truncated` (tetto abbassato con `monkeypatch`) → avviso `WALK_TRUNCATED`, il resto del livello prosegue.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_walk.py plugins/agentic-virtual-team/tests/test_checks_levels.py -q -k "walk"` → FAIL.
- [ ] **Step 3: Implementa** `walk.py` e sostituisci le quattro visite (L3); `_contracts` tiene il suo tetto `_MAX_CONTRACTS` sui contratti trovati.
- [ ] **Step 4: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 5: Commit.** `refactor(avt): one bounded directory walk`

### Task 4: rilievi con tetto, nomi riservati, cifre ASCII

**Files:**
- Modify: `lib/avt/text.py`, `lib/avt/playwright.py`, `lib/avt/findings.py`, `lib/avt/paths.py`, `lib/avt/checks.py`, `lib/avt/sast.py`, i moduli delle regex di L5
- Test: il file dei test di `cap_details` (`grep -rln "cap_details" plugins/agentic-virtual-team/tests`), il file dei test di `ids`, `tests/test_findings_cli.py`

**Interfaces:**
- Produces: `text.CappedDetails(limit: int = MAX_DETAILS)` con `add`, `extend`, `result`, `total`, `error_total`; `paths.RESERVED_NAMES: frozenset[str]`, `paths.is_reserved_name(part: str) -> bool` (L4, L5).

- [ ] **Step 1: Test che falliscono:**
  - `test_capped_details_matches_cap_details`: per liste di 0, 999, 1000, 1001 e 3000 voci miste errori/avvisi, `CappedDetails` riempita una voce alla volta dà lo stesso risultato di `cap_details`.
  - `test_reserved_names`: `is_reserved_name("CON.json")`, `"com1"`, `"nul.txt"` → `True`; `"console"` → `False`.
  - `test_ids_ascii_only`: `ids.ID_PATTERN.fullmatch("FND-١٢٣٤")`, `waves.WAVE_ID.match("W٠١")` → nessuna corrispondenza; `findings.check_id("FND-١٢٣٤")` → `ARGS_INVALID`; un file `rilievi/FND-١٢٣٤.md` non compare in `findings.load`.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q -k "capped_details or reserved_names or ascii_only"` → FAIL.
- [ ] **Step 3: Implementa** L4 e L5: `cap_details` usa `CappedDetails`; `playwright._Details` sparisce; `findings._Skips` conserva l'interfaccia e usa `CappedDetails` per i suoi avvisi; `checks` e `sast` usano `paths.is_reserved_name`; aggiungi `re.ASCII` alle regex elencate in L5.
- [ ] **Step 4: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS.
- [ ] **Step 5: Commit.** `refactor(avt): shared capped details, reserved names, ASCII ids`

### Task 5: divisione di `checks.py`

**Files:**
- Create: `lib/avt/checks_wave.py`, `lib/avt/checks_target.py`
- Modify: `lib/avt/checks.py`, `lib/avt/wavegate.py` (import), `skills/deterministic-checks/scripts/run-checks.py`, i test che importano o modificano con `monkeypatch` le funzioni spostate (`grep -rn "checks\.\(run_level[234]\|_level\|_contracts\|_is_openapi\|_openapi_lint\|_adapter\|_write_result\|_results_dir\|_endpoint\|_same_service\|target_url\)" plugins/agentic-virtual-team/tests`)

**Interfaces:**
- Produces: `checks_wave.run_level2`, `checks_wave.run_level3` e `checks_target.run_level4`, `checks_target.target_url` con le firme di oggi; in `checks` restano le parti comuni elencate in L6. Nessun ciclo d'import: `checks_wave` e `checks_target` importano `checks`, mai il contrario.

- [ ] **Step 1: Sposta** il codice secondo L6 senza cambiarne i corpi; aggiorna import e bersagli `monkeypatch`.
- [ ] **Step 2: Verifica lo spostamento.** Run: `git diff --color-moved=zebra main -- plugins/agentic-virtual-team/lib/avt/checks*.py` → le righe tolte da `checks.py` compaiono come spostate; le sole righe nuove sono import e intestazioni di modulo.
- [ ] **Step 3: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS; `wc -l plugins/agentic-virtual-team/lib/avt/checks*.py` → nessun file oltre 600 righe.
- [ ] **Step 4: Commit.** `refactor(deterministic-checks): split checks into common, wave and target modules`

### Task 6: divisione di `playwright.py` e `practices.py`

**Files:**
- Create: `lib/avt/pw_lint.py`, `lib/avt/pw_trace.py`, `lib/avt/pw_run.py`, `lib/avt/practice_rules.py`
- Modify: `lib/avt/playwright.py`, `lib/avt/practices.py`, `lib/avt/sast.py` (se importa da `practices` le funzioni spostate), i quattro script `pw-*.py`, `practice-rule.py`, `tests/test_playwright.py`, `tests/test_practices.py`

**Interfaces:**
- Produces: `pw_lint.lint`, `pw_lint.lint_path`; `pw_trace.trace_summary`; `pw_run.parse_report`, `pw_run.run`, `pw_run.flaky`, `pw_run.flaky_settings`; `practice_rules.rule_path`, `practice_rules.test_rule`, `practice_rules.check_bpr`; in `practices` restano `catalog`, `catalog_report`, `brief`, `write_brief`, `input_path`, `count_lines`, `brief_size`, `size_details`, `max_lines`, `check_wave`, `check_lang`. Firme invariate.

- [ ] **Step 1: Sposta** il codice secondo L6 senza cambiarne i corpi; aggiorna import, script e bersagli `monkeypatch`.
- [ ] **Step 2: Verifica lo spostamento.** Run: `git diff --color-moved=zebra main -- plugins/agentic-virtual-team/lib/avt/pw_*.py plugins/agentic-virtual-team/lib/avt/playwright.py plugins/agentic-virtual-team/lib/avt/practice*.py` → solo spostamenti, import e intestazioni.
- [ ] **Step 3: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests -q` → PASS; nessun file di `lib/avt` oltre 600 righe salvo `openapi.py` (non toccato).
- [ ] **Step 4: Commit.** `refactor(playwright-testing): split playwright and practices modules`

### Task 7: guardia di livello 4

**Files:**
- Modify: `lib/avt/checks_target.py` (`_endpoint`), `skills/deterministic-checks/SKILL.md` (forme degli host)
- Test: `tests/test_checks_levels.py`

**Interfaces:**
- Consumes: `checks_target.target_url` (Task 5).
- Produces: `_endpoint(url) -> tuple[str, str, int] | None` con host canonico (L7).

- [ ] **Step 1: Test che falliscono** (`test_target_url_canonical_hosts`, parametrizzato, `production: http://127.0.0.1/`): `http://2130706433/`, `http://0x7f.1/`, `http://0177.0.0.1/`, `http://127.1/`, `http://[::ffff:127.0.0.1]/` → `TARGET_NOT_ALLOWED` "stesso host"; `http://staging.example.com%2e/` e `http://h%41st/` → rifiutati come illeggibili; `http://bücher.example/` → rifiutato con l'indicazione della forma `xn--`; `dast_allowlist: ["http://0x0a.0.0.1:8080"]` con ambiente `http://10.0.0.1:8080` → ammesso.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_checks_levels.py -q -k canonical_hosts` → FAIL.
- [ ] **Step 3: Implementa** L7 in `_endpoint` (`socket.inet_aton` solo su host fatti di cifre, punti e notazione esadecimale `0x`; `ipaddress.ip_address` per IPv6 tra parentesi quadre; `ipv4_mapped` → IPv4).
- [ ] **Step 4: Verifica.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_checks_levels.py -q` → PASS.
- [ ] **Step 5: Commit.** `fix(deterministic-checks): canonical hosts in the level-4 production guard`

### Task 8: ultimi minori e controllo finale

**Files:**
- Modify: `lib/avt/checks_wave.py` (`_is_openapi`), `lib/avt/checks.py` (`exit_entry`), `skills/deterministic-checks/SKILL.md`, `README.md` del plugin (moduli di `lib/avt` se elencati)
- Test: `tests/test_checks_levels.py`, suite completa

**Interfaces:**
- Consumes: Task 3, 5.

- [ ] **Step 1: Test che falliscono:**
  - `test_flow_style_yaml_not_a_contract`: `progetto/contratti/x.yaml` con `{a: 1}` → non passato a `openapi-lint`; `{openapi: 3.0.0, info: {title: t, version: "1"}, paths: {}}` → passato; `y.json` con `{bad` → passato (lo segnala `openapi.load`).
  - `test_exit_entry_negative_code`: `ToolRun` con `returncode=-9` e la mappa di `osv-scanner` → `("error", "TOOL_ERROR")`; senza mappa → comportamento di oggi.
- [ ] **Step 2: Verifica che falliscono.** Run: `python -m pytest plugins/agentic-virtual-team/tests/test_checks_levels.py -q -k "flow_style or negative_code"` → FAIL.
- [ ] **Step 3: Implementa** L8 (a) e (b); scrivi L8 (c) nella SKILL; nel README, se elenca i moduli di `lib/avt`, aggiungi `inputs`, `walk`, `checks_wave`, `checks_target`, `pw_lint`, `pw_trace`, `pw_run`, `practice_rules`.
- [ ] **Step 4: Suite completa.** Run: `python -m pytest -q` dalla radice → tutti PASS (1690 di 1C-4 più i nuovi); `grep -rn "_RESERVED\b\|class _Details\|def _resolve" plugins/agentic-virtual-team/lib/avt` → nessun risultato.
- [ ] **Step 5: Commit.** `fix(deterministic-checks): flow-style YAML contracts and signal exit codes`
