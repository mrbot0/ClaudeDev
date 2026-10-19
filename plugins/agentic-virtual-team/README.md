# Agentic Virtual Team (fasi 1A, 1B, 1C-1 e 1C-2)

## Scopo

Plugin `agentic-virtual-team` (sigla AVT). Fase 1A: fondamenta, cioè una libreria Python (`lib/avt`) e sette script a riga di comando che gestiscono memoria condivisa, prenotazione dei file, avanzamento, registro delle ondate, scheduler, scelta del modello e approvazioni dell'utente. Fase 1B: 26 agenti, 44 skill, 15 comandi e un hook di livello 1. Fase 1C-1: nove script del manager (profilo dei flussi, gate di fase, validazione dei piani di assegnazione, controllo dei contratti, brief e pacchetto di revisione dei task, instradamento dei revisori, gate di uscita della wave, budget). Fase 1C-2: 22 script di contesto e conoscenza (lettura e controllo dei documenti, registro delle ricerche, intake, indice del codice, pacchetti di contesto con fette e delta, diario delle decisioni, lezioni, metriche del team). Gli script non usano rete né input interattivo e scrivono solo nei comandi di scrittura espliciti.

Ogni script stampa su stdout **un solo** JSON con `tool`, `version`, `status`, `summary`, `details`, `duration_ms`. `status` è `pass` | `fail` | `error` | `not_run` con codici di uscita 0 | 1 | 2 | 3. Senza argomenti, o senza radice del progetto, lo script risponde con codice 2 e `ARGS_INVALID` / `ROOT_MISSING`.

## Struttura

```
.claude-plugin/plugin.json   manifest del plugin
agents/                      26 agenti
hooks/hooks.json             hook di livello 1 (PostToolUse)
tests/pending-scripts.yaml   script citati dalle skill e previsti nei piani 1C-3 e 1C-4
lib/avt/                     libreria condivisa (orario, ID, lock, percorsi, risultati, ...)
skills/<skill>/scripts/      script a riga di comando
tests/                       test pytest (pythonpath = lib, da pytest.ini nella radice del repository)
requirements.txt             PyYAML>=6.0
```

## Test

```
pip install -r requirements.txt pytest
python -m pytest
```

## Script

Tutti accettano `--root <cartella>` (in alternativa a `AVT_PROJECT_ROOT`). Percorsi relativi a `plugins/agentic-virtual-team/`.

| Script | Esempio |
|---|---|
| `skills/team-protocol/scripts/memory.py` | `python memory.py next-id DEC` |
| `skills/coordination-board/scripts/claims.py` | `python claims.py claim --files src/a.py --task T-1 --agent BackendEngineer` |
| `skills/dev-tracking/scripts/progress.py` | `python progress.py now` |
| `skills/wave-execution/scripts/ledger.py` | `python ledger.py resume --wave W01` |
| `skills/team-scheduler/scripts/scheduler.py` | `python scheduler.py status` |
| `skills/team-scheduler/scripts/model-select.py` | `python model-select.py explain --id MSEL-0001` |
| `skills/user-checkpoint/scripts/approval.py` | `python approval.py pending` |
| `skills/orchestrate-flow/scripts/flow-profile.py` | `python flow-profile.py init` / `python flow-profile.py new-project --fact wave=first --record` |
| `skills/orchestrate-flow/scripts/phase-gate.py` | `python phase-gate.py sviluppo --wave W01` |
| `skills/lead-planning/scripts/validate-assignment.py` | `python validate-assignment.py validate piano.yaml --lead DevelopmentLead` |
| `skills/contract-first/scripts/contracts-check.py` | `python contracts-check.py check --waves docs/waves/` |
| `skills/wave-execution/scripts/task-brief.py` | `python task-brief.py wave-01.md W01-T01` |
| `skills/wave-execution/scripts/review-package.py` | `python review-package.py --base <sha> --head <sha> --task W01-T01` |
| `skills/reviewer-routing/scripts/route-reviewers.py` | `python route-reviewers.py route --diff pacchetto.md` |
| `skills/wave-exit-gate/scripts/wave-gate.py` | `python wave-gate.py check --wave W01` |
| `skills/budget-control/scripts/budget.py` | `python budget.py add --agent A --task T --tokens N` |

### Script di contesto e conoscenza (fase 1C-2)

I 22 script seguenti si lanciano con `--root` prima del sottocomando, nella forma esatta riportata. Scrivono file solo `research-log.py open|close`, `intake.py record` e `checklist --set`, `ingest.py`, `repo-index.py build`, `pack-build.py build`, `lesson.py add` e `decisions.py collect`.

| Script | Esempio | Che cosa fa |
|---|---|---|
| `skills/web-research-policy/scripts/research-log.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/web-research-policy/scripts/research-log.py" --root "${CLAUDE_PROJECT_DIR}" open --question "<domanda>" --reason "<motivo>" --decision-ref DEC-0001` | apre una ricerca web (`RS-nnnn`); `fail` se la risposta è già nelle fonti |
| `skills/web-research-policy/scripts/research-log.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/web-research-policy/scripts/research-log.py" --root "${CLAUDE_PROJECT_DIR}" close --id RS-0001 --sources <url1,url2> --answer-file risposta.md` | chiude la ricerca con fonti e risposta |
| `skills/untrusted-content/scripts/injection-scan.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/untrusted-content/scripts/injection-scan.py" --root "${CLAUDE_PROJECT_DIR}" scan <file o cartella>` | cerca frasi sospette, caratteri nascosti e dati personali |
| `skills/mcp-usage/scripts/mcp-health.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/mcp-usage/scripts/mcp-health.py" --root "${CLAUDE_PROJECT_DIR}" check --servers <s1,s2>` | verifica la configurazione dei server MCP, senza collegarsi |
| `skills/context-intake/scripts/intake.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" checklist web --set` | voci di intake per tipo di progetto; con `--set` registra il tipo |
| `skills/context-intake/scripts/intake.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" missing` | voci della lista senza risposta registrata |
| `skills/context-intake/scripts/intake.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" asked --topic <argomento>` | domande già poste all'utente |
| `skills/context-intake/scripts/intake.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/context-intake/scripts/intake.py" --root "${CLAUDE_PROJECT_DIR}" record --question "<domanda>" --answer "<risposta>" --item web-1` | registra una risposta dell'utente |
| `skills/document-ingestion/scripts/ingest.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/document-ingestion/scripts/ingest.py" --root "${CLAUDE_PROJECT_DIR}" <file o cartella> --group-size 5` | converte i documenti in fonti `SRC` (ancore comprese) |
| `skills/document-ingestion/scripts/hash.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/document-ingestion/scripts/hash.py" --root "${CLAUDE_PROJECT_DIR}" <file1> <file2>` | impronta SHA-256 dei file |
| `skills/document-ingestion/scripts/completeness.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/document-ingestion/scripts/completeness.py" --root "${CLAUDE_PROJECT_DIR}" --source SRC-0001` | verifica che la fonte sia stata estratta per intero |
| `skills/document-synthesis/scripts/cite-check.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/document-synthesis/scripts/cite-check.py" --root "${CLAUDE_PROJECT_DIR}" <pacchetto>` | ogni affermazione ha una citazione valida |
| `skills/document-synthesis/scripts/numbers-check.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/document-synthesis/scripts/numbers-check.py" --root "${CLAUDE_PROJECT_DIR}" <pacchetto>` | i numeri citati compaiono nell'ancora indicata |
| `skills/document-synthesis/scripts/contradiction-candidates.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/document-synthesis/scripts/contradiction-candidates.py" --root "${CLAUDE_PROJECT_DIR}" --sources SRC-0001,SRC-0002` | valori diversi per la stessa chiave in fonti diverse |
| `skills/context-pack/scripts/repo-index.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/repo-index.py" --root "${CLAUDE_PROJECT_DIR}" build --paths src --incremental` | indice del codice in `contesto/indice-codice.json` |
| `skills/context-pack/scripts/pack-build.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/pack-build.py" --root "${CLAUDE_PROJECT_DIR}" build --version 1` | assembla il pacchetto `CTX` dalla bozza `bozza-v1.md` |
| `skills/context-pack/scripts/slice.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/slice.py" --root "${CLAUDE_PROJECT_DIR}" --agent BackendEngineer --task W01-T01 --max-tokens 4000` | fetta del pacchetto per un agente |
| `skills/context-pack/scripts/delta.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/context-pack/scripts/delta.py" --root "${CLAUDE_PROJECT_DIR}" 1 2` | differenze tra due versioni del pacchetto |
| `skills/decision-journal/scripts/decisions.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/decision-journal/scripts/decisions.py" --root "${CLAUDE_PROJECT_DIR}" collect --since 2026-10-01` | raccoglie decisioni, regole, approvazioni, ADR, lezioni e rischi dalla data |
| `skills/decision-journal/scripts/relevance.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/decision-journal/scripts/relevance.py" --root "${CLAUDE_PROJECT_DIR}" --input stato/decisioni-raccolte.json` | filtra le voci rilevanti per il diario |
| `skills/decision-journal/scripts/summary-check.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/decision-journal/scripts/summary-check.py" --root "${CLAUDE_PROJECT_DIR}" <file>` | controlla sezioni, link e ID del riepilogo |
| `skills/decision-journal/scripts/decision-conflicts.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/decision-journal/scripts/decision-conflicts.py" --root "${CLAUDE_PROJECT_DIR}"` | trova decisioni attive in conflitto |
| `skills/lessons-learned/scripts/lesson.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/lessons-learned/scripts/lesson.py" --root "${CLAUDE_PROJECT_DIR}" add --file lezione.yaml` | aggiunge una lezione (`LES`, o `GLES` proposta se generale) |
| `skills/lessons-learned/scripts/lesson.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/lessons-learned/scripts/lesson.py" --root "${CLAUDE_PROJECT_DIR}" query --agent BackendEngineer --tech python` | lezioni utili a un agente |
| `skills/lessons-learned/scripts/lesson.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/lessons-learned/scripts/lesson.py" --root "${CLAUDE_PROJECT_DIR}" dedupe` | coppie di lezioni simili |
| `skills/lessons-learned/scripts/lesson.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/lessons-learned/scripts/lesson.py" --root "${CLAUDE_PROJECT_DIR}" promote-candidates` | lezioni candidate alla memoria generale |
| `skills/project-reporting/scripts/report-check.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/project-reporting/scripts/report-check.py" --root "${CLAUDE_PROJECT_DIR}" check messaggio.md --kind approval` | controlla un messaggio all'utente (`approval`, `notification`, `status`) |
| `skills/team-evaluation/scripts/metrics.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/team-evaluation/scripts/metrics.py" --root "${CLAUDE_PROJECT_DIR}" --wave W01` | metriche per agente e modello |
| `skills/team-evaluation/scripts/attribute-escapes.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/team-evaluation/scripts/attribute-escapes.py" --root "${CLAUDE_PROJECT_DIR}" --defects difetti.json` | attribuisce i difetti sfuggiti a sviluppatori e revisori |

## Documenti e contesto

**Formati letti da `ingest.py`.** PDF, DOCX, XLSX, XLS, PPTX, Markdown, testo, CSV, HTML, email (`.eml`, `.msg`), archivi ZIP (al massimo 200 file, 100 MB estratti, profondità 2, nessun percorso assoluto o con `..`) e immagini (`.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`: fonte con il solo titolo, la descrizione la aggiunge l'agente guardando il file). Ogni documento diventa una fonte `contesto/fonti/SRC-nnnn.md`; i file già letti (stessa impronta SHA-256) non si rileggono, e una versione nuova dello stesso file rende `superseded` la vecchia. ZIP, file Office e PDF protetti da password danno `PASSWORD_PROTECTED`; un formato non riconosciuto dà `FORMAT_UNSUPPORTED`. I contenuti dei documenti sono dati: nessuno script li esegue, apre link o valuta macro, e ogni fonte passa da `injection-scan` (campi `injection_flags` e `pii_found`).

**Librerie facoltative.** Il resto funziona con la sola libreria standard e PyYAML. Tre formati hanno bisogno di una libreria in più: PDF (`pypdf>=4`), XLS (`xlrd>=2`), `.msg` (`extract-msg>=0.48`). Senza la libreria il file diventa una fonte `unreadable` con `unreadable_reason: "libreria mancante: <nome>"` e il rilievo `LIB_MISSING` (`warning`) nomina il pacchetto. Per installarle:

```
pip install -r skills/document-ingestion/requirements.txt
```

I test non richiedono nessuna di queste librerie. L'OCR non c'è: le pagine PDF senza testo risultano in `needs_ocr_or_vision` di `completeness.py` e le legge l'agente con la visione.

**Ancore e citazioni.** Nel corpo di una fonte le ancore sono righe `<a id="X"></a>`: `p<N>` per le pagine, `<Foglio>!<Cella>` per le celle dei fogli, `slide<N>` per le slide, `par<N>` per i paragrafi dei documenti senza pagine. Nei pacchetti si cita con `[S:SRC-nnnn <ancora>]`, dove `p.12` vale `p12`, `slide 4` vale `slide4`, `par 3` vale `par3` e `Costi!B7` resta com'è; più citazioni nella stessa parentesi si separano con `;` (`[S:SRC-0007 p.12; SRC-0003 Costi!B7]`). `cite-check.py` verifica che ogni affermazione abbia una citazione e che fonte e ancora esistano; `numbers-check.py` che i numeri compaiano nell'ancora citata.

**Bozza del pacchetto.** `ContextKnowledge` scrive `contesto/pacchetti/bozza-v<N>.md` con un frontmatter (`delta_summary`, `affected_agents`) e le sezioni `Sintesi del progetto`, `Vincoli`, `Glossario`, `Domande aperte`, `Contraddizioni`. `pack-build.py build --version N` aggiunge `Decisioni approvate`, `Contratti` e `Indice del codice` e scrive `contesto/pacchetti/CTX-nnnn.md` con `built_from` (fonti citate, decisioni e ADR attivi, contratti, commit dell'indice). Rifiuta la bozza se manca (`DRAFT_MISSING`) o è incompleta (`SECTION_MISSING`), se cita fonti inesistenti o non attive (`SOURCE_MISSING`) o decisioni non attive (`DECISION_NOT_ACTIVE`), o se `N` non è la versione più alta più 1 (`VERSION_INVALID`). `slice.py` ne ricava la fetta per un agente entro un tetto di token e `delta.py` confronta due versioni.

## Configurazione del progetto

`flow-profile.py init` crea `.team-memory/config/` con `project.yaml`, `profiles.yaml` e `routing.yaml` (copiati da `skills/orchestrate-flow/templates/`) e `models.yaml` (generato dai valori predefiniti della libreria). Non sovrascrive mai un file esistente: lo lascia e lo segnala con `CONFIG_EXISTS` (`warning`). In `project.yaml` il campo `name` è il nome della cartella del progetto in kebab-case; `stack` e `checks` restano vuoti e vanno completati (da `DevEnvironment` o dall'utente).

`flow-profile.py <flusso> [--fact nome=valore] [--record]` valuta le condizioni `when` dei passi. `<nome>` è un percorso puntato di `project.yaml` (`stack.cloud`) oppure un fatto di esecuzione: `wave`, `smoke_tests_requested`, `architecture_changed`, `browser_tests_requested`. Un fatto si fornisce con `--fact nome=valore` (ripetibile); se non è fornito, la condizione resta `runtime` e la valuta l'`EngineeringManager`. Un nome sconosciuto o un'espressione fuori grammatica dà `CONDITION_INVALID`.

## Variabili d'ambiente

- `AVT_PROJECT_ROOT`: radice del progetto, usata se manca `--root`.
- `AVT_GENERAL_MEMORY`: cartella della memoria generale; se assente `~/.claude/team-memory`.
- `AVT_NOW`: orario corrente ISO 8601 con fuso (es. `2026-10-17T10:00:00+02:00`); se impostata sostituisce l'orologio, utile nei test.

## Agenti, skill e comandi

### Agenti (26)

- **Manager**: `engineering-manager` (sessione principale, coordina il team), `project-reporter`, `team-evaluator`.
- **Contesto e conoscenza**: `context-knowledge`, `document-ingestion`, `document-synthesis`, `decision-scribe`, `lessons-learned`.
- **Prodotto**: `product-lead`, `requirements-elicitation`, `requirements-quality`.
- **Architettura**: `architecture-lead`, `architecture-modeling`, `api-design`, `devils-advocate`.
- **Sviluppo**: `development-lead`, `wave-planner`, `backend-engineer`, `frontend-engineer`.
- **Qualità e revisori del nucleo**: `quality-lead`, `playwright-test`, `best-practice-idiomatic`, `testing-regression`, `security-sast`, `refactoring-synthesizer`, `model-budget-meta`.

I cinque revisori `best-practice-idiomatic`, `testing-regression`, `security-sast`, `refactoring-synthesizer` e `model-budget-meta` passeranno al plugin `agentic-virtual-team-review` nella fase 4.

### Skill (44)

`api-design`, `architecture-design`, `backend-engineering`, `budget-control`, `context-intake`, `context-pack`, `contract-first`, `coordination-board`, `decision-journal`, `deterministic-checks`, `dev-tracking`, `devils-advocate`, `document-ingestion`, `document-synthesis`, `frontend-engineering`, `induction-method`, `lead-planning`, `lessons-learned`, `mcp-usage`, `orchestrate-flow`, `overengineering-guardrails`, `patch-synthesis`, `playwright-testing`, `practice-brief`, `project-reporting`, `regression-testing`, `requirements-elicitation`, `requirements-gate`, `requirements-quality`, `review-best-practices`, `review-protocol`, `review-security-sast`, `reviewer-routing`, `rulings`, `tdd-cycle`, `team-evaluation`, `team-protocol`, `team-scheduler`, `untrusted-content`, `user-checkpoint`, `wave-execution`, `wave-exit-gate`, `wave-planning`, `web-research-policy`.

### Comandi (15)

Completi (7): `/agentic-virtual-team:new-project [descrizione]`, `feature <funzionalità>`, `fix <bug>`, `review [percorso, ramo o PR]`, `ingest-docs <file o cartelle>`, `status`, `resume`.

`flow-profile.py` e `phase-gate.py` sono disponibili (piano 1C-1): `flow-profile.py` restituisce il profilo del flusso, `phase-gate.py` l'esito del gate di ogni fase. Nessun gate viene mai trattato come superato se lo script non lo dice.

Segnaposto (8, `disable-model-invocation: true`, rispondono con un messaggio fisso "non ancora disponibile"): `port`, `release`, `mail`, `studio`, `business`, `browser`, `calibrate` (auto-ricalibrazione), `local-mode` (piano 1E). Gli agenti dei flussi che il nucleo non contiene vengono dichiarati all'utente e saltati.

## Hook di livello 1

`hooks/hooks.json` registra un hook `PostToolUse` con `matcher: "Write|Edit"` e `timeout: 30` che esegue `skills/deterministic-checks/scripts/run-checks.py run --level 1 --from-hook` sul file appena modificato. Legge l'input del hook da stdin, stampa il JSON del protocollo dei hook, esce sempre con 0 e non scrive file.

- **Tace** (`{}`) fuori da un progetto del team e quando il controllo passa (`pass`) o lo strumento manca (`not_run`; lo dichiarano il livello 2 e il gate della wave).
- **Blocca** (`{"decision": "block", "reason": ...}`) se un controllo fallisce (`fail`).
- **Segnala** (`additionalContext`) se uno strumento va in errore.
- Se uno strumento supera il tempo limite, l'intero albero di processi viene terminato.

**Fiducia.** Il hook esegue a ogni `Write`/`Edit` gli strumenti configurati in `.team-memory/config/project.yaml` del progetto (e le loro configurazioni, per esempio `ruff.toml` o `.eslintrc`). Abilita il team solo in repository di cui ti fidi.

Configurazione in `.team-memory/config/project.yaml`, `checks.level1.<linguaggio>`: ogni voce è il nome di uno strumento noto (`ruff-format`, `ruff`, `prettier`, `eslint`, in sola verifica, senza riscrivere il file) oppure una mappa `{name: S, command: [arg, ..., "{file}"]}`.

```yaml
schema_version: 1
checks:
  level1:
    python: [ruff]
    javascript:
      - prettier
      - {name: mio-linter, command: [mio-linter, --check, "{file}"]}
```

`AVT_CHECK_TIMEOUT_S` imposta il tempo limite totale, in secondi, per tutti gli strumenti di una chiamata del hook (predefinito 25, sotto il limite di 30 s di Claude Code). Un valore non positivo o non numerico dà un errore segnalato in `additionalContext`.

## Scheduler

Sequenza di avvio di un agente:

1. `scheduler.py enqueue --agent A --task T ...`: mette il task in coda (senza questo passo `start` fallisce con `NOT_QUEUED`).
2. `scheduler.py next`: anteprima, non scrive.
3. `scheduler.py start --agent A --task T`: senza `--model` sceglie il modello con `model-select`, registra la voce `MSEL` e avvia, in un solo comando.
4. Strumento `Agent` con il modello restituito.
5. `scheduler.py done`.

Per rilanciare un task occorre un nuovo `enqueue`. Per le escalation (giri di correzione, `--hint`) si usa `model-select.py select` seguito da `start --model M --selection MSEL-n`.

`scheduler.py cancel --agent A --task T --reason S` toglie la voce dalla coda, la registra in `cancelled` e riporta soltanto i dipendenti diretti con `DEPENDENTS_BLOCKED`, uno per ogni task in coda che non potrà più partire.

`budget.py add --agent A --task T --tokens N [--model M]` registra il consumo di token di un agente in `stato/budget.json` e ricalcola `tight` (vero dall'80% di `budget.run_max_tokens`), che `model-select.py` legge. L'`EngineeringManager` lo esegue dopo ogni `scheduler.py done`.

## Registro

Il registro della wave (`ledger.py`) usa un formato a campi separati da ` | `:

- avvio: `agente | modello | MSEL o - | base=<sha o -> | files=<a,b>`
- fine: `stato [| commits=a..b] [| tests=n/m]`
- ID di task: `Wnn-Tnn` oppure `Wnn-<nome>` (es. `W03-review`, `W03-post-code`).

`files=` in coda serve alla ripresa e al controllo di deriva dal piano.

## Script previsti

Le skill citano alcuni script che saranno realizzati nei piani 1C-3 (prodotto, architettura, pianificazione delle wave) e 1C-4 (sviluppo, qualità e livelli 2-4 di `run-checks.py`). L'elenco, con il piano responsabile, è in `tests/pending-scripts.yaml`: una riga si toglie quando lo script esiste.
