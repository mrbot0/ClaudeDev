---
name: decision-journal
description: Collects the decisions Agentic Virtual Team agents record, selects the relevant ones with deterministic rules, and keeps docs/riepilogo-progetto.md - an 8-section project summary written for someone who missed the project - with checked links and flagged conflicting decisions.
allowed-tools: Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)
user-invocable: false
---

# decision-journal

## Quando usare questa skill

A fine di ogni fase e di ogni wave (bassa priorità) e prima di ogni approvazione dell'utente. La usa `DecisionScribe`.

Non prendi decisioni e non riscrivi la storia: una decisione superata resta nel riepilogo, con il collegamento a quella nuova.

## 1. Raccogliere

Le decisioni sono voci `DEC` (e `RUL`) in `progetto/decisioni/`, registrate dagli agenti. Raccogli quelle nuove dall'ultima volta:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/decision-journal/scripts/decisions.py" --root "${CLAUDE_PROJECT_DIR}" collect --since <data>
```

Lo script scrive `.team-memory/stato/decisioni-raccolte.json` (`{"since", "collected", "items": [...]}`) con il frontmatter di `DEC`, `RUL`, `APR` con risposta, ADR, `LES` attive e `RSK` creati dalla data in poi (una data senza ora vale da mezzanotte; una voce con `created` mancante, senza fuso orario o illeggibile resta fuori) e restituisce `path` e `count`. Una data non ISO 8601 dà `ARGS_INVALID`. È l'unico comando di questa skill che scrive.

Leggi anche le approvazioni (`APR`), gli ADR, le lezioni principali, i rischi aperti e lo stato del lavoro: servono alle sezioni del riepilogo.

## 2. Regole di rilevanza

Una decisione entra nel riepilogo se è vera almeno una di queste condizioni:

- `impact` è `high` o `medium`;
- `reversible` è `false`;
- `user_approved` non è vuoto;
- `supersedes` non è vuoto (è un ripensamento);
- `areas` contiene almeno 2 aree.

Le altre restano consultabili in bacheca. `decision_journal.min_impact` (default `medium`) sposta la soglia d'impatto: con `high` basta solo `high`. Sono sempre rilevanti le `APR` con risposta e gli ADR attivi; `LES` e `RSK` passano come contesto, non come decisioni. Applica le regole con lo script: ogni voce rilevante torna con `reasons` (per esempio `impatto high`, `irreversibile`, `approvata dall'utente`, `sostituisce una decisione`, `più aree`, `approvazione con risposta`, `ADR attivo`, `contesto`); l'input può essere anche il file di `collect`. File assente o JSON non valido: `INPUT_INVALID`.

```
python "${CLAUDE_PLUGIN_ROOT}/skills/decision-journal/scripts/relevance.py" --root "${CLAUDE_PROJECT_DIR}" --input <decisioni.json>
```

Non scartare di tua iniziativa una decisione che lo script ha tenuto, e non aggiungerne una che ha escluso.

## 3. Struttura del riepilogo

Il file `docs/riepilogo-progetto.md` ha queste 8 sezioni, in quest'ordine:

1. Obiettivo del progetto e stato attuale (fase, wave)
2. Requisiti principali e loro stato
3. Architettura scelta e perché (con link agli ADR)
4. Decisioni rilevanti in ordine cronologico, con motivo e alternative
5. Cosa è cambiato rispetto alle decisioni iniziali
6. Rischi aperti e problemi noti
7. Lezioni apprese più importanti
8. Prossimi passi

Si aggiorna a fine fase e a fine wave, non a ogni decisione.

## 4. Stile

Il riepilogo deve far capire il progetto per intero a chi non l'ha seguito.

- Frasi semplici. Spiega ogni sigla la prima volta che compare.
- Per ogni decisione scrivi: cosa, perché e quali alternative sono state scartate. Non scrivere solo l'ID.
- Ordine cronologico nella sezione 4; in testa a ogni voce la data.
- Dichiara cosa non si sa ancora, senza riempirlo.
- Niente dati personali oltre il minimo necessario.

## 5. Collegamenti

Ogni riferimento deve puntare a una voce che esiste:

- ADR: `progetto/adr/ADR-nnnn.md`;
- requisiti: `REQ-nnnn` e `NFR-nnnn` del documento in `progetto/requisiti/`;
- lezioni: `LES-nnnn` e `GLES-nnnn`;
- decisioni: `DEC-nnnn` e `RUL-nnnn`; approvazioni: `APR-nnnn`.

## 6. Decisioni in contraddizione

Cerca le decisioni sullo stesso argomento (`subject`) con esiti diversi e senza collegamento `supersedes`:

```
python "${CLAUDE_PLUGIN_ROOT}/skills/decision-journal/scripts/decision-conflicts.py" --root "${CLAUDE_PROJECT_DIR}"
```

Con `CONFLICTING_DECISIONS` non scegli quella giusta: elenca le decisioni in conflitto in una sezione del riepilogo e segnalale al manager nel report (`DONE_WITH_CONCERNS`).

## 7. Controllo finale

```
python "${CLAUDE_PLUGIN_ROOT}/skills/decision-journal/scripts/summary-check.py" --root "${CLAUDE_PROJECT_DIR}" docs/riepilogo-progetto.md
```

- `SECTION_MISSING`: manca una delle 8 sezioni. Scrivila.
- `SECTION_ORDER`: le 8 sezioni ci sono ma in un altro ordine. Rimettile nell'ordine del punto 3.
- `BROKEN_LINK`: un collegamento Markdown relativo punta a un file inesistente, oppure un ID citato (`ADR-`, `REQ-`, `NFR-`, `DEC-`, `RUL-`, `LES-`, `GLES-`, `RSK-`, `APR-`) non esiste. Correggilo o toglilo.
- `SUMMARY_NOT_FOUND`: il file non esiste.

Lo script confronta i titoli `## ` senza maiuscole e ignora il numero davanti e il testo dopo la prima parentesi; non apre gli URL.

Il lavoro è finito solo con `pass`.

## Script

| Script | Comando | Cosa fa | Codici |
|---|---|---|---|
| `decisions.py` | `collect --since D` | raccoglie le voci strutturate | `ARGS_INVALID` |
| `relevance.py` | `--input decisioni.json` | applica le regole di rilevanza | `INPUT_INVALID` |
| `summary-check.py` | `docs/riepilogo-progetto.md` | verifica sezioni e collegamenti | `SECTION_MISSING`, `SECTION_ORDER`, `BROKEN_LINK`, `SUMMARY_NOT_FOUND` |
| `decision-conflicts.py` | senza argomenti | decisioni sullo stesso argomento con esiti diversi | `CONFLICTING_DECISIONS` (stesso `subject`, esiti diversi, nessun `supersedes`) |

Se uno script restituisce `not_run` o `error`, dichiara nel report che il riepilogo non è stato verificato: non è mai un successo.
