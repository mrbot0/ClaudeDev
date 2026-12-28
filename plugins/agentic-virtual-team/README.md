# Agentic Virtual Team

> **Stato:** sono costruiti 91 agenti sui 99 previsti: il nucleo (26), il gruppo 2A, sviluppo e qualità (12), il gruppo 2B, revisori (18), il gruppo 2C, contesto, prodotto, architettura e supervisione (11), il gruppo 2D, rilascio e operazioni (11), il gruppo 2E, porting (5), e il gruppo 2F, specialisti condizionali (8). L'elenco di ciò che manca e l'ordine di costruzione sono nella specifica v5.0.0 (`docs/specs/2026-10-17-software-engineering-team-design.md`, 15.3 e 15.4).

## Scopo

Plugin `agentic-virtual-team` (sigla AVT). Fase 1A: fondamenta, cioè una libreria Python (`lib/avt`) e sette script a riga di comando che gestiscono memoria condivisa, prenotazione dei file, avanzamento, registro delle ondate, scheduler, scelta del modello e approvazioni dell'utente. Fase 1B: 26 agenti, 44 skill, 15 comandi e un hook di livello 1. Fase 1C-1: nove script del manager (profilo dei flussi, gate di fase, validazione dei piani di assegnazione, controllo dei contratti, brief e pacchetto di revisione dei task, instradamento dei revisori, gate di uscita della wave, budget). Fase 1C-2: 22 script di contesto e conoscenza (lettura e controllo dei documenti, registro delle ricerche, intake, indice del codice, pacchetti di contesto con fette e delta, diario delle decisioni, lezioni, metriche del team). Fase 1C-3: 17 script di prodotto, architettura e pianificazione delle wave (documento dei requisiti, modello C4, ADR, contratti OpenAPI, grafo e dimensione delle wave). Fase 1C-4: 16 script di sviluppo e qualità (rilievi e duplicati, scostamenti dal piano, controllo dei report e delle note di induzione, controllo di eccesso di ingegneria, brief e prova delle regole delle buone pratiche, adattatori Semgrep e gitleaks, quattro script Playwright, peso del bundle) e i livelli 2-4 di `run-checks.py`. Fase 2A: 12 agenti di sviluppo e qualità con 26 script. Fase 2B: 18 revisori con 8 script (regole di importazione, piani di PostgreSQL, contrasto dei colori, file di traduzione, pipeline, versione, messaggi di commit, conflitti). Fase 2C: 11 agenti di contesto, prodotto, architettura e supervisione con 22 script. Fase 2D: 11 agenti di rilascio e operazioni con 26 script; nessuno di questi script rilascia o applica infrastruttura. Fase 2E: 5 agenti di porting con 10 script. Fase 2F: 8 specialisti con 16 script, che si attivano solo se il software li richiede. Gli script non usano input interattivo e scrivono solo nei comandi di scrittura espliciti; non usano la rete, salvo `osv-scanner` al livello 3 di `run-checks.py` (database delle vulnerabilità, sentenza S4) e gli strumenti del livello 4 (`zap-baseline` e `k6` verso un ambiente di `dast_allowlist`, mai `production`; `cosign` se la verifica lo richiede). Quelli del gruppo 2A che la usano sono elencati nella specifica (00 §7.3): registri dei pacchetti, ambienti di prova (mai la produzione) e servizi degli strumenti, come quello di Infracost che riceve i dati delle risorse. Nel gruppo 2C la usano `registry-check.py` (registri pubblici dei pacchetti) ed `eol-check.py` (endoflife.date): mandano solo il nome del pacchetto o del prodotto. Nel gruppo 2D la usano `health-check.py`, `load-test.py` e `restore-drill.py` (ambienti di `project.yaml`; gli ultimi due solo `staging`), `terraform-run.py` e `drift.py` (provider del cloud, in sola lettura), `sbom.py` (registro delle immagini), `sbom-scan.py` (database delle vulnerabilità) e `signature.py` (servizi di firma). Nel gruppo 2F la usano `cert-check.py --env` (un ambiente di prova), `config-check.py check` (i tuoi server, solo dopo il tuo sì) ed `eval-run.py`, che avvia il componente AI del progetto e **può spendere**: non parte senza un tetto scelto da te.

Ogni script stampa su stdout **un solo** JSON con `tool`, `version`, `status`, `summary`, `details`, `duration_ms`. `status` è `pass` | `fail` | `error` | `not_run` con codici di uscita 0 | 1 | 2 | 3. Senza argomenti, o senza radice del progetto, lo script risponde con codice 2 e `ARGS_INVALID` / `ROOT_MISSING`.

## Installazione

```
/plugin install agentic-virtual-team --marketplace mrbot0/ClaudeDev
```

## Struttura

```
.claude-plugin/plugin.json   manifest del plugin
agents/                      91 agenti
hooks/hooks.json             hook di livello 1 (PostToolUse)
tests/pending-scripts.yaml   script citati dalle skill e non ancora realizzati (oggi vuoto)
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
| `skills/team-evaluation/scripts/attribute-escapes.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/team-evaluation/scripts/attribute-escapes.py" --root "${CLAUDE_PROJECT_DIR}" --defects difetti.json --record` | attribuisce i difetti sfuggiti a sviluppatori e revisori; con `--record` scrive `stato/difetti-attribuiti.json`, che `metrics.py` legge |

### Script di prodotto, architettura e wave (fase 1C-3)

I 17 script seguenti (20 righe, perché `adr.py` ha quattro sottocomandi) si lanciano con `--root` prima del sottocomando, nella forma esatta riportata. Scrivono file solo `req-id.py next` (contatore degli ID) e `adr.py new|activate|supersede`; gli altri leggono e basta. I percorsi sono relativi alla radice del progetto oppure assoluti; i nomi di file sono esempi. `req-doc`, `req-lint`, `req-refs`, `arch-model-validate`, `trace-matrix`, `wave-validate` e `options-score` mostrano al massimo 1000 rilievi (prima gli errori) più un `DETAILS_TRUNCATED` con il totale vero; ogni testo preso da un documento entra nei messaggi tagliato a 200 caratteri.

| Script | Esempio | Che cosa fa |
|---|---|---|
| `skills/requirements-elicitation/scripts/req-doc.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-elicitation/scripts/req-doc.py" --root "${CLAUDE_PROJECT_DIR}" validate .team-memory/progetto/requisiti/requisiti.md` | controlla sezioni, ID, criteri di accettazione e misure del documento dei requisiti |
| `skills/requirements-elicitation/scripts/req-id.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-elicitation/scripts/req-id.py" --root "${CLAUDE_PROJECT_DIR}" next REQ` | assegna il prossimo ID (`REQ` o `NFR`), oltre quelli già scritti nel documento; scrive il contatore |
| `skills/requirements-elicitation/scripts/req-diff.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-elicitation/scripts/req-diff.py" --root "${CLAUDE_PROJECT_DIR}" 1 corrente` | requisiti aggiunti, rimossi e modificati tra due versioni (`N`, `corrente` o percorso) |
| `skills/requirements-quality/scripts/req-lint.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-lint.py" --root "${CLAUDE_PROJECT_DIR}" .team-memory/progetto/requisiti/requisiti.md` | TBD, verbi deboli, termini ambigui, numeri senza unità |
| `skills/requirements-quality/scripts/req-coverage.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-coverage.py" --root "${CLAUDE_PROJECT_DIR}" .team-memory/progetto/requisiti/requisiti.md --tags pii,payments` | categorie di NFR richieste dal tipo di progetto (`--tags`: `pii`, `payments`, `security`, `hot_path`, `ui`, `porting`) |
| `skills/requirements-quality/scripts/req-refs.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-refs.py" --root "${CLAUDE_PROJECT_DIR}" .team-memory/progetto/requisiti/requisiti.md` | ID citati ma non definiti, termini in corsivo fuori dal glossario |
| `skills/requirements-quality/scripts/req-dup.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/requirements-quality/scripts/req-dup.py" --root "${CLAUDE_PROJECT_DIR}" .team-memory/progetto/requisiti/requisiti.md --threshold 0.8` | coppie di requisiti quasi uguali (soglia in `(0, 1]`, predefinita `requirements.duplicate_threshold` = 0,80) |
| `skills/architecture-design/scripts/arch-model-validate.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/arch-model-validate.py" --root "${CLAUDE_PROJECT_DIR}" .team-memory/progetto/architettura/modello.mmd` | legge il modello C4 (Mermaid `.mmd` o Structurizr `.dsl`) e ne controlla alias e relazioni |
| `skills/architecture-design/scripts/trace-matrix.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/trace-matrix.py" --root "${CLAUDE_PROJECT_DIR}" --requirements .team-memory/progetto/requisiti/requisiti.md --model .team-memory/progetto/architettura/modello.mmd` | matrice requisiti-componenti; requisiti scoperti e componenti orfani |
| `skills/architecture-design/scripts/adr.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/adr.py" --root "${CLAUDE_PROJECT_DIR}" new --title "Monolite modulare" --requirements REQ-0014,NFR-0004` | scrive `.team-memory/progetto/adr/ADR-nnnn.md` in stato `proposed` |
| `skills/architecture-design/scripts/adr.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/adr.py" --root "${CLAUDE_PROJECT_DIR}" list` | elenca gli ADR con stato, requisiti e sostituzioni |
| `skills/architecture-design/scripts/adr.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/adr.py" --root "${CLAUDE_PROJECT_DIR}" activate ADR-0001 --approval APR-0003` | rende `active` un ADR `proposed` con l'approvazione dell'utente |
| `skills/architecture-design/scripts/adr.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/adr.py" --root "${CLAUDE_PROJECT_DIR}" supersede ADR-0001 --by ADR-0005` | il vecchio ADR diventa `superseded`, il nuovo (ancora `proposed`) riceve `supersedes` |
| `skills/architecture-design/scripts/options-score.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/options-score.py" --root "${CLAUDE_PROJECT_DIR}" --options alternative.yaml --weights pesi.yaml` | punteggio pesato delle alternative (pesi sommati a 1, valutazioni 1-5 motivate) |
| `skills/api-design/scripts/openapi-lint.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/api-design/scripts/openapi-lint.py" --root "${CLAUDE_PROJECT_DIR}" contratti/api.yaml --engine auto` | controlla il contratto OpenAPI; `--engine auto\|internal\|spectral` |
| `skills/api-design/scripts/api-breaking.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/api-design/scripts/api-breaking.py" --root "${CLAUDE_PROJECT_DIR}" contratti/api-v1.yaml contratti/api-v2.yaml --engine auto` | modifiche incompatibili tra due contratti; `--engine auto\|internal\|oasdiff` |
| `skills/api-design/scripts/api-trace.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/api-design/scripts/api-trace.py" --root "${CLAUDE_PROJECT_DIR}" --contract contratti/api.yaml --requirements .team-memory/progetto/requisiti/requisiti.md` | collega operazioni e requisiti; endpoint senza requisito e requisiti `API` senza endpoint |
| `skills/wave-planning/scripts/wave-validate.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/wave-planning/scripts/wave-validate.py" --root "${CLAUDE_PROJECT_DIR}" --waves docs/waves --requirements .team-memory/progetto/requisiti/requisiti.md` | controlla i file `wave-*.md`: grafo, file in conflitto, interfacce, requisiti, test, controllo di uscita |
| `skills/wave-planning/scripts/wave-graph.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/wave-planning/scripts/wave-graph.py" --root "${CLAUDE_PROJECT_DIR}" --waves docs/waves` | grafo Mermaid delle wave e percorso critico; non scrive file |
| `skills/wave-planning/scripts/wave-size.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/wave-planning/scripts/wave-size.py" --root "${CLAUDE_PROJECT_DIR}" --waves docs/waves` | rapporto tra righe di piano e righe di codice per wave |

### Script di sviluppo e qualità (fase 1C-4)

I 16 script seguenti e i livelli 2-4 di `run-checks.py` (22 righe, perché `findings.py` ha quattro sottocomandi e `run-checks.py` tre livelli) si lanciano con `--root` prima del sottocomando, nella forma esatta riportata. Scrivono file solo `findings.py add|set-status`, `dedupe-findings.py`, `practice-brief.py`, `practice-rule.py generate` (campo `rule_tested` della pratica) e `run-checks.py run --level 3 --wave W` (file dei risultati); gli altri leggono e basta. I nomi di file sono esempi. `report-check.py` di `dev-tracking` controlla il report di un task; quello di `project-reporting` (fase 1C-2) i messaggi all'utente.

| Script | Esempio | Che cosa fa |
|---|---|---|
| `skills/deterministic-checks/scripts/run-checks.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 2 --files src/a.py src/b.py` | controllo dei tipi e test collegati ai file cambiati (`checks.level2`) |
| `skills/deterministic-checks/scripts/run-checks.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 3 --wave W03 --files src/a.py src/b.py` | suite intera e scansioni (`checks.level3`); con `--wave` scrive `stato/wave/W03.tools/<nome>.json` per il gate |
| `skills/deterministic-checks/scripts/run-checks.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/deterministic-checks/scripts/run-checks.py" --root "${CLAUDE_PROJECT_DIR}" run --level 4 --target staging` | DAST, carico, SBOM e firme verso un ambiente ammesso (`checks.level4`, `--target` per ambiente); `--from-hook` è del livello 1 |
| `skills/review-protocol/scripts/findings.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/review-protocol/scripts/findings.py" --root "${CLAUDE_PROJECT_DIR}" add --file .team-memory/stato/rilievo.yaml` | aggiunge `rilievi/FND-nnnn.md` da un YAML senza `id` (`-` per stdin); scrive |
| `skills/review-protocol/scripts/findings.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/review-protocol/scripts/findings.py" --root "${CLAUDE_PROJECT_DIR}" validate .team-memory/stato/rilievo.yaml` | controlla un rilievo (YAML, voce `FND-n.md` o `-` per stdin): prova, posizione, gravità |
| `skills/review-protocol/scripts/findings.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/review-protocol/scripts/findings.py" --root "${CLAUDE_PROJECT_DIR}" list --task W01-T01 [--status open] [--wave W01]` | elenca i rilievi di un task (`--status` e `--wave` facoltativi) |
| `skills/review-protocol/scripts/findings.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/review-protocol/scripts/findings.py" --root "${CLAUDE_PROJECT_DIR}" set-status --id FND-0001 --status parked --resolution "<decisione> — <motivo>"` | cambia lo stato di un rilievo; `--resolution` obbligatoria per `parked` e `rejected`; scrive |
| `skills/review-protocol/scripts/dedupe-findings.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/review-protocol/scripts/dedupe-findings.py" --root "${CLAUDE_PROJECT_DIR}" --task W01-T01` | marca `duplicate_of` sui rilievi `open` dello stesso file e categoria a poche righe di distanza (`--task` o `--wave`, mutuamente esclusivi); scrive |
| `skills/dev-tracking/scripts/plan-drift.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/plan-drift.py" --root "${CLAUDE_PROJECT_DIR}" --task W01-T01 --base <sha> --head <sha>` | file cambiati e non dichiarati nel task (`UNDECLARED_FILE`) o dichiarati e non toccati |
| `skills/dev-tracking/scripts/report-check.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/dev-tracking/scripts/report-check.py" --root "${CLAUDE_PROJECT_DIR}" docs/waves/W01-T01.report.md` | le sei sezioni del report del task, lo `Stato` e gli scostamenti spiegati |
| `skills/induction-method/scripts/induction-notes-check.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/induction-method/scripts/induction-notes-check.py" --root "${CLAUDE_PROJECT_DIR}" docs/waves/W01-T01.report.md` | `Invariante`, `Caso base`, `Passo` e `Complessità` nella sezione `## Induzione` |
| `skills/overengineering-guardrails/scripts/guardrail-check.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/overengineering-guardrails/scripts/guardrail-check.py" --root "${CLAUDE_PROJECT_DIR}" check --diff .team-memory/stato/wave/W01-T01.diff [--expected-n 20]` | troppe nuove astrazioni, cache inutili, strutture dati proprie al posto della libreria standard |
| `skills/practice-brief/scripts/practice-brief.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/practice-brief/scripts/practice-brief.py" --root "${CLAUDE_PROJECT_DIR}" --wave W01 --lang python` | scrive `stato/wave/W01-buone-pratiche-python.md` con le pratiche del linguaggio; scrive |
| `skills/practice-brief/scripts/brief-size.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/practice-brief/scripts/brief-size.py" --root "${CLAUDE_PROJECT_DIR}" --file .team-memory/stato/wave/W01-buone-pratiche-python.md` | verifica che il brief non superi `practice_brief.max_lines` |
| `skills/review-best-practices/scripts/practice-rule.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/review-best-practices/scripts/practice-rule.py" --root "${CLAUDE_PROJECT_DIR}" generate --practice BPR-0001` | prova la regola Semgrep scritta in `rule_file` su esempio giusto e sbagliato; scrive `rule_tested` |
| `skills/review-security-sast/scripts/semgrep-adapter.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/review-security-sast/scripts/semgrep-adapter.py" --root "${CLAUDE_PROJECT_DIR}" scan --diff .team-memory/stato/wave/W01-T01.diff` | Semgrep con le sole regole locali sui file del pacchetto; risultati pronti per `findings.py add` |
| `skills/review-security-sast/scripts/gitleaks-adapter.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/review-security-sast/scripts/gitleaks-adapter.py" --root "${CLAUDE_PROJECT_DIR}" scan --diff .team-memory/stato/wave/W01-T01.diff` | gitleaks sui file del pacchetto; il segreto non compare mai nell'uscita |
| `skills/playwright-testing/scripts/pw-lint.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/playwright-testing/scripts/pw-lint.py" --root "${CLAUDE_PROJECT_DIR}" --path tests/e2e` | `FIXED_WAIT`, `FRAGILE_SELECTOR`, `NO_ASSERTION`, `MISSING_REQ_ID` nei test `*.spec.*` / `*.test.*` |
| `skills/playwright-testing/scripts/pw-trace-summary.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/playwright-testing/scripts/pw-trace-summary.py" --root "${CLAUDE_PROJECT_DIR}" --trace test-results/prova/trace.zip` | passo fallito, errori di console e richieste fallite di una traccia |
| `skills/playwright-testing/scripts/pw-run.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/playwright-testing/scripts/pw-run.py" --root "${CLAUDE_PROJECT_DIR}" [--grep REQ-0012] [--project chromium]` | esegue `npx --no-install playwright test` e normalizza il report |
| `skills/playwright-testing/scripts/pw-flaky.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/playwright-testing/scripts/pw-flaky.py" --root "${CLAUDE_PROJECT_DIR}" --tests tests/e2e/a.spec.ts,tests/e2e/b.spec.ts [--repeat 10]` | ripete i test e segnala i `FLAKY` sotto `playwright.flaky_pass_rate` |
| `skills/frontend-engineering/scripts/bundle-size.py` | `python "${CLAUDE_PLUGIN_ROOT}/skills/frontend-engineering/scripts/bundle-size.py" --root "${CLAUDE_PROJECT_DIR}" --build dist [--limit-kb 300]` | peso gzip di `.js`, `.mjs` e `.css` contro il limite |

### Script del gruppo 2A (sviluppo e qualità)

Si lanciano come gli altri, con `--root "${CLAUDE_PROJECT_DIR}"`. I codici di ognuno sono nella tabella `Script` della sua skill.

| Script | Argomenti | Cosa fa |
|---|---|---|
| `skills/api-engineering/scripts/api-impl-check.py` | `api-impl-check.py --contract C --src D --tests T` | ogni operazione ha una rotta e un test che la chiama |
| `skills/integration-engineering/scripts/contract-test.py` | `contract-test.py --contract C` | esempi del contratto OpenAPI 3.0 o 3.1 contro i loro schemi |
| `skills/integration-engineering/scripts/contract-test.py` | `contract-test.py --contract C --provider-url U` | risposte `GET` del fornitore contro il contratto |
| `skills/integration-engineering/scripts/message-schema.py` | `message-schema.py --schema S --samples D` | ogni `.json` della cartella contro un JSON Schema |
| `skills/integration-engineering/scripts/resilience-lint.py` | `resilience-lint.py --files ...` | regole Semgrep per Python, JavaScript e TypeScript |
| `skills/data-engineering/scripts/migration-safety.py` | `migration-safety.py F... [--dialect D]` | legge i file SQL e segnala ciò che perde dati, rompe il codice in uso o blocca le tabelle |
| `skills/data-engineering/scripts/migration-dryrun.py` | `migration-dryrun.py --target A` | esegue `checks.migrations.apply`, poi `checks.migrations.rollback` sull'ambiente `A` |
| `skills/security-engineering/scripts/authz-matrix.py` | `authz-matrix.py --requirements R --tests C` | confronta la matrice con le dichiarazioni `authz:` dei test |
| `skills/security-engineering/scripts/security-headers.py` | `security-headers.py --url U` | legge una pagina e giudica le intestazioni |
| `skills/cloud-platform/scripts/iam-lint.py` | `iam-lint.py --policies C --provider P` | cerca permessi troppo ampi in file JSON e YAML |
| `skills/cloud-platform/scripts/service-map.py` | `service-map.py --service S --from P --to P` | servizi equivalenti dalla tabella |
| `skills/cloud-platform/scripts/infracost-adapter.py` | `infracost-adapter.py --path C` | stima mensile del costo |
| `skills/dependency-management/scripts/deps-check.py` | `deps-check.py` | manifest, lockfile e importazioni |
| `skills/dependency-management/scripts/lock-verify.py` | `lock-verify.py` | installazione dal lockfile, senza installare |
| `skills/dependency-management/scripts/advisories.py` | `advisories.py --manifest F` | vulnerabilità note, con `osv-scanner` |
| `skills/dependency-management/scripts/license-check.py` | `license-check.py --license L --project-license P` | compatibilità delle licenze |
| `skills/dependency-management/scripts/deps-update.py` | `deps-update.py propose [--kind patch/minor/major/security]` | scrive le proposte |
| `skills/dependency-management/scripts/deps-update.py` | `deps-update.py apply --proposal F --branch B [--approval APR-n]` | applica su un ramo nuovo |
| `skills/dev-environment/scripts/env-doctor.py` | `env-doctor.py` | strumenti, versioni e server richiesti |
| `skills/dev-environment/scripts/devcontainer-build.py` | `devcontainer-build.py [--inspect]` | costruzione e avvio di prova |
| `skills/acceptance-traceability/scripts/trace-tests.py` | `trace-tests.py --requirements R --tests cartella [--results F...]` | collega requisiti, test ed esiti; restituisce i conti e `matrix_md` |
| `skills/acceptance-traceability/scripts/acceptance-report.py` | `acceptance-report.py --matrix F --tests cartella --results F... [--requirements R]` | confronta la matrice con i test; verdetto e `gaps` con i criteri di accettazione |
| `skills/dynamic-security-testing/scripts/target-guard.py` | `target-guard.py --url U` | dice se l'indirizzo è ammesso |
| `skills/dynamic-security-testing/scripts/zap-run.py` | `zap-run.py --url U --mode baseline/full [--auth F] [--approval APR-n]` | esegue ZAP e conserva il rapporto |
| `skills/dynamic-security-testing/scripts/dast-triage.py` | `dast-triage.py --report F [--task Wnn-Tnn] [--wave Wnn]` | trasforma il rapporto in rilievi |
| `skills/test-data/scripts/gen-data.py` | `gen-data.py --schema S --seed N --rows R [--edge-cases] [--out F]` | genera i dati dallo schema |
| `skills/test-data/scripts/pii-scan.py` | `pii-scan.py --path P [P...]` | cerca dati personali nei file |

Strumenti esterni facoltativi: `osv-scanner`, `semgrep`, ZAP, `infracost`, `devcontainer`. Se mancano l'esito è `not_run`, mai un successo.

## Sviluppo e qualità

**Livelli dei controlli.** `run-checks.py` ha quattro livelli: 1 (formatter e linter sul singolo file, dal hook), 2 (tipi e test collegati ai file cambiati), 3 (suite intera e scansioni del codice) e 4 (DAST, carico, SBOM e firme). Gli strumenti si dichiarano in `checks.level2.<linguaggio>`, `checks.level3` e `checks.level4` di `.team-memory/config/project.yaml`; un elenco vuoto dà `not_run` `NO_CHECKS_CONFIGURED`, mai `pass`. Livello 2: `pytest-module`, `mypy`, `tsc`, `vitest-module`. Livello 3: `pytest`, `vitest`, `osv-scanner`, `openapi-lint`, `semgrep`, `gitleaks`. Livello 4: `zap-baseline`, `k6`, `syft`, `cosign`. Con `--wave W` il livello 3 scrive `stato/wave/<W>.tools/<nome>.json`, che legge `wave-gate.py`.

```yaml
checks:
  level2:
    python: [pytest-module, mypy]
    typescript:
      - tsc
      - {name: mio-controllo, command: [mio-controllo, "{files}"]}
  level3:
    - pytest
    - semgrep
    - gitleaks
    - {name: lint-progetto, command: [make, lint, "{files}"]}
  level4: [zap-baseline, k6, syft, cosign]
  semgrep_rules: [.team-memory/config/semgrep/regole.yml]
  k6_script: tests/carico/smoke.js
  cosign:
    - {artifact: dist/app.tar.gz, signature: dist/app.tar.gz.sig, key: chiavi/cosign.pub}
environments:
  staging: https://staging.example.test
  production: https://www.example.com
dast_allowlist: [https://staging.example.test]
```

Una voce propria usa la chiave `command`, la stessa del livello 1; `cmd` è accettato come sinonimo, mai insieme a `command`. `"{files}"` diventa l'elenco dei file cambiati (al livello 3 quello di `--files`; senza `--files` l'elemento si toglie). I comandi del gate che nominano `semgrep` e `gitleaks` vanno lanciati con `--files` e i file della wave: senza `--files` danno `not_run` `NO_FILES`. Tempo massimo `AVT_CHECK_TIMEOUT_S` (300 secondi al livello 2, 1800 ai livelli 3 e 4). `osv-scanner` (livello 3), `zap-baseline`, `k6` e, se serve, `cosign` usano la rete. Il livello 4 parte solo verso un ambiente di `environments` il cui URL sta in `dast_allowlist` e che non è `production`: altrimenti `TARGET_NOT_ALLOWED` e nessuno strumento parte.

**Regole Semgrep solo locali.** Gli adattatori non usano mai il registro online. Le regole sono i file elencati in `checks.semgrep_rules` e le regole provate del catalogo (`rule_file` delle pratiche con `rule_tested: true`); senza regole Semgrep dà `not_run` `NO_RULES`.

**Adattatori SAST.** `semgrep-adapter.py scan --diff P` e `gitleaks-adapter.py scan --diff P` controllano i file aggiunti o modificati del pacchetto `P`, presi dall'albero di lavoro e copiati in una cartella temporanea (file fuori dalla radice, collegamenti, binari e oltre i tetti: `FILE_SKIPPED`). I commenti di soppressione nel codice non valgono: Semgrep gira con `--disable-nosem`, gitleaks con `--ignore-gitleaks-allow`, perché il codice in revisione non può zittire i propri rilievi. Un pacchetto i cui file sono tutti cancellati o binari dà `pass` con `NO_FILES` (avviso); se non si controlla nulla per motivi di sicurezza, `not_run` `NO_FILES`. Con `run-checks.py --level 3 --files F...` i file arrivano senza pacchetto: un percorso che non esiste è `FILE_SKIPPED` (non trovato), e il livello 3 non ha un `--diff`: una wave che ha solo cancellato file non ha nulla da passare a `--files`, quindi `semgrep` e `gitleaks` danno `not_run` `NO_FILES` e il gate resta chiuso finché il responsabile non registra una decisione esplicita di salto. Ogni risultato è un `CHECK_FAILED` con `where` `<file>:<riga>` e `findings[]` è pronto per `findings.py add`; di gitleaks si mostrano solo regola e percorso.

**Playwright.** `pw-lint.py --path P` analizza i test sotto `P`: `NO_ASSERTION` fa `fail`, nessun file da analizzare dà `not_run` `NO_TEST_FILES`. `pw-trace-summary.py --trace F` legge lo zip della traccia (fino a 200 MB; ne estrae solo i membri `*.trace` e `*.network`, al massimo 50 MB; oltre i tetti `INPUT_TOO_LARGE`) e dà `failed_step`, errori di console e richieste fallite (al massimo 50 ciascuno). `pw-run.py` esegue `npx --no-install playwright test --reporter=json` nella radice, con la configurazione del progetto e al massimo 30 minuti; `pw-flaky.py` usa `--repeat-each` (default `playwright.flaky_repeats`) e dà `FLAKY` sotto `playwright.flaky_pass_rate`. **Su Windows** `npx` è un lanciatore `.cmd` e passa da cmd.exe: un argomento (`--grep`, `--tests`) con `& | < > ^ %` si rifiuta con `ARGS_INVALID` (`error`, uscita 2) e Playwright non parte. Usa `--grep "REQ-001[23]"` invece di `REQ-0012|REQ-0013`, oppure un requisito alla volta.

**Rilievi e duplicati.** I rilievi sono `rilievi/FND-nnnn.md` nella memoria del progetto. `findings.py add --file` accetta un YAML anche fuori dalla radice (sola lettura, con tetti di dimensione); una voce già salvata si controlla solo dentro la radice. `validate` segnala `EVIDENCE_MISSING`, `LOCATION_MISSING` (`line: null` solo per categorie che finiscono in `-design`) e `SEVERITY_INVALID`. `set-status` richiede `--resolution` (`<decisione> — <motivo>`) per `parked` e `rejected`, e rifiuta i duplicati (`FINDING_IS_DUPLICATE`). `dedupe-findings.py` confronta i rilievi `open` dello stesso file e categoria con righe a distanza entro `findings.near_line_distance` (3): il più recente riceve `duplicate_of`, mai a catena.

**Brief delle buone pratiche e prova delle regole.** Il catalogo è `conoscenza/buone-pratiche/BPR-*.md` del progetto, poi `buone-pratiche/BPR-*.md` della memoria generale (vince il progetto). `practice-brief.py` scrive il brief per wave e linguaggio; le pratiche con un framework di `stack.frameworks` compaiono in ogni brief. `brief-size.py` fa `fail` `BRIEF_TOO_LONG` oltre `practice_brief.max_lines`. `practice-rule.py generate --practice BPR-n` non scrive la regola: la scrive l'agente in `rule_file`, lo script la prova su `example_good` (0 risultati) e `example_bad` (almeno 1) e registra `rule_tested: true|false`. Una regola che non si legge è un test fallito (`RULE_INVALID`, `rule_tested: false`); `check: judgment` o `rule_file` assente dà `RULE_NOT_APPLICABLE`.

**Peso del bundle.** `bundle-size.py --build D` somma i byte gzip di `.js`, `.mjs` e `.css` sotto `D` e li confronta con `--limit-kb` o `frontend.bundle_max_kb` (300): oltre, `BUNDLE_TOO_LARGE` con i 10 file più pesanti; cartella assente, `BUILD_NOT_FOUND`.

**Percorsi fuori dalla radice.** In questi script ogni file o cartella di input fuori dalla radice, anche dato con un percorso assoluto, dà `fail` `INPUT_OUTSIDE_ROOT`, e un collegamento in un tratto del percorso `INPUT_UNREADABLE`: `guardrail-check.py --diff`, `induction-notes-check.py`, `semgrep-adapter.py` e `gitleaks-adapter.py --diff`, `report-check.py`, `findings.py validate` di una voce `.md`, `brief-size.py`, gli script Playwright e `bundle-size.py`. L'unica eccezione è il YAML di `findings.py add --file` (e `validate` di un YAML), letto in sola lettura con tetti di dimensione. Un pacchetto di revisione tenuto fuori dal progetto va copiato prima sotto `stato/`.

## Requisiti, architettura e wave

**Documento dei requisiti.** `.team-memory/progetto/requisiti/requisiti.md` (versioni precedenti in `requisiti/versioni/vN.md`; modello in `skills/requirements-elicitation/references/template-requisiti.md`). Ha nove sezioni `## ` in quest'ordine: Obiettivi e misure di successo, Utenti e attori, Scenari, Requisiti funzionali, Requisiti non funzionali, Vincoli, Fuori ambito, Glossario, Domande aperte. Ogni requisito è un titolo `### REQ-nnnn — titolo` (i `NFR-nnnn` stanno sotto Requisiti non funzionali) seguito da campi `- **Etichetta:** valore`; sono accettati anche titoli con l'ID in grassetto, mentre altri livelli di titolo danno `ID_FORMAT`. Il campo facoltativo `Interfaccia` (`API`, `UI`, `nessuna`) dice a `api-trace.py` quali requisiti devono avere un endpoint. Uno stato come `rimosso — motivo` vale `rimosso`: il requisito resta definito ma non è più attivo. Gli ID si prendono da `req-id.py next`, che non collide mai con quelli scritti a mano.

**Convenzione del corsivo.** I termini di dominio si scrivono in corsivo (`*ordine*` o `_ordine_`, senza spazi subito dentro i delimitatori, come in CommonMark) e devono stare nel Glossario: `req-refs.py` segnala `UNDEFINED_TERM` per gli altri. Il codice in linea è escluso da `UNDEFINED_TERM` e `UNDEFINED_ID`.

**Controlli sui requisiti.** `req-lint.py` non guarda mai `Priorità`, titoli, Glossario, Fuori ambito e Domande aperte. `req-dup.py` stampa al massimo 100 coppie e il totale in `pairs_total`.

**Modello C4.** `arch-model-validate.py` e `trace-matrix.py` leggono due formati dall'estensione: Mermaid C4 (`.mmd`, con `C4Context`, `C4Container` o `C4Component` come prima riga) e Structurizr DSL (`.dsl`, commenti `#` e `//` solo a inizio riga, blocchi `views`, `styles`, `configuration` e `properties` saltati). Gli ID `REQ-nnnn` e `NFR-nnnn` scritti nell'etichetta, nella descrizione o nei tag di un elemento lo collegano ai requisiti; `trace-matrix.py` segnala `REQ_UNCOVERED` e `COMPONENT_ORPHAN`.

**ADR e sostituzione.** `adr.py new` crea l'ADR `proposed` con le quattro sezioni Contesto, Decisione, Alternative considerate, Conseguenze. `adr.py activate ADR-n --approval APR-m` lo rende `active` dopo una risposta positiva dell'utente (`APPROVAL_PENDING`, `APPROVAL_NEGATIVE` altrimenti). `adr.py supersede ADR-n --by ADR-m` rende `superseded` il vecchio ADR (`superseded_by`) e scrive `supersedes` nel nuovo, che deve essere ancora `proposed`: un ADR approvato non si modifica (`ADR_ACTIVE_IMMUTABLE`). `options-score.py` calcola soltanto i punteggi: la scelta tra le alternative non è sua.

**Contratti OpenAPI e motori facoltativi.** `openapi-lint.py` e `api-breaking.py` usano di norma le regole interne (`--engine auto`, predefinito, e `internal`). Spectral e oasdiff partono soltanto con `--engine spectral` o `--engine oasdiff` espliciti e, se non installati, danno `not_run` `TOOL_NOT_FOUND`. Quando partono usano le regole Spectral spedite con il plugin, una cartella di lavoro temporanea e una copia JSON canonica del contratto (mai il file dell'utente, con tetto di dimensione); un contratto con un `$ref` non locale non li fa partire (`not_run` `EXTERNAL_REF_PRESENT`). I test non richiedono nessuno dei due strumenti. In `api-breaking.py` una modifica dentro la destinazione di un `$ref` locale è riportata una volta sotto quel `$ref`, e ogni operazione riceve un puntatore `SCHEMA_CHANGED` per ogni schema condiviso che usa direttamente (con la direzione richiesta o risposta); l'uscita ha al massimo 1000 voci più un riepilogo con `changes_total`, e nomi ed etichette sono tagliati a 200 caratteri.

**Wave.** `wave-validate.py` legge `docs/waves/wave-*.md` (cartella predefinita) e controlla grafo delle dipendenze, file in conflitto nella stessa wave, interfacce `Usa`/`Produce`, copertura dei requisiti approvati, test e controllo di uscita. `wave-graph.py` e `wave-size.py` richiedono `--waves`. `wave-size.py` misura il rapporto righe di piano / righe di codice solo per i file che esistono già: finché il codice non c'è dà `not_run` `CODE_NOT_AVAILABLE`, e il controllo si ripete dopo l'implementazione.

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

`flow-profile.py init` crea `.team-memory/config/` con `project.yaml`, `profiles.yaml` e `routing.yaml` (copiati da `skills/orchestrate-flow/templates/`) e `models.yaml` (generato dai valori predefiniti della libreria). Non sovrascrive mai un file esistente: lo lascia e lo segnala con `CONFIG_EXISTS` (`warning`). Dopo un aggiornamento del plugin le regole nuove di `routing.yaml` e `profiles.yaml` non arrivano da sole: confronta i tuoi file con i modelli. Un flusso che nel tuo `profiles.yaml` manca del tutto (per esempio `release`) si legge dal modello del plugin. In `project.yaml` il campo `name` è il nome della cartella del progetto in kebab-case; `stack` e `checks` restano vuoti e vanno completati (da `DevEnvironment` o dall'utente).

`flow-profile.py <flusso> [--fact nome=valore] [--record]` valuta le condizioni `when` dei passi. `<nome>` è un percorso puntato di `project.yaml` (`stack.cloud`) oppure un fatto di esecuzione: `wave`, `smoke_tests_requested`, `architecture_changed`, `browser_tests_requested`. Un fatto si fornisce con `--fact nome=valore` (ripetibile); se non è fornito, la condizione resta `runtime` e la valuta l'`EngineeringManager`. Un nome sconosciuto o un'espressione fuori grammatica dà `CONDITION_INVALID`.

### Script del gruppo 2C (contesto, prodotto, architettura, supervisione)

Si lanciano come gli altri, con `--root "${CLAUDE_PROJECT_DIR}"`. I codici di ognuno sono nella tabella `Script` della sua skill.

| Script | Argomenti | Cosa fa |
|---|---|---|
| `skills/mail-analysis/scripts/mail-ingest.py` | `<cartella> [--since D] [--until D]` | legge una cartella di posta salvata, senza modificarla |
| `skills/mail-analysis/scripts/mail-thread.py` | `--input <messaggi.jsonl>` | ricostruisce le conversazioni |
| `skills/mail-analysis/scripts/mail-clean.py` | `--input <messaggi.jsonl>` | separa il testo nuovo da citazioni e firme |
| `skills/mail-analysis/scripts/mail-items.py` | `--input <messaggi.jsonl> --thread T-0001` | frasi che possono essere punti aperti |
| `skills/mail-analysis/scripts/mail-summary-draft.py` | `--input <messaggi.jsonl>` | scrive il riepilogo da punti e note |
| `skills/mail-analysis/scripts/mail-summary-check.py` | `<riepilogo.md>` | ricalcola il riepilogo e verifica le citazioni |
| `skills/external-knowledge/scripts/registry-check.py` | `--ecosystem pypi --package requests [--public]` | ultima versione stabile; **usa la rete** |
| `skills/external-knowledge/scripts/staleness.py` | `[--max-age-days 90]` | voci di conoscenza scadute o senza data |
| `skills/technology-advisory/scripts/eol-check.py` | `--product python --version 3.10` | fine del supporto; **usa la rete** |
| `skills/risk-register/scripts/risk.py` | `score --id RSK-0001 \| top \| stale` | punteggio, rischi alti, revisioni scadute |
| `skills/ux-design/scripts/flow-check.py` | `--requirements <requisiti.md> --flows <flussi.md>` | ogni requisito con interfaccia ha un flusso |
| `skills/prototyping/scripts/proto-smoke.py` | `--path prototipi/<nome> [--url U]` | il prototipo risponde ed è etichettato; solo su questo computer |
| `skills/prototyping/scripts/feedback.py` | `add --req REQ-0001 --text "<testo>" \| list` | commenti sul prototipo |
| `skills/feature-research/scripts/feature-inventory.py` | `[--src src]` | funzioni riconosciute nel codice, con file e riga |
| `skills/feature-research/scripts/feature-gap.py` | `--requirements <requisiti.md> [--src src]` | differenze tra codice, requisiti e matrice |
| `skills/domain-modeling/scripts/domain-check.py` | `--model <modello.md> --glossary <requisiti.md>` | chiavi, relazioni, termini, invarianti |
| `skills/domain-modeling/scripts/ddl-compile.py` | `<schema.sql> [--engine sqlite\|postgres]` | crea lo schema in un database usa e getta |
| `skills/threat-modeling/scripts/threat-coverage.py` | `check <modello-minacce.md>` | ogni elemento valutato, ogni minaccia trattata |
| `skills/iac-architecture/scripts/iac-structure-check.py` | `--path iac` | struttura dei file Terraform, senza eseguirli |
| `skills/oversight/scripts/oversight-audit.py` | `--wave W01 \| --phase architettura [--record]` | controllo indipendente delle regole del team |
| `skills/oversight/scripts/anomaly-check.py` | `[--wave W01]` | anomalie nel lavoro degli agenti |
| `skills/oversight/scripts/flow-halt.py` | `set \| status \| clear --approval APR-0001` | ferma il flusso, dice perché, lo sblocca con un sì dell'utente |

### Script del gruppo 2D (rilascio e operazioni)

Codici e limiti di ognuno sono nella sua skill. Nessuno rilascia, applica infrastruttura o cambia un ambiente, salvo `load-test.py` e `restore-drill.py`, che lavorano solo su `staging`.

| Script | Argomenti | Cosa fa |
|---|---|---|
| `skills/ci-pipeline/scripts/pipeline-lint.py` | `--path <file o cartella>` | forma della pipeline; per GitHub usa `actionlint` |
| `skills/ci-pipeline/scripts/secret-refs.py` | `--path <file o cartella> [--docs docs/segreti.md]` | segreti in chiaro o non documentati, produzione senza approvazione |
| `skills/ci-pipeline/scripts/pipeline-dryrun.py` | `--path <file o cartella>` | prova a secco della piattaforma, se dichiarata nel progetto |
| `skills/containers-k8s/scripts/manifest-lint.py` | `--path <file o cartella> [--values f]` | Dockerfile, chart e manifest con gli strumenti presenti |
| `skills/containers-k8s/scripts/k8s-policy.py` | `--manifests <file o cartella>` | utente, limiti, controlli di salute, privilegi, etichette |
| `skills/infrastructure-as-code/scripts/terraform-run.py` | `validate --env E \| plan --env E [--approval APR] [--save]` | controlla e pianifica, non applica mai; **esegue i provider** |
| `skills/infrastructure-as-code/scripts/drift.py` | `--env E [--approval APR]` | differenze tra codice e risorse vere |
| `skills/finops/scripts/cost-diff.py` | `--before a.json --after b.json` | differenza tra due stime di Infracost |
| `skills/supply-chain/scripts/sbom.py` | `--artifact A [--platform P] [--version V]` | elenco dei componenti, con syft |
| `skills/supply-chain/scripts/sbom-scan.py` | `--sbom S [--artifact A --version V]` | vulnerabilità note, con osv-scanner 2; **usa la rete** |
| `skills/supply-chain/scripts/signature.py` | `verify --artifact A --identity I --issuer U [--bundle B]` | firma, con cosign |
| `skills/release-gate/scripts/release-checklist.py` | `check --env E --version V --artifact A [--approval APR]` | che cosa manca per rilasciare; dà la riga da approvare |
| `skills/release-gate/scripts/release-record.py` | `start … \| finish --result ok` | ripete la checklist e registra il rilascio |
| `skills/deployment-strategy/scripts/health-check.py` | `--env E [--endpoints f]` | percorsi di salute dichiarati, solo in lettura |
| `skills/deployment-strategy/scripts/canary-analysis.py` | `--baseline a.json --canary b.json` | confronta le misure delle due versioni |
| `skills/deployment-strategy/scripts/rollback-plan-check.py` | `--plan <piano.md> --artifact A` | piano di ritorno completo e provato in staging |
| `skills/observability-sre/scripts/slo-calc.py` | `--slo <file> --metrics <file>` | obiettivi di servizio e margine di errore rimasto |
| `skills/observability-sre/scripts/alert-rules.py` | `--rules <file o cartella>` | regole di Prometheus, con un runbook ciascuna |
| `skills/observability-sre/scripts/load-test.py` | `--script <k6.js> --env staging --thresholds <file>` | prova di carico contro gli NFR |
| `skills/observability-sre/scripts/restore-drill.py` | `--backup B --env staging` | prova di ripristino con il comando del progetto |
| `skills/incident-response/scripts/timeline.py` | `--logs <cartella> --from D --to D` | cronologia unica da log diversi, senza segreti |
| `skills/incident-response/scripts/postmortem-check.py` | `<postmortem.md>` | sezioni, fonti, azioni con responsabile e data |
| `skills/support-triage/scripts/triage-rules.py` | `--reports <file> --rules <file>` | priorità delle segnalazioni con regole dichiarate |
| `skills/support-triage/scripts/dedupe.py` | `--reports <file> [--threshold N]` | propone i doppioni, non li unisce |
| `skills/technical-writing/scripts/docs-lint.py` | `--path <cartella>` | collegamenti, titoli e segreti nella documentazione |
| `skills/technical-writing/scripts/doc-coverage.py` | `--requirements <file> --docs <cartella>` | requisiti visibili all'utente senza documentazione |

**Mai provati dal vivo** nello sviluppo del plugin (solo con programmi finti che ne imitano l'uscita): syft, osv-scanner, cosign, promtool, k6, infracost, actionlint, hadolint, kubeconform, helm, glab, markdownlint-cli2, tflint, checkov, conftest. Dal vivo sono stati usati `terraform` 1.9.8 e `kubectl`.

### Script del gruppo 2E (porting)

Codici e limiti di ognuno sono nella sua skill. Nessuno si collega a un database o usa la rete; `diff-harness.py` avvia i programmi del progetto. Si leggono codice Python, JavaScript e TypeScript: ogni altro linguaggio è dichiarato non letto (`not_run`).

| Script | Argomenti | Cosa fa |
|---|---|---|
| `skills/porting-plan/scripts/module-order.py` | `--path <cartella-sorgente>` | ordine di porting dei moduli, con i cicli come gruppo |
| `skills/code-porting/scripts/port-map.py` | `--source V --target N [--renames f.yaml]` | nomi pubblici del vecchio senza corrispondente nel nuovo |
| `skills/code-porting/scripts/api-surface-diff.py` | `--old V --new N` | firme o contratti OpenAPI cambiati |
| `skills/platform-porting/scripts/platform-scan.py` | `--path P --targets linux,windows,macos` | codice legato a un sistema o a un'architettura |
| `skills/database-porting/scripts/sql-dialect-scan.py` | `--path P --dialect D [--converted]` | costrutti SQL da convertire per PostgreSQL |
| `skills/database-porting/scripts/schema-diff.py` | `--source a.sql --target b.sql --type-map tipi.yaml` | tabelle, colonne, tipi e vincoli persi |
| `skills/database-porting/scripts/data-verify.py` | `--source V --target N --tables t1,t2 [--key T=COL] [--null M]` | righe, impronte e campioni dei dati copiati, da CSV o SQLite |
| `skills/port-equivalence/scripts/input-capture.py` | `--source registrazione.jsonl --out <cartella>` | casi di prova da ingressi registrati, senza dati personali né segreti |
| `skills/port-equivalence/scripts/diff-harness.py` | `--module M --inputs <cartella> [--normalize regole.yaml]` | esegue vecchio e nuovo sugli stessi casi; **esegue i comandi di `porting.modules`** |
| `skills/port-equivalence/scripts/diff-report.py` | `--results <file> [--classification .team-memory/stato/porting/<modulo>.classi.yaml]` | esito finale con le differenze classificate e accettate |

**Mai provati dal vivo:** le schede di conversione verso PostgreSQL (nessun motore di database disponibile durante lo sviluppo) e i riferimenti per Go, Kotlin, COBOL e VB6.

### Script del gruppo 2F (specialisti)

Codici, formati e limiti di ognuno sono nella sua skill.

| Script | Argomenti | Cosa fa |
|---|---|---|
| `skills/ai-integration/scripts/eval-run.py` | `--set <nome> [--dry-run]` | prova un componente AI sui casi del progetto; **avvia il suo comando e può spendere**, entro i tetti di `ai` in `project.yaml` |
| `skills/ml-engineering/scripts/data-contract.py` | `--data f.csv --contract c.yaml` | righe che non rispettano il contratto dei dati |
| `skills/ml-engineering/scripts/leakage-check.py` | `--train a.csv --test b.csv --target COL [--key] [--group] [--time]` | esempi, gruppi o date in comune, colonne che danno già il risultato |
| `skills/ml-engineering/scripts/eval-offline.py` | `--predictions a.csv --baseline b.csv --metrics m.yaml [--repeat c.csv]` | soglie fissate prima, confronto con la soluzione semplice, riproducibilità |
| `skills/product-analytics/scripts/event-schema.py` | `--plan piano.yaml [--events e.jsonl]` | piano degli eventi, ed eventi registrati confrontati con il piano |
| `skills/product-analytics/scripts/sample-size.py` | `--metric proportion\|mean --baseline N --mde N [...]` | dimensione e durata di un esperimento A/B |
| `skills/bi-reporting/scripts/data-tests.py` | `--data <file o cartella> --tests prove.yaml [--null M]` | valori assenti, chiavi ripetute, relazioni rotte |
| `skills/bi-reporting/scripts/totals-reconcile.py` | `--model A --source B --metrics m.yaml [...]` | totali del modello analitico confrontati con la fonte |
| `skills/embedded-iot/scripts/mem-budget.py` | `--map f.map [--limit REGIONE=N] [--reserve REGIONE=BYTE]` | memoria usata per regione, dal file di GNU ld |
| `skills/desktop-engineering/scripts/signature-check.py` | `--file <programma>` | firma presente, valida e del firmatario atteso |
| `skills/desktop-engineering/scripts/installer-test.py` | nessuno | installa, verifica, aggiorna e disinstalla; **solo in CI o in una macchina usa e getta**: lanciato da un agente controlla solo la configurazione |
| `skills/web-performance-seo/scripts/cwv-check.py` | `--measures f.yaml \| --lighthouse r.json --page P` | Core Web Vitals delle pagine critiche, da misure già fatte |
| `skills/web-performance-seo/scripts/structured-data-check.py` | `--file pagina.html` | dati strutturati JSON-LD |
| `skills/on-prem-infrastructure/scripts/config-check.py` | `lint\|check --tool ansible\|dsc --env E [--approval APR]` | forma e prova delle configurazioni; **`check` si collega ai server e vuole sempre un sì** |
| `skills/on-prem-infrastructure/scripts/cert-check.py` | `--file f.pem \| --env E [--name H] [--ca F] [--days N]` | scadenza, nome e catena di un certificato |
| `skills/on-prem-infrastructure/scripts/ports-check.py` | `--expected p.yaml --scan F --format nmap\|ss\|windows [--host H]` | porte attese contro un rilievo già fatto; non fa scansioni |

**Mai provati dal vivo:** fornitori di AI veri, Ansible e `ansible-lint`, DSC su un server raggiungibile, nmap e `ss` veri, firme su macOS, installer veri e Windows Sandbox, il file di un linker GNU vero (il formato viene dalla documentazione).

## Variabili d'ambiente

- `AVT_PROJECT_ROOT`: radice del progetto, usata se manca `--root`.
- `AVT_GENERAL_MEMORY`: cartella della memoria generale; se assente `~/.claude/team-memory`.
- `AVT_DISPOSABLE`: `1` dichiara che la macchina è usa e getta. Serve a `installer-test.py`; la impostano la CI o la sandbox, non impostarla sul tuo computer.
- `AVT_NOW`: orario corrente ISO 8601 con fuso (es. `2026-10-17T10:00:00+02:00`); se impostata sostituisce l'orologio, utile nei test.

## Agenti, skill e comandi

### Agenti (91)

- **Manager**: `engineering-manager` (sessione principale, coordina il team), `project-reporter`, `team-evaluator`. Indipendente dal manager: `oversight-monitor`.
- **Contesto e conoscenza**: `context-knowledge`, `document-ingestion`, `document-synthesis`, `decision-scribe`, `lessons-learned`, `mail-archive-analyst`, `knowledge-curator`, `risk-register`.
- **Prodotto**: `product-lead`, `requirements-elicitation`, `requirements-quality`, `ux-design`, `prototyping`, `feature-research`.
- **Architettura**: `architecture-lead`, `architecture-modeling`, `api-design`, `devils-advocate`, `domain-modeling`, `threat-modeling`, `technology-advisor`, `iac-architect`.
- **Sviluppo**: `development-lead`, `wave-planner`, `backend-engineer`, `frontend-engineer`, `api-engineer`, `mobile-engineer`, `data-engineer`, `integration-engineer`, `security-engineer`, `cloud-platform-engineer`, `dependency-manager`, `dev-environment`.
- **Rilascio e operazioni**: `delivery-lead`, `ci-pipeline-engineer`, `infrastructure-provisioning`, `container-orchestration`, `supply-chain-security`, `deployment-orchestrator`, `observability-sre`, `cloud-cost-finops`, `incident-response`, `support-triage`, `technical-writer`.
- **Porting**: `porting-lead`, `code-porting`, `platform-porting`, `database-porting`, `port-equivalence-verifier`.
- **Specialisti condizionali**: `ai-integration`, `ml-engineer`, `embedded-iot`, `desktop-engineer`, `web-performance-seo`, `product-analytics`, `bi-reporting`, `on-prem-infrastructure`.
- **Qualità e revisori del nucleo**: `quality-lead`, `playwright-test`, `e2e-quality`, `acceptance-traceability`, `dynamic-security-testing`, `test-data`, `best-practice-idiomatic`, `testing-regression`, `security-sast`, `refactoring-synthesizer`, `model-budget-meta`.
- **Revisori del gruppo 2B**: `induction-algorithmic`, `resource-concurrency`, `performance-profiling`, `language-interoperability`, `legacy-modernization`, `architecture-design-pattern`, `doc-api-contract`, `integration-dependencies`, `knowledge-security`, `data-encoding-format`, `database-optimizer`, `compliance-regulatory`, `accessibility-ux`, `localization`, `cicd-release`, `pr-git-ops`, `git-branch-conflict`, `debugging-rca`.

I cinque revisori `best-practice-idiomatic`, `testing-regression`, `security-sast`, `refactoring-synthesizer` e `model-budget-meta` passeranno al plugin `agentic-virtual-team-review` nella fase 4.

### Skill (110)

`acceptance-traceability`, `ai-integration`, `api-design`, `api-engineering`, `architecture-design`, `backend-engineering`, `bi-reporting`, `branch-conflicts`, `budget-control`, `ci-pipeline`, `cloud-platform`, `code-porting`, `containers-k8s`, `context-intake`, `context-pack`, `contract-first`, `coordination-board`, `data-engineering`, `database-porting`, `decision-journal`, `dependency-management`, `deployment-strategy`, `desktop-engineering`, `deterministic-checks`, `dev-environment`, `dev-tracking`, `devils-advocate`, `doc-api-sync`, `document-ingestion`, `document-synthesis`, `domain-modeling`, `dynamic-security-testing`, `e2e-integration-testing`, `embedded-iot`, `external-knowledge`, `feature-research`, `finops`, `frontend-engineering`, `frontend-libraries`, `iac-architecture`, `incident-response`, `induction-method`, `infrastructure-as-code`, `integration-engineering`, `lead-planning`, `lessons-learned`, `mail-analysis`, `mcp-usage`, `ml-engineering`, `mobile-engineering`, `observability-sre`, `on-prem-infrastructure`, `orchestrate-flow`, `overengineering-guardrails`, `oversight`, `patch-synthesis`, `platform-porting`, `playwright-testing`, `port-equivalence`, `porting-plan`, `pr-gitops`, `practice-brief`, `product-analytics`, `project-reporting`, `prototyping`, `regression-testing`, `release-gate`, `requirements-elicitation`, `requirements-gate`, `requirements-quality`, `review-accessibility`, `review-algorithms`, `review-architecture`, `review-best-practices`, `review-cicd`, `review-compliance`, `review-concurrency`, `review-data-encoding`, `review-database`, `review-integrations`, `review-interop`, `review-known-vulnerabilities`, `review-legacy`, `review-localization`, `review-performance`, `review-protocol`, `review-security-sast`, `reviewer-routing`, `risk-register`, `root-cause-analysis`, `rulings`, `security-engineering`, `supply-chain`, `support-triage`, `tdd-cycle`, `team-evaluation`, `team-protocol`, `team-scheduler`, `technical-writing`, `technology-advisory`, `test-data`, `threat-modeling`, `untrusted-content`, `user-checkpoint`, `ux-design`, `wave-execution`, `wave-exit-gate`, `wave-planning`, `web-performance-seo`, `web-research-policy`.

### Comandi (15)

Completi (10): `/agentic-virtual-team:new-project [descrizione]`, `feature <funzionalità>`, `fix <bug>`, `review [percorso, ramo o PR]`, `release <versione>`, `port <che cosa e dove>`, `ingest-docs <file o cartelle>`, `mail <cartella di posta salvata>`, `status`, `resume`.

`flow-profile.py` e `phase-gate.py` sono disponibili (piano 1C-1): `flow-profile.py` restituisce il profilo del flusso, `phase-gate.py` l'esito del gate di ogni fase. Nessun gate viene mai trattato come superato se lo script non lo dice.

Segnaposto (5, `disable-model-invocation: true`, rispondono con un messaggio fisso "non ancora disponibile"): `studio`, `business`, `browser`, `calibrate` (auto-ricalibrazione), `local-mode` (piano 1E). Gli agenti dei flussi che il nucleo non contiene vengono dichiarati all'utente e saltati.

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

Nessuno: gli script citati dalle skill esistono tutti. `tests/pending-scripts.yaml` resta come elenco vuoto: una riga si aggiunge solo per uno script citato e non ancora realizzato, e si toglie quando esiste.
