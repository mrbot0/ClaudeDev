---
name: architecture-design
description: How the Agentic Virtual Team architect proposes or verifies an architecture from approved requirements - quality attribute scenarios, genuine alternatives with scored comparison, C4 model, ADRs, traceability and the "everything holds" checklist.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# architecture-design

## Quando usare questa skill

Nella fase `architettura` e nelle `feature` con impatto architetturale, quando devi ricavare l'architettura dai requisiti approvati. La usa `ArchitectureModeling`. Ogni scelta nasce da un requisito: un componente, una tecnologia o un pattern senza requisito collegato è sospetto di over-engineering (skill `overengineering-guardrails`). L'architetto raccomanda e motiva; l'approvazione è dell'utente.

## 1. Scelta della modalità

| Situazione | Modalità |
|---|---|
| Il documento dei requisiti non descrive un'architettura | **A**: proponi 2-3 alternative |
| Il documento descrive già un'architettura | **B**: verifica che tutto torni |
| Descritta solo in parte | **mista**: B per le parti descritte, A per quelle mancanti |
| Progetto molto piccolo | una sola alternativa ragionevole più "la più semplice possibile", per mostrare che la complessità non serve |
| Porting | architettura di destinazione con mappa dei componenti sorgente → destinazione |

La modalità la sceglie `ArchitectureLead` nel piano; se non è indicata, decidi tu leggendo i requisiti e dichiara la scelta nell'ADR o nel rapporto.

## 2. Scenari dei requisiti di qualità

Ricavali dai requisiti non funzionali. Ogni scenario ha quattro parti: **stimolo**, **ambiente**, **risposta attesa**, **misura**. Esempio: "50 utenti contemporanei aprono l'elenco ordini (stimolo), in produzione con carico normale (ambiente), la lista compare (risposta), entro 300 ms al 95° percentile (misura)". Esempi in `references/scenari-qualita-esempi.md`.

## 3. Alternative (modalità A)

- 2-3 alternative **realmente diverse e realistiche**, non una buona e due finte. Per esempio monolite modulare, servizi separati, serverless. Segnali per scegliere lo stile: `references/stili-architetturali.md`.
- Ogni alternativa ha la scheda di `references/scheda-alternativa.md`: componenti principali, flussi di dati, come soddisfa ogni scenario di qualità, rischi, complessità operativa, costo stimato, dipendenza dai fornitori.
- Se il progetto è in cloud, chiedi la stima dei costi a `CloudPlatformEngineer` o `CloudCostFinOps` tramite il manager: non inventare cifre.

## 4. Confronto pesato

1. Dai a ogni alternativa una valutazione da 1 a 5 per ogni scenario di qualità, **sempre con il motivo**.
2. I pesi derivano dalle priorità dei requisiti (`Must` pesa più di `Could`) e sommano a 1.
3. Il calcolo lo fa lo script, non tu: le valutazioni le dai tu, il calcolo è fisso.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/options-score.py" --root "${CLAUDE_PROJECT_DIR}" --options <alternative.yaml> --weights <pesi.yaml>
```

4. Raccomanda un'alternativa con la motivazione. Verifica con `overengineering-guardrails` che la raccomandata non sia over-engineered rispetto ai volumi reali.
5. Se due requisiti di qualità sono in conflitto (per esempio costo minimo e disponibilità 99,99%), presenta il compromesso con le alternative e il costo di ciascuna: sceglie l'utente.

## 5. Modello C4

Disegna in Mermaid o Structurizr DSL, in `progetto/architettura/modello.(mmd|dsl)`:

1. **contesto**: il sistema, gli utenti, i sistemi esterni;
2. **container**: applicazioni, database, code;
3. **componenti**: solo dei container che lo richiedono.

Fermati ai componenti: il livello "codice" non si disegna.

**Requisiti nell'elemento.** Scrivi gli ID (`REQ-0012`, `NFR-0004`) nell'etichetta o nella descrizione dell'elemento che li realizza: sono i requisiti che `trace-matrix.py` collega al componente. In Mermaid: `Container(api, "API", "FastAPI", "Esporta gli ordini REQ-0012")`. In Structurizr: `api = container "API" "Esporta gli ordini REQ-0012" "FastAPI"`. Un ID può stare anche in un tag. Un elemento può citarne più d'uno. Mermaid: elementi `Person`, `System`, `Container`, `Component` (con varianti `Db`, `Queue`, `_Ext`), confini `System_Boundary` e `Container_Boundary` con `{ ... }`, relazioni `Rel(da, a, "etichetta")`. Structurizr: `alias = person|softwareSystem|container|component "nome" ["descrizione" ["tecnologia"]]`, relazioni `a -> b "etichetta"`; i blocchi `views` e `styles` si ignorano.

Poi valida il modello:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/arch-model-validate.py" --root "${CLAUDE_PROJECT_DIR}" <modello.mmd o .dsl>
```

## 6. Tag dei componenti

Assegna a ogni componente i tag che valgono: `pii` (dati personali), `payments` (pagamenti), `security` (sicurezza), `hot_path` (percorso critico per le prestazioni). In Mermaid i tag si scrivono con `$tags="pii,hot_path"`; in Structurizr con `tags "pii,hot_path"` dentro il blocco dell'elemento (o come quarta stringa di un `container`/`component`). I tag sono usati da `routing.yaml` per scegliere i revisori e da `model-select.py` per scegliere il modello: un componente con `pii` o `payments` attiva `ComplianceRegulatory`, uno con `security` o `hot_path` porta revisori e modelli più forti.

## 7. ADR

- Un ADR per decisione. Modello e regole: `references/adr-template.md`.
- Crealo con `adr.py new`; nasce `proposed`. `--requirements REQ-0014,NFR-0004` collega i requisiti che guidano la decisione.
- Un ADR approvato non si modifica: si sostituisce con `adr.py supersede`. Dopo l'approvazione dell'utente `ArchitectureLead` lo rende `active` con `adr.py activate ADR-n --approval APR-m`: vale solo per un ADR `proposed` e con un'approvazione (`kind: approval`) che ha una risposta diversa da `reject`; l'ID dell'approvazione resta in `user_approved`.
- Quando l'architettura è approvata, `ArchitectureLead` dichiara gli strati in `architecture.layers` di `.team-memory/config/project.yaml`, dall'alto al basso: uno strato importa solo sé stesso e quelli dopo di lui. Senza, `import-rules.py` controlla solo i cicli.
- Dichiara solo strati che hanno già dei file (uno vuoto dà `not_run`) e metti nel più alto il file che collega i componenti all'avvio. Un cambio degli strati richiede un ADR.
- `supersede ADR-n --by ADR-m` vale solo se `ADR-m` è ancora `proposed` e `ADR-n` non è già `superseded`; `ADR-n` diventa `superseded` e `ADR-m` riceve `supersedes`.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/adr.py" --root "${CLAUDE_PROJECT_DIR}" new --title "<titolo>" --requirements <ID,ID>
python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/adr.py" --root "${CLAUDE_PROJECT_DIR}" list
python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/adr.py" --root "${CLAUDE_PROJECT_DIR}" activate ADR-0001 --approval APR-0003
python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/adr.py" --root "${CLAUDE_PROJECT_DIR}" supersede ADR-0001 --by ADR-0002
```

## 8. Tracciabilità

Ogni requisito ha un componente responsabile; ogni componente ha almeno un requisito.

Che cosa conta come **componente**: gli elementi non esterni di tipo `container` o `component`; se il modello non ne ha (per esempio un solo diagramma di contesto), i sistemi non esterni. Le persone e gli elementi esterni (`Person`, `System_Ext`, `Container_Ext`, ...) non sono componenti: non vanno collegati a requisiti e non risultano mai orfani. Un componente senza ID è orfano solo se non contiene (anche a più livelli, attraverso i confini) un elemento che ne cita; un requisito `rimosso` non richiede copertura. Se il modello non si legge (`PARSE_ERROR`) la matrice resta vuota: correggi prima il modello con `arch-model-validate.py`.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/architecture-design/scripts/trace-matrix.py" --root "${CLAUDE_PROJECT_DIR}" --requirements <requisiti.md> --model <modello.mmd o .dsl>
```

## 9. Lista di controllo "tutto torna" (modalità B)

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

Esito: **"tutto torna"**, oppure un elenco di **modifiche bloccanti** (vanno fatte) e **miglioramenti consigliati** (facoltativi), ognuno con motivo, requisito collegato e impatto. Non approvi da solo una modifica bloccante: la decide l'utente.

Gli esiti di `ThreatModeling`, `TechnologyAdvisor` e `CloudCostFinOps` arrivano come input dal piano; se uno manca (per esempio perché l'agente non è nel nucleo), scrivi nel rapporto che quel controllo non è stato fatto.

## Output

- Modalità A: `progetto/architettura/proposta.md`.
- Modalità B: `progetto/architettura/verifica.md`.
- Modello in `progetto/architettura/modello.(mmd|dsl)`, matrice requisiti → componenti, ADR in `progetto/adr/`.

## Script

| Comando | Cosa fa | Codici |
|---|---|---|
| `trace-matrix.py --requirements R --model M` | matrice, requisiti scoperti, componenti orfani | `REQ_UNCOVERED`, `COMPONENT_ORPHAN`, `UNDEFINED_ID` (`warning`: ID citato da un componente ma non definito o `rimosso`) |
| `arch-model-validate.py <modello.mmd o .dsl>` | esito dell'interpretazione e dei riferimenti | `PARSE_ERROR`, `ELEMENT_UNDEFINED`, `ELEMENT_DUPLICATE`, `MODEL_NOT_FOUND`, `INPUT_TOO_LARGE`, `MODEL_UNREADABLE` |
| `adr.py new --title T [--requirements ID,ID]` | crea un ADR `proposed` | `ARGS_INVALID` |
| `adr.py list` | elenca gli ADR in ordine di ID | `ADR_UNREADABLE` (avviso) |
| `adr.py activate ADR-n --approval APR-m` | rende `active` un ADR `proposed` approvato dall'utente | `ADR_NOT_FOUND`, `ADR_ACTIVE_IMMUTABLE`, `ADR_ALREADY_SUPERSEDED`, `APPROVAL_NOT_FOUND` (assente o non `approval`), `APPROVAL_PENDING`, `APPROVAL_NEGATIVE` |
| `adr.py supersede ADR-n --by ADR-m` | sostituisce un ADR con un altro | `ADR_NOT_FOUND`, `ADR_ACTIVE_IMMUTABLE`, `ADR_ALREADY_SUPERSEDED` |
| `options-score.py --options alternative.yaml --weights pesi.yaml` | punteggio per alternativa e contributo di ogni criterio | `RATING_WITHOUT_REASON`, `RATING_INVALID`, `RATING_MISSING`, `WEIGHTS_NOT_NORMALIZED`, `RATING_UNWEIGHTED` (avviso), `INPUT_NOT_FOUND`, `INPUT_INVALID`, `INPUT_TOO_LARGE` |

`guardrail-check.py` è della skill `overengineering-guardrails`.

Se uno script manca o restituisce `not_run`, dichiaralo nel report: il controllo non è eseguito e non vale come successo. Per il confronto pesato fai il calcolo a mano solo se l'utente lo accetta, e dichiaralo.

## Riferimenti

- `references/adr-template.md`: modello e regole dell'ADR.
- `references/scheda-alternativa.md`: scheda di un'alternativa e file per `options-score.py`.
- `references/scenari-qualita-esempi.md`: esempi di scenari dei requisiti di qualità.
- `references/stili-architetturali.md`: quando usare monolite modulare, servizi, eventi, serverless.
