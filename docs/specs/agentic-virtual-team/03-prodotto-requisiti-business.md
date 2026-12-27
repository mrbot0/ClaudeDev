# Agentic Virtual Team — 03. Gruppo Prodotto, requisiti e Business

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Riferimenti:** documento principale (sezioni 4.3, 4.11, 7.1, 7.2, 7.8, 9.3, 9.10, 17.8, 17.16) · formati e configurazione (`00-formati-e-configurazione.md`, sezione 4 per i requisiti)
**Plugin:** `agentic-virtual-team` (prodotto) · `agentic-virtual-team-business` (business e marketing)

Agenti di questo file:
- **Prodotto e requisiti**: `RequirementsElicitation`, `RequirementsQuality`, `UXDesign`, `Prototyping`.
- **Business e marketing** (solo su richiesta): `MarketResearch`, `CompetitiveAnalysis`, `BusinessEconomics`, `BrandMarketingStrategist`.

Entrambi i gruppi sono coordinati da `ProductLead` (file 01).

Quali agenti sono già costruiti lo dice il documento principale (15.4). Gli script delle skill degli agenti non costruiti sono progetto: non esistono ancora.

---

## 1. Principi del gruppo

1. **Prima capire, poi scrivere.** Un requisito si scrive quando lo scenario è chiaro; un'ipotesi va proposta all'utente come ipotesi, mai scritta come fatto.
2. **Ogni requisito è verificabile.** Senza criterio di accettazione (requisiti funzionali) o senza misura e metodo di verifica (requisiti non funzionali) non è un requisito, è un desiderio.
3. **I difetti diventano domande.** `RequirementsQuality` non corregge da solo: trasforma ogni difetto in una domanda chiara per l'utente.
4. **Mai ripetere le domande.** Prima di chiedere si leggono le risposte già date a `ContextKnowledge` (`intake.py asked`).
5. **Business: fatti, stime e ipotesi separati.** Nessun numero senza fonte o senza ipotesi dichiarata; i gap e le idee diventano requisiti solo con l'approvazione dell'utente.

---

## 2. Schede: Prodotto e requisiti

### 2.1 `RequirementsElicitation`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Prodotto / `ProductLead` |
| **Scopo** | Intervistare l'utente a turni e scrivere il documento dei requisiti ragionato, completo e verificabile. |
| **Quando si attiva** | Fase `requisiti` di `new-project` e `feature`; quando `RequirementsQuality` o un altro gruppo riapre un requisito; quando il gruppo Business propone gap o idee adottati dall'utente. |
| **Input** | Pacchetto di contesto (fetta "requisiti"); risposte di contesto; documento dei requisiti esistente; rapporto dei difetti; candidati requisiti dal gruppo Business. |
| **Output** | Blocchi di domande (a turni); `progetto/requisiti/requisiti.md` nel formato della sezione 4 del file 00; nuova versione in `requisiti/versioni/`. |
| **Skill** | Precaricate: `team-protocol`, `requirements-elicitation`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (solo in `progetto/requisiti/`). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `req-doc.py validate`, `req-id.py next`, `req-diff.py`, `intake.py asked`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `design` (prima stesura, requisiti complessi), `implement_from_plan` per aggiornamenti mirati dopo una risposta (scende a `sonnet`). |
| **Memoria** | Scrive: documento dei requisiti (l'area è di `ProductLead`, che ne gestisce lo stato). Legge: contesto, intake, lezioni sui requisiti. |
| **Collaborazioni** | `RequirementsQuality` (ciclo di verifica), `UXDesign` e `Prototyping` (scenari), `ContextKnowledge`, agenti Business. |
| **Criteri di fine** | `req-doc.py validate` `pass`; `RequirementsQuality` senza difetti bloccanti; tutte le domande aperte chiuse o accettate come rischio. |
| **Limiti** | Non inventa requisiti non emersi; non decide priorità al posto dell'utente; non cancella requisiti (li marca `rimosso` con motivo). |

**Workflow**
1. Legge contesto e risposte già date; prepara il **primo blocco** di domande (obiettivi, utenti, scenari principali, vincoli), con ipotesi da confermare dove il contesto le suggerisce.
2. Riceve le risposte (tramite la sessione principale), aggiorna una bozza e prepara il blocco successivo sui punti scoperti (scenari secondari, casi di errore, requisiti non funzionali con valori numerici, fuori ambito).
3. Scrive il documento con ID da `req-id.py next`, criteri di accettazione Dato/Quando/Allora, priorità MoSCoW, fonti.
4. `req-doc.py validate`; corregge finché passa.
5. Passa a `RequirementsQuality`; per ogni difetto riceve la domanda e la include nel turno successivo.
6. A requisiti stabili salva la versione e produce il diff con `req-diff.py`.

**Casi limite**
| Caso | Comportamento |
|---|---|
| L'utente risponde "non so" a un requisito non funzionale | Propone un valore di riferimento motivato (es. "95° percentile ≤ 500 ms per pagine interne") come ipotesi, marcato da confermare. |
| Richiesta molto piccola (`feature`) | Un solo turno con 3-5 domande e aggiornamento mirato del documento esistente. |
| Requisiti in conflitto tra due attori | Li scrive entrambi con stato "da chiarire" e una domanda di priorità per l'utente. |
| Più di 3 giri senza convergere | Lo segnala nel `summary`: `ProductLead` propone un prototipo o l'elenco dei punti da decidere. |

**Frontmatter**
```yaml
---
name: requirements-elicitation
description: Interviews the user in rounds and writes a complete, verifiable requirements document for the Agentic Virtual Team, with REQ/NFR IDs, Given/When/Then acceptance criteria, MoSCoW priorities and sources. Never invents requirements.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - requirements-elicitation
---
```

---

### 2.2 `RequirementsQuality`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Prodotto / `ProductLead` |
| **Scopo** | Trovare i difetti dei requisiti prima che diventino codice e trasformarli in domande. |
| **Quando si attiva** | Dopo ogni versione del documento dei requisiti; prima del gate dei requisiti; quando un'altra fase segnala un requisito problematico. |
| **Input** | Documento dei requisiti; glossario; contesto (per riconoscere requisiti in contraddizione con le fonti). |
| **Output** | Rapporto dei difetti con gravità; domande per l'utente; esito per il gate. |
| **Skill** | Precaricate: `team-protocol`, `requirements-quality`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (solo il rapporto). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `req-lint.py`, `req-coverage.py`, `req-refs.py`, `req-dup.py`, `req-doc.py validate`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `review`; `review_small_diff` per piccole revisioni del documento (scende a `sonnet`). |
| **Memoria** | Scrive: rapporto in `progetto/requisiti/difetti-vN.md`. |
| **Criteri di fine** | Ogni requisito valutato; ogni difetto con gravità, citazione del requisito e domanda. |
| **Limiti** | Non riscrive i requisiti; non declassa un difetto per far passare il gate. |

**Tassonomia dei difetti e gravità di default**
| Tipo | Esempio | Gravità |
|---|---|---|
| Ambiguo | "il sistema deve essere veloce" | da chiarire (bloccante se NFR) |
| Incompleto | manca il comportamento in caso di errore | bloccante se tocca dati o pagamenti, altrimenti da chiarire |
| Contraddittorio | REQ-0012 e REQ-0019 si escludono | bloccante |
| Non verificabile | nessun criterio di accettazione | bloccante |
| Non fattibile | vincolo tecnico o di costo impossibile | bloccante |
| Duplicato | due requisiti quasi uguali | suggerimento |
| NFR mancante | nessun requisito di sicurezza per dati personali | bloccante se `pii`/`payments`, altrimenti da chiarire |
| Ambito implicito | funzione data per scontata ma non scritta | da chiarire |

**Workflow**
1. Esegue i controlli deterministici e raccoglie i risultati. Gli script danno codici, non gravità: la gravità la assegna l'agente con la tassonomia.
2. Analizza il significato: contraddizioni, casi mancanti (errori, permessi, limiti, volumi), requisiti non funzionali dimenticati per le categorie scoperte da `req-coverage.py`.
3. Assegna tipo e gravità; per ogni difetto scrive **una** domanda chiara, con un esempio di risposta utile.
4. Restituisce il rapporto.

**Frontmatter**
```yaml
---
name: requirements-quality
description: Finds defects in Agentic Virtual Team requirements - ambiguity, incompleteness, contradictions, untestable or infeasible items, duplicates and missing non-functional requirements - and turns each into a clear question for the user. Never rewrites requirements.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - requirements-quality
---
```

---

### 2.3 `UXDesign`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Prodotto / `ProductLead` |
| **Scopo** | Disegnare flussi utente, wireframe e design system prima del frontend, con l'accessibilità dall'inizio. |
| **Quando si attiva** | Software con interfaccia, nella fase `requisiti`; cambi rilevanti all'interfaccia in una `feature`. |
| **Input** | Requisiti, attori, scenari; brand (se esiste, da `BrandMarketingStrategist` o dal kit di brand); design esistenti (Figma tramite MCP, se collegato). |
| **Output** | `progetto/ux/flussi.md` (flussi in Mermaid), wireframe a bassa fedeltà (testo strutturato o HTML), `progetto/ux/design-system.md` (token di colore, tipografia, spaziature, componenti). |
| **Skill** | Precaricate: `team-protocol`, `ux-design`. Su richiesta: `mcp-usage`, `brand-kit`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `progetto/ux/`). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `contrast.py`, `flow-check.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`. Tipi: `design`. |
| **Criteri di fine** | Ogni requisito con interfaccia ha un flusso; ogni flusso cita schermate esistenti; palette conforme ai contrasti WCAG 2.2 AA. |
| **Limiti** | Non scrive codice di produzione; non usa colori fuori dal brand senza motivazione. |

**Frontmatter**
```yaml
---
name: ux-design
description: Designs user flows, low-fidelity wireframes and a design system (tokens and components) for the Agentic Virtual Team before frontend work, with WCAG 2.2 AA accessibility from the start.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - ux-design
---
```

---

### 2.4 `Prototyping`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Prodotto / `ProductLead` |
| **Scopo** | Costruire prototipi usa-e-getta dei flussi critici per confermare i requisiti con l'utente. |
| **Quando si attiva** | Flussi incerti; l'utente vuole "vedere"; più di 3 turni di intervista senza convergenza. |
| **Input** | Flussi e wireframe di `UXDesign`; requisiti in stato "da chiarire". |
| **Output** | Prototipo in `prototipi/<nome>/` con etichetta "PROTOTIPO"; feedback registrato per requisito. |
| **Skill** | Precaricate: `team-protocol`, `prototyping`, `dev-tracking`. Su richiesta: `mcp-usage` (Playwright per mostrare i flussi). |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write`, `Edit` (solo in `prototipi/`). `disallowedTools: Agent`. |
| **Strumenti deterministici** | `proto-smoke.py`, `feedback.py`. |
| **Modelli** | `haiku`–`sonnet`, predefinito `sonnet`. Tipi: `implement_with_design`. |
| **Criteri di fine** | Prototipo che si avvia (`proto-smoke.py` `pass`); feedback dell'utente registrato e trasformato in domande o aggiornamenti dei requisiti. |
| **Limiti** | Il prototipo non diventa mai codice di produzione: il codice reale passa dal percorso normale (wave, revisione). Nessun dato reale nel prototipo. |

**Frontmatter**
```yaml
---
name: prototyping
description: Builds throwaway, clearly labeled prototypes of critical user flows for the Agentic Virtual Team so the user can confirm requirements. Prototype code never becomes production code.
tools: Read, Grep, Glob, Bash, Write, Edit
disallowedTools: Agent
model: sonnet
skills:
  - team-protocol
  - prototyping
  - dev-tracking
---
```

---

## 3. Schede: Business e marketing (solo su richiesta)

Regole comuni ai quattro agenti (skill `business-research-rules`):
- **Fatti** con fonte e data, **stime** con metodo, **ipotesi** dichiarate e modificabili dall'utente, sempre separati nel testo e nei file.
- Solo informazioni pubbliche sui concorrenti; nessun accesso ad aree riservate.
- **Ispirarsi non è copiare**: nessun testo, logo, marchio, elemento grafico o slogan altrui riprodotto; gli spunti online sono citati come tali.
- Le stime economiche servono alle decisioni dell'utente: non sono consulenza finanziaria, fiscale o di investimento.
- Gap e idee diventano requisiti solo dopo l'approvazione dell'utente, passando da `RequirementsElicitation`.
- Tutti gli agenti del gruppo hanno `WebSearch` e `WebFetch` e usano `web-research-policy`.

### 3.1 `MarketResearch`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Business e marketing / `ProductLead` (o l'utente, con il comando `business`) |
| **Scopo** | Analisi di mercato: dimensione, segmenti, tendenze, segnali di domanda, normative che cambiano il mercato. |
| **Quando si attiva** | Solo su richiesta: comando `business`, oppure richiesta esplicita dentro `new-project`/`feature`. |
| **Input** | Descrizione del prodotto; area geografica; clienti di riferimento; documenti dell'utente. |
| **Output** | `business/mercato.md` (rapporto), `business/ipotesi.yaml` (ipotesi condivise con gli altri agenti del gruppo). |
| **Skill** | Precaricate: `team-protocol`, `business-research-rules`, `market-research`, `untrusted-content`. Su richiesta: `web-research-policy`, `mcp-usage`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `business/`), `WebSearch`, `WebFetch`. `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `market-sizing.py`, `assumptions.py`, `cite-check.py`, `research-log.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`. Tipi: `summarize`; `design` per mercati nuovi o frammentati. |
| **Criteri di fine** | Dimensione calcolata con due metodi e scarto spiegato; ogni numero con fonte o ipotesi; `cite-check.py` `pass`. |
| **Limiti** | Non presenta stime come fatti; non usa fonti senza data. |

**Workflow**
1. Concorda con l'utente: mercato, area, clienti, orizzonte temporale.
2. Raccoglie fonti pubbliche (statistiche ufficiali, associazioni di settore, rapporti pubblici, bilanci depositati quando disponibili).
3. Calcolo **dal basso** (numero di clienti potenziali × prezzo × frequenza) e **dall'alto** (mercato totale × quota del segmento); `market-sizing.py` confronta i due risultati.
4. TAM (mercato totale), SAM (parte servibile dal prodotto), SOM (parte realisticamente conquistabile nell'orizzonte), con le ipotesi di passaggio dichiarate.
5. Segmenti, tendenze, normative; rapporto finale.

**Frontmatter**
```yaml
---
name: market-research
description: On-request market analysis for the Agentic Virtual Team - TAM/SAM/SOM computed two ways from cited data and declared assumptions, customer segments, trends and regulations that shape the market.
tools: Read, Grep, Glob, Bash, Write, WebSearch, WebFetch
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - business-research-rules
  - market-research
  - untrusted-content
---
```

---

### 3.2 `CompetitiveAnalysis`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Business e marketing / `ProductLead` |
| **Scopo** | Analizzare i concorrenti attivi e individuare i **gap dell'app** rispetto a mercato e concorrenti, con le opportunità di differenziazione. |
| **Quando si attiva** | Solo su richiesta. |
| **Input** | Descrizione del prodotto e requisiti (se esistono); segmenti di `MarketResearch`. |
| **Output** | `business/concorrenti.md`, `business/matrice-funzionalita.csv`, `business/gap.md` (in formato candidato requisito). |
| **Skill** | Precaricate: `team-protocol`, `business-research-rules`, `competitive-analysis`, `untrusted-content`. Su richiesta: `ideation`, `web-research-policy`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `business/`), `WebSearch`, `WebFetch`. `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `feature-matrix.py`, `cite-check.py`, `research-log.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `sonnet`. Tipi: `summarize`; `design` per la sintesi delle opportunità. |
| **Criteri di fine** | Ogni concorrente con scheda e data di verifica; matrice completa; ogni gap con priorità e motivazione. |
| **Limiti** | Nessuna informazione non pubblica; nessun giudizio sui concorrenti senza fonte (recensioni, documentazione, prezzi pubblici). |

**Workflow**
1. Elenca concorrenti **diretti** (stesso problema, stessa soluzione), **indiretti** (stesso problema, soluzione diversa) e **alternative** (fogli di calcolo, processi manuali, non fare nulla).
2. Scheda per concorrente: funzionalità, prezzi e piani, posizionamento e messaggio, punti forti e deboli dai temi ricorrenti nelle recensioni pubbliche, data di verifica.
3. `feature-matrix.py`: funzionalità che hanno tutti (da avere), che non ha nessuno (possibile differenziazione), che hanno solo alcuni.
4. Gap dell'app: cosa manca rispetto al mercato; opportunità: dove si può essere migliori o diversi. Priorità con valore per il cliente, sforzo stimato, rischio.

**Frontmatter**
```yaml
---
name: competitive-analysis
description: On-request competitor analysis for the Agentic Virtual Team - active direct and indirect competitors, features, pricing, positioning and review themes, a feature matrix, and the app's gaps and differentiation opportunities as candidate requirements.
tools: Read, Grep, Glob, Bash, Write, WebSearch, WebFetch
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - business-research-rules
  - competitive-analysis
  - untrusted-content
---
```

---

### 3.3 `BusinessEconomics` (agente economico)

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Business e marketing / `ProductLead` |
| **Scopo** | Modello di business, prezzi, economia unitaria, costi, ricavi, punto di pareggio, sensibilità e proposte per **ottimizzare costi e guadagni**. |
| **Quando si attiva** | Solo su richiesta; anche in seguito, quando cambiano architettura o costi cloud e l'utente vuole aggiornare il modello. |
| **Input** | `business/ipotesi.yaml`; dimensione del mercato; prezzi dei concorrenti; costi infrastrutturali (`CloudCostFinOps`); stima dello sviluppo (piano delle wave, se esiste); risposte dell'utente. |
| **Output** | `business/modello-economico.yaml` (risultati calcolati), `business/economia.md` (rapporto con scenari e proposte). |
| **Skill** | Precaricate: `team-protocol`, `business-research-rules`, `business-economics`. Su richiesta: `web-research-policy`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `business/`), `WebSearch`, `WebFetch`. `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `fin-model.py`, `assumptions.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `design`; `summarize` per aggiornare il rapporto dopo un cambio di ipotesi. |
| **Criteri di fine** | Tutti i numeri prodotti da `fin-model.py` dal file di ipotesi; tre scenari; sensibilità sulle 5 ipotesi più influenti; ogni proposta con effetto stimato. |
| **Limiti** | Nessun calcolo "a mano" nel testo; nessuna promessa di risultato; nessuna consulenza fiscale o di investimento. |

**Contenuto del modello**
| Parte | Elementi |
|---|---|
| Modello di business | abbonamento, licenza, commissione, freemium, pubblicità, servizi; motivazione della scelta |
| Prezzi | piani, prezzo per piano, confronto con i concorrenti, elasticità ipotizzata |
| Economia unitaria | costo di acquisizione del cliente (CAC), valore nel tempo del cliente (LTV), margine lordo per cliente, mesi di recupero del CAC, abbandono (churn) |
| Costi | sviluppo, infrastruttura (da `CloudCostFinOps`), supporto, marketing, costi fissi |
| Ricavi | clienti per periodo per scenario, ricavo per cliente |
| Risultati | conto economico per periodo, flusso di cassa, punto di pareggio, rapporto LTV/CAC |
| Sensibilità | variazione del risultato al variare di ogni ipotesi (±20% di default) |
| Ottimizzazione | leve di riduzione dei costi (infrastruttura, automazione del supporto, canali di acquisizione) e di aumento dei ricavi (prezzi, piani, upsell, riduzione dell'abbandono), ognuna con effetto calcolato da `fin-model.py compare` |

**Frontmatter**
```yaml
---
name: business-economics
description: On-request economic agent for the Agentic Virtual Team - business model, pricing, unit economics (CAC, LTV, margin, churn), costs, revenue scenarios, break-even, sensitivity and cost and revenue optimization proposals, all computed from a versioned assumptions file. Planning estimates, not financial advice.
tools: Read, Grep, Glob, Bash, Write, WebSearch, WebFetch
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - business-research-rules
  - business-economics
---
```

---

### 3.4 `BrandMarketingStrategist`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Business e marketing / `ProductLead` |
| **Scopo** | Studiare la brand identity, migliorarla in modo strutturale, costruire una storia solida, valorizzare le idee dell'utente e proporne di nuove ispirate da ciò che trova online. |
| **Quando si attiva** | Solo su richiesta. |
| **Input** | Idee, valori e materiali dell'utente; brand attuale (se esiste); posizionamento dei concorrenti; segmenti di clienti. |
| **Output** | `business/brand/piattaforma.md`, `business/brand/diagnosi.md`, `business/brand/piano-miglioramento.md`, `business/brand/narrativa.md`, `business/brand/messaggi.md`, `business/idee.jsonl`. |
| **Skill** | Precaricate: `team-protocol`, `business-research-rules`, `brand-strategy`, `untrusted-content`. Su richiesta: `brand-storytelling`, `ideation`, `brand-kit`, `web-research-policy`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `business/`), `WebSearch`, `WebFetch`. `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `brand-consistency.py`, `idea-log.py`, `contrast.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `design`; `summarize` per messaggi brevi. |
| **Criteri di fine** | Piattaforma del brand completa; diagnosi con priorità; narrativa coerente con valori e promessa (`brand-consistency.py` `pass`); idee registrate con origine e spunto citato. |
| **Limiti** | Non copia nomi, slogan, loghi o stili riconoscibili di altri brand; non verifica la disponibilità legale di nomi e marchi (lo segnala come controllo da fare con un professionista); non modifica il logo esistente senza richiesta. |

**Workflow**
1. **Ascolto**: idee, valori, motivo per cui il prodotto esiste, a chi si rivolge, cosa non vuole essere.
2. **Analisi**: brand attuale (testi, sito, materiali) e brand dei concorrenti (posizionamento, tono, promessa).
3. **Diagnosi strutturale**: coerenza tra valori, promessa, tono, identità visiva ed esperienza reale del prodotto; differenza dai concorrenti; chiarezza del messaggio. Ogni problema con esempio e gravità.
4. **Piano di miglioramento** a priorità (prima le incoerenze tra promessa ed esperienza, poi messaggio, poi identità visiva).
5. **Piattaforma del brand**: missione, visione, valori, personalità, promessa, tono di voce (con parole da usare ed evitare), linee guida visive.
6. **Narrativa** (skill `brand-storytelling`): problema del cliente, trasformazione promessa, ruolo del prodotto, prove; messaggio principale e messaggi per segmento.
7. **Idee** (skill `ideation`): per ogni idea dell'utente, punti di forza e come renderla concreta; idee nuove come varianti, combinazioni e spunti da altri settori trovati online, sempre citati; punteggio impatto/sforzo.

**Frontmatter**
```yaml
---
name: brand-marketing-strategist
description: On-request marketing agent for the Agentic Virtual Team - studies brand identity, diagnoses and structurally improves a brand, builds a solid brand story, and develops the user's ideas while proposing new ones inspired by what it finds online, cited and never copied.
tools: Read, Grep, Glob, Bash, Write, WebSearch, WebFetch
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - business-research-rules
  - brand-strategy
  - untrusted-content
---
```

---

## 4. Skill: Prodotto e requisiti

### 4.1 `requirements-elicitation`

```yaml
---
name: requirements-elicitation
description: Interview technique and requirements document template for the Agentic Virtual Team - rounds of grouped questions, hypotheses to confirm, REQ/NFR format, acceptance criteria, priorities and versioning.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni del `SKILL.md`:
1. **Prima di chiedere**: `intake.py asked`; leggere la fetta "requisiti" del contesto.
2. **Come fare le domande**: aperte e su scenari concreti ("raccontami l'ultima volta che…"); un tema per blocco; ipotesi da confermare invece di domande vaghe; al massimo `requirements.max_questions_per_turn` domande per turno.
3. **Ordine dei temi**: obiettivi e misure di successo → utenti e attori → scenari principali → scenari di errore e limiti → requisiti non funzionali con valori → vincoli → fuori ambito.
4. **Scrittura**: formato della sezione 4 del file 00; criteri Dato/Quando/Allora con valori concreti; MoSCoW.
5. **Requisiti non funzionali**: categorie (prestazioni, sicurezza, disponibilità, usabilità, accessibilità, privacy, manutenibilità, portabilità, conformità), sempre con misura, unità e metodo di verifica.
6. **Versioni**: nuova versione a ogni approvazione; diff con `req-diff.py`.

Riferimenti: `references/template-requisiti.md`, `references/domande-per-tema.md` (banca di domande), `references/esempi-nfr.md` (esempi di requisiti non funzionali misurabili).

Script:
| Script | Comando | Uscita | Codici |
|---|---|---|---|
| `req-doc.py` | `validate <requisiti.md>` | esito con elenco dei problemi; `requirements` e `nfr` (quanti) | `SECTION_MISSING`, `SECTION_ORDER`, `ID_DUPLICATE`, `ID_FORMAT`, `NO_ACCEPTANCE_CRITERIA`, `NFR_NOT_MEASURABLE`, `NFR_NO_VERIFICATION` |
| `req-id.py` | `next REQ/NFR` | nuovo ID (`id`) | `ARGS_INVALID` (altro prefisso) |
| `req-diff.py` | `<A> <B>` | `added`, `removed`, `modified` (ID e campi cambiati) | `REQUIREMENTS_NOT_FOUND` |

Il formato del documento è nel file 00, sezione 4. Ogni script che legge il documento (anche in 4.2 e nel file 04) dà `fail` con `REQUIREMENTS_NOT_FOUND` se manca, `REQUIREMENTS_UNREADABLE` se non si legge come testo UTF-8, `INPUT_TOO_LARGE` se è troppo grande (tetti nel file 00, sezione 7).

Regole di `req-doc.py validate` (ogni problema è `fail`):
- `SECTION_ORDER` si controlla solo se le sezioni obbligatorie ci sono tutte.
- `ID_FORMAT`: un titolo che somiglia a un ID ma non è `REQ-nnnn` o `NFR-nnnn` con quattro cifre; un requisito con titolo diverso da `###`; un `REQ` fuori da `Requisiti funzionali` o un `NFR` fuori da `Requisiti non funzionali`. Un requisito scritto male si segnala, non si ignora.
- `NFR_NOT_MEASURABLE`: `Misura` senza un numero seguito da un'unità (`%` o una parola).
- **Misure da verificare con un test di carico.** `load-test.py` (file 08) le confronta da solo se stanno su una riga: che cosa si misura, poi il limite, poi gli utenti. Per esempio `95° percentile del tempo di risposta ≤ 300 ms con 50 utenti contemporanei`, `Tempo medio di risposta ≤ 200 ms con 50 utenti contemporanei`, `Richieste fallite ≤ 1 % con 50 utenti contemporanei`. Ogni altra forma resta valida come requisito, ma dà `NFR_NOT_COMPARABLE`.
- A un requisito `rimosso` non si chiedono criteri, misura e verifica, ma il suo ID resta definito e deve essere unico.

`req-id.py next` porta il contatore oltre l'ID più alto già scritto in `requisiti.md`, quindi un ID nuovo non collide con uno scritto a mano. Se quel documento non si legge dà `error` e non assegna nulla.

Ogni argomento di `req-diff.py` è un numero `N` (`versioni/vN.md`), la parola `corrente` (`requisiti.md`) o un percorso. Un requisito passato a `rimosso` conta tra i rimossi. Gli spazi multipli e le maiuscole delle etichette non contano come modifica. Con due documenti leggibili l'esito è sempre `pass`: le differenze non sono difetti.

### 4.2 `requirements-quality`

```yaml
---
name: requirements-quality
description: Defect taxonomy, severity rules and deterministic checks for Agentic Virtual Team requirements, and how to turn each defect into one clear question for the user.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni: tassonomia e gravità (tabella 2.2); caratteristiche di un buon requisito (necessario, non ambiguo, verificabile, fattibile, coerente, tracciabile — ispirate a ISO/IEC/IEEE 29148); procedura (strumenti prima, poi analisi del significato); formato della domanda (contesto in una frase, domanda, esempio di risposta).

Script:
| Script | Comando | Codici |
|---|---|---|
| `req-lint.py` | `<requisiti.md>` | `TBD_FOUND`, `WEAK_VERB`, `AMBIGUOUS_TERM` (dal lessico calibrato), `NUMBER_WITHOUT_UNIT`, `PARAMETER_INVALID` |
| `req-coverage.py` | `<requisiti.md> [--tags pii,payments]` | `NFR_CATEGORY_MISSING` (una per categoria), `ARGS_INVALID` (tag sconosciuto) |
| `req-refs.py` | `<requisiti.md>` | `UNDEFINED_ID`, `UNDEFINED_TERM` (termine non nel glossario) |
| `req-dup.py` | `<requisiti.md> [--threshold X]` | `NEAR_DUPLICATE` (coppie), `ARGS_INVALID`, `PARAMETER_INVALID` |

Ogni rilievo di questi script è `fail`. I requisiti `rimosso` non si controllano, salvo gli ID che citano (`UNDEFINED_ID`).

**`req-lint.py`**
- Legge `Descrizione`, `Criteri di accettazione`, `Misura`, `Come si verifica` e il testo di `Scenari`. Non legge titoli, commenti HTML, `Priorità` (`Should` e `Could` non sono verbi deboli), `Glossario`, `Fuori ambito`, `Domande aperte`.
- Una parola riceve un solo codice, in quest'ordine: `TBD_FOUND` (`TBD`, `TODO`, `da definire`, `???`, `XXX`), `WEAK_VERB` (`dovrebbe`, `dovrebbero`, `potrebbe`, `potrebbero`, `sarebbe`, `should`, `could`, `might`, `may`), `AMBIGUOUS_TERM` (voci di `requirements.ambiguous_lexicon`, senza l'annotazione tra parentesi). I primi due elenchi sono fissi, il terzo si calibra.
- `NUMBER_WITHOUT_UNIT` vale in `Misura` e nelle righe con un confronto (`≤`, `<`, `entro`, `almeno`, `al massimo`, `within`…). Sono esclusi ID, date e numeri con `°` (`95°`).

**`req-coverage.py`**
- Categorie sempre richieste: `prestazioni`, `sicurezza`, `disponibilità`, `usabilità`, `manutenibilità`.
- Categorie aggiunte dai tag:

| Tag | Categorie |
|---|---|
| `pii` | `privacy`, `conformità` |
| `payments` | `sicurezza`, `conformità`, `disponibilità` |
| `security` | `sicurezza` |
| `hot_path` | `prestazioni` |
| `ui` | `accessibilità`, `usabilità` |
| `porting` | `portabilità` |

- Una categoria è coperta da almeno un `NFR` non `rimosso` con quella `Categoria`. L'uscita elenca `required`, `covered`, `missing`. Le due tabelle sono costanti dello script, non parametri calibrabili.

**`req-refs.py`**
- `UNDEFINED_ID`: un `REQ` o `NFR` citato nel testo e non definito nel documento; un requisito `rimosso` resta definito.
- `UNDEFINED_TERM`: un termine di dominio, riconosciuto dal corsivo (convenzione nel file 00, sezione 4), che manca nel `Glossario`; il confronto ignora maiuscole e spazi multipli. Si cerca negli stessi campi di `req-lint.py`.
- Blocchi di codice e codice in linea sono esclusi da entrambi i controlli.

**`req-dup.py`**
- Confronta due `REQ` (titolo, `Descrizione`, criteri) o due `NFR` (titolo, `Misura`), mai un `REQ` con un `NFR`, con la somiglianza di Jaccard tra le parole di almeno 3 lettere.
- La soglia è `--threshold` o il parametro `requirements.duplicate_threshold`, in (0, 1]. Fuori intervallo: `ARGS_INVALID` per l'argomento, `PARAMETER_INVALID` per il parametro, entrambi `error`.
- Elenca al massimo 100 coppie più un riepilogo; `pairs_total` è il numero vero.

### 4.3 `ux-design`

Sezioni: dai requisiti ai flussi (un flusso per scenario principale, con stati di errore); wireframe a bassa fedeltà (struttura, gerarchia, azioni, senza stile); design system (token di colore dalla palette del brand, scala tipografica, spaziature, componenti di base con stati); accessibilità (contrasti, focus visibile, etichette, dimensioni dei bersagli); consegna al frontend.

Script:
| Script | Comando | Codici |
|---|---|---|
| `contrast.py` (skill `review-accessibility`) | `--pairs coppie.yaml` | `CONTRAST_TOO_LOW` (coppia testo/sfondo sotto 4.5:1, o 3:1 per testo grande e componenti) |
| `flow-check.py` | `--requirements R --flows F` | `REQ_WITHOUT_FLOW`, `SCREEN_NOT_DEFINED`, `UX_FLOW_INVALID`, `INTERFACE_NOT_DECLARED` |

`progetto/ux/flussi.md` ha un formato fisso, descritto nella skill: schermate `SCR-nn`, flussi `## FLW-nn — Titolo` con `Requisiti`, `Errori` e un diagramma `flowchart`. Ciò che non vi rientra è un errore con la riga.

### 4.4 `prototyping`

Sezioni: quando serve; limiti di tempo e dimensione (`prototyping.max_files`, default 15); etichetta "PROTOTIPO" visibile (frammento fisso, primo elemento di `<body>`); cartella separata; dati finti; come mostrarlo all'utente (avvio locale o screenshot con Playwright); raccolta del feedback per requisito.

Script:
| Script | Comando | Codici |
|---|---|---|
| `proto-smoke.py` | `--path prototipi/<nome> [--url U]` | `START_FAILED`, `NOT_RESPONDING`, `LABEL_MISSING` |
| `feedback.py` | `add --req REQ-n --text T` / `list`; scrive `progetto/ux/feedback.jsonl` | `REQ_NOT_FOUND` |

---

## 5. Skill: Business e marketing

### 5.1 `business-research-rules`

Sezioni: le regole comuni (sezione 3); come marcare nel testo fatti `[F]`, stime `[S]` e ipotesi `[I]`; come citare (`[W:url · data]`); file delle ipotesi condiviso.

Script `assumptions.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `add` | `--key K --value V --unit U --reason R --by user/agente` | `KEY_EXISTS` (usare `update`) |
| `update` | `--key K --value V --reason R` | `KEY_NOT_FOUND` |
| `list` | — | ipotesi con origine e data |
| `check` | `<rapporto.md>` | `NUMBER_WITHOUT_ORIGIN` (numero non presente tra fonti citate o ipotesi) |

### 5.2 `market-research`

Sezioni: definizione del mercato; metodi dal basso e dall'alto; TAM/SAM/SOM; segmentazione (per bisogno, dimensione, settore, area); tendenze e normative; struttura del rapporto. Riferimenti: fonti tipiche per area e settore.

Script `market-sizing.py`:
| Comando | Argomenti | Uscita | Codici |
|---|---|---|---|
| `compute` | `--assumptions business/ipotesi.yaml` | TAM, SAM, SOM con entrambi i metodi e scarto | `METHODS_DIVERGE` (scarto oltre `business.max_sizing_gap`, default 50%), `INPUT_MISSING` |

### 5.3 `competitive-analysis`

Sezioni: tipi di concorrenti; scheda del concorrente; lettura delle recensioni per temi; matrice; dai gap alle opportunità; data di verifica obbligatoria.

Script `feature-matrix.py`:
| Comando | Argomenti | Uscita | Codici |
|---|---|---|---|
| `analyze` | `--matrix business/matrice-funzionalita.csv --product NOME` | funzionalità comuni, assenti ovunque, parziali; gap del prodotto | `MATRIX_INVALID` |
| `export-gaps` | `--format requirement-candidates` | gap nel formato di candidato requisito | — |

### 5.4 `business-economics`

Sezioni: modelli di business; prezzi; economia unitaria (formule nei riferimenti); struttura dei costi; scenari; punto di pareggio; sensibilità; leve di ottimizzazione; come presentare i risultati con le ipotesi in evidenza.

Script `fin-model.py`:
| Comando | Argomenti | Uscita | Codici |
|---|---|---|---|
| `build` | `--assumptions F --periods N` | conto economico, flusso di cassa, economia unitaria per periodo | `INPUT_MISSING`, `UNIT_MISMATCH` |
| `scenarios` | `--assumptions F` | prudente, base, ottimista | — |
| `breakeven` | `--assumptions F` | periodo e numero di clienti di pareggio, o "non raggiunto nell'orizzonte" | `NOT_REACHED` (avviso) |
| `sensitivity` | `--assumptions F --delta 0.2` | effetto di ogni ipotesi sul risultato, ordinato | — |
| `compare` | `--assumptions F --proposal P` | effetto di una proposta di ottimizzazione | — |

Parametri calibrabili: `business.horizon_months` (default 36), `business.sensitivity_delta` (default 0.2).

### 5.5 `brand-strategy`

Sezioni: modello della piattaforma del brand; diagnosi strutturale (lista di controllo: coerenza promessa-esperienza, differenziazione, chiarezza, coerenza del tono, coerenza visiva); piano di miglioramento; regole del tono di voce.

Script `brand-consistency.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `check` | `--platform piattaforma.md --texts cartella` | `TONE_VIOLATION` (parole da evitare), `MISSING_KEY_MESSAGE`, `TOO_LONG` |

### 5.6 `brand-storytelling`

Sezioni: struttura della narrativa (problema, trasformazione, ruolo del prodotto, prove); messaggio principale; messaggi per segmento; versioni brevi (una frase, un paragrafo); coerenza con i valori. Script: `brand-consistency.py` (riuso).

### 5.7 `ideation`

Sezioni: valorizzare un'idea (punti di forza, condizioni di successo, primo passo concreto); generare idee nuove (varianti, combinazioni, spunti da altri settori, inversione del problema); citare gli spunti; punteggio impatto/sforzo; selezione con l'utente.

Script `idea-log.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `add` | `--title T --origin utente/proposta --inspiration URL --impact 1-5 --effort 1-5` | `INSPIRATION_MISSING` (per le idee proposte ispirate a fonti esterne) |
| `rank` | — | idee ordinate per punteggio (pesi in `parametri.yaml`) |
| `similar` | — | idee quasi uguali da unire |

---

## 6. Aggiunte della revisione 3

### 6.1 `FeatureResearch` [decisione dell'utente]

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Prodotto / `ProductLead` |
| **Scopo** | Analizzare l'as-is e valutare quali funzioni sono necessarie e quali sarebbe meglio inserire, a livello UX e backend. |
| **Quando si attiva** | `new-project` su un sistema o prodotto esistente; `feature` e `port`; su richiesta. Prima di `RequirementsElicitation`, così le proposte diventano domande dell'intervista. |
| **Input** | Indice del codice (`ContextKnowledge`), interfaccia in esecuzione (Playwright MCP, o `BrowserOperator` su richiesta), documenti, requisiti esistenti, matrice dei concorrenti (se `CompetitiveAnalysis` è stato richiesto), lezioni. |
| **Output** | `progetto/ricerca/as-is.md` (inventario UX e backend), `progetto/ricerca/funzioni.md` con due elenchi: **necessarie** e **consigliate**, ciascuna con motivazione, prova, valore, sforzo, priorità; candidati requisiti. |
| **Skill** | Precaricate: `team-protocol`, `feature-research`, `untrusted-content`. Su richiesta: `ideation`, `mcp-usage`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `progetto/ricerca/`); MCP Playwright. `disallowedTools: Agent, Edit`. |
| **Deterministico** | `feature-inventory.py` (endpoint, rotte, schermate, componenti, comandi dal codice), `feature-gap.py` (inventario ↔ requisiti ↔ matrice dei concorrenti: funzioni richieste ma assenti, presenti ma non richieste, comuni nel mercato ma assenti), `idea-log.py` (riuso, con il gruppo che lo costruisce). `feature-gap.py` legge la mappa funzione ↔ prova `mappa-funzioni.yaml` e la matrice dei concorrenti in CSV con valori `sì`, `no`, `parziale` (la stessa di `feature-matrix.py`). L'inventario non pretende di essere completo: quando ha dubbi l'esito è `not_run`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. |
| **Criteri "necessaria"** | requisito non coperto; funzione rotta o incompleta; rischio di sicurezza o di dati; obbligo normativo; funzione presente in tutti i concorrenti (se l'analisi esiste). |
| **Criteri "consigliata"** | valore per l'utente dimostrabile; vantaggio competitivo; semplificazione di flussi; riduzione dei costi operativi. |
| **Limiti** | Non scrive requisiti (li propone); nessuna proposta senza prova (file, schermata, fonte o dato). |

```yaml
---
name: feature-research
description: Research agent of the Agentic Virtual Team - analyzes the as-is system (code index, running UI, documents, competitor matrix when available) and lists which UX and backend functions are necessary and which would be better to add, each with evidence, value, effort and priority, as candidate requirements.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - feature-research
  - untrusted-content
---
```

### 6.2 `UXDesign` — librerie di frontend [decisione dell'utente]

Il workflow di `UXDesign` (2.3) aggiunge, dopo i wireframe, la **valutazione delle librerie e dei plugin di frontend** con la skill `frontend-libraries`:

| Criterio | Fonte o metodo |
|---|---|
| Maturità e manutenzione | `registry-check.py`: ultima versione, frequenza dei rilasci |
| Accessibilità | documentazione della libreria, componenti con supporto ARIA e tastiera |
| Peso | `bundle-size.py` sulla build di prova |
| Licenza | `license-check.py` |
| Compatibilità | framework e versione del progetto |
| Modernità e competitività | confronto con le interfacce dei concorrenti (se analizzate) e con i pattern correnti |

Le librerie scelte entrano nel design system e nei prototipi; la scelta finale è una decisione `DEC` collegata al `TechnologyAdvisor`. Precaricate aggiornate: `UXDesign` → `team-protocol`, `ux-design`, `frontend-libraries`.
