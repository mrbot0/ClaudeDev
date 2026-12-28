# Agentic Virtual Team — 09. Specialisti, Operatore del browser, Studio

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Riferimenti:** documento principale (sezioni 4.9, 4.10, 4.12, 7.7, 7.9, 9.9, 9.11, 9.12, 11.5, 11.6, 17.14, 17.15, 17.17) · formati e configurazione (`00-formati-e-configurazione.md`, browser in 13)
**Plugin:** `agentic-virtual-team` (specialisti e operatore del browser) · `agentic-virtual-team-studio`

Contenuto:
- **Parte A — Specialisti condizionali** (8): `AIIntegration`, `EmbeddedIoT`, `WebPerformanceSEO`, `ProductAnalytics`, `DesktopEngineer`, `MLEngineer`, `OnPremInfrastructure`, `BIReporting`.
- **Parte B — Operatore del browser** (2, anche da solo): `BrowserOperator`, `BrowserContext`.
- **Parte C — Studio documenti e presentazioni** (2, su richiesta e anche da solo): `DocumentStudio`, `DataVisualization`.

---

# Parte A — Specialisti condizionali

## A.1 Regole comuni

- Si attivano **solo** se il software lo richiede: il responsabile dell'area ne rileva il bisogno (es. `ArchitectureLead` per un componente AI, `DeliveryLead` per un rilascio on-premise) e lo registra con il motivo, nel campo `reason` del piano. I segnali stanno nella skill `lead-planning`.
- Riportano al responsabile che li chiama e seguono le sequenze del suo gruppo.
- Chi scrive codice segue lo schema comune del file 05 (sezione 2) e precarica `dev-tracking` e `coordination-board`.
- Revisione: le loro patch passano dai revisori della tabella `routing.yaml` come tutte le altre.

## A.2 Schede

| Voce | `AIIntegration` | `EmbeddedIoT` | `WebPerformanceSEO` | `ProductAnalytics` |
|---|---|---|---|---|
| **Scopo** | integrare modelli AI (prompt, strumenti, RAG), con valutazione, protezioni e limiti di costo | firmware e dispositivi: memoria, energia, tempo reale, protocolli, aggiornamenti sicuri | prestazioni percepite delle pagine e indicizzazione | piano di misura dell'uso e esperimenti A/B |
| **Chi lo chiama** | `ArchitectureLead`, `DevelopmentLead` | `ArchitectureLead`, `DevelopmentLead` | `QualityLead`, `DeliveryLead` | `ProductLead`; `QualityLead` per confrontare gli eventi registrati con il piano |
| **Skill** | `ai-integration` | `embedded-iot` | `web-performance-seo` | `product-analytics` |
| **Deterministico** | `eval-run.py`, conteggio dei token | cross-compilazione, analisi statica, `mem-budget.py` | `cwv-check.py` sulle tracce di Chrome DevTools MCP o sui dati reali, `structured-data-check.py` | `event-schema.py`, `sample-size.py` |
| **Modelli** | sonnet–opus–opus | sonnet–sonnet–opus | haiku–haiku–sonnet | haiku–haiku–sonnet |
| **Criteri di fine** | set di valutazione con soglie superate; costo per richiesta entro il limite; protezioni contro input non fidati testate | memoria e tempi entro i limiti; aggiornamento via rete firmato e con ritorno alla versione precedente | Core Web Vitals "buoni" (LCP ≤ 2,5 s, INP ≤ 200 ms, CLS ≤ 0,1) sulle pagine critiche; dati strutturati validi | eventi con schema validato, nessun dato personale non necessario; dimensione del campione calcolata prima di ogni esperimento |
| **Limiti** | nessun dato personale verso modelli esterni senza base giuridica e approvazione; prompt versionati come codice | nessun aggiornamento non firmato | nessun trucco che peggiora l'accessibilità | nessun tracciamento senza consenso dove richiesto |

| Voce | `DesktopEngineer` | `MLEngineer` | `OnPremInfrastructure` | `BIReporting` |
|---|---|---|---|---|
| **Scopo** | app desktop (Windows, macOS, Linux, Electron, .NET): integrazione col sistema, aggiornamenti, installer, firma | machine learning classico: contratto dei dati, baseline, addestramento riproducibile, valutazione, servizio, deriva | server propri, macchine virtuali, Windows Server/IIS, reti aziendali, certificati, backup | modello analitico, trasformazioni, metriche con definizione unica, report e cruscotti |
| **Chi lo chiama** | `DevelopmentLead` | `ArchitectureLead`, `DevelopmentLead` | `DeliveryLead` (al posto dei componenti cloud se `stack.cloud: none` e ci sono server propri da configurare) | `ProductLead`, `DevelopmentLead` |
| **Skill** | `desktop-engineering` | `ml-engineering` | `on-prem-infrastructure` | `bi-reporting` |
| **Deterministico** | build per sistema operativo, `signature-check.py`, `installer-test.py` | `data-contract.py`, `leakage-check.py`, `eval-offline.py` | `config-check.py` (lint e modalità di prova), `cert-check.py`, `ports-check.py` | `data-tests.py`, `totals-reconcile.py` |
| **Modelli** | haiku–sonnet–opus | sonnet–opus–opus | haiku–sonnet–opus | haiku–sonnet–opus |
| **Criteri di fine** | build firmate per ogni sistema; installazione e aggiornamento provati | metriche fissate prima dell'addestramento superate rispetto alla baseline; nessuna fuga di dati; addestramento riproducibile con seed e versioni | configurazioni applicate in modalità di prova senza errori; certificati validi; prova di ripristino | test sui dati verdi; totali riconciliati con la fonte |
| **Limiti** | nessun permesso di sistema non necessario | nessun dato reale fuori dagli ambienti autorizzati; nessun modello in produzione senza monitoraggio della deriva | nessuna prova né modifica sui server senza approvazione; in produzione anche una finestra concordata | nessuna metrica con due definizioni diverse |

**Frontmatter** (esempio; gli altri cambiano nome, descrizione e skill)
```yaml
---
name: ai-integration
description: Conditional Agentic Virtual Team specialist for software that uses AI models - prompt and tool design, RAG, evaluation sets with thresholds, protection against untrusted input and per-request cost limits. Activated only when the architecture includes an AI component.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: opus
skills:
  - team-protocol
  - ai-integration
  - dev-tracking
  - coordination-board
  - induction-method
---
```

Chi scrive codice ha anche lo strumento `Skill`. `ProductAnalytics` e `WebPerformanceSEO` non ne scrivono: niente `Skill`, `Edit`, `dev-tracking`, `coordination-board` e `induction-method`.

## A.3 Skill degli specialisti

| Skill | Sezioni principali | Script e codici |
|---|---|---|
| `ai-integration` | scelta del modello in base a qualità, costo e latenza; prompt come codice versionato; strumenti; RAG (suddivisione dei documenti, recupero, citazioni); protezioni contro istruzioni nei contenuti; set di valutazione con casi attesi e soglie; limiti di costo | `eval-run.py --set S` (`EVAL_BELOW_THRESHOLD`, `COST_LIMIT_EXCEEDED`); parte solo con un tetto di spesa scelto dall'utente |
| `embedded-iot` | vincoli di memoria, energia, tempo reale; protocolli (MQTT, BLE, Modbus…); aggiornamenti sicuri via rete con ritorno alla versione precedente | `mem-budget.py --map F --limit REGIONE=N` (`MEMORY_OVER_BUDGET`) |
| `web-performance-seo` | Core Web Vitals; immagini e caratteri; caricamento differito; metadati; dati strutturati; sitemap e robots | `cwv-check.py` (`CWV_POOR`): LCP e CLS da una traccia di caricamento, INP da una traccia con un clic, perché il Lighthouse del server MCP esclude le prestazioni; `structured-data-check.py` (`STRUCTURED_DATA_INVALID`) |
| `product-analytics` | piano degli eventi (nomi, proprietà, momento); privacy e consenso; esperimenti A/B (ipotesi, metrica, dimensione del campione, durata) | `event-schema.py` (`EVENT_INVALID`), `sample-size.py` (dimensione necessaria) |
| `desktop-engineering` | framework desktop; integrazione con il sistema; aggiornamenti automatici; installer; firma del codice per sistema | `signature-check.py` (`SIGNATURE_MISSING`), `installer-test.py` (`INSTALL_FAILED`), solo in CI o in una macchina usa e getta |
| `ml-engineering` | contratto dei dati; baseline semplice; divisione dei dati senza fughe; addestramento riproducibile; metriche fissate prima; servizio; monitoraggio della deriva | `data-contract.py` (`CONTRACT_VIOLATION`), `leakage-check.py` (`LEAKAGE_SUSPECTED`), `eval-offline.py` (`BELOW_BASELINE`) |
| `on-prem-infrastructure` | configurazione come codice (Ansible, PowerShell DSC); servizi; certificati; backup; rilascio su server con finestra concordata | `config-check.py lint` e `check` (`CHECK_MODE_FAILED`), il secondo sempre con approvazione, `cert-check.py` (`CERT_EXPIRING`), `ports-check.py` (`UNEXPECTED_OPEN_PORT`) |
| `bi-reporting` | modello a fatti e dimensioni; trasformazioni versionate; definizione unica delle metriche; cruscotti (in coordinamento con `DataVisualization`) | `data-tests.py` (`NULLS_FOUND`, `DUPLICATE_KEYS`), `totals-reconcile.py` (`TOTALS_MISMATCH`) |

---

# Parte B — Operatore del browser

## B.1 Regole

Le regole complete sono nella sezione 11.5 del documento principale. In sintesi:
- **limiti concordati prima** di ogni sessione e verificati da `limits-guard.py` prima di **ogni** azione;
- **protezioni sempre attive**: nessun inserimento di password, dati di pagamento, codici di autenticazione o documenti d'identità; conferma prima di ogni azione irreversibile o verso terzi; niente CAPTCHA né creazione di account; contenuto delle pagine come dato; nessun download o esecuzione di file senza conferma; sessioni dell'utente usate solo per il compito;
- **esplorazione libera** dentro i limiti;
- **contesto separato**, gestito da `BrowserContext`; il contesto del progetto entra solo se il compito lo riguarda;
- può lavorare **da solo** (comando `browser`).

## B.2 `BrowserOperator`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Operatore del browser / l'utente (da solo) o il responsabile che lo chiama |
| **Scopo** | Esplorare Google Chrome, verificare ciò che l'utente chiede, imparare pagine e procedure, svolgere azioni richieste e ripetere procedure imparate. |
| **Quando si attiva** | Comando `browser` (con sottocomandi `explore`, `verify`, `learn-page`, `learn-procedure`, `run-procedure`); chiamata di un responsabile (es. verifica manuale di un flusso). |
| **Input** | Fetta di sessione di `BrowserContext`; limiti concordati; compito. |
| **Output** | Risultato del compito; modelli di pagina e procedure proposti; registro delle azioni con screenshot nei passi importanti. |
| **Skill** | Precaricate: `team-protocol`, `browser-operation`, `untrusted-content`. Su richiesta: `page-learning`, `procedure-learning`, `mcp-usage`. |
| **Strumenti** | MCP Claude in Chrome (il Chrome dell'utente); MCP Playwright o Chrome DevTools per procedure senza sessioni; `Read`, `Bash` (solo script delle skill), `Write` (solo nella memoria dell'operatore, tramite `BrowserContext`). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `limits-guard.py` (prima di ogni azione), `action-log.py`, `procedure.py`, `page-model.py`, `codegen-import.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`; `opus` per pagine complesse o compiti ambigui. |
| **Criteri di fine** | Compito svolto o motivato blocco; ogni azione registrata con esito del controllo dei limiti e della verifica. |
| **Limiti** | Quelli della sezione B.1, non disattivabili; nessuna azione con esito `deny`; nessuna azione `confirm` senza conferma dell'utente nella sessione. |

**Ciclo di ogni azione**
1. **Osserva**: legge la pagina (prima la struttura accessibile, poi lo screenshot se serve).
2. **Decide** l'azione e la descrive nel formato 13.2 del file 00.
3. **Controlla**: `limits-guard.py check`. `deny` → non agisce e lo spiega; `confirm` → chiede all'utente; `allow` → prosegue.
4. **Agisce**.
5. **Verifica** la condizione attesa (URL, testo visibile, messaggio).
6. **Registra** con `action-log.py`.

```yaml
---
name: browser-operator
description: Explores Google Chrome for the user within limits agreed before each session, verifies what the user asks, learns page structures and user-demonstrated procedures and replays them, checking every action against the limits and always-on protections. Can run on its own with a separate context.
tools: Read, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - browser-operation
  - untrusted-content
mcpServers:
  - claude-in-chrome
  - playwright
---
```
Nota per il piano: il nome esatto dei server MCP da indicare in `mcpServers` dipende da come sono configurati nel plugin; il piano deve verificarlo.

## B.3 `BrowserContext`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Operatore del browser / `BrowserOperator` |
| **Scopo** | Agente di contesto personale dell'operatore: memoria separata (limiti, modelli di pagina, procedure, esecuzioni, preferenze) e fetta di sessione. |
| **Quando si attiva** | All'inizio e alla fine di ogni sessione dell'operatore. |
| **Input** | Compito, sito, memoria dell'operatore; se pertinente, fetta del progetto da `ContextKnowledge` in sola lettura. |
| **Output** | Fetta di sessione; memoria aggiornata (limiti, modelli, procedure, registri). |
| **Skill** | Precaricate: `team-protocol`, `browser-context`. |
| **Strumenti** | `Read`, `Glob`, `Bash`, `Write` (solo nella memoria dell'operatore). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `browser-memory.py`, `relevance.py` (pertinenza con il progetto). |
| **Modelli** | `haiku`–`sonnet`, predefinito `haiku`. |
| **Criteri di fine** | Fetta consegnata; a fine sessione tutto ciò che è stato imparato è salvato in formato valido. |
| **Limiti** | Non scrive nel contesto del team (al massimo propone voci); non decide da solo la pertinenza con il progetto quando è dubbia (chiede all'utente). |

```yaml
---
name: browser-context
description: Personal context agent of the Agentic Virtual Team browser operator - keeps its separate memory of session limits, page models, learned procedures, run logs and preferences, prepares each session slice, and pulls project context read-only only when the task concerns the project.
tools: Read, Glob, Bash, Write
disallowedTools: Agent, Edit
model: haiku
skills:
  - team-protocol
  - browser-context
---
```

## B.4 Skill dell'operatore del browser

| Skill | Sezioni principali | Script e codici |
|---|---|---|
| `browser-operation` | protezioni sempre attive; raccolta dei limiti (domande proposte: siti ammessi, cose da non fare, azioni da confermare, uso del contesto del progetto); ciclo dell'azione; quando fermarsi; rapporto finale | `limits-guard.py check --action F` (`decision`: allow/confirm/deny; codici `FORBIDDEN_PATTERN`, `SITE_NOT_ALLOWED`, `SENSITIVE_FIELD`, `IRREVERSIBLE_ACTION`, `DOWNLOAD_OR_UPLOAD`), `action-log.py add` |
| `page-learning` | struttura del modello di pagina (file 00, 13.3); descrizione per ruolo ed etichetta; versioni; quando aggiornare | `page-model.py save/diff/validate` (`PAGE_CHANGED`, `MODEL_INVALID`) |
| `procedure-learning` | dimostrazione passo passo nel Chrome dell'utente (stato prima/dopo, conferma dell'interpretazione); registrazione con Playwright codegen; formato della procedura (file 00, 13.4); ripetizione con verifica a ogni passo; elemento cambiato → equivalente per intento ed etichetta solo con conferma; passaggio a `PlaywrightTest` | `procedure.py record-step/validate/replay-plan` (`STEP_WITHOUT_EXPECT`, `PARAM_UNDECLARED`, `IRREVERSIBLE_WITHOUT_CONFIRM`, `LIMITS_BLOCK_STEP`), `codegen-import.py` (`UNSUPPORTED_ACTION`) |
| `browser-context` | aree della memoria dell'operatore; regola di pertinenza; richiesta della fetta del progetto in sola lettura; salvataggio a fine sessione | `browser-memory.py session-slice/save-limits/save-model/save-procedure/dedupe`, `relevance.py` (`RELEVANCE_UNCERTAIN`: chiedere all'utente) |

---

# Parte C — Studio documenti e presentazioni

## C.1 Regole

Le regole complete di qualità sono nella sezione 11.6 del documento principale. In sintesi:
- pubblico di default **business o investitori**;
- palette dal template, dalle linee guida o, in mancanza, dal logo;
- con un template fornito si migliora l'impaginazione **senza toccare loghi, banner ed elementi obbligatori** (verificato da `template-guard.py`);
- un messaggio per diapositiva con titolo-conclusione; flowchart curati per i processi;
- grafico scelto in base ai dati (tabella di scelta della 11.6, proposta da `chart-advisor.py`);
- ogni numero mostrato corrisponde al dato di origine;
- può lavorare **da solo** (comando `studio`), con la propria memoria `studio/`.

## C.2 `DocumentStudio`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Studio / l'utente (da solo) o il responsabile che lo chiama |
| **Scopo** | Produrre manuali utente e presentazioni PPT complesse e curate, in base al contesto, con il brand di riferimento. |
| **Quando si attiva** | Comando `studio`; richiesta di un responsabile (es. `DeliveryLead` per il manuale, `ProductLead` per presentare i risultati del gruppo Business). |
| **Input** | Brief; template e materiali di brand; contenuti dal contesto, dai documenti, da `TechnicalWriter` e dagli altri agenti; dati per i grafici. |
| **Output** | PPTX, DOCX o PDF; anteprime PNG; note sulle scelte fatte. |
| **Skill** | Precaricate: `team-protocol`, `studio-brief`, `presentation-design`, `untrusted-content`. Su richiesta: `brand-kit`, `manual-writing`, `flowcharts`, `mcp-usage`. |
| **Strumenti** | `Read` (anche per rivedere le anteprime come immagini), `Grep`, `Glob`, `Bash`, `Write` (nella cartella di uscita e in `studio/`). `disallowedTools: Agent, Edit`. MCP di design facoltativi. |
| **Deterministico** | `brand-kit.py`, `deck-build.py`, `doc-build.py`, `template-guard.py`, `deck-lint.py`, `doc-lint.py`, `numbers-check.py`, `render-preview.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`; `sonnet` per manuali brevi o impaginazioni semplici. |
| **Criteri di fine** | Tutti i controlli `pass` (in particolare `template-guard.py` e `numbers-check.py`); revisione visiva delle anteprime senza problemi aperti. |
| **Limiti** | Non modifica loghi o elementi obbligatori del template; non inventa dati; non usa immagini o testi altrui senza licenza; non pubblica né invia i documenti. |

**Workflow**
1. **Brief** (`studio-brief`): pubblico, obiettivo, durata o numero di pagine, lingua, formato, template e materiali.
2. **Kit di brand** (`brand-kit.py`): template → linee guida → logo; contrasti verificati.
3. **Struttura**: scelta della struttura di default (investitori, business, manuale) adattata all'obiettivo; elenco dei messaggi chiave; scaletta approvabile dall'utente per i documenti lunghi.
4. **Contenuto**: testi brevi, titoli-conclusione, note del relatore, appendice.
5. **Dati e flussi**: richiesta a `DataVisualization` per grafici e flowchart.
6. **Produzione**: `deck-build.py` o `doc-build.py` dalla struttura YAML.
7. **Controlli**: `template-guard.py`, `deck-lint.py`/`doc-lint.py`, `numbers-check.py`.
8. **Revisione visiva**: `render-preview.py`, poi lettura delle anteprime; correzioni (testi che escono dai riquadri, allineamenti, densità).
9. **Consegna** con anteprime e note.

```yaml
---
name: document-studio
description: On request, produces polished user manuals and complex PowerPoint presentations for the Agentic Virtual Team or on its own - business or investor grade by default, brand palette from template, guidelines or logo, mandatory template logos and banners left untouched, key points summarized, processes as clean flowcharts, numbers checked against sources, visually reviewed previews.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - studio-brief
  - presentation-design
  - untrusted-content
---
```

## C.3 `DataVisualization`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Studio / `DocumentStudio` (anche `BIReporting` e il gruppo Business) |
| **Scopo** | Leggere i dati, capire cosa rappresentano i numeri, scegliere e costruire il grafico o la tabella migliore; costruire flowchart. |
| **Quando si attiva** | Su richiesta di `DocumentStudio`, `BIReporting`, `BusinessEconomics`, `MarketResearch`, `CompetitiveAnalysis`. |
| **Input** | Dati (Excel, CSV, tabelle dei documenti, risultati degli script economici); domanda a cui il grafico deve rispondere; palette. |
| **Output** | Grafici nativi PPTX (modificabili) o SVG/PNG; tabelle formattate; flowchart; per ognuno titolo, unità, fonte, testo alternativo. |
| **Skill** | Precaricate: `team-protocol`, `data-to-chart`. Su richiesta: `flowcharts`, `brand-kit`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (cartella di uscita). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `data-profile.py`, `chart-advisor.py`, `chart-build.py`, `chart-lint.py`, `flowchart-build.py`, `flowchart-lint.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `classify` (scelta del grafico per dati semplici, scende a `haiku`), `design` (dati complessi). |
| **Criteri di fine** | `chart-lint.py` e `flowchart-lint.py` `pass`; ogni scelta di grafico motivata rispetto al profilo dei dati. |
| **Limiti** | Nessuna manipolazione visiva dei dati (assi troncati per le barre, scale che esagerano differenze); niente 3D. |

**Come legge i dati** (`data-profile.py`, poi conferma del modello)
1. Tipo di ogni colonna: categoria, numero, data/ora, testo, geografia.
2. Unità riconosciute (€, %, kg, ore…) e scala.
3. Cardinalità delle categorie e valori mancanti.
4. Relazioni: le parti sommano a un totale? è una serie temporale? ci sono due o tre misure correlate? è un flusso tra stati?
5. Domanda del grafico: confronto, composizione, andamento, distribuzione, relazione, flusso, processo.

`chart-advisor.py` combina profilo e domanda con la tabella della sezione 11.6 del documento principale e propone 1-3 rappresentazioni, con motivazione e quelle da evitare; il modello sceglie e lo motiva.

```yaml
---
name: data-visualization
description: Reads data for the Agentic Virtual Team, works out what the numbers represent (types, units, parts of a whole, time series, distributions, relationships, flows) and picks and builds the clearest chart, table or flowchart in brand colors - native editable PowerPoint charts where possible - with title, unit, source and alt text.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - data-to-chart
---
```

## C.4 Skill dello Studio

| Skill | Sezioni principali | Script e codici |
|---|---|---|
| `studio-brief` | domande del brief; default business/investitori; lavoro da solo o nel team; memoria `studio/` (kit di brand, template, documenti prodotti, preferenze) | `studio-memory.py save/find` |
| `brand-kit` | priorità delle fonti; palette primaria, secondaria, neutra; caratteri; regole d'uso del logo (area di rispetto, versioni su sfondo chiaro e scuro, mai deformato o ricolorato) | `brand-kit.py from-logo/from-template/check` (`CONTRAST_TOO_LOW`, `PALETTE_TOO_LARGE`, `FONT_NOT_AVAILABLE`) |
| `presentation-design` | strutture di default; regole di qualità; titoli-conclusione; note del relatore; appendice; uso dei layout del template; elementi protetti; grafici nativi | `deck-build.py --spec F --template T` (`LAYOUT_NOT_FOUND`), `template-guard.py --template T --output O` (`PROTECTED_ELEMENT_CHANGED`, `PROTECTED_ELEMENT_MISSING`), `deck-lint.py` (`TEXT_OVERFLOW`, `FONT_TOO_SMALL`, `TOO_MANY_WORDS`, `OFF_PALETTE_COLOR`, `CHART_WITHOUT_SOURCE`, `ALT_TEXT_MISSING`), `render-preview.py` (`RENDERER_MISSING`) |
| `manual-writing` | struttura del manuale; passi numerati verificati; screenshot con Playwright; impaginazione con il brand; DOCX, PDF, HTML | `doc-build.py --source F --style S --format docx/pdf/html`, `doc-lint.py` (`HEADING_SKIP`, `BROKEN_REFERENCE`, `IMAGE_WITHOUT_ALT`) |
| `data-to-chart` | lettura dei dati; tabella di scelta; regole di leggibilità (ordinamento, etichette dirette, pochi colori, evidenziare il dato che conta); quando una tabella è meglio; riprende i principi della skill di visualizzazione dei dati disponibile in Claude Code | `data-profile.py` (`PARTS_DO_NOT_SUM`, `MIXED_UNITS`, `TOO_MANY_CATEGORIES`), `chart-advisor.py`, `chart-build.py` (`CHART_TYPE_UNSUPPORTED`), `chart-lint.py` (`BAR_AXIS_NOT_ZERO`, `PIE_TOO_MANY_SLICES`, `TOO_MANY_SERIES`, `MISSING_TITLE_UNIT_SOURCE`) |
| `flowcharts` | forme standard (inizio/fine, attività, decisione, documento, sottoprocesso); una direzione di lettura; divisione oltre la soglia di passi; corsie per attore quando servono; tema del brand | `flowchart-build.py --spec F --engine mermaid/graphviz/pptx`, `flowchart-lint.py` (`ORPHAN_NODE`, `UNINTENDED_CYCLE`, `TOO_MANY_STEPS`, `DECISION_WITHOUT_BRANCHES`) |

Parametri calibrabili della Parte C: `studio.max_words_per_slide` (default 40), `studio.min_font_pt` (default 14), `charts.max_pie_slices` (default 6), `charts.max_series` (default 5), `flowcharts.max_steps` (default 12).
