# Agentic Virtual Team — Fase 2C: contesto, prodotto, architettura, supervisione

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire gli 11 agenti mancanti di contesto, prodotto, architettura e supervisione, con 12 skill e 21 script nuovi; il plugin passa da 56 a 67 agenti su 99 e il comando `mail` diventa completo.

**Architecture:** scheda in `agents/`, metodo in `skills/<skill>/SKILL.md`, logica in `lib/avt`, script sottili in `skills/<skill>/scripts/`. Si riusano gli script esistenti (`license-check.py`, `advisories.py`, `contrast.py`, `bundle-size.py`, `cite-check.py`, `research-log.py`, `injection-scan.py`).

**Tech Stack:** Python ≥ 3.10, PyYAML, pytest. Facoltativi: `extract-msg` (`.msg`), `readpst` (`.pst`), `terraform`/`tofu`, `tflint`, `conftest`, Docker.

**Spec:** `docs/specs/agentic-virtual-team/01-manager.md` §5; `02-contesto-conoscenza.md` §2.4, §2.5, §2.10, §4.5, §4.6, §4.11; `03-prodotto-requisiti-business.md` §2.3, §2.4, §4.3, §4.4, §6; `04-architettura.md` §2.2, §2.4, §2.5, §3.2, §3.4, §3.5, §4; `00-formati-e-configurazione.md` §3.4, §3.11, §7, §16.

## Global Constraints

- Contratto degli script 00 §7: un solo JSON su stdout, stati `pass|fail|error|not_run`, uscite `0|1|2|3`. Strumento, rete o formato mancante è `not_run`, mai `pass`.
- Ciò che uno script non riconosce con certezza lo dichiara. Regole poche e severe: niente elenchi di eccezioni.
- Frontmatter degli agenti identico alla specifica. Corpo e skill con le sezioni dei modelli già costruiti.
- Ingressi ostili: tempo lineare, tetti espliciti, percorsi dentro la radice, testo ripulito prima di stamparlo.
- Nessun agente chiama un server MCP da solo: chiede "tramite il manager".
- Non si cita uno script, una skill o un agente che non esiste senza dirlo.
- Nessun agente costruttore fa commit o tocca `docs/`.

## Decisioni di questo piano

- **P1 — Posta, sola lettura.** `mail-ingest.py` legge `.eml`, `.mbox`, `.emlx` con la libreria standard, `.xml` con una mappatura dichiarata, `.msg` solo se `extract-msg` è installato (`LIB_MISSING`), `.pst`/`.ost` solo con `readpst` (`PST_TOOL_MISSING`). Un formato non leggibile rende l'esito `not_run` per quei file, elencati; gli altri si analizzano. Nessuna rete, nessun allegato aperto o eseguito, XML senza DTD né entità. L'archivio originale non si modifica mai.
- **P2 — Aperto e chiuso** li decide il modello; `mail-summary-check.py` pretende la citazione del messaggio che apre e di quello che chiude, e che esistano in `messaggi.jsonl`.
- **P3 — Rete.** `registry-check.py` (PyPI, npm, crates.io, Go proxy, NuGet, Maven Central) ed `eol-check.py` (endoflife.date) mandano solo ecosistema, nome pubblico del pacchetto o prodotto. Solo HTTPS verso host fissi nel codice, senza redirect verso altri host, con tetto di tempo e di byte. Un nome non trovato è `not_run` con il motivo, mai "aggiornato". Un pacchetto che il progetto dichiara da un registro privato non si interroga.
- **P4 — `staleness.py`** confronta `checked`/`expires` delle voci `KNW` con `clock.now()`; una voce senza data è scaduta. Le modifiche alla conoscenza generale restano proposte finché l'utente non approva.
- **P5 — `risk.py`**: punteggio = probabilità × impatto (1-5). La soglia viene dalla configurazione se già prevista in 00, altrimenti 12. Un rischio senza responsabile, piano B o data di revisione è un errore.
- **P6 — `proto-smoke.py` non esegue comandi del prototipo.** Serve la cartella come sito statico su `127.0.0.1` e porta libera, oppure interroga `--url` solo se è `localhost`, `127.0.0.1` o `[::1]`. Controlla risposta ed etichetta "PROTOTIPO" visibile.
- **P7 — `feature-inventory.py`** riusa `avt.routes`, `avt.repoindex` e l'indice del codice; elenca con file e riga e dichiara i linguaggi non coperti. `feature-gap.py` confronta solo per identificativo o nome dichiarato, senza somiglianze inventate. `idea-log.py` e la skill `ideation` arrivano con il gruppo business: qui si dice che mancano.
- **P8 — `ddl-compile.py`** con SQLite in memoria e un *authorizer* che nega `ATTACH`, `PRAGMA` di scrittura, estensioni e funzioni sui file. `--engine postgres` senza un motore disponibile dà `ENGINE_NOT_AVAILABLE` (`not_run`). Con SQLite l'esito dice che i tipi non sono verificati per PostgreSQL.
- **P9 — `domain-check.py` e `threat-coverage.py`** leggono un formato Markdown fisso, definito nella skill con un esempio completo che è anche un test. Ciò che non rientra nel formato è un errore.
- **P10 — `iac-structure-check.py`** legge HCL con un lettore lessicale semplice (stringhe, commenti, heredoc, blocchi). Un file che non sa leggere, JSON o altri strumenti danno `not_run`. Regole: provider e moduli con versione fissata, `backend` remoto con cifratura e blocco, ambienti separati, etichette obbligatorie, nessun segreto letterale. Non esegue `init`, `plan` o `apply`.
- **P11 — Supervisione.** `oversight-audit.py` e `anomaly-check.py` leggono solo file di stato e registri; una regola che non si può valutare per dati mancanti compare come "non valutata" (`not_run`), non come rispettata. L'unica scrittura è in `stato/supervisione/` tramite gli script. `flow-halt.py clear` pretende l'ID di un'approvazione `action` positiva dell'utente con la riga `flow resume: <codice del fermo>`, verificata con `approvals.missing_lines`, e lo esegue solo il comando `resume`.
- **P12 — Avvio di `OversightMonitor`.** Il manager lo avvia alla chiusura di fase e wave e sugli eventi critici; `phase-gate.py` segnala `AUDIT_MISSING` (avviso) se manca l'audit della wave appena chiusa. L'avvio davvero automatico dallo scheduler non è possibile, perché gli script non avviano agenti: si dichiara in specifica.
- **P13 — Collegamento.** Gli 11 agenti perdono "(non nel nucleo)". Gli esempi di agente mancante in `orchestrate-flow` e `rulings` passano ad agenti ancora assenti.

## Review Focus

1. Posta con fusi orari assenti, codifiche sbagliate, `Message-ID` duplicati o ciclici, `.mbox` da centinaia di MB: esito chiaro e tempo lineare.
2. Testo ostile in email e pagine web che chiede di inviare, cancellare o approvare: resta un dato e si segnala.
3. Rete assente: nessuno script dichiara "aggiornato" o "supportato".
4. Un fermo del flusso tolto senza una risposta vera dell'utente.
5. Un modello di minacce o di dominio quasi giusto (colonna mancante, nome con maiuscole diverse): errore con la riga, non `pass`.

---

### Task 1: Posta

**Agente e skill:** `MailArchiveAnalyst` (`mail-analysis`); comando `skills/mail` completo.
**Files:** `lib/avt/mailbox.py`, `lib/avt/mailthread.py`, `lib/avt/mailsummary.py`; `skills/mail-analysis/scripts/{mail-ingest,mail-thread,mail-clean,mail-items,mail-summary-check}.py`; `skills/mail-analysis/mappings/*.yaml`; `tests/test_mail_{ingest,thread,summary}.py`.
**Produces:** formati di 00 §16.

- [ ] Test che falliscono: ogni formato; thread per `References`, per indice Outlook e per euristica con `confidence` < 1; ciclo di riferimenti; duplicati; inoltro con messaggio interno; punto chiuso senza messaggio che chiude; XML con entità.
- [ ] Implementazione (P1, P2), skill, agente, comando.

### Task 2: Conoscenza, tecnologie, rischi

**Agenti e skill:** `KnowledgeCurator` (`external-knowledge`), `TechnologyAdvisor` (`technology-advisory`), `RiskRegister` (`risk-register`).
**Files:** `lib/avt/{registries,eol,staleness,risks}.py`; `skills/external-knowledge/scripts/{registry-check,staleness}.py`, `skills/technology-advisory/scripts/eol-check.py`, `skills/risk-register/scripts/risk.py`; `tests/test_{registries,eol,staleness,risks}.py`.

- [ ] Test che falliscono: risposte finte valide, vuote, enormi, con redirect verso altro host; pacchetto inesistente; versione solo pre-release; date assenti; punteggi fuori scala.
- [ ] Implementazione (P3-P5), skill, agenti.

### Task 3: Prodotto

**Agenti e skill:** `UXDesign` (`ux-design`, `frontend-libraries`), `Prototyping` (`prototyping`), `FeatureResearch` (`feature-research`).
**Files:** `lib/avt/{uxflows,prototype,features}.py`; `skills/ux-design/scripts/flow-check.py`, `skills/prototyping/scripts/{proto-smoke,feedback}.py`, `skills/feature-research/scripts/{feature-inventory,feature-gap}.py`; `tests/test_{uxflows,prototype,features}.py`.

- [ ] Test che falliscono: requisito senza flusso, schermata non definita, prototipo senza etichetta, `--url` esterno rifiutato, requisito inesistente, funzione presente e non richiesta.
- [ ] Implementazione (P6, P7), skill, agenti.

### Task 4: Architettura

**Agenti e skill:** `DomainModeling` (`domain-modeling`), `ThreatModeling` (`threat-modeling`), `IaCArchitect` (`iac-architecture`).
**Files:** `lib/avt/{domainmodel,ddl,threats,iacstructure}.py`; `skills/domain-modeling/scripts/{domain-check,ddl-compile}.py`, `skills/threat-modeling/scripts/threat-coverage.py`, `skills/iac-architecture/scripts/iac-structure-check.py`; `tests/test_{domainmodel,ddl,threats,iacstructure}.py`.

- [ ] Test che falliscono: ogni codice della specifica; `ATTACH DATABASE` che prova a scrivere un file; categoria STRIDE mancante per un elemento; provider senza versione; heredoc che contiene parentesi.
- [ ] Implementazione (P8-P10), skill, agenti.

### Task 5: Supervisione

**Agente e skill:** `OversightMonitor` (`oversight`).
**Files:** `lib/avt/oversight.py`; `skills/oversight/scripts/{oversight-audit,anomaly-check,flow-halt}.py`; `lib/avt/phasegate.py` (solo `AUDIT_MISSING`); `skills/resume/SKILL.md`; `tests/test_oversight.py`.

- [ ] Test che falliscono: ogni regola della tabella 01 §5 con un caso che la viola, uno che la rispetta e uno senza dati; fermo impostato, scheduler fermo, rimozione senza approvazione rifiutata.
- [ ] Implementazione (P11, P12), skill, agente.

### Task 6: Collegamento e chiusura

- [ ] `test_plugin_structure.py`, `test_contract_all_scripts.py`, README, 15.4 (67 su 99), codici in 00 §7.4, note "non ancora disponibile" tolte da 01, 02, 03, 04; `mail` tra i comandi completi.
- [ ] Flussi `new-project`, `feature`, `ingest-docs`; `architecture-lead`, `product-lead`, `context-knowledge`; esempi di agente mancante.
- [ ] Suite completa, `claude plugin validate`, due revisioni finali indipendenti (codice e sicurezza; uso reale).
