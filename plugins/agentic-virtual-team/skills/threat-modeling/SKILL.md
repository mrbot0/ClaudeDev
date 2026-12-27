---
name: threat-modeling
description: How the Agentic Virtual Team threat-models an architecture before code - data flow diagram with trust boundaries, STRIDE for every element, LINDDUN where personal data flows, 1-5 scoring, mitigations turned into security requirements and planned tests, accepted risks with an owner - in a fixed format with a coverage check.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# threat-modeling

## Quando usare questa skill

In fase `architettura` e nelle `feature` che toccano autenticazione, dati personali, pagamenti, integrazioni esterne o confini di fiducia. La precarica `ThreatModeling`. Si lavora sul modello dei componenti, prima del codice: il codice lo guardano `SecuritySAST` e `DynamicSecurityTesting`.

## 1. Diagramma dei flussi e confini di fiducia

- Tre tipi di elemento: `entità esterna` (persona o sistema che non controlliamo), `processo` (esegue codice nostro), `archivio` (conserva dati). I flussi sono i dati che passano dall'uno all'altro.
- **Zona di fiducia**: insieme di elementi che si fidano allo stesso modo. Un confine c'è dove cambia chi controlla la macchina, la rete, l'identità o i permessi. Un flusso che attraversa un confine è dove si guarda per primo.
- Livello giusto: un elemento per container del modello C4, da 5 a 15. Se superi 15, dividi per area e scrivi un modello per ciascuna. Una coda o una cache condivisa è un archivio, non un dettaglio.
- Si dimenticano spesso: backup, log, pannello di amministrazione, pipeline di rilascio, webhook in entrata, fornitore di identità, assistenza clienti che vede i dati.

## 2. STRIDE per ogni elemento e flusso

| Lettera | Minaccia | Domanda | Contromisure tipiche |
|---|---|---|---|
| S | falsificazione dell'identità | Chi può spacciarsi per un altro? | secondo fattore, token brevi, identità dei servizi, firma dei webhook |
| T | manomissione | Chi può cambiare dati o messaggi? | controllo del proprietario, validazione lato server, firma, permessi di sola lettura |
| R | ripudio | Chi può negare di averlo fatto? | registro non modificabile con utente e ora |
| I | divulgazione di informazioni | Chi può leggere ciò che non deve? | autorizzazione per risorsa, cifratura, errori generici, log senza dati personali |
| D | negazione del servizio | Che cosa si esaurisce, e con quale richiesta? | limiti di frequenza e dimensione, tempi massimi, code con tetto |
| E | elevazione dei privilegi | Come si passa da utente ad amministratore? | privilegio minimo, separazione dei ruoli, nessuna esecuzione di dati |

Ogni cella ha una risposta: gli ID delle minacce oppure `n/a: motivo`. Il motivo è un fatto dell'architettura ("raggiungibile solo dall'API"), non un giudizio ("improbabile"): se è solo improbabile, è una minaccia con P = 1. Se la protezione esiste già, il motivo la nomina; se è da costruire, è una minaccia con la sua contromisura.

## 3. LINDDUN dove ci sono dati personali

Obbligatorio per gli elementi e i flussi con `Dati personali` = `sì`. È personale ogni dato collegabile a una persona, anche indirettamente: un ordine con `cliente_id`, un indirizzo IP, un identificativo di dispositivo.

| Categoria | Domanda |
|---|---|
| Collegabilità | Si possono unire dati della stessa persona raccolti per scopi diversi? |
| Identificabilità | Si risale alla persona dove basterebbe un dato anonimo? |
| Non ripudio | La persona non può negare qualcosa che dovrebbe poter negare (una segnalazione, un voto)? |
| Rilevabilità | Si scopre che la persona esiste nel sistema (accesso, recupero password)? |
| Divulgazione | Si raccoglie, conserva o mostra più del necessario? |
| Inconsapevolezza | La persona sa che cosa si raccoglie, e può vederlo, correggerlo, cancellarlo? |
| Non conformità | Conservazione, base giuridica, trasferimenti e consenso reggono? |

Il ripudio di STRIDE e il non ripudio di LINDDUN tirano in direzioni opposte: scrivi quale vince e perché. Le conclusioni legali le verifica `ComplianceRegulatory`.

## 4. Valutazione

P (probabilità) e I (impatto) da 1 a 5.

| | 1 | 3 | 5 |
|---|---|---|---|
| P | serve un accesso interno e competenza rara | un utente registrato con strumenti comuni | automatico, da Internet, senza account |
| I | fastidio per un utente | dati o servizio di un gruppo di utenti | dati di tutti, denaro, danni a persone |

P × I da 15 in su: la contromisura entra nella prima versione. Da 8 a 14: requisito con priorità concordata. Sotto 8: contromisura solo se costa poco, altrimenti proponi di accettare. Con I = 5 non proporre di accettare senza dirlo all'utente in modo esplicito.

## 5. Dalla contromisura al requisito e al test

- La contromisura è una scelta di progetto; il **requisito di sicurezza** è la frase verificabile che ne risulta; il **test previsto** è come `DynamicSecurityTesting` o `SecurityEngineer` lo proverà.
- Sbagliato: "proteggere l'accesso". Giusto: "dopo 5 tentativi falliti in 15 minuti l'accesso si blocca per 15 minuti", prova con 6 accessi falliti.
- I requisiti li proponi a `RequirementsElicitation` tramite il manager: l'ID lo assegna lui. Non scrivere un `REQ-nnnn` che non esiste.
- Proponi i tag `security` e `pii` per i componenti toccati: servono a scegliere i revisori.

## 6. Rischi accettati

Accetta solo l'utente. Tu scrivi `rischio accettato` come contromisura e la riga in `Rischi accettati` con motivo, responsabile (una persona o un ruolo del progetto, mai un agente) e `Approvazione`: `in attesa` finché l'utente non risponde, poi l'ID `APR-nnnn`. Chiedila tramite il manager come `action`, mai come `approval` di fase: il sì a un rischio non chiude l'architettura. La domanda riporta il testo della minaccia con P e I, così l'utente vede che cosa accetta, e contiene, da sola su una riga per ogni rischio, la riga stampata dallo script (`acceptance_lines`, e l'avviso `APPROVAL_PENDING`), per esempio `accept risk: M-06 4f99a4448b958bdf43e0a5a9cdd0b59d`: copiala identica, non comporla. Lo script apre l'approvazione e pretende quella riga e la risposta `approve`. L'impronta viene da elementi, categorie, descrizione, P e I: se uno cambia, il sì non vale più (`APPROVAL_MISMATCH`) e si chiede di nuovo. Limite: la voce può essere già in un commit, quindi lo script non dice da quale ramo arriva il sì. Un rischio in attesa dà `pass` con un avviso: riportalo tra le domande aperte, la fase non si chiude come se fosse deciso.

## 7. Formato di `modello-minacce.md`

File: `.team-memory/progetto/sicurezza/modello-minacce.md`. Sezioni di livello 2, nomi e colonne esatti; esempio completo in `references/esempio-modello-minacce.md`.

| Sezione | Contenuto |
|---|---|
| `Diagramma dei flussi` | un blocco `mermaid` con tutti gli elementi e i flussi delle tabelle, e solo quelli |
| `Elementi` | ID \| Elemento \| Tipo \| Zona di fiducia \| Dati personali |
| `Flussi` | ID \| Da \| A \| Contenuto \| Dati personali |
| `Valutazione STRIDE` | Elemento \| S \| T \| R \| I \| D \| E |
| `Valutazione LINDDUN` (se ci sono dati personali) | Elemento \| Collegabilità \| Identificabilità \| Non ripudio \| Rilevabilità \| Divulgazione \| Inconsapevolezza \| Non conformità |
| `Minacce` | ID \| Elementi \| Categorie \| Minaccia \| P \| I \| Contromisura \| Requisito di sicurezza \| Test previsto |
| `Rischi accettati` (facoltativa) | Minaccia \| Motivo \| Responsabile \| Approvazione |
| `Note` (facoltativa) | testo libero |

- Diagramma a formato chiuso: `flowchart LR`; un nodo per riga con l'ID nell'etichetta (`E02[E-02 API ordini]`); poi una freccia per riga con l'ID del flusso, nel verso della tabella (`E01 -->|F-01| E02`); `subgraph nome [Etichetta]` e `end` per le zone; `%%` per i commenti, che non contano. Un'etichetta con parentesi va tra virgolette: `E02["E-02 API (REST)"]`, `subgraph "Rete interna"`. Ogni altra riga è `PARSE_ERROR`.
- Il carattere `|` si usa solo nelle tabelle e nelle frecce: una riga che lo contiene nell'introduzione è `PARSE_ERROR`.
- Un flusso con dati personali `sì` ha `sì` anche ai due estremi.
- ID validi solo in questo documento: `E-01` elementi, `F-01` flussi, `M-01` minacce. Le righe delle valutazioni comprendono i flussi.
- Una minaccia può valere per più elementi e categorie, separati da virgola: la cella e la riga della minaccia devono dire la stessa cosa.
- `Dati personali` vale `sì` o `no`. Le categorie si scrivono come nelle intestazioni.
- Il documento descrive dove il sistema è debole: non copiarlo in canali pubblici e non scriverci credenziali o indirizzi reali.

## Script

```
python "${CLAUDE_PLUGIN_ROOT}/skills/threat-modeling/scripts/threat-coverage.py" --root "${CLAUDE_PROJECT_DIR}" check .team-memory/progetto/sicurezza/modello-minacce.md
```

| Comando | Cosa fa | Codici |
|---|---|---|
| `threat-coverage.py check M` | ogni elemento e flusso valutato per tutte le categorie, ogni minaccia con contromisura o rischio accettato | `ELEMENT_NOT_ASSESSED`, `CATEGORY_MISSING`, `THREAT_WITHOUT_MITIGATION`, `ACCEPTED_RISK_WITHOUT_OWNER`, `ELEMENT_UNDEFINED`, `ELEMENT_DUPLICATE`, `PARSE_ERROR`, `INPUT_NOT_FOUND`, `APPROVAL_NOT_FOUND` (anche se non è un'`action`), `APPROVAL_NEGATIVE`, `APPROVAL_MISMATCH` (`fail`); `APPROVAL_PENDING` (avviso con `in attesa`, errore se l'approvazione citata non ha risposta) |

- Segnaposto come `-`, `TBD`, `n/a`, `non applicabile` o `da definire` valgono come cella vuota. `Requisito di sicurezza` e `Test previsto` possono restare `-` solo per un rischio accettato.
- `boundary_flows` elenca i flussi tra zone diverse: rileggi per primi quelli con molte celle `n/a`.
- `pass` vuol dire "niente è stato saltato", non "il sistema è sicuro": lo script non giudica i motivi e non confronta il modello con l'architettura C4. Verifica tu che ogni container abbia il suo elemento.

Se lo script manca o dà `not_run`, dichiaralo nel report e percorri a mano le due tabelle: il controllo non è eseguito e non è un successo.

## Riferimenti

- `references/esempio-modello-minacce.md`: modello completo, valido per `threat-coverage.py` in un progetto in cui `APR-0001` è un'`action` approvata con la riga `accept risk: M-06 4f99a4448b958bdf43e0a5a9cdd0b59d`.
