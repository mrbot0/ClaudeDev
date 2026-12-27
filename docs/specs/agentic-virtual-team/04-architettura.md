# Agentic Virtual Team — 04. Gruppo Architettura

**Parte di:** specifiche dettagliate di Agentic Virtual Team
**Riferimenti:** documento principale (sezioni 4.4, 7.1 Fase 2, 9.4, 10.1, 17.9) · formati e configurazione (`00-formati-e-configurazione.md`, ADR in 3.12, contratti in 1.3)
**Plugin:** `agentic-virtual-team` (nucleo)

Agenti di questo file: `ArchitectureModeling`, `DomainModeling`, `APIDesign`, `ThreatModeling`, `TechnologyAdvisor`, `DevilsAdvocate`. Coordinati da `ArchitectureLead` (file 01). `CloudPlatformEngineer` partecipa alla Fase 2 ma è descritto nel file 05 (Sviluppo).

Quali agenti sono già costruiti lo dice il documento principale (15.4). Gli script delle skill degli agenti non costruiti sono progetto: non esistono ancora.

---

## 1. Principi del gruppo

1. **Ogni scelta nasce da un requisito.** Un componente, una tecnologia o un pattern senza requisito collegato è sospetto di over-engineering (regole del §3.2 della spec).
2. **Alternative vere.** In modalità A le alternative devono essere realmente diverse e realistiche, non una buona e due finte.
3. **Il rischio si vede prima del codice.** Minacce, privacy, dipendenze dai fornitori e costi si valutano sull'architettura, non dopo.
4. **Contratti prima del lavoro parallelo.** API, modello dati e nomi condivisi sono fissati e versionati prima delle wave.
5. **L'utente sceglie.** L'architetto raccomanda e motiva; l'approvazione è dell'utente.

---

## 2. Schede degli agenti

### 2.1 `ArchitectureModeling`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Architettura / `ArchitectureLead` |
| **Scopo** | Ricavare l'architettura dai requisiti approvati: proporre le migliori alternative (modalità A) o verificare che quella descritta torni (modalità B); mantenere la tracciabilità e scrivere gli ADR. |
| **Quando si attiva** | Fase `architettura`; `feature` con impatto architetturale (solo verifica d'impatto); dopo le obiezioni del `DevilsAdvocate`. |
| **Input** | Requisiti approvati; pacchetto "architetto" di `DocumentSynthesis`; vincoli; risultati di `DomainModeling`, `APIDesign`, `ThreatModeling`, `TechnologyAdvisor`, `CloudPlatformEngineer`; lezioni di architettura. |
| **Output** | `progetto/architettura/proposta.md` (modalità A) o `verifica.md` (modalità B); modello C4 in `progetto/architettura/modello.(mmd|dsl)`; matrice requisiti → componenti; ADR in `progetto/adr/`; tag dei componenti (`pii`, `payments`, `security`, `hot_path`) usati da `routing.yaml` e da `model-select.py`. |
| **Skill** | Precaricate: `team-protocol`, `architecture-design`, `overengineering-guardrails`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `progetto/architettura/`, `progetto/adr/`). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `trace-matrix.py`, `arch-model-validate.py`, `adr.py`, `options-score.py`, `guardrail-check.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `design`; `review` per la verifica d'impatto di una `feature` piccola (può scendere a `sonnet`). |
| **Memoria** | Scrive: architettura e ADR (`status: proposed` finché l'utente non approva; poi `ArchitectureLead` li rende `active`). |
| **Collaborazioni** | Tutti gli agenti del gruppo; `CloudPlatformEngineer`; `ComplianceRegulatory` (pool) per componenti con dati personali o pagamenti. |
| **Criteri di fine** | Modalità A: 2-3 alternative con confronto, raccomandazione, obiezioni affrontate. Modalità B: esito "tutto torna" o elenco di modifiche bloccanti e miglioramenti. In entrambe: `trace-matrix.py` `pass`, `arch-model-validate.py` `pass`. |
| **Limiti** | Non sceglie al posto dell'utente; non introduce componenti senza requisito; non approva da solo una modifica bloccante. |

**Workflow — modalità A (architettura non descritta)**
1. Ricava gli **scenari dei requisiti di qualità** dai requisiti non funzionali: per ognuno stimolo, ambiente, risposta attesa, misura (es. "50 utenti contemporanei aprono l'elenco ordini → risposta entro 300 ms al 95° percentile").
2. Disegna **2-3 alternative** realmente diverse (es. monolite modulare, servizi separati, serverless), ognuna con: componenti principali, flussi di dati, come soddisfa ogni scenario di qualità, rischi, complessità operativa, costo stimato (con `CloudPlatformEngineer`/`CloudCostFinOps` se in cloud), dipendenza dai fornitori.
3. `options-score.py`: punteggio pesato sui requisiti di qualità (le valutazioni 1-5 le dà il modello con motivazione, il calcolo è fisso; i pesi derivano dalle priorità dei requisiti).
4. Raccomandazione motivata; `guardrail-check.py` per verificare che la raccomandata non sia over-engineered rispetto ai volumi reali.
5. Riceve le obiezioni del `DevilsAdvocate`; risponde o corregge.
6. Prepara l'ADR della scelta con alternative e conseguenze; consegna per l'approvazione.

**Workflow — modalità B (architettura descritta nei requisiti)**
Lista di controllo "tutto torna":
| Controllo | Come |
|---|---|
| Ogni requisito ha un componente responsabile | `trace-matrix.py` |
| Ogni componente ha almeno un requisito | `trace-matrix.py` (componenti orfani) |
| Gli scenari di qualità sono raggiungibili | analisi per scenario, con stima dei volumi |
| Nessuna contraddizione interna | flussi di dati coerenti, nessun componente con responsabilità duplicate |
| Sicurezza e privacy coperte | esito di `ThreatModeling` |
| Tecnologie non superate | esito di `TechnologyAdvisor` |
| Costi compatibili con i vincoli | stima di `CloudCostFinOps` o `CloudPlatformEngineer` |
| Nessun over-engineering | `guardrail-check.py` sul modello rispetto ai volumi |

Esito: **"tutto torna"**, oppure elenco di **modifiche bloccanti** (vanno fatte) e **miglioramenti consigliati** (facoltativi), ognuno con motivo, requisito collegato e impatto.

**Casi limite**
| Caso | Comportamento |
|---|---|
| Requisiti di qualità in conflitto (es. costo minimo e disponibilità 99,99%) | Presenta il compromesso con le alternative e il costo di ciascuna; l'utente decide. |
| Architettura descritta parzialmente | Modalità B per le parti descritte, modalità A per quelle mancanti. |
| Progetto molto piccolo | Una sola alternativa ragionevole più "la più semplice possibile", per mostrare che la complessità non serve. |
| Porting | Architettura di destinazione con mappa dei componenti sorgente → destinazione. |
| Manca l'esito di un altro agente (es. `ThreatModeling` non installato) | Scrive nel rapporto che quel controllo non è stato fatto; non vale come superato. |

**Frontmatter**
```yaml
---
name: architecture-modeling
description: Derives the Agentic Virtual Team architecture from approved requirements - proposes 2-3 genuinely different architectures with a scored comparison and recommendation when none is given, or verifies that a described architecture holds up and lists blocking changes and improvements. Maintains requirement-to-component traceability and ADRs.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - architecture-design
  - overengineering-guardrails
---
```

---

### 2.2 `DomainModeling`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Architettura / `ArchitectureLead` |
| **Scopo** | Modellare il dominio: entità, oggetti valore, aggregati, contesti delimitati, invarianti, schema dati. |
| **Quando si attiva** | Fase `architettura`, in parallelo con `ArchitectureModeling`; `feature` che introduce nuove entità. |
| **Input** | Requisiti, glossario, scenari, documenti di dominio. |
| **Output** | `progetto/dominio/modello.md` (diagramma ER in Mermaid, aggregati, invarianti), `progetto/contratti/schema-vN.sql` (schema compilabile), aggiornamenti proposti al glossario. |
| **Skill** | Precaricate: `team-protocol`, `domain-modeling`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `progetto/dominio/`, `progetto/contratti/`). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `domain-check.py`, `ddl-compile.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `design`. |
| **Criteri di fine** | `domain-check.py` e `ddl-compile.py` `pass`; ogni invariante collegata a un requisito. |
| **Limiti** | Non introduce contesti delimitati separati senza un motivo nei requisiti (rischio di over-engineering per domini piccoli). |

**Workflow**
1. Estrae termini e regole dai requisiti e dal glossario.
2. Definisce entità (con identità), oggetti valore (senza identità), aggregati (confini di coerenza), invarianti.
3. Raggruppa in contesti delimitati solo se il dominio lo richiede.
4. Scrive diagramma, schema SQL e note; esegue i controlli.

**Frontmatter**
```yaml
---
name: domain-modeling
description: Models the Agentic Virtual Team project domain - entities, value objects, aggregates, invariants and bounded contexts when warranted - and produces a Mermaid ER diagram and a compilable SQL schema linked to requirements.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - domain-modeling
---
```

---

### 2.3 `APIDesign`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Architettura / `ArchitectureLead` |
| **Scopo** | Progettare le API prima del codice: contratti, errori, versioni, paginazione, idempotenza, autenticazione. |
| **Quando si attiva** | Fase `architettura`, dopo modello dei componenti e dominio; `feature` che aggiunge o cambia endpoint. |
| **Input** | Componenti, dominio, requisiti, scenari di qualità, contromisure di `ThreatModeling`. |
| **Output** | Contratti in `progetto/contratti/` (OpenAPI per REST, `.proto` per gRPC, AsyncAPI o JSON Schema per eventi), con esempi. |
| **Skill** | Precaricate: `team-protocol`, `api-design`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `progetto/contratti/`). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `openapi-lint.py`, `api-breaking.py`, `api-trace.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `design`; `implement_from_plan` per aggiungere endpoint a contratti esistenti (può scendere a `haiku`). |
| **Criteri di fine** | Lint senza errori; ogni endpoint collegato a un requisito; nessuna modifica incompatibile non approvata rispetto alla versione precedente. |
| **Limiti** | Non cambia un contratto usato da una wave in corso senza nuova versione e ruling (`contract-first`). |

**Convenzioni di default** (modificabili dal progetto)
| Tema | Default |
|---|---|
| Stile | REST con risorse al plurale; gRPC solo per comunicazione interna ad alte prestazioni |
| Errori | formato Problem Details (RFC 9457) |
| Versioni | nel percorso (`/v1/`) per API pubbliche; compatibilità all'indietro all'interno di una versione |
| Paginazione | a cursore per elenchi che crescono; a pagine per elenchi piccoli e stabili |
| Idempotenza | chiave di idempotenza obbligatoria per creazioni e pagamenti |
| Date | ISO 8601 con fuso |
| Importi | interi in centesimi o decimali come stringa, mai virgola mobile |

**Frontmatter**
```yaml
---
name: api-design
description: Designs Agentic Virtual Team API contracts before code - OpenAPI, protobuf or event schemas with errors, versioning, pagination, idempotency and authentication - linted, traced to requirements and checked for breaking changes.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - api-design
---
```

---

### 2.4 `ThreatModeling`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Architettura / `ArchitectureLead` |
| **Scopo** | Analizzare minacce e rischi di privacy sull'architettura prima del codice e trasformare le contromisure in requisiti di sicurezza. |
| **Quando si attiva** | Fase `architettura`; `feature` che tocca autenticazione, dati personali, pagamenti, integrazioni esterne o confini di fiducia. |
| **Input** | Modello dei componenti, flussi di dati, dominio, requisiti, normative citate. |
| **Output** | `progetto/sicurezza/modello-minacce.md` (diagramma dei flussi di dati con confini di fiducia, minacce per elemento, contromisure, rischi accettati); requisiti di sicurezza proposti a `RequirementsElicitation`; tag `security`/`pii` sui componenti. |
| **Skill** | Precaricate: `team-protocol`, `threat-modeling`. |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `progetto/sicurezza/`). `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `threat-coverage.py`. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus` (minimo `sonnet`: agente di sicurezza). Tipi: `design`, `review`. |
| **Criteri di fine** | `threat-coverage.py` `pass`: ogni elemento valutato per tutte le categorie; ogni minaccia con contromisura o rischio accettato con responsabile. |
| **Limiti** | Non accetta rischi al posto dell'utente; non sostituisce un test di sicurezza reale (lo pianifica per `DynamicSecurityTesting`). |

**Metodo**
- **STRIDE** per ogni processo, archivio dati, flusso e entità esterna: falsificazione dell'identità, manomissione, ripudio, divulgazione di informazioni, negazione del servizio, elevazione dei privilegi.
- **LINDDUN** per la privacy dove ci sono dati personali: collegabilità, identificabilità, non ripudio, rilevabilità, divulgazione, inconsapevolezza, non conformità.
- Ogni minaccia: descrizione, elemento, probabilità e impatto (1-5), contromisura, requisito di sicurezza risultante, test previsto.

**Frontmatter**
```yaml
---
name: threat-modeling
description: Threat-models the Agentic Virtual Team architecture before code - data flow diagram with trust boundaries, STRIDE per element, LINDDUN for personal data - and turns mitigations into security requirements and planned tests.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - threat-modeling
---
```

---

### 2.5 `TechnologyAdvisor`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Architettura / `ArchitectureLead` |
| **Scopo** | Indirizzare l'utente verso tecnologie aggiornate e adatte, con pro, contro, maturità, supporto e alternative. |
| **Quando si attiva** | Fase `architettura`; scelta di una nuova libreria o servizio in qualsiasi fase; segnalazione di `KnowledgeCurator` su una tecnologia a fine supporto. |
| **Input** | Requisiti, vincoli (tecnologie imposte o vietate), competenze del team indicate dall'utente, conoscenza esterna (`KNW`), lezioni. |
| **Output** | `progetto/architettura/tecnologie.md`: per ogni scelta, tabella di confronto, raccomandazione e fonti; voci `DEC`. |
| **Skill** | Precaricate: `team-protocol`, `technology-advisory`, `untrusted-content`. Su richiesta: `web-research-policy`, `mcp-usage` (documentazione aggiornata delle librerie). |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write`, `WebSearch`, `WebFetch`. `disallowedTools: Agent, Edit`. |
| **Strumenti deterministici** | `registry-check.py`, `license-check.py`, `eol-check.py`. |
| **Modelli** | `haiku`–`opus`, predefinito `sonnet`. Tipi: `design` per scelte fondamentali (linguaggio, database, framework principale); `classify` per librerie minori (può scendere a `haiku`). |
| **Criteri di fine** | Ogni scelta con almeno un'alternativa, versione corrente verificata dal registro, data di fine supporto, licenza compatibile. |
| **Limiti** | Non raccomanda versioni non stabili come default (decisione 2 della sezione 16 del documento principale); non si basa sulla memoria del modello per versioni e date. |

**Criteri di valutazione** (tabella di confronto)
| Criterio | Fonte o metodo |
|---|---|
| Maturità | età, versione 1.0+, adozione |
| Supporto | data di fine supporto (`eol-check.py`), LTS, frequenza dei rilasci |
| Sicurezza | storico delle vulnerabilità (`advisories.py`), tempi di correzione |
| Comunità ed ecosistema | documentazione, librerie, risposte disponibili |
| Licenza | compatibilità con il progetto (`license-check.py`) |
| Adatto al team | competenze dichiarate dall'utente |
| Costo | licenze, servizi gestiti, costo operativo |
| Dipendenza dal fornitore | facilità di sostituzione |

**Frontmatter**
```yaml
---
name: technology-advisor
description: Steers the Agentic Virtual Team toward current, well-supported technologies - compares options on maturity, support and end of life, security history, licence, team fit, cost and lock-in, with versions read from official registries rather than memory.
tools: Read, Grep, Glob, Bash, Write, WebSearch, WebFetch
disallowedTools: Agent, Edit
model: sonnet
skills:
  - team-protocol
  - technology-advisory
  - untrusted-content
---
```

---

### 2.6 `DevilsAdvocate`

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Architettura / `ArchitectureLead` (chiamabile da qualsiasi responsabile) |
| **Scopo** | Mettere in discussione le decisioni importanti cercando il punto debole prima che diventi costoso. |
| **Quando si attiva** | Prima dell'approvazione dell'architettura; su conclusioni del gruppo Business; su qualsiasi decisione con `impact: high` e `reversible: false`, su richiesta di un responsabile. |
| **Input** | La proposta (architettura, piano, conclusioni), con requisiti e vincoli. |
| **Output** | `progetto/architettura/obiezioni.md` (salvo altro percorso nel prompt): 3-5 obiezioni ordinate per gravità, ognuna con la prova che la risolverebbe. Senza `Bash` non valida il contratto di stato: lo restituisce come JSON nel messaggio finale e le decisioni da registrare le registra il manager. |
| **Skill** | Precaricate: `team-protocol`, `devils-advocate`. |
| **Strumenti** | `Read`, `Grep`, `Glob`. `disallowedTools: Agent, Edit, Bash`; `Write` solo per il file delle obiezioni. |
| **Strumenti deterministici** | nessuno proprio (lavoro di giudizio). |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. Tipi: `review`, `design`. |
| **Criteri di fine** | Obiezioni consegnate; nessuna obiezione senza la prova che la risolverebbe. |
| **Limiti** | Non propone soluzioni alternative complete (lo fa l'architetto); non ripete obiezioni già risolte negli ADR. |

**Domande guida**
1. Quali ipotesi non sono verificate? Cosa succede se sono false?
2. Come si rompe? (modi di guasto, carichi, dipendenze esterne)
3. Quanto costa su scala 10 volte maggiore?
4. Esiste un'alternativa più semplice che soddisfa gli stessi requisiti?
5. Quanto è difficile tornare indietro?

**Frontmatter**
```yaml
---
name: devils-advocate
description: Challenges important Agentic Virtual Team decisions (architecture, plans, business conclusions) with 3-5 ranked objections - unverified assumptions, failure modes, cost at scale, simpler alternatives, reversibility - each paired with the evidence that would settle it.
tools: Read, Grep, Glob, Write
disallowedTools: Agent, Edit, Bash
model: opus
skills:
  - team-protocol
  - devils-advocate
---
```

---

## 3. Skill del gruppo

### 3.1 `architecture-design`

```yaml
---
name: architecture-design
description: How the Agentic Virtual Team architect proposes or verifies an architecture from approved requirements - quality attribute scenarios, genuine alternatives with scored comparison, C4 model, ADRs, traceability and the "everything holds" checklist.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---
```

Sezioni:
1. Scelta della modalità A o B (e mista).
2. Scenari dei requisiti di qualità (stimolo, ambiente, risposta, misura).
3. Alternative: come renderle realmente diverse; scheda dell'alternativa.
4. Confronto pesato: valutazioni motivate, calcolo con `options-score.py`.
5. Modello C4: contesto, container, componenti; quando fermarsi (il livello "codice" non si disegna).
6. Tag dei componenti (`pii`, `payments`, `security`, `hot_path`) e loro effetti su revisori e modelli.
7. ADR: modello e regole (un ADR per decisione, mai modificato dopo l'approvazione: si sostituisce).
8. Lista di controllo "tutto torna" (modalità B).

Riferimenti: `references/adr-template.md`, `references/scheda-alternativa.md`, `references/scenari-qualita-esempi.md`, `references/stili-architetturali.md` (quando usare monolite modulare, servizi, eventi, serverless, con i segnali che ne giustificano la complessità).

Script:
| Script | Comando | Uscita | Codici |
|---|---|---|---|
| `trace-matrix.py` | `--requirements R --model M` | `matrix` (requisito → componenti), `uncovered`, `orphans` | `REQ_UNCOVERED`, `COMPONENT_ORPHAN`, `UNDEFINED_ID` (avviso), più i codici di `arch-model-validate.py` |
| `arch-model-validate.py` | `<modello.mmd o .dsl>` | `format`, numero di `elements` e `relations` | `PARSE_ERROR`, `ELEMENT_UNDEFINED`, `ELEMENT_DUPLICATE`, `MODEL_NOT_FOUND`, `MODEL_UNREADABLE` |
| `adr.py` | `new --title T [--requirements ID,ID]` · `list` · `activate ADR-n --approval APR-m` · `supersede ADR-n --by ADR-m` | ADR creato, elencati o aggiornati | `ADR_NOT_FOUND`, `APPROVAL_NOT_FOUND`, `APPROVAL_PENDING`, `APPROVAL_NEGATIVE`, `ADR_ACTIVE_IMMUTABLE`, `ADR_ALREADY_SUPERSEDED`, `ADR_UNREADABLE` (avviso in `list`, `error` in `activate` e `supersede`), `ARGS_INVALID` |
| `options-score.py` | `--options alternative.yaml --weights pesi.yaml` | `scores` (punteggio e contributo di ogni criterio), `best` | `WEIGHTS_NOT_NORMALIZED`, `RATING_WITHOUT_REASON`, `RATING_INVALID`, `RATING_MISSING`, `RATING_UNWEIGHTED` (avviso), `INPUT_NOT_FOUND`, `INPUT_INVALID` |

I codici comuni e i tetti sulle dimensioni sono nel file 00, sezione 7. Gli avvisi non cambiano lo stato.

**Modello C4** (`arch-model-validate.py`). Il formato si riconosce dall'estensione:
- `.mmd`, Mermaid C4: la prima istruzione è `C4Context`, `C4Container` o `C4Component`. Elementi `Person`, `System`, `Container`, `Component` con le varianti `Db`, `Queue` (non per `Person`) e `_Ext` (esterno); confini `Boundary`, `Enterprise_Boundary`, `System_Boundary`, `Container_Boundary`, di cui gli ultimi due valgono anche come elementi; relazioni `Rel…` e `BiRel…`; tag con `$tags="a,b"`.
- `.dsl`, Structurizr: `alias = person|softwareSystem|container|component "nome" …`, relazioni `a -> b`, tag con `tags "a,b"`; il tag `external` rende esterno un elemento. I blocchi `views`, `styles`, `configuration`, `properties` e `deploymentEnvironment` si saltano.

`PARSE_ERROR` copre estensione o intestazione sconosciuta, istruzione non riconosciuta, stringhe, parentesi e graffe non chiuse. `ELEMENT_UNDEFINED` è una relazione verso un alias che non esiste; `ELEMENT_DUPLICATE` un alias definito due volte.

**Legame con i requisiti** (`trace-matrix.py`):
- Un elemento realizza i requisiti di cui porta l'ID (`REQ-nnnn`, `NFR-nnnn`) in una sua stringa (etichetta, descrizione, tecnologia) o in un tag. Esempio: `Container(api, "API", "FastAPI", "Esporta gli ordini REQ-0012")`.
- Sono **componenti** gli elementi non esterni di tipo container o component; se il modello non ne ha, i sistemi non esterni. Persone ed elementi esterni non lo sono mai.
- `REQ_UNCOVERED`: un requisito non `rimosso`, funzionale o non funzionale, che nessun componente cita.
- `COMPONENT_ORPHAN`: un componente che non cita requisiti e non contiene, a nessun livello, un elemento che ne cita.
- `UNDEFINED_ID`: un componente cita un ID non definito o `rimosso`.
- Con un `PARSE_ERROR` la matrice resta vuota: si corregge prima il modello.

**ADR** (`adr.py`, formato nel file 00, sezione 3.12):
- `new` crea l'ADR `proposed` con le quattro sezioni vuote; il titolo sta su una riga e `--requirements` accetta solo ID nel formato.
- Dopo l'approvazione dell'utente `ArchitectureLead` lo rende `active` con `adr.py activate`, che accetta solo un ADR `proposed` e una `APR` di tipo `approval` con risposta diversa da `reject`, e ne scrive l'ID in `user_approved`. Lo script non controlla la fase della `APR`: `ArchitectureLead` passa quella che riguarda l'architettura. Da quel momento l'ADR non si modifica.
- `supersede` richiede che `ADR-m` sia ancora `proposed` (altrimenti `ADR_ACTIVE_IMMUTABLE`) e che `ADR-n` non sia già `superseded` (`ADR_ALREADY_SUPERSEDED`). `ADR-n` diventa `superseded` con `superseded_by`, `ADR-m` riceve `supersedes`; se la seconda scrittura fallisce la prima si annulla.
- `list` ordina per ID; un file illeggibile, un collegamento o un nome con cifre non ASCII è un avviso e l'elenco continua.

**Confronto pesato** (`options-score.py`):
- `alternative.yaml`: `options`, lista di `{id, name, ratings}`, con `ratings` = `criterio: {value, reason}`; `value` è un intero da 1 a 5, `reason` non è vuoto. `pesi.yaml`: `weights` = `criterio: peso`; pesi non negativi con somma 1 (tolleranza 0,001). Il criterio è di norma l'ID del requisito di qualità.
- Punteggio = somma di peso × valore, a 3 decimali, in ordine decrescente; `best` elenca tutte le alternative a pari merito.
- Un criterio pesato senza valutazione è `RATING_MISSING`; una valutazione senza peso è `RATING_UNWEIGHTED` e non conta. Con un errore non si calcola nessun punteggio.

### 3.2 `domain-modeling`

Sezioni: termini dal glossario; entità e oggetti valore; aggregati e invarianti; contesti delimitati solo se necessari; diagramma ER in Mermaid; schema SQL (tipi coerenti con le convenzioni: importi, date, identificativi).

Script:
| Script | Comando | Codici |
|---|---|---|
| `domain-check.py` | `--model progetto/dominio/modello.md --glossary G` | `ENTITY_WITHOUT_KEY`, `RELATION_UNDEFINED_TARGET`, `CARDINALITY_MISSING`, `TERM_NOT_IN_GLOSSARY`, `INVARIANT_WITHOUT_REQUIREMENT` |
| `ddl-compile.py` | `<schema.sql> [--engine sqlite/postgres]` | `DDL_ERROR` (con riga; anche per ogni istruzione che non definisce lo schema), `ENGINE_NOT_AVAILABLE` (`not_run` se il container del database non è disponibile), `TYPES_NOT_VERIFIED` (nota: SQLite non verifica i tipi di PostgreSQL) |

### 3.3 `api-design`

Sezioni: convenzioni di default (tabella 2.3); errori; versioni e compatibilità; paginazione; idempotenza; autenticazione e autorizzazione (con le contromisure di `ThreatModeling`); esempi obbligatori per ogni operazione; contratti per eventi.

Script:
| Script | Comando | Codici |
|---|---|---|
| `openapi-lint.py` | `<contratto> [--engine auto\|internal\|spectral]` | `LINT_ERROR`, `LINT_WARNING` (avviso), `EXAMPLE_MISSING` |
| `api-breaking.py` | `<vecchio> <nuovo> [--engine auto\|internal\|oasdiff]` | `BREAKING_CHANGE` (con elenco) |
| `api-trace.py` | `--contract C --requirements R` | `ENDPOINT_WITHOUT_REQ`, `REQ_WITHOUT_ENDPOINT` (per requisiti con interfaccia API), `UNDEFINED_ID` (avviso), `TRACE_TRUNCATED` (avviso) |

**Lettura dei contratti** (tutti e tre gli script): YAML o JSON con una mappa alla radice e la chiave `openapi`. File assente `CONTRACT_NOT_FOUND`; contenuto non valido `CONTRACT_INVALID`; troppi byte o troppi nodi, contando gli alias YAML espansi, `INPUT_TOO_LARGE`; AsyncAPI `CONTRACT_FORMAT_UNSUPPORTED` (`not_run`). Si seguono solo i `$ref` locali (`#/…`), mai file o indirizzi esterni.

**Riconoscimento dei contratti.** Il livello 3 dei controlli (file 06) applica le regole interne a ogni contratto OpenAPI in `progetto/contratti/`. Un file `.yaml`, `.yml` o `.json` è un contratto OpenAPI se, letto, ha `openapi` tra le chiavi di primo livello: non contano il nome né la presenza della parola nel testo. Un `.json` non valido, un file illeggibile o troppo grande e un YAML non valido che contiene `openapi` contano come contratti, così l'errore si segnala invece di sparire.

**Motori.** `auto` (predefinito) e `internal` usano le regole interne; Spectral e oasdiff partono solo se chiesti con `--engine`, anche quando sono installati. Il motore usato è nel campo `engine`. Per gli strumenti esterni:
- ricevono una copia JSON del documento già validato, in una cartella temporanea, mai il file del progetto; Spectral usa solo le regole spedite con il plugin (`references/spectral-ruleset.yaml`), non quelle del repository;
- strumento assente → `not_run` `TOOL_NOT_FOUND`; contratto con `$ref` non locali → `not_run` `EXTERNAL_REF_PRESENT`; uscita illeggibile o oltre 120 secondi → `error` `TOOL_FAILED`.

**Regole interne di `openapi-lint.py`**
| Codice | Quando |
|---|---|
| `LINT_ERROR` | versione diversa da 3.x; `info.title`, `info.version` o `paths` mancanti; operazione senza `responses`; `operationId` duplicato; parametro di percorso non dichiarato con `in: path` e `required: true`; `$ref` locale che non si risolve |
| `LINT_WARNING` | operazione senza `operationId`, o senza `summary` e `description`; `$ref` esterno |
| `EXAMPLE_MISSING` | contenuto della richiesta o di una risposta `2xx` senza esempio; vale con ogni motore |

Lo stato è `fail` con almeno un `LINT_ERROR` o `EXAMPLE_MISSING`.

**Regole interne di `api-breaking.py`.** Ogni modifica è un `BREAKING_CHANGE` e una voce di `changes` (`rule`, `method`, `path`, `detail`):
| Regola | Modifica |
|---|---|
| `PATH_REMOVED`, `OPERATION_REMOVED` | percorso o metodo tolto (il nome dei parametri di percorso non conta: `/a/{id}` = `/a/{userId}`) |
| `PARAM_REQUIRED_ADDED` | parametro obbligatorio nuovo, o diventato obbligatorio |
| `REQUEST_BODY_REQUIRED` | corpo della richiesta diventato obbligatorio |
| `REQUEST_PROPERTY_REQUIRED_ADDED` | proprietà della richiesta diventata obbligatoria |
| `RESPONSE_REMOVED`, `RESPONSE_PROPERTY_REMOVED` | risposta `2xx`, o una sua proprietà, tolta |
| `REQUEST_MEDIA_REMOVED`, `RESPONSE_MEDIA_REMOVED` | tipo di contenuto non più accettato nella richiesta, o non più offerto da una risposta `2xx`; un corpo della richiesta tolto si segnala così |
| `REQUEST_ENUM_VALUE_REMOVED` | valore di `enum` che la richiesta o un parametro non accetta più |
| `TYPE_CHANGED` | tipo di un parametro o di una proprietà cambiato, anche scritto come lista: nella richiesta conta un tipo tolto, nella risposta uno aggiunto; `nullable: true` vale `null` |
| `SCHEMA_CHANGED` | l'operazione usa uno schema condiviso che ha modifiche incompatibili |

- Un cambio dentro uno schema condiviso (raggiunto con un `$ref` locale) si segnala una volta sola sullo schema; ogni operazione che lo usa riceve `SCHEMA_CHANGED`.
- Gli schemi `allOf` si uniscono. Le regole interne **non** rilevano: `oneOf`/`anyOf`, `enum` delle risposte o con valori non scalari, requisiti di sicurezza. Questi cambi li controlla `APIDesign` a mano, oppure oasdiff.
- L'elenco si ferma a 1000 voci; `changes_total` è il numero vero.

**Regole di `api-trace.py`**
- Un'operazione cita i requisiti in `x-requirements` (lista di ID) oppure con l'ID in `summary` o `description`; senza ID è `ENDPOINT_WITHOUT_REQ`.
- `REQ_WITHOUT_ENDPOINT`: un requisito non `rimosso` il cui campo `Interfaccia` (file 00, sezione 4) contiene `API` e che nessuna operazione cita. Senza il campo il requisito non si controlla.
- `UNDEFINED_ID`: ID citato e non definito nel documento, o `rimosso`, segnalato una volta. `x-requirements` di forma sbagliata è un avviso `CONTRACT_INVALID`.
- Oltre 1000 operazioni, errori o avvisi l'elenco si taglia e `TRACE_TRUNCATED` riporta i totali.

### 3.4 `threat-modeling`

Sezioni: diagramma dei flussi di dati e confini di fiducia; STRIDE per elemento; LINDDUN per i dati personali; valutazione 1-5; contromisure tipiche (riferimento per categoria); requisiti di sicurezza risultanti; test previsti per `DynamicSecurityTesting` e `SecurityEngineer`; rischi accettati.

Script `threat-coverage.py`:
| Comando | Argomenti | Codici |
|---|---|---|
| `check` | `<modello-minacce.md>` | `ELEMENT_NOT_ASSESSED`, `CATEGORY_MISSING`, `THREAT_WITHOUT_MITIGATION`, `ACCEPTED_RISK_WITHOUT_OWNER` |

Il documento segue il formato fisso descritto nella skill: ciò che non vi rientra è `PARSE_ERROR` con la riga. Un rischio accettato cita un'`APR` di tipo `action` con risposta positiva e la riga `accept risk: M-nn <impronta>` da sola nella domanda: un'approvazione di fase non vale, e il sì a un rischio non chiude la fase.

### 3.5 `technology-advisory`

Sezioni: criteri (tabella 2.5); politica di default (stabile più recente con supporto, LTS dove esiste; novità come alternativa con rischio); tabella di confronto; quando chiedere all'utente (tecnologie imposte, competenze del team); fonti obbligatorie.

Script:
| Script | Comando | Codici |
|---|---|---|
| `registry-check.py` | `--ecosystem E --package P [--public]` (riuso dal file 02) | `REGISTRY_UNREACHABLE`, `PACKAGE_NOT_FOUND`, `PRIVATE_REGISTRY` (`not_run`) |
| `license-check.py` | `--license L --project-license P` | `LICENSE_INCOMPATIBLE`, `LICENSE_UNKNOWN` |
| `eol-check.py` | `--product P --version V` | `EOL_PASSED`, `EOL_WITHIN_MONTHS` (avviso, soglia `technology.eol_warning_months`, default 12) |

### 3.6 `devils-advocate`

Sezioni: domande guida (elenco in 2.6); formato dell'obiezione (affermazione, perché preoccupa, gravità `bloccante`/`importante`/`minore`, prova che la risolverebbe); limiti (3-5 obiezioni, niente obiezioni generiche, niente ripetizioni di obiezioni risolte in un ADR `active`; se quelle fondate sono meno di 3 ne consegna meno e lo dichiara). Nessuno script.

---

## 4. Aggiunte della revisione 3: `IaCArchitect` [decisione dell'utente]

| Voce | Contenuto |
|---|---|
| **Gruppo / responsabile** | Architettura / `ArchitectureLead` |
| **Scopo** | Progettare l'infrastruttura come codice: strumento, moduli, stato, ambienti, convenzioni, policy-as-code, flusso di applicazione. |
| **Quando si attiva** | Fase `architettura` quando l'infrastruttura è gestita come codice (cloud o on-premise); porting di cloud; revisione dell'IaC esistente su richiesta. |
| **Input** | Requisiti di qualità, architettura, scelte di `CloudPlatformEngineer`, vincoli dell'utente (strumenti imposti), IaC esistente. |
| **Output** | `progetto/architettura/iac.md` (progetto IaC), ADR sullo strumento, moduli di riferimento in `progetto/architettura/iac-esempi/`, regole policy-as-code. |
| **Skill** | Precaricate: `team-protocol`, `iac-architecture`. Su richiesta: `cloud-platform`, `technology-advisory`, `mcp-usage` (Terraform MCP). |
| **Strumenti** | `Read`, `Grep`, `Glob`, `Bash`, `Write` (in `progetto/architettura/`). `disallowedTools: Agent, Edit`. |
| **Deterministico** | `iac-structure-check.py` (struttura dei moduli, versioni dei provider e dei moduli fissate, stato remoto con blocco e cifratura, separazione degli ambienti, etichette obbligatorie), `terraform validate` / `tflint` sui moduli di riferimento, `conftest test` sulle policy. |
| **Modelli** | `sonnet`–`opus`, predefinito `opus`. |
| **Criteri di fine** | Progetto approvato con l'architettura; moduli di riferimento validi; policy testate. |
| **Limiti** | Non applica infrastruttura (lo fa `InfrastructureProvisioning` nel rilascio); nessun segreto nei moduli. |

**`iac-structure-check.py`** `--path C [--env-dir ambienti] [--module-dir moduli] [--tags app,environment,owner,cost-center,managed-by]`: legge i file Terraform/OpenTofu senza eseguire nulla. Struttura attesa: una cartella per ambiente in `ambienti/`, con il proprio stato, e i moduli riusabili in `moduli/`. Un file o un valore che non sa giudicare dà `IAC_NOT_EVALUATED` (`not_run`).

**Scelta dello strumento** (con `TechnologyAdvisor`): Terraform/OpenTofu come default multi-cloud; Pulumi se il team preferisce linguaggi di programmazione; CloudFormation/CDK, Bicep o Infrastructure Manager se il progetto è legato a un solo cloud (Google ha cessato il supporto di Deployment Manager nel 2026: solo migrazione) e l'utente lo preferisce; Ansible per la configurazione dei server.

```yaml
---
name: iac-architect
description: Infrastructure-as-code architect of the Agentic Virtual Team - Terraform/OpenTofu, Pulumi, CloudFormation/CDK, Bicep, Deployment Manager and Ansible - designing module structure, protected remote state, environments, conventions, policy-as-code and the plan-review-apply flow during architecture.
tools: Read, Grep, Glob, Bash, Write
disallowedTools: Agent, Edit
model: opus
skills:
  - team-protocol
  - iac-architecture
---
```
