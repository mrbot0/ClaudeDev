# Agentic Virtual Team — Fase 2F: specialisti

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire gli 8 specialisti condizionali, con 8 skill e gli script che ne controllano il lavoro; il plugin passa da 83 a 91 agenti su 99 e da 102 a 110 skill.

**Architecture:** scheda in `agents/`, metodo in `skills/<skill>/SKILL.md`, logica in `lib/avt`, script sottili in `skills/<skill>/scripts/`. Si riusano `dataverify` (lettura di SQLite e CSV), `tools.declared_command`, `terraform` (forma dell'approvazione per la produzione), `inputs`, `options`, `piiscan`, `redact`, `approvals`, `checks_target`.

**Tech Stack:** Python ≥ 3.10, PyYAML, `sqlite3`, `statistics`, `decimal` e `ssl` della libreria standard, pytest. Nessuna libreria di machine learning e nessun SDK di fornitori.

**Spec:** `docs/specs/agentic-virtual-team/09-specialisti-browser-studio.md` parte A; `01-manager.md` §3 (chi assegna chi); `00-formati-e-configurazione.md` §7, §9, §11; documento principale §4.9, §9.9, §17.14.

## Global Constraints

- Contratto degli script 00 §7: un solo JSON su stdout, stati `pass|fail|error|not_run`, uscite `0|1|2|3`. Strumento, formato o misura mancante è `not_run`, mai `pass`.
- Ciò che uno script non riconosce con certezza lo dichiara. Regole poche e severe: niente elenchi di eccezioni.
- Ingressi ostili: tempo lineare, tetti espliciti, percorsi dentro la radice, testo ripulito con `redact` prima di stamparlo. I valori dei dati non si mostrano: solo colonna, riga e conteggio.
- Uno specialista si attiva **solo** se il software lo richiede, con il motivo scritto. Nessun flusso lo rende obbligatorio, tranne `OnPremInfrastructure` con `stack.cloud: none`.
- Chi scrive codice segue lo schema comune di 05 §2 e precarica `dev-tracking` e `coordination-board`. `ProductAnalytics` non scrive codice: non le precarica e non ha `Edit`.
- Modelli della tabella A.2 (`models.yaml`); `model` del frontmatter uguale al predefinito in `lib/avt/agents.py`.
- Nessun agente costruttore fa commit o tocca `docs/`.

## Decisioni di questo piano

- **S1 — Un solo plugin.** Gli specialisti stanno in `agentic-virtual-team`, come il porting: usano la stessa `lib/avt`. L'intestazione della specifica 09 si corregge.
- **S2 — Attivazione.** La tabella "segnale → specialista" sta in `lead-planning`. Il responsabile scrive il motivo nel piano; senza un segnale lo specialista non si assegna. `LEAD_EXTRA` ammette le coppie della riga "Chi lo chiama" della specifica.
- **S3 — `eval-run.py --set S`** esegue solo il comando dichiarato in `project.yaml` (`ai.evals.<nome>.command`): caso su stdin, JSON su stdout con `output` e, se il fornitore li dà, `input_tokens` e `output_tokens`. Neutrale rispetto al fornitore. Controlli chiusi e deterministici: `equals`, `contains_all`, `contains_none`, `json_equals` (campi), `max_chars`. Un giudizio dato da un altro modello non è una misura di questo script. Ogni caso si ripete (`ai.eval_repeat`, 3): un caso passa solo se passa ogni volta, e quelli che cambiano esito sono elencati. Soglia per gruppo di casi; con `untrusted_input: true` il gruppo `injection` è obbligatorio e la sua soglia è 1. **Rivista in revisione:** i token sono obbligatori; `ai.max_total_cost` è il tetto complessivo obbligatorio, contato nel registro `.team-memory/stato/ai-spesa.jsonl`; `ai.max_run_cost` è facoltativo.
- **S4 — Costi AI.** I token sono quelli dichiarati dal fornitore nella risposta, mai stimati. Prezzi e data in `project.yaml` (`ai.prices`). `COST_LIMIT_EXCEEDED` se il costo per richiesta supera il limite del set. Una prova costa davvero: senza `ai.max_run_cost` non parte, e si ferma quando la spesa lo raggiunge. Token assenti → costo `not_run`. Prima di partire `piiscan` legge il set: un dato personale ferma tutto.
- **S5 — ML su CSV.** `data-contract.py`, `leakage-check.py` ed `eval-offline.py` leggono CSV con intestazione; altri formati sono `not_run`. Il contratto ha regole chiuse (tipo, obbligatorio, unico, minimo, massimo, valori ammessi, quota massima di vuoti).
- **S6 — Fughe.** `leakage-check.py` cerca ciò che si dimostra dai file: righe uguali o chiavi e gruppi presenti in due parti, date di addestramento successive alla prova, una colonna che da sola determina il risultato. Una trasformazione calcolata su tutti i dati non si vede dai file: lo dichiara sempre.
- **S7 — `eval-offline.py`** calcola le metriche dalle predizioni, non le riceve già calcolate. Modello e baseline sugli stessi esempi e sugli stessi risultati attesi, altrimenti `not_run`. Il file delle metriche deve essere in git e senza modifiche (`METRICS_NOT_FIXED`); lo script riporta il commit che lo ha fissato. Un secondo file di predizioni (`--repeat`) prova la riproducibilità.
- **S8 — `event-schema.py`** controlla il piano degli eventi e, se dati, eventi registrati (JSONL) contro il piano. Proprietà non dichiarata, tipo diverso, evento sconosciuto: `EVENT_INVALID`. Una proprietà personale senza finalità e consenso è un errore; `piiscan` cerca quelle non dichiarate.
- **S9 — `sample-size.py`** usa `statistics.NormalDist`: proporzioni e medie, due code, correzione di Bonferroni con più varianti o metriche, durata dal traffico giornaliero. Un effetto minimo non dichiarato è un errore: non esiste un valore predefinito.
- **S10 — BI.** `data-tests.py` e `totals-reconcile.py` riusano i lettori di `dataverify`. Prove chiuse: `not_null`, `unique` (anche su più colonne), `relationship`, `accepted_values`, `row_count`. I totali si confrontano con `Decimal`, per ogni combinazione delle dimensioni indicate; la tolleranza si dichiara e vale 0. Due definizioni diverse della stessa metrica sono `METRIC_AMBIGUOUS`.
- **S11 — `mem-budget.py`** legge il file `.map` di GNU ld (tabella delle regioni e sezioni); altri linker sono `not_run`. `.data` conta sia in RAM sia nella memoria di programma. Stack e heap non stanno nella mappa: `--reserve REGIONE=BYTE` li aggiunge, senza si dichiara. Compilazione incrociata e analisi statica passano da `run-checks.py` con i comandi del progetto.
- **S12 — `signature-check.py`** legge nel file se una firma c'è (PE, Mach-O): se manca è `SIGNATURE_MISSING` su qualunque sistema. Che sia valida lo dice solo lo strumento del sistema (`Get-AuthenticodeSignature`, `codesign`, `spctl`): su un altro sistema è `not_run`. Il firmatario atteso è obbligatorio.
- **S13 — `installer-test.py`** esegue un installer vero: solo i comandi dichiarati in `project.yaml` (`desktop.installer.<sistema>`), solo in un ambiente usa e getta dichiarato con la variabile `AVT_DISPOSABLE=1`. Altrimenti `not_run`: mai sulla macchina dell'utente. **Aggiunto in revisione:** se c'è `CLAUDECODE` non parte comunque: la prova la lancia la CI o l'utente, mai un agente. Le verifiche devono fallire prima dell'installazione e prima dell'aggiornamento, altrimenti non distinguono nulla. Installa, verifica, aggiorna, disinstalla, cerca ciò che resta.
- **S14 — `cwv-check.py`** legge misure già prese (JSON di Lighthouse, o un file con pagina, dispositivo, fonte e valori presi da una traccia). Mediana di almeno 3 misure per pagina. INP non si misura in un audit di laboratorio: se manca, l'esito è `not_run` anche con LCP e CLS buoni.
- **S15 — `structured-data-check.py`** legge JSON-LD da file HTML già scaricati o costruiti. Tipi e proprietà obbligatorie in una tabella con data e fonte; un tipo fuori tabella si dichiara. Nessuna rete.
- **S16 — On-premise.** `config-check.py lint|check` per Ansible e DSC. La modalità di prova si collega ai server e alcune attività si eseguono lo stesso (`check_mode: false`): il lint le segnala. **Rivista durante la costruzione:** `check` vuole sempre un'`action` approvata con la riga esatta e l'impronta della cartella, in ogni ambiente. Dimostrare leggendo i file che una prova non esegue codice non è possibile; decide l'utente. `lint` non si collega ai server e non la chiede.
- **S17 — `cert-check.py`** legge un file di certificato o un host dichiarato negli ambienti; mai una chiave privata. Scadenza, nome, catena. `ports-check.py` non apre connessioni: confronta le porte attese con un rilevamento già fatto (XML di nmap, uscita di `ss`, CSV di `Get-NetTCPConnection`) e dichiara ciò che il rilevamento non ha coperto.

## Review Focus

1. Set di valutazione vuoto, tutti i casi saltati, comando che risponde sempre lo stesso testo: mai `pass`.
2. Numeri scritti con la virgola, separatore delle migliaia, `NaN`, celle vuote e testo `NULL` nei CSV: tipo e totali non si indovinano.
3. Classe rara: accuratezza alta e richiamo zero; una sola classe nella prova; pochi esempi.
4. Contenuto del modello, della pagina o del file di prova che contiene istruzioni o segreti: si taglia, si ripulisce, non si segue.
5. File `.map` troncato, regione senza limite, sezione fuori da ogni regione; certificato con più nomi, scaduto o non ancora valido, fusi orari.

---

### Task 1: AI e machine learning

**Agenti e skill:** `AIIntegration` (`ai-integration`), `MLEngineer` (`ml-engineering`).
**Files:** `lib/avt/{aieval,datacontract,leakage,offlineeval,tabular}.py`; `skills/ai-integration/scripts/eval-run.py`; `skills/ml-engineering/scripts/{data-contract,leakage-check,eval-offline}.py`; `tests/test_{aieval,datacontract,leakage,offlineeval}.py`.
**Produces:** `avt.tabular`: lettore CSV a flusso con tetti (`rows(root, arg) -> (columns, iterator)`), usato solo da questo task.

- [ ] Test che falliscono: punti 1-4 di Review Focus; caso che passa due volte su tre; spesa che supera il tetto a metà; gruppo `injection` assente; stesse righe in ordine diverso tra addestramento e prova; baseline su esempi diversi; metriche cambiate dopo il commit.
- [ ] Implementazione (S3-S7), skill, agenti, test verdi.

### Task 2: Misura del prodotto e BI

**Agenti e skill:** `ProductAnalytics` (`product-analytics`), `BIReporting` (`bi-reporting`).
**Files:** `lib/avt/{eventplan,samplesize,datatests,reconcile}.py`; `skills/product-analytics/scripts/{event-schema,sample-size}.py`; `skills/bi-reporting/scripts/{data-tests,totals-reconcile}.py`; `tests/test_{eventplan,samplesize,datatests,reconcile}.py`.

- [ ] Test che falliscono: punto 2 di Review Focus; email in una proprietà non dichiarata personale; campione noto da una tabella pubblicata; effetto minimo assente; chiave composta con un vuoto; totale uguale con gruppi diversi; metrica definita due volte.
- [ ] Implementazione (S8-S10), skill, agenti, test verdi.

### Task 3: Dispositivi e desktop

**Agenti e skill:** `EmbeddedIoT` (`embedded-iot`), `DesktopEngineer` (`desktop-engineering`).
**Files:** `lib/avt/{membudget,codesign,installertest}.py`; `skills/embedded-iot/scripts/mem-budget.py`; `skills/desktop-engineering/scripts/{signature-check,installer-test}.py`; `tests/test_{membudget,codesign,installertest}.py`.

- [ ] Test che falliscono: punto 5 di Review Focus per le mappe; `.data` contata due volte; PE senza firma, con tabella troncata, con firmatario diverso; installer senza `AVT_DISPOSABLE`; aggiornamento non dichiarato; file rimasti dopo la disinstallazione.
- [ ] Implementazione (S11-S13), skill, agenti, test verdi.

### Task 4: Pagine web e server propri

**Agenti e skill:** `WebPerformanceSEO` (`web-performance-seo`), `OnPremInfrastructure` (`on-prem-infrastructure`).
**Files:** `lib/avt/{webvitals,structureddata,onprem,certs,portscan}.py`; `skills/web-performance-seo/scripts/{cwv-check,structured-data-check}.py`; `skills/on-prem-infrastructure/scripts/{config-check,cert-check,ports-check}.py`; `tests/test_{webvitals,structureddata,onprem,certs,portscan}.py`.

- [ ] Test che falliscono: INP assente; una sola misura; JSON-LD in un commento, `@graph`, tipo sconosciuto; `check_mode: false`; produzione senza approvazione; punto 5 di Review Focus per i certificati; rilevamento parziale delle porte.
- [ ] Implementazione (S14-S17), skill, agenti, test verdi.

### Task 5: Collegamento e verifica finale

**Files:** `lib/avt/{assignments,routing,config,approvals}.py`, `skills/{lead-planning,wave-planning,orchestrate-flow,rulings,release-gate}/**`, `agents/delivery-lead.md`, `README.md`, `tests/test_plugin_structure.py`, `tests/test_contract_all_scripts.py`, specifiche 00, 01, 09, documento principale.

- [ ] Coppie responsabile-specialista (S2), tabella dei segnali, `OnPremInfrastructure` al posto di "(non nel nucleo)" in `release` e `new-project`, revisori per i file nuovi, chiavi `ai`, `ml`, `desktop`, `onprem` di `project.yaml`, catalogo dei codici, conteggi (91 agenti, 110 skill).
- [ ] Suite completa verde; `claude plugin validate`; due revisioni finali (codice e sicurezza; uso reale: un piano di fase con e senza segnali, ogni script su un caso vero buono e uno rotto).
- [ ] Commit sul ramo. PR e fusione solo con l'ok dell'utente.
