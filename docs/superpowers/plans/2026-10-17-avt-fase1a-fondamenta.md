# Agentic Virtual Team — Piano 1A: Fondamenta deterministiche — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Creare la struttura del plugin `agentic-virtual-team` e la libreria Python comune (`avt`) con gli script deterministici di base: contratto di uscita, memoria e voci, ID, prenotazioni dei file, registri delle wave, scelta del modello, scheduler e approvazioni.

**Architecture:** Una libreria interna `plugins/agentic-virtual-team/lib/avt/` contiene tutta la logica, testata con pytest. Gli script delle skill (`skills/<skill>/scripts/*.py`) sono sottili interfacce a riga di comando che importano `avt` e stampano un unico JSON secondo il contratto della sezione 7 del file 00. Lo stato vive in file sotto `.team-memory/` del progetto e in `~/.claude/team-memory/` per la memoria generale.

**Tech Stack:** Python ≥ 3.10 (sviluppo su 3.12), libreria standard + PyYAML 6, pytest 8 per i test, git.

**Spec:** `docs/specs/2026-10-17-software-engineering-team-design.md` e `docs/specs/agentic-virtual-team/00-formati-e-configurazione.md` (formati, contratto degli script, configurazioni, sezione 15 per i modelli), `01-manager.md` (scheduler, approvazioni), `02-contesto-conoscenza.md` (`memory.py`), `05-sviluppo.md` (`claims.py`, `progress.py`). In caso di conflitto vince la spec.

**Piani successivi della fase 1** (fuori da questo piano): 1B agenti, skill e comandi del nucleo; 1C script dei gruppi del nucleo; 1D spec v5.0.0; 1E progetto pilota e profilo Ollama.

## Global Constraints

- Plugin: nome `agentic-virtual-team`, cartella `plugins/agentic-virtual-team/`, manifest in `.claude-plugin/plugin.json`.
- Python ≥ 3.10; dipendenze di esecuzione solo libreria standard + `PyYAML>=6.0` (dichiarata in `plugins/agentic-virtual-team/requirements.txt`); pytest solo per i test.
- File UTF-8 senza BOM, fine riga `\n`; YAML scritto con `allow_unicode=True`, `sort_keys=False`.
- Ogni script stampa su stdout **un solo** JSON `{"tool","version","status","summary","details","duration_ms", ...extra}`; stderr solo per diagnostica.
- `status` ∈ `pass` | `fail` | `error` | `not_run` con codici di uscita 0 | 1 | 2 | 3. `not_run` ed `error` non valgono mai come `pass`.
- `details[]` = `{"code","severity","message","where"}`; `code` in MAIUSCOLO con `_`; `severity` ∈ `error` | `warning` | `info`.
- Radice del progetto da `--root` o dalla variabile `AVT_PROJECT_ROOT`; memoria generale in `AVT_GENERAL_MEMORY` se impostata, altrimenti `~/.claude/team-memory`.
- Orario corrente sempre da `avt.clock.now()`, che legge `AVT_NOW` (ISO 8601) se impostata: serve ai test.
- Date e orari ISO 8601 **con fuso** (`2026-10-17T19:42:05+02:00`); date senza fuso rifiutate con `SCHEMA_INVALID`.
- ID a 4 cifre (`DEC-0042`); numerazione per prefisso, mai riusata; oltre 9999 il numero cresce di cifre.
- Modelli sempre come alias `haiku` | `sonnet` | `opus`.
- Script senza rete, senza input interattivo; scrivono solo nei comandi espliciti di scrittura.
- Messaggi `message` e `summary` in italiano; chiavi JSON/YAML in inglese.

## Review Focus

1. **Agenti in parallelo** che chiedono lo stesso ID o prenotano lo stesso file nello stesso istante: mai due ID uguali, mai due titolari dello stesso file (test con più processi in Task 3 e Task 8).
2. **Percorsi Windows**: lo stesso file scritto come `src\Ordini\a.py` e `src/ordini/a.py` deve risultare la stessa prenotazione su Windows (normalizzazione in Task 8).
3. **Testo italiano con accenti ed emoji** nelle voci di memoria: deve sopravvivere intatto a scrittura e rilettura (Task 5).
4. **File di configurazione mancanti o malformati**: errore `CONFIG_INVALID`/`CONFIG_MISSING` con codice 2, mai un traceback non gestito (Task 6).
5. **Lock rimasto dopo un crash**: un lock più vecchio di 60 secondi viene rubato con un avviso, invece di bloccare per sempre (Task 3).

---

## Struttura dei file

```
.gitignore
.claude-plugin/marketplace.json                 # marketplace locale per installare il plugin
pytest.ini
plugins/agentic-virtual-team/
├── .claude-plugin/plugin.json
├── requirements.txt
├── lib/avt/
│   ├── __init__.py
│   ├── result.py        # contratto di uscita, run_cli
│   ├── clock.py         # now(), parse_iso()
│   ├── errors.py        # AvtError
│   ├── paths.py         # radice, aree della memoria
│   ├── locking.py       # lock su file, creazione esclusiva
│   ├── ids.py           # next_id
│   ├── entries.py       # lettura/scrittura/validazione delle voci
│   ├── agents.py        # registro degli agenti e insiemi
│   ├── defaults.py      # parametri e modelli di default
│   ├── config.py        # caricamento delle configurazioni
│   ├── claims.py        # prenotazioni dei file
│   ├── ledger.py        # registro delle wave e "in lavorazione"
│   ├── models.py        # scelta del modello
│   ├── scheduler.py     # coda
│   └── approvals.py     # approvazioni
├── skills/
│   ├── team-protocol/scripts/memory.py
│   ├── coordination-board/scripts/claims.py
│   ├── dev-tracking/scripts/progress.py
│   ├── wave-execution/scripts/ledger.py
│   ├── team-scheduler/scripts/scheduler.py
│   ├── team-scheduler/scripts/model-select.py
│   └── user-checkpoint/scripts/approval.py
└── tests/
    ├── conftest.py
    └── test_*.py
```

Ogni script inizia con:

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
```

(`parents[3]` è la radice del plugin: `scripts` → skill → `skills` → plugin.)

---

### Task 0: Repository, plugin e infrastruttura dei test

**Files:**
- Create: `.gitignore`, `pytest.ini`, `.claude-plugin/marketplace.json`, `plugins/agentic-virtual-team/.claude-plugin/plugin.json`, `plugins/agentic-virtual-team/requirements.txt`, `plugins/agentic-virtual-team/lib/avt/__init__.py`, `plugins/agentic-virtual-team/tests/conftest.py`, `plugins/agentic-virtual-team/tests/test_smoke.py`

**Interfaces:**
- Produces: fixture pytest `project_root(tmp_path, monkeypatch) -> Path` (crea una cartella progetto vuota, imposta `AVT_PROJECT_ROOT` e `AVT_GENERAL_MEMORY` sotto `tmp_path`, `AVT_NOW=2026-10-17T10:00:00+02:00`); fixture `run_script(script_rel: str, *args: str) -> tuple[int, dict]` (esegue `python <plugin>/<script_rel> *args` con `subprocess`, restituisce codice di uscita e JSON letto da stdout).

- [ ] **Step 1: Inizializzare git** nella radice del progetto (`git init`) se non esiste già; `.gitignore` con `__pycache__/`, `.pytest_cache/`, `*.pyc`, `.superpowers/`.
- [ ] **Step 2: Scrivere i manifest**
  - `plugins/agentic-virtual-team/.claude-plugin/plugin.json`: `{"name": "agentic-virtual-team", "version": "0.1.0", "description": "Agentic Virtual Team - multi-agent software engineering team (core)", "license": "MIT"}`
  - `.claude-plugin/marketplace.json`: marketplace locale con nome `agentic-virtual-team-local` e un plugin `agentic-virtual-team` con `source: "./plugins/agentic-virtual-team"`. Il formato esatto va verificato sulla documentazione dei marketplace dei plugin di Claude Code prima di scriverlo.
  - `requirements.txt`: `PyYAML>=6.0`.
  - `pytest.ini`: `testpaths = plugins/agentic-virtual-team/tests`, `pythonpath = plugins/agentic-virtual-team/lib`.
- [ ] **Step 3: Scrivere il test di fumo**

```python
def test_avt_importable():
    import avt
    assert avt.__version__ == "0.1.0"

def test_project_root_fixture(project_root):
    import os
    assert os.environ["AVT_PROJECT_ROOT"] == str(project_root)
```

- [ ] **Step 4:** `python -m pytest plugins/agentic-virtual-team/tests/test_smoke.py -v` → FAIL (`avt` non esiste / fixture mancante).
- [ ] **Step 5:** Creare `lib/avt/__init__.py` con `__version__ = "0.1.0"` e `conftest.py` con le due fixture.
- [ ] **Step 6:** Ripetere il comando → PASS.
- [ ] **Step 7: Commit** `chore: scaffold agentic-virtual-team plugin and test harness`

---

### Task 1: Contratto di uscita, errori e orologio

**Files:**
- Create: `lib/avt/result.py`, `lib/avt/errors.py`, `lib/avt/clock.py`
- Test: `tests/test_result.py`, `tests/test_clock.py`

**Interfaces:**
- Produces:
  - `class AvtError(Exception)`: `__init__(self, code: str, message: str, status: str = "error")`; attributi `code`, `message`, `status`.
  - `class Status(str, Enum)`: `PASS="pass"`, `FAIL="fail"`, `ERROR="error"`, `NOT_RUN="not_run"`; `EXIT_CODES = {Status.PASS: 0, Status.FAIL: 1, Status.ERROR: 2, Status.NOT_RUN: 3}`.
  - `@dataclass Detail(code: str, severity: str, message: str, where: str | None = None)`.
  - `@dataclass Result(tool: str, version: str, status: Status, summary: str, details: list[Detail] = [], duration_ms: int = 0, extra: dict = {})` con `to_dict() -> dict` (le chiavi di `extra` vanno al primo livello).
  - `run_cli(tool: str, version: str, parser: argparse.ArgumentParser, handler: Callable[[argparse.Namespace], Result], argv: list[str] | None = None) -> int`: esegue il parser e il gestore, misura la durata, stampa il JSON, restituisce il codice di uscita. `AvtError` → `Result` con lo `status` dell'errore e un `Detail` con il suo codice; qualsiasi altra eccezione → `error` con codice `INTERNAL_ERROR`; errori di argomenti di argparse → `error` con codice `ARGS_INVALID` (mai l'uscita 2 di argparse con testo su stdout).
  - `clock.now() -> datetime` (consapevole del fuso; da `AVT_NOW` se impostata, altrimenti ora locale con fuso); `clock.parse_iso(s: str) -> datetime` (rifiuta orari senza fuso con `AvtError("SCHEMA_INVALID", ...)`); `clock.iso(dt) -> str` (secondi interi, con fuso).

- [ ] **Step 1: Scrivere i test che falliscono**

```python
def test_result_json_shape(capsys):
    from avt.result import run_cli, Result, Status, Detail
    import argparse
    p = argparse.ArgumentParser()
    code = run_cli("demo", "1.0.0", p,
                   lambda a: Result("demo", "1.0.0", Status.FAIL, "1 problema",
                                    [Detail("X_BAD", "error", "male", "a.py")], extra={"items": [1]}),
                   argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 1
    assert out["status"] == "fail" and out["details"][0]["code"] == "X_BAD"
    assert out["items"] == [1] and isinstance(out["duration_ms"], int)

def test_avt_error_maps_to_status(capsys): ...   # handler solleva AvtError("STATE_LOCKED", "...") → code 2, details[0].code == "STATE_LOCKED"
def test_unexpected_exception_is_internal_error(capsys): ...  # ValueError → code 2, "INTERNAL_ERROR"
def test_bad_arguments_are_args_invalid(capsys): ...  # parser con argomento obbligatorio, argv=[] → code 2, "ARGS_INVALID", stdout è JSON valido
def test_not_run_exit_code(capsys): ...  # Status.NOT_RUN → 3

def test_now_reads_env(monkeypatch):
    monkeypatch.setenv("AVT_NOW", "2026-10-17T10:00:00+02:00")
    from avt.clock import now, iso
    assert iso(now()) == "2026-10-17T10:00:00+02:00"

def test_parse_iso_rejects_naive():
    from avt.clock import parse_iso
    from avt.errors import AvtError
    with pytest.raises(AvtError) as e:
        parse_iso("2026-10-17T10:00:00")
    assert e.value.code == "SCHEMA_INVALID"
```

- [ ] **Step 2:** `python -m pytest plugins/agentic-virtual-team/tests/test_result.py plugins/agentic-virtual-team/tests/test_clock.py -v` → FAIL.
- [ ] **Step 3:** Implementare `errors.py`, `result.py`, `clock.py` con le firme sopra. Per `ARGS_INVALID`: sottoclasse di `ArgumentParser` o `exit_on_error=False` + gestione di `SystemExit` da parte di `run_cli`.
- [ ] **Step 4:** Ripetere → PASS.
- [ ] **Step 5: Commit** `feat(avt): script output contract, errors and clock`

---

### Task 2: Percorsi e aree della memoria

**Files:**
- Create: `lib/avt/paths.py`
- Test: `tests/test_paths.py`

**Interfaces:**
- Consumes: `AvtError` (Task 1).
- Produces:
  - `project_root(arg: str | None = None) -> Path`: `arg` se dato, altrimenti `AVT_PROJECT_ROOT`; se nessuno dei due → `AvtError("ROOT_MISSING", ...)`; se la cartella non esiste → `AvtError("ROOT_MISSING", ...)`.
  - `team_memory(root: Path) -> Path` = `root / ".team-memory"`.
  - `general_memory() -> Path` = `AVT_GENERAL_MEMORY` o `Path.home() / ".claude" / "team-memory"`.
  - `AREAS: dict[str, str]` con le aree di progetto della sezione 1.3 del file 00, almeno: `"config": "config"`, `"requisiti": "progetto/requisiti"`, `"adr": "progetto/adr"`, `"contratti": "progetto/contratti"`, `"decisioni": "progetto/decisioni"`, `"fonti": "contesto/fonti"`, `"pacchetti": "contesto/pacchetti"`, `"intake": "contesto/intake"`, `"stato": "stato"`, `"approvazioni": "stato/approvazioni"`, `"modelli": "stato/modelli"`, `"locks": "stato/locks"`, `"wave": "stato/wave"`, `"bacheca": "bacheca"`, `"rilievi": "rilievi"`, `"lezioni": "lezioni"`, `"rischi": "rischi"`, `"conoscenza": "conoscenza"`, `"calibrazione": "calibrazione"`, `"browser": "browser"`, `"mail": "mail"`.
  - `GENERAL_AREAS: dict[str, str]`: `"lezioni"`, `"conoscenza"`, `"buone-pratiche"`, `"calibrazione"`, `"config"`, `"browser"`.
  - `area_path(root: Path, area: str, *, general: bool = False, create: bool = False) -> Path`; area sconosciuta → `AvtError("AREA_UNKNOWN", ...)`.

- [ ] **Step 1: Test**

```python
def test_root_from_env(project_root):
    from avt.paths import project_root as pr
    assert pr() == project_root

def test_root_missing(monkeypatch):
    monkeypatch.delenv("AVT_PROJECT_ROOT", raising=False)
    with pytest.raises(AvtError) as e: pr()
    assert e.value.code == "ROOT_MISSING"

def test_area_path_creates(project_root):
    p = area_path(project_root, "decisioni", create=True)
    assert p == project_root / ".team-memory" / "progetto" / "decisioni" and p.is_dir()

def test_general_area(project_root, tmp_path): ...   # area_path(..., "lezioni", general=True) è sotto AVT_GENERAL_MEMORY
def test_unknown_area(project_root): ...              # "nonesiste" → AREA_UNKNOWN
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_paths.py -v` → FAIL.
- [ ] **Step 3:** implementare `paths.py`.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(avt): project root and memory areas`

---

### Task 3: Lock su file e creazione esclusiva

**Files:**
- Create: `lib/avt/locking.py`
- Test: `tests/test_locking.py`

**Interfaces:**
- Consumes: `AvtError`, `clock.now` (Task 1).
- Produces:
  - `create_exclusive(path: Path, content: str) -> bool`: crea il file in modo atomico (`os.open` con `O_CREAT | O_EXCL | O_WRONLY`, scrittura UTF-8); `False` se esiste già; crea le cartelle padre.
  - `file_lock(target: Path, timeout_s: float = 10.0, stale_after_s: float = 60.0)`: context manager che usa `target.with_name(target.name + ".lock")`; riprova ogni 50 ms; un lock più vecchio di `stale_after_s` (età dal suo `mtime`) viene rimosso e ripreso, scrivendo un avviso su stderr; oltre il timeout → `AvtError("STATE_LOCKED", ...)`. Il lock viene rimosso all'uscita anche in caso di eccezione.
  - `atomic_write_text(path: Path, text: str) -> None`: scrittura su file temporaneo nella stessa cartella e `os.replace`.

- [ ] **Step 1: Test**

```python
def test_create_exclusive_once(tmp_path):
    p = tmp_path / "a" / "x.lock"
    assert create_exclusive(p, "1") is True
    assert create_exclusive(p, "2") is False
    assert p.read_text(encoding="utf-8") == "1"

def test_file_lock_serializes_processes(tmp_path):
    # 8 processi (multiprocessing) incrementano 25 volte ciascuno un contatore in un file sotto file_lock
    ...
    assert int(counter.read_text()) == 200

def test_stale_lock_is_stolen(tmp_path):
    target = tmp_path / "state.json"
    lock = tmp_path / "state.json.lock"
    lock.write_text("old")
    old = time.time() - 120
    os.utime(lock, (old, old))
    with file_lock(target, timeout_s=1):
        pass
    assert not lock.exists()

def test_lock_timeout(tmp_path): ...  # lock fresco tenuto da un altro → timeout_s=0.2 → STATE_LOCKED
def test_atomic_write_unicode(tmp_path): ...  # "perché è così 🚀" scritto e riletto identico
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_locking.py -v` → FAIL.
- [ ] **Step 3:** implementare `locking.py`.
- [ ] **Step 4:** stesso comando → PASS (il test multiprocesso deve passare anche su Windows: usare `multiprocessing` con funzione a livello di modulo).
- [ ] **Step 5: Commit** `feat(avt): file locks and atomic writes`

---

### Task 4: Identificativi

**Files:**
- Create: `lib/avt/ids.py`
- Test: `tests/test_ids.py`

**Interfaces:**
- Consumes: `paths.area_path`, `locking.file_lock`, `locking.atomic_write_text`, `AvtError`.
- Produces:
  - `PROJECT_PREFIXES = {"REQ", "NFR", "ADR", "DEC", "RUL", "LES", "SRC", "CTX", "RSK", "FND", "BRD", "APR", "CAL", "MSEL", "MSG", "PT", "BLIM", "BPAG", "BPRC", "BRUN"}` e `GENERAL_PREFIXES = {"GLES", "KNW", "BPR"}` (dalla tabella 1.2 del file 00; `W`/`T` delle wave non passano da qui).
  - `ID_PATTERN = re.compile(r"^([A-Z]+)-(\d{4,})$")`.
  - `next_id(prefix: str, root: Path) -> str`: contatori in `stato/ids.json` (progetto) o `<memoria generale>/config/ids.json` (generali), letti e aggiornati sotto `file_lock`; restituisce `f"{prefix}-{n:04d}"`; prefisso sconosciuto → `AvtError("PREFIX_UNKNOWN", ...)`.
  - `parse_id(entry_id: str) -> tuple[str, int]`; formato non valido → `AvtError("ID_FORMAT", ...)`.

- [ ] **Step 1: Test**

```python
def test_sequence(project_root):
    assert next_id("DEC", project_root) == "DEC-0001"
    assert next_id("DEC", project_root) == "DEC-0002"
    assert next_id("RUL", project_root) == "RUL-0001"

def test_general_prefix_uses_general_memory(project_root): ...  # GLES-0001 e il contatore sta sotto AVT_GENERAL_MEMORY
def test_unknown_prefix(project_root): ...  # "XYZ" → PREFIX_UNKNOWN
def test_parallel_ids_unique(project_root):
    # 6 processi × 20 chiamate a next_id("BRD", root) → 120 ID tutti diversi, da BRD-0001 a BRD-0120
def test_more_than_9999(project_root): ...  # contatore impostato a 9999 → "DEC-10000"
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_ids.py -v` → FAIL.
- [ ] **Step 3:** implementare `ids.py`.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(avt): locked id sequences`

---

### Task 5: Voci di memoria (lettura, scrittura, validazione)

**Files:**
- Create: `lib/avt/entries.py`
- Test: `tests/test_entries.py`

**Interfaces:**
- Consumes: `ids.ID_PATTERN`, `clock.parse_iso`, `paths.AREAS`, `Detail`, `AvtError`.
- Produces:
  - `read_entry(path: Path) -> tuple[dict, str]`: frontmatter YAML tra le prime due righe `---` e corpo; file senza frontmatter → `AvtError("SCHEMA_INVALID", ...)`.
  - `write_entry(path: Path, meta: dict, body: str = "") -> None`: scrive con `atomic_write_text`, YAML con `allow_unicode=True, sort_keys=False`.
  - `TYPES = {"decision", "ruling", "lesson", "knowledge", "practice", "source", "context", "risk", "board", "finding", "approval", "adr", "browser_limits", "browser_page", "browser_procedure", "browser_run"}`.
  - `validate_entry(meta: dict, root: Path | None = None) -> list[Detail]`: lista vuota se valida. Controlli comuni (sezione 2 del file 00): `schema_version == 1`, `id` nel formato, `type` in `TYPES`, `level` in `{"project","general"}`, `author` non vuoto, `created` ISO con fuso, `status` non vuoto; se `root` è dato, ogni ID in `supersedes` deve esistere (`ID_NOT_FOUND`). Campi obbligatori per tipo:

| `type` | Campi obbligatori e vincoli |
|---|---|
| `decision` | `subject`, `decision`, `reason`, `impact` ∈ {high, medium, low}, `reversible` bool |
| `ruling` | `subject`, `conflict`, `ruling`, `cost_if_wrong`, `impact`, `reversible` |
| `lesson` | `signal` ∈ {test_failure, review_rejected, rollback, incident, late_requirement_defect, user_correction, evaluator_anomaly}, `context`, `what_went_wrong`, `root_cause`, `rule`, `evidence` non vuota, `confidence` 0-1 |
| `finding` | `reviewer`, `severity` ∈ {critical, important, minor}, `file`, `line` intero ≥ 1, `evidence` non vuota, `status` ∈ {open, addressed, parked, rejected, deferred} |
| `board` | `kind` ∈ {announce, claim, release, decision_ref, question, answer, sync}, `text` |
| `approval` | `kind` ∈ {approval, notification}, `phase`, `question` |
| `risk` | `category` ∈ {technology, vendor, schedule, security, data, people, cost}, `probability` e `impact` interi 1-5 |
| `knowledge` | `kind`, `subject`, `statement`, `source_urls` non vuota, `checked` |
| altri tipi | solo i controlli comuni (i formati specifici arrivano nei piani successivi) |

  Codici: `SCHEMA_INVALID` (messaggio con il nome del campo), `EVIDENCE_MISSING` (per `lesson` e `finding` senza prova), `ID_NOT_FOUND`.
  - `find_entry(root: Path, entry_id: str) -> Path | None`: cerca `<ID>.md` nelle aree di progetto e generali.

- [ ] **Step 1: Test**

```python
DEC = {"schema_version": 1, "id": "DEC-0001", "type": "decision", "level": "project",
       "author": "ArchitectureModeling", "created": "2026-10-17T19:42:05+02:00", "status": "active",
       "subject": "database-principale", "decision": "PostgreSQL", "reason": "REQ-0014",
       "impact": "high", "reversible": False}

def test_roundtrip_unicode(tmp_path):
    p = tmp_path / "DEC-0001.md"
    write_entry(p, {**DEC, "reason": "perché le transazioni contano 🚀"}, "Note à é")
    meta, body = read_entry(p)
    assert meta["reason"] == "perché le transazioni contano 🚀" and body.strip() == "Note à é"

def test_valid_decision(): assert validate_entry(DEC) == []
def test_naive_date_rejected(): ...   # created senza fuso → un Detail SCHEMA_INVALID che nomina "created"
def test_finding_without_evidence(): ...  # finding valido ma evidence="" → EVIDENCE_MISSING
def test_bad_impact(): ...   # impact="altissimo" → SCHEMA_INVALID
def test_supersedes_unknown(project_root): ...  # supersedes: ["DEC-0999"] con root → ID_NOT_FOUND
def test_find_entry(project_root): ...  # scritto in progetto/decisioni/DEC-0001.md → find_entry lo trova
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_entries.py -v` → FAIL.
- [ ] **Step 3:** implementare `entries.py` con le regole della tabella.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(avt): memory entries read, write and validation`

---

### Task 6: Registro degli agenti, default e configurazioni

**Files:**
- Create: `lib/avt/agents.py`, `lib/avt/defaults.py`, `lib/avt/config.py`
- Test: `tests/test_config.py`, `tests/test_agents.py`

**Interfaces:**
- Consumes: `paths`, `AvtError`.
- Produces:
  - `agents.AGENTS: dict[str, str]`: nome breve → gruppo, per **tutti i 99 agenti** del catalogo (sezione 4 del documento principale + i 24 della v4.1.0). Gruppi: `manager`, `contesto`, `prodotto`, `architettura`, `sviluppo`, `qualita`, `pool`, `porting`, `rilascio`, `specialisti`, `browser`, `business`, `studio`, `supervisione`.
  - `agents.DEVELOPERS: frozenset[str]` (contano nel limite `scheduler.max_developers`): `BackendEngineer`, `APIEngineer`, `FrontendEngineer`, `MobileEngineer`, `DataEngineer`, `IntegrationEngineer`, `SecurityEngineer`, `CloudPlatformEngineer`, `DependencyManager`, `CodePorting`, `PlatformPorting`, `DatabasePorting`, `DesktopEngineer`, `EmbeddedIoT`, `MLEngineer`, `AIIntegration`.
  - `agents.SECURITY: frozenset[str]` (modello minimo `sonnet`): `SecuritySAST`, `SecurityEngineer`, `ThreatModeling`, `KnowledgeSecurity`, `SupplyChainSecurity`, `DynamicSecurityTesting`, `OversightMonitor`.
  - `agents.require_agent(name: str) -> None`: nome sconosciuto → `AvtError("UNKNOWN_AGENT", ...)`.
  - `defaults.DEFAULT_PARAMETERS: dict[str, object]`: **tutte** le righe della tabella 12.2 del file 00 con il valore iniziale (le liste lessicali come liste di stringhe). La riga `models.weights.*` diventa le 7 chiavi `models.weights.files`, `.cross_module`, `.open_design`, `.risk_tags`, `.context_size`, `.history`, `.novelty` con i valori di `MODEL_WEIGHTS`; i valori con unità (es. `0.5 (punti %)`) si salvano come numero (`0.5`).
  - `defaults.LOCAL_OVERRIDES = {"scheduler.max_active": 3, "scheduler.max_developers": 2, "context.slice_max_tokens.default": 6000, "wave.max_tasks": 3, "fix_loop.max_rounds": 7}`.
  - `defaults.MODEL_WEIGHTS = {"files": 0.15, "cross_module": 0.15, "open_design": 0.20, "risk_tags": 0.15, "context_size": 0.10, "history": 0.15, "novelty": 0.10}`.
  - `defaults.TASK_TYPE_SHIFT = {"mechanical_edit": -1, "implement_from_plan": -1, "implement_with_design": 0, "integration": 0, "debug": 0, "review": 0, "review_small_diff": -1, "re_review": -1, "design": 1, "final_review": 1, "summarize": -1, "classify": -1}`.
  - `defaults.DEFAULT_MODEL_RANGES: dict[str, tuple[str, str, str]]`: (min, default, max) per ogni agente; per quelli elencati nella sezione 15.1 del file 00 i valori lì indicati, per gli altri `("haiku", <predefinito del catalogo>, "opus")` con il predefinito preso dalla colonna "Modello" della sezione 4 del documento principale; gli agenti di `SECURITY` hanno min `sonnet`.
  - `config.load_yaml(path: Path) -> dict`: YAML malformato → `AvtError("CONFIG_INVALID", ...)`.
  - `config.load_project(root: Path) -> dict`: legge `config/project.yaml`; mancante → `AvtError("CONFIG_MISSING", ...)`; default per `profile` = `"cloud"`.
  - `config.load_parameters(root: Path | None, profile: str = "cloud") -> dict[str, object]`: parte da `DEFAULT_PARAMETERS`; applica `LOCAL_OVERRIDES` se `profile` è `local` o `hybrid`; poi il file generale `<memoria generale>/calibrazione/parametri.yaml` e infine quello di progetto, ciascuno con struttura `{"profiles": {"<profilo>": {"<nome>": {"value": ...}}}}` (sezione `cloud` ereditata dagli altri profili); file assenti = ignorati.
  - `config.load_models(root: Path | None) -> dict`: `{"agents": {nome: (min, default, max)}, "task_types": {...}}` da `DEFAULT_MODEL_RANGES`/`TASK_TYPE_SHIFT`, sovrascritti da `config/models.yaml` se presente (formato della sezione 15.1 del file 00).

- [ ] **Step 1: Test**

```python
def test_registry_has_99_agents():
    from avt.agents import AGENTS
    assert len(AGENTS) == 99
    assert AGENTS["EngineeringManager"] == "manager" and AGENTS["SecuritySAST"] == "pool"

def test_parameters_default_and_local(project_root):
    assert load_parameters(None)["scheduler.max_active"] == 10
    assert load_parameters(None, "local")["scheduler.max_active"] == 3

def test_project_override(project_root):
    # scrive .team-memory/calibrazione/parametri.yaml con profiles.cloud."scheduler.max_active".value = 6
    assert load_parameters(project_root)["scheduler.max_active"] == 6

def test_malformed_yaml(project_root): ...   # "a: [1," → CONFIG_INVALID
def test_missing_project_config(project_root): ...   # load_project → CONFIG_MISSING
def test_security_agents_min_sonnet():
    from avt.config import load_models
    from avt.agents import SECURITY
    m = load_models(None)["agents"]
    assert all(m[a][0] == "sonnet" for a in SECURITY)
def test_model_ranges_cover_all_agents(): ...   # ogni nome di AGENTS ha una gamma
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_config.py plugins/agentic-virtual-team/tests/test_agents.py -v` → FAIL.
- [ ] **Step 3:** implementare i tre moduli; i dati vengono copiati dalle tabelle della spec indicate.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(avt): agent registry, defaults and config loading`

---

### Task 7: `memory.py` (skill `team-protocol`)

**Files:**
- Create: `skills/team-protocol/scripts/memory.py`
- Test: `tests/test_memory_cli.py`

**Interfaces:**
- Consumes: `run_cli`, `ids.next_id`, `entries.*`, `paths.area_path`, `config.load_parameters`, `agents.require_agent`.
- Produces (comandi; tool `memory`, versione `1.0.0`; argomento comune `--root`):

| Comando | Argomenti | Effetto | Extra nel JSON | Codici |
|---|---|---|---|---|
| `next-id` | `<prefisso>` | nessuno oltre al contatore | `id` | `PREFIX_UNKNOWN` |
| `decision-add` | `--type decision\|ruling --file F` | legge il YAML, assegna l'ID (`DEC`/`RUL`), aggiunge `schema_version`, `level: project`, `created` se mancano, valida, scrive in `progetto/decisioni/<ID>.md` | `id`, `path` | `SCHEMA_INVALID`, `EVIDENCE_MISSING` (`status` = `fail`, nulla scritto) |
| `propose` | `--area A --file F` | scrive la voce con `status: proposed` nell'area | `id`, `path` | `AREA_UNKNOWN`, `SCHEMA_INVALID` |
| `validate` | `<file>` | nessuno | — | `SCHEMA_INVALID`, `EVIDENCE_MISSING`, `ID_NOT_FOUND` |
| `status-report` | `--file stato.json` | valida il contratto di stato (sezione 6.1 del file 00): chiavi `agent`, `task`, `status` ∈ {DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT, BLOCKED}, `summary`, `report_path` (il file deve esistere se `status` è DONE o DONE_WITH_CONCERNS) | — | `STATUS_INVALID`, `REPORT_MISSING` |
| `board-read` | `--agent A [--since ISO]` | nessuno | `items`: voci `board` con `to` uguale ad A o nullo, più recenti dopo `since`, ordinate per `created` | `UNKNOWN_AGENT` |
| `lessons` | `--agent A [--tech T1,T2]` | nessuno | `items`: lezioni `active` di progetto e generali con A in `agents` o T in `tags`, ordinate per `confidence` decrescente | — |
| `reindex` | `--area A` | rigenera `_indice.md` (tabella ID, tipo, stato, data, titolo/oggetto) | `count` | `AREA_UNKNOWN` |
| `read-slice` | `--agent A [--task T]` | nessuno; restituisce il pacchetto di contesto più recente in `contesto/pacchetti/` (la fetta vera arriva con `slice.py` nel piano 1C) | `path`, `context_version` | `CONTEXT_MISSING` con `status` = `not_run` se non c'è nessun pacchetto |

- [ ] **Step 1: Test** (via fixture `run_script`)

```python
def test_decision_add_assigns_id(project_root, run_script, tmp_path):
    f = tmp_path / "d.yaml"
    f.write_text(yaml.safe_dump({"author": "ArchitectureModeling", "status": "active",
        "subject": "db", "decision": "PostgreSQL", "reason": "REQ-0014",
        "impact": "high", "reversible": False}), encoding="utf-8")
    code, out = run_script("skills/team-protocol/scripts/memory.py", "decision-add", "--type", "decision", "--file", str(f))
    assert code == 0 and out["id"] == "DEC-0001"
    assert (project_root / ".team-memory/progetto/decisioni/DEC-0001.md").exists()

def test_decision_add_invalid_writes_nothing(...): ...  # impact mancante → code 1, SCHEMA_INVALID, cartella vuota
def test_status_report_missing_report(...): ...         # DONE con report_path inesistente → code 1, REPORT_MISSING
def test_board_read_filters_by_agent(...): ...          # 3 voci: to=BackendEngineer, to=null, to=FrontendEngineer → BackendEngineer ne vede 2
def test_lessons_sorted_by_confidence(...): ...         # due lezioni 0.6 e 0.9 → prima la 0.9
def test_read_slice_without_pack_is_not_run(...): ...   # code 3, CONTEXT_MISSING
def test_reindex_lists_entries(...): ...                # 2 decisioni → count 2 e _indice.md contiene entrambi gli ID
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_memory_cli.py -v` → FAIL.
- [ ] **Step 3:** implementare `memory.py` con `argparse` (sottocomandi) e `run_cli`.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(team-protocol): memory.py commands`

---

### Task 8: Prenotazioni dei file (`claims`)

**Files:**
- Create: `lib/avt/claims.py`, `skills/coordination-board/scripts/claims.py`
- Test: `tests/test_claims.py`

**Interfaces:**
- Consumes: `locking.create_exclusive`, `paths.area_path`, `ids.next_id`, `entries.write_entry`, `clock`.
- Produces (libreria):
  - `normalize(file: str, root: Path) -> str`: percorso relativo alla radice, separatori `/`, e su Windows in minuscolo (`os.path.normcase` prima della conversione); percorsi fuori dalla radice → `AvtError("PATH_OUTSIDE_ROOT", ...)`.
  - `lock_path(root: Path, norm: str) -> Path` = `stato/locks/<sha1(norm)[:16]>.lock`.
  - `claim(root, files: list[str], task: str, agent: str) -> list[str]`: crea tutti i lock (contenuto JSON `{"file", "agent", "task", "since"}`) oppure nessuno: al primo già esistente rimuove quelli creati e solleva `AvtError("ALREADY_CLAIMED", "<file> prenotato da <agent> per <task>", status="fail")`. Una prenotazione dello stesso file da parte dello **stesso** agente e task è idempotente. Scrive una voce `board` `kind: claim`.
  - `release(root, task: str, agent: str, files: list[str] | None = None) -> list[str]`: rimuove i lock del task e dell'agente (tutti o solo `files`); un file indicato ma prenotato da un altro → `AvtError("NOT_OWNER", ..., status="fail")`. Scrive una voce `board` `kind: release`.
  - `who_owns(root, file: str) -> dict | None`.
  - `sync_check(root, agent: str, context_version: int) -> list[Detail]`: avviso `CONTEXT_CHANGED` se esiste un pacchetto con `version` maggiore; avviso `NEW_BOARD_ITEMS` (con il numero) se ci sono voci della bacheca per l'agente dopo l'ultimo controllo, salvato in `stato/sync/<agent>.json`.
- Produces (script, tool `claims`): comandi `claim --files F... --task T --agent A`, `release --task T --agent A [--files ...]`, `who-owns --file F`, `sync-check --agent A --context-version N`. `sync-check` ha `status: pass` anche con avvisi.

- [ ] **Step 1: Test**

```python
def test_claim_all_or_nothing(project_root):
    claim(project_root, ["src/b.py"], "W01-T02", "FrontendEngineer")
    with pytest.raises(AvtError) as e:
        claim(project_root, ["src/a.py", "src/b.py"], "W01-T01", "BackendEngineer")
    assert e.value.code == "ALREADY_CLAIMED"
    assert who_owns(project_root, "src/a.py") is None

@pytest.mark.skipif(os.name != "nt", reason="case-insensitive paths")
def test_windows_paths_same_claim(project_root):
    claim(project_root, ["src\\Ordini\\a.py"], "W01-T01", "BackendEngineer")
    assert who_owns(project_root, "src/ordini/a.py")["task"] == "W01-T01"

def test_parallel_claims_single_owner(project_root):
    # 8 processi provano a prenotare "src/x.py" con task diversi → esattamente 1 successo
def test_release_not_owner(project_root): ...
def test_claim_idempotent_same_task(project_root): ...
def test_sync_check_context_changed(project_root): ...  # pacchetto CTX con version 7, agente a 6 → CONTEXT_CHANGED
def test_cli_claim_conflict_exit_1(project_root, run_script): ...
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_claims.py -v` → FAIL.
- [ ] **Step 3:** implementare libreria e script.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(coordination-board): atomic file claims`

---

### Task 9: Registro delle wave, avanzamento e "in lavorazione"

**Files:**
- Create: `lib/avt/ledger.py`, `skills/dev-tracking/scripts/progress.py`, `skills/wave-execution/scripts/ledger.py`
- Test: `tests/test_ledger.py`

**Interfaces:**
- Consumes: `paths`, `locking.file_lock`, `locking.atomic_write_text`, `clock`, `config.load_parameters`.
- Produces (libreria):
  - `EVENTS = {"start", "step-done", "finish", "review", "fix-round", "escalate", "parked", "ruling", "complete", "blocked"}`.
  - `wave_of(task: str) -> str`: `"W03-T02"` → `"W03"`; formato non valido → `AvtError("TASK_ID_INVALID", ...)`.
  - `append(root, task: str, event: str, fields: list[str]) -> str`: aggiunge sotto lock a `stato/wave/<W>.ledger.md` la riga `"<iso> | <task> | <event> | <campo> | <campo> ..."` (formato 5.3 del file 00); evento sconosciuto → `AvtError("EVENT_UNKNOWN", ...)`; restituisce la riga.
  - `read(root, wave: str) -> list[dict]`: righe come `{"time", "task", "event", "fields"}`; riga non interpretabile → `AvtError("LEDGER_CORRUPT", "<file>:<riga>", ...)`.
  - `resume(root, wave: str) -> dict`: `{"completed": [...], "next_task": str | None, "in_fix_round": {"task": T, "round": R} | None}` (un task con `complete` non è mai `next_task`; `round` = numero di eventi `fix-round` del task dopo l'ultimo `review`).
  - `start(root, task, agent, model, files, selection=None, step="1")`, `step_done(root, task, step, note)`, `finish(root, task, status)`: scrivono il registro **e** aggiornano `stato/in-lavorazione.json` (formato 6.4 del file 00; `finish` rimuove la voce).
  - `now_view(root) -> tuple[list[dict], list[Detail]]`: voci attive e avvisi `STALE_WORK` per chi non ha eventi da più di `progress.stale_after_minutes`.
- Produces (script):
  - `progress.py` (tool `progress`): `start --task T --agent A --model M --files F... [--selection MSEL-n]`, `step-done --task T --step N --note S`, `finish --task T --status S`, `now`. `step-done`/`finish` su un task mai iniziato → `TASK_NOT_STARTED`.
  - `ledger.py` (tool `ledger`): `append --task T --event E [--field k=v ...]`, `resume --wave W`.

- [ ] **Step 1: Test**

```python
def test_start_updates_ledger_and_active(project_root):
    start(project_root, "W03-T02", "BackendEngineer", "sonnet", ["src/ordini/export.py"], "MSEL-0001")
    rows = read(project_root, "W03")
    assert rows[0]["event"] == "start" and rows[0]["task"] == "W03-T02"
    active = json.loads((project_root / ".team-memory/stato/in-lavorazione.json").read_text(encoding="utf-8"))["active"]
    assert active[0]["agent"] == "BackendEngineer" and active[0]["files"] == ["src/ordini/export.py"]

def test_resume_skips_completed(project_root): ...
    # W03-T01: start, finish, review, complete; W03-T02: start, finish, review, fix-round
    # → completed == ["W03-T01"], in_fix_round == {"task": "W03-T02", "round": 1}
def test_stale_work(project_root, monkeypatch): ...  # start alle 10:00, AVT_NOW 10:45 → STALE_WORK (soglia 30)
def test_corrupt_line(project_root): ...  # riga "spazzatura" nel registro → LEDGER_CORRUPT con numero di riga
def test_step_done_not_started_cli(project_root, run_script): ...  # code 1, TASK_NOT_STARTED
def test_finish_removes_active(project_root): ...
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_ledger.py -v` → FAIL.
- [ ] **Step 3:** implementare libreria e script.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(dev-tracking): wave ledger, progress and in-progress view`

---

### Task 10: Scelta del modello (`model-select.py`)

**Files:**
- Create: `lib/avt/models.py`, `skills/team-scheduler/scripts/model-select.py`
- Test: `tests/test_models.py`

**Interfaces:**
- Consumes: `config.load_models`, `config.load_parameters`, `config.load_project`, `agents.SECURITY`, `agents.require_agent`, `ids.next_id`, `paths`, `ledger.read`.
- Produces (libreria):
  - `TIERS = ("haiku", "sonnet", "opus")`.
  - `normalize_signals(raw: dict) -> dict[str, float]`: `files` = min(n/8, 1); `risk_tags` = min(numero/2, 1); `history` = min(fallimenti/3, 1); `cross_module`, `open_design`, `novelty` = 0 o 1; `context_size` = valore 0-1 limitato; segnale mancante = 0 e viene elencato in `missing_signals`.
  - `select_model(root: Path | None, agent: str, task: str, task_type: str, raw_signals: dict, *, fix_round: int = 0, previous_model: str | None = None, hint: int = 0, hint_reason: str | None = None, budget_tight: bool | None = None) -> dict`: restituisce la voce `MSEL` (formato 15.5 del file 00) **senza** `id`. Algoritmo, in quest'ordine (sezione 15.3):
    1. `score` = somma pesata dei segnali normalizzati (pesi da `models.weights.*` se presenti nei parametri, altrimenti `MODEL_WEIGHTS`), arrotondata a 2 decimali;
    2. livello base: `score < models.thresholds.sonnet` → `haiku`; `< models.thresholds.opus` → `sonnet`; altrimenti `opus`;
    3. spostamento del `task_type` (`TASK_TYPE_SHIFT`); tipo non ammesso → `AvtError("TASK_TYPE_NOT_ALLOWED", ...)`;
    4. se `fix_round >= fix_loop.escalate_from_round`: livello = `previous_model` + 1 (se `previous_model` manca, livello corrente + 1);
    5. `hint` (+1/−1); un `hint` senza `hint_reason` → `AvtError("ARGS_INVALID", ...)`;
    6. budget stretto (argomento, oppure `stato/budget.json` con `"tight": true`): −1;
    7. pavimenti fissi: agenti in `SECURITY` e tipi `design`/`final_review` mai sotto `sonnet`;
    8. limite della gamma (min, max) dell'agente.
    Ogni passo che cambia il livello aggiunge una voce a `adjustments` (es. `"task_type:-1"`, `"range:min=sonnet"`); se un passo non può spostare il livello perché è già al limite, la voce lo dice (`"task_type:-1 (già al minimo)"`).
  - `resolve_alias(root: Path | None, alias: str, profile: str) -> str`: `cloud` → alias; `local` → `local_models[alias]` di `project.yaml`; `hybrid` → alias se in `hybrid.cloud_tiers`, altrimenti `local_models[alias]`.
  - `record(root: Path, msel: dict) -> str`: assegna `MSEL-nnnn`, scrive `stato/modelli/<ID>.json`, restituisce l'ID.
- Produces (script, tool `model-select`): `select --agent A --task T --task-type K [--signals FILE.json] [--fix-round R --previous-model M] [--hint +1|-1 --hint-reason S]` (calcola `history` dal registro della wave se non è nei segnali; registra la scelta; extra: tutta la voce `MSEL` con `id`); `explain --id MSEL-n` (extra: `explanation`, testo in italiano dei passi).

- [ ] **Step 1: Test**

```python
def test_simple_task_goes_haiku(project_root):
    m = select_model(project_root, "BackendEngineer", "W03-T02", "implement_from_plan",
                     {"files": 2, "context_size": 0.3})
    assert m["score"] == 0.07 and m["base_tier"] == "haiku" and m["final"] == "haiku"

def test_security_floor(project_root):
    m = select_model(project_root, "SecuritySAST", "W03-review", "review_small_diff", {})
    assert m["final"] == "sonnet"

def test_design_floor_and_range(project_root): ...
    # WavePlanner (sonnet–opus–opus), design, segnali tutti a 0 → base haiku, +1 → sonnet, range ok → "sonnet"
def test_complex_task_goes_opus(project_root): ...
    # files 8, cross_module 1, open_design 1, risk_tags 2 → score 0.65 → base opus
def test_escalation_from_round_4(project_root): ...
    # BackendEngineer, fix_round 4, previous_model "sonnet" → "opus"
def test_budget_tight_lowers_but_not_security(project_root): ...
def test_hint_without_reason(project_root): ...   # ARGS_INVALID
def test_task_type_not_allowed(project_root): ... # "inventato" → TASK_TYPE_NOT_ALLOWED
def test_local_profile_resolves(project_root): ...
    # project.yaml profile local, local_models.sonnet = "qwen3.5" → resolve_alias(..., "sonnet", "local") == "qwen3.5"
def test_cli_records_msel(project_root, run_script): ...  # stato/modelli/MSEL-0001.json esiste, out["id"] == "MSEL-0001"
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_models.py -v` → FAIL.
- [ ] **Step 3:** implementare `models.py` e lo script.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(team-scheduler): deterministic per-task model selection`

---

### Task 11: Scheduler (`scheduler.py`)

**Files:**
- Create: `lib/avt/scheduler.py`, `skills/team-scheduler/scripts/scheduler.py`
- Test: `tests/test_scheduler.py`

**Interfaces:**
- Consumes: `locking.file_lock`, `locking.atomic_write_text`, `config.load_parameters`, `config.load_project` (profilo; assente = `cloud`), `agents.require_agent`, `agents.DEVELOPERS`, `models.select_model`, `clock`.
- Produces (libreria, stato in `stato/scheduler.json`, formato sezione 8 del file 00; ogni modifica sotto `file_lock`):
  - `enqueue(root, agent: str, task: str, task_type: str, priority: int, depends_on: list[str] | None = None, reason: str = "", signals: dict | None = None) -> dict`: `priority` ∈ 1-4 (altrimenti `ARGS_INVALID`); stesso `agent`+`task` già in coda o attivo → `AvtError("ALREADY_ACTIVE", ...)`; una dipendenza che crea un ciclo tra le voci in coda → `AvtError("DEPENDENCY_CYCLE", ...)`.
  - `next_batch(root, max_n: int | None = None) -> list[dict]`: **non scrive**. Scorre la coda per `priority` crescente e poi ordine di inserimento; una voce è avviabile se tutte le `depends_on` sono in `done` con stato `DONE` o `DONE_WITH_CONCERNS`; rispetta `scheduler.max_active` (meno gli attivi) e `scheduler.max_developers` per gli agenti in `DEVELOPERS`; per ognuna calcola il modello con `select_model` (senza registrarlo). Restituisce `[{"agent", "task", "task_type", "model", "msel": <voce senza id>}]`.
  - `start(root, agent, task, model, selection: str | None) -> None`: sposta da `queue` ad `active`; non in coda → `AvtError("NOT_QUEUED", ...)`; limite pieno → `AvtError("LIMIT_REACHED", ..., status="fail")`.
  - `done(root, agent, task, status: str) -> list[str]`: `status` ∈ {DONE, DONE_WITH_CONCERNS, NEEDS_CONTEXT, BLOCKED, error}; sposta in `done`; restituisce i task in coda che ora hanno tutte le dipendenze soddisfatte.
  - `status_view(root) -> dict`: `{"limits", "active", "queue", "free_slots", "free_developer_slots"}`.
- Produces (script, tool `scheduler`): `enqueue ...`, `next [--max N]`, `start --agent A --task T --model M [--selection MSEL-n]`, `done --agent A --task T --status S`, `status`.

- [ ] **Step 1: Test**

```python
def test_priority_then_fifo(project_root):
    enqueue(project_root, "LessonsLearned", "W01-lessons", "summarize", 4)
    enqueue(project_root, "SecuritySAST", "W01-review", "review", 2)
    enqueue(project_root, "WavePlanner", "piano", "design", 1)
    assert [x["agent"] for x in next_batch(project_root)] == ["WavePlanner", "SecuritySAST", "LessonsLearned"]

def test_max_active_10(project_root): ...
    # 12 revisori diversi in coda, priorità 2 → next_batch restituisce 10
def test_max_developers_5(project_root): ...
    # 7 task BackendEngineer (task diversi) → 5
def test_local_profile_limits(project_root): ...
    # project.yaml profile: local → max 3 attivi
def test_dependencies_block_until_done(project_root): ...
    # SecuritySAST dipende da W01-T01 → assente da next_batch finché done(W01-T01, "DONE")
def test_blocked_dependency_does_not_unblock(project_root): ...
    # done(..., "BLOCKED") → il dipendente resta bloccato
def test_cycle_detected(project_root): ...
def test_next_does_not_write(project_root): ...  # contenuto di scheduler.json invariato dopo next_batch
def test_unknown_agent(project_root): ...        # UNKNOWN_AGENT
def test_cli_flow(project_root, run_script): ... # enqueue → next → start → done → status: free_slots torna a 10
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_scheduler.py -v` → FAIL.
- [ ] **Step 3:** implementare libreria e script.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(team-scheduler): priority queue with limits and dependencies`

---

### Task 12: Approvazioni (`approval.py`)

**Files:**
- Create: `lib/avt/approvals.py`, `skills/user-checkpoint/scripts/approval.py`
- Test: `tests/test_approvals.py`

**Interfaces:**
- Consumes: `entries.read_entry/write_entry/validate_entry`, `ids.next_id`, `paths`, `clock`.
- Produces (libreria; voci `approval` in `stato/approvazioni/`, formato 3.10 del file 00):
  - `create(root, phase: str, kind: str, message_file: Path, requested_by: str = "EngineeringManager", prepared_by: str = "ProjectReporter") -> str`: il file messaggio è Markdown con frontmatter contenente almeno `question`, e per `kind: approval` anche `options` (lista di `{id, label, consequences}`, almeno 2) e `recommendation` (uno degli `id`); assegna `APR-nnnn`, `answer: null`; restituisce l'ID. Codici: `PHASE_UNKNOWN` (fase non tra `contesto`, `requisiti`, `architettura`, `piano`, `sviluppo`, `accettazione`, `rilascio`, `rilascio-produzione`, `business`), `SCHEMA_INVALID`.
  - `record(root, approval_id: str, answer: str, notes: str | None = None) -> dict`: imposta `answer`, `answered_at`, `notes`; ID inesistente → `APPROVAL_NOT_FOUND`; per `kind: approval` la risposta deve essere uno degli `id` delle opzioni → `OPTION_UNKNOWN`; un'approvazione già risposta → `AvtError("ALREADY_ANSWERED", ..., status="fail")`.
  - `pending(root) -> list[dict]`: approvazioni con `answer` nullo, per data.
  - `is_approved(root, phase: str) -> bool`: esiste un'approvazione della fase con risposta non nulla e diversa da `"reject"` (usata da `phase-gate.py` nel piano 1B).
- Produces (script, tool `approval`): `create --phase F --kind approval|notification --file M`, `record --id APR-n --answer X [--notes S]`, `pending`.

- [ ] **Step 1: Test**

```python
def test_create_and_record(project_root, tmp_path):
    msg = tmp_path / "m.md"
    msg.write_text("---\nquestion: Approvi l'architettura B?\noptions:\n"
                   "  - {id: A, label: Microservizi, consequences: Più costi}\n"
                   "  - {id: B, label: Monolite modulare, consequences: Più semplice}\n"
                   "recommendation: B\n---\n", encoding="utf-8")
    apr = create(project_root, "architettura", "approval", msg)
    assert apr == "APR-0001" and [p["id"] for p in pending(project_root)] == ["APR-0001"]
    record(project_root, apr, "B")
    assert pending(project_root) == [] and is_approved(project_root, "architettura")

def test_record_unknown_option(...): ...    # answer "C" → OPTION_UNKNOWN
def test_record_twice(...): ...             # ALREADY_ANSWERED
def test_phase_unknown(...): ...            # "fase-x" → PHASE_UNKNOWN
def test_notification_needs_no_options(...): ...
def test_cli_pending(project_root, run_script): ...
```

- [ ] **Step 2:** eseguire `python -m pytest plugins/agentic-virtual-team/tests/test_approvals.py -v` → FAIL.
- [ ] **Step 3:** implementare libreria e script.
- [ ] **Step 4:** stesso comando → PASS.
- [ ] **Step 5: Commit** `feat(user-checkpoint): approvals create, record, pending`

---

### Task 13: Verifica complessiva e documentazione della libreria

**Files:**
- Create: `plugins/agentic-virtual-team/README.md`, `tests/test_contract_all_scripts.py`

**Interfaces:**
- Consumes: tutti gli script dei Task 7-12.

- [ ] **Step 1: Test di contratto su tutti gli script**

```python
SCRIPTS = ["skills/team-protocol/scripts/memory.py", "skills/coordination-board/scripts/claims.py",
           "skills/dev-tracking/scripts/progress.py", "skills/wave-execution/scripts/ledger.py",
           "skills/team-scheduler/scripts/scheduler.py", "skills/team-scheduler/scripts/model-select.py",
           "skills/user-checkpoint/scripts/approval.py"]

@pytest.mark.parametrize("script", SCRIPTS)
def test_no_args_is_json_args_invalid(script, run_script, project_root):
    code, out = run_script(script)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert set(out) >= {"tool", "version", "status", "summary", "details", "duration_ms"}

@pytest.mark.parametrize("script", SCRIPTS)
def test_missing_root_is_root_missing(script, run_script, monkeypatch): ...
    # senza AVT_PROJECT_ROOT, con un comando valido di sola lettura → code 2, ROOT_MISSING
```

- [ ] **Step 2:** eseguire `python -m pytest -v` → tutto PASS (se il nuovo test fallisce, correggere lo script che non rispetta il contratto).
- [ ] **Step 3:** `README.md` del plugin: scopo, struttura, come eseguire i test (`python -m pytest`), elenco degli script con un esempio di comando ciascuno, variabili `AVT_PROJECT_ROOT`, `AVT_GENERAL_MEMORY`, `AVT_NOW`.
- [ ] **Step 4: Commit** `test: output contract across all scripts; docs: plugin README`
