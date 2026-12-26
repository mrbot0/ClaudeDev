# Agentic Virtual Team — Piano 1B: Agenti, skill e comandi del nucleo — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dare al plugin `agentic-virtual-team` gli agenti, le skill e i comandi del nucleo (fase 1 della sezione 15.3), l'hook dei controlli di livello 1 e i test strutturali che li tengono coerenti, chiudendo i rilievi rimandati del piano 1A che servono a questo lavoro.

**Architecture:** Gli agenti sono file `agents/<nome>.md` con frontmatter Claude Code e corpo in italiano a sezioni fisse; le skill sono `skills/<nome>/SKILL.md` (più `references/`) che dicono quando e come chiamare gli script deterministici; i comandi `/agentic-virtual-team:<nome>` sono skill richiamabili dall'utente che fanno lavorare la sessione principale come `EngineeringManager`. Un controllore strutturale in Python (`tests/plugin_checks.py`) verifica frontmatter, nomi, coerenza con il registro `avt.agents`, script e riferimenti citati; gli script citati ma non ancora scritti stanno in un elenco esplicito (`tests/pending-scripts.yaml`) che il piano 1C svuota. Il codice di prodotto nuovo è solo `run-checks.py` livello 1 con l'hook `PostToolUse`, più le correzioni a scheduler e registro delle wave.

**Tech Stack:** Python ≥ 3.10 (libreria standard + PyYAML 6), pytest 8, Markdown con frontmatter YAML, plugin Claude Code (agenti, skill, `hooks/hooks.json`).

**Spec:** `docs/specs/2026-10-17-software-engineering-team-design.md` (sezioni 5.3, 5.6, 6, 7, 13.2, 13.4, 13.5, 15.3, 17) e, in `docs/specs/agentic-virtual-team/`: `00-formati-e-configurazione.md` (§3.7, 3.12, 4, 5, 6, 7, 8, 9), `01-manager.md`, `02-contesto-conoscenza.md`, `03-prodotto-requisiti-business.md` (§2.1-2.2, §4.1-4.2), `04-architettura.md` (§2.1, 2.3, 2.6, §3.1, 3.3, 3.6), `05-sviluppo.md`, `06-qualita.md`; spec v4.1.0 `Claude Multi-Agent Code Review & Engineering Suite.markdown` (§3.2-3.3, §4) per i revisori esistenti. In caso di conflitto vince la spec, salvo le decisioni D1-D10 qui sotto.

**Piani della fase 1:** 1A fondamenta (fatto, su `main`, 211 test); **1B questo piano**; 1C script dei gruppi del nucleo (svuota `tests/pending-scripts.yaml`, chiude G1-G2); 1D spec v5.0.0 (riporta nella spec D1-D10, G1-G6 e il nuovo nome); 1E progetto pilota e profilo Ollama.

**Ramo:** `feat/avt-fase1b` da `main` (come R1 del piano 1A: una sola checkout su Windows). Tutti i comandi `pytest` si lanciano dalla radice del repository (`pytest.ini` imposta `testpaths` e `pythonpath`).

## Global Constraints

- Plugin: nome `agentic-virtual-team`, cartella `plugins/agentic-virtual-team/`; i percorsi di questo piano sono relativi a quella cartella salvo indicazione.
- Python ≥ 3.10; esecuzione solo libreria standard + `PyYAML>=6.0`; pytest solo per i test; file UTF-8 senza BOM, fine riga `\n`.
- Script: un solo JSON su stdout `{"tool","version","status","summary","details","duration_ms", ...extra}`; `status` `pass|fail|error|not_run` → uscita 0|1|2|3; `not_run` ed `error` non valgono mai come `pass`; `details[].code` MAIUSCOLO con `_`; `message`/`summary` in italiano. Unica eccezione: `run-checks.py --from-hook` (D5).
- Regola degli stati (R16 del piano 1A): operazione rifiutata su input valido = `fail` (1); guasto di strumento o di stato = `error` (2).
- Orario sempre da `avt.clock.now()` (`AVT_NOW` nei test); date ISO 8601 con fuso.
- Modelli sempre alias `haiku` | `sonnet` | `opus`.
- Agenti: file `agents/<nome>.md`, `name` = nome del file senza `.md`, kebab-case; il nome di catalogo (`BackendEngineer`) si ottiene togliendo i trattini e confrontando senza maiuscole con `avt.agents.AGENTS`.
- Frontmatter degli agenti: solo `name`, `description`, `tools`, `disallowedTools`, `model`, `skills` (gli agenti dei plugin ignorano `hooks`, `mcpServers`, `permissionMode`); `tools` e `disallowedTools` come stringa separata da virgole; `model` uguale a `avt.agents.DEFAULT_MODELS[<nome di catalogo>]`; ogni agente precarica `team-protocol`.
- `description` di agenti e skill in inglese e con la frase `Agentic Virtual Team`; corpi di agenti e skill in italiano.
- Skill: `SKILL.md` ≤ 500 righe; `team-protocol` < 150 righe; le skill che non sono comandi hanno `user-invocable: false`.
- Un comando di script dentro una skill ha sempre questa forma esatta: `python "${CLAUDE_PLUGIN_ROOT}/skills/<skill>/scripts/<script>.py" --root "${CLAUDE_PROJECT_DIR}" <sottocomando> ...`; mai `${CLAUDE_SKILL_DIR}`. Una skill con almeno un comando ha `allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)`.
- I corpi degli agenti non contengono percorsi di script né `${...}`: gli script si usano solo tramite le skill.
- Commit in formato Conventional Commits con la riga `Co-Authored-By` del modello che ha scritto il commit (R5 del piano 1A).

## Decisioni di questo piano

- **D1 — Sessione principale.** L'`EngineeringManager` lavora nella sessione normale tramite i comandi: ogni comando di flusso fa caricare con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`. `agents/engineering-manager.md` resta per chi usa `claude --agent agentic-virtual-team:engineering-manager`, e la sua `description` dice di non delegargli lavoro come subagent. Motivo (01 §2.1 chiede al piano di scegliere): i comandi sono il punto d'ingresso (17.5) e funzionano in qualsiasi sessione; `--agent` sostituisce il prompt di sistema e obbliga a riavviare la sessione.
- **D2 — Percorsi negli script.** `${CLAUDE_PLUGIN_ROOT}` e `${CLAUDE_PROJECT_DIR}`, che Claude Code sostituisce nel testo di skill e agenti, al posto di `${CLAUDE_SKILL_DIR}`; sempre tra virgolette e con `--root` esplicito. Motivo: queste variabili non esistono nell'ambiente dei comandi `Bash` e i percorsi possono contenere spazi; una sola forma permette di controllarla con un test.
- **D3 — Avvio con scelta del modello.** `scheduler.py start` senza `--model` sceglie il modello con `model-select`, registra la voce `MSEL` e avvia, in un solo comando. Sequenza documentata: `next` (anteprima, non scrive) → `start --agent A --task T` → strumento `Agent` con il modello restituito → `done`. `model-select.py select` + `start --model M --selection MSEL-n` resta per le escalation (giri di correzione, `--hint`). Motivo: `next` non scrive (sezione 8 del file 00) e l'`EngineeringManager` non ha `Write` per preparare file di segnali.
- **D4 — Revisori esistenti nel nucleo.** `BestPracticeIdiomatic`, `TestingRegression`, `SecuritySAST`, `RefactoringSynthesizer` e `ModelBudgetMeta` stanno per ora nel plugin `agentic-virtual-team`; passeranno a `agentic-virtual-team-review` (5.6) nella fase 4 con gli altri 19. Motivo: non è documentato se il campo `skills` di un agente possa precaricare skill di un altro plugin.
- **D5 — Hook di livello 1.** `hooks/hooks.json` in forma exec (`command: "python"` + `args`), `matcher: "Write|Edit"`, `timeout: 30`. Con `--from-hook` `run-checks.py` legge l'input del hook da stdin e stampa **il JSON del protocollo dei hook**: `{}` se non c'è nulla da dire, `{"decision": "block", "reason": ...}` se un controllo fallisce, `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": ...}}` se uno strumento va in errore; esce sempre con 0 e non scrive file. Gli strumenti mancanti (`not_run`) restano silenziosi nel hook: li dichiarano il livello 2 e il gate della wave.
- **D6 — Strumenti di livello 1.** In `checks.level1.<linguaggio>` di `project.yaml` una voce è il nome di uno strumento noto (`ruff-format`, `ruff`, `prettier`, `eslint`) oppure una mappa `{name: S, command: [arg, ..., "{file}"]}`. Gli strumenti noti girano in sola verifica (non riscrivono il file). Cache per hash rimandata al piano 1C (livelli 2-3).
- **D7 — Comandi del nucleo.** Completi: `new-project`, `feature`, `fix`, `review`, `ingest-docs`, `status`, `resume`. Segnaposto (`disable-model-invocation: true`, messaggio fisso): `port`, `release`, `mail`, `studio`, `business`, `browser`, `calibrate`, `local-mode`. Gli agenti dei flussi che il nucleo non contiene (es. `DebuggingRCA` in `fix`, `AcceptanceTraceability` in `feature`) vengono dichiarati all'utente e saltati (5.6: "se serve un agente non installato, il responsabile lo segnala all'utente").
- **D8 — Formato del registro (00 §5.3).** `start`: `<agente> | <modello> | <MSEL o -> | base=<sha o -> | files=<a,b>` (`files=` in coda è un'estensione compatibile: serve alla ripresa e a `plan-drift.py`); `finish`: `<stato> [| commits=<a..b>] [| tests=<n/m>]`. ID di task: `Wnn-Tnn` oppure `Wnn-<nome>` (`W03-review`, `W03-post-code`).
- **D9 — Annullare una voce in coda.** Nuovo `scheduler.py cancel --agent A --task T --reason S`: toglie la voce dalla coda, la registra in `cancelled` e avvisa con `DEPENDENTS_BLOCKED` per ogni task in coda che non potrà più partire.

- **D10 — Nomi interni invariati.** Dopo il cambio di nome (G3) restano come sono la libreria `lib/avt`, le variabili `AVT_*`, i nomi dei file di piano (`avt-fase1*`) e la cartella `docs/specs/agentic-virtual-team/`. Motivo: sono nomi interni, non visibili nei comandi, e cambiarli toccherebbe tutto il codice e i test del piano 1A senza effetti per l'utente.

## Lacune della spec segnalate (da chiudere in 1C/1D)

- **G1** Nessuno script crea `.team-memory/config/` in un progetto nuovo: `orchestrate-flow` e `new-project` citano `flow-profile.py init` (in `pending-scripts.yaml`); il piano 1C lo definisce (copia di `project.yaml`, `profiles.yaml`, `routing.yaml` da modelli).
- **G2** I flussi `feature`, `fix`, `review`, `ingest-docs` sono solo in prosa (7.2, 7.3, 7.6, 7.11): `profiles.yaml` deve contenerli (1C).
- **G3** (risolta il 2026-10-18) `claude plugin validate` rifiuta i nomi che iniziano con `claude-`: su decisione dell'utente il plugin si chiama ora **Agentic Virtual Team** (`agentic-virtual-team`, sigla AVT). Cartella, `plugin.json`, `marketplace.json`, `pytest.ini` e README sono già rinominati nel repository; la spec (titolo, 5.6, 15.2, nomi della famiglia di plugin `agentic-virtual-team-*`) si aggiorna nel piano 1D.
- **G4** Revisione 3: `OversightMonitor`, `APIEngineer`, `IaCArchitect`, `FeatureResearch` non sono nell'elenco del nucleo (15.3) e restano fuori da 1B; le skill `induction-method` e `practice-brief` entrano perché agenti del nucleo le precaricano (05 §6.2, 06 §5).
- **G5** `calibrate` (auto-ricalibrazione, punto 2 di 15.3) e `local-mode` (piano 1E) sono segnaposto; `team-evaluation` non include la parte `calibration`.
- **G6** I server MCP essenziali del nucleo (15.3: Chrome DevTools, Playwright, documentazione delle librerie, GitHub) non entrano in 1B: gli agenti dei plugin ignorano `mcpServers` e il `.mcp.json` del plugin richiede autorizzazioni dell'utente; vanno nel piano 1E con il progetto pilota. Le skill `mcp-usage` e `playwright-testing` descrivono già il ripiego da riga di comando (13.5, regola 5).

## Review Focus

1. **Percorsi con spazi** (la cartella del repository stesso è `multi ag plugin`): hook e comandi degli script devono funzionare con `CLAUDE_PLUGIN_ROOT` o radice del progetto che contengono spazi → forma exec del hook, virgolette obbligatorie (regola del Task 3), test del hook in una cartella con spazi (Task 4).
2. **Hook in un progetto qualsiasi**: con il plugin attivo l'hook scatta a ogni `Write`/`Edit` anche dove il team non esiste; senza `.team-memory/config/project.yaml`, su file fuori dal progetto, cancellati o non di codice, o con stdin non JSON, esce con 0 e `{}` senza traceback (Task 4).
3. **Percorso Windows nell'input del hook** (`C:\...\src\a.py`, lettera di unità maiuscola o minuscola): il file va riconosciuto come interno al progetto (Task 4).
4. **Strumento di lint mancante o bloccato**: mai `pass`; mancante → `not_run`, oltre il tempo → `error` con `TOOL_TIMEOUT`, mai attesa oltre il limite (Task 4).
5. **Annullamento di un task da cui altri dipendono, e scelta del modello che fallisce all'avvio**: i dipendenti vanno segnalati, non lasciati bloccati in silenzio; se la scelta fallisce la voce resta in coda e nessuna voce `MSEL` viene scritta (Task 1).

---

## Struttura dei file

```
plugins/agentic-virtual-team/
├── agents/                                     # 26 agenti del nucleo (Task 7-11)
├── hooks/hooks.json                            # hook di livello 1 (Task 4)
├── lib/avt/
│   ├── scheduler.py                            # + cancel, start con scelta del modello (Task 1)
│   ├── ledger.py                               # ID non-wave, campi 5.3 (Task 2)
│   └── checks.py                               # controlli di livello 1 e risposta al hook (Task 4)
├── skills/
│   ├── <skill>/SKILL.md (+ references/)        # 44 skill del nucleo (Task 4-11)
│   ├── <comando>/SKILL.md                      # 15 comandi (Task 12)
│   ├── deterministic-checks/scripts/run-checks.py     (Task 4)
│   ├── team-scheduler/scripts/scheduler.py     # + cancel, start senza --model (Task 1)
│   └── dev-tracking/scripts/progress.py        # + --base, --commits, --tests (Task 2)
└── tests/
    ├── plugin_checks.py                        # controllore strutturale (Task 3)
    ├── pending-scripts.yaml                    # script citati e non ancora scritti (Task 3; svuotato da 1C)
    ├── test_plugin_checks.py                   # test del controllore (Task 3)
    ├── test_plugin_structure.py                # controllore sul plugin reale; liste estese nei Task 4-12
    ├── test_checks.py, test_hook.py            # (Task 4)
    └── test_scheduler.py, test_ledger.py, test_contract_all_scripts.py   # estesi (Task 1, 2, 4)
```

`tests/` non è un pacchetto: `test_*.py` importa `plugin_checks` come modulo vicino (modalità di import predefinita di pytest).

**Corpo di un agente** — sezioni fisse in quest'ordine, contenuto dalla scheda della spec indicata nel task:

```markdown
# <NomeDiCatalogo>

Sei `<NomeDiCatalogo>` del Agentic Virtual Team (gruppo <gruppo>, rispondi a <responsabile>).

## Scopo
## Quando intervieni
## Input
## Workflow
## Casi limite            (solo se la scheda ne ha)
## Output
## Criteri di fine
## Limiti
## Fine del lavoro        (sempre: restituisci il contratto di stato come dice team-protocol)
```

**`SKILL.md`** — frontmatter; `# <nome>`; `## Quando usare questa skill`; le sezioni elencate dalla spec per quella skill; se la skill ha comandi, `## Script` con una tabella *comando · cosa fa · codici* (codici alla lettera dalla spec); se cita riferimenti, `## Riferimenti` con i percorsi `references/<file>.md`.

---

### Task 1: Scheduler — `cancel`, avvio con scelta del modello, dipendenze all'avvio

**Files:**
- Modify: `lib/avt/scheduler.py`, `skills/team-scheduler/scripts/scheduler.py`
- Test: `tests/test_scheduler.py`

**Interfaces:**
- Consumes: `models.select_model(root, agent, task, task_type, raw_signals) -> dict`, `models.record(root, msel) -> str` (piano 1A).
- Produces:
  - `start(root, agent, task, model: str | None = None, selection: str | None = None) -> dict` → `{"model": str, "model_selection": str | None}`. Controlli sotto lock in quest'ordine: fermo del flusso (`FLOW_HALTED`) → voce in coda (`NOT_QUEUED`) → tutte le `depends_on` soddisfatte, altrimenti `AvtError("DEPENDENCY_PENDING", ..., status="fail")` → limiti (`LIMIT_REACHED`) → se `model is None`: `select_model` con `task_type` e `signals` della voce, poi `record`, e la `selection` diventa l'ID `MSEL`. `selection` senza `model` → `ARGS_INVALID`. Se `select_model` solleva, la voce resta in coda e nulla viene scritto. Le chiamate esistenti `start(root, a, t, "sonnet", None)` restano valide.
  - `cancel(root, agent, task, reason: str) -> list[str]`: voce attiva → `AvtError("CANCEL_ACTIVE", "... usa done --status error", status="fail")`; non in coda → `NOT_QUEUED` (`fail`); `reason` vuoto → `ARGS_INVALID`; altrimenti toglie la voce, aggiunge a `state["cancelled"]` `{"agent", "task", "reason", "cancelled": <iso>}` e restituisce i task in coda che dipendono da `task` quando nessun'altra voce in coda o attiva ha lo stesso `task` e `task` non è già soddisfatto.
  - `_load`/`_save` conservano la lista `cancelled` (default `[]`).
  - CLI: `start --agent A --task T [--model M] [--selection MSEL-n]` con extra `{"model", "model_selection"}`; `cancel --agent A --task T --reason S` con extra `{"blocked_dependents": [...]}` e un `Detail("DEPENDENTS_BLOCKED", "warning", ..., <task>)` per ciascuno, stato `pass`.

- [ ] **Step 1: Test che falliscono** (in `tests/test_scheduler.py`)

```python
def test_start_without_model_selects_and_records(project_root):
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2)
    expected = next_batch(project_root)[0]["model"]
    out = start(project_root, "SecuritySAST", "W01-review")
    assert out == {"model": expected, "model_selection": "MSEL-0001"}
    assert (project_root / ".team-memory/stato/modelli/MSEL-0001.json").is_file()
    assert status_view(project_root)["active"][0]["model_selection"] == "MSEL-0001"

def test_start_selection_without_model_is_args_invalid(project_root): ...  # ARGS_INVALID
def test_start_with_pending_dependency_fails(project_root):
    enqueue(project_root, "BackendEngineer", "W01-T01", "implement_from_plan", 1)
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2, ["W01-T01"])
    with pytest.raises(AvtError) as e:
        start(project_root, "SecuritySAST", "W01-review")
    assert e.value.code == "DEPENDENCY_PENDING" and e.value.status == "fail"

def test_start_selection_error_writes_nothing(project_root): ...
    # dopo enqueue, scrivere ".team-memory/stato/budget.json" = "{" → start solleva STATE_CORRUPT;
    # la voce è ancora in coda; nessun file in stato/modelli/
def test_start_limit_checked_before_selection(project_root): ...
    # limite max_active pieno → LIMIT_REACHED e nessun file in stato/modelli/
def test_cancel_reports_blocked_dependents(project_root):
    enqueue(project_root, "BackendEngineer", "W01-T01", "implement_from_plan", 1)
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2, ["W01-T01"])
    assert cancel(project_root, "BackendEngineer", "W01-T01", "piano cambiato") == ["W01-review"]
    assert [q["task"] for q in status_view(project_root)["queue"]] == ["W01-review"]

def test_cancel_same_task_other_agent_not_blocking(project_root): ...
    # W01-review per SecuritySAST e TestingRegression; W01-synthesis dipende da W01-review;
    # cancel di SecuritySAST → [] (TestingRegression su W01-review è ancora in coda)
def test_cancel_active_fails(project_root): ...      # CANCEL_ACTIVE, status fail
def test_cancel_not_queued_fails(project_root): ...  # NOT_QUEUED, status fail
def test_cancel_empty_reason(project_root): ...      # ARGS_INVALID
def test_cli_cancel_and_auto_start(project_root, run_script): ...
    # enqueue; start senza --model → code 0, out["model_selection"] == "MSEL-0001";
    # enqueue di W02-T01 e di un dipendente; cancel di W02-T01 → code 0,
    # out["blocked_dependents"] == [<dipendente>], details[0]["code"] == "DEPENDENTS_BLOCKED"
```

- [ ] **Step 2:** `python -m pytest plugins/agentic-virtual-team/tests/test_scheduler.py -v` → i nuovi test FAIL (`cancel` non esiste, `start` vuole `model`).
- [ ] **Step 3:** implementare in `lib/avt/scheduler.py` e nello script.
- [ ] **Step 4:** stesso comando → PASS; poi `python -m pytest -q` → tutto verde.
- [ ] **Step 5: Commit** `feat(team-scheduler): cancel queued items and start with automatic model selection`

---

### Task 2: Registro delle wave — ID non-wave e campi della sezione 5.3

**Files:**
- Modify: `lib/avt/ledger.py`, `skills/dev-tracking/scripts/progress.py`
- Test: `tests/test_ledger.py`

**Interfaces:**
- Produces:
  - `_TASK_RE = re.compile(r"(W\d{2,})-(?:T\d{2,}|[a-z][a-z0-9]*(?:-[a-z0-9]+)*)")` usato con `fullmatch` in `wave_of` e in `read`; messaggio di `TASK_ID_INVALID`: "atteso Wnn-Tnn o Wnn-<nome>".
  - `start(root, task, agent, model, files, selection=None, step="1", base: str | None = None) -> str`: campi `[agent, model, selection or "-", f"base={base or '-'}", "files=" + ",".join(files)]`; `base` presente deve rispettare `^[0-9a-f]{7,40}$`, altrimenti `ARGS_INVALID`.
  - `FINISH_STATUSES = ("DONE", "DONE_WITH_CONCERNS", "NEEDS_CONTEXT", "BLOCKED")`.
  - `finish(root, task, status, commits: str | None = None, tests: str | None = None) -> str`: `status` fuori da `FINISH_STATUSES` → `ARGS_INVALID`; `commits` deve rispettare `^[0-9a-f]{7,40}(\.\.[0-9a-f]{7,40})?$` e `tests` `^\d+/\d+$`, altrimenti `ARGS_INVALID`; campi `[status]`, poi `commits=<...>` e `tests=<...>` solo se presenti. Tutte le validazioni prima di scrivere.
  - CLI `progress.py`: `start ... [--base SHA]`, `finish --task T --status S [--commits A..B] [--tests N/M]`.

- [ ] **Step 1: Test che falliscono**

```python
def test_non_wave_task_ids(project_root):
    assert wave_of("W03-review") == "W03" and wave_of("W03-post-code") == "W03"
    for bad in ("W03-", "W03-Review", "W3-T1", "T02", "W03-T02\n"):
        with pytest.raises(AvtError):
            wave_of(bad)
    append(project_root, "W03-review", "review", ["spec=ok", "quality=ok"])
    assert read(project_root, "W03")[0]["task"] == "W03-review"

def test_start_line_matches_spec_5_3(project_root):
    line = start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["src/a.py"],
                 "MSEL-0120", base="4f2a9c1")
    assert line == ("2026-10-17T10:00:00+02:00 | W03-T02 | start | BackendEngineer | sonnet"
                    " | MSEL-0120 | base=4f2a9c1 | files=src/a.py")

def test_finish_line_matches_spec_5_3(project_root):
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["src/a.py"])
    line = finish(project_root, "W03-T02", "DONE", commits="4f2a9c1..8d01b2e", tests="5/5")
    assert line.endswith("| finish | DONE | commits=4f2a9c1..8d01b2e | tests=5/5")

def test_finish_rejects_bad_values(project_root): ...  # status "OK", commits "abc", tests "5" → ARGS_INVALID, nulla scritto
def test_start_rejects_bad_base(project_root): ...     # base "HEAD" → ARGS_INVALID
def test_cli_start_finish_fields(project_root, run_script): ...
    # progress.py start --task W03-T02 ... --base 4f2a9c1; finish --status DONE --commits 4f2a9c1..8d01b2e --tests 5/5
    # → code 0; read() con i campi attesi; in-lavorazione.json senza task attivi
```

E aggiornare l'asserzione esistente di riga 22 di `tests/test_ledger.py`: i campi attesi diventano `["BackendEngineer", "sonnet", "MSEL-0001", "base=-", "files=src/ordini/export.py"]`.

- [ ] **Step 2:** `python -m pytest plugins/agentic-virtual-team/tests/test_ledger.py -v` → FAIL.
- [ ] **Step 3:** implementare libreria e script.
- [ ] **Step 4:** stesso comando → PASS; `python -m pytest -q` → tutto verde (anche `test_models.py`, che conta i giri di correzione dal registro).
- [ ] **Step 5: Commit** `feat(dev-tracking): non-wave task ids and ledger fields per spec 5.3`

---

### Task 3: Controllore strutturale del plugin

**Files:**
- Create: `tests/plugin_checks.py`, `tests/pending-scripts.yaml`, `tests/test_plugin_checks.py`, `tests/test_plugin_structure.py`

**Interfaces:**
- Consumes: `avt.agents.AGENTS`, `avt.agents.DEFAULT_MODELS`.
- Produces (`tests/plugin_checks.py`; le funzioni `check_*` restituiscono l'elenco dei problemi come stringhe in italiano, lista vuota = tutto bene):
  - `parse_frontmatter(path: Path) -> tuple[dict, str]`: YAML tra le prime due righe `---` e corpo; `ValueError` se manca o non è una mappa.
  - `catalog_name(agent_name: str) -> str | None`: voce di `AGENTS` uguale a `agent_name.replace("-", "")` senza maiuscole.
  - `script_commands(text: str) -> list[tuple[str, str]]`: coppie `(skill, script)` dalle righe nella forma dei Global Constraints.
  - `bad_script_lines(text: str) -> list[str]`: righe con `python` seguito da un percorso `*.py` che non rispettano quella forma (anche se manca `--root "${CLAUDE_PROJECT_DIR}"` subito dopo il percorso).
  - `check_agent(path: Path, plugin_root: Path) -> list[str]`
  - `check_skill(path: Path, plugin_root: Path, pending: set[str], commands: set[str]) -> list[str]`
  - `check_hooks(path: Path, plugin_root: Path) -> list[str]`
  - `check_pending(pending: set[str], plugin_root: Path) -> list[str]`
  - `load_pending(path: Path) -> set[str]`: chiavi di `pending-scripts.yaml` (`skills/<skill>/scripts/<script>.py`).
  - Costanti: `AGENT_KEYS = {"name", "description", "tools", "disallowedTools", "model", "skills"}`; `SKILL_KEYS = {"name", "description", "allowed-tools", "user-invocable", "disable-model-invocation", "argument-hint"}`; `KNOWN_TOOLS = {"Read", "Grep", "Glob", "Bash", "Write", "Edit", "Agent", "Skill", "WebSearch", "WebFetch"}`; `AGENT_HEADINGS = ("## Scopo", "## Workflow", "## Criteri di fine", "## Limiti")`; `MAX_LINES = {"team-protocol": 149}` (default 500); `ALLOWED_TOOLS = 'Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)'`.
- Regole di `check_agent`: chiavi ⊆ `AGENT_KEYS`; `name` = nome del file e kebab-case; `description` non vuota con `Agentic Virtual Team`; `catalog_name` trovato e il corpo contiene `` `<NomeDiCatalogo>` ``; `model` = `DEFAULT_MODELS[catalogo]`; nomi di `tools`/`disallowedTools` in `KNOWN_TOOLS` e nessuno in entrambe; `skills` lista ≤ 32 che contiene `team-protocol`, dove ogni skill esiste, ha `user-invocable: false` e non ha `disable-model-invocation: true` (così nessun comando è precaricato); tutte le `AGENT_HEADINGS`; corpo senza `scripts/` né `${`.
- Regole di `check_skill`: chiavi ⊆ `SKILL_KEYS`; `name` = nome della cartella; `description` con `Agentic Virtual Team`, ≤ 1536 caratteri; righe ≤ limite; `# <name>` e `## Quando usare questa skill`; niente `${CLAUDE_SKILL_DIR}`; `bad_script_lines` vuoto; ogni `(skill, script)` esiste o è in `pending`; con almeno un comando `allowed-tools` = `ALLOWED_TOOLS`; ogni `references/<...>.md` citato esiste nella cartella della skill; skill non in `commands` → `user-invocable: false`.
- Regole di `check_hooks`: JSON con chiave `hooks` (mappa di eventi); ogni handler `type: command` ha `command: "python"`, `args[0]` che inizia con `${CLAUDE_PLUGIN_ROOT}/` e indica un file esistente, `timeout` ≤ 60.
- Regole di `check_pending`: ogni voce rispetta `skills/<kebab>/scripts/<kebab>.py` e il file **non** esiste (se esiste va tolta dall'elenco).
- `tests/test_plugin_structure.py`: liste `NUCLEUS_AGENTS: list[str] = []`, `NUCLEUS_SKILLS: list[str] = []`, `COMMANDS: list[str] = []` (riempite dai Task 4-12); un test parametrizzato per ogni `agents/*.md` e ogni `skills/*/SKILL.md` presenti che chiede lista vuota da `check_agent`/`check_skill` (con `commands=set(COMMANDS)`); `test_agents_match_expected` (insieme dei file in `agents/` = `NUCLEUS_AGENTS`); `test_skills_match_expected` (cartelle di `skills/` con `SKILL.md` = `NUCLEUS_SKILLS` ∪ `COMMANDS`); `test_hooks` (se esiste `hooks/hooks.json`); `test_pending`.

`tests/pending-scripts.yaml` — commento in testa: "Script citati dalle skill del nucleo e realizzati nel piano 1C: togliere la riga quando lo script esiste". Una chiave per script, valore `1C` (es. `skills/orchestrate-flow/scripts/flow-profile.py: 1C`). Elenco completo, raggruppato qui per skill:

| Skill | Script |
|---|---|
| `orchestrate-flow` | `flow-profile.py`, `phase-gate.py` |
| `lead-planning` | `validate-assignment.py` |
| `contract-first` | `contracts-check.py` |
| `wave-execution` | `task-brief.py`, `review-package.py` |
| `reviewer-routing` | `route-reviewers.py` |
| `wave-exit-gate` | `wave-gate.py` |
| `budget-control` | `budget.py` |
| `untrusted-content` | `injection-scan.py` |
| `web-research-policy` | `research-log.py` |
| `mcp-usage` | `mcp-health.py` |
| `dev-tracking` | `plan-drift.py`, `report-check.py` |
| `overengineering-guardrails` | `guardrail-check.py` |
| `induction-method` | `induction-notes-check.py` |
| `context-intake` | `intake.py` |
| `context-pack` | `repo-index.py`, `pack-build.py`, `slice.py`, `delta.py` |
| `document-ingestion` | `ingest.py`, `hash.py`, `completeness.py` |
| `document-synthesis` | `cite-check.py`, `numbers-check.py`, `contradiction-candidates.py` |
| `lessons-learned` | `lesson.py` |
| `decision-journal` | `decisions.py`, `relevance.py`, `summary-check.py`, `decision-conflicts.py` |
| `project-reporting` | `report-check.py` |
| `team-evaluation` | `metrics.py`, `attribute-escapes.py` |
| `requirements-elicitation` | `req-doc.py`, `req-id.py`, `req-diff.py` |
| `requirements-quality` | `req-lint.py`, `req-coverage.py`, `req-refs.py`, `req-dup.py` |
| `architecture-design` | `trace-matrix.py`, `arch-model-validate.py`, `adr.py`, `options-score.py` |
| `api-design` | `openapi-lint.py`, `api-breaking.py`, `api-trace.py` |
| `wave-planning` | `wave-validate.py`, `wave-graph.py`, `wave-size.py` |
| `frontend-engineering` | `bundle-size.py` |
| `playwright-testing` | `pw-run.py`, `pw-flaky.py`, `pw-lint.py`, `pw-trace-summary.py` |
| `review-protocol` | `findings.py`, `dedupe-findings.py` |
| `review-best-practices` | `practice-rule.py` |
| `practice-brief` | `practice-brief.py`, `brief-size.py` |
| `review-security-sast` | `semgrep-adapter.py`, `gitleaks-adapter.py` (nomi decisi qui secondo 00 §7.2) |

- [ ] **Step 1: Test del controllore** (`tests/test_plugin_checks.py`, file costruiti in `tmp_path` con cartelle `agents/` e `skills/`)

```python
def test_valid_agent_passes(tmp_path): ...
    # skills/team-protocol/SKILL.md valida + agents/backend-engineer.md con model sonnet,
    # skills [team-protocol], corpo con `BackendEngineer` e le 4 intestazioni → []
def test_agent_model_must_match_registry(tmp_path): ...     # model opus → un problema che nomina il modello
def test_agent_ignored_plugin_fields_rejected(tmp_path): ... # mcpServers nel frontmatter
def test_agent_unknown_skill(tmp_path): ...                  # skills: [non-esiste]
def test_agent_missing_team_protocol(tmp_path): ...
def test_agent_preloads_command(tmp_path): ...               # skill con disable-model-invocation: true
def test_agent_body_with_script_path(tmp_path): ...          # "scripts/progress.py" nel corpo
def test_agent_unknown_catalog_name(tmp_path): ...           # agents/foo-bar.md
def test_agent_tool_in_both_lists(tmp_path): ...             # Write in tools e disallowedTools
def test_unquoted_script_path():
    text = 'python ${CLAUDE_PLUGIN_ROOT}/skills/x/scripts/a.py --root "${CLAUDE_PROJECT_DIR}" go'
    assert bad_script_lines(text) == [text]
def test_script_without_root(): ...                          # forma giusta senza --root → bad_script_lines
def test_good_script_line_parsed():
    text = 'python "${CLAUDE_PLUGIN_ROOT}/skills/x/scripts/a.py" --root "${CLAUDE_PROJECT_DIR}" go'
    assert bad_script_lines(text) == [] and script_commands(text) == [("x", "a.py")]
def test_skill_script_pending_ok_missing_fails(tmp_path): ...
def test_skill_reference_missing(tmp_path): ...              # cita references/x.md inesistente
def test_skill_allowed_tools_required(tmp_path): ...
def test_skill_too_long(tmp_path): ...                       # team-protocol di 150 righe
def test_skill_dir_var_forbidden(tmp_path): ...              # ${CLAUDE_SKILL_DIR}
def test_pending_existing_script_flagged(tmp_path): ...
def test_hooks_relative_path_rejected(tmp_path): ...         # args[0] senza ${CLAUDE_PLUGIN_ROOT}/
```

- [ ] **Step 2:** `python -m pytest plugins/agentic-virtual-team/tests/test_plugin_checks.py -v` → FAIL (modulo assente).
- [ ] **Step 3:** scrivere `plugin_checks.py`, `pending-scripts.yaml` e `test_plugin_structure.py` (con le liste vuote i test sul plugin reale passano: non ci sono ancora agenti né skill in Markdown, e `test_pending` controlla già l'elenco).
- [ ] **Step 4:** `python -m pytest -q` → tutto verde.
- [ ] **Step 5: Commit** `test: structural checker for agents, skills and hooks`

---

### Task 4: Controlli di livello 1 e hook `PostToolUse`

**Files:**
- Create: `lib/avt/checks.py`, `skills/deterministic-checks/scripts/run-checks.py`, `skills/deterministic-checks/SKILL.md`, `hooks/hooks.json`
- Test: `tests/test_checks.py`, `tests/test_hook.py`
- Modify: `tests/test_contract_all_scripts.py` (aggiungere `skills/deterministic-checks/scripts/run-checks.py` con comando di sola lettura `["run", "--level", "1", "--files", "a.py"]`), `tests/test_plugin_structure.py` (`NUCLEUS_SKILLS += ["deterministic-checks"]`)

**Interfaces:**
- Consumes: `config.load_project(root)`, `paths.project_root`, `result.Result/Detail/Status/run_cli`.
- Produces (`lib/avt/checks.py`):
  - `LANGUAGES = {"python": (".py", ".pyi"), "typescript": (".ts", ".tsx", ".mts", ".cts"), "javascript": (".js", ".jsx", ".mjs", ".cjs")}`; `language_of(path: str) -> str | None` (estensione senza maiuscole).
  - `LEVEL1_TOOLS = {"ruff-format": ["ruff", "format", "--check", "--quiet", "{file}"], "ruff": ["ruff", "check", "--quiet", "{file}"], "prettier": ["prettier", "--check", "{file}"], "eslint": ["eslint", "{file}"]}`.
  - `tool_specs(project: dict, language: str) -> list[tuple[str, list[str]]]`: legge `checks.level1.<language>`; voce stringa → `LEVEL1_TOOLS` (nome sconosciuto → `AvtError("TOOL_UNKNOWN", ...)`); voce mappa `{name, command}` → così com'è (`command` lista non vuota di stringhe che contiene `{file}`, altrimenti `CONFIG_INVALID`).
  - `run_tool(name: str, command: list[str], file: Path, timeout_s: float) -> dict` → `{"tool", "status", "output"}`: primo elemento non trovato con `shutil.which` → `not_run`; uscita 0 → `pass`; diversa da 0 → `fail` con le prime 20 righe (al massimo 2000 caratteri) di stdout+stderr; oltre `timeout_s` → `error` con `output` `"TOOL_TIMEOUT"`; `OSError` → `error`.
  - `run_level1(root: Path, files: list[str], timeout_s: float = 20.0) -> tuple[Status, list[Detail], list[dict]]`: solo file esistenti dentro `root`; aggregazione `fail` > `error` > `not_run` > `pass`; nessuno strumento configurato per nessun file → `not_run` con `NO_CHECKS_CONFIGURED`. Codici: `CHECK_FAILED` (error), `TOOL_NOT_INSTALLED` (warning), `TOOL_TIMEOUT` (error), `TOOL_ERROR` (error), `FILE_SKIPPED` (info: fuori dal progetto o inesistente).
  - `hook_response(stdin_text: str, env: Mapping[str, str]) -> dict`: radice = `env["AVT_PROJECT_ROOT"]`, altrimenti `env["CLAUDE_PROJECT_DIR"]`, altrimenti `cwd` dell'input; timeout = `float(env.get("AVT_CHECK_TIMEOUT_S", 20))`. Restituisce `{}` se: input non JSON o senza `tool_input.file_path`; `tool_name` non in `{"Write", "Edit"}`; manca `<radice>/.team-memory/config/project.yaml`; file fuori dalla radice (confronto su `os.path.normcase(str(Path(p).resolve()))`); file inesistente; esito `pass` o `not_run`. Esito `fail` → `{"decision": "block", "reason": "<summary>\n- <tool>: <output>"}`; esito `error` → `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "<summary con i codici>"}}`.
- Produces (script, tool `run-checks`, versione `1.0.0`): `run --level {1,2,3,4} [--files F ...] [--from-hook]`. Senza `--from-hook` la radice si risolve per prima con `paths.project_root(args.root)` (`ROOT_MISSING` come gli altri script). Livelli 2-4 → `not_run` con `LEVEL_NOT_AVAILABLE` ("disponibile dal piano 1C"). Livello 1 senza `--files` né `--from-hook` → `ARGS_INVALID`. Con `--from-hook`: legge stdin, stampa `json.dumps(hook_response(stdin, os.environ))`, esce con 0 sempre (su eccezione inattesa stampa `{}` e una riga su stderr).
- `hooks/hooks.json`:

```json
{
  "description": "Agentic Virtual Team - controlli deterministici di livello 1 sul file appena modificato",
  "hooks": {
    "PostToolUse": [{
      "matcher": "Write|Edit",
      "hooks": [{
        "type": "command",
        "command": "python",
        "args": ["${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py", "run", "--level", "1", "--from-hook"],
        "timeout": 30
      }]
    }]
  }
}
```

- `skills/deterministic-checks/SKILL.md` (metodo; `description` da scrivere): sezioni di 05 §4.3 — i livelli 1-4 (13.2 del documento principale); solo i file cambiati; strumenti mancanti (`not_run` si dichiara nel report, mai come successo); come leggere il JSON; il livello 1 gira da solo con l'hook e un `block` dell'hook si corregge prima di proseguire; i livelli 2-4 restituiscono `LEVEL_NOT_AVAILABLE` finché il piano 1C non li realizza. Comando documentato: `run --level N --files ...`.

- [ ] **Step 1: Test che falliscono** (`tests/test_checks.py`; strumenti finti con `command` in `project.yaml`)

```python
def _project(root, level1):
    cfg = root / ".team-memory/config"; cfg.mkdir(parents=True)
    (cfg / "project.yaml").write_text(
        yaml.safe_dump({"schema_version": 1, "checks": {"level1": level1}}), encoding="utf-8")

OK = [sys.executable, "-c", "import sys; sys.exit(0)", "{file}"]
KO = [sys.executable, "-c", "import sys; print('E501 riga troppo lunga'); sys.exit(1)", "{file}"]
SLOW = [sys.executable, "-c", "import time; time.sleep(5)", "{file}"]

def test_pass_and_fail(project_root):
    _project(project_root, {"python": [{"name": "ok", "command": OK}, {"name": "ko", "command": KO}]})
    (project_root / "a.py").write_text("x = 1\n", encoding="utf-8")
    status, details, results = run_level1(project_root, [str(project_root / "a.py")])
    assert status == Status.FAIL and [d.code for d in details] == ["CHECK_FAILED"]
    assert "E501" in results[1]["output"]

def test_missing_tool_is_not_run_never_pass(project_root): ...  # ["no-such-tool-xyz", "{file}"] → NOT_RUN, TOOL_NOT_INSTALLED
def test_timeout_is_error(project_root):
    _project(project_root, {"python": [{"name": "slow", "command": SLOW}]})
    (project_root / "a.py").write_text("x = 1\n", encoding="utf-8")
    t0 = time.monotonic()
    status, details, _ = run_level1(project_root, [str(project_root / "a.py")], timeout_s=0.5)
    assert status == Status.ERROR and details[0].code == "TOOL_TIMEOUT"
    assert time.monotonic() - t0 < 4
def test_no_tools_for_language(project_root): ...               # file .md → NOT_RUN, NO_CHECKS_CONFIGURED
def test_unknown_tool_name(project_root): ...                   # "pylint-x" → AvtError TOOL_UNKNOWN
def test_known_tool_specs(): ...                                # tool_specs({"checks": {"level1": {"python": ["ruff"]}}}, "python")
                                                                # == [("ruff", ["ruff", "check", "--quiet", "{file}"])]
def test_cli_levels(project_root, run_script): ...              # --level 2 → code 3, LEVEL_NOT_AVAILABLE; --level 1 senza --files → code 2
```

`tests/test_hook.py` — esegue lo script con `subprocess.run([sys.executable, <script>, "run", "--level", "1", "--from-hook"], input=json.dumps(payload), ...)`, radice `tmp_path / "progetto con spazi"` passata con `AVT_PROJECT_ROOT`; ogni test verifica uscita 0 e stdout JSON:

```python
def test_hook_block_on_fail(...):          # Edit su a.py con strumento KO → decision "block", "E501" in reason
def test_hook_silent_on_pass(...):         # strumento OK → {}
def test_hook_silent_without_team(...):    # nessuna .team-memory → {}
def test_hook_silent_outside_project(...): # file_path fuori dalla radice → {}
def test_hook_silent_on_deleted_file(...): # → {}
def test_hook_silent_on_bad_stdin(...):    # input "non json" → {}
def test_hook_other_tool_ignored(...):     # tool_name "Read" → {}
def test_hook_error_adds_context(...):     # SLOW con AVT_CHECK_TIMEOUT_S=0.5 → "TOOL_TIMEOUT" in additionalContext
@pytest.mark.skipif(os.name != "nt", reason="percorsi Windows")
def test_hook_windows_path_case(...):      # file_path con backslash e lettera di unità minuscola → "block"
def test_hooks_json_is_valid(): ...        # check_hooks(<plugin>/hooks/hooks.json, <plugin>) == []
```

- [ ] **Step 2:** `python -m pytest plugins/agentic-virtual-team/tests/test_checks.py plugins/agentic-virtual-team/tests/test_hook.py -v` → FAIL.
- [ ] **Step 3:** implementare `checks.py`, script, `hooks.json`, skill; aggiornare `test_contract_all_scripts.py` e `NUCLEUS_SKILLS`.
- [ ] **Step 4:** `python -m pytest -q` → tutto verde.
- [ ] **Step 5: Commit** `feat(deterministic-checks): level 1 checks and PostToolUse hook`

---

### Task 5: Skill comuni

**Files:**
- Create: `skills/<skill>/SKILL.md` per `team-protocol`, `untrusted-content`, `web-research-policy`, `mcp-usage`, `coordination-board`, `dev-tracking`, `tdd-cycle`, `overengineering-guardrails`, `induction-method`; `skills/overengineering-guardrails/references/two-sum.md`
- Modify: `tests/test_plugin_structure.py` (`NUCLEUS_SKILLS` += i 9 nomi)

**Interfaces:**
- Consumes: `memory.py`, `claims.py` (piano 1A), `progress.py` (Task 2), `run-checks.py` (Task 4).
- Produces: 9 skill con questi nomi esatti, precaricate dagli agenti dei Task 7-11.

| Skill | Tipo | Fonte di frontmatter e sezioni | Comandi documentati |
|---|---|---|---|
| `team-protocol` | protocollo, < 150 righe | 02 §3.1 (description alla lettera) | i sottocomandi di `memory.py` della tabella 02 §3.1 con gli argomenti dello script reale (`read-slice --agent A [--task T]`, `lessons --agent A [--tech T]`, `board-read --agent A [--since D]`, `decision-add --type decision\|ruling --file F`, `propose --area A --file F`, `validate F`, `status-report --file F`, `next-id P`); il contratto di stato di 00 §6.1 con l'esempio JSON |
| `untrusted-content` | protocollo | 02 §3.2 | `injection-scan.py scan <file o cartella>` |
| `web-research-policy` | metodo | 02 §3.3 | `research-log.py open`, `close` |
| `mcp-usage` | metodo | 02 §3.4 e regole 1-6 della 13.5 | `mcp-health.py check --servers s1,s2` |
| `coordination-board` | protocollo | 05 §4.2 | `claims.py claim/release/who-owns/sync-check` con gli argomenti reali (`--agent` obbligatorio in `claim` e `release`) |
| `dev-tracking` | protocollo | 05 §4.1 (description alla lettera), workflow comune 05 §2, brief delle buone pratiche 05 §6.3 | `progress.py start/step-done/finish/now` con `--base`, `--commits`, `--tests` (D8); `plan-drift.py --task T --base SHA --head SHA`; `report-check.py <report.md>`; sezioni del report di 00 §5.4 più la riga "Brief delle buone pratiche letto: <file>" |
| `tdd-cycle` | metodo | 05 §4.4 | `run-checks.py run --level 2 --files ...` (dichiara che oggi restituisce `not_run`) |
| `overengineering-guardrails` | metodo | 05 §4.5; le 4 regole della spec v4.1.0 §3.2; `references/two-sum.md` riassume il caso di studio §3.3 (le tre versioni e perché vince la terza) senza ricopiarne il codice per intero | `guardrail-check.py check --diff F [--expected-n N]` |
| `induction-method` | protocollo | 05 §6.2 e 17.18 del documento principale | `induction-notes-check.py`, `guardrail-check.py` |

Senza `description` nella spec: `mcp-usage`, `coordination-board`, `tdd-cycle`, `overengineering-guardrails`, `induction-method`. Si scrivono sul modello delle altre: cosa fa, per quali agenti, quando caricarla, con `Agentic Virtual Team`.

- [ ] **Step 1:** aggiungere i 9 nomi a `NUCLEUS_SKILLS`; `python -m pytest plugins/agentic-virtual-team/tests/test_plugin_structure.py -v` → FAIL (`test_skills_match_expected`).
- [ ] **Step 2:** scrivere le 9 skill e il riferimento.
- [ ] **Step 3:** stesso comando → PASS (forma dei comandi, script esistenti o in elenco, `team-protocol` < 150 righe, riferimenti esistenti).
- [ ] **Step 4: Commit** `feat(skills): common protocol and development skills`

---

### Task 6: Skill del gruppo Manager

**Files:**
- Create: `skills/<skill>/SKILL.md` per `orchestrate-flow`, `team-scheduler`, `rulings`, `lead-planning`, `user-checkpoint`, `requirements-gate`, `contract-first`, `wave-execution`, `reviewer-routing`, `wave-exit-gate`, `budget-control`; `skills/orchestrate-flow/references/flows/{new-project,feature,fix,review,ingest-docs}.md`
- Modify: `tests/test_plugin_structure.py` (`NUCLEUS_SKILLS` += gli 11 nomi)

**Interfaces:**
- Consumes: `scheduler.py` (Task 1), `model-select.py`, `approval.py`, `ledger.py`, `progress.py`, `claims.py`, `memory.py`; script 1C dell'elenco.
- Produces: 11 skill. Fonte comune: 01 §3.1-3.13 (frontmatter e sezioni; per le skill senza frontmatter nella spec, `description` da scrivere) e 01 §4 (regole operative).

Contenuti che la spec non fissa e che questo piano decide:
- `orchestrate-flow`: il ciclo di una fase usa i comandi di D3 e lo strumento `Agent` con `subagent_type: "agentic-virtual-team:<nome-agente>"`, `model: <alias restituito da start>` e un prompt con obiettivo di fase (o brief del task) e percorso della fetta di contesto; sezione **Agenti non installati** (D7: dichiararlo all'utente, saltare il passo, registrarlo con `memory.py decision-add --type ruling`); sezione **Ripresa** con `scheduler.py status`, `ledger.py resume --wave W`, `approval.py pending` e il fermo del flusso (`stato/supervisione/halt.json` si mostra all'utente; nel nucleo nessun agente lo imposta); un progetto senza `.team-memory/config/project.yaml` si inizializza con `flow-profile.py init` (G1). Ogni file di `references/flows/` riscrive in una pagina il flusso corrispondente della sezione 7 (7.1, 7.2, 7.3, 7.6, 7.11): fasi, agenti, punti [A]/[N], criteri di chiusura; gli agenti fuori dal nucleo sono marcati "(non nel nucleo)".
- `team-scheduler`: sezioni di 01 §3.2 con la sequenza di D3; `cancel` (D9) per le voci in coda diventate inutili; errore di un agente (`done --status error`, un solo nuovo tentativo, poi `BLOCKED`, 01 §2.1); escalation di 01 §4.2-4.3 con `model-select.py select --agent A --task T --task-type K [--fix-round N --previous-model M] [--hint +1 --hint-reason S]` seguito da `scheduler.py start --agent A --task T --model M --selection MSEL-n`; lettura di `status` e del codice `FLOW_HALTED`.
- `wave-execution`: sezioni di 01 §3.8; la sezione **Registro** riporta i formati di D8 e degli altri eventi di 00 §5.3 scritti con `ledger.py append --task T --event E --field ...`: `review` → `spec=ok|ko`, `quality=ok|changes`, elenco `FND-...`; `fix-round` → `<n>/<max>`, `addressed=<n>`, `open=<n>`; `complete` → `review-clean` oppure `parked=<FND,...>`; gli ID non-wave (`W03-review`, `W03-post-code`) servono ai lavori di livello wave.
- `user-checkpoint`: sezioni di 01 §3.5; il file messaggio di `approval.py create` ha frontmatter `question` e, per le approvazioni, `options` (`{id, label, consequences}`, almeno 2) e `recommendation` (comportamento reale di `approvals.create`).
- `requirements-gate`: usa `req-doc.py validate` della skill `requirements-elicitation` (come in 17.8 e 03 §4.1) e `req-lint.py`, `req-coverage.py` della skill `requirements-quality`.
- `rulings`, `lead-planning`, `contract-first`, `reviewer-routing`, `wave-exit-gate`, `budget-control`: sezioni e script alla lettera da 01 §3.3, 3.4, 3.7, 3.9, 3.10, 3.13; `lead-planning` contiene l'esempio di piano di assegnazione di 00 §6.2.

- [ ] **Step 1:** aggiungere gli 11 nomi a `NUCLEUS_SKILLS`; `python -m pytest plugins/agentic-virtual-team/tests/test_plugin_structure.py -v` → FAIL.
- [ ] **Step 2:** scrivere skill e riferimenti.
- [ ] **Step 3:** stesso comando → PASS.
- [ ] **Step 4: Commit** `feat(skills): manager group skills`

---

### Task 7: Agenti del gruppo Manager

**Files:**
- Create: `agents/engineering-manager.md`, `agents/product-lead.md`, `agents/architecture-lead.md`, `agents/development-lead.md`, `agents/quality-lead.md`, `agents/model-budget-meta.md`
- Modify: `tests/test_plugin_structure.py` (`NUCLEUS_AGENTS` += i 6 nomi)

**Interfaces:**
- Consumes: skill dei Task 5-6.
- Produces: 6 agenti, richiamabili come `agentic-virtual-team:<nome>`.

Frontmatter alla lettera da 01 §2.1-2.5 e §2.8, con una modifica: in fondo alla `description` di `engineering-manager` si aggiunge `Main session only (claude --agent agentic-virtual-team:engineering-manager); never delegate to it as a subagent.` (D1). Il corpo segue il modello degli agenti con i contenuti della scheda; per i responsabili include la regola di 01 §1.2 ("produci il piano di assegnazione e termina"); per l'`EngineeringManager` rimanda a `orchestrate-flow` e `team-scheduler` per i comandi e riporta le regole di 01 §4.1, 4.2 e 4.4.

- [ ] **Step 1:** aggiungere i 6 nomi a `NUCLEUS_AGENTS`; `python -m pytest plugins/agentic-virtual-team/tests/test_plugin_structure.py -v` → FAIL.
- [ ] **Step 2:** scrivere i 6 agenti.
- [ ] **Step 3:** stesso comando → PASS (modello uguale al registro, skill precaricate esistenti, intestazioni, nessuno script nel corpo).
- [ ] **Step 4: Commit** `feat(agents): manager group`

---

### Task 8: Gruppo Contesto e conoscenza

**Files:**
- Create: skill `context-intake`, `context-pack`, `document-ingestion`, `document-synthesis`, `lessons-learned`, `decision-journal`, `project-reporting`, `team-evaluation`; riferimenti `skills/context-intake/references/checklist-{web,mobile,integrazione,dati}.md`, `skills/document-synthesis/references/packs/{architetto,requisiti,generico}.md`; agenti `context-knowledge`, `document-ingestion`, `document-synthesis`, `lessons-learned`, `decision-scribe`, `project-reporter`, `team-evaluator`
- Modify: `tests/test_plugin_structure.py` (`NUCLEUS_SKILLS` += 8, `NUCLEUS_AGENTS` += 7)

**Interfaces:**
- Consumes: `untrusted-content`, `web-research-policy`, `mcp-usage` (Task 5), `user-checkpoint` (Task 6).
- Produces: 8 skill e 7 agenti.

Fonti: skill da 02 §4.1-4.4 e 4.7-4.10 (`team-evaluation` senza `calibration`, G5), con le righe della tabella 17.7 per scrivere le `description`; agenti con frontmatter alla lettera da 02 §2.1-2.3 e 2.6-2.9. Le liste di controllo sono elenchi puntati delle voci da chiedere (documenti, repository, sistemi, accessi in sola lettura, vincoli, persone e ruoli, glossario, più le voci tipiche del tipo di progetto); i modelli di pacchetto riportano le sezioni del pacchetto (00 §3.7) con il taglio per il destinatario. `context-intake` dice che le risposte si salvano con `intake.py record` (1C).

- [ ] **Step 1:** estendere le liste; test strutturale → FAIL.
- [ ] **Step 2:** scrivere skill, riferimenti e agenti.
- [ ] **Step 3:** test strutturale → PASS.
- [ ] **Step 4: Commit** `feat(context): context and knowledge group skills and agents`

---

### Task 9: Gruppi Prodotto e Architettura

**Files:**
- Create: skill `requirements-elicitation`, `requirements-quality`, `architecture-design`, `api-design`, `devils-advocate`; riferimenti `skills/requirements-elicitation/references/{template-requisiti,domande-per-tema,esempi-nfr}.md`, `skills/architecture-design/references/{adr-template,scheda-alternativa,scenari-qualita-esempi,stili-architetturali}.md`; agenti `requirements-elicitation`, `requirements-quality`, `architecture-modeling`, `api-design`, `devils-advocate`
- Modify: `tests/test_plugin_structure.py` (`NUCLEUS_SKILLS` += 5, `NUCLEUS_AGENTS` += 5)

**Interfaces:**
- Consumes: `overengineering-guardrails` (Task 5).
- Produces: 5 skill e 5 agenti.

Fonti: skill da 03 §4.1-4.2 e 04 §3.1, 3.3, 3.6 (frontmatter alla lettera dove c'è; `description` da scrivere per `api-design` e `devils-advocate`); agenti con frontmatter alla lettera da 03 §2.1-2.2 e 04 §2.1, 2.3, 2.6. `template-requisiti.md` segue 00 §4.1-4.3; `adr-template.md` segue 00 §3.12; `api-design` riporta la tabella delle convenzioni di 04 §2.3. `devils-advocate` non ha `Bash` (04 §2.6): la sua skill non contiene comandi (quindi niente `allowed-tools`) e il corpo dell'agente dice che la fetta di contesto gli arriva nel prompt e che il contratto di stato si restituisce senza validarlo con `memory.py`.

- [ ] **Step 1:** estendere le liste; test strutturale → FAIL.
- [ ] **Step 2:** scrivere skill, riferimenti e agenti.
- [ ] **Step 3:** test strutturale → PASS.
- [ ] **Step 4: Commit** `feat(product,architecture): requirements and architecture skills and agents`

---

### Task 10: Gruppo Sviluppo

**Files:**
- Create: skill `wave-planning`, `backend-engineering`, `frontend-engineering`; riferimenti `skills/wave-planning/references/{wave-template,index-template}.md`, `skills/backend-engineering/references/{python,node}.md`, `skills/frontend-engineering/references/react.md`; agenti `wave-planner`, `backend-engineer`, `frontend-engineer`
- Modify: `tests/test_plugin_structure.py` (`NUCLEUS_SKILLS` += 3, `NUCLEUS_AGENTS` += 3)

**Interfaces:**
- Consumes: `team-protocol`, `dev-tracking`, `coordination-board`, `induction-method`, `overengineering-guardrails`, `tdd-cycle`, `deterministic-checks` (Task 4-5).
- Produces: 3 skill e 3 agenti.

Fonti: `wave-planning` da 05 §5.1 e dalle 9 fasi di 05 §3.1, con `wave-template.md` e `index-template.md` presi da 00 §5.2 e §5.1; `backend-engineering` e `frontend-engineering` da 05 §5.2 (gli stack senza file di riferimento si nominano senza percorso, con l'istruzione "riferimento non ancora disponibile: segnalalo nel report"). Agenti:
- `wave-planner`: frontmatter alla lettera da 05 §3.1.
- `backend-engineer`: frontmatter di 05 §3.2 con `induction-method` aggiunto in fondo a `skills` (05 §6.2).
- `frontend-engineer`: come `backend-engineer`, con `skills` `[team-protocol, dev-tracking, coordination-board, frontend-engineering, induction-method]` e `description` `Implements Agentic Virtual Team frontend tasks from a wave brief - web interfaces and components within the design system, accessible by default - test first, with file claims, progress tracking and a task report. Never starts other agents.`
- Il corpo degli sviluppatori segue il workflow comune di 05 §2 (7 passi) e i limiti specifici della tabella 05 §3.2.

- [ ] **Step 1:** estendere le liste; test strutturale → FAIL.
- [ ] **Step 2:** scrivere skill, riferimenti e agenti.
- [ ] **Step 3:** test strutturale → PASS.
- [ ] **Step 4: Commit** `feat(development): wave planning and developer skills and agents`

---

### Task 11: Gruppo Qualità e revisori del nucleo

**Files:**
- Create: skill `playwright-testing`, `review-protocol`, `review-best-practices`, `practice-brief`, `regression-testing`, `review-security-sast`, `patch-synthesis`; agenti `playwright-test`, `best-practice-idiomatic`, `testing-regression`, `security-sast`, `refactoring-synthesizer`
- Modify: `tests/test_plugin_structure.py` (`NUCLEUS_SKILLS` += 7, `NUCLEUS_AGENTS` += 5)

**Interfaces:**
- Consumes: skill dei Task 4-5; `dedupe-findings.py` (skill `review-protocol`) e `plan-drift.py` (skill `dev-tracking`), entrambi 1C, per `patch-synthesis`.
- Produces: 7 skill e 5 agenti (D4).

Fonti: `playwright-testing` da 06 §4.2; `review-protocol` da 06 §3.1 e §3.3; `practice-brief` da 06 §5 e 17.18; le checklist di `review-best-practices`, `regression-testing`, `review-security-sast`, `patch-synthesis` sono le competenze degli agenti n. 4, 8, 3, 14 della spec v4.1.0 §4, con gli adattatori della tabella 06 §3.2 (`regression-testing` usa `run-checks.py` livelli 2-3). `review-best-practices` documenta anche il rapporto di conformità di fine wave (13.7) e rimanda a `practice-brief` per il brief di inizio wave. Frontmatter degli agenti:

| Agente | `tools` | `disallowedTools` | `model` | `skills` |
|---|---|---|---|---|
| `playwright-test` | alla lettera da 06 §2.2 | | | |
| `security-sast` | alla lettera da 06 §3.1 | | | |
| `best-practice-idiomatic` | `Read, Grep, Glob, Bash` | `Agent, Edit, Write` | `haiku` | `team-protocol, review-protocol, review-best-practices, practice-brief` |
| `testing-regression` | `Read, Grep, Glob, Bash` | `Agent, Edit, Write` | `sonnet` | `team-protocol, review-protocol, regression-testing` |
| `refactoring-synthesizer` | `Read, Grep, Glob, Bash, Write, Edit` | `Agent` | `opus` | `team-protocol, review-protocol, patch-synthesis, dev-tracking, coordination-board` |

Descriptions:
- `best-practice-idiomatic`: `Best-practice reviewer of the Agentic Virtual Team review pool - checks code against language idioms and the team's best-practice catalog, running linters and catalog rules first, prepares the per-language practice brief at the start of each wave and reports evidence-backed findings. Never edits code.`
- `testing-regression`: `Testing and regression reviewer of the Agentic Virtual Team review pool - checks that changed behaviour is covered by meaningful tests, runs the suite and coverage, compares before and after, and reports evidence-backed findings. Never edits code.`
- `refactoring-synthesizer`: `Merges the approved Agentic Virtual Team review findings into one minimal patch with priority security > correctness > performance > style, then compiles, formats and runs the tests on the merged result. The only reviewer that edits code.`

- [ ] **Step 1:** estendere le liste; test strutturale → FAIL.
- [ ] **Step 2:** scrivere skill e agenti.
- [ ] **Step 3:** test strutturale → PASS.
- [ ] **Step 4: Commit** `feat(quality): playwright and core review pool skills and agents`

---

### Task 12: Comandi `/agentic-virtual-team:*`

**Files:**
- Create: `skills/{new-project,feature,fix,review,ingest-docs,status,resume,port,release,mail,studio,business,browser,calibrate,local-mode}/SKILL.md`
- Modify: `tests/test_plugin_structure.py` (`COMMANDS` = i 15 nomi e i test qui sotto)

**Interfaces:**
- Consumes: `orchestrate-flow`, `team-scheduler`, `team-protocol` (Task 5-6); `scheduler.py`, `progress.py`, `approval.py`.
- Produces: 15 comandi (D7).

Comandi completi — frontmatter `name`, `description` (con `Agentic Virtual Team`), `argument-hint`, `allowed-tools` se contengono comandi di script. Corpo dei comandi di flusso:
1. Carica con lo strumento `Skill` `agentic-virtual-team:team-protocol`, `agentic-virtual-team:orchestrate-flow` e `agentic-virtual-team:team-scheduler`; da quel momento lavori come `EngineeringManager`.
2. Esegui il flusso `<flusso>` come dice `orchestrate-flow`, con la richiesta dell'utente `$ARGUMENTS`.
3. Note del comando (tabella qui sotto).

| Comando | Flusso | `argument-hint` | Note nel corpo |
|---|---|---|---|
| `new-project` | `new-project` (7.1) | `[descrizione del progetto]` | parte sempre dalla Fase 0; progetto senza configurazione → `flow-profile.py init` (G1) |
| `feature` | `feature` (7.2) | `<funzionalità da aggiungere>` | `AcceptanceTraceability` non è nel nucleo (D7) |
| `fix` | `fix` (7.3) | `<descrizione del bug>` | `DebuggingRCA` non è nel nucleo (D7) |
| `review` | `review` (7.6) | `[percorso, ramo o PR]` | anche in CI (5.3: approvazioni sulla PR); partono i revisori del nucleo, gli altri vengono dichiarati non installati |
| `ingest-docs` | `ingest-docs` (7.11) | `<file o cartelle>` | |
| `status` | — | — | non carica `orchestrate-flow`: esegue `scheduler.py status`, `progress.py now`, `approval.py pending` e mostra fase, wave, coda, lavori fermi, approvazioni in attesa e il link a `docs/riepilogo-progetto.md` |
| `resume` | — | — | carica le tre skill e segue la sezione **Ripresa** di `orchestrate-flow` |

Comandi segnaposto — frontmatter `name`, `description` (con `Agentic Virtual Team`), `disable-model-invocation: true`; corpo alla lettera salvo `<nome>` e `<fase>`:

```markdown
# <nome>

Questo comando del Agentic Virtual Team non è ancora disponibile: arriva con <fase>.
Dillo all'utente con questa frase e non avviare agenti né script.
```

`<fase>`: `port` → "la fase 3 (porting)"; `release` → "la fase 2 (rilascio e operazioni)"; `mail`, `studio`, `business`, `browser` → "la fase 4 (agenti su richiesta)"; `calibrate` → "la fase 2 (auto-ricalibrazione)"; `local-mode` → "il piano 1E (profilo Ollama)".

Test da aggiungere:

```python
FULL = ["new-project", "feature", "fix", "review", "ingest-docs", "status", "resume"]
STUBS = ["port", "release", "mail", "studio", "business", "browser", "calibrate", "local-mode"]
COMMANDS = FULL + STUBS

@pytest.mark.parametrize("name", STUBS)
def test_stub_commands(name):
    meta, body = parse_frontmatter(PLUGIN / "skills" / name / "SKILL.md")
    assert meta.get("disable-model-invocation") is True and "non è ancora disponibile" in body

@pytest.mark.parametrize("name", [n for n in FULL if n != "status"])
def test_flow_commands_load_manager_skills(name):
    _, body = parse_frontmatter(PLUGIN / "skills" / name / "SKILL.md")
    for s in ("team-protocol", "orchestrate-flow", "team-scheduler"):
        assert f"agentic-virtual-team:{s}" in body
```

- [ ] **Step 1:** liste e test qui sopra; test strutturale → FAIL.
- [ ] **Step 2:** scrivere i 15 comandi.
- [ ] **Step 3:** test strutturale → PASS.
- [ ] **Step 4: Commit** `feat(commands): agentic-virtual-team user commands`

---

### Task 13: Verifica complessiva, validazione del plugin e documentazione

**Files:**
- Modify: `README.md` del plugin; `.claude-plugin/marketplace.json` della radice solo se `claude plugin validate` lo chiede (rilievo rimandato del Task 0 del piano 1A)

**Interfaces:**
- Consumes: tutto il piano.

- [ ] **Step 1:** `python -m pytest -q` dalla radice → tutto verde; annotare il numero di test.
- [ ] **Step 2:** `claude plugin validate plugins/agentic-virtual-team` e `claude plugin validate .` → correggere ogni errore e avviso; un avviso che il validatore non permette di togliere si annota nel report con il testo esatto.
- [ ] **Step 3: Prova manuale** (non bloccante; esito nel report): in una cartella di prova con `.team-memory/config/project.yaml` minimo (`schema_version: 1`, `checks.level1.python: [ruff]`), avviare `claude --plugin-dir "<percorso assoluto>/plugins/agentic-virtual-team" --debug` e verificare: (a) `/agentic-virtual-team:status` risponde senza errori di script; (b) un `Write` di un file Python con un errore di ruff produce il blocco dell'hook (se `ruff` manca: nessun messaggio); (c) nel log di debug nessun avviso di skill mancante per le skill precaricate dagli agenti (se c'è, annotare che i nomi in `skills` vogliono il prefisso `agentic-virtual-team:`, come rilievo, senza correggere qui); (d) un comando di script dentro una skill non chiede il permesso (se lo chiede, annotare il comando esatto per 1E).
- [ ] **Step 4:** aggiornare `README.md` con le sezioni **Agenti, skill e comandi** (i 26 agenti per gruppo, le skill, i 15 comandi con i segnaposto indicati), **Hook di livello 1** (cosa fa, quando tace, configurazione di D6, variabile `AVT_CHECK_TIMEOUT_S`), **Scheduler** (sequenza di D3, `cancel`), **Registro** (formato di D8), **Script previsti** (rimando a `tests/pending-scripts.yaml` per il piano 1C).
- [ ] **Step 5:** `python -m pytest -q` → verde.
- [ ] **Step 6: Commit** `docs: plugin README for agents, skills, commands and hook`
