---
name: ux-design
description: How the Agentic Virtual Team UX designer turns approved requirements into user flows with error paths, low-fidelity wireframes and a design system (tokens and component states), with WCAG 2.2 AA contrast computed by script and a checked link between requirements, flows and screens.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# ux-design

## Quando usare questa skill

Nella fase `requisiti` di un software con interfaccia, e nelle `feature` che cambiano l'interfaccia in modo rilevante. La usa `UXDesign`, prima del frontend. Non serve per un'API, un comando da terminale o un cambio di testo su una schermata esistente: dillo e chiudi.

## 1. Dai requisiti ai flussi

- Un flusso per scenario principale, non uno per requisito: "esportare gli ordini" copre filtro, scelta dell'intervallo e scaricamento. Un flusso oltre le 12 schermate o scelte di solito ne contiene due.
- Il flusso comincia da dove l'utente si trova davvero (menu, notifica, link in un'email), non dalla schermata che ti interessa.
- Gli errori si progettano qui, non nel frontend. Per ogni passo: che cosa può fallire, dove resta l'utente, che cosa conserva di ciò che ha scritto, come riprova.
- Un requisito che non dice che cosa succede in un caso è una domanda, non una scelta tua: `NEEDS_CONTEXT`, oppure un'ipotesi scritta come tale.
- Un'azione distruttiva ha un annullamento o una conferma che nomina l'oggetto ("Elimina ordine 1042"). Preferisci l'annullamento.

`flow-check.py` sa quali requisiti hanno un'interfaccia dal campo `Interfaccia` (`UI`, `API`, `nessuna`, anche `API, UI`). Se manca e nessun flusso cita il requisito, l'esito è `not_run`: chiedi a `RequirementsElicitation`, tramite il manager, di aggiungerlo. Il documento dei requisiti non lo modifichi tu.

## 2. Formato di `flussi.md`

Percorso: `.team-memory/progetto/ux/flussi.md`. Il formato è fisso, lo legge lo script:

````markdown
# Flussi

## Schermate

| ID | Nome | Stati |
|---|---|---|
| SCR-01 | Elenco ordini | caricamento, vuoto, errore |
| SCR-02 | Scelta dell'intervallo | errore |

## FLW-01 — Esportare gli ordini in CSV

- **Requisiti:** REQ-0012
- **Attore:** amministratore
- **Errori:** intervallo non valido, resta su SCR-02 con le date scritte; esportazione fallita, torna a SCR-01 con "Riprova"

```mermaid
flowchart TD
  inizio([Menu Ordini]) --> SCR-01[Elenco ordini]
  SCR-01 -->|Esporta| SCR-02[Scelta dell'intervallo]
  SCR-02 --> valido{Intervallo valido?}
  valido -->|no| SCR-02
  valido -->|sì| esito{Esportazione riuscita?}
  esito -->|no| SCR-01
  esito -->|sì| fine([File scaricato])
```
````

- Schermate `SCR-nn`, flussi `## FLW-nn — Titolo`, scritti proprio così: `scr-01`, `SCR_01` e `### FLW-01` sono errori.
- `Requisiti` ed `Errori` sono obbligatori, sulla stessa riga o come elenco rientrato sotto il campo. `Requisiti` contiene solo ID: "REQ-0012 (escluso REQ-0013)" è un errore. "Errori: nessuno" vale solo se hai guardato ogni passo.
- Il diagramma è un `flowchart` a formato chiuso, una riga per freccia o catena di frecce. Ogni altra riga è `UX_FLOW_INVALID`, con il numero.

| Ammesso | Forma |
|---|---|
| prima riga | `flowchart TD` o `graph TD` (anche `TB`, `BT`, `LR`, `RL`) |
| schermata | `SCR-01[Nome]`, poi basta `SCR-01` |
| scelta | `valido{Intervallo valido?}` |
| inizio, fine, azione del sistema | `fine([File scaricato])` |
| freccia | `A --> B`, `A -->\|testo\| B` |
| gruppo e commento | `subgraph Titolo` … `end`, `%% nota` |

- Un testo con parentesi va tra virgolette: `SCR-01["Elenco (tutti)"]`. Un `;` a fine riga è ammesso. Niente `classDef`, `style`, `click`, altre forme o altri tipi di diagramma.
- Un nodo senza forma, come `Conferma`, per Mermaid è un rettangolo: è `SCREEN_NOT_DEFINED` se la forma non è data in un altro punto dello stesso diagramma. Una schermata citata solo dentro un'etichetta non conta come nodo.
- Un ID `SCR-nn` citato in qualunque punto del documento deve stare nella tabella.
- Le schermate mai usate escono in `unused_screens`: collegale o toglile.

## 3. Wireframe a bassa fedeltà

Un blocco per schermata in `.team-memory/progetto/ux/wireframe.md`. Struttura, gerarchia, azioni e stati; niente colori né font. Il testo basta quasi sempre, l'HTML senza stile solo se conta la disposizione.

```text
SCR-02 Scelta dell'intervallo
1. Titolo: Esporta ordini
2. Campo data "Dal" (obbligatorio) · Campo data "Al" (obbligatorio)
3. Errore del campo, sotto il campo: "La data finale viene prima di quella iniziale"
4. Azione principale: Esporta · Secondaria: Annulla
Stati: invio in corso (Esporta disabilitato, "Preparo il file…"), errore del server
Focus: all'apertura su "Dal"; dopo un errore sul primo campo sbagliato
```

- Una sola azione principale per schermata.
- Ogni vista con dati ha caricamento, vuoto ed errore. Il vuoto dice che cosa fare, non "Nessun dato".
- Usa testi veri: "Lorem ipsum" nasconde le etichette troppo lunghe. I dati sono finti, mai di persone reali.

## 4. Design system

`.team-memory/progetto/ux/design-system.md`. Parti da ciò che c'è: token nel codice, kit di brand, file Figma esportati dall'utente. Se il progetto ha già un design system, lo estendi e non ne crei un secondo.

| Parte | Contenuto | Errore tipico |
|---|---|---|
| Colori | token per ruolo: `testo`, `superficie`, `azione`, `errore`, `bordo-campo` | token col nome del colore: `blu-500` nei componenti |
| Tipografia | 4-6 dimensioni con interlinea; corpo da almeno 16 px | una dimensione per ogni schermata |
| Spaziature | una scala sola, per esempio 4, 8, 12, 16, 24, 32 | valori liberi |
| Componenti | per ognuno: predefinito, hover, focus, attivo, disabilitato, errore, caricamento | solo lo stato predefinito |

Un colore fuori dal brand richiede il motivo scritto accanto al token. Se il colore del brand non passa il contrasto, tienilo per le superfici e proponi una variante più scura per il testo: lo decide l'utente. La skill `brand-kit` non esiste ancora: senza un kit fornito dall'utente dichiara che la palette è una proposta.

## 5. Accessibilità dall'inizio

Il rapporto di contrasto si calcola, non si stima. Scrivi ogni coppia usata davvero in `.team-memory/progetto/ux/coppie.yaml`, anche hover, errore, segnaposto e tema scuro:

```yaml
- {name: testo su superficie, fg: "#1f2937", bg: "#ffffff"}
- {name: titolo grande, fg: "#6b7280", bg: "#ffffff", kind: large}
- {name: bordo del campo, fg: "#6b7280", bg: "#ffffff", kind: component}
```

Soglie: 4,5:1 testo; 3:1 testo grande (24 px, o 18,66 px in grassetto), componenti e indicatore di focus. Un componente disabilitato e un logo sono esclusi: non metterli nel file e non segnalarli. Una coppia con trasparenza dà `not_run`: calcola prima il colore risultante.

Poi, per ogni schermata:
- focus visibile e non coperto da barre fisse (2.4.11); ordine del focus uguale all'ordine di lettura;
- etichetta sempre visibile: il segnaposto non è un'etichetta;
- bersagli di almeno 24×24 px (2.5.8), 44×44 per il tocco;
- un'alternativa al trascinamento (2.5.7); nessun significato affidato solo al colore;
- a 320 px di larghezza niente scorrimento orizzontale, tabelle di dati escluse.

## 6. Librerie di frontend

Dopo i wireframe valuta librerie e plugin con `frontend-libraries`. Quelle scelte entrano nel design system solo dopo la decisione `DEC`.

## 7. Consegna al frontend

Consegna `flussi.md`, `wireframe.md`, `design-system.md` e `coppie.yaml`. Nel report: requisiti coperti, domande aperte, ipotesi, che cosa non è stato verificato. L'aspetto nel browser, la tastiera e il lettore di schermo qui non si provano: li controlla `AccessibilityUX` sul codice.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/ux-design/scripts/flow-check.py" --root "${CLAUDE_PROJECT_DIR}" --requirements .team-memory/progetto/requisiti/requisiti.md --flows .team-memory/progetto/ux/flussi.md
python "${CLAUDE_PLUGIN_ROOT}/skills/review-accessibility/scripts/contrast.py" --root "${CLAUDE_PROJECT_DIR}" --pairs .team-memory/progetto/ux/coppie.yaml
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `flow-check.py --requirements R --flows F` | ogni requisito attivo con interfaccia ha un flusso, ogni schermata citata esiste | `REQ_WITHOUT_FLOW`, `SCREEN_NOT_DEFINED`, `REQ_NOT_FOUND`, `UX_FLOW_INVALID`, `ID_FORMAT`, `REQUIREMENTS_NOT_FOUND`, `INPUT_NOT_FOUND`, `INPUT_OUTSIDE_ROOT`, `INPUT_UNREADABLE`, `INPUT_TOO_LARGE` (`fail`); `INTERFACE_NOT_DECLARED`, `NO_REQUIREMENTS` (avviso, `not_run`) |
| `contrast.py --pairs F` (skill `review-accessibility`) | rapporto di contrasto di ogni coppia | `CONTRAST_TOO_LOW`, `INPUT_INVALID`, `INPUT_NOT_FOUND` (`fail`); `COLOR_UNSUPPORTED` (avviso, `not_run`) |

`pass` di `flow-check.py` dice che i collegamenti ci sono, non che il flusso sia buono. Se uno script manca o dà `not_run`, dichiaralo nel report: non è un successo.
